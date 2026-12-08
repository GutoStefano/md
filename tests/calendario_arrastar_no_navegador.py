"""Confere no navegador as barras do calendário da pasta do deal: arrastar muda as datas e puxar a ponta muda a duração.

Fora da suíte automática, porque precisa do Edge e do Playwright. Abre o app real com uma pasta de dados temporária, troca a
linha do tempo do deal por uma conhecida e captura o que a tela manda salvar (nada é gravado):

    "%LOCALAPPDATA%\\BatisAnalyser\\_toolchain\\py3127\\tools\\python.exe" tests\\calendario_arrastar_no_navegador.py [pasta_das_fotos]
"""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
LOCAL = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser"
sys.path.insert(0, str(LOCAL / "_toolchain" / "pwlibs"))
from playwright.sync_api import sync_playwright  # noqa: E402

PY = LOCAL / "runtime" / "python" / "python.exe"
PORTA = 8786
falhas: list[str] = []
K1 = "a" * 16


def conferir(nome, ok, info=""):
    print(("ok     " if ok else "FALHOU ") + nome + (f"  [{str(info)[:300]}]" if info != "" else ""), flush=True)
    if not ok:
        falhas.append(nome)


def dia(n: int) -> str:
    return (dt.date.today() - dt.timedelta(days=n)).isoformat()


def linha_do_tempo() -> list[dict]:
    """Contato de 12 dias atrás até 5 dias atrás; NDA de 5 dias atrás até hoje (etapa atual)."""
    agora = dt.datetime.now()
    a, b = (agora - dt.timedelta(days=12)).replace(hour=12, minute=0), (agora - dt.timedelta(days=5)).replace(hour=12, minute=0)
    return [{"stage": "contato", "label": "Contato", "start": a.isoformat(timespec="seconds"), "end": b.isoformat(timespec="seconds"),
             "current": False, "key": "inicio", "ajustada": False},
            {"stage": "nda", "label": "NDA", "start": b.isoformat(timespec="seconds"), "end": agora.isoformat(timespec="seconds"),
             "current": True, "key": K1, "ajustada": False}]


def main() -> int:
    fotos = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if fotos:
        fotos.mkdir(parents=True, exist_ok=True)
    dados = Path(tempfile.mkdtemp(prefix="gantt_arrastar_"))
    saida = dados / "outputs"
    saida.mkdir()
    arq = "Ficticia_20261106_110000"
    (saida / f"{arq}.pdf").write_bytes(b"%PDF-1.4 ficticio")
    (saida / f"{arq}.json").write_text(json.dumps({"company_name": "Empresa Fictícia", "verdict": "FURTHER EXPLORE", "date": "06/11/2026",
                                                   "_meta": {"kind": "scorecard", "project": "Projeto Teste"}}), encoding="utf-8")
    env = {**os.environ, "BATIS_DATA_DIR": str(dados), "BATIS_PORT": str(PORTA), "BATIS_HOST": "127.0.0.1"}
    exe = os.environ.get("SFA_EXE")        # opcional: testa o executável gerado (JS ofuscado) em vez do código-fonte
    if exe:
        lic = LOCAL / "data" / "license.json"
        if lic.exists():                   # o exe sem licença abre travado; a cópia some com a pasta temporária
            shutil.copy2(lic, dados / "license.json")
        srv = subprocess.Popen([exe], env={**env, "BATIS_NO_WINDOW": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        srv = subprocess.Popen([str(PY), str(RAIZ / "serve.py"), "--no-browser"], env=env, cwd=str(RAIZ), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{PORTA}"
    enviados: list[dict] = []
    try:
        for _ in range(120):
            if exe:                        # o exe escolhe a porta sozinho: procura a que o processo (ou o filho) abriu
                ps = ("$ids = @(%d) + @(Get-CimInstance Win32_Process -Filter 'ParentProcessId=%d' | ForEach-Object ProcessId); "
                      "Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -ErrorAction SilentlyContinue | "
                      "Where-Object { $ids -contains $_.OwningProcess } | Select-Object -First 1 -ExpandProperty LocalPort") % (srv.pid, srv.pid)
                porta = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.strip()
                base = f"http://127.0.0.1:{porta}" if porta else base
            try:
                urllib.request.urlopen(base + "/api/history", timeout=2).read()
                break
            except Exception:
                time.sleep(0.5)
        import re
        pagina = urllib.request.urlopen(base + "/", timeout=5).read().decode("utf-8", "replace")
        print("       servidor:", "exe" if exe else "fonte", base, "versão", (re.findall(r"pipeline\.js\?v=([\d.]+)", pagina) or ["?"])[0])
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", headless=True)
            pg = b.new_page(viewport={"width": 1500, "height": 950})
            erros: list[str] = []
            pg.on("pageerror", lambda e: erros.append(str(e)))
            pg.goto(base, wait_until="load")
            pg.wait_for_timeout(1500)
            pg.add_style_tag(content="#licLock, .driver-overlay, .driver-popover, #obWrap{display:none !important}")
            ultimo: dict = {}

            def trocar(route, _pedido=None):
                r = route.fetch()
                corpo = r.json()
                (corpo.get("deal") or corpo)["timeline"] = linha_do_tempo()
                ultimo["deal"] = corpo.get("deal") or corpo
                route.fulfill(response=r, body=json.dumps(corpo), headers={**r.headers, "content-type": "application/json"})

            def capturar(route, pedido):
                enviados.append(json.loads(pedido.post_data or "{}"))
                route.fulfill(status=200, content_type="application/json", body=json.dumps(ultimo["deal"]))

            pg.route("**/api/pipeline/deal?*", trocar)
            pg.route("**/api/pipeline/event", capturar)

            def abrir():
                pg.evaluate("() => document.querySelector('[data-dl-close]')?.click()")
                pg.wait_for_timeout(250)
                pg.evaluate("(f) => window.openDeal({ file: f })", f"{arq}.pdf")
                pg.wait_for_selector("#dlGantt .bar-wrapper", timeout=8000)
                pg.wait_for_timeout(400)

            def caixa(sel):
                return pg.locator(sel).first.bounding_box()

            def arrastar(x0, y0, dx):
                pg.mouse.move(x0, y0)
                pg.mouse.down()
                for k in range(1, 9):
                    pg.mouse.move(x0 + dx * k / 8, y0)
                    pg.wait_for_timeout(15)
                pg.mouse.up()
                pg.wait_for_timeout(700)

            def ultimo_toast():
                return pg.evaluate("(() => { const t = [...document.querySelectorAll('.notyf__toast')].pop(); return t ? t.innerText : ''; })()")

            abrir()
            conferir("a dica de uso aparece embaixo do calendário", "Arraste uma barra" in pg.inner_text(".dl-gantt-dica"))
            b0 = caixa('#dlGantt .bar-wrapper[data-id="g0"] .bar')
            por_dia = b0["width"] / 8                       # Contato: 12 → 5 dias atrás, desenhado com o dia final inteiro
            conferir("as barras estão no modo por dia", 8 <= por_dia <= 120, round(por_dia, 1))
            if fotos:
                pg.locator("#dlGantt").screenshot(path=str(fotos / "calendario_antes.png"))

            # 1. encurtar o Contato: puxa a ponta direita 2 dias para a esquerda -> a NDA passa a começar 2 dias antes
            enviados.clear()
            pg.mouse.move(b0["x"] + b0["width"] / 2, b0["y"] + b0["height"] / 2)
            pg.wait_for_timeout(200)
            h = caixa('#dlGantt .bar-wrapper[data-id="g0"] .handle.right')
            arrastar(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2, -2 * por_dia)
            conferir("encurtar a etapa passada: a seguinte começa antes", enviados == [{"ref": enviados[0]["ref"] if enviados else "", "type": "datas", "starts": {K1: dia(7)}}], enviados)

            # 2. mover o Contato inteiro 2 dias para a esquerda -> começa e termina 2 dias antes
            abrir(); enviados.clear()
            b0 = caixa('#dlGantt .bar-wrapper[data-id="g0"] .bar')
            arrastar(b0["x"] + b0["width"] / 2, b0["y"] + b0["height"] / 2, -2 * por_dia)
            ok = len(enviados) == 1 and enviados[0].get("starts") == {"inicio": dia(14), K1: dia(7)}
            conferir("mover a etapa: início e fim andam juntos", ok, enviados)

            # 3. esticar a etapa atual para a direita: não pode (ela vai até hoje)
            abrir(); enviados.clear()
            b1 = caixa('#dlGantt .bar-wrapper[data-id="g1"] .bar')
            pg.mouse.move(b1["x"] + b1["width"] / 2, b1["y"] + b1["height"] / 2)
            pg.wait_for_timeout(200)
            h = caixa('#dlGantt .bar-wrapper[data-id="g1"] .handle.right')
            arrastar(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2, 3 * por_dia)
            conferir("esticar a etapa atual não salva nada", not enviados, enviados)
            conferir("e explica por quê", "vai até hoje" in ultimo_toast(), ultimo_toast())

            # 4. puxar o início da NDA para antes do início do Contato: as etapas não podem trocar de ordem
            abrir(); enviados.clear()
            b1 = caixa('#dlGantt .bar-wrapper[data-id="g1"] .bar')
            pg.mouse.move(b1["x"] + b1["width"] / 2, b1["y"] + b1["height"] / 2)
            pg.wait_for_timeout(200)
            h = caixa('#dlGantt .bar-wrapper[data-id="g1"] .handle.left')
            arrastar(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2, -10 * por_dia)
            conferir("inverter a ordem das etapas não salva nada", not enviados, enviados)
            conferir("e avisa que precisam ficar na ordem", "na ordem" in ultimo_toast(), ultimo_toast())
            n_barras = pg.locator("#dlGantt .bar-wrapper").count()
            conferir("o calendário volta ao que era", n_barras == 2, n_barras)
            if fotos:
                pg.locator("#dlGantt").screenshot(path=str(fotos / "calendario_depois.png"))
            conferir("sem erro de script", not erros, erros[:3])
            b.close()
    finally:
        if exe:                            # o exe abre um processo filho: fecha a árvore inteira (só a que este teste abriu)
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(srv.pid)], capture_output=True)
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:
            srv.kill()
        shutil.rmtree(dados, ignore_errors=True)
    print("\nRESULTADO:", "tudo certo" if not falhas else f"{len(falhas)} falhas")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
