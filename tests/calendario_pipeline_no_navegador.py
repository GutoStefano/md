"""Confere no navegador o calendário da pasta do deal: cada data numa linha só, sem rótulo sobre rótulo, nos períodos curtos e longos.

Fora da suíte automática, porque precisa do Edge e do Playwright. Abre o app real com uma pasta de dados temporária, sem IA e sem licença:

    "%LOCALAPPDATA%\\BatisAnalyser\\_toolchain\\py3127\\tools\\python.exe" tests\\calendario_pipeline_no_navegador.py [pasta_das_fotos]

Mede o texto desenhado (não a caixa), que é o que o usuário vê: em semanas, "21 ago. - 27" quebrava em três linhas e o "hoje" cortava o número.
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
PORTA = 8796
falhas: list[str] = []
MEDIR = """() => {
  const caixa = (t) => { const r = document.createRange(); r.selectNodeContents(t); return [...r.getClientRects()].filter(x => x.width > 0); };
  const vis = (s) => [...document.querySelectorAll('#dlGantt ' + s)].filter(t => t.style.visibility !== 'hidden' && t.getClientRects().length && t.textContent.trim());
  const mapa = (t) => { const c = caixa(t); return { txt: t.textContent, linhas: c.length, l: c.length ? Math.min(...c.map(x => x.left)) : 0, r: c.length ? Math.max(...c.map(x => x.right)) : 0 }; };
  const sob = (xs, folga) => { const o = []; xs.sort((a, b) => a.l - b.l).forEach((x, i) => { if (i && x.l < xs[i - 1].r + folga) o.push(xs[i - 1].txt + ' + ' + x.txt); }); return o; };
  const inf = vis('.lower-text').map(mapa), sup = vis('.upper-text').map(mapa);
  const pill = document.querySelector('#dlGantt .lower-text.current-date-highlight');
  let corte = null, pillTxt = null;
  if (pill) { const p = pill.getBoundingClientRect(), c = caixa(pill); pillTxt = pill.textContent;
    corte = pill.style.visibility === 'hidden' ? 'escondido' : (!c.length || Math.min(...c.map(x => x.left)) < p.left - .5 || Math.max(...c.map(x => x.right)) > p.right + .5 || c.length > 1) ? 'cortado' : ''; }
  const box = document.querySelector('#dlGantt .gantt-container').getBoundingClientRect();
  return { colunas: document.querySelectorAll('#dlGantt .lower-text').length, visiveis: inf.length, quebra: inf.concat(sup).filter(x => x.linhas > 1).map(x => x.txt),
           sobre_inf: sob(inf, 1), sobre_sup: sob(sup, 4), fora: inf.concat(sup).filter(x => x.r > box.right + 1 || x.l < box.left - 1).map(x => x.txt),
           corte, pillTxt, amostra: inf.slice(0, 7).map(x => x.txt), sup: sup.map(x => x.txt),
           rola: document.querySelector('#dlGantt .gantt-container').scrollWidth - document.querySelector('#dlGantt .gantt-container').clientWidth };
}"""


def conferir(nome, ok, info=""):
    print(("ok     " if ok else "FALHOU ") + nome + (f"  [{str(info)[:300]}]" if info != "" else ""), flush=True)
    if not ok:
        falhas.append(nome)


def linha_do_tempo(dias: int) -> list[dict]:
    hoje = dt.datetime.now()
    meio = hoje - dt.timedelta(days=dias * 0.4)
    ini = hoje - dt.timedelta(days=dias)
    return [{"stage": "contato", "label": "Contato", "start": ini.isoformat(timespec="seconds"), "end": meio.isoformat(timespec="seconds"), "current": False},
            {"stage": "nda", "label": "NDA", "start": meio.isoformat(timespec="seconds"), "end": hoje.isoformat(timespec="seconds"), "current": True}]


def main() -> int:
    fotos = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if fotos:
        fotos.mkdir(parents=True, exist_ok=True)
    dados = Path(tempfile.mkdtemp(prefix="gantt_app_"))
    saida = dados / "outputs"
    saida.mkdir()
    arq = "Ficticia_20261106_110000"
    (saida / f"{arq}.pdf").write_bytes(b"%PDF-1.4 ficticio")
    (saida / f"{arq}.json").write_text(json.dumps({"company_name": "Empresa Fictícia", "verdict": "FURTHER EXPLORE", "date": "06/11/2026",
                                                   "financial_metrics": {"ev_5x_ebitda": "R$ 50,0 mi"}, "_meta": {"kind": "scorecard", "project": "Projeto Teste"}}), encoding="utf-8")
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
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", headless=True)
            for largura in (1600, 1100):
                pg = b.new_page(viewport={"width": largura, "height": 900})
                erros = []
                pg.on("pageerror", lambda e: erros.append(str(e)))
                pg.goto(base, wait_until="load")
                pg.wait_for_timeout(1500)
                pg.add_style_tag(content="#licLock, .driver-overlay, .driver-popover{display:none !important}")
                for dias in (3, 12, 30, 36, 60, 100, 110, 150, 151, 220, 400, 900):
                    def trocar(route, _pedido=None, _dias=dias):
                        r = route.fetch()
                        corpo = r.json()
                        (corpo.get("deal") or corpo)["timeline"] = linha_do_tempo(_dias)
                        route.fulfill(response=r, body=json.dumps(corpo), headers={**r.headers, "content-type": "application/json"})
                    pg.route("**/api/pipeline/deal?*", trocar)
                    pg.evaluate("(f) => window.openDeal({ file: f })", f"{arq}.pdf")
                    pg.wait_for_selector("#dlGantt .gantt-container", timeout=8000)
                    pg.wait_for_timeout(350)
                    m = pg.evaluate(MEDIR)
                    pg.unroute("**/api/pipeline/deal?*")
                    rot = f"{largura}px, {dias} dias"
                    print(f"       {rot}: {m['visiveis']} de {m['colunas']} datas · {m['amostra']} · topo {m['sup']} · hoje {m['pillTxt']!r}")
                    conferir(f"{rot}: uma linha só", not m["quebra"], m["quebra"][:6])
                    conferir(f"{rot}: datas sem encostar", not m["sobre_inf"], m["sobre_inf"][:6])
                    conferir(f"{rot}: meses sem encostar", not m["sobre_sup"], m["sobre_sup"][:6])
                    conferir(f"{rot}: nada para fora", not m["fora"], m["fora"][:6])
                    conferir(f"{rot}: 'hoje' inteiro", m["corte"] in ("", None), (m["corte"], m["pillTxt"]))
                    conferir(f"{rot}: sem rolar para o lado", m["rola"] <= 1, m["rola"])
                    conferir(f"{rot}: tem datas", m["visiveis"] >= 2, m["visiveis"])
                    if fotos and largura == 1600 and dias in (12, 110, 400):
                        pg.locator("#dlGantt").screenshot(path=str(fotos / f"calendario_{dias}d.png"))
                    pg.evaluate("() => document.querySelector('[data-dl-close]')?.click()")
                    pg.wait_for_timeout(200)
                conferir(f"{largura}px: sem erro de script", not erros, erros[:2])
                pg.close()
            b.close()
    finally:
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
