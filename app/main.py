"""MergeDesk desktop app (FastAPI backend).

The brain runs through the local Claude Code engine (the user's Claude
subscription) - no paid API key required.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import config, jobs, claude_cli, screening, ai
from . import license as lic
from .extract import SUPPORTED_EXTS
from . import __version__

config.ensure_dirs()

app = FastAPI(title="MergeDesk")
BASE = config.RESOURCE_DIR
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE / "templates"))

# ------------------------------------------------------------------ licença (mensalidade)
# Rotas que rodam análises: bloqueadas se a licença não estiver ativa. Histórico, relatórios
# já gerados e configurações continuam acessíveis.
_LICENSED_POSTS = ("/api/analyze", "/api/study", "/api/transactions", "/api/legal", "/api/screening/run",
                   "/api/investors/update", "/api/investors/search", "/api/investors/export",
                   "/api/buyers/search", "/api/buyers/export", "/api/qa", "/api/analysis/pdf",
                   "/api/enrich", "/api/pe/run", "/api/govcheck", "/api/peers/buscar",
                   "/api/pebase/search", "/api/pebase/export")


@app.middleware("http")
async def _license_gate(request: Request, call_next):
    if request.method == "POST" and request.url.path in _LICENSED_POSTS:
        msg = lic.blocked_message()
        if msg:
            return JSONResponse({"detail": msg, "license_blocked": True}, status_code=402)
    return await call_next(request)


@app.get("/api/license")
def license_status():
    return lic.status()


@app.post("/api/license/activate")
def license_activate(payload: dict):
    r = lic.activate(payload.get("key") or "")
    if not r.get("ok"):
        raise HTTPException(400, r.get("error") or "Não foi possível ativar.")
    return r["status"]


@app.post("/api/license/trial/codigo")
def license_trial_code(payload: dict):
    """1º passo do teste grátis: o servidor manda um código para o e-mail informado."""
    r = lic.request_trial_code(payload.get("name") or "", payload.get("email") or "", payload.get("fund") or "")
    if not r.get("ok"):
        raise HTTPException(429 if r.get("status_code") == 429 else 400, r.get("error") or "Não foi possível enviar o código.")
    return {"code_sent": r.get("code_sent", False)}


@app.post("/api/license/trial")
def license_trial(payload: dict):
    r = lic.start_trial(payload.get("name") or "", payload.get("email") or "", payload.get("fund") or "",
                        str(payload.get("code") or ""))
    if not r.get("ok"):
        raise HTTPException(400, r.get("error") or "Não foi possível iniciar o teste.")
    return {**r["status"], "existing": r.get("existing", False)}


@app.post("/api/data-dir/open")
def open_data_dir():
    """Abre no Explorer a pasta onde ficam os dados do app neste computador (LGPD: o usuário controla os próprios dados)."""
    config.ensure_dirs()
    try:
        os.startfile(str(config.DATA_DIR))  # noqa: S606
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Não consegui abrir a pasta: {e}")
    return {"ok": True, "path": str(config.DATA_DIR)}


@app.post("/api/open-url")
def open_url(payload: dict):
    url = str(payload.get("url") or "").strip()
    if not re.match(r"^(https?://|mailto:)[^\s\"'<>]+$", url):
        raise HTTPException(400, "Endereço inválido.")
    try:
        os.startfile(url)  # noqa: S606 (links do próprio app: assinar / e-mail de vendas)
    except Exception:
        import webbrowser
        webbrowser.open(url)
    return {"ok": True}


@app.get("/api/license/offer")
def license_offer():
    return lic.offer() or {}


@app.post("/api/license/checkout")
def license_checkout(payload: dict):
    r = lic.checkout(payload.get("plan") or "", payload.get("cycle") or "mensal", payload.get("cpfCnpj") or "",
                     payload.get("name") or "", payload.get("fund") or "", payload.get("email") or "",
                     payload.get("method") or "pix")
    if not r.get("ok"):
        raise HTTPException(400, r.get("error") or "Não foi possível gerar a cobrança.")
    return r


@app.get("/api/license/keys")
def license_keys():
    return lic.team_keys()


@app.post("/api/license/check")
def license_check():
    lic.refresh(force=True)
    return lic.status()


lic.start_background()
try:
    from . import team_cloud
    team_cloud.start_background()
except Exception:  # noqa: BLE001
    pass


@app.get("/")
def index(request: Request):
    cfg = config.load_config()
    return templates.TemplateResponse(request, "index.html", {
        "version": __version__,
        "theme": "dark" if cfg.get("ui_theme") == "dark" else "light",
        "supported": ", ".join(sorted(e.lstrip(".") for e in SUPPORTED_EXTS)),
    })


_PRO_CACHE = {"t": 0.0, "v": None}


def _pro_probe(force: bool = False) -> dict:
    import time as _t
    now = _t.time()
    if not force and _PRO_CACHE["v"] is not None and now - _PRO_CACHE["t"] < 45:
        return _PRO_CACHE["v"]
    v = claude_cli.probe()
    _PRO_CACHE["t"], _PRO_CACHE["v"] = now, v
    return v


def _ai_gate(kind: str) -> None:
    """Antes de enfileirar uma tarefa de IA: uma por vez no computador, cota do plano e limite do dia (sem internet, deixa seguir)."""
    em_uso = ai.ocupada()
    if em_uso:
        raise HTTPException(409, em_uso)
    msg = ai.check(kind)
    if msg:
        raise HTTPException(402, msg)


@app.get("/api/engine")
def engine_status():
    """Selo do topo: IA incluída no plano e quantas análises do mês já foram usadas."""
    q = ai.quota()
    if not q:
        return {"mode": "ia", "ready": True, "label": "Análises", "detail": "", "quota": None}
    used, limit = int(q.get("used") or 0), int(q.get("limit") or 0)
    trial = q.get("tier") == "trial"
    label = (f"Teste · {max(0, limit - used)} de {limit}" if trial else f"Análises · {used} de {limit}")
    detail = ("" if used < limit else
              ("As análises do teste grátis acabaram." if trial else "As análises do plano neste mês acabaram."))
    return {"mode": "ia", "ready": used < limit, "label": label, "detail": detail, "quota": q}


@app.post("/api/engine/detect")
def engine_detect():
    """Procura o claude.exe (motor) sozinho, grava o caminho e confere o login."""
    path = claude_cli.find_engine(ignore_override=True)
    # volta para o modo automático (não fixa o caminho com a versão: ele muda a cada atualização)
    config.save_config({"engine_path": ""})
    if not path:
        return {"found": False, "path": "", "logged_in": False,
                "detail": "Não encontrei o Claude Code. Abra o app do Claude Desktop uma vez e tente de novo."}
    _PRO_CACHE["t"] = 0.0
    p = claude_cli.probe(path)
    return {"found": True, "path": path, "version": p.get("version", ""),
            "logged_in": bool(p.get("logged_in")), "detail": p.get("detail", "")}


@app.post("/api/login/start")
def login_start():
    """Begin the in-app login: open the browser and return the auth URL.
    The user pastes the code back via /api/login/code (no cmd window)."""
    try:
        return claude_cli.login_start()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, str(e))


@app.post("/api/login/open")
def login_open():
    """Re-open the auth URL in the default browser (fallback button)."""
    return {"ok": claude_cli.login_open()}


@app.post("/api/login/code")
def login_code(payload: dict):
    """Submit the pasted code to finish login."""
    try:
        res = claude_cli.login_submit(payload.get("code", ""))
        _PRO_CACHE["t"] = 0.0
        return res
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@app.post("/api/theme")
def set_theme(payload: dict):
    """Modo noturno: guarda a escolha para a próxima abertura já vir no tema certo (sem piscar)."""
    theme = "dark" if (payload or {}).get("theme") == "dark" else "light"
    config.save_config({"ui_theme": theme})
    return {"ok": True, "theme": theme}


@app.post("/api/decisao")
def decisao_registrar(payload: dict):
    """Decisão humana sobre a Análise: PASS ou FURTHER EXPLORE (vazio = voltar para pendente), com comentário."""
    from . import decisao
    p = payload or {}
    try:
        return decisao.decidir(str(p.get("arquivo") or p.get("ref") or ""), str(p.get("decisao") or ""), str(p.get("nota") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/revisao")
def revisao_estado(arquivo: str = ""):
    """Janela "Revisar o Scorecard": cada critério com a resposta da IA, a atual, a justificativa e a regra."""
    from . import ajustes
    try:
        return ajustes.estado(arquivo)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/ajustes")
def revisao_ajustar(payload: dict):
    """Ajustes do comitê no Scorecard: [{criterio, resposta (Y, N, ? ou "" = voltar à IA), nota}]. Refaz o PDF."""
    from . import ajustes
    p = payload or {}
    try:
        return ajustes.ajustar(str(p.get("arquivo") or p.get("ref") or ""),
                               p.get("itens") if isinstance(p.get("itens"), list) else [])
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/modelo")
def modelo_get():
    """Config › Modelo dos relatórios: o modelo em uso (pessoal, do fundo ou o padrão) e as opções."""
    from . import modelo
    return modelo.estado()


@app.post("/api/modelo")
def modelo_post(payload: dict):
    """Salva o modelo: nivel "pessoal" (só este computador) ou "fundo" (toda a equipe)."""
    from . import modelo
    p = payload or {}
    try:
        return modelo.salvar(p.get("modelo") if isinstance(p.get("modelo"), dict) else {}, str(p.get("nivel") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/modelo/remover")
def modelo_remover(payload: dict):
    from . import modelo
    try:
        return modelo.remover(str((payload or {}).get("nivel") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/modelo/arquivo")
def modelo_arquivo(payload: dict):
    """Confere e ajusta um logo, arte de capa ou fonte escolhidos na tela (ainda sem salvar o modelo)."""
    from . import modelo
    p = payload or {}
    try:
        return modelo.preparar_arquivo(str(p.get("tipo") or ""), str(p.get("nome") or ""), str(p.get("data") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/modelo/powerpoint")
def modelo_ppt_estado():
    """Se o PowerPoint do modelo existe e quando foi salvo (a tela confere de tempos em tempos e relê ao mudar)."""
    from . import modelo_pptx
    return modelo_pptx.estado()


@app.post("/api/modelo/powerpoint")
def modelo_ppt_gerar(payload: dict):
    """Monta o PowerPoint editável com o modelo da tela. A tela abre pelo /api/open (na web, baixa)."""
    from . import modelo_pptx
    p = (payload or {}).get("modelo")
    antes = modelo_pptx.estado()["mtime"]
    modelo_pptx.gerar(p if isinstance(p, dict) else {}, recomecar=bool((payload or {}).get("recomecar")))
    e = modelo_pptx.estado()
    return {**e, "trocado": e["mtime"] != antes, "avisos": list(modelo_pptx.AVISOS_GERAR)}


@app.post("/api/modelo/powerpoint/ler")
def modelo_ppt_ler(payload: dict):
    """Lê o PowerPoint salvo (o do modelo ou um enviado) e devolve um rascunho para a tela, sem salvar. Sem IA."""
    from . import modelo, modelo_pptx
    p = payload or {}
    try:
        dados = modelo._bytes_de(str(p["data"])) if p.get("data") else None
        if dados is not None and len(dados) > 40 * 1024 * 1024:
            raise ValueError("Arquivo grande demais (máximo de 40 MB).")
        campos, avisos = modelo_pptx.ler(dados)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # sem "ppt": o PowerPoint não desenhou os slides agora (a tela mantém o desenho que tinha e oferece ler de novo)
    return {"campos": campos, "avisos": avisos, "desenho_falhou": "ppt" not in campos, **modelo_pptx.estado()}


@app.post("/api/modelo/exemplo")
def modelo_exemplo(payload: dict):
    """PDF de exemplo com o modelo que está na tela (mesmo sem salvar). Não usa IA nem cota."""
    from . import modelo
    try:
        return {"arquivo": modelo.exemplo((payload or {}).get("modelo") or {})}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/settings")
def get_settings():
    cfg = config.load_config()
    return {      # IA incluída: sem modo, modelo, chave ou motor para configurar
        "analyst_initials": cfg.get("analyst_initials"),
        "team_dir": cfg.get("team_dir", ""),
        "user_name": config.user_name(),
        "ev_multiple": config.ev_multiple(),   # o da tese em uso (cada tese tem o seu: Config › Tese do fundo)
        "lado": config.lado(),
        "boutique_nome": cfg.get("boutique_nome", ""), "fee_padrao": cfg.get("fee_padrao", ""),
        "retainer_padrao": cfg.get("retainer_padrao", ""),
        "has_license": bool(cfg.get("license_key")),
        "masked_license": (f"{cfg['license_key'][:4]}…{cfg['license_key'][-3:]}"
                           if len(cfg.get("license_key") or "") > 10 else ("••••" if cfg.get("license_key") else "")),
        "update_url": cfg.get("update_url", ""),
        "has_transparencia_key": bool(cfg.get("transparencia_api_key")),
        "masked_transparencia_key": (
            f"{cfg['transparencia_api_key'][:4]}…{cfg['transparencia_api_key'][-4:]}"
            if len(cfg.get("transparencia_api_key") or "") > 10 else
            ("••••" if cfg.get("transparencia_api_key") else "")),
    }


@app.get("/api/tese")
def get_tese(id: str = ""):
    """Tese do fundo (Config › Tese do fundo) + os perfis prontos para a tela preencher. id: qual das teses abrir."""
    from . import tese
    ls = tese.lista()
    tid = id if any(x["id"] == id for x in ls["teses"]) else ls["ativa"]
    t = tese.get(tid) or tese.current()
    return {"id": tid, "ativa": ls["ativa"], "teses": ls["teses"], "max_teses": tese.MAX_TESES, "tese": t,
            "prospeccao": tese.filtros_prospeccao(t), "prospeccao_salva": bool(t.get("prospeccao")), "perfis": {k: {"nome": v["nome"], "tese": tese.preset(k)} for k, v in tese.PERFIS.items()},
            "ufs": tese.UFS, "flags": tese.flag_labels(t), "rotulos": tese.rotulos_proprios(t), "max_proprios": tese.MAX_PROPRIOS,
            "proprios": {"tipos": tese.TIPOS_PROPRIOS, "moedas": tese.UNIDADES_MOEDA, "prazos": list(tese.UNIDADES_PRAZO),
                         "periodos": tese.PERIODOS, "max_nome": tese.MAX_NOME_PROPRIO, "max_como": tese.MAX_COMO_PROPRIO,
                         "prontos": tese.criterios_prontos()},
            "reguas_padrao": tese.reguas_padrao(), "max_regua": tese.MAX_REGUA,
            "resumo": tese.summary(t), "padrao": tese.is_default(t)}


@app.post("/api/tese")
async def post_tese(payload: dict):
    from . import tese
    try:
        t = tese.save(payload.get("tese") if isinstance(payload.get("tese"), dict) else payload,
                      str(payload.get("id") or "") or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    ls = tese.lista()
    return {"tese": t, "flags": tese.flag_labels(t), "rotulos": tese.rotulos_proprios(t), "resumo": tese.summary(t),
            "padrao": tese.is_default(t), "teses": ls["teses"], "ativa": ls["ativa"]}


@app.post("/api/tese/prospeccao")
async def post_tese_prospeccao(payload: dict):
    """Guarda na tese os filtros que estão na tela da Prospecção (CNAEs, estados, faturamento, perfil, riscos...)."""
    from . import tese
    p = payload or {}
    try:
        f = tese.salvar_prospeccao(str(p.get("id") or "") or None, p.get("filtros") if isinstance(p.get("filtros"), dict) else {})
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"prospeccao": f}


@app.post("/api/tese/acao")
async def post_tese_acao(payload: dict):
    """Várias teses: nova (cópia da aberta), renomear, usar nas análises (ativar) e excluir."""
    from . import tese
    p = payload or {}
    acao, tid = str(p.get("acao") or ""), str(p.get("id") or "")
    try:
        if acao == "nova":
            tid = tese.nova(p.get("nome"), tid or None)
        elif acao == "renomear":
            tese.renomear(tid, p.get("nome"))
        elif acao == "ativar":
            tese.ativar(tid)
        elif acao == "excluir":
            tese.excluir(tid)
            tid = ""
        else:
            raise ValueError("Ação desconhecida.")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": tid, **tese.lista()}


@app.post("/api/settings")
async def post_settings(payload: dict):
    # save only (no slow probe here, so it returns instantly)
    updates = {}
    if payload.get("analyst_initials"):
        updates["analyst_initials"] = payload["analyst_initials"]
    if payload.get("team_dir") is not None:
        updates["team_dir"] = payload["team_dir"].strip()
    if payload.get("user_name") is not None:
        updates["user_name"] = " ".join(str(payload["user_name"]).split())[:60]
    # o múltiplo EV/EBITDA agora é de cada tese (POST /api/tese); "ev_multiple" aqui é ignorado
    lk = (payload.get("license_key") or "").strip()
    if lk and "…" not in lk and "•" not in lk:
        updates["license_key"] = lk
    if payload.get("update_url") is not None:
        updates["update_url"] = payload["update_url"].strip()
    if payload.get("lado") is not None:
        if payload["lado"] not in ("compra", "venda", "ambos"):
            raise HTTPException(400, "Escolha compra, venda ou os dois.")
        updates["lado"] = payload["lado"]
    if payload.get("boutique_nome") is not None:
        updates["boutique_nome"] = " ".join(str(payload["boutique_nome"]).split())[:80]
    if payload.get("fee_padrao") is not None:
        v = str(payload["fee_padrao"]).replace("%", "").replace(",", ".").strip()
        if v:
            try:
                x = float(v)
            except ValueError:
                raise HTTPException(400, "Success fee padrão: use um percentual, ex.: 3 ou 2,5.")
            if not 0 <= x <= 30:
                raise HTTPException(400, "O success fee padrão precisa estar entre 0% e 30%.")
            v = f"{x:g}"
        updates["fee_padrao"] = v
    if payload.get("retainer_padrao") is not None:
        from .pipeline import money_digits
        updates["retainer_padrao"] = money_digits(payload["retainer_padrao"])
    tk = (payload.get("transparencia_api_key") or "").strip()
    if tk and "…" not in tk and "•" not in tk:
        updates["transparencia_api_key"] = tk
    config.save_config(updates)
    if "user_name" in updates or "team_dir" in updates:       # modo pasta: os colegas veem o nome
        from . import team_cloud
        team_cloud.publish_name_to_folder()
    return {"ok": True}


@app.post("/api/govdata/test")
def test_govdata(payload: dict | None = None):
    """Testa a chave do Portal da Transparência (usa a salva ou a enviada no corpo)."""
    from . import govdata
    body = payload or {}
    key = (body.get("transparencia_api_key") or "").strip()
    if not key or "…" in key or "•" in key:
        key = config.load_config().get("transparencia_api_key", "")
    if not key:
        return {"ok": False, "error": "Sem chave configurada."}
    # CNPJ da Petrobras: fornecedor com contratos — bom p/ validar a chave
    try:
        c = govdata.public_contracts("33000167000101", key, max_pages=1)
    except govdata.GovAuthError:
        return {"ok": False, "error": "Chave inválida ou não autorizada."}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}
    return {"ok": True, "sample_contratos": c.get("count", 0)}


@app.post("/api/pickfolder")
def pick_folder():
    """Open the native Windows folder picker and return the chosen path."""
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        "$d.Description = 'Selecione a pasta da equipe (compartilhada com os 3 PCs)';"
        "$d.ShowNewFolderButton = $true;"
        "$t = New-Object System.Windows.Forms.Form;"
        "$t.TopMost = $true;"
        "if ($d.ShowDialog($t) -eq [System.Windows.Forms.DialogResult]::OK)"
        " { [Console]::Out.Write($d.SelectedPath) }"
    )
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps],
                           capture_output=True, text=True, timeout=300,
                           creationflags=flags)
        return {"path": (r.stdout or "").strip()}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Não consegui abrir o seletor de pasta: {e}")


@app.post("/api/analyze")
async def start_analysis(files: list[UploadFile] = File(...),
                         project: str = Form(""), modo: str = Form(""), tese_id: str = Form("")):
    _ai_gate("analise")
    if not files:
        raise HTTPException(400, "Nenhum arquivo enviado.")

    batch = config.UPLOADS_DIR / uuid.uuid4().hex[:12]
    batch.mkdir(parents=True, exist_ok=True)
    names = []
    for up in files:
        if Path(up.filename).suffix.lower() not in SUPPORTED_EXTS:
            continue
        safe = Path(up.filename).name
        with (batch / safe).open("wb") as fh:
            shutil.copyfileobj(up.file, fh)
        names.append(safe)

    if not names:
        raise HTTPException(400, "Nenhum arquivo com formato suportado "
                                 f"({', '.join(sorted(SUPPORTED_EXTS))}).")

    # modo da análise: "venda" = Diagnóstico de venda (sell-side); sem modo, segue o lado escolhido em Config
    modo = modo if modo in ("compra", "venda") else ("venda" if config.lado() == "venda" else "compra")
    from . import tese as _tese
    t_escolhida = _tese.get(tese_id) if tese_id else None       # outra tese só nesta análise (a ativa não muda)
    job_id = jobs.create_job(str(batch), names, project=project.strip(), modo=modo, tese_t=t_escolhida,
                             tese_id=tese_id if t_escolhida else "")
    return {"job_id": job_id, "files": names, "modo": modo}


# ------------------------------------------------------------------ assistente de primeira execução
@app.get("/api/onboarding")
def onboarding_get():
    return {"done": bool(config.load_config().get("onboarding_done"))}


@app.post("/api/onboarding")
def onboarding_set(payload: dict):
    config.save_config({"onboarding_done": bool(payload.get("done", True))})
    return {"ok": True}


def _study_key(s: str) -> str:
    from . import pipeline
    return pipeline.norm_name(re.sub(r"\s+no brasil\s*$", "", str(s or ""), flags=re.I))


@app.get("/api/study/home")
def study_home():
    """Estudos recentes + tempo médio dos seus estudos (para a tela do Estudo Setorial)."""
    from . import home
    studies = [i for i in home._collect() if i.get("kind") == "setor"]
    durs = [float(i["duration_s"]) for i in studies if isinstance(i.get("duration_s"), (int, float)) and i["duration_s"] > 60]
    return {"recent": [{"file": i["file"], "sector": re.sub(r"\s+no Brasil\s*$", "", i.get("company") or "", flags=re.I),
                        "when": i["mtime"].strftime("%d/%m/%Y"), "by": i.get("author") or i.get("host") or "",
                        "mine": bool(i.get("mine"))} for i in studies[:5]],
            "total": len(studies), "avg_min": round(sum(durs) / len(durs) / 60) if len(durs) >= 2 else None}


def _mesmo_cnae(a: str, b: str) -> bool:
    """Mesma atividade: o mesmo código, ou uma classe e uma subclasse dela (duas subclasses diferentes não contam)."""
    curto, longo = sorted((a, b), key=len)
    return a == b or (len(curto) == 5 and len(longo) == 7 and longo.startswith(curto))


@app.get("/api/study/preview")
def study_preview(sector: str = ""):
    """Ao digitar o setor: indicadores oficiais do IBGE (se houver) e estudos já feitos do mesmo setor."""
    from . import home, ibge
    sector = (sector or "").strip()
    out = {"ibge": None, "existing": []}
    if len(sector) < 3:
        return out
    cnae = ibge.resolve_cnae(sector)
    if cnae:
        ind = ibge.indicators(cnae)
        out["ibge"] = {"cnae": ibge.fmt_cnae(cnae["id"]), "atividade": cnae["d"].capitalize(),
                       "levels": [{"nivel": r["nivel"], "atividade": r["atividade"], "rpo": r["rpo"],
                                   "pessoal": r.get("pessoal_ocupado"), "receita_mil": r.get("receita_mil"),
                                   "fonte": r.get("fonte", "")} for r in ind]}
    key = _study_key(sector)
    for i in home._collect():
        if i.get("kind") != "setor":
            continue
        same_name = _study_key(i.get("company")) == key
        same_cnae = bool(cnae and i.get("cnae") and _mesmo_cnae(str(i["cnae"]), cnae["id"]))
        if same_name or same_cnae:
            out["existing"].append({"file": i["file"], "when": i["mtime"].strftime("%d/%m/%Y"),
                                    "sector": re.sub(r"\s+no Brasil\s*$", "", i.get("company") or "", flags=re.I),
                                    "how": "mesmo setor" if same_name else "mesma atividade CNAE"})
    out["existing"] = out["existing"][:3]
    return out


@app.post("/api/study")
async def start_study(payload: dict):
    sector = (payload.get("sector") or "").strip()
    if not sector:
        raise HTTPException(400, "Digite o setor que deseja estudar.")
    _ai_gate("setor")
    return {"job_id": jobs.create_study_job(sector)}


@app.post("/api/transactions")
async def start_transactions(payload: dict):
    cnpj = re.sub(r"\D", "", payload.get("cnpj") or "")
    if len(cnpj) != 14:
        raise HTTPException(400, "Informe um CNPJ válido (14 dígitos).")
    _ai_gate("transacoes")
    name = (payload.get("name") or "").strip()
    return {"job_id": jobs.create_tx_job(cnpj, name,
                                         payload.get("revenue"), payload.get("ebitda"))}


@app.get("/api/job/{job_id}")
def job_status(job_id: str):
    job = jobs.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job não encontrado.")
    return job


@app.post("/api/job/{job_id}/cancel")
def job_cancel(job_id: str):
    if not jobs.get_job(job_id):
        raise HTTPException(404, "Job não encontrado.")
    return {"ok": jobs.cancel_job(job_id)}


@app.get("/api/cnpj/{cnpj}")
def api_cnpj(cnpj: str):
    from . import pubdata
    d = pubdata.cnpj(cnpj)
    if not d:
        raise HTTPException(404, "CNPJ não encontrado ou serviço indisponível.")
    return d


@app.get("/api/macro")
def api_macro():
    from . import pubdata
    return pubdata.macro()


@app.get("/api/history")
def get_history():
    return {"items": jobs.history()}


# ---------- Pipeline de deals + Pasta do deal ----------
@app.get("/api/pipeline")
def pipeline_board():
    from . import pipeline
    return pipeline.board()


@app.get("/api/pipeline/me")
def pipeline_me():
    from . import pipeline
    fund = (config.load_config().get("fund_name") or "").strip()
    if not fund:
        try:
            fund = (lic.status().get("customer") or "").strip()
        except Exception:
            fund = ""
    return {"machine": pipeline.machine(), "name": pipeline.who(), "fund": fund}


@app.post("/api/pipeline/bulk")
def pipeline_bulk(payload: dict):
    """Aprovadas da Prospecção → pipeline (sem duplicar)."""
    from . import pipeline
    try:
        return pipeline.bulk_add(payload.get("companies") or [], payload.get("stage") or "triagem")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/pipeline/report")
def pipeline_report(payload: dict):
    """Relatório do pipeline para investidores (PDF)."""
    from . import pipeline_report as pr
    fund = " ".join(str(payload.get("fund") or "").split())[:80]
    if fund:
        config.save_config({"fund_name": fund})
    try:
        out = pr.generate(payload.get("period") or "trimestre_anterior", payload.get("start") or "",
                          payload.get("end") or "", fund, bool(payload.get("anon")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not out.get("pdf"):
        raise HTTPException(500, "Não consegui gerar o PDF (o relatório ficou em HTML no Histórico).")
    return {"pdf": out["pdf"], "label": out.get("label", "")}


@app.post("/api/pipeline/client-report")
def pipeline_client_report(payload: dict):
    """Relatório do processo de venda para o cliente (PDF, sem IA): funil de compradores e o que aconteceu no período."""
    from . import pipeline_report as pr
    try:
        out = pr.generate_client(str(payload.get("ref") or ""), int(payload.get("days") or 7),
                                 bool(payload.get("nomes")), payload.get("proximos", True) is not False,
                                 str(payload.get("comentario") or "")[:2000])
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not out.get("pdf"):
        raise HTTPException(500, "Não consegui gerar o PDF (o relatório ficou em HTML no Histórico).")
    return {"pdf": out["pdf"], "label": out.get("label", "")}


@app.get("/api/pipeline/deal")
def pipeline_deal(id: str = "", file: str = ""):
    """Pasta do deal por id/chave da empresa, ou pelo nome de um relatório (Histórico)."""
    from . import pipeline
    d = pipeline.find(id) if id else (pipeline.find("file:" + Path(file).name) if file else None)
    if not d:
        raise HTTPException(404, "Empresa não encontrada no pipeline.")
    return d


@app.post("/api/pipeline/event")
def pipeline_event(payload: dict):
    from . import pipeline
    try:
        ev = pipeline.add_event(payload or {})
    except ValueError as e:
        raise HTTPException(400, str(e))
    return pipeline.find(ev["ref"]) or {"ok": True}


# ------------------------------------------------------------------ Brokers (boutiques de M&A e follow-up)
@app.get("/api/brokers")
def brokers_board():
    from . import brokers
    return brokers.board()


@app.post("/api/brokers/event")
def brokers_event(payload: dict):
    from . import brokers, pipeline
    if str((payload or {}).get("type") or "") not in pipeline.BK_TYPES:
        raise HTTPException(400, "Ação desconhecida.")
    try:
        return brokers.add_event(payload)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/brokers/new")
def brokers_new(payload: dict):
    from . import brokers
    try:
        return brokers.new_broker(payload or {})
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/brokers/registrar")
def brokers_registrar(payload: dict):
    from . import brokers
    try:
        return brokers.registrar(str(payload.get("bid") or ""), payload, bool(payload.get("criar_deal")))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/brokers/importar")
async def brokers_importar(file: UploadFile = File(...)):
    from . import brokers
    data = await file.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(400, "A planilha passa de 8 MB.")
    try:
        return brokers.importar(data, file.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "Não consegui ler a planilha. Salve como CSV ou XLSX e tente de novo.")


@app.post("/api/brokers/config")
def brokers_config(payload: dict):
    from . import brokers
    up = {}
    if payload.get("prazo") not in (None, ""):
        try:
            n = int(payload["prazo"])
        except (TypeError, ValueError):
            raise HTTPException(400, "Prazo inválido.")
        if not 7 <= n <= 365:
            raise HTTPException(400, "O prazo do follow-up vai de 7 a 365 dias.")
        up["broker_followup_dias"] = n
    if payload.get("meta") not in (None, ""):
        try:
            n = int(payload["meta"])
        except (TypeError, ValueError):
            raise HTTPException(400, "Meta inválida.")
        if not 1 <= n <= 500:
            raise HTTPException(400, "A meta vai de 1 a 500 boutiques por semana.")
        up["broker_meta_semana"] = n
    if payload.get("aviso_windows") is not None:
        up["broker_aviso_windows"] = bool(payload["aviso_windows"])
    if up:
        config.save_config(up)
    return {"prazo_padrao": brokers.prazo_padrao(), "meta": brokers.meta_alvo(), "aviso_windows": brokers.aviso_ligado()}


@app.post("/api/brokers/aviso")
def brokers_aviso():
    """Ao abrir o app: aviso do Windows com a fila de hoje e a meta da semana (no máximo um por dia)."""
    from . import brokers
    msg = brokers.aviso_hoje()
    if msg:
        native_notify({"title": "MergeDesk · Brokers", "message": msg})
    return {"avisou": bool(msg), "mensagem": msg}


@app.post("/api/pipeline/buyers")
def pipeline_buyers(payload: dict):
    """Compradores da Lista de compradores → mandato de venda (cria o mandato se a empresa ainda não está no pipeline)."""
    from . import pipeline
    try:
        return pipeline.add_buyers(str(payload.get("name") or ""), str(payload.get("cnpj") or ""),
                                   payload.get("buyers") or [], str(payload.get("ref") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/pipeline/docs/template")
def pipeline_docs_template(payload: dict):
    """Checklist do data room do mandato: a lista padrão + o que o Diagnóstico de venda apontou (sem repetir)."""
    from . import pipeline
    try:
        return pipeline.add_doc_template(str(payload.get("ref") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/pipeline/new")
def pipeline_new(payload: dict):
    """Adiciona uma empresa à mão. Com CNPJ, completa nome, cidade e setor pela Receita."""
    from . import pipeline, pubdata
    name = " ".join(str(payload.get("name") or "").split())[:120]
    cnpj = re.sub(r"\D", "", str(payload.get("cnpj") or ""))
    if cnpj and len(cnpj) != 14:
        raise HTTPException(400, "CNPJ precisa ter 14 dígitos.")
    extra = {"source": "manual"}
    if payload.get("lado") in ("compra", "venda"):
        extra["lado"] = payload["lado"]
    if cnpj:
        try:
            r = pubdata.cnpj(cnpj) or {}
        except Exception:
            r = {}
        name = name or r.get("nome_fantasia") or r.get("razao_social") or ""
        cidade = " ".join(w if w in ("de", "da", "do", "das", "dos", "e") else w.capitalize()
                          for w in str(r.get("municipio") or "").lower().split())      # RIO DE JANEIRO → Rio de Janeiro
        extra.update({k: str(v) for k, v in {"uf": r.get("uf"), "cidade": cidade,
                                             "setor": r.get("cnae"), "cnae": r.get("cnae_cod")}.items() if v})
    if not name and not cnpj:
        raise HTTPException(400, "Informe o nome ou o CNPJ da empresa.")
    try:
        d = pipeline.new_deal(name, cnpj, payload.get("stage") or "triagem", extra)
        if d.get("lado") == "venda":                                  # padrões da boutique (Config › Boutique)
            cfg = config.load_config()
            for f, k in (("success_fee", "fee_padrao"), ("retainer", "retainer_padrao")):
                if not str(payload.get(f) or "").strip() and cfg.get(k):
                    payload[f] = cfg[k]
        evs = [{"type": "field", "ref": d["id"], "field": f, "value": str(payload.get(f) or "").strip()}
               for f in ("origem", "broker", "projeto", "valor_ref", "retainer", "success_fee", "mandato_data")
               if str(payload.get(f) or "").strip()]
        if evs and d.get("id"):
            pipeline.add_events(evs)
            d = pipeline.find(d["id"]) or d
        return d
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/notify")
def native_notify(payload: dict | None = None):
    """Notificação nativa do Windows (toast) quando uma análise longa termina e a janela
    está em segundo plano. Usa uma identidade própria (AppUserModelID registrada em HKCU)
    para o Windows mostrar "MergeDesk" + ícone no lugar de "Windows PowerShell".
    Se o toast falhar, cai no balão antigo. Best-effort, não bloqueia."""
    body = payload or {}

    def _clean(x, n):
        return re.sub(r"[\"'`$;<>&\r\n]", " ", str(x or ""))[:n].strip()
    title = _clean(body.get("title") or "MergeDesk", 60)
    msg = _clean(body.get("message") or "Sua análise terminou.", 160)

    icon = ""
    try:                                   # copia o ícone p/ fora do pacote (o .exe extrai em pasta temporária)
        src = config.ASSETS_DIR / "batis_icon.png"
        dst = config.DATA_DIR / "app_icon.png"
        if src.exists():
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                dst.write_bytes(src.read_bytes())
            icon = str(dst).replace("'", "")
    except Exception:  # noqa: BLE001
        icon = ""

    ps = """
$ErrorActionPreference = 'Stop'
try {
  $id = 'MergeDesk.Desktop'
  $k = 'HKCU:\\SOFTWARE\\Classes\\AppUserModelId\\' + $id
  if (-not (Test-Path $k)) { New-Item -Path $k -Force | Out-Null }
  New-ItemProperty -Path $k -Name DisplayName -Value 'MergeDesk' -PropertyType String -Force | Out-Null
  New-ItemProperty -Path $k -Name IconBackgroundColor -Value 'FF2E3A44' -PropertyType String -Force | Out-Null
  if ('__ICON__' -ne '') { New-ItemProperty -Path $k -Name IconUri -Value '__ICON__' -PropertyType String -Force | Out-Null }
  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
  [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
  $x = New-Object Windows.Data.Xml.Dom.XmlDocument
  $x.LoadXml('<toast><visual><binding template="ToastGeneric"><text>__TITLE__</text><text>__MSG__</text></binding></visual></toast>')
  $t = [Windows.UI.Notifications.ToastNotification]::new($x)
  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show($t)
  Start-Sleep -Seconds 2
} catch {
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  $n = New-Object System.Windows.Forms.NotifyIcon
  $n.Icon = [System.Drawing.SystemIcons]::Information
  $n.BalloonTipTitle = '__TITLE__'
  $n.BalloonTipText = '__MSG__'
  $n.Visible = $true
  $n.ShowBalloonTip(6000)
  Start-Sleep -Seconds 7
  $n.Dispose()
}
""".replace("__ICON__", icon).replace("__TITLE__", title).replace("__MSG__", msg)
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         creationflags=flags)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}


def _trim_metric(s) -> str:
    """Pega o valor de destaque de um campo narrativo ('64,5% (2025, ...)' -> '64,5%')."""
    s = str(s or "").strip()
    for sep in (" (", ";", " —", " -", ","):
        i = s.find(sep)
        if 0 < i < 40:
            return s[:i].strip()
    return s[:40].strip()


@app.get("/api/preview")
def preview(file: str):
    """Resumo compacto de um relatório (a partir do sidecar .json) para o quick-look
    do Histórico — sem abrir o PDF. Degrada com elegância se não houver sidecar."""
    safe = Path(file).name
    base = safe.rsplit(".", 1)[0]
    jp = None
    for d in config.output_dirs():
        cand = d / f"{base}.json"
        if cand.exists():
            jp = cand
            break
    if not jp:
        return {"ok": True, "facts": [], "note": "", "company": "", "verdict": ""}
    try:
        data = json.loads(jp.read_text(encoding="utf-8"))
    except Exception:
        return {"ok": False, "facts": []}
    fm = data.get("financial_metrics") or {}
    labels = [("net_revenue_cagr", "Receita (CAGR)"), ("gross_margin", "Margem bruta"),
              ("ebitda_margin", "Margem EBITDA"), ("net_income", "Lucro líquido"),
              ("net_debt", "Dívida líquida")]
    facts = []
    for k, lbl in labels:
        if fm.get(k):
            facts.append({"label": lbl, "value": _trim_metric(fm[k])})
    # raio-x jurídico: nº de achados + severidade
    finds = data.get("findings")
    if isinstance(finds, list) and finds:
        alto = sum(1 for f in finds if str(f.get("severidade", f.get("severity", ""))).lower().startswith(("alt", "high", "crit")))
        facts.insert(0, {"label": "Achados", "value": f"{len(finds)}" + (f" ({alto} alto)" if alto else "")})
    # nota curta: business_description (novo) → notes (antigo) → 1ª consideração
    note = ""
    bd = data.get("business_description")
    if isinstance(bd, str):
        note = bd.strip()
    notes = data.get("notes")
    if not note and isinstance(notes, dict):
        note = notes.get("industry") or notes.get("thesis") or ""
    if not note:
        s2 = data.get("slide2") or {}
        kc = s2.get("key_considerations") if isinstance(s2, dict) else None
        if isinstance(kc, list) and kc:
            note = str(kc[0])
    company = data.get("company_name") or _dig_get(data, "target", "razao_social") or ""
    verdict = data.get("verdict", "") or ""
    if (data.get("_meta") or {}).get("kind", "scorecard") == "scorecard":
        # a decisão é humana: vale a registrada pela equipe; veredito antigo sem decisão aparece como automático
        from . import decisao as _dec
        try:
            d = _dec.mapa().get(base)
        except Exception:  # noqa: BLE001
            d = None
        if d is not None:
            verdict = d["decisao"]
        elif verdict and not (data.get("_meta") or {}).get("decisao"):
            verdict = f"{verdict} · automático"
    return {"ok": True, "company": company, "verdict": verdict,
            "facts": facts[:5], "note": (note or "")[:220]}


def _dig_get(o, *ks):
    for k in ks:
        if not isinstance(o, dict):
            return None
        o = o.get(k)
    return o


@app.get("/api/home")
def get_home(period: str = "mes"):
    from . import home
    d = home.build(period)
    d["ia"] = ai.quota()          # análises do plano (IA incluída) no lugar do gasto em US$
    return d


@app.post("/api/govcheck")
def govcheck(payload: dict):
    """Checagem Rápida CGU: dado um CNPJ (e receita anual opcional), devolve
    sanções, contratos públicos, PEP dos sócios e o % de dependência de receita
    pública. Instantâneo, grátis (chave da Transparência), sem rodar o Raio-X."""
    from . import govdata
    cnpj = (payload or {}).get("cnpj") or ""
    receita = (payload or {}).get("receita")
    return govdata.quick_check(cnpj, receita)


@app.get("/api/malha/{uf}")
def malha_uf(uf: str):
    """Municípios de um estado (IBGE, grátis) para o zoom do mapa da Início; baixa uma vez e guarda."""
    from . import malhas
    d = malhas.municipios(uf)
    if not d:
        raise HTTPException(404, "Contorno dos municípios indisponível agora (sem internet?).")
    return d


@app.post("/api/geocode/warm")
def geocode_warm(payload: dict | None = None):
    """Geocodifica (Nominatim, grátis) as cidades das empresas ainda sem coordenada.
    Throttled a 1 req/s e cacheado em disco. Chamado pelo mapa da home em background;
    devolve um resumo e pode ser chamado de novo até geo_pending zerar."""
    from . import home, geocode
    body = payload or {}
    cap = int(body.get("cap") or 25)
    data = home.build(body.get("period") or "mes")
    pairs = [(p["city"], p["uf"]) for p in data.get("pins", []) if p.get("city") and p.get("uf")]
    summary = geocode.warm(pairs, cap=cap)
    # devolve as coords resolvidas p/ o front repintar sem rebuscar
    summary["coords"] = geocode.coords_for(pairs)
    return summary


@app.get("/api/screening/schema")
def screening_schema():
    base = config.screening_base_path()
    from . import rfb_download
    filters = screening.filter_schema()
    if base and (base.parent == rfb_download.RFB_DIR or "enxuta" in base.name):
        # base enxuta já tem só ativas Ltda/S.A.: esses dois filtros não mudam nada, então não aparecem
        filters = [f for f in filters if f["id"] not in ("only_ativa", "only_ltda_sa")]
    socios_ok = bool(base and base.exists() and screening.socios_extra_path(base))
    if base and base.exists():                     # detector de contador: conta os contatos repetidos em segundo plano
        try:
            screening.contatos_comuns(base, esperar=False)
        except Exception:
            pass
    if not socios_ok and base and base.exists():
        try:                                       # base que já traz as colunas de sócios (enxuta nova)
            import duckdb
            socios_ok = "sx_unico" in {r[0] for r in duckdb.sql(
                f"DESCRIBE SELECT * FROM read_parquet('{str(base).replace(chr(39), chr(39) * 2)}')").fetchall()}
        except Exception:
            socios_ok = False
    t = screening._tese()                          # faturamento: o padrão é a faixa da Tese do fundo
    for f in filters:
        if f["id"] == "rec_min_mm" and t.get("revenue_min_mm"):
            f["default"] = int(t["revenue_min_mm"])
        if f["id"] == "rec_max_mm" and t.get("revenue_max_mm"):
            f["default"] = int(t["revenue_max_mm"])
    risco_ok = bool(base and base.exists() and screening.risco_extra_path(base))
    if not risco_ok and base and base.exists():
        try:                                       # base enxuta que já traz as colunas de riscos
            import duckdb
            risco_ok = "rk_pgfn_total" in {r[0] for r in duckdb.sql(
                f"DESCRIBE SELECT * FROM read_parquet('{str(base).replace(chr(39), chr(39) * 2)}')").fetchall()}
        except Exception:
            risco_ok = False
    for f in filters:
        if f.get("requer") == "socios" and not socios_ok:
            f["disabled"] = True
            f["hint"] = "Chega com a próxima atualização da base da Receita, que traz o quadro de sócios completo."
        if f.get("requer") == "risco" and not risco_ok:
            f["disabled"] = True
            f["hint"] = "Chega com a próxima atualização da base da Receita, que traz as bases de risco (PGFN, IBAMA e MTE)."
    return {"filters": filters,
            "base_ok": bool(base and base.exists()),
            "base_path": str(base) if base else "",
            "socios_ok": socios_ok,
            "tese": screening.tese_resumo(),
            "download": rfb_download.status()}


@app.get("/api/screening/base")
def screening_base_status():
    from . import rfb_download
    return rfb_download.status()


@app.post("/api/screening/base/download")
def screening_base_download():
    from . import rfb_download
    r = rfb_download.start()
    if not r.get("ok"):
        raise HTTPException(400, r.get("error") or "Não foi possível iniciar o download.")
    return r


@app.post("/api/screening/run")
def screening_run(payload: dict):
    base = config.screening_base_path()
    if not base or not base.exists():
        raise HTTPException(400, "A base de empresas ainda não foi baixada. Clique em \"Baixar base\" "
                                 "no topo da aba Prospecção.")
    filters = payload.get("filters") or {}
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"Prospeccao_{stamp}.xlsx"
    config.ensure_dirs()
    from . import tese
    tid = str(filters.get("tese_id") or "")
    t_escolhida = tese.get(tid) if tid else None              # nota de encaixe e faixa de faturamento da tese escolhida
    try:
        with tese.usando(t_escolhida):
            res = screening.run_screening(str(base), filters, str(out))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Falha ao filtrar: {e}")
    return {"output": out.name, "total": res["total"], "aprovadas": res["aprovadas"],
            "avaliar": res["avaliar"], "excluidas": res["excluidas"], "funnel": res["funnel"],
            "aprovadas_rows": res.get("aprovadas_rows", []), "pipeline_rows": res.get("pipeline_rows", []),
            "rais": res.get("rais"), "tese": res.get("tese"), "socios_extra": res.get("socios_extra"),
            "receita_extra": res.get("receita_extra"), "peers": res.get("peers", False), "regra": res.get("regra"),
            "corte": res.get("corte")}


# ------------------------------------------------------------------ lista de trabalho da Prospecção
@app.get("/api/prospects")
def prospects_board():
    from . import prospects
    return prospects.board()


@app.post("/api/prospects/event")
def prospects_event(payload: dict):
    from . import pipeline, prospects
    if str((payload or {}).get("type") or "") not in pipeline.PR_TYPES:
        raise HTTPException(400, "Ação desconhecida.")
    try:
        return prospects.add_event(payload)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/prospects/adicionar")
def prospects_adicionar(payload: dict):
    from . import prospects
    try:
        return prospects.adicionar((payload or {}).get("empresas") or [])
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/prospects/config")
def prospects_config(payload: dict):
    from . import prospects
    b, up = payload or {}, {}
    if "meta" in b:
        try:
            m = int(b["meta"])
        except (TypeError, ValueError):
            raise HTTPException(400, "Meta inválida.")
        if not 1 <= m <= 1000:
            raise HTTPException(400, "A meta vai de 1 a 1.000 empresas por semana.")
        up["prosp_meta_semana"] = m
    if "aviso_windows" in b:
        up["prosp_aviso_windows"] = bool(b["aviso_windows"])
    if up:
        config.save_config(up)
    return {"meta": prospects.meta_alvo(), "aviso_windows": prospects.aviso_ligado()}


@app.post("/api/prospects/aviso")
def prospects_aviso():
    """Ao abrir o app: aviso do Windows com as empresas para retomar hoje e a meta da semana (no máximo um por dia)."""
    from . import prospects
    msg = prospects.aviso_hoje()
    if msg:
        native_notify({"title": "MergeDesk · Prospecção", "message": msg})
    return {"avisou": bool(msg), "mensagem": msg}


@app.post("/api/prospects/excel")
def prospects_excel():
    from . import prospects
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"Lista_de_trabalho_{stamp}.xlsx"
    config.ensure_dirs()
    prospects.export_xlsx(str(out))
    return {"output": out.name}


@app.post("/api/screening/governo")
def screening_governo(payload: dict):
    """Vendas ao governo (PNCP) das empresas escolhidas, em segundo plano. Sem chave e sem IA."""
    from . import pncp
    emp = (payload or {}).get("empresas") or []
    if not emp:
        raise HTTPException(400, "Escolha pelo menos uma empresa.")
    return pncp.iniciar(emp)


@app.get("/api/screening/governo/{jid}")
def screening_governo_estado(jid: str):
    from . import pncp
    st = pncp.estado(jid)
    if not st:
        raise HTTPException(404, "Consulta não encontrada.")
    return st


@app.post("/api/screening/cnae_contagens")
def screening_cnae_contagens(payload: dict):
    """Números da busca de CNAE por palavra: empresas de cada CNAE no recorte atual (Receita) e estabelecimentos
    de 20 a 249 e de 250+ empregados (RAIS), com os mesmos filtros de UF, natureza e Simples."""
    from . import nichos
    filters = (payload or {}).get("filters") or {}
    base = config.screening_base_path()
    out = {"base_ok": bool(base and base.exists()), "por_cnae": {}, "rais": {}, "erro": ""}
    if out["base_ok"]:
        try:
            out["por_cnae"] = screening.contar_por_cnae(str(base), filters)
        except Exception as e:  # noqa: BLE001
            out["erro"] = f"Não foi possível contar na base: {e}"
    nj = ("S", "E") if filters.get("only_ltda_sa") is False else ("S",)
    simples = 0 if filters.get("exclude_simples_mei") else None
    out["rais"] = nichos.rais_contagens(filters.get("ufs") or [], nj, simples)
    return out


@app.post("/api/nichos")
def nichos_ranking(payload: dict):
    """Explorador de nichos: ranking de setores pelo encaixe em search fund (RAIS + Receita + IBGE)."""
    from . import nichos
    b = payload or {}
    return nichos.ranking(b.get("ufs") or [], b.get("nivel") or "subclasse", b.get("criterios") or nichos.CRITERIOS)


@app.post("/api/nichos/excel")
def nichos_excel(payload: dict):
    from . import nichos
    b = payload or {}
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"Nichos_{stamp}.xlsx"
    config.ensure_dirs()
    try:
        nichos.excel(str(out), b.get("ufs") or [], b.get("nivel") or "subclasse",
                     b.get("criterios") or nichos.CRITERIOS, [str(c) for c in (b.get("codigos") or [])][:3000])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Falha ao gerar o Excel: {e}")
    return {"output": out.name}


# ------------------------------------------------------------------ prospecção de investidores (base pública da CVM)
@app.get("/api/investors/status")
def investors_status():
    from . import investors
    return {**investors.status(), "labels": investors.labels()}


@app.post("/api/investors/update")
def investors_update():
    from . import investors
    return investors.start()


@app.post("/api/investors/search")
def investors_search(payload: dict):
    from . import investors
    try:
        return investors.search(payload or {})
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))


@app.post("/api/investors/detail")
def investors_detail(payload: dict):
    from . import investors
    try:
        return investors.detail(payload.get("lens") or "lps", str(payload.get("id") or ""), payload.get("filters") or {})
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "Não encontrei esse investidor na base.")


@app.post("/api/investors/export")
def investors_export(payload: dict):
    from . import investors
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"Investidores_{stamp}.xlsx"
    config.ensure_dirs()
    try:
        r = investors.export_xlsx(payload or {}, str(out))
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))
    return {"output": out.name, "n": r["n"]}


# ------------------------------------------------------------------ lista de compradores (Receita + CVM, sem IA)
@app.get("/api/buyers/target")
def buyers_target(cnpj: str = ""):
    from . import buyers
    try:
        return buyers.target(cnpj)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/buyers/cnae")
def buyers_cnae(q: str = ""):
    """Autocompletar de CNAE (código ou parte da descrição)."""
    from . import buyers
    buyers.cnae_desc("0")
    qd, qn = re.sub(r"\D", "", q), buyers._norm(q)
    out = []
    for c, d in sorted(buyers._SUB.items()):
        if len(c) != 7:
            continue
        if (qd and len(qd) >= 2 and c.startswith(qd)) or (len(qn) >= 3 and not qd and qn in buyers._norm(d)):
            out.append({"c": c, "fmt": buyers.fmt_cnae(c), "desc": d})
    # quem começa com o termo digitado vem primeiro (ex.: "limpeza" → "Limpeza em prédios…")
    out.sort(key=lambda x: (not buyers._norm(x["desc"]).startswith(qn), x["c"]) if qn and not qd else x["c"])
    return {"items": out[:12]}


@app.post("/api/buyers/search")
def buyers_search(payload: dict):
    from . import buyers
    try:
        res = buyers.search(payload or {})
    except FileNotFoundError as e:
        raise HTTPException(400, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    n = len(res["strategic"])
    res["strategic"] = res["strategic"][:3000]         # a tela mostra os melhores; o Excel leva todos
    res["n_strategic"] = n
    return res


@app.post("/api/buyers/export")
def buyers_export(payload: dict):
    from . import buyers
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"Compradores_{stamp}.xlsx"
    config.ensure_dirs()
    try:
        r = buyers.export_xlsx(payload or {}, str(out))
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(400, str(e))
    core = ([{"desc": buyers.cnae_desc(c)} for c in (payload or {}).get("cnaes") or []]
            or ([{"desc": r["target"]["cnae_desc"]}] if r.get("target") else []))
    buyers.write_sidecar(out, r.get("target"), core)
    config.mirror_outputs("Compradores", stamp)
    return {"output": out.name, "n": r["n"], "groups": r["groups"], "funds": r["funds"]}


@app.post("/api/qa")
def qa_start(payload: dict):
    """Gera o Q&A (Excel de perguntas para o vendedor) a partir de uma análise já feita."""
    from . import qa
    file = str((payload or {}).get("file") or "")
    try:
        qa.find_analysis(file)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    _ai_gate("qa")
    return {"job_id": jobs.create_qa_job(file)}


@app.post("/api/analysis/pdf")
def analysis_pdf(payload: dict):
    """PDF de uma análise já feita (PowerPoint antigo), a partir dos dados salvos. Não usa IA nem cota."""
    from . import deck_pdf, qa
    try:
        jp = qa.find_analysis(str((payload or {}).get("file") or ""))
    except FileNotFoundError:
        raise HTTPException(404, "Não encontrei os dados desta análise, então não dá para gerar o PDF.")
    res = deck_pdf.gerar_de_json(jp)
    if not res.get("pdf_ok"):
        raise HTTPException(500, "Não consegui gerar o PDF. Confira se o Edge ou o Chrome está instalado.")
    return {"file": res["output"]}


@app.post("/api/contatos/empresas")
def contatos_start(payload: dict):
    """Busca os canais públicos das aprovadas (site, e-mail da empresa, WhatsApp, LinkedIn). Sem IA, sem custo."""
    empresas = (payload or {}).get("empresas") or []
    if not isinstance(empresas, list) or not empresas:
        raise HTTPException(400, "Nenhuma empresa para buscar contatos.")
    try:
        n = int(config.load_config().get("contatos_n1") or 300)
    except (TypeError, ValueError):
        n = 300
    empresas = [e for e in empresas if "".join(ch for ch in str((e or {}).get("cnpj") or "") if ch.isdigit()).__len__() == 14][: max(1, min(n, 1000))]
    return {"job_id": jobs.create_contatos_job(empresas)}


@app.post("/api/contatos/enriquecer")
def contatos_enriquecer_start(payload: dict):
    """Enriquecer contato de UMA empresa: grátis (site, padrão, sua planilha) -> serviços com a chave do usuário -> IA
    (só se usar_ia; aí conta 1 análise do plano)."""
    e = dict((payload or {}).get("empresa") or {})
    cnpj = "".join(ch for ch in str(e.get("cnpj") or "") if ch.isdigit())
    if len(cnpj) != 14:
        raise HTTPException(400, "Empresa sem CNPJ válido.")
    e["cnpj"] = cnpj
    usar_ia = bool((payload or {}).get("usar_ia"))
    if usar_ia:
        _ai_gate("contato")
    return {"job_id": jobs.create_enriquecer_contato_job(e, usar_ia)}


@app.post("/api/contatos/importar")
async def contatos_importar(file: UploadFile = File(...)):
    """Importa os contatos que o usuário já tem (CSV ou Excel). Fica só neste computador."""
    from . import contatos_import
    nome = str(file.filename or "planilha")[-120:]
    if not nome.lower().endswith((".csv", ".txt", ".xlsx", ".xlsm")):
        raise HTTPException(400, "Envie um arquivo .csv ou .xlsx.")
    dados = await file.read(contatos_import.MAX_BYTES + 1)
    try:
        return contatos_import.importar(dados, nome)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "Não consegui ler esta planilha. Salve como .xlsx ou .csv e tente de novo.")


@app.post("/api/contatos/importados/apagar")
def contatos_importados_apagar():
    from . import contatos_import
    contatos_import.apagar()
    return contatos_import.resumo()


@app.post("/api/peers/buscar")
def peers_buscar(payload: dict):
    """Empresas de um setor descrito em palavras: a IA lista os peers e o app acha cada um na base (1 análise)."""
    p = payload or {}
    setor = " ".join(str(p.get("setor") or "").split())
    exemplo = " ".join(str(p.get("exemplo") or "").split())
    if len(setor) < 3:
        raise HTTPException(400, "Escreva o setor ou subsetor que você procura.")
    if not config.screening_base_path().is_file():           # sem base não adianta gastar a análise
        raise HTTPException(400, "Baixe a base de empresas antes de buscar (aviso no topo da Prospecção).")
    _ai_gate("nicho")
    return {"job_id": jobs.create_nicho_job(setor[:300], exemplo[:120])}


@app.post("/api/receita/ia")
def receita_ia_start(payload: dict):
    """Pesquisa o faturamento de UMA empresa com IA (botão na Prospecção). Usa 1 análise do plano."""
    from . import receita
    e = dict((payload or {}).get("empresa") or {})
    cnpj = "".join(ch for ch in str(e.get("cnpj") or "") if ch.isdigit())
    if len(cnpj) != 14:
        raise HTTPException(400, "Empresa sem CNPJ válido.")
    e["cnpj"] = cnpj
    rpo, fonte = receita.receita_por_empregado(str(e.get("cnae") or ""))
    if rpo:
        e["rpo_txt"] = f"{receita.brl(rpo)} por pessoa por ano ({fonte})"
    _ai_gate("receita")
    return {"job_id": jobs.create_receita_job(e)}


@app.post("/api/enrich")
def enrich_start(payload: dict):
    companies = payload.get("companies") or []
    if not companies:
        raise HTTPException(400, "Nenhuma empresa na shortlist para enriquecer.")
    _ai_gate("enrich")
    return {"job_id": jobs.create_enrich_job(companies)}


@app.get("/api/update/check")
def update_check():
    from . import updater, __version__
    return updater.check(__version__)


@app.post("/api/update/apply")
def update_apply():
    """Começa a baixar e instalar a versão nova em segundo plano (progresso em /api/update/progress)."""
    from . import updater, __version__
    if not getattr(sys, "frozen", False):
        raise HTTPException(400, "A atualização só funciona no app instalado (.exe).")
    if jobs.has_running_jobs():
        raise HTTPException(409, "Há uma análise em andamento. Espere ela terminar para atualizar, "
                                 "porque o MergeDesk reinicia ao final.")
    return updater.start_apply(__version__)


@app.get("/api/update/progress")
def update_progress():
    from . import updater
    return updater.progress()


@app.post("/api/update/restart")
def update_restart(request: Request):
    """Abre a versão nova; esta fica na tela "Reiniciando…" até a nova pedir a vez (handoff)."""
    from . import updater
    res = updater.relaunch(request.url.port or 8765)
    if not res.get("ok"):
        raise HTTPException(500, res.get("error", "Não consegui reiniciar."))
    return res


@app.post("/api/update/handoff")
def update_handoff(payload: dict):
    """Chamado pela versão nova ao abrir: esta (a antiga) fecha e libera a porta."""
    import threading
    import time
    from . import updater
    if not updater.handoff_ok(payload.get("token")):
        raise HTTPException(403, "Token inválido.")
    threading.Thread(target=lambda: (time.sleep(0.2), os._exit(0)), daemon=True).start()
    return {"ok": True}


@app.post("/api/legal")
async def start_legal(payload: dict):
    cnpj = re.sub(r"\D", "", payload.get("cnpj") or "")
    if len(cnpj) != 14:
        raise HTTPException(400, "Informe um CNPJ válido (14 dígitos).")
    _ai_gate("raiox")
    return {"job_id": jobs.create_legal_job(cnpj, (payload.get("name") or "").strip())}


@app.get("/api/pe/catalog")
def pe_catalog():
    from . import pe_deals
    return pe_deals.catalog()


# Base de Investidas PE: todos os fundos de uma vez, sem IA (app/pe_base.py)
@app.get("/api/pebase/status")
def pebase_status():
    from . import pe_base
    return pe_base.status()


@app.post("/api/pebase/search")
def pebase_search(payload: dict):
    from . import pe_base
    return pe_base.search(payload or {})


@app.post("/api/pebase/export")
def pebase_export(payload: dict):
    from . import pe_base
    try:
        return pe_base.export(payload or {})
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/pe/run")
def pe_run(payload: dict):
    funds = [f for f in (payload.get("funds") or []) if str(f).strip()]
    sectors = [s for s in (payload.get("sectors") or []) if str(s).strip()]
    if not funds:
        raise HTTPException(400, "Selecione pelo menos um fundo.")
    _ai_gate("pedeals")
    return {"job_id": jobs.create_pe_job(funds, sectors)}


_MEDIA = {
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".html": "text/html",
    ".md": "text/markdown",
}


def _resolve_output(filename: str) -> Path | None:
    """Find a generated file across this PC and the team folder."""
    safe = Path(filename).name
    if Path(safe).suffix.lower() not in _MEDIA:
        return None
    for d in config.output_dirs():
        p = d / safe
        if p.exists():
            return p
    from . import modelo, modelo_pptx          # PDF de exemplo e PowerPoint editável do modelo (fora do Histórico)
    return modelo.arquivo_exemplo(safe) or modelo_pptx.arquivo_editavel(safe)


@app.get("/download/{filename}")
def download(filename: str):
    path = _resolve_output(filename)
    if not path:
        raise HTTPException(404, "Arquivo não encontrado.")
    return FileResponse(str(path), media_type=_MEDIA[path.suffix.lower()],
                        filename=path.name)


@app.post("/api/save/{filename}")
def save_to_downloads(filename: str):
    """Copy a generated file to the user's Downloads and reveal it in Explorer.
    (Reliable inside the native WebView2 window, where <a download> may not fire.)"""
    src = _resolve_output(filename)
    if not src:
        raise HTTPException(404, "Arquivo não encontrado.")
    safe = src.name
    downloads = Path.home() / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    dest = downloads / safe
    if dest.exists():
        i = 1
        while (downloads / f"{dest.stem} ({i}){dest.suffix}").exists():
            i += 1
        dest = downloads / f"{dest.stem} ({i}){dest.suffix}"
    shutil.copy2(src, dest)
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["explorer", "/select,", str(dest)], creationflags=flags)
    except Exception:
        pass
    return {"ok": True, "name": dest.name, "path": str(dest)}


@app.post("/api/open/{filename}")
def open_file(filename: str):
    """Open a generated file in its default app (PDF viewer, Excel, PowerPoint)."""
    path = _resolve_output(filename)
    if not path:
        raise HTTPException(404, "Arquivo não encontrado.")
    try:
        os.startfile(str(path))  # noqa: S606 (Windows-only, trusted local path)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Não consegui abrir o arquivo: {e}")
    return {"ok": True}


@app.post("/api/reveal/{filename}")
def reveal_file(filename: str):
    """Abre o Explorer com o arquivo selecionado."""
    path = _resolve_output(filename)
    if not path:
        raise HTTPException(404, "Arquivo não encontrado.")
    try:
        subprocess.Popen(["explorer", f"/select,{path}"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Não consegui abrir a pasta: {e}")
    return {"ok": True}


@app.get("/api/team")
def team_status():
    from . import team_cloud
    return team_cloud.status()


@app.post("/api/team/refresh")
def team_refresh():
    from . import team_cloud
    st = team_cloud.refresh()
    team_cloud.sync_soon()
    return st


@app.post("/api/team/approve")
def team_approve(payload: dict):
    from . import team_cloud
    r = team_cloud.approve(str((payload or {}).get("device", "")))
    if not r.get("ok"):
        raise HTTPException(400, r.get("error") or "Não foi possível aprovar.")
    return team_cloud.status()


@app.post("/api/team/deny")
def team_deny(payload: dict):
    from . import team_cloud
    team_cloud.deny(str((payload or {}).get("device", "")))
    return team_cloud.status()


@app.post("/api/team/join")
def team_join(payload: dict):
    from . import team_cloud
    r = team_cloud.join_with_code(str((payload or {}).get("code", "")))
    if not r.get("ok"):
        raise HTTPException(400, r.get("error") or "Não foi possível entrar na equipe.")
    return team_cloud.status()


@app.post("/api/team/recovery-ack")
def team_recovery_ack():
    from . import team_cloud
    team_cloud.recovery_ack()
    return team_cloud.status()


@app.post("/api/team/upload-existing")
def team_upload_existing():
    from . import team_cloud
    return {"ok": True, "queued": team_cloud.enqueue_all_existing()}


@app.post("/api/history/delete")
def delete_history(payload: dict):
    """Exclui um item do histórico: o arquivo + seus sidecars (.json/.md/.html…)."""
    filename = (payload or {}).get("file", "")
    path = _resolve_output(filename)
    if not path:
        raise HTTPException(404, "Arquivo não encontrado.")
    base = path.stem            # nome sem extensão → apaga todos os relacionados
    from . import team_cloud
    if path.parent.resolve() == team_cloud.CACHE.resolve():
        raise HTTPException(403, "Este relatório é de um colega. Só quem gerou pode apagá-lo da equipe.")
    err = team_cloud.delete_remote([f.name for f in path.parent.glob(base + ".*")])
    if err:
        raise HTTPException(400, err)
    removed = []
    for f in path.parent.glob(base + ".*"):
        try:
            f.unlink()
            removed.append(f.name)
        except Exception:  # noqa: BLE001
            pass
    if not removed:
        raise HTTPException(500, "Não consegui excluir o arquivo.")
    return {"ok": True, "removed": removed}


@app.exception_handler(HTTPException)
async def http_exc(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


ERRO_INTERNO = ("O app teve um erro. Tente de novo; se o erro continuar, fale com a gente pelo e-mail "
                "contato@mergedesk.com.br.")


@app.exception_handler(Exception)
async def erro_inesperado(request: Request, exc: Exception):
    """Erro que ninguém tratou: a tela recebe uma mensagem clara (antes chegava "Internal Server Error" em texto e
    aparecia "Unexpected token 'I'… is not valid JSON"). O erro completo continua no registro do servidor."""
    return JSONResponse({"error": ERRO_INTERNO, "detail": ERRO_INTERNO}, status_code=500)
