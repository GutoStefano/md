# -*- coding: utf-8 -*-
"""Coletor genérico (sem IA): página de lista com links para uma página por investida.

Uso: py3127 -I scripts/pe_coletores/lista_detalhes.py <saida.json> "<url da lista>" "<regex do caminho do link>" [máx.]

Lista paginada: ponha {n} no lugar do número da página (ex.: "https://kpsfund.com/investments/page/{n}/").
Filtro antes de ler a lista: --cliques "CURRENT>>ALL" (clica no elemento com esse texto exato, um depois do outro).
Refazer só as páginas com ERRO de um resultado já gravado: lista_detalhes.py --refazer <saida.json>

Abre a lista, rola a página e clica em "Load more"/"View more" enquanto houver; junta os links cujo href casa com o
regex (sem repetir) e abre cada um. De cada página guarda o título (h1), o texto principal (main/article/body, até
2500 caracteres), os links externos (o primeiro costuma ser o site da empresa) e o texto do cartão na lista.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

LINKS = r"""(rx) => { const r = new RegExp(rx, 'i'); return [...document.querySelectorAll('a[href]')]
  .filter(a => r.test(a.href)).map(a => [a.href.split('#')[0].split('?')[0], (a.innerText || a.title || '').trim().slice(0, 300),
   ((a.closest('li,article,div') || a).innerText || '').trim().slice(0, 400)]); }"""
CLIQUES = ""
MAIS = re.compile(r"^(load more|view more|show more|see more|more|ver mais|carregar mais|view all|show all)$", re.I)
PAGINA = r"""() => { const m = document.querySelector('main') || document.querySelector('article') || document.body;
  const h = document.querySelector('h1'); const host = location.hostname.replace(/^www\./, '');
  const ext = [...m.querySelectorAll('a[href^="http"]')].map(a => a.href)
     .filter(u => !u.includes(host) && !/linkedin|twitter|x\.com|facebook|instagram|youtube|google|apple\.com|cookie/i.test(u));
  return { titulo: h ? h.innerText.trim() : document.title, texto: m.innerText.trim().slice(0, 2500), externos: [...new Set(ext)].slice(0, 5) }; }"""


def main() -> int:
    from playwright.sync_api import sync_playwright
    global CLIQUES
    args = sys.argv[1:]
    if "--cliques" in args:
        k = args.index("--cliques")
        CLIQUES = args[k + 1]
        del args[k:k + 2]
    if args[0] == "--refazer":          # abre de novo só as páginas que deram ERRO num resultado já gravado
        res = json.load(open(args[1], encoding="utf-8"))
        with sync_playwright() as p:
            nav = p.chromium.launch(channel="msedge", headless=True)
            for d in res:
                if not d.get("texto", "").startswith("ERRO"):
                    continue
                pg = nav.new_page(viewport={"width": 1440, "height": 1000})
                try:
                    pg.goto(d["url"], wait_until="domcontentloaded", timeout=45000)
                    pg.wait_for_timeout(1300)
                    d.update(pg.evaluate(PAGINA))
                except Exception as e:  # noqa: BLE001
                    d["texto"] = f"ERRO {str(e)[:150]}"
                pg.close()
            nav.close()
        json.dump(res, open(args[1], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        print(f"ainda com erro: {sum(1 for d in res if d.get('texto', '').startswith('ERRO'))}")
        return 0
    saida, url, rx = args[0], args[1], args[2]
    maximo = int(args[3]) if len(args) > 3 else 2000
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page(viewport={"width": 1440, "height": 1000})
        vistos = {}
        paginada = "{n}" in url
        if paginada:        # lista paginada: .../page/{n}/ — segue até uma página não trazer link novo
            for n in range(1, 80):
                try:
                    pg.goto(url.replace("{n}", str(n)), wait_until="domcontentloaded", timeout=45000)
                    pg.wait_for_timeout(1500)
                except Exception:  # noqa: BLE001
                    break
                antes = len(vistos)
                for h, t, c in pg.evaluate(LINKS, rx):
                    vistos.setdefault(h, (t, c))
                if len(vistos) == antes:
                    break
            url = url.replace("{n}", "1")
        else:
            pg.goto(url, wait_until="networkidle", timeout=60000)
            pg.wait_for_timeout(2000)
            for alvo in [c for c in CLIQUES.split(">>") if c]:     # ex.: abrir o filtro "CURRENT" e escolher "ALL"
                pg.locator("button, a, li, [role=option], label").filter(
                    has_text=re.compile("^\\s*" + re.escape(alvo) + "\\s*$", re.I)).first.click()
                pg.wait_for_timeout(1500)
        for _ in range(0 if paginada else 40):
            for _ in range(6):
                pg.mouse.wheel(0, 4000)
                pg.wait_for_timeout(250)
            for h, t, c in pg.evaluate(LINKS, rx):
                if h.rstrip("/") != url.rstrip("/").split("?")[0]:
                    vistos.setdefault(h, (t, c))
            botoes = [b for b in pg.query_selector_all("button, a") if b.is_visible() and MAIS.match((b.inner_text() or "").strip())]
            if not botoes:
                break
            antes = len(vistos)
            try:
                botoes[0].click()
                pg.wait_for_timeout(2000)
            except Exception:  # noqa: BLE001
                break
            for h, t, c in pg.evaluate(LINKS, rx):
                vistos.setdefault(h, (t, c))
            if len(vistos) == antes:
                break
        print(f"{len(vistos)} links", flush=True)
        res = []
        for i, (h, (t, c)) in enumerate(list(vistos.items())[:maximo]):
            try:
                pg.goto(h, wait_until="domcontentloaded", timeout=45000)
                pg.wait_for_timeout(1300)
                d = pg.evaluate(PAGINA)
            except Exception as e:  # noqa: BLE001
                d = {"titulo": "", "texto": f"ERRO {str(e)[:150]}", "externos": []}
                pg.close()          # página presa (redirecionamento em laço) atrapalha as próximas: abre outra
                pg = nav.new_page(viewport={"width": 1440, "height": 1000})
            d.update(url=h, link=t, cartao=c)
            res.append(d)
            if i % 25 == 0:
                print(f"{i + 1}/{len(vistos)} {h}", flush=True)
        nav.close()
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
