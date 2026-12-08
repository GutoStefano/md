# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio atual da KKR.

A página https://www.kkr.com/invest/portfolio lê uma API JSON paginada (15 por página) com nome, sede, região, classe de
ativo, setor, ano do investimento, site e descrição curta. Grava direto no formato de cartões do montar_cartoes.py
(txt = "ano | país da sede | classe de ativo"); a descrição original fica em "desc" para a tradução.

Uso: py3127 -I scripts/pe_coletores/kkr.py <cartoes.json>
"""
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

PAGINA = "https://www.kkr.com/invest/portfolio"
API = ("https://www.kkr.com/content/kkr/sites/global/en/invest/portfolio/jcr:content/root/main-par/"
       "bioportfoliosearch.bioportfoliosearch.json?page={n}&sortParameter=&sortingOrder=asc&keyword=&cfnode=")


# sede que termina em estado/cidade em vez do país
PAIS = {"US": "United States", "USA": "United States", "Massachusetts": "United States", "California": "United States",
        "MD": "United States", "Ohio": "United States", "Utah": "United States", "CO": "United States", "Texas": "United States",
        "UT": "United States", "NY": "United States", "Tel Aviv": "Israel", "Mumbai": "India", "Korea": "South Korea",
        "Korea (South)": "South Korea"}


def main() -> int:
    from playwright.sync_api import sync_playwright
    saida = sys.argv[1]
    res = []
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page()
        pg.goto(PAGINA, wait_until="domcontentloaded", timeout=60000)
        n, paginas = 1, 1
        while n <= paginas:
            d = pg.request.get(API.format(n=n), timeout=30000).json()
            paginas = int(d.get("pages") or 1)
            for x in d.get("results", []):
                pais = (x.get("hq") or "").split(",")[-1].strip()
                pais = PAIS.get(pais, pais)
                classe = (x.get("assetClass") or "").split(",")[0].strip()
                desc = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x.get("description") or ""))).strip()
                site = (x.get("url") or "").strip()
                if site and not site.startswith("http"):
                    site = "https://" + site
                res.append({"nome": x.get("name", "").strip(), "txt": " | ".join(v for v in (x.get("yoi", ""), pais, classe) if v),
                            "site": site, "status": "Ativo no portfólio", "fonte": PAGINA, "desc": desc,
                            "setor_kkr": x.get("industry", ""), "sede": x.get("hq", "")})
            print(f"página {n}/{paginas}: total {len(res)}", flush=True)
            n += 1
            pg.wait_for_timeout(400)
        nav.close()
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
