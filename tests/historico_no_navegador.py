"""Confere no navegador que o Histórico e o Início do app mostram veredito e empresa como texto, nunca como código.

Fora da suíte automática, porque precisa do Edge e do Playwright. Abre o app real com uma pasta de dados temporária, sem IA e sem licença:

    "%LOCALAPPDATA%\\BatisAnalyser\\_toolchain\\py3127\\tools\\python.exe" tests\\historico_no_navegador.py

O app passa o veredito para maiúsculas, então um código que rode ali dá o erro "WINDOW is not defined": por isso o teste olha também os erros da página.
"""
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
PORTA = 8797
ATAQUE = "<img data-xss=1 src=x onerror=\"window.__xss=1\">"
NUMEROS = {"financial_metrics": {"ev_5x_ebitda": "R$ 50,0 mi", "ebitda_margin": "20%"}}
falhas: list[str] = []


def conferir(nome, ok, info=""):
    print(("ok     " if ok else "FALHOU ") + nome + (f"  [{str(info)[:400]}]" if info != "" else ""), flush=True)
    if not ok:
        falhas.append(nome)


def relatorio(pasta: Path, arquivo: str, empresa: str, veredito: str, projeto: str) -> None:
    (pasta / f"{arquivo}.pdf").write_bytes(b"%PDF-1.4 ficticio")
    (pasta / f"{arquivo}.json").write_text(json.dumps({"company_name": empresa, "verdict": veredito, "date": "06/11/2026",
                                                       "_meta": {"kind": "scorecard", "project": projeto}, **NUMEROS}), encoding="utf-8")


def main() -> int:
    dados = Path(tempfile.mkdtemp(prefix="hist_app_"))
    saida = dados / "outputs"
    saida.mkdir()
    relatorio(saida, "Ficticia_20261106_110000", ATAQUE + "Empresa Ficticia", ATAQUE + "further explore", "Projeto Teste")
    relatorio(saida, "Normal_20261106_100000", "Empresa Normal & Filhos", "FURTHER EXPLORE", "Projeto Dois")
    env = {**os.environ, "BATIS_DATA_DIR": str(dados), "BATIS_PORT": str(PORTA), "BATIS_HOST": "127.0.0.1"}
    srv = subprocess.Popen([str(PY), str(RAIZ / "serve.py"), "--no-browser"], env=env, cwd=str(RAIZ), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{PORTA}"
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(base + "/api/history", timeout=2).read()
                break
            except Exception:
                time.sleep(0.5)
        itens = json.loads(urllib.request.urlopen(base + "/api/history", timeout=10).read())["items"]
        conferir("o servidor devolve o veredito com o código, como veio do arquivo", any("data-xss" in (i.get("verdict") or "") for i in itens))
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", headless=True)
            pg = b.new_page(viewport={"width": 1400, "height": 900})
            erros: list[str] = []
            pg.on("pageerror", lambda e: erros.append(str(e)))
            pg.goto(base + "/", wait_until="domcontentloaded")
            pg.wait_for_timeout(2500)
            # Desenha com as próprias funções do app, sem depender da tela de licença.
            r = pg.evaluate("""async () => {
                const { items } = await fetch('/api/history').then(r => r.json());
                histItems = items; renderHistory();
                await new Promise(r => setTimeout(r, 800));
                return { xss: window.__xss || 0, tags: document.querySelectorAll('[data-xss]').length,
                         snaps: [...document.querySelectorAll('.hm-snapcard')].map(c => c.querySelector('.hm-snverd b')?.textContent),
                         linhas: [...document.querySelectorAll('#historyWrap .histrow')].map(l => ({ meta: l.querySelector('.hmeta')?.textContent,
                            badge: l.querySelector('.badge')?.textContent, cls: l.querySelector('.badge')?.className, nome: l.querySelector('.hcompany')?.textContent })) };
            }""")
            b.close()
        atk = next((x for x in r["linhas"] if x["nome"] == "Projeto Teste"), {})
        nor = next((x for x in r["linhas"] if x["nome"] == "Projeto Dois"), {})
        conferir("nenhuma tag do ataque entra na página", r["tags"] == 0, r["tags"])
        conferir("nenhum código do ataque rodou", not erros and r["xss"] == 0, erros[:2])
        conferir("o veredito do Histórico aparece como texto", "<IMG DATA-XSS" in (atk.get("badge") or ""), atk.get("badge"))
        conferir("a empresa do Histórico aparece como texto", "<img data-xss" in (atk.get("meta") or ""), atk.get("meta"))
        conferir("veredito normal do Histórico segue igual", nor.get("badge") == "FURTHER EXPLORE" and "explore" in (nor.get("cls") or ""), nor)
        conferir("nome com & aparece certo", "Empresa Normal & Filhos" in (nor.get("meta") or ""), nor.get("meta"))
        conferir("o veredito do Início aparece como texto", any("<IMG DATA-XSS" in (s or "") for s in r["snaps"]), r["snaps"])
        conferir("veredito normal do Início segue igual", "Avança" in r["snaps"], r["snaps"])
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except Exception:
            srv.kill()
        shutil.rmtree(dados, ignore_errors=True)
    print("\nRESULTADO:", "tudo certo" if not falhas else f"{len(falhas)} falhas: {falhas}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
