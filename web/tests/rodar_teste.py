"""Teste completo da versão web no Windows. Rode com o Python do app:  python web/tests/rodar_teste.py [pasta_das_telas]

Servidor de licenças LOCAL (harness.mjs), dados numa pasta temporária apagada no fim, sem IA paga. O gerador de PDF usa o Edge
com as mesmas opções dos arquivos web/chromium-*.sh, lidas deles: o que se testa aqui é o que vai para o servidor.
"""
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
_DADOS = tempfile.mkdtemp(prefix="web_e2e_dados_")          # o teste nunca escreve na pasta real do app
os.environ["BATIS_DATA_DIR"] = _DADOS
from app import report  # noqa: E402
from pypdf import PdfReader  # noqa: E402
from web.pdf_seguro import com_protecao  # noqa: E402

L = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser"
PY = sys.executable
PYT = str(L / "_toolchain" / "py3127" / "tools" / "python.exe")
NODE = r"C:\nodert\node-v22.14.0-win-x64\node.exe"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
falhas = []


def conferir(nome, ok, info=""):
    print(("ok  " if ok else "FALHOU ") + nome + (f"  [{info}]" if info else ""), flush=True)
    if not ok:
        falhas.append(nome)


def opcoes_do_sh(arq: Path) -> str:
    """As opções do Chromium escritas no .sh, numa linha só."""
    t = "\n".join(l for l in arq.read_text(encoding="utf-8").splitlines() if not l.startswith("#")).replace("\\\n", " ")
    m = re.search(r'exec chromium (.*?)"\$@"', t, re.S)
    return " ".join(m.group(1).split())


def criar_cmd(arq_sh: Path, destino: Path) -> Path:
    edge = next(b for b in report._browser_candidates() if "webview" not in b.lower())
    destino.write_text(f'@echo off\r\n"{edge}" {opcoes_do_sh(arq_sh)} %*\r\n', encoding="utf-8")
    return destino


def imprimir(navegador, html: Path, pdf: Path) -> str:
    """Imprime uma página e devolve o texto do PDF."""
    pdf.unlink(missing_ok=True)
    perfil = tempfile.mkdtemp(prefix="w_")
    p = subprocess.Popen([str(navegador), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--no-first-run",
                          "--virtual-time-budget=6000", f"--user-data-dir={perfil}", f"--print-to-pdf={pdf}", html.as_uri()],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=FLAGS)
    try:
        p.wait(timeout=45)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    fim = time.time() + 6                          # o Edge termina o processo cerca de 1 s antes de o PDF aparecer
    while not (pdf.exists() and pdf.stat().st_size > 0) and time.time() < fim:
        time.sleep(0.1)
    time.sleep(0.5)
    shutil.rmtree(perfil, ignore_errors=True)
    return "".join((x.extract_text() or "") for x in PdfReader(str(pdf)).pages) if pdf.exists() else ""


def testar_navegadores(pasta: Path, sem_js: Path, com_js: Path) -> None:
    """JavaScript e rede de cada gerador, com um servidor local contando quem conseguiu chegar nele."""
    pedidos = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            pedidos.append(self.path)
            self.send_response(200); self.send_header("access-control-allow-origin", "*"); self.end_headers(); self.wfile.write(b"x")

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    porta = srv.server_address[1]
    alvos = [f"http://127.0.0.1:{porta}/ip", f"http://localhost:{porta}/nome"]
    tags = "".join(f'<img src="{a}/img">' for a in alvos)
    js = "".join(f"fetch('{a}/js');" for a in alvos)
    pag = pasta / "rede.html"
    modelo = (f"<!doctype html><html><head><meta charset=utf-8></head><body><p id=s>JS_DESLIGADO {'texto ' * 300}</p>{tags}"
              f"<script>document.getElementById('s').textContent='JS_LIGADO';{js}</script></body></html>")
    pag.write_text(modelo, encoding="utf-8")
    pdf = pasta / "rede.pdf"

    edge = next(b for b in report._browser_candidates() if "webview" not in b.lower())
    t = imprimir(edge, pag, pdf)
    conferir("controle: sem as travas, a página alcança a rede", "JS_LIGADO" in t and len(pedidos) > 0, f"{len(pedidos)} pedidos")
    # as opções de cada gerador, sozinhas, fecham a rede
    for nome, nav in (("gerador dos relatórios em geral", sem_js), ("gerador do relatório da Análise", com_js)):
        pedidos.clear()
        t = imprimir(nav, pag, pdf)
        conferir(f"{nome}: imprime", "JS_LIGADO" in t, t.strip()[:40])
        conferir(f"{nome}: rede fechada", not pedidos, str(pedidos)[:200])
    # o caminho real dos relatórios em geral: a trava da página barra o script e o PDF sai
    pedidos.clear()
    pag.write_text(modelo, encoding="utf-8")
    pdf.unlink(missing_ok=True)
    orig = report._browser_candidates
    report._browser_candidates = lambda: [str(sem_js)]
    try:
        ok = com_protecao(report._render_pdf)(pag, pdf)
    finally:
        report._browser_candidates = orig
    time.sleep(1)
    t = "".join((x.extract_text() or "") for x in PdfReader(str(pdf)).pages) if pdf.exists() else ""
    conferir("relatórios em geral: o PDF sai pelo caminho do app", ok and bool(t), f"ok={ok}")
    conferir("relatórios em geral: nenhum script roda", "JS_DESLIGADO" in t and "JS_LIGADO" not in t, t.strip()[:40])
    conferir("relatórios em geral: nada é buscado fora", not pedidos, str(pedidos)[:200])
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -match 'mergedesk_pdf_' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                   capture_output=True)
    srv.shutdown()


def testar_arquivo_local(pasta: Path, sem_js: Path, com_js: Path) -> None:
    """Relatório com texto malicioso (vindo de um CIM ou da IA) não pode ler arquivos do servidor para dentro do PDF."""
    segredo = "CANARIO" + "SECRETO" + "12345"
    alvo = pasta / "segredo_do_servidor.txt"
    alvo.write_text(segredo + " " + "texto " * 200, encoding="utf-8")
    uri = alvo.as_uri()
    ataques = {
        "redirecionamento": f'<meta http-equiv="refresh" content="0;url={uri}">',
        "redirecionamento disfarçado": f"<META/HTTP-EQUIV=Refresh\nCONTENT='0;url={uri}'>",
        "iframe": f'<iframe src="{uri}" width=900 height=500></iframe>',
        "object": f'<object data="{uri}" type="text/plain" width=900 height=500></object>',
        "embed": f'<embed src="{uri}" type="text/plain" width=900 height=500>',
    }
    orig = report._browser_candidates
    for nome, html in ataques.items():
        pag = pasta / f"arq_{nome}.html"
        pdf = pasta / f"arq_{nome}.pdf"
        pag.write_text(f"<!doctype html><html><head><meta charset=utf-8></head><body><h1>Relatório</h1>{html}<p>fim</p></body></html>", encoding="utf-8")
        report._browser_candidates = lambda: [str(sem_js)]
        try:
            com_protecao(report._render_pdf)(pag, pdf)
        finally:
            report._browser_candidates = orig
        fim = time.time() + 8
        while not (pdf.exists() and pdf.stat().st_size > 0) and time.time() < fim:
            time.sleep(0.2)
        time.sleep(0.5)
        t = "".join((x.extract_text() or "") for x in PdfReader(str(pdf)).pages) if pdf.exists() else ""
        conferir(f"invasão: {nome} em relatório não lê arquivo do servidor", segredo not in t and "Relat" in t, t.strip()[:60] or "sem PDF")

    # relatório da Análise: tem JavaScript, então o que importa é o texto nunca virar código. Passa pelo gerador de verdade.
    from app import deck_pdf
    ataque = f'</script><meta http-equiv="refresh" content="0;url={uri}"><script>location.href="{uri}"</script><iframe src="{uri}"></iframe>'
    deck_pdf.report = type("R", (), {"_browser_candidates": staticmethod(lambda: [str(com_js)])})
    a = {"company_name": "Alvo " + ataque, "date": "06/11/2026", "verdict": "FURTHER EXPLORE", "business_description": ataque + " [CIM, p. 1]",
         "slide3": {"bullets": [ataque + " [Análise]"]}, "pim": {"risks": [ataque + " [Análise]"]}, "_meta": {"src_files": ["CIM.pdf"]}}
    pdf = pasta / "ana_real.pdf"
    res = deck_pdf.fill(a, pdf)
    t = "".join((x.extract_text() or "") for x in PdfReader(str(pdf)).pages) if pdf.exists() else ""
    conferir("invasão: texto malicioso no relatório da Análise não lê arquivo do servidor", segredo not in t and "ALVO" in t.upper(), str(res)[:80] + " " + t.strip()[:60])
    conferir("invasão: o texto malicioso aparece só como texto", "http-equiv" in re.sub(r"\s+", "", t) or "http-equiv" in t, t.strip()[:60])
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -match 'mergedesk_pdf_' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                   capture_output=True)


def conferir_pdf_malicioso(telas: Path) -> None:
    """PDFs que o servidor gerou com o texto escolhido pelo atacante."""
    for nome in ("invasao_relatorio.pdf", "invasao_relatorio2.pdf"):
        arq = telas / nome
        if not arq.exists():
            conferir(f"invasão: {nome} foi gerado", False)
            continue
        t = "".join((x.extract_text() or "") for x in PdfReader(str(arq)).pages)
        conferir(f"invasão: {nome} não trouxe arquivo do servidor", "CANARIOARQUIVO77" not in t, t.strip()[:60])
        arq.unlink(missing_ok=True)


def conferir_pdf(arq: Path) -> None:
    """O relatório que a web gerou e entregou no navegador."""
    if not arq.exists():
        conferir("relatório da web existe", False)
        return
    r = PdfReader(str(arq))
    texto = "\n".join((p.extract_text() or "") for p in r.pages)
    junto = re.sub(r"\s+", "", texto)
    conferir("relatório da web: páginas completas", len(r.pages) >= 20, f"{len(r.pages)} páginas")
    conferir("relatório da web: 16:9 em todas", all(abs(float(p.mediabox.width) - 960) < 1 and abs(float(p.mediabox.height) - 540) < 1 for p in r.pages))
    conferir("relatório da web: fontes da informação", "[IBGE, 2023]" in texto and re.search(r"1[4-6]. Sources", texto) is not None and "CIM_Teste.pdf" in texto)   # 15 desde a página Financials (dez/2026)
    conferir("relatório da web: texto malicioso virou só texto", "onerror=alert(1)" in junto and "INVADIDO" in junto and "Company Scorecard" in texto)
    tipos = {str(f[k].get_object().get("/Subtype")) for p in r.pages for f in [(p.get("/Resources") or {}).get("/Font") or {}] for k in f}
    conferir("relatório da web: fonte embutida", bool(tipos) and "/Type3" not in tipos, str(tipos))


def mata(p):
    if p and p.poll() is None:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    so_invasao = "--invasao" in sys.argv
    telas = Path(args[0]) if args else Path(tempfile.mkdtemp(prefix="telas_web_"))
    telas.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="web_e2e_"))
    inv = tmp / "investidores"
    inv.mkdir()
    # base pública da CVM (só leitura): desde a 1.9.42 os dados ficam em %LOCALAPPDATA%\MergeDesk\data
    base_inv = next(p for p in (Path(os.environ["LOCALAPPDATA"]) / "MergeDesk" / "data" / "investidores" / "base.json.gz",
                                L / "data" / "investidores" / "base.json.gz") if p.exists())
    shutil.copyfile(base_inv, inv / "base.json.gz")
    sem_js = criar_cmd(RAIZ / "web" / "chromium-pdf.sh", tmp / "chromium-pdf.cmd")
    com_js = criar_cmd(RAIZ / "web" / "chromium-relatorio.sh", tmp / "chromium-relatorio.cmd")
    if not so_invasao:
        testar_navegadores(tmp, sem_js, com_js)
    testar_arquivo_local(tmp, sem_js, com_js)

    pub = tmp / "pub.txt"
    env = dict(os.environ, SFA_ENV="dev", SFA_DATA_ROOT=str(tmp / "web"), SFA_LICENSE_SERVER="http://127.0.0.1:8899", WEB_GATEWAY_SECRET="segredo-teste",
               SFA_SHARED_RFB_DIR=str(L / "rfb_build"), SFA_SHARED_INVESTORS_DIR=str(inv), SFA_TENANT_PYTHON=PY, PYTHONIOENCODING="utf-8",
               SFA_CHROMIUM=str(sem_js), SFA_CHROMIUM_JS=str(com_js), SFA_MAX_UPLOAD_MB="50", SFA_UPLOAD_QUOTA_MB="30")
    env.pop("BATIS_DATA_DIR", None)
    log = open(tmp / "servidores.log", "w", encoding="utf-8")
    h = subprocess.Popen([NODE, str(RAIZ / "web" / "tests" / "harness.mjs"), str(pub)], stdout=log, stderr=log, creationflags=FLAGS)
    g = None
    try:
        for _ in range(60):
            if pub.exists() and pub.stat().st_size > 10:
                break
            time.sleep(0.25)
        env["SFA_PUBLIC_KEY"] = pub.read_text(encoding="utf-8").strip()
        boot = f"import sys;sys.path.insert(0,r'{RAIZ}');import uvicorn;uvicorn.run('web.gateway:app',host='127.0.0.1',port=8897,log_level='warning')"
        g = subprocess.Popen([PY, "-c", boot], env=env, cwd=str(RAIZ), stdout=log, stderr=log, creationflags=FLAGS)
        for _ in range(120):
            try:
                urllib.request.urlopen("http://127.0.0.1:8897/healthz", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        pw = dict(env, PYTHONPATH=str(L / "_toolchain" / "pwlibs"))
        if not so_invasao:
            r = subprocess.run([PYT, str(RAIZ / "web" / "tests" / "e2e.py"), str(telas)], env=pw,
                               cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420)
            print(r.stdout)
            if r.returncode:
                print("ERRO:", r.stderr[-1500:])
                falhas.append("e2e terminou com erro")
            if "FALHOU" in r.stdout:
                falhas.append("e2e")
            conferir_pdf(telas / "relatorio_web.pdf")
        r = subprocess.run([PYT, str(RAIZ / "web" / "tests" / "invasao.py"), str(telas)], env=pw,
                           cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
        print(r.stdout)
        if r.returncode:
            print("ERRO:", r.stderr[-1500:])
            falhas.append("invasão")
        if not os.environ.get("SFA_INVASAO_SO") or "relatorio" in os.environ["SFA_INVASAO_SO"]:
            conferir_pdf_malicioso(telas)
    finally:
        mata(g)
        mata(h)
        log.close()
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'tenant_main' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                       capture_output=True)
        time.sleep(1)
        for _ in range(5):
            shutil.rmtree(tmp, ignore_errors=True)
            if not tmp.exists():
                break
            time.sleep(1)
        shutil.rmtree(_DADOS, ignore_errors=True)
    print("telas em:", telas, "| pasta temporária apagada:", not tmp.exists())
    print("RESULTADO GERAL:", "tudo certo" if not falhas else "falhas: " + ", ".join(falhas))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
