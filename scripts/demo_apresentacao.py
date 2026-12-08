# -*- coding: utf-8 -*-
"""MergeDesk em modo DEMONSTRAÇÃO, para mostrar em reunião com a tela compartilhada.

Abre o app de verdade numa janela própria, mas com uma pasta de dados separada só com empresas
fictícias (%LOCALAPPDATA%/BatisAnalyser/demo_apresentacao, montada pelo demo_setup do scratchpad).
Nada da pasta real (deals, Histórico, pipeline, licença) é lido. Licença e cota são simuladas, a
nuvem da equipe e as atualizações ficam desligadas e as análises que usariam a IA rodam simuladas:
mostram o andamento e entregam um resultado pronto (empresas fictícias), sem chamar a IA nem gastar o plano.
Na Prospecção, a busca por setor usa os setores prontos de scripts/demo_setores.py e a busca na base de verdade.
Prospecção, Investidores e Lista de compradores usam as bases públicas de verdade.

Uso: pythonw scripts/demo_apresentacao.py   (o atalho "MergeDesk - Demonstração" na Área de Trabalho)
"""
import datetime as _dt
import json
import os
import re
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

LOCAL = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser"
DATA = LOCAL / "demo_apresentacao"
if sys.stdout is None or sys.stderr is None:        # aberto pelo atalho (pythonw, sem console): o log vai para um arquivo
    _log = open(DATA / "demo.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log
os.environ["BATIS_DATA_DIR"] = str(DATA)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(Path(__file__).resolve().parent))      # demo_setores
os.chdir(ROOT)
ICO = ROOT / "assets" / "batis_icon.ico"

if not (DATA / "config.json").exists():
    import ctypes
    ctypes.windll.user32.MessageBoxW(0, "A pasta da demonstração não foi encontrada:\n" + str(DATA), "MergeDesk", 0x10)
    sys.exit(1)

from app import license as lic, ai, jobs, updater  # noqa: E402

# ------------------------------------------------------------------ licença, cota, nuvem e atualização simuladas
FAKE_LIC = {"enforced": True, "key_masked": "SFA-DEMO-****-****-****", "key": "", "machine": "NOTE-ANA", "customer": "Fundo Demonstração",
            "plan": "Fundo / Equipe", "paid_until": "2026-12-19", "phase": "em_dia", "trial": False, "ok": True, "code": "em_dia", "msg": "",
            "sales_url": "https://mergedesk.com.br/assinar", "sales_email": "contato@mergedesk.com.br", "email": "", "contact": "Ana Lima"}
FAKE_Q = {"used": 37, "limit": 115, "base": 115, "extra": 0, "override": False, "period": _dt.date.today().strftime("%Y-%m"),
          "tier": "equipe", "today": 3, "daily": 30, "weights": {"analise": 1, "raiox": 1, "transacoes": 1, "setor": 2, "pedeals": 2, "enrich": 3, "qa": 1, "receita": 1, "nicho": 1}}
lic.status = lambda *a, **k: dict(FAKE_LIC)
lic.blocked_message = lambda *a, **k: None
lic.refresh = lambda *a, **k: None
lic.start_background = lambda *a, **k: None
lic.team_keys = lambda *a, **k: {"keys": []}
ai.quota = lambda *a, **k: dict(FAKE_Q)
ai.check = lambda *a, **k: None
updater.check = lambda v, *a, **k: {"available": False, "current": v, "latest": v, "frozen": True, "channel": "servidor"}
try:
    from app import team_cloud
    for _n in ("start", "start_background", "sync", "pull", "enqueue", "sync_soon"):
        if hasattr(team_cloud, _n):
            setattr(team_cloud, _n, lambda *a, **k: None)
    team_cloud.status = lambda *a, **k: {
        "state": "pronto", "mode": "nuvem", "team": "Fundo Demonstração", "last_sync": "há 2 min", "queue": 0, "my_fp": "4F2A-91C3",
        "devices": [{"id": "d1", "person": "Ana Lima", "name": "NOTE-ANA", "status": "active", "me": True},
                    {"id": "d2", "person": "Bruno Reis", "name": "DESKTOP-BR", "status": "active"},
                    {"id": "d3", "person": "Carla Nunes", "name": "NOTE-CN", "status": "active"}]}
except Exception:
    pass

SIM = json.loads((DATA / "_demo_sim.json").read_text(encoding="utf-8"))
OUT = DATA / "outputs"
DURACAO = float(os.environ.get("SFA_DEMO_SEGUNDOS") or 4.5)   # tempo de cada análise simulada, do clique ao resultado
PRONTOS = DATA / "prontos"                                    # buscas por setor e Prospecções já feitas (voltam na hora)
PRONTOS.mkdir(exist_ok=True)


def _normal(v):
    """160000.0 e 160000 são o mesmo número (o navegador manda sem o .0): a chave não pode mudar por isso."""
    if isinstance(v, dict):
        return {str(k): _normal(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_normal(x) for x in v]
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _chave(*partes) -> str:
    import hashlib
    txt = json.dumps(_normal(partes), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(txt.encode("utf-8")).hexdigest()[:20]


def _pronto_ler(nome: str):
    try:
        return json.loads((PRONTOS / nome).read_text(encoding="utf-8"))
    except Exception:
        return None


def _pronto_gravar(nome: str, dado) -> None:
    try:
        tmp = PRONTOS / (nome + ".tmp")
        tmp.write_text(json.dumps(dado, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(PRONTOS / nome)
    except Exception:
        pass


# Prospecção: a mesma busca (mesmos filtros, mesma base) devolve na hora o resultado já calculado, com o Excel
from app import screening as _scr  # noqa: E402
_run_screening_real = _scr.run_screening


def _run_screening_pronto(parquet_path, filters, out_xlsx):
    import shutil
    # a tese em uso (conteúdo, não o id) muda a nota e a faixa: entra na chave no lugar do tese_id
    f = {k: v for k, v in (filters or {}).items() if k != "tese_id"}
    k = _chave("scr", Path(str(parquet_path)).name, f, _scr._tese())
    res, xl = _pronto_ler(f"scr_{k}.json"), PRONTOS / f"scr_{k}.xlsx"
    if res is not None and xl.exists():
        shutil.copy2(xl, out_xlsx)
        res["output"] = Path(str(out_xlsx)).name
        return res
    res = _run_screening_real(parquet_path, filters, out_xlsx)
    if Path(str(out_xlsx)).exists():
        shutil.copy2(out_xlsx, xl)
        _pronto_gravar(f"scr_{k}.json", res)
    return res


_scr.run_screening = _run_screening_pronto


def _first(pattern: str) -> str:
    f = sorted(OUT.glob(pattern))
    return f[-1].name if f else ""


# ------------------------------------------------------------------ análises simuladas (andamento + resultado pronto)
def _sim(kind: str, steps: list, done: dict, extra: dict | None = None, make=None) -> str:
    """Job simulado: mostra as etapas e entrega o resultado. `make` (opcional) monta parte do resultado no fim, na
    thread do job (busca na base, Excel, PDF), e pode levantar erro com mensagem para a tela."""
    jid = uuid.uuid4().hex[:12]
    with jobs._LOCK:
        jobs._JOBS[jid] = {"id": jid, "status": "queued", "stage": "Na fila…", "detail": "", "progress": 0, "kind": kind,
                           "company": "", "verdict": "", "output": None, "error": None,
                           "created_at": _dt.datetime.now().isoformat(timespec="seconds"), **(extra or {})}

    total = sum(s[0] for s in steps) or 1
    fator = min(1.0, DURACAO / total)                 # na reunião, tudo fica pronto em poucos segundos

    def run():
        for wait, stage, detail, pct in steps:
            for _ in range(max(1, int(wait * fator * 10))):
                if jobs._canceled(jid):
                    jobs._update(jid, status="canceled", stage="Cancelada", detail="")
                    return
                time.sleep(0.1)
            jobs._update(jid, status="running", stage=stage, detail=detail, progress=pct)
        time.sleep(0.6)
        if jobs._canceled(jid):
            return
        d = dict(done)
        if make:
            try:
                d.update(make() or {})
            except Exception as e:  # noqa: BLE001
                jobs._update(jid, status="error", stage="Erro", error=str(e) or "Não consegui montar o resultado.")
                return
        jobs._update(jid, status="done", stage="Concluído", progress=100, **d)
    threading.Thread(target=run, daemon=True).start()
    return jid


def _digitos(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def create_job(workdir, file_names, project="", sample=False, modo="compra", tese_t=None, **kw):
    names = list(file_names or [])
    first = names[0] if names else "material da empresa"
    if modo == "venda":
        return _sim("diagnostico", [
            (0.4, "Lendo o material do cliente…", first, 8), (3.5, "Olhando a empresa como um comprador…", "Notas por bloco e pontos de atenção", 34),
            (4.5, "Pesquisando o mercado e quem compra…", "Consolidação, múltiplos e compradores", 62),
            (4.5, "Montando o plano de ação…", "Tese de venda, destaques do CIM e perguntas", 88), (3.0, "Gerando o PDF…", "", 96)],
            {"kind": "diagnostico", "nota": 68, "verdict": "Pronta com ajustes", "company": "Atlas Serviços Ambientais (fictícia)",
             "project": project or "Projeto Atlas", "output": _first("Projeto_Atlas_Diagnostico_*.pdf"),
             "detail": "Prontidão 68/100 · 28 referências · 11 pesquisas web"}, {"project": project})
    out = _first("Projeto_Bremmen_*.pdf") or _first("Projeto_Bremmen_*.pptx")
    tese_nome = ((tese_t or {}).get("nome") or "").strip()
    return _sim("scorecard", [
        (0.4, "Lendo os arquivos…", f"{first} · {len(names)} arquivo(s)", 8), (3.5, "Extraindo dados financeiros…", "DRE, margens e crescimento", 24),
        (4.0, "Pesquisando o mercado brasileiro…", "Tamanho de mercado, players, regulação", 48),
        (5.0, "Montando o Scorecard e o PIM…", "20 critérios · red team · teses e riscos" + (f" · {tese_nome}" if tese_nome else ""), 74),
        (4.0, "Gerando o PDF…", "Scorecard, PIM e fontes", 95)],
        {"kind": "scorecard", "verdict": "", "company": "Bremmen Serviços (fictícia)", "project": project or "Projeto Bremmen",
         "output": out, "json": out.rsplit(".", 1)[0] + ".json", "detail": "Decisão pendente · 22 páginas · 9 pesquisas web"},
        {"project": project, "files": names})


def _radicais(texto) -> set:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    t = "".join(c if c.isalnum() else " " for c in t if not unicodedata.combining(c))
    return {w[:6] for w in t.split() if len(w) > 3 and w not in ("brasil", "para", "pequenas", "empresas", "servicos")}


def create_study_job(sector, **kw):
    """O Estudo Setorial pronto mais parecido com o setor digitado (pelo nome do setor no JSON; empate: o mais novo)."""
    words = _radicais(sector)
    estudos = []
    for jp in OUT.glob("*.json"):
        try:
            d = json.loads(jp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if (d.get("_meta") or {}).get("kind") == "setor" and jp.with_suffix(".pdf").exists():
            nome = d.get("company_name") or ""
            estudos.append((len(words & _radicais(nome)), jp.stat().st_mtime, jp.with_suffix(".pdf").name, nome))
    estudos.sort(reverse=True)
    best, title = (estudos[0][2], estudos[0][3] or sector) if estudos else ("", sector)
    return _sim("setor", [
        (0.4, "Planejando a pesquisa…", title, 6), (3.5, "Pesquisando fontes públicas…", "IBGE, agências reguladoras, associações, imprensa", 30),
        (4.5, "Analisando mercado e concorrência…", "Tamanho, players, M&A, cinco forças", 58),
        (4.5, "Escrevendo o relatório…", "13 seções com tabelas e fontes", 82), (3.0, "Gerando o PDF padronizado…", "", 96)],
        {"kind": "setor", "company": title, "output": best, "detail": "24 pesquisas web"}, {"company": title})


def create_qa_job(file, **kw):
    n = SIM.get("qa_n") or 45
    return _sim("qa", [(0.4, "Relendo a análise e os documentos…", "", 20), (2.5, "Escrevendo as perguntas por tópico…", "", 70)],
                {"kind": "qa", "output": _first("QA_*.xlsx"), "company": "Bremmen Serviços (fictícia)", "project": "Projeto Bremmen",
                 "detail": f"{n} perguntas em 10 tópicos · com os documentos originais"}, {"source": file})


def create_tx_job(cnpj, name="", revenue=None, ebitda=None, **kw):
    e = (SIM.get("peers_todos") or {}).get(_digitos(cnpj)) or {"data": SIM["peers"], "arquivo": _first("Transacoes_Bremmen_*.pdf")}
    d = e["data"]
    return _sim("transacoes", [
        (0.4, "Identificando a empresa pelo CNPJ…", "Atividade, porte e região", 10), (3.5, "Buscando transações no Brasil…", "Imprensa, fatos relevantes e releases", 36),
        (4.0, "Buscando transações nas Américas e na Europa…", "Múltiplos divulgados, com fonte", 64),
        (3.5, "Comparando com as listadas e o Damodaran…", "Valuation implícito por região", 90)],
        {"kind": "transacoes", "data": d, "company": d["target"]["razao_social"], "output": e["arquivo"],
         "detail": f"{len(d['transactions'])} transações · 3 regiões · 26 buscas web"}, {"company": name or d["target"]["razao_social"]})


def create_legal_job(cnpj, name="", **kw):
    e = (SIM.get("legal_todos") or {}).get(_digitos(cnpj)) or {"data": SIM["legal"], "arquivo": _first("Bremmen_RaioX_*.pdf")}
    d = e["data"]
    c = d.get("counts") or {}
    return _sim("raiox", [
        (0.4, "Identificando empresa e sócios…", "Receita Federal · QSA", 10), (3.0, "Consultando bases oficiais…", "CGU, TCU, PGFN, IBAMA e MTE", 24),
        (3.5, "Varrendo passivos fiscais e trabalhistas…", "Processos, dívida ativa, CEIS/CNEP", 44),
        (4.0, "Checando cível, protestos e ambiental…", "Fonte e processo em cada achado", 68), (3.5, "Cruzando sanções, PEP e reputação…", "Sócios e empresa", 90)],
        {"kind": "raiox", "data": d, "verdict": d.get("veredito") or "atencao", "company": d["target"]["razao_social"], "output": e["arquivo"],
         "detail": f"{d.get('veredito_label', '')} · Alta {c.get('alta', 0)} · Média {c.get('media', 0)} · Baixa {c.get('baixa', 0)} · 31 buscas"})


# ---------- Prospecção: busca por setor (a lista dos setores prontos faz o papel da IA; a busca na base é a de verdade)
def create_nicho_job(setor, exemplo="", **kw):
    import demo_setores
    s = demo_setores.escolher(f"{setor} {exemplo}") or demo_setores.generico(setor, ROOT / "static" / "data" / "cnae_busca.json")

    def make():
        from app import config
        base = config.screening_base_path()
        k = _chave("nicho", Path(str(base)).name, s, re.sub(r"\s+", " ", str(exemplo or "").strip().lower()))
        pronto = _pronto_ler(f"nicho_{k}.json")
        if pronto:
            return pronto
        r = _make_nicho(base)
        _pronto_gravar(f"nicho_{k}.json", r)
        return r

    def _make_nicho(base):
        from app import busca_peers, nicho_ia
        ex_base = None
        if exemplo and busca_peers.cnpj_basico(exemplo):
            ex_base = busca_peers.exemplo_por_cnpj(base, exemplo)
            if not ex_base:
                raise RuntimeError("Não achei esse CNPJ na base de empresas. Confira o número ou escreva o nome da empresa.")
        regra = dict(s["receita"], fontes=[], obs=demo_setores.OBS) if s.get("receita") else None
        raw = {"resumo": s["resumo"], "fora": s["nao_e"], "empresas": [dict(e) for e in s["empresas"]], "termos_nome": s["termos_nome"],
               "excluir": s["excluir"], "cnaes": s["cnaes"], "receita": regra}
        res = nicho_ia.parse(json.dumps(raw, ensure_ascii=False), "", setor, exemplo)
        res["buscas"] = 0
        empresas = busca_peers.preparar(res["empresas"])
        if ex_base:
            empresas.insert(0, {"nome": ex_base.get("nome_fantasia") or ex_base["razao_social"], "razao_social": ex_base["razao_social"],
                                "site": "", "uf": ex_base.get("uf") or "", "cnpj": ex_base["cnpj"], "exemplo": True,
                                "_basico": ex_base["cnpj"][:8], "_dominio": ""})
        loc = busca_peers.localizar(base, empresas, [c["codigo"] for c in res["cnaes"]], res["termos"], res["excluir"])
        res.pop("empresas", None)
        res.update(loc)
        if not loc["achadas"] and not loc["por_termo"]:
            raise RuntimeError("Na demonstração, a busca por setor vem pronta para: squads e fábricas de software, controle de pragas, "
                               "manutenção de elevadores, laboratórios de análises clínicas, software de gestão (ERP) e segurança "
                               "eletrônica. Para outro setor, use “Buscar por CNAE e filtros da tese”.")
        return {"data": {"peers": res}, "detail": f"{len(loc['achadas'])} na base · {len(loc['fora'])} fora · {len(loc['por_termo'])} pelo nome"}

    return _sim("nicho", [
        (0.4, "Entendendo o setor…", setor, 8), (3.0, "Listando as empresas do setor…", "Associações, rankings, sites e imprensa", 34),
        (3.0, "Pesquisando a régua de faturamento do setor…", "Faturamento por funcionário e margem EBITDA", 56),
        (1.5, "Organizando a lista de empresas…", "", 66), (0.5, "Procurando cada empresa na base da Receita…", "", 80)],
        {"kind": "nicho"}, {"company": str(setor)[:80]}, make)


# ---------- Prospecção: faturamento de uma empresa (botão "Pesquisar com IA")
_UN = {"mil": 1e3, "mi": 1e6, "bi": 1e9}


def _faixa_de(txt):
    """Lê a faixa que a Prospecção mostra ("R$ 5 a 12 mi", "R$ 800 mil a R$ 1,2 mi", "acima de R$ 10 mi")."""
    t = str(txt or "").lower().replace(".", "")
    nums = re.findall(r"(\d+(?:,\d+)?)\s*(mil|mi|bi)?\b", t)
    if not nums:
        return None
    vals, unid = [], None
    for num, u in reversed(nums):                       # "5 a 12 mi": o 5 herda o "mi" do número seguinte
        unid = u or unid
        if not unid:
            return None
        vals.insert(0, float(num.replace(",", ".")) * _UN[unid])
    if "acima" in t:
        return vals[0], vals[0] * 2
    if "até" in t or "ate " in t:
        return vals[-1] / 2, vals[-1]
    return (vals[0], vals[-1]) if len(vals) > 1 else (vals[0] / 1.3, vals[0] * 1.3)


def create_receita_job(empresa, **kw):
    from app import receita_ia
    nome = str(empresa.get("nome_fantasia") or empresa.get("razao_social") or "")[:80]
    lo, hi = _faixa_de(empresa.get("rx_txt")) or (8e6, 20e6)
    c = (lo * hi) ** 0.5
    arred = lambda v: round(v, -5) if v >= 1e6 else round(v, -4)  # noqa: E731
    res = {"tipo": "calculado", "min": arred(c / 1.3), "max": arred(c * 1.3), "conf": "média", "ano": None, "fontes": [],
           "metodo": "demonstração: faixa da Prospecção refinada pela régua do setor, sem pesquisa na web (no app, a IA "
                     "procura um número publicado e mostra a fonte)",
           "funcionarios": "", "confirmada": True}
    return _sim("receita", [
        (0.4, "Procurando um número publicado…", "Notícias, rankings e site da empresa", 20),
        (3.0, "Calculando por funcionários e unidades…", "Régua do setor", 60), (1.5, "Conferindo a faixa…", "", 88)],
        {"kind": "receita", "detail": "calculado", "data": {"resultado": res, "estimativa": receita_ia.estimativa(res)}},
        {"company": nome})


# ---------- Prospecção: enriquecimento da shortlist (dados da Receita; nada inventado sobre as empresas reais)
def create_enrich_job(companies, **kw):
    lista = list(companies or [])[:60]

    def make():
        from app import enrich
        info = []
        for c in lista:
            socios = str(c.get("socios") or "")
            primeiro = re.split(r"[;,|\n]", socios)[0].strip() if socios else ""
            setor = str(c.get("setor") or "").strip()
            cidade = str(c.get("municipio") or c.get("cidade") or "").strip().title()
            info.append({"cnpj": c.get("cnpj", ""), "decisor": (primeiro + " (sócio no QSA da Receita)") if primeiro else "",
                         "site": str(c.get("site") or ""), "funcionarios_faixa": str(c.get("li_size") or "") or "n/d",
                         "funcionarios_fonte": "LinkedIn (base do app)" if c.get("li_size") else "",
                         "ma_status": "não pesquisado na demonstração", "divida_status": "não pesquisado na demonstração",
                         "abordagem": ("Contato direto com " + (primeiro.split(" ")[0].title() if primeiro else "o sócio")
                                       + ": apresentar o fundo como comprador de longo prazo"
                                       + (f" de empresas de {setor.lower()}" if setor else "")
                                       + (f" em {cidade}" if cidade else "") + " e perguntar sobre sucessão e planos dos sócios.")})
        rows = enrich.parse_enrichment(json.dumps({"empresas": info}, ensure_ascii=False), "", lista)
        out = OUT / "Enriquecido_20261121_141200.xlsx"
        enrich.write_xlsx(rows, str(out))
        return {"output": out.name, "data": {"rows": rows}, "detail": f"{len(rows)} empresas · dados da Receita (demonstração)"}

    return _sim("enrich", [
        (0.4, "Preparando a shortlist…", f"{len(lista)} empresas", 8), (3.5, "Procurando sites e decisores…", "Receita, sites e LinkedIn", 40),
        (3.5, "Checando M&A e dívidas…", "Imprensa e bases públicas", 72), (1.5, "Montando a planilha…", "", 92)],
        {"kind": "enrich"}, {"company": f"{len(lista)} empresas"}, make)


# ---------- Investidas PE: deals e teses (investidas e histórias fictícias, marcadas como exemplo)
_PE_EMPRESAS = ["Alfa", "Beta", "Gama", "Delta", "Épsilon", "Zeta", "Eta", "Teta", "Iota", "Kapa", "Lambda", "Sigma"]


def _pe_dados(funds: list, setores: list) -> dict:
    deals, teses, k = [], [], 0
    for i, f in enumerate(funds):
        for j in range(3):
            st = setores[(i + j) % len(setores)]
            nome = f"Empresa {_PE_EMPRESAS[k % len(_PE_EMPRESAS)]} {k // len(_PE_EMPRESAS) + 1} (fictícia)"
            k += 1
            deals.append({"sponsor": f, "deal": nome, "investida": nome, "setor": st, "subsetor": f"{st} · exemplo",
                          "site": None, "descricao": "Investida fictícia, criada só para a demonstração.",
                          "data_aquisicao": f"{(i + j) % 12 + 1:02d}/{2018 + (i * 2 + j) % 7}",
                          "status": ["Ativo no portfólio", "Exited", "Ativo no portfólio"][j],
                          "data_exit": "06/2025" if j == 1 else None, "fonte": "estimativa", "estimado": True})
        if i < 3:
            st = setores[i % len(setores)]
            plat = f"Plataforma {_PE_EMPRESAS[i]} (fictícia)"

            def E(t):
                return {"texto": t, "fonte": "estimativa"}
            teses.append({
                "sponsor": f, "setor": st, "plataforma": plat,
                "titulo": f"Exemplo fictício · buy-and-build em {st.lower()}",
                "resumo": (f"Tese ilustrativa da demonstração: compra de uma líder regional em {st.lower()} com receita recorrente, "
                           "quatro add-ons em cinco anos, expansão para duas novas regiões e saída para um estratégico. "
                           "No app, cada fato vem da pesquisa, com a fonte."),
                "perfil_gestora": "No app, aqui entra o perfil da gestora (especialidade, fundo usado, por que entrou no setor), com fonte.",
                "tese": ("Setor fragmentado, com contratos recorrentes e pouca profissionalização; a plataforma ganha escala em "
                         "compras, tecnologia e gestão, e os add-ons entram a múltiplos menores que o da saída."),
                "fases": [{"periodo": "Ano 1", "titulo": "Comprar a plataforma",
                           "itens": [E(f"Aquisição de 70% da {plat}, líder regional, com os fundadores mantendo 30%."),
                                     E("Novo diretor financeiro e sistema de gestão implantados nos primeiros 6 meses.")]},
                          {"periodo": "Anos 2-3", "titulo": "Consolidar o nicho",
                           "itens": [E("Três add-ons menores na mesma região, integrados à operação da plataforma."),
                                     E("Centralização de compras e de atendimento.")]},
                          {"periodo": "Anos 3-4", "titulo": "Expansão geográfica",
                           "itens": [E("Entrada em duas novas regiões com um add-on em cada uma.")]},
                          {"periodo": "Ano 5", "titulo": "Saída", "itens": [E("Venda para um estratégico do setor.")]}],
                "numeros": [{"rotulo": "EV da plataforma (exemplo)", "valor": "R$ 180 mi · 7,5x EBITDA", "fonte": "estimativa"},
                            {"rotulo": "Múltiplo médio dos add-ons (exemplo)", "valor": "5,0x EBITDA", "fonte": "estimativa"},
                            {"rotulo": "EV na saída (exemplo)", "valor": "R$ 620 mi · 10,5x EBITDA", "fonte": "estimativa"}],
                "alavancas": ["M&A de add-ons a múltiplos menores", "expansão geográfica", "preço e mix de contratos", "gestão profissional"],
                "situacao": E("Exemplo fictício: saída para um estratégico no ano 5."),
                "riscos": ["integração dos add-ons", "dependência dos fundadores", "competição por ativos encarecendo os add-ons"],
                "brasil": [f"No Brasil, {st.lower()} também é fragmentado; a plataforma seria uma líder regional do Sul ou Sudeste.",
                           "Juros mais altos pedem menos dívida na compra e mais caixa próprio nos add-ons."]})
    return {"deals": deals, "teses": teses}


def create_pe_job(funds, sectors, **kw):
    fundos = [f for f in (funds or []) if str(f).strip()][:8] or ["Gestora Exemplo (fictícia)"]
    setores = [s for s in (sectors or []) if str(s).strip()] or ["Saúde", "Tecnologia", "Serviços"]

    def make():
        from app import pe_deals
        from app.report import build_report
        bruto = json.dumps(_pe_dados(fundos, setores), ensure_ascii=False)
        rows = pe_deals.parse_deals(bruto, "", fundos, setores)
        teses = pe_deals.parse_teses(bruto, "", fundos)
        stamp = "20261120_141200"
        date = _dt.datetime.now().strftime("%d/%m/%Y")
        meta = {"date": date, "funds_txt": ", ".join(fundos), "sectors_txt": ", ".join(setores), "searches": 0}
        out = OUT / f"PE_Deals_{stamp}.xlsx"
        pe_deals.write_xlsx(rows, meta, str(out), teses)
        pdf = ""
        try:
            rep = build_report("Teses de PE · " + ", ".join(setores), date, pe_deals.teses_markdown(teses, meta), "Teses_PE", stamp,
                               eyebrow="Investidas PE", subtitle=f"{len(teses)} tese(s) · {len(fundos)} fundo(s) · exemplo fictício",
                               kind="pedeals")
            pdf = rep.get("pdf") or ""
        except Exception:  # noqa: BLE001
            pdf = ""
        return {"output": out.name, "data": {"rows": rows, "confirmados": 0, "estimados": len(rows), "teses": teses, "pdf": pdf},
                "detail": f"{len(teses)} tese(s) · {len(rows)} deals (investidas fictícias, demonstração)"}

    return _sim("pedeals", [(0.4, "Lendo o portfólio das gestoras…", ", ".join(fundos)[:120], 12),
                            (3.5, "Pesquisando os deals de cada fundo…", "Portfólio oficial, releases e imprensa", 40),
                            (3.5, "Contando as teses de cada plataforma…", "Fases, números e alavancas", 72),
                            (2.0, "Montando a planilha e o relatório…", "", 92)],
                {"kind": "pedeals"}, {"company": f"{len(fundos)} fundos"}, make)


# ---------- Prospecção: contatos das empresas da lista (canais públicos de verdade; a mesma lista volta pronta)
_create_contatos_real = jobs.create_contatos_job


def create_contatos_job(empresas, **kw):
    import shutil
    cnpjs = sorted({_digitos((e or {}).get("cnpj")) for e in empresas or []})
    k = _chave("contatos", cnpjs)
    pronto, xl = _pronto_ler(f"contatos_{k}.json"), PRONTOS / f"contatos_{k}.xlsx"
    n = len(cnpjs)
    if pronto and xl.exists():
        def make():
            out = f"Contatos_{_dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"
            shutil.copy2(xl, OUT / out)
            return {"data": {"rows": pronto["rows"]}, "output": out, "detail": pronto.get("detail", "")}
        passos = [(0.6, f"Buscando contatos: {n * f // 4} de {n}…", "", 25 * f) for f in (1, 2, 3, 4)]
        return _sim("contatos", passos, {"kind": "contatos"}, {"company": f"{n} empresas"}, make)
    jid = _create_contatos_real(empresas)

    def guardar():                                  # a primeira busca é a de verdade; ao terminar, fica pronta
        while True:
            time.sleep(2)
            j = jobs._JOBS.get(jid) or {}
            if j.get("status") in ("error", "canceled") or not j:
                return
            if j.get("status") == "done":
                src = OUT / str(j.get("output") or "")
                if src.is_file() and (j.get("data") or {}).get("rows") is not None:
                    shutil.copy2(src, xl)
                    _pronto_gravar(f"contatos_{k}.json", {"rows": j["data"]["rows"], "detail": j.get("detail", "")})
                return
    threading.Thread(target=guardar, daemon=True).start()
    return jid


for _n, _f in (("create_job", create_job), ("create_study_job", create_study_job), ("create_qa_job", create_qa_job),
               ("create_tx_job", create_tx_job), ("create_legal_job", create_legal_job), ("create_pe_job", create_pe_job),
               ("create_enrich_job", create_enrich_job), ("create_nicho_job", create_nicho_job),
               ("create_receita_job", create_receita_job), ("create_contatos_job", create_contatos_job)):
    setattr(jobs, _n, _f)

# ------------------------------------------------------------------ servidor + checagem rápida (Raio-X) simulada
from app.main import app as fastapi_app  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402


@fastapi_app.middleware("http")
async def _demo_routes(request, call_next):
    if request.url.path == "/api/govcheck":
        return JSONResponse(SIM["gov"])
    return await call_next(request)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    import uvicorn
    port = int(os.environ.get("SFA_DEMO_PORT") or 0) or _free_port()
    threading.Thread(target=lambda: uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="warning", access_log=False),
                     daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    import urllib.request
    for _ in range(120):
        try:
            urllib.request.urlopen(url + "/api/license", timeout=1).read()
            break
        except Exception:
            time.sleep(0.25)
    if os.environ.get("SFA_DEMO_NO_WINDOW"):                  # teste automático: só o servidor
        print(url, flush=True)
        while True:
            time.sleep(3600)
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MergeDesk.Demonstracao")
    except Exception:
        pass
    import webview
    win = webview.create_window("MergeDesk", url, width=1360, height=880, min_size=(940, 660))

    def _icon():
        try:
            import ctypes
            hwnd = int(str(win.native.Handle.ToInt64()))
            for big, size in ((1, 32), (0, 16)):
                h = ctypes.windll.user32.LoadImageW(None, str(ICO), 1, size, size, 0x10)
                ctypes.windll.user32.SendMessageW(hwnd, 0x80, big, h)
        except Exception:
            pass
    try:
        win.events.shown += _icon
    except Exception:
        pass
    webview.start()


if __name__ == "__main__":
    main()
