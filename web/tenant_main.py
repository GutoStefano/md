"""O app do PC rodando para UMA conta da versão web (python web/tenant_main.py, aberto pelo tenants.py).

Não muda o código do app: só troca, antes de carregar, o que depende do Windows ou de um computador
(identificação da máquina, cofre de chaves, navegador do PDF, pastas compartilhadas) e tira as rotas que
mexem no computador (abrir pasta, escolher pasta, atualizar o .exe). No navegador, o web_mode.js faz o
equivalente: abrir e baixar arquivos, abrir links.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SECRET = os.environ["SFA_TENANT_SECRET"]
MACHINE = os.environ["SFA_WEB_MACHINE"]

try:                                         # falta de memória no servidor: o sistema derruba uma conta, nunca o servidor de entrada
    with open("/proc/self/oom_score_adj", "w", encoding="ascii") as _f:
        _f.write("800")
except OSError:
    pass

from app import config  # noqa: E402  (BATIS_DATA_DIR já aponta para a pasta da conta)
from app import license as lic  # noqa: E402

# ---------------------------------------------------------------- licença: a "máquina" é a conta
lic.machine_id = lambda: MACHINE
lic.machine_name = lambda: "Navegador"
if os.environ.get("SFA_LICENSE_SERVER"):
    lic.LICENSE_SERVER = os.environ["SFA_LICENSE_SERVER"]
if os.environ.get("SFA_PUBLIC_KEY"):
    lic.PUBLIC_KEY_B64 = os.environ["SFA_PUBLIC_KEY"]

from app import pipeline  # noqa: E402

pipeline.machine = lambda: MACHINE.replace(":", "-")[:16]     # vira nome de arquivo (":" não vale no Windows)

# ---------------------------------------------------------------- pastas: sem pasta da equipe; bases públicas compartilhadas
config.team_dir = lambda: None

from app import rfb_download  # noqa: E402

if os.environ.get("SFA_SHARED_RFB_DIR"):
    _rfb = Path(os.environ["SFA_SHARED_RFB_DIR"])
    rfb_download.RFB_DIR = _rfb
    _base_path = config.screening_base_path

    def _shared_base():
        return config._find_rfb_base(_rfb) or _base_path()

    config.screening_base_path = _shared_base
_status = rfb_download.status


def _rfb_status() -> dict:
    s = _status()
    s["update"] = False                       # a base é atualizada pelo servidor, para todos
    return s


rfb_download.status = _rfb_status

from app import investors  # noqa: E402

if os.environ.get("SFA_SHARED_INVESTORS_DIR"):
    investors.DIR = Path(os.environ["SFA_SHARED_INVESTORS_DIR"])
    investors.SRC = investors.DIR / "fontes"
    investors.BASE = investors.DIR / "base.json.gz"

# ---------------------------------------------------------------- cofre de chaves da equipe (no PC é o DPAPI do Windows)
from app import team_cloud  # noqa: E402

_VAULT = hashlib.sha256(os.environ.get("SFA_TENANT_KEY", "").encode()).digest()


def _vault(data: bytes, protect: bool) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    a = AESGCM(_VAULT)
    if protect:
        nonce = os.urandom(12)
        return b"SFW1" + nonce + a.encrypt(nonce, data, b"cofre")
    if not data.startswith(b"SFW1"):
        raise OSError("cofre inválido")
    return a.decrypt(data[4:16], data[16:], b"cofre")


team_cloud._dpapi = _vault
team_cloud.start_background = lambda: None     # a equipe (chaves só nos computadores) é do app: na web, nenhuma chave no servidor

# ---------------------------------------------------------------- PDF: Chromium do servidor
from app import report  # noqa: E402

from web.pdf_seguro import com_protecao  # noqa: E402

if os.environ.get("SFA_CHROMIUM"):
    report._browser_candidates = lambda: [os.environ["SFA_CHROMIUM"]]
report._render_pdf = com_protecao(report._render_pdf)     # nenhum script roda nos relatórios impressos aqui

# O relatório da Análise quebra as páginas com JavaScript: só ele usa o Chromium com JavaScript ligado (rede fechada).
if os.environ.get("SFA_CHROMIUM_JS"):
    from types import SimpleNamespace

    from app import deck_pdf

    deck_pdf.report = SimpleNamespace(_browser_candidates=lambda: [os.environ["SFA_CHROMIUM_JS"]])

# ---------------------------------------------------------------- arquivos que ocupam muito mais depois de abertos
from app import extract  # noqa: E402

ZIP_MAX = int(os.environ.get("SFA_ZIP_MAX_MB", "400")) << 20


def _com_limite_de_zip(ler):
    """Excel e PowerPoint são arquivos compactados: 2 MB podem virar 2 GB ao abrir. O tamanho vem do próprio arquivo, antes de abrir."""
    def ler_com_limite(path):
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > ZIP_MAX:
                raise ValueError("o arquivo fica grande demais ao ser aberto")
        return ler(path)
    return ler_com_limite


extract._xlsx_text = _com_limite_de_zip(extract._xlsx_text)
extract._pptx_text = _com_limite_de_zip(extract._pptx_text)

# ---------------------------------------------------------------- o app
from fastapi import Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402

from app import __version__, jobs  # noqa: E402
from app import main as appmain  # noqa: E402

app = appmain.app

# rotas que mexem no computador: na web, o navegador faz o equivalente (web_mode.js) ou não se aplicam
_BLOCK = {"/api/data-dir/open", "/api/open-url", "/api/pickfolder", "/api/notify", "/api/brokers/aviso", "/api/open/{filename}",
          "/api/reveal/{filename}", "/api/save/{filename}", "/api/engine/detect", "/api/login/start", "/api/login/open",
          "/api/login/code", "/api/update/check", "/api/update/apply", "/api/update/progress", "/api/update/restart",
          "/api/update/handoff", "/api/screening/base/download", "/api/investors/update", "/api/license/trial", "/api/license/trial/codigo",
          "/download/{filename}", "/api/settings", "/api/screening/run", "/api/screening/cnae_contagens", "/api/screening/governo",
          "/api/screening/governo/{jid}", "/api/prospects", "/api/prospects/event", "/api/prospects/adicionar",
          "/api/prospects/config", "/api/prospects/aviso", "/api/prospects/excel", "/api/receita/ia", "/api/contatos/empresas", "/api/contatos/enriquecer",
          "/api/contatos/importar", "/api/contatos/importados/apagar", "/api/nichos", "/api/peers/buscar",
          "/api/nichos/excel", "/api/enrich", "/api/investors/status", "/api/investors/search",
          "/api/investors/detail", "/api/investors/export", "/api/buyers/target", "/api/buyers/cnae", "/api/buyers/search", "/api/buyers/export", "/docs", "/redoc", "/openapi.json",
          "/docs/oauth2-redirect", "/api/screening/schema", "/api/team", "/api/team/refresh", "/api/team/approve", "/api/team/deny",
          "/api/team/join", "/api/team/recovery-ack", "/api/team/upload-existing"}
_post_settings = appmain.post_settings
app.router.routes = [r for r in app.router.routes if getattr(r, "path", None) not in _BLOCK or
                     (r.path == "/api/settings" and "GET" in getattr(r, "methods", set()))]


# Sem licença ativa (o Gmail recusado no teste, por exemplo): só a tela de assinatura e o que já é da pessoa. Esta lista é o que fica
# aberto; toda rota nova nasce fechada. O app para PC tem a própria tela de bloqueio; aqui o servidor é de todos.
_LIVRE_POST = {"/api/license/activate", "/api/license/checkout", "/api/license/check", "/api/theme", "/api/onboarding", "/api/settings", "/api/history/delete"}
_FECHADO_GET = ("/api/cnpj/", "/api/macro", "/api/study/preview", "/api/buyers/", "/api/malha/")     # consultam fora ou entregam dados de valor
_FECHADO_SEM_TELA = {"/api/geocode/warm"}                                             # a tela chama sozinha: não reabre o bloqueio
COTA_ENVIOS = int(os.environ.get("SFA_UPLOAD_QUOTA_MB", "2048")) << 20


def _exige_licenca(metodo: str, caminho: str) -> bool:
    if metodo == "GET":
        return caminho.startswith(_FECHADO_GET)
    return caminho.startswith("/api/") and caminho not in _LIVRE_POST and not caminho.startswith("/api/job/")


def _tamanho_dos_envios() -> int:
    total = 0
    for raiz, _d, arquivos in os.walk(config.UPLOADS_DIR):
        for a in arquivos:
            try:
                total += os.path.getsize(os.path.join(raiz, a))
            except OSError:
                pass
    return total


@app.middleware("http")
async def _limites_da_web(request: Request, call_next):
    caminho = request.url.path
    if _exige_licenca(request.method, caminho):
        st = lic.status()
        if not st.get("ok"):
            msg = st.get("msg") or lic.MSG_NO_KEY
            if request.method == "GET" or caminho in _FECHADO_SEM_TELA:
                return JSONResponse({"detail": msg, "error": msg}, status_code=403)
            return JSONResponse({"detail": msg, "error": msg, "license_blocked": True}, status_code=402)
    if caminho == "/api/analyze" and request.method == "POST" and _tamanho_dos_envios() >= COTA_ENVIOS:
        msg = "Você atingiu o limite de documentos guardados. Os documentos enviados são apagados 24 horas depois do envio; tente de novo mais tarde."
        return JSONResponse({"detail": msg, "error": msg}, status_code=413)
    return await call_next(request)


@app.middleware("http")
async def _only_gateway(request: Request, call_next):
    """Só o servidor de entrada fala com este processo (cada conta tem o seu segredo)."""
    if not hmac.compare_digest(request.headers.get("x-sfa-tenant", ""), SECRET):
        return JSONResponse({"detail": "Proibido."}, status_code=403)
    return await call_next(request)


@app.get("/_tenant/health")
def _health():
    return {"ok": True, "version": __version__}


@app.get("/_tenant/busy")
def _busy():
    return {"busy": jobs.has_running_jobs()}


@app.post("/api/settings")
async def _settings(payload: dict):
    """Na web, pasta da equipe, servidor de atualização e chave não se configuram por aqui."""
    for k in ("team_dir", "update_url", "license_key"):
        payload.pop(k, None)
    if "analyst_initials" in payload:
        payload["analyst_initials"] = " ".join(str(payload["analyst_initials"]).split())[:40]
    return await _post_settings(payload)


_schema = appmain.screening_schema


@app.get("/api/screening/schema")
def _screening_schema():
    """Igual ao do app, sem o caminho da base no servidor."""
    d = _schema()
    d.pop("base_path", None)
    return d


@app.get("/api/team")
def _team():
    """A equipe na nuvem é do app: as chaves ficam só nos computadores aprovados."""
    return {"state": "desligado", "error": "", "devices": [], "team": "", "last_sync": "", "queue": 0, "my_fp": "", "recovery_code": None, "mode": "nuvem"}


_history = jobs.history


def _history_seguro():
    """O veredito vai para a tela como veio do arquivo: aqui só passa texto simples."""
    itens = _history()
    for i in itens:
        if isinstance(i.get("verdict"), str):
            i["verdict"] = re.sub(r"[^\w \-/]", "", i["verdict"])[:40]
    return itens


jobs.history = _history_seguro


SO_NO_APP = "A Prospecção proprietária está disponível só no app. Baixe em mergedesk.com.br."
SO_NO_APP_IV = "A Prospecção de investidores está disponível só no app. Baixe em mergedesk.com.br."
SO_NO_APP_BY = "A Lista de compradores está disponível só no app. Baixe em mergedesk.com.br."


def _recusa(msg: str) -> JSONResponse:
    return JSONResponse({"error": msg, "detail": msg, "so_no_app": True}, status_code=403)


@app.post("/api/screening/run")
@app.post("/api/screening/cnae_contagens")
@app.post("/api/screening/governo")
@app.get("/api/screening/governo/{jid}")
@app.get("/api/prospects")
@app.post("/api/prospects/event")
@app.post("/api/prospects/adicionar")
@app.post("/api/prospects/config")
@app.post("/api/prospects/aviso")
@app.post("/api/prospects/excel")
@app.post("/api/receita/ia")
@app.post("/api/nichos")
@app.post("/api/nichos/excel")
@app.post("/api/peers/buscar")
@app.post("/api/enrich")
def _so_no_app():
    """Na web esta aba fica fechada: uma consulta ampla à base da Receita ocupa quase toda a memória do servidor."""
    return _recusa(SO_NO_APP)


@app.get("/api/investors/status")
@app.post("/api/investors/search")
@app.post("/api/investors/detail")
@app.post("/api/investors/export")
def _so_no_app_iv():
    """Prospecção de investidores: só no app (decisão de 07/11/2026)."""
    return _recusa(SO_NO_APP_IV)


@app.get("/api/buyers/target")
@app.get("/api/buyers/cnae")
@app.post("/api/buyers/search")
@app.post("/api/buyers/export")
def _so_no_app_by():
    """Lista de compradores: só no app (decisão de 07/11/2026)."""
    return _recusa(SO_NO_APP_BY)


@app.get("/api/update/check")
def _update_check():
    return {"available": False, "current": __version__, "frozen": True, "web": True}


@app.get("/download/{filename}")
def _download(filename: str, inline: int = 0):
    """Baixa um relatório. PDF pode abrir no navegador; HTML e Markdown sempre baixam (nunca rodam na página)."""
    path = appmain._resolve_output(filename)
    if not path:
        return JSONResponse({"detail": "Arquivo não encontrado."}, status_code=404)
    ext = path.suffix.lower()
    show = bool(inline) and ext == ".pdf"
    return FileResponse(str(path), media_type=appmain._MEDIA[ext], filename=path.name,
                        content_disposition_type="inline" if show else "attachment",
                        headers={"x-content-type-options": "nosniff", "content-security-policy": "sandbox"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["SFA_TENANT_PORT"]), log_level="warning", access_log=False)

