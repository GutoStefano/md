"""Servidor de entrada da versão web: login, sessão e repasse de cada pedido ao processo da conta.

    uvicorn web.gateway:app --host 0.0.0.0 --port 8080

Tudo o que o navegador pede passa por aqui. Sem sessão válida, nada chega ao app. Cada conta tem o seu processo
(tenants.py); os arquivos estáticos do app saem direto daqui. O teste grátis é criado aqui, falando com o
servidor de licenças com o segredo da web (o e-mail já vem confirmado pelo login).
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import auth, settings, store, tenants

log = logging.getLogger("sfa.web")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

AUTH = auth.provider()
TENANTS = tenants.Manager()
HTTP = httpx.AsyncClient(timeout=httpx.Timeout(connect=10, read=1800, write=600, pool=30), follow_redirects=False)
WEB_STATIC = settings.ROOT / "web" / "static"
EMAIL_RX = re.compile(r"^[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']{2,}$")
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding",
       "upgrade", "host", "cookie", "authorization", "x-sfa-tenant", "content-length"}


@contextlib.asynccontextmanager
async def lifespan(_app):
    miss = settings.check()
    if miss:
        raise RuntimeError("Configuração incompleta: " + ", ".join(miss))

    async def housekeeping():
        voltas = 0
        while True:
            await asyncio.sleep(5)
            voltas += 1
            try:
                await TENANTS.apagar_pedidas()              # pedidos de exclusão de conta (web/apagar_conta.py)
                if voltas % 12 == 0:
                    await TENANTS.reap()
                    await asyncio.to_thread(tenants.sweep_uploads)
            except Exception as e:  # noqa: BLE001
                log.warning("limpeza: %s", e)
    task = asyncio.create_task(housekeeping())
    await asyncio.to_thread(tenants.sweep_uploads)
    yield
    task.cancel()
    TENANTS.stop_all()
    await HTTP.aclose()


app = FastAPI(title="MergeDesk web", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/privacidade")
@app.get("/static/privacidade.html")
def privacidade():
    """A política da versão web, pública. O endereço em /static é o que a janela de privacidade do app abre."""
    return HTMLResponse((WEB_STATIC / "privacidade.html").read_text(encoding="utf-8"), headers={"content-security-policy": CSP_POLITICA})


app.mount("/static", StaticFiles(directory=str(settings.ROOT / "static")), name="static")
app.mount("/_web/static", StaticFiles(directory=str(WEB_STATIC)), name="web_static")

CSP = ("default-src 'self'; script-src 'self' https://challenges.cloudflare.com; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; "
       "img-src 'self' data: blob:; connect-src 'self'; frame-src 'self' https://challenges.cloudflare.com; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
CSP_POLITICA = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")     # abre numa janela dentro do app
ABERTOS_SEM_LOGIN = {"/static/favicon.png", "/static/privacidade.html"}             # o resto de /static é o código da interface
EM_IFRAME = {"/privacidade", "/static/privacidade.html"}


def client_ip(request: Request) -> str:
    return (request.headers.get(settings.CLIENT_IP_HEADER) or (request.client.host if request.client else "") or "").strip()[:64]


@app.middleware("http")
async def guard(request: Request, call_next):
    # pedido que muda algo precisa vir desta mesma página (barra outro site usando o cookie da pessoa)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin") or ""
        site = request.headers.get("sec-fetch-site") or ""
        host = request.headers.get("host") or ""
        same = (urlsplit(origin).netloc == host) if origin else site in ("same-origin", "none")
        if not same:
            return JSONResponse({"detail": "Pedido recusado."}, status_code=403)
    caminho = request.url.path
    if caminho.startswith("/static/") and caminho not in ABERTOS_SEM_LOGIN and not current_user(request):
        resp = JSONResponse({"detail": "Entre de novo.", "login": True}, status_code=401)
    else:
        resp = await call_next(request)
    h = resp.headers
    h.setdefault("content-security-policy", CSP)
    h["x-frame-options"] = "SAMEORIGIN" if caminho in EM_IFRAME else "DENY"
    h["x-content-type-options"] = "nosniff"
    h["referrer-policy"] = "same-origin"
    h["permissions-policy"] = "camera=(), microphone=(), geolocation=()"
    if caminho.startswith(("/static/", "/_web/static/")):
        # o navegador confere a cada abertura (resposta curta quando nada mudou): depois de uma atualização da web,
        # ninguém fica com o estilo ou o script velho guardado
        h.setdefault("cache-control", "no-cache")
    if settings.SECURE_COOKIE:
        h["strict-transport-security"] = "max-age=31536000; includeSubDomains"
    return resp


# ---------------------------------------------------------------- limites de tentativas (memória)
_hits: dict[str, deque] = defaultdict(deque)
_HITS_MAX = 100_000             # chaves na memória; acima disso, chave nova é recusada (nunca se apaga bloqueio que está valendo)
_JANELA_MAX = 3600              # a maior janela usada nos limites abaixo
_poda = [0.0]


def _podar(now: float) -> None:
    if now - _poda[0] < 60:
        return
    _poda[0] = now
    for k in [k for k, q in _hits.items() if not q or q[-1] < now - _JANELA_MAX]:
        del _hits[k]


def too_many(key: str, limit: int, window_s: int) -> bool:
    now = time.time()
    if key not in _hits and len(_hits) >= _HITS_MAX:
        _podar(now)
        if len(_hits) >= _HITS_MAX:
            return True
    q = _hits[key]
    while q and q[0] < now - window_s:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


def current_user(request: Request) -> dict | None:
    return store.session_user(request.cookies.get(settings.COOKIE, ""))


# ---------------------------------------------------------------- login
@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/entrar")
def entrar(request: Request):
    if current_user(request):
        return RedirectResponse("/", status_code=303)
    html = (WEB_STATIC / "entrar.html").read_text(encoding="utf-8").replace("__SITE_KEY__", settings.TURNSTILE_SITE_KEY)
    return HTMLResponse(html, headers={"cache-control": "no-store"})


@app.post("/_web/login/send")
async def login_send(request: Request):
    b = await _json(request)
    email = str(b.get("email") or "").strip().lower()[:120]
    ip = client_ip(request)
    if not EMAIL_RX.match(email):
        return JSONResponse({"detail": "Informe um e-mail válido."}, status_code=400)
    if too_many("ip:" + ip, 20, 3600) or too_many("send:" + email, 4, 900):
        return JSONResponse({"detail": "Muitos pedidos de código. Aguarde alguns minutos e tente de novo."}, status_code=429)
    if not await auth.turnstile_ok(str(b.get("turnstile") or ""), ip):
        return JSONResponse({"detail": "Não consegui confirmar que você não é um robô. Tente de novo.", "code": "robo"}, status_code=403)
    try:
        await AUTH.send(email)
    except auth.AuthError as e:
        return JSONResponse({"detail": str(e)}, status_code=400)
    return {"ok": True, "email": email}


@app.post("/_web/login/verify")
async def login_verify(request: Request):
    b = await _json(request)
    email = str(b.get("email") or "").strip().lower()[:120]
    code = re.sub(r"\D", "", str(b.get("code") or ""))[:10]   # o tamanho do código é configurado no Supabase
    if not EMAIL_RX.match(email) or len(code) < 6:
        return JSONResponse({"detail": "Digite o código que chegou no seu e-mail."}, status_code=400)
    if too_many("vip:" + client_ip(request), 40, 900) or too_many("verify:" + email, 10, 900):
        return JSONResponse({"detail": "Muitas tentativas. Aguarde alguns minutos."}, status_code=429)
    try:
        email = await AUTH.verify(email, code)
    except auth.AuthError as e:
        return JSONResponse({"detail": str(e)}, status_code=400)
    user = store.user_for_email(email)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(settings.COOKIE, store.new_session(user["id"]), max_age=settings.SESSION_DAYS * 86400,
                    httponly=True, secure=settings.SECURE_COOKIE, samesite="lax", path="/")
    return resp


@app.post("/_web/logout")
async def logout(request: Request):
    store.end_session(request.cookies.get(settings.COOKIE, ""))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(settings.COOKIE, path="/")
    return resp


@app.get("/_web/me")
def me(request: Request):
    u = current_user(request)
    if not u:
        return JSONResponse({"detail": "Entre de novo."}, status_code=401)
    return {"email": u["email"]}


if settings.DEV and isinstance(AUTH, auth.DevAuth):
    @app.get("/_web/dev/code")
    def dev_code(email: str):
        """Só em desenvolvimento: o último código enviado (para testes automáticos)."""
        return {"code": AUTH.last_code(email.strip().lower())}


async def _json(request: Request) -> dict:
    try:
        b = await request.json()
        return b if isinstance(b, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------- teste grátis (travas da web no servidor de licenças)
def _need_user(request: Request):
    u = current_user(request)
    if not u:
        return None, JSONResponse({"detail": "Sua sessão terminou. Entre de novo.", "login": True}, status_code=401)
    return u, None


@app.post("/api/license/trial")
async def trial(request: Request):
    u, err = _need_user(request)
    if err:
        return err
    b = await _json(request)
    payload = {"email": u["email"], "name": str(b.get("name") or "").strip()[:80], "fund": str(b.get("fund") or "").strip()[:120],
               "machine": settings.machine_for(u["id"]), "client_ip": client_ip(request)}
    try:
        r = await HTTP.post(settings.LICENSE_SERVER + "/v1/web/trial", json=payload,
                            headers={"x-web-secret": settings.WEB_GATEWAY_SECRET, "User-Agent": "MergeDesk-web"}, timeout=30)
        d = r.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"detail": "Sem conexão com o servidor de licenças. Tente de novo em instantes."}, status_code=502)
    if r.status_code != 200 or not d.get("key"):
        return JSONResponse({"detail": d.get("error") or "Não foi possível iniciar o teste.", "code": d.get("code", "")}, status_code=400)
    t = await TENANTS.get(u)
    a = await HTTP.post(t.base + "/api/license/activate", json={"key": d["key"]}, headers={"x-sfa-tenant": t.secret})
    out = a.json()
    if a.status_code != 200:
        return JSONResponse({"detail": out.get("detail") or "Não foi possível ativar o teste."}, status_code=400)
    return {**out, "existing": bool(d.get("existing"))}


@app.post("/_web/trial-request")
async def trial_request(request: Request):
    u, err = _need_user(request)
    if err:
        return err
    b = await _json(request)
    try:
        r = await HTTP.post(settings.LICENSE_SERVER + "/v1/web/trial/pedido", headers={"x-web-secret": settings.WEB_GATEWAY_SECRET},
                            json={"email": u["email"], "name": str(b.get("name") or "")[:80], "fund": str(b.get("fund") or "")[:120],
                                  "msg": str(b.get("msg") or "")[:600]}, timeout=20)
    except Exception:  # noqa: BLE001
        return JSONResponse({"detail": "Sem conexão com o servidor. Tente de novo em instantes."}, status_code=502)
    if r.status_code != 200:
        return JSONResponse({"detail": (r.json() or {}).get("error") or "Não foi possível enviar o pedido."}, status_code=400)
    return {"ok": True}


# ---------------------------------------------------------------- navegador com o JavaScript desligado
def _navegador(ua: str) -> str:
    """Só para abrir primeiro o passo a passo do navegador da pessoa. A ordem importa: o Edge também diz "Chrome"."""
    for trecho, nome in (("iPhone", "iphone"), ("iPad", "iphone"), ("Android", "android"), ("Edg/", "edge"),
                         ("Firefox/", "firefox"), ("Chrome/", "chrome"), ("Safari/", "safari")):
        if trecho in (ua or ""):
            return nome
    return ""


@app.get("/ligar-javascript")
def ligar_javascript(request: Request):
    """Página sem JavaScript, para quem chegou sem ele. Não exige login."""
    html = (WEB_STATIC / "ligar-javascript.html").read_text(encoding="utf-8")
    atual = _navegador(request.headers.get("user-agent", ""))
    for nome in ("chrome", "edge", "firefox", "safari", "iphone", "android"):
        html = html.replace(f"__{nome}__", "open" if nome == atual else "")
    return HTMLResponse(html, headers={"cache-control": "no-store"})


# ---------------------------------------------------------------- todo o resto: o app da conta
def _versao(nome: str) -> str:
    """Pedaço do hash do arquivo: o endereço muda quando o conteúdo muda, e nenhum navegador fica com a cópia velha."""
    import hashlib
    return hashlib.sha256((WEB_STATIC / nome).read_bytes()).hexdigest()[:10]


INJECT = ('<noscript><meta http-equiv="refresh" content="0;url=/ligar-javascript"></noscript>'
          f'<link rel="stylesheet" href="/_web/static/web_mode.css?v={_versao("web_mode.css")}">'
          f'<script src="/_web/static/web_mode.js?v={_versao("web_mode.js")}"></script>')


# Tarefas que ocupam muita memória ou o gerador de PDF: uma por conta e poucas no servidor, para uma conta não derrubar as outras.
PESADAS = {"api/buyers/search", "api/buyers/export", "api/investors/export", "api/pipeline/report", "api/pipeline/client-report", "api/analysis/pdf"}
_pesadas: set[str] = set()


def _reservar_pesada(user_id: str) -> str:
    """Mensagem de recusa, ou vazio se conseguiu a vaga."""
    if user_id in _pesadas:
        return "Sua tarefa anterior ainda está rodando. Aguarde ela terminar e tente de novo."
    if len(_pesadas) >= settings.MAX_HEAVY:
        return "O servidor está ocupado agora. Tente de novo em instantes."
    _pesadas.add(user_id)
    return ""


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy(path: str, request: Request):
    u = current_user(request)
    if not u:
        if request.method == "GET" and not path.startswith(("api/", "download/")):
            return RedirectResponse("/entrar", status_code=303)
        return JSONResponse({"detail": "Sua sessão terminou. Entre de novo.", "login": True}, status_code=401)
    size = int(request.headers.get("content-length") or 0)
    if size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        return JSONResponse({"detail": f"Arquivos grandes demais (máximo de {settings.MAX_UPLOAD_MB} MB por envio)."}, status_code=413)
    pesada = request.method == "POST" and path in PESADAS
    if pesada:
        msg = _reservar_pesada(u["id"])
        if msg:
            return JSONResponse({"detail": msg, "error": msg}, status_code=429)

    def soltar():
        if pesada:
            _pesadas.discard(u["id"])

    try:
        t = await TENANTS.get(u)
    except RuntimeError as e:
        soltar()
        return JSONResponse({"detail": str(e)}, status_code=503)
    t.last = time.time()
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    headers["x-sfa-tenant"] = t.secret

    async def body():
        got = 0
        async for chunk in request.stream():
            got += len(chunk)
            if got > settings.MAX_UPLOAD_MB * 1024 * 1024:
                raise ValueError("envio grande demais")
            yield chunk

    req = HTTP.build_request(request.method, t.base + "/" + path, params=request.url.query or None, headers=headers,
                             content=body() if request.method != "GET" else None)
    try:
        r = await HTTP.send(req, stream=True)
    except (httpx.HTTPError, ValueError) as e:
        log.warning("repasse falhou (%s): %s", path, e)
        soltar()
        return JSONResponse({"detail": "O app da sua conta não respondeu. Tente de novo."}, status_code=502)
    out = {k: v for k, v in r.headers.items() if k.lower() not in HOP and k.lower() != "content-encoding"}
    if path == "" and request.method == "GET" and "text/html" in r.headers.get("content-type", ""):
        html = (await r.aread()).decode("utf-8")
        await r.aclose()
        html = html.replace("<head>", "<head>" + INJECT, 1)
        return HTMLResponse(html, status_code=r.status_code, headers={"cache-control": "no-store"})

    async def fluxo():
        try:
            async for pedaco in r.aiter_bytes():
                yield pedaco
        finally:
            await r.aclose()
            soltar()

    return StreamingResponse(fluxo(), status_code=r.status_code, headers=out)

