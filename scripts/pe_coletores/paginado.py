# -*- coding: utf-8 -*-
"""Coletor genérico (sem IA) para portfólios paginados em que cada investida é um "cartão" na página.

Uso (Python com Playwright, o do _toolchain):
  py3127 -I scripts/pe_coletores/paginado.py <saida.json> "<url com {n} no lugar do número da página>" "<seletor CSS do cartão>" [páginas máx.]

Exemplo (Advent International, 10 por página):
  py3127 -I scripts/pe_coletores/paginado.py advent.json "https://www.adventinternational.com/investments/?sf_paged={n}" "article.c-card-investment-directory" 60

Cada cartão vira: nome (primeiro título h1-h4), texto (textContent, inclusive o que fica recolhido), links externos (site
da empresa) e as classes CSS (alguns sites marcam setor/país/situação nelas). Para quando a página repete a anterior.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

JS = r"""(sel) => [...document.querySelectorAll(sel)].map(c => {
  const h = c.querySelector('h1,h2,h3,h4,h5');
  const host = location.hostname.replace(/^www\./, '');
  const ext = [...c.querySelectorAll('a[href]')].map(a => a.href).filter(u => u.startsWith('http') && !u.includes(host));
  return { nome: h ? h.textContent.trim().replace(/\s+/g, ' ') : '',
           txt: (c.textContent || '').trim().replace(/\s*\n\s*/g, ' | ').replace(/(\s*\|\s*)+/g, ' | ').slice(0, 1500),
           site: ext[0] || '', classes: (c.className || '').toString() };
})"""


def main() -> int:
    from playwright.sync_api import sync_playwright
    saida, modelo, sel = sys.argv[1], sys.argv[2], sys.argv[3]
    maximo = int(sys.argv[4]) if len(sys.argv) > 4 else 100
    res, ult = [], None
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page(viewport={"width": 1440, "height": 1000})
        for n in range(1, maximo + 1):
            try:
                pg.goto(modelo.replace("{n}", str(n)), wait_until="domcontentloaded", timeout=45000)
                pg.wait_for_timeout(1800)
                cartoes = pg.evaluate(JS, sel)
            except Exception as e:  # noqa: BLE001
                print(f"página {n}: erro {e}", flush=True)
                break
            chave = json.dumps([c["nome"] for c in cartoes])
            if not cartoes or chave == ult:
                break
            ult = chave
            res += cartoes
            print(f"página {n}: {len(cartoes)} (total {len(res)})", flush=True)
        nav.close()
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} cartões -> {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
