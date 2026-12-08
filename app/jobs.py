"""In-memory background job runner.

Uses the local Claude Code engine (subscription, no paid API) to analyze the
uploaded files, then fills the template deterministically.
"""
from __future__ import annotations

import datetime as _dt
import json
import socket
import threading
import traceback
import uuid

from pathlib import Path

from . import config, claude_cli, ai
from .util import sanitize_company as _sanitize, clean_company_name, Progress

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()


def create_job(workdir: str, file_names: list[str], project: str = "", sample: bool = False,
               modo: str = "compra", tese_t: dict | None = None, tese_id: str = "") -> str:
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id,
            "status": "queued",          # queued | running | done | error
            "stage": "Na fila…",
            "detail": "",
            "progress": 0,
            "project": project,
            "company": "",
            "verdict": "",
            "files": file_names,
            "output": None,
            "json": None,
            "error": None,
            "sample": bool(sample),       # análise de exemplo do assistente: não conta no teste grátis
            "kind": "diagnostico" if modo == "venda" else "scorecard",
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    target = _run_diag if modo == "venda" else _run
    if tese_t:                                      # tese escolhida para esta análise: fica fixa na thread do job
        from . import tese as _tese
        alvo = target

        def target(*a):
            with _tese.usando(tese_t, tese_id):
                alvo(*a)
    threading.Thread(target=target, args=(job_id, workdir, file_names, project),
                     daemon=True).start()
    return job_id


def get_job(job_id: str) -> dict | None:
    with _LOCK:
        j = _JOBS.get(job_id)
        return dict(j) if j else None


def has_running_jobs() -> bool:
    """True se há alguma análise na fila ou em execução (p/ avisar ao fechar)."""
    with _LOCK:
        return any(j.get("status") in ("queued", "running")
                   for j in _JOBS.values())


def _update(job_id: str, **kw) -> None:
    # o uso (cota do plano / teste grátis) é contado pelo servidor quando a sessão de IA termina
    with _LOCK:
        if job_id in _JOBS:
            _JOBS[job_id].update(kw)


def _begin(job_id: str) -> None:
    """Marca a thread do job (p/ cancelamento) e zera o pedido de cancelar."""
    _update(job_id, thread_ident=threading.get_ident(), cancel=False)


def _canceled(job_id: str) -> bool:
    j = get_job(job_id)
    return bool(j and j.get("cancel"))


def _friendly_error(raw: str) -> str:
    """Traduz erros técnicos comuns (IA, rede) para uma frase clara, sem citar fornecedores.
    As mensagens do servidor do MergeDesk (cota, manutenção) já chegam prontas e passam direto."""
    low = (raw or "").lower()
    if "rate_limit" in low or "error code: 429" in low:
        return "Muitas análises ao mesmo tempo. Aguarde 2 minutos e tente de novo."
    if "overloaded" in low or "error code: 529" in low or "error code: 503" in low:
        return "A IA do MergeDesk está com muita procura agora. Tente de novo em alguns minutos."
    if "connection" in low and ("error" in low or "refused" in low or "timed out" in low):
        return "Sem conexão com a internet (ou ela caiu no meio da análise). Verifique a rede e tente de novo."
    if "anthropic" in low or "claude" in low or "x-api-key" in low:
        return "A IA do MergeDesk não conseguiu concluir esta análise. Tente de novo em alguns minutos."
    return raw


def _fail(job_id: str, e: Exception, prog) -> None:
    """Encerramento comum: distingue cancelamento de erro real."""
    prog.stop()
    if isinstance(e, claude_cli.CanceledError) or _canceled(job_id):
        _update(job_id, status="canceled", stage="Cancelada", detail="", error=None)
    else:
        msg = _friendly_error(str(e) or e.__class__.__name__)
        try:                                    # deixa claro que a falha não gastou o teste grátis
            from . import license as _lic
            st = _lic.status()
            if st.get("trial"):
                msg += (f" — Esta tentativa não foi descontada do seu teste grátis "
                        f"(você ainda tem {st.get('uses_left', 0)} {'análise' if st.get('uses_left') == 1 else 'análises'}).")
        except Exception:
            pass
        _update(job_id, status="error", stage="Erro", error=msg)
        traceback.print_exc()


def cancel_job(job_id: str) -> bool:
    """Pede cancelamento: sinaliza a flag e mata o subprocesso do motor, se houver."""
    j = get_job(job_id)
    if not j or j.get("status") in ("done", "error", "canceled"):
        return False
    _update(job_id, cancel=True, stage="Cancelando…", detail="")
    ident = j.get("thread_ident")
    if ident:
        try:
            claude_cli.cancel_thread(ident)
        except Exception:
            pass
    return True


def _run(job_id: str, workdir: str, file_names: list[str], project: str = "") -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        cfg = config.load_config()
        _update(job_id, status="running", stage="Iniciando…")

        from .analyze import analyze
        file_paths = [str(Path(workdir) / n) for n in file_names]
        with ai.session("analise", sample=bool((get_job(job_id) or {}).get("sample"))):
            analysis = analyze(file_paths, prog)

        if _canceled(job_id):                       # cancelado no modo API (sem subprocesso)
            raise claude_cli.CanceledError("Análise cancelada.")

        from .scoring import apply_verdict_rule       # confere os deal-breakers (a decisão é humana)
        apply_verdict_rule(analysis)

        analysis["analyst"] = config.analyst_initials()   # do nome em Config › Equipe
        analysis["date"] = _dt.datetime.now().strftime("%d/%m/%Y")
        # resolve a sensible name (falls back to the project codename if the model
        # couldn't find the real one) — used on slide 1 and the filename
        analysis["company_name"] = clean_company_name(analysis.get("company_name"), project)
        meta = analysis.setdefault("_meta", {})
        meta["kind"] = "scorecard"
        meta["project"] = project
        meta["analyst"] = analysis["analyst"]
        meta["host"] = socket.gethostname()
        meta["author"] = config.user_name()          # nome de quem fez (Histórico da equipe)
        meta["ev_multiple"] = config.ev_multiple()   # múltiplo EV/EBITDA da tese usada nesta análise
        from . import tese as _tese_m
        meta["tese_id"] = _tese_m.current_id()        # o painel e o pipeline recalculam o EV com o múltiplo de hoje dela
        meta["src_dir"] = Path(workdir).name          # arquivos originais (o Q&A relê o texto deles)
        meta["src_files"] = list(file_names)

        company = _sanitize(analysis["company_name"])
        # filename is organized by the project codename when given, else company
        base = _sanitize(project) if project else company
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_pdf = config.OUTPUTS_DIR / f"{base}_{stamp}.pdf"
        out_json = config.OUTPUTS_DIR / f"{base}_{stamp}.json"

        from . import deck_pdf, evidencias, fontes
        r_fontes = fontes.aplicar(analysis)            # confere a fonte de cada item e os links citados
        evidencias.aplicar(analysis)                   # dados do setor (RAIS e IBGE) para a página "Por que cada marcação"
        try:                                           # casos de PE do setor (Base de Investidas PE) para a página de precedentes
            from . import pe_base
            pe_base.aplicar(analysis)
        except Exception:  # noqa: BLE001
            pass
        out_json.write_text(json.dumps(analysis, ensure_ascii=False, indent=2),
                            encoding="utf-8")          # antes do PDF: se a impressão falhar, os dados da análise estão salvos
        prog.stage("Gerando o PDF…", 95, 99)
        res = deck_pdf.fill(analysis, out_pdf)
        config.mirror_outputs(base, stamp)  # share to the team folder if configured
        prog.finish()

        searches = analysis.get("_meta", {}).get("web_searches", 0)
        from . import tese as _tese                    # mostra a tese usada quando não é a padrão
        t_used = analysis.get("_meta", {}).get("tese")
        t_txt = "" if not t_used or _tese.is_default(t_used) else " · " + analysis["_meta"].get("tese_resumo", "")
        avisos = fontes.resumo_curto(r_fontes)
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"Decisão pendente · {searches} pesquisas web{t_txt}"
                       + (f" · {avisos}" if avisos else "")
                       + ("" if res["pdf_ok"] else " · (PDF indisponível, baixe o HTML)"),
                verdict=analysis.get("verdict", ""),
                project=project,
                company=analysis.get("company_name", company),
                output=res["output"], json=out_json.name)
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def _run_diag(job_id: str, workdir: str, file_names: list[str], project: str = "") -> None:
    """Diagnóstico de venda (sell-side): o mesmo material da Análise, lido pelo olhar do comprador. Conta 1 análise."""
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        _update(job_id, status="running", stage="Iniciando…")
        from . import sell_diag
        file_paths = [str(Path(workdir) / n) for n in file_names]
        with ai.session("analise"):
            out = sell_diag.run(file_paths, project, prog)
        if _canceled(job_id):
            raise claude_cli.CanceledError("Diagnóstico cancelado.")
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"Prontidão {out['nota']}/100 · {out.get('searches', 0)} pesquisas web"
                       + ("" if out.get("pdf_ok") else " · (PDF indisponível, baixe o HTML)"),
                verdict=out["label"], nota=out["nota"], project=project, company=out["company"],
                output=out.get("output"), kind="diagnostico")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_study_job(sector: str) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "setor", "company": sector, "verdict": "",
            "output": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_study, args=(job_id, sector), daemon=True).start()
    return job_id


def _run_study(job_id: str, sector: str) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from .sector import run_study
        _update(job_id, status="running", stage="Iniciando o estudo…")
        with ai.session("setor"):
            out = run_study(sector, prog)
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{out.get('searches', 0)} pesquisas web"
                       + ("" if out.get("pdf_ok") else " · (PDF indisponível, baixe o HTML)"),
                output=out.get("output"), kind="setor")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_qa_job(file: str) -> str:
    """Q&A (data request) a partir de uma análise já feita."""
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "qa", "company": "", "verdict": "",
            "output": None, "error": None, "source": file,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_qa, args=(job_id, file), daemon=True).start()
    return job_id


def _run_qa(job_id: str, file: str) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from . import qa
        qa.find_analysis(file)                          # falha rápido (sem gastar análise) se não achar
        with ai.session("qa"):
            out = qa.run(file, prog)
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{out['n']} perguntas" + (" · com os documentos originais" if out.get("with_docs") else ""),
                output=out["output"], company=out.get("company", ""), project=out.get("project", ""), kind="qa")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_tx_job(cnpj: str, name: str = "", revenue=None, ebitda=None) -> str:
    job_id = uuid.uuid4().hex[:12]
    from .peers import format_cnpj
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "transacoes", "company": name or format_cnpj(cnpj),
            "verdict": "", "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_tx, args=(job_id, cnpj, name, revenue, ebitda),
                     daemon=True).start()
    return job_id


def _run_tx(job_id: str, cnpj: str, name: str, revenue, ebitda) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from .peers import run_transactions
        _update(job_id, status="running", stage="Iniciando…")
        with ai.session("transacoes"):
            out = run_transactions(cnpj, name, revenue, ebitda, prog)
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{out.get('n_transactions', 0)} transações · "
                       f"{out.get('searches', 0)} buscas web"
                       + ("" if out.get("pdf_ok") else " · (PDF indisponível, baixe o HTML)"),
                output=out.get("output"), data=out.get("data"),
                company=out.get("target_name", ""), kind="transacoes")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_enrich_job(companies: list[dict]) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "enrich", "company": f"{len(companies)} empresas",
            "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_enrich, args=(job_id, companies), daemon=True).start()
    return job_id


def _run_enrich(job_id: str, companies: list[dict]) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from .enrich import run_enrichment
        _update(job_id, status="running", stage="Iniciando…")
        with ai.session("enrich"):
            out = run_enrichment(companies, prog)
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{out.get('n', 0)} empresas · {out.get('searches', 0)} buscas web",
                output=out.get("output"), data={"rows": out.get("rows", [])}, kind="enrich")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_receita_job(empresa: dict) -> str:
    """Faturamento pesquisado com IA para uma empresa da Prospecção (1 análise do plano)."""
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "receita", "company": str(empresa.get("nome_fantasia") or empresa.get("razao_social") or "")[:80],
            "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_receita, args=(job_id, empresa), daemon=True).start()
    return job_id


def _run_receita(job_id: str, empresa: dict) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from . import receita_ia
        _update(job_id, status="running", stage="Iniciando…")
        with ai.session("receita"):
            res = receita_ia.run(empresa, prog)
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail="número publicado" if res.get("tipo") == "informado" else "calculado" if res.get("tipo") == "calculado" else "nada confiável encontrado",
                data={"resultado": res, "estimativa": receita_ia.estimativa(res)}, kind="receita")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_nicho_job(setor: str, exemplo: str = "") -> str:
    """Busca de peers por setor descrito em palavras (Prospecção; 1 análise do plano): a IA lista as empresas do
    ramo e o app acha cada uma na base da Receita (local)."""
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "nicho", "company": str(setor or "")[:80],
            "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_nicho, args=(job_id, setor, exemplo), daemon=True).start()
    return job_id


def _run_nicho(job_id: str, setor: str, exemplo: str = "") -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from . import busca_peers, nicho_ia
        base = config.screening_base_path()
        _update(job_id, status="running", stage="Iniciando…")
        ex_base = None
        if exemplo and busca_peers.cnpj_basico(exemplo):        # exemplo pelo CNPJ: a base diz quem é (de graça)
            prog.stage("Conferindo a empresa exemplo na base…", 3, 6)
            ex_base = busca_peers.exemplo_por_cnpj(base, exemplo)
            if not ex_base:
                raise RuntimeError("Não achei esse CNPJ na base de empresas. Confira o número ou escreva o nome da empresa.")
        with ai.session("nicho"):
            res = nicho_ia.run(setor, exemplo, prog, ex_base)
        prog.stage("Procurando cada empresa na base da Receita…", 70, 96)
        empresas = busca_peers.preparar(res["empresas"])
        if ex_base:
            empresas.insert(0, {"nome": ex_base.get("nome_fantasia") or ex_base["razao_social"], "razao_social": ex_base["razao_social"],
                                "site": "", "uf": ex_base.get("uf") or "", "cnpj": ex_base["cnpj"], "exemplo": True,
                                "_basico": ex_base["cnpj"][:8], "_dominio": ""})
        loc = busca_peers.localizar(base, empresas, [c["codigo"] for c in res["cnaes"]], res["termos"], res["excluir"])
        res.pop("empresas", None)
        res.update(loc)
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{len(loc['achadas'])} na base · {len(loc['fora'])} fora · {len(loc['por_termo'])} pelo nome",
                data={"peers": res}, kind="nicho")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_contatos_job(empresas: list[dict]) -> str:
    """Busca os canais públicos (site, e-mail da empresa, WhatsApp, LinkedIn) das aprovadas. Sem IA, sem custo."""
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "contatos", "company": f"{len(empresas)} empresas",
            "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_contatos, args=(job_id, empresas), daemon=True).start()
    return job_id


def _run_contatos(job_id: str, empresas: list[dict]) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from . import contatos_web
        _update(job_id, status="running", stage="Iniciando…")
        contatos = contatos_web.coletar_lote(empresas, prog)
        if _canceled(job_id):
            raise claude_cli.CanceledError("Busca de contatos cancelada.")
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        out = config.OUTPUTS_DIR / f"Contatos_{stamp}.xlsx"
        config.ensure_dirs()
        contatos_web.escrever_xlsx(empresas, contatos, str(out))
        com = sum(1 for v in contatos.values() if v.get("status") == "PUBLICLY_FOUND")
        prog.finish()
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{com} de {len(empresas)} empresas com algum canal",
                data={"rows": contatos}, output=out.name, kind="contatos")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_enriquecer_contato_job(empresa: dict, usar_ia: bool) -> str:
    """Enriquecer contato de UMA empresa (cascata em app/contatos_enriquecer.py). A IA só conta se for usada."""
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "contatos", "company": str(empresa.get("nome_fantasia") or empresa.get("razao_social") or "")[:80],
            "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_enriquecer_contato, args=(job_id, empresa, usar_ia), daemon=True).start()
    return job_id


def _run_enriquecer_contato(job_id: str, empresa: dict, usar_ia: bool) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from . import contatos_enriquecer
        _update(job_id, status="running", stage="Iniciando…")
        res = contatos_enriquecer.enriquecer(empresa, prog, usar_ia=usar_ia, abrir_ia=lambda: ai.session("contato"))
        prog.finish()
        ok = sum(1 for p in res["socios"] if p.get("verif") in ("verificado", "sua_base"))
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{ok} sócio(s) com e-mail verificado", data=res, kind="contatos")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_legal_job(cnpj: str, name: str = "") -> str:
    job_id = uuid.uuid4().hex[:12]
    from .peers import format_cnpj
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "raiox", "company": name or format_cnpj(cnpj),
            "verdict": "", "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_legal, args=(job_id, cnpj, name), daemon=True).start()
    return job_id


def _run_legal(job_id: str, cnpj: str, name: str) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from .legal import run_legal
        _update(job_id, status="running", stage="Iniciando…")
        with ai.session("raiox"):
            out = run_legal(cnpj, name, prog)
        prog.finish()
        d = out.get("data", {})
        c = d.get("counts", {})
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=f"{d.get('veredito_label','')} · Alta {c.get('alta',0)} · "
                       f"Média {c.get('media',0)} · Baixa {c.get('baixa',0)} · {out.get('searches',0)} buscas"
                       + ("" if out.get("pdf_ok") else " · (PDF indisponível, baixe o HTML)"),
                output=out.get("output"), data=d, verdict=out.get("veredito", ""),
                company=out.get("target_name", ""), kind="raiox")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def create_pe_job(funds: list[str], sectors: list[str]) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[job_id] = {
            "id": job_id, "status": "queued", "stage": "Na fila…", "detail": "",
            "progress": 0, "kind": "pedeals", "company": f"{len(funds)} fundos",
            "output": None, "data": None, "error": None,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
    threading.Thread(target=_run_pe, args=(job_id, funds, sectors), daemon=True).start()
    return job_id


def _run_pe(job_id: str, funds: list[str], sectors: list[str]) -> None:
    def on_progress(stage, detail="", pct=None):
        kw = {"status": "running", "stage": stage, "detail": detail}
        if pct is not None:
            kw["progress"] = int(pct)
        _update(job_id, **kw)

    prog = Progress(cb=on_progress)
    try:
        _begin(job_id)
        from .pe_deals import run_pe_deals
        _update(job_id, status="running", stage="Iniciando…")
        with ai.session("pedeals") as sess:
            out = run_pe_deals(funds, sectors, prog)
        prog.finish()
        try:                                           # a pesquisa entra na Base de Investidas PE (deste PC e, conferida, de todos)
            from . import pe_base
            pe_base.guardar_local(out.get("rows") or [], out.get("teses") or [])
            pe_base.contribuir(out.get("rows") or [], out.get("teses") or [], getattr(sess, "token", ""))
        except Exception:  # noqa: BLE001
            pass
        _update(job_id, status="done", stage="Concluído", progress=100,
                detail=(f"{len(out['teses'])} tese(s) · " if out.get("teses") else "") + f"{out.get('n', 0)} deals · {out.get('confirmados', 0)} c/ fonte · "
                       f"{out.get('estimados', 0)} est. · {out.get('searches', 0)} buscas web"
                       + (f" · {out.get('rodadas_ok')} de {out.get('rodadas')} rodadas" if (out.get("rodadas") or 1) > 1 else "")
                       + (f" · {out['aviso']}" if out.get("aviso") else ""),
                output=out.get("output"),
                data={"rows": out.get("rows", []), "confirmados": out.get("confirmados", 0),
                      "estimados": out.get("estimados", 0), "teses": out.get("teses", []), "pdf": out.get("pdf", "")},
                kind="pedeals")
    except Exception as e:  # noqa: BLE001
        _fail(job_id, e, prog)


def history(limit: int = 80) -> list[dict]:
    """Merge this PC's reports with the team folder (if configured). Each item is
    tagged with the analyst and whether it is mine; duplicates (a report mirrored
    to the team folder) are collapsed, preferring the local copy."""
    import socket
    from . import team_cloud
    config.ensure_dirs()
    my_host = (socket.gethostname() or "").strip().lower()   # identidade estável da máquina
    local = config.OUTPUTS_DIR.resolve()

    rows = []  # (mtime, is_local, path)
    for d in config.output_dirs():
        is_local = (d.resolve() == local)
        for p in list(d.glob("*.pptx")) + list(d.glob("*.pdf")) + list(d.glob("*.xlsx")) + list(d.glob("*.html")):
            if p.name.startswith("~$") or p.name.startswith("~"):
                continue                       # arquivo de lock/temporário do Office
            if p.suffix.lower() in (".pptx", ".html") and p.with_suffix(".pdf").exists():
                continue                       # o PDF da mesma análise substitui o PowerPoint antigo e o HTML de reserva
            try:
                rows.append((p.stat().st_mtime, is_local, p))
            except OSError:
                continue
    # newest first; on a tie the local copy wins (so it stays openable + "mine")
    rows.sort(key=lambda t: (t[0], t[1]), reverse=True)

    from . import decisao as _dec
    try:
        decisoes = _dec.mapa()                         # decisão humana (PASS / FURTHER EXPLORE) de toda a equipe
    except Exception:  # noqa: BLE001
        decisoes = {}
    items, seen = [], set()
    for mtime, is_local, p in rows:
        if p.name in seen:
            continue
        seen.add(p.name)
        meta, analyst, host, author = {}, "", "", ""
        jp = p.with_suffix(".json")
        if jp.exists():
            try:
                data = json.loads(jp.read_text(encoding="utf-8"))
                m = data.get("_meta", {})
                analyst = (m.get("analyst") or data.get("analyst") or "").strip()
                host = (m.get("host") or "").strip()
                author = m.get("author") or ""
                meta = {"verdict": data.get("verdict", ""),
                        "company": data.get("company_name", ""),
                        "project": m.get("project", ""),
                        "kind": m.get("kind", "scorecard"), "nota": m.get("prontidao"),
                        "_dec": m.get("decisao") if isinstance(m.get("decisao"), dict) else None}
            except Exception:
                pass
        if not meta.get("kind"):
            # arquivos sem sidecar (xlsx de Prospecção/Investidas PE): classifica pelo nome
            low = p.name.lower()
            if low.startswith("prospeccao"):
                meta = {"kind": "prospeccao", "company": "Prospecção"}
            elif low.startswith("enriquecido"):
                meta = {"kind": "prospeccao", "company": "Enriquecimento"}
            elif low.startswith("pe_deals"):
                meta = {"kind": "pedeals", "company": "Investidas PE"}
            elif low.startswith("qa_"):
                meta = {"kind": "qa", "company": "Q&A"}
            elif low.startswith("compradores"):
                meta = {"kind": "compradores", "company": "Lista de compradores"}
            elif low.startswith("investidores"):
                meta = {"kind": "prospeccao", "company": "Prospecção de investidores"}
            elif low.startswith("contatos"):
                meta = {"kind": "prospeccao", "company": "Contatos das empresas"}
            elif p.suffix.lower() == ".pptx":
                meta = {"kind": "scorecard"}
        # 'meu' = mesma máquina que gerou (host). As iniciais (analyst) colidem entre
        # colegas, então NÃO servem p/ isso. Relatório antigo sem host: cai no is_local.
        mine = (host.lower() == my_host) if host else is_local
        items.append({
            "file": p.name,
            "size_kb": round(p.stat().st_size / 1024),
            "modified": _dt.datetime.fromtimestamp(mtime).strftime("%d/%m/%Y %H:%M"),
            "analyst": analyst, "host": host, "mine": bool(mine),
            "author": team_cloud.author(author, host),
            "source": "local" if is_local else "equipe",
            **meta,
        })
        it = items[-1]
        dec_arq = it.pop("_dec", None)
        if it.get("kind") == "scorecard" and it.get("verdict") is not None:
            # a decisão humana vale (evento da equipe, ou gravada no arquivo); o veredito antigo do arquivo é "automático"
            if p.stem not in decisoes and dec_arq and dec_arq.get("decisao"):
                it["verdict"], it["decisao"] = dec_arq["decisao"], {**dec_arq, "auto": False}
            else:
                _dec.sobrepor(it, p.stem, decisoes, "" if (dec_arq or {}).get("decisao") else it.get("verdict", ""))
        if len(items) >= limit:
            break
    return items
