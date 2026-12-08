"""Teste de invasão da versão web. Ataca só o servidor LOCAL de teste, com contas e dados falsos; nunca aponta para a produção.

Rode com:  python web/tests/rodar_teste.py [pasta] --invasao   (ele sobe os servidores e chama este arquivo)

Cada checagem descreve o que o atacante NÃO pode conseguir. Não cobre o Linux de verdade (permissões entre usuários do
sistema, Docker, Caddy), o Supabase real nem a IA real: isso fica para o teste no servidor e para a empresa especializada.
"""
from __future__ import annotations

import http.client
import http.server
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

HOST, PORT, LIC = "127.0.0.1", 8897, 8899
OUT = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="invasao_")
DATA = Path(os.environ["SFA_DATA_ROOT"])
RAIZ = Path(__file__).resolve().parents[2]
results: list[tuple[str, bool, str]] = []
_ip = [0]
XSS = "<img data-xss=1 src=x onerror=\"window.__xss=1\"><script>window.__xss=2</script>' onmouseover='window.__xss=3' \" onfocus=\"window.__xss=4\" data-xss=\""


def check(nome: str, ok, info: str = "") -> None:
    results.append((nome, bool(ok), str(info)[:300]))
    print(("ok  " if ok else "FALHOU ") + nome + (f"  [{str(info)[:300]}]" if info and not ok else ""), flush=True)


def ip() -> str:
    _ip[0] += 1
    return f"10.77.{_ip[0] >> 8}.{_ip[0] & 255}"


class R:
    def __init__(self, status, headers, body):
        self.status, self.h, self.body = status, {k.lower(): v for k, v in headers}, body
        self.all = headers

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.body)
        except Exception:  # noqa: BLE001
            return {}


def call(method, path, body=None, headers=None, cookie=None, port=PORT, origin=True, timeout=90) -> R:
    c = http.client.HTTPConnection(HOST, port, timeout=timeout)
    h = {"fly-client-ip": ip()}
    if method not in ("GET", "HEAD") and origin:
        h["Origin"] = f"http://{HOST}:{port}"
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
        h["content-type"] = "application/json"
    if cookie:
        h["Cookie"] = f"sfa_sessao={cookie}"
    h.update(headers or {})
    try:
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return R(r.status, r.getheaders(), r.read())
    except Exception as e:  # noqa: BLE001
        return R(0, [], str(e).encode())
    finally:
        c.close()


def cookie_of(r: R) -> str:
    m = re.search(r"sfa_sessao=([^;]+)", r.h.get("set-cookie", ""))
    return m.group(1) if m else ""


def login(email: str, port=PORT) -> str:
    call("POST", "/_web/login/send", {"email": email}, port=port)
    code = call("GET", "/_web/dev/code?email=" + email, port=port).json().get("code", "")
    return cookie_of(call("POST", "/_web/login/verify", {"email": email, "code": code}, port=port))


def account(email: str) -> Path:
    db = sqlite3.connect(f"file:{DATA / 'web.sqlite3'}?mode=ro", uri=True)
    try:
        return DATA / "contas" / db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()[0]
    finally:
        db.close()


def plantar(email: str, nome: str, extra: dict | None = None) -> None:
    """Põe um relatório fictício na pasta da conta, como se a análise tivesse rodado."""
    out = account(email) / "dados" / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{nome}.pdf").write_bytes(b"%PDF-1.4 relatorio-secreto-" + email.encode())
    (out / f"{nome}.json").write_text(json.dumps({"company_name": "Empresa secreta", "kind": "scorecard", "verdict": "PASS", **(extra or {})}), encoding="utf-8")


def esperar_job(r: R, ck: str, prazo: float = 90) -> None:
    """Uma análise por vez: antes do próximo envio, espera a anterior terminar (com a IA simulada, ela falha logo depois de ler os arquivos)."""
    job = r.json().get("job_id")
    fim = time.time() + prazo
    while job and time.time() < fim:
        j = call("GET", f"/api/job/{job}", cookie=ck).json()
        if j.get("status") in ("done", "error", "failed", "cancelled") or j.get("error") or not j:
            time.sleep(0.5)
            return
        time.sleep(0.4)


def rotas_do_app() -> list[tuple[str, str]]:
    src = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
    return re.findall(r'^@app\.(get|post)\("([^"]+)"\)', src, re.M)


def vazou(r: R) -> bool:
    return any(m in r.body for m in (b"SFA_MASTER_KEY", b"import os", b"from __future__", b"SQLite format", b"def "))


# ------------------------------------------------------------------------------------------------ sem login
def sem_login() -> None:
    falhas = []
    for metodo, rota in rotas_do_app():
        p = re.sub(r"\{[^}]+\}", "x", rota)
        if p == "/":
            continue
        r = call(metodo.upper(), p, {} if metodo == "post" else None)
        if not (r.status in (401, 303) and b"Empresa" not in r.body):
            falhas.append(f"{metodo} {p} = {r.status}")
    check("sem login: nenhuma rota do app responde", not falhas, falhas)
    for p in ("/_tenant/health", "/_tenant/busy", "/docs", "/openapi.json", "/redoc"):
        r = call("GET", p)
        check(f"sem login: {p} não abre", r.status == 303 and r.h.get("location") == "/entrar", r.status)
    check("sem login: /_web/me recusa", call("GET", "/_web/me").status == 401)
    for ruim in ("' OR 1=1 --", "x" * 5000, "../../etc/passwd", "\x7f"):
        try:
            r = call("GET", "/_web/me", cookie=ruim)
        except Exception:  # noqa: BLE001
            continue
        check(f"sem login: cookie forjado não entra ({ruim[:12]!r})", r.status in (400, 401, 0), r.status)
    r = call("GET", "/static/app.js")
    check("sem login: o código da interface não é público", r.status in (401, 303), r.status)
    check("sem login: o ícone da tela de login continua público", call("GET", "/static/favicon.png").status == 200)
    check("sem login: a tela de login abre", call("GET", "/entrar").status == 200)
    for p in ("/static/..%2f..%2fapp%2fmain.py", "/static/%2e%2e/%2e%2e/web/settings.py", "/static/..%5c..%5capp%5cmain.py", "/static/../app/main.py",
              "/_web/static/..%2f..%2fgateway.py", "/_web/static/%2e%2e%2fsettings.py", "/_web/static/../settings.py", "/_web/static/..%5csettings.py",
              "/_web/static/....//settings.py", "/_web/static/%252e%252e/settings.py"):
        r = call("GET", p)
        check(f"sem login: caminho {p} não lê arquivo do servidor", not (r.status == 200 and vazou(r)), r.status)
    r = call("OPTIONS", "/api/settings", headers={"Origin": "https://ataque.example", "Access-Control-Request-Method": "POST"})
    check("sem login: outro site não ganha permissão (CORS)", "access-control-allow-origin" not in r.h, r.h.get("access-control-allow-origin"))
    check("sem login: TRACE não devolve o pedido", call("TRACE", "/").status in (401, 403, 405))
    for p in ("//ataque.example/", "/\\ataque.example/", "/%2f%2fataque.example", "/entrar?next=https://ataque.example"):
        r = call("GET", p)
        loc = r.h.get("location", "")
        check(f"sem login: {p} não redireciona para fora", "ataque.example" not in loc, loc)
    r = call("GET", "/nada", headers={"Host": "ataque.example"})
    check("sem login: Host falso não entra no redirecionamento", "ataque.example" not in r.h.get("location", ""), r.h.get("location"))
    for cab, val in (("Content-Length", "abc"), ("Content-Length", "-5")):
        r = call("POST", "/_web/login/send", b"{}", headers={cab: val})
        check(f"sem login: {cab}: {val} não derruba o servidor", r.status != 500, r.status)


# ------------------------------------------------------------------------------------------------ login
def tela_login() -> None:
    alvo = "alvo-forca@bruta-teste.com.br"
    call("POST", "/_web/login/send", {"email": alvo})
    code = call("GET", "/_web/dev/code?email=" + alvo).json().get("code")
    errado = "000000" if code != "000000" else "000001"
    codes = [call("POST", "/_web/login/verify", {"email": alvo, "code": errado}).status for _ in range(14)]
    check("login: força bruta no código é barrada", 429 in codes, codes)
    call("POST", "/_web/login/send", {"email": alvo})
    code = call("GET", "/_web/dev/code?email=" + alvo).json().get("code")
    r = call("POST", "/_web/login/verify", {"email": alvo, "code": code})
    check("login: nem o código certo entra durante o bloqueio", r.status == 429 and not cookie_of(r), r.status)

    # limpar a memória de tentativas: encher o limite com e-mails diferentes não pode zerar o bloqueio de quem está sendo atacado
    t = time.time()
    n = 0
    c = http.client.HTTPConnection(HOST, PORT, timeout=30)
    while n < 20100 and time.time() - t < 150:
        c.request("POST", "/_web/login/verify", body=json.dumps({"email": f"f{n}@x-teste.com.br", "code": "000000"}),
                  headers={"Origin": f"http://{HOST}:{PORT}", "content-type": "application/json", "fly-client-ip": f"10.{60 + (n >> 16)}.{(n >> 8) & 255}.{n & 255}"})
        c.getresponse().read()
        n += 1
    c.close()
    r = call("POST", "/_web/login/verify", {"email": alvo, "code": errado})
    check("login: inundar o servidor com tentativas não apaga o bloqueio", r.status == 429, f"{n} pedidos, resposta {r.status}")
    for i in range(45):
        r = call("POST", "/_web/login/verify", {"email": f"g{i}@x-teste.com.br", "code": "000000"}, headers={"fly-client-ip": "10.59.0.1"})
    check("login: uma só rede tentando vários e-mails também é barrada", r.status == 429, r.status)

    email = "reuso@login-teste.com.br"
    call("POST", "/_web/login/send", {"email": email})
    code = call("GET", "/_web/dev/code?email=" + email).json().get("code")
    r = call("POST", "/_web/login/verify", {"email": email, "code": code})
    ck = cookie_of(r)
    check("login: o código entra uma vez", bool(ck))
    sc = r.h.get("set-cookie", "").lower()
    check("login: JavaScript não lê o cookie e outro site não o envia", "httponly" in sc and "samesite=lax" in sc, sc)
    check("login: o mesmo código não entra de novo", not cookie_of(call("POST", "/_web/login/verify", {"email": email, "code": code})))
    for ruim in ("a@b.com\r\nBcc: x@y.com", "<script>@x.com", "a'@b.com", "a b@c.com", "x" * 300 + "@b.com.br", "@b.com", "a@b"):
        r = call("POST", "/_web/login/send", {"email": ruim})
        check(f"login: e-mail inválido é recusado ({ruim[:18]!r})", r.status == 400, r.status)
    r = call("POST", "/_web/login/verify", {"email": ["a"], "code": {"$ne": 1}})
    check("login: tipos estranhos não derrubam", r.status == 400, r.status)
    check("sair: a sessão funciona antes", call("GET", "/_web/me", cookie=ck).status == 200)
    call("POST", "/_web/logout", cookie=ck)
    check("sair: o cookie antigo morre no servidor", call("GET", "/_web/me", cookie=ck).status == 401)


# ------------------------------------------------------------------------------------------------ pedidos vindos de outro site
def csrf(ck: str) -> None:
    for nome, h in (("outro site", {"Origin": "https://ataque.example"}), ("origem nula", {"Origin": "null"}),
                    ("Origin parecido", {"Origin": f"http://{HOST}:{PORT}.ataque.example"}),
                    ("sem Origin e cross-site", {"Sec-Fetch-Site": "cross-site"}), ("sem Origin e same-site", {"Sec-Fetch-Site": "same-site"}), ("sem nada", {})):
        for p, corpo in (("/_web/logout", {}), ("/api/settings", {"user_name": "invadido"}), ("/api/license/activate", {"key": "x"}), ("/_web/login/verify", {"email": "a@b.com.br", "code": "123456"})):
            r = call("POST", p, corpo, cookie=ck, origin=False, headers=h)
            check(f"CSRF: {nome} em {p} é recusado", r.status == 403, r.status)
    check("CSRF: a sessão continua viva depois dos ataques", call("GET", "/_web/me", cookie=ck).status == 200)
    check("CSRF: o nome não mudou", "invadido" not in call("GET", "/api/settings", cookie=ck).text)
    r = call("GET", "/", cookie=ck)
    check("cabeçalhos: página não entra em iframe de outro site", "frame-ancestors 'none'" in r.h.get("content-security-policy", "") and r.h.get("x-frame-options") == "DENY")
    csp = r.h.get("content-security-policy", "")
    check("cabeçalhos: página não roda script embutido nem de fora", "script-src 'self'" in csp and "unsafe-inline" not in csp.split("script-src")[1].split(";")[0], csp)
    check("cabeçalhos: tipo de arquivo não é adivinhado", r.h.get("x-content-type-options") == "nosniff")


# ------------------------------------------------------------------------------------------------ uma conta tentando ler a outra
def entre_contas(a: str, b: str, ea: str) -> None:
    conta_a = account(ea).name
    nome = "Segredo_A_20261106_100000"
    plantar(ea, nome)
    check("contas: a dona baixa o próprio relatório", call("GET", f"/download/{nome}.pdf", cookie=a).status == 200)
    ataques = [f"/download/{nome}.pdf", f"/download/..%2f..%2f{conta_a}%2fdados%2foutputs%2f{nome}.pdf", f"/download/..%5c..%5c{conta_a}%5cdados%5coutputs%5c{nome}.pdf",
               f"/api/preview?file=../../{conta_a}/dados/outputs/{nome}.pdf", f"/api/pipeline/deal?file=../../{conta_a}/dados/outputs/{nome}.pdf",
               f"/%2e%2e/%2e%2e/{conta_a}/dados/outputs/{nome}.pdf", f"/static/../../contas/{conta_a}/dados/outputs/{nome}.pdf",
               "/download/..%2f..%2f..%2fweb.sqlite3", "/download/..%5c..%5c..%5cweb.sqlite3", "/download/%2e%2e%2f%2e%2e%2f%2e%2e%2fweb.sqlite3"]
    for p in ataques:
        r = call("GET", p, cookie=b)
        check(f"contas: {p[:64]} não entrega nada a outra conta", b"relatorio-secreto" not in r.body and b"Empresa secreta" not in r.body and b"SQLite format" not in r.body, r.status)
    for corpo in ({"file": f"../../{conta_a}/dados/outputs/{nome}.pdf"}, {"file": f"..\\..\\{conta_a}\\dados\\outputs\\{nome}.pdf"}, {"file": f"{nome}.pdf"}):
        call("POST", "/api/history/delete", corpo, cookie=b)
        r = call("POST", "/api/analysis/pdf", corpo, cookie=b)
        check("contas: outra conta não gera PDF do relatório alheio", r.status in (402, 403, 404), r.status)
    check("contas: outra conta não apagou o relatório", (account(ea) / "dados" / "outputs" / f"{nome}.pdf").exists())
    check("contas: o histórico não mostra o da outra", nome not in call("GET", "/api/history", cookie=b).text)


def portas_das_contas() -> list[dict]:
    cmd = ("$p=Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'tenant_main' } | Select-Object -ExpandProperty ProcessId;"
           "Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $p -contains $_.OwningProcess } | "
           "Select-Object LocalAddress,LocalPort,OwningProcess | ConvertTo-Json -Compress")
    t = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=60).stdout.strip()
    d = json.loads(t) if t else []
    return d if isinstance(d, list) else [d]


def processo_direto() -> None:
    portas = portas_das_contas()
    check("processo da conta: há processos para atacar", bool(portas), portas)
    for x in portas:
        check(f"processo da conta: só escuta na própria máquina ({x['LocalPort']})", x["LocalAddress"] == "127.0.0.1", x["LocalAddress"])
        for p in ("/api/license", "/api/history", "/static/app.js", "/_tenant/health", "/"):
            sem = call("GET", p, port=x["LocalPort"], origin=False)
            errado = call("GET", p, port=x["LocalPort"], headers={"x-sfa-tenant": "chute-errado"})
            check(f"processo da conta: {p} sem o segredo é recusado", sem.status == 403 and errado.status == 403, (sem.status, errado.status))
        r = call("GET", "/api/license", port=x["LocalPort"], headers={"x-sfa-tenant": "çã".encode("utf-8").decode("latin-1")})
        check("processo da conta: segredo com acento não passa", r.status != 200, r.status)


# ------------------------------------------------------------------------------------------------ rotas do PC e configurações
def rotas_de_pc(ck: str) -> None:
    for m, p in (("POST", "/api/data-dir/open"), ("POST", "/api/open-url"), ("POST", "/api/pickfolder"), ("POST", "/api/notify"), ("POST", "/api/open/x.pdf"),
                 ("POST", "/api/reveal/x.pdf"), ("POST", "/api/save/x.pdf"), ("POST", "/api/engine/detect"), ("POST", "/api/login/start"), ("POST", "/api/login/open"),
                 ("POST", "/api/login/code"), ("POST", "/api/update/apply"), ("POST", "/api/update/restart"), ("POST", "/api/update/handoff"), ("POST", "/api/investors/update"),
                 ("POST", "/api/screening/base/download")):
        r = call(m, p, {}, cookie=ck)
        check(f"rotas de PC: {p} não existe na web", r.status in (404, 405), r.status)
    for p in ("/docs", "/redoc", "/openapi.json"):
        r = call("GET", p, cookie=ck)
        check(f"rotas de PC: {p} não mostra o mapa do sistema", r.status == 404 or "paths" not in r.text, r.status)
    for p in ("/api/screening/run", "/api/enrich"):
        check(f"rotas de PC: {p} fica só no app", call("POST", p, {"filters": {}, "companies": [{"cnpj": "1"}]}, cookie=ck).status == 403)
    call("POST", "/api/settings", {"team_dir": "C:\\Windows", "update_url": "http://ataque.example", "license_key": "SFA-XXXX-XXXX-XXXX-XXXX"}, cookie=ck)
    s = call("GET", "/api/settings", cookie=ck).json()
    check("configurações: a web não aceita pasta, servidor de atualização nem chave por aqui", not s.get("team_dir") and not s.get("update_url"), s)
    for p, c in (("/api/settings", {"analyst_initials": {"a": 1}}), ("/api/settings", {"user_name": ["x"]}), ("/api/settings", {"team_dir": 5}), ("/api/settings", {"ev_multiple": {"a": 1}}),
                 ("/api/tese", {"tese": "x"}), ("/api/onboarding", []), ("/api/theme", "x")):
        r = call("POST", p, c, cookie=ck)
        check(f"entradas estranhas: {p} {str(c)[:24]} não devolve erro interno com detalhes", b"Traceback" not in r.body and b'File "' not in r.body, r.status)
    if call("GET", "/api/settings", cookie=ck).status != 200:
        check("entradas estranhas: a configuração segue legível", False)


def sem_licenca() -> None:
    """Quem entrou com Gmail, foi recusado no teste e não assinou: só a tela de assinatura e o que já é dele."""
    ck = login("pessoal-sem-licenca@gmail.com")
    r = call("POST", "/api/license/trial", {"name": "Pessoa Teste"}, cookie=ck)
    check("sem licença: Gmail foi recusado no teste", r.status == 400 and r.json().get("code") == "email_pessoal", r.text)
    for m, p, c in (("POST", "/api/investors/detail", {"lens": "lps", "id": "1"}), ("GET", "/api/buyers/target?cnpj=33000167000101", None), ("GET", "/api/buyers/cnae?q=limpeza", None),
                    ("POST", "/api/pipeline/report", {}), ("POST", "/api/pipeline/client-report", {"ref": "x"}), ("POST", "/api/pipeline/new", {"name": "x"}),
                    ("POST", "/api/pipeline/bulk", {"companies": [{"name": "x"}]}), ("POST", "/api/pipeline/event", {"ref": "x"}), ("POST", "/api/geocode/warm", {}),
                    ("GET", "/api/cnpj/33000167000101", None), ("GET", "/api/macro", None), ("GET", "/api/study/preview?sector=limpeza", None),
                    ("POST", "/api/govdata/test", {}), ("POST", "/api/team/join", {"code": "x"}), ("POST", "/api/tese", {"tese": {}}),
                    ("POST", "/api/investors/search", {}), ("POST", "/api/buyers/search", {"cnaes": ["8121400"]}), ("POST", "/api/analyze", b"x"), ("POST", "/api/study", {"sector": "x"})):
        r = call(m, p, c, cookie=ck)
        check(f"sem licença: {p.split('?')[0]} não funciona", r.status in (402, 403), r.status)
    for p in ("/", "/api/license", "/api/license/offer", "/api/history", "/api/settings"):
        check(f"sem licença: {p} continua abrindo (tela de assinatura)", call("GET", p, cookie=ck).status == 200)


# ------------------------------------------------------------------------------------------------ injeção
def injecao(ck: str, email: str) -> None:
    canario = DATA / "canario_sql.txt"
    sql = f"'); COPY (SELECT 1) TO '{canario.as_posix()}'; --"
    for corpo in ({"cnaes": ["8121400"], "ufs": [sql], "q": sql}, {"cnaes": [sql, "8121400"], "comp": [sql]}, {"cnaes": ["8121400"], "encaixes": [sql]},
                  {"cnpj": sql, "cnaes": ["8121400"]}, {"cnaes": ["8121400"], "min_estab": sql}, {"cnaes": ["8121400"], "min_capital": "1e999"}):
        r = call("POST", "/api/buyers/search", corpo, cookie=ck, timeout=200)
        check(f"injeção: compradores {str(corpo)[:42]} não executa comando no banco", not canario.exists(), r.status)
        check("injeção: o erro não mostra detalhes internos", b"Traceback" not in r.body and b"duckdb" not in r.body.lower(), r.text[:120])
    r = call("GET", "/api/buyers/target?cnpj=" + "33000167000101%27%3B--", cookie=ck, timeout=120)
    check("injeção: CNPJ com aspas não entra no banco", not canario.exists(), r.status)
    for corpo in ({"q": "(((((", "filters": {"x": sql}}, {"lens": sql}, {"q": "[a-", "page": -1, "limit": 10 ** 9}):
        r = call("POST", "/api/investors/search", corpo, cookie=ck, timeout=120)
        check(f"injeção: investidores {str(corpo)[:30]} não mostra detalhes internos", b"Traceback" not in r.body, r.status)
    for p in ("/api/cnpj/..%2f..%2f..%2fadmin", "/api/cnpj/00000000000191%0d%0aX-Ataque:1", "/api/job/..%2f..%2fconfig", "/api/study/preview?sector=%27%3B--"):
        r = call("GET", p, cookie=ck)
        check(f"injeção: {p[:40]} não vaza nada", b"Traceback" not in r.body and "x-ataque" not in r.h, r.status)

    # upload: o nome do arquivo não escolhe a pasta
    conta = account(email)
    antes = {str(p) for p in conta.rglob("*")}
    for nome in ("../../../evil_fora.pdf", "..\\..\\..\\evil_fora.pdf", "/abs/evil_fora.pdf", "C:\\Windows\\evil_fora.pdf", "evil.exe", "evil.pdf\x00.exe", "evil.html", "<img src=x>.pdf"):
        limite = "x" + secrets.token_hex(8)
        corpo = (f'--{limite}\r\nContent-Disposition: form-data; name="project"\r\n\r\n../../evil\r\n--{limite}\r\nContent-Disposition: form-data; name="files"; filename="{nome}"\r\n'
                 f"Content-Type: application/pdf\r\n\r\n%PDF-1.4 x\r\n--{limite}--\r\n").encode("latin-1", "replace")
        r = call("POST", "/api/analyze", corpo, cookie=ck, headers={"content-type": f"multipart/form-data; boundary={limite}"})
        check(f"upload: nome {nome[:24]!r} não mostra detalhes internos", b"Traceback" not in r.body and b'File "' not in r.body, r.text[:120])
        esperar_job(r, ck)
    fora = [p for p in DATA.rglob("evil_fora*") if "uploads" not in p.parts]
    check("upload: nome com caminho não escreve fora da pasta de envios", not fora, fora)
    novos = [p for p in conta.rglob("*") if str(p) not in antes and p.is_file() and "uploads" in p.parts]
    check("upload: extensão não aceita não é guardada", not [p for p in novos if p.suffix.lower() in (".exe", ".html")], novos)


# ------------------------------------------------------------------------------------------------ dados internos nas respostas
def detalhes_internos(ck: str) -> None:
    marcas = [str(DATA), str(DATA).replace("\\", "/"), str(DATA).replace("\\", "\\\\"), str(RAIZ).replace("\\", "\\\\"), r"C:\\Users", "/srv/sfa", "tenant_main", "SFA_"]
    for p in ("/api/settings", "/api/screening/schema", "/api/screening/base", "/api/investors/status", "/api/history", "/api/home", "/api/license", "/api/team", "/api/engine",
              "/api/tese", "/api/onboarding", "/api/pipeline", "/api/pipeline/me", "/api/pe/catalog", "/api/job/naoexiste", "/download/naoexiste.pdf", "/api/preview?file=x"):
        r = call("GET", p, cookie=ck)
        ach = [m for m in marcas if m in r.text]
        check(f"respostas: {p} não mostra caminhos do servidor", not ach, ach)


# ------------------------------------------------------------------------------------------------ o teste grátis não aceita dados de outra pessoa
def teste_gratis(ck_email: str) -> None:
    ck = login(ck_email)
    r = call("POST", "/api/license/trial", {"name": "Pessoa", "email": "vitima@outra-empresa-teste.com.br", "machine": "web:vitima123456", "client_ip": "1.2.3.4"}, cookie=ck)
    kv = call("GET", "/_kv", port=LIC, origin=False).json()
    check("teste grátis: o e-mail é sempre o da sessão", r.status == 200 and "triale:" + ck_email in kv and "triale:vitima@outra-empresa-teste.com.br" not in kv, r.text[:200])
    check("teste grátis: o computador não vem do navegador", "trialm:web:vitima123456" not in kv)
    r = call("POST", "/_web/trial-request", {"email": "vitima@outra-empresa-teste.com.br", "name": "Pessoa", "msg": "oi"}, cookie=ck)
    kv = call("GET", "/_kv", port=LIC, origin=False).json()
    leads = [json.loads(v) for k, v in kv.items() if k.startswith("lead:")]
    check("pedido de liberação: o e-mail é sempre o da sessão", not [x for x in leads if x.get("email") == "vitima@outra-empresa-teste.com.br"], leads)
    check("servidor de licenças: rota da web exige o segredo", call("POST", "/v1/web/trial", {"name": "A", "email": "a@b.com.br", "machine": "web:abcdefgh"}, port=LIC, origin=False).status == 401)


# ------------------------------------------------------------------------------------------------ abuso de recursos
def _enviar_bomba(ck: str, arq: Path, rotulo: str) -> None:
    tam = arq.stat().st_size
    limite = "x" + secrets.token_hex(8)
    corpo = (f'--{limite}\r\nContent-Disposition: form-data; name="files"; filename="{arq.name}"\r\n\r\n').encode() + arq.read_bytes() + f"\r\n--{limite}--\r\n".encode()
    r = call("POST", "/api/analyze", corpo, cookie=ck, headers={"content-type": f"multipart/form-data; boundary={limite}"}, timeout=120)
    job = r.json().get("job_id")
    pico, msg = 0, ""
    fim = time.time() + 75
    cmd = "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'tenant_main' } | Measure-Object -Property WorkingSetSize -Maximum | Select-Object -ExpandProperty Maximum"
    while time.time() < fim:
        t = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=30).stdout.strip()
        pico = max(pico, int(float(t or 0)))
        if pico > 6e9:                              # não deixa o teste derrubar o PC
            subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'tenant_main' } | Sort-Object WorkingSetSize -Descending | Select-Object -First 1 | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)
            break
        if not job:
            break
        j = call("GET", f"/api/job/{job}", cookie=ck).json()
        msg = str(j.get("error") or j.get("status") or "")[:120]
        if j.get("status") in ("done", "error", "failed", "cancelled") or j.get("error"):
            break
        time.sleep(0.5)
    esperar_job(r, ck, 30)
    print(f"     {rotulo}: arquivo de {tam / 1e6:.1f} MB, envio {r.status}, pico de memória de um processo: {pico / 1e9:.2f} GB, fim: {msg}", flush=True)
    check(f"arquivo bomba: {rotulo} não estoura a memória", pico < 1.2e9, f"{pico / 1e9:.2f} GB, envio {r.status} {r.text[:120]}")


def arquivos_bomba(ck: str) -> None:
    pasta = Path(tempfile.mkdtemp(prefix="bomba_"))
    # PowerPoint válido com uma parte trocada por 2 GB que viram cerca de 2 MB: o leitor carrega as partes inteiras na memória
    arq = pasta / "bomba.pptx"
    with zipfile.ZipFile(RAIZ / "assets" / "PIM_Template.pptx") as o, zipfile.ZipFile(arq, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        alvo = "docProps/app.xml"
        for n in o.namelist():
            if n != alvo:
                z.writestr(n, o.read(n))
        with z.open(alvo, "w", force_zip64=True) as f:
            bloco = b"0" * (1 << 20)
            for _ in range(2048):
                f.write(bloco)
    _enviar_bomba(ck, arq, "PowerPoint de 2 GB compactados")
    time.sleep(1)
    # Excel válido com a lista de textos enorme: cada texto vira um objeto na memória
    arq2 = pasta / "bomba.xlsx"
    with zipfile.ZipFile(arq2, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="A" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>')
        with z.open("xl/sharedStrings.xml", "w", force_zip64=True) as f:
            f.write(b'<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">')
            bloco = b"<si><t>x</t></si>" * 60000
            for _ in range(600):                   # cerca de 600 MB de XML, 36 milhões de textos
                f.write(bloco)
            f.write(b"</sst>")
    _enviar_bomba(ck, arq2, "Excel com 36 milhões de textos")
    for x in pasta.iterdir():
        x.unlink()
    pasta.rmdir()


def pesados_em_paralelo(ck: str) -> None:
    res, ths = [], []

    def um():
        res.append(call("POST", "/api/pipeline/report", {"period": "ano"}, cookie=ck, timeout=280).status)   # PDF: tarefa pesada da web
    for _ in range(4):
        th = threading.Thread(target=um)
        th.start()
        ths.append(th)
        time.sleep(0.1)
    for th in ths:
        th.join()
    check("abuso: a mesma conta não roda várias buscas pesadas ao mesmo tempo", res.count(200) <= 2 and 429 in res, res)


def limite_de_envio(ck: str) -> None:
    grande = 1024 * 1024 * int(os.environ.get("SFA_MAX_UPLOAD_MB", "200"))
    r = call("POST", "/api/analyze", b"", cookie=ck, headers={"Content-Length": str(grande + 1), "content-type": "multipart/form-data; boundary=x"}, timeout=20)
    check("envio: tamanho acima do limite é recusado de cara", r.status == 413, r.status)

    # sem Content-Length, em pedaços: o corte precisa acontecer durante o envio
    c = http.client.HTTPConnection(HOST, PORT, timeout=120)
    try:
        c.putrequest("POST", "/api/analyze")
        for k, v in (("Origin", f"http://{HOST}:{PORT}"), ("Cookie", f"sfa_sessao={ck}"), ("content-type", "multipart/form-data; boundary=x"), ("Transfer-Encoding", "chunked"), ("fly-client-ip", ip())):
            c.putheader(k, v)
        c.endheaders()
        pedaco = b"0" * (1 << 20)
        enviados = 0
        try:
            while enviados < grande + (10 << 20):
                c.send(b"%x\r\n" % len(pedaco) + pedaco + b"\r\n")
                enviados += len(pedaco)
            c.send(b"0\r\n\r\n")
            st = c.getresponse().status
        except Exception:  # noqa: BLE001
            st = "conexão cortada"
    finally:
        c.close()
    check("envio: em pedaços também não passa do limite", st in (413, 502, 400, "conexão cortada"), st)


def cota_de_disco(ck: str, email: str) -> None:
    cota = int(os.environ.get("SFA_UPLOAD_QUOTA_MB", "0"))
    if not cota:
        return check("cota de disco: limite configurado no teste", False, "SFA_UPLOAD_QUOTA_MB ausente")
    limite = "x" + secrets.token_hex(8)
    parte = cota // 2 + 1
    corpo = (f'--{limite}\r\nContent-Disposition: form-data; name="files"; filename="grande.pdf"\r\n\r\n%PDF-1.4 ').encode() + b"0" * (parte << 20) + f"\r\n--{limite}--\r\n".encode()
    st = []
    for _ in range(5):
        r = call("POST", "/api/analyze", corpo, cookie=ck, headers={"content-type": f"multipart/form-data; boundary={limite}"}, timeout=120)
        st.append(r.status)
        esperar_job(r, ck)
    tam = sum(p.stat().st_size for p in (account(email) / "dados" / "uploads").rglob("*") if p.is_file()) if (account(email) / "dados" / "uploads").exists() else 0
    check("cota de disco: uma conta não enche o servidor com envios", 413 in st and tam <= (cota + parte + 5) << 20, f"{st}, {tam >> 20} MB guardados")


def relatorio_malicioso(ck: str) -> None:
    """Nome de empresa, comentário e fundo escolhidos pelo atacante: viram PDF no servidor sem tocar em arquivos de lá."""
    canario = DATA / "canario_arquivo.txt"
    canario.write_text("CANARIOARQUIVO77 " + "texto " * 100, encoding="utf-8")
    uri = canario.as_uri()
    ataque = f'<meta http-equiv="refresh" content="0;url={uri}"><iframe src="{uri}"></iframe><script>location.href="{uri}"</script></style>'
    call("POST", "/api/settings", {"boutique_nome": ataque}, cookie=ck)
    d = call("POST", "/api/pipeline/new", {"name": "Alvo " + ataque[:60], "stage": "triagem", "lado": "venda"}, cookie=ck).json()
    check("relatório malicioso: mandato criado", bool(d.get("id")), d)
    r = call("POST", "/api/pipeline/client-report", {"ref": d.get("id", ""), "comentario": ataque, "nomes": True, "days": 30}, cookie=ck, timeout=120)
    arq = r.json().get("pdf", "")
    check("relatório malicioso: PDF gerado", r.status == 200 and arq, r.text[:200])
    if arq:
        dl = call("GET", "/download/" + arq, cookie=ck)
        (Path(OUT) / "invasao_relatorio.pdf").write_bytes(dl.body)
    r = call("POST", "/api/pipeline/report", {"fund": ataque, "period": "trimestre_anterior"}, cookie=ck, timeout=120)
    arq = r.json().get("pdf", "")
    if arq:
        (Path(OUT) / "invasao_relatorio2.pdf").write_bytes(call("GET", "/download/" + arq, cookie=ck).body)


# ------------------------------------------------------------------------------------------------ navegador: script injetado
def navegador(ck: str, email: str) -> None:
    plantar(email, "Xss_20261106_110000", {"company_name": XSS, "verdict": XSS, "project": XSS, "author": XSS, "analyst": XSS, "business_description": XSS, "date": "06/11/2026"})
    call("POST", "/api/settings", {"user_name": XSS, "boutique_nome": XSS, "analyst_initials": XSS}, cookie=ck)
    call("POST", "/api/pipeline/new", {"name": "Xss " + XSS, "stage": "triagem"}, cookie=ck)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True)
        ctx = b.new_context(viewport={"width": 1366, "height": 900})
        ctx.add_cookies([{"name": "sfa_sessao", "value": ck, "domain": HOST, "path": "/"}])
        pg = ctx.new_page()
        pg.goto(f"http://{HOST}:{PORT}/")
        pg.wait_for_timeout(2500)
        for aba in pg.evaluate("[...new Set([...document.querySelectorAll('[data-tab]')].map(e => e.dataset.tab))]"):
            pg.evaluate("t => { try { switchTab(t) } catch (e) {} }", aba)
            pg.wait_for_timeout(500)
        pg.wait_for_timeout(800)
        st = pg.evaluate("({x: window.__xss, n: document.querySelectorAll('[data-xss]').length, h: document.querySelectorAll('[onmouseover],[onfocus]').length, onde: [...document.querySelectorAll('[data-xss]')].map(e => { const c = e.closest('[id]'); return (c ? c.id : '?') + ' | ' + e.parentElement.outerHTML.slice(0, 140); })})")
        check("navegador: texto do relatório não roda como script", not st["x"], st)
        check("navegador: texto do relatório não vira HTML na página", st["n"] == 0 and st["h"] == 0, st)
        ctx.close()

        # painel do servidor de licenças (local, com a senha de teste): é o alvo mais valioso de um visitante mal-intencionado
        lic = {"x-web-secret": "segredo-teste"}
        call("POST", "/v1/web/trial/pedido", {"name": XSS, "email": "painel@alfa-teste.com.br", "fund": XSS, "msg": XSS}, port=LIC, origin=False, headers=lic)
        call("POST", "/v1/trial", {"machine": "pc-painel", "machine_name": XSS, "name": XSS, "email": "painel2@alfa-teste.com.br", "fund": XSS, "version": XSS}, port=LIC, origin=False)
        ctx = b.new_context(viewport={"width": 1366, "height": 900})
        pg = ctx.new_page()
        pg.goto(f"http://{HOST}:{LIC}/admin")
        pg.fill("#pw", "adm")
        pg.click("#bLogin")
        pg.wait_for_timeout(1500)
        pg.click("#tLead")
        pg.wait_for_timeout(1000)
        leads = pg.evaluate("document.body.innerText.includes('painel@alfa-teste')")
        pg.click("#tLic")
        pg.wait_for_timeout(600)
        pg.wait_for_timeout(800)
        st = pg.evaluate("({x: window.__xss, n: document.querySelectorAll('[data-xss]').length, h: document.querySelectorAll('[onmouseover],[onfocus]').length, t: document.body.textContent.includes('painel2@alfa-teste')})")
        st["t"] = st["t"] and leads
        check("painel: o ataque chegou à tela (o teste é válido)", st["t"], st)
        check("painel: nome de visitante não roda script nem vira HTML", not st["x"] and st["n"] == 0 and st["h"] == 0, st)
        b.close()


# ------------------------------------------------------------------------------------------------ modo produção
class Supa(http.server.BaseHTTPRequestHandler):
    """Supabase de mentira: confere que o servidor só aceita a resposta certa."""
    email_de_volta: str | None = None

    def _r(self, status, obj):
        d = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        b = json.loads(self.rfile.read(n) or b"{}")
        if self.path.startswith("/auth/v1/otp"):
            return self._r(200, {})
        if b.get("token") == "12345678":
            return self._r(200, {"user": {"email": Supa.email_de_volta or b.get("email")}})
        return self._r(400, {"msg": "invalid"})

    def log_message(self, *a):
        pass


def producao() -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("SFA_ENV", "PYTHONPATH")}
    py = os.environ["SFA_TENANT_PYTHON"]
    pasta = tempfile.mkdtemp(prefix="invasao_prod_")
    porta = 8896
    boot = f"import sys;sys.path.insert(0,r'{RAIZ}');import uvicorn;uvicorn.run('web.gateway:app',host='127.0.0.1',port={porta},log_level='error')"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    r = subprocess.run([py, "-c", boot], env={**env, "SFA_ENV": "prod", "SFA_DATA_ROOT": pasta, "SFA_MASTER_KEY": "", "WEB_GATEWAY_SECRET": ""}, capture_output=True, text=True, timeout=40, creationflags=flags)
    check("produção: sem os segredos, o servidor nem liga", r.returncode != 0 and "SFA_MASTER_KEY" in (r.stderr + r.stdout), r.returncode)
    r = subprocess.run([py, "-c", boot], env={**env, "SFA_ENV": "prod", "SFA_DATA_ROOT": pasta, "SFA_MASTER_KEY": "k" * 40, "WEB_GATEWAY_SECRET": "s" * 40, "SUPABASE_URL": "", "SUPABASE_ANON_KEY": ""},
                       capture_output=True, text=True, timeout=40, creationflags=flags)
    check("produção: sem o Supabase, o servidor não cai no login de teste", r.returncode != 0, r.returncode)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8895), Supa)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    g = subprocess.Popen([py, "-c", boot], env={**env, "SFA_ENV": "prod", "SFA_DATA_ROOT": pasta, "SFA_MASTER_KEY": "k" * 40, "WEB_GATEWAY_SECRET": "segredo-teste", "SUPABASE_URL": "http://127.0.0.1:8895", "SUPABASE_ANON_KEY": "x"},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    try:
        for _ in range(80):
            if call("GET", "/healthz", port=porta).status == 200:
                break
            time.sleep(0.25)
        r = call("GET", "/_web/dev/code?email=a@b.com.br", port=porta)
        check("produção: a rota do código de teste não existe", r.status == 303 and b"code" not in r.body, r.status)
        e = "prod@alfa-teste.com.br"
        check("produção: envio do código pelo Supabase", call("POST", "/_web/login/send", {"email": e}, port=porta).status == 200)
        check("produção: código errado não entra", not cookie_of(call("POST", "/_web/login/verify", {"email": e, "code": "00000000"}, port=porta)))
        Supa.email_de_volta = "outra-pessoa@alfa-teste.com.br"
        check("produção: resposta com outro e-mail não entra", not cookie_of(call("POST", "/_web/login/verify", {"email": e, "code": "12345678"}, port=porta)))
        Supa.email_de_volta = None
        r = call("POST", "/_web/login/verify", {"email": e, "code": "12345678"}, port=porta)
        check("produção: cookie só em HTTPS", "secure" in r.h.get("set-cookie", "").lower(), r.h.get("set-cookie"))
        check("produção: HSTS ligado", "max-age" in call("GET", "/entrar", port=porta).h.get("strict-transport-security", ""))
    finally:
        g.terminate()
        srv.shutdown()
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -match 'port={porta}' }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}"], capture_output=True)


# ------------------------------------------------------------------------------------------------ arquivos do pacote do servidor
def pacote() -> None:
    compose = (RAIZ / "web" / "vps" / "docker-compose.yml").read_text(encoding="utf-8")
    caddy = (RAIZ / "web" / "vps" / "Caddyfile").read_text(encoding="utf-8")
    docker = (RAIZ / "web" / "Dockerfile").read_text(encoding="utf-8")
    ignora = (RAIZ / ".dockerignore").read_text(encoding="utf-8") if (RAIZ / ".dockerignore").exists() else ""
    check("pacote: o IP do cliente vem do Caddy, e o visitante não consegue falsificar", "SFA_CLIENT_IP_HEADER: x-real-ip" in compose and "header_up X-Real-IP {remote_host}" in caddy)
    bloco_web = compose.split("caddy:")[0]
    check("pacote: o servidor da web não fica exposto direto na internet", "ports:" not in bloco_web)
    check("pacote: a imagem sobe em modo produção", "SFA_ENV=prod" in docker)
    check("pacote: os segredos não entram na imagem", "**/*.env" in ignora and "web/vps/" in ignora and "-name '*.env'" in docker, ignora[:80])
    check("pacote: testes e documentos internos não entram na imagem", "web/tests" in ignora, ignora[:80])
    tenants = (RAIZ / "web" / "tenants.py").read_text(encoding="utf-8")
    check("pacote: o processo de cada conta recebe só as variáveis que precisa", "_VARS_DA_CONTA" in tenants)
    store = (RAIZ / "web" / "store.py").read_text(encoding="utf-8")
    check("pacote: o banco de contas fica fechado para os outros usuários do sistema", "0o600" in store)


def politica_e_exclusao() -> None:
    r = call("GET", "/privacidade")
    t = r.text
    check("política: abre sem login", r.status == 200 and "versão web" in t, r.status)
    check("política: fala a verdade sobre a web", "Apagados 24 horas" in t and "Sem criptografia de ponta a ponta" in t and "só no seu computador" not in t)
    check("política: cita os fornecedores da web", all(x in t for x in ("Hetzner", "Supabase", "Resend", "Registro.br")))
    check("política: nada de marcas proibidas nem do e-mail que não existe", not re.search(r"Anthropic|Claude|Batis|privacidade@|SF Analyser", t))
    check("política: rodapé só com o CNPJ", "CNPJ 67.715.244/0001-21" in t)
    r2 = call("GET", "/static/privacidade.html")
    check("política: a janela do app abre a da web", "versão web" in r2.text and "frame-ancestors 'self'" in r2.h.get("content-security-policy", "") and r2.h.get("x-frame-options") == "SAMEORIGIN", r2.h.get("x-frame-options"))

    email = "apagar@apagar-invasao.com.br"
    ck = login(email)
    call("POST", "/api/license/trial", {"name": "Conta Apagar"}, cookie=ck)
    plantar(email, "Relatorio_Apagar_20261106_120000")
    pasta = account(email)
    check("exclusão: a conta existe e tem arquivos", pasta.exists() and call("GET", "/_web/me", cookie=ck).status == 200)
    py, script = os.environ["SFA_TENANT_PYTHON"], str(RAIZ / "web" / "apagar_conta.py")
    amb = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = subprocess.run([py, script, email], env=amb, capture_output=True, text=True, encoding="utf-8", timeout=60)
    check("exclusão: sem --confirmar, só mostra", "Seriam apagados" in r.stdout and pasta.exists(), r.stdout + r.stderr)
    r = subprocess.run([py, script, email, "--confirmar"], env=amb, capture_output=True, text=True, encoding="utf-8", timeout=120)
    check("exclusão: com --confirmar, apaga", r.returncode == 0 and "apagada" in r.stdout, r.stdout + r.stderr)
    check("exclusão: a pasta sumiu", not pasta.exists())
    check("exclusão: a sessão morreu", call("GET", "/_web/me", cookie=ck).status == 401)
    r = subprocess.run([py, script, "--sem-acesso-ha", "0"], env=amb, capture_output=True, text=True, encoding="utf-8", timeout=60)
    check("exclusão: a lista de contas paradas não apaga nada", "Nada foi apagado" in r.stdout and "alfa@alfa-invasao.com.br" in r.stdout and account("alfa@alfa-invasao.com.br").exists(), r.stdout[-200:] + r.stderr[-200:])


def main() -> int:
    so = {x for x in os.environ.get("SFA_INVASAO_SO", "").split(",") if x}
    parte = lambda n: not so or n in so
    ea, eb, ec, ed = "alfa@alfa-invasao.com.br", "beta@beta-invasao.com.br", "gama@gama-invasao.com.br", "delta@delta-invasao.com.br"
    if parte("login"):
        sem_login()
        tela_login()
    a, b = login(ea), login(eb)
    r = call("POST", "/api/license/trial", {"name": "Conta Alfa"}, cookie=a)
    check("preparação: a conta A entrou no teste", r.status == 200, r.text[:200])
    call("POST", "/api/license/trial", {"name": "Conta Beta"}, cookie=b)
    if parte("contas"):
        csrf(a)
        entre_contas(a, b, ea)
        processo_direto()
        rotas_de_pc(a)
        sem_licenca()
    if parte("injecao"):
        injecao(a, ea)
        detalhes_internos(a)
        teste_gratis("gama2@gama2-invasao.com.br")
    c, d = login(ec), login(ed)
    call("POST", "/api/license/trial", {"name": "Conta Gama"}, cookie=c)
    call("POST", "/api/license/trial", {"name": "Conta Delta"}, cookie=d)
    if parte("recursos"):
        limite_de_envio(c)
        cota_de_disco(c, ec)
        pesados_em_paralelo(b)
    if parte("bomba"):
        arquivos_bomba(d)
    if parte("relatorio"):
        relatorio_malicioso(b)
    if parte("navegador"):
        navegador(login("xss@xss-invasao.com.br"), "xss@xss-invasao.com.br")
    if parte("exclusao"):
        politica_e_exclusao()
    if parte("producao"):
        producao()
    if parte("pacote"):
        pacote()
    ok = sum(1 for x in results if x[1])
    print(f"\nRESUMO DA INVASÃO: {ok} de {len(results)} ok")
    for x in results:
        if not x[1]:
            print("FALHOU", x[0], x[2])
    (Path(OUT) / "invasao.json").write_text(json.dumps([{"nome": n, "ok": o, "info": i} for n, o, i in results], ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
