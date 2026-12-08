# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da Thoma Bravo.

https://www.thomabravo.com/portfolio tem um <select> de situação (Current / Prior). Para cada situação lê os links
/portfolio/<nome>; depois abre a página de cada empresa, que traz a descrição, o site, PLATFORM, HQ, SECTOR,
YEAR INVESTED e YEAR FOUNDED. Grava no formato de cartões do montar_cartoes.py (desc = texto original).

Uso: py3127 -I scripts/pe_coletores/thoma_bravo.py <cartoes.json>
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

BASE = "https://www.thomabravo.com"
LINKS = r"""() => [...document.querySelectorAll('a[href*="/portfolio/"]')].map(a => [a.getAttribute('href'), a.title || ''])"""
ROTULOS = ("CEO", "PLATFORM", "HQ", "SECTOR", "YEAR INVESTED", "YEAR FOUNDED", "RECENT NEWS")
# sede "Cidade, ST" nos EUA e "Cidade, ON" no Canadá
UF_EUA = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
             "RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
PROV_CAN = set("ON QC BC AB MB SK NS NB NL PE".split())


def pais_da_sede(hq: str) -> str:
    fim = hq.split(" and ")[0].split(",")[-1].strip()
    if fim in UF_EUA:
        return "United States"
    if fim in PROV_CAN:
        return "Canada"
    return {"UK": "United Kingdom", "England": "United Kingdom", "Scotland": "United Kingdom"}.get(fim, fim)


def main() -> int:
    from playwright.sync_api import sync_playwright
    saida = sys.argv[1]
    res = []
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page(viewport={"width": 1440, "height": 1000})
        situacao = {}
        for valor, rotulo in (("current", "Ativo no portfólio"), ("prior", "Exited")):
            pg.goto(f"{BASE}/portfolio?status={valor}", wait_until="networkidle", timeout=60000)
            pg.wait_for_timeout(2000)
            for _ in range(10):
                pg.mouse.wheel(0, 4000)
                pg.wait_for_timeout(300)
            for href, tit in pg.evaluate(LINKS):
                situacao.setdefault(href, (rotulo, tit))
            print(f"{valor}: {len(situacao)} links no total", flush=True)
        for i, (href, (status, tit)) in enumerate(situacao.items()):
            try:
                pg.goto(BASE + href, wait_until="domcontentloaded", timeout=45000)
                pg.wait_for_timeout(1200)
                txt = pg.evaluate("() => (document.querySelector('main') || document.body).innerText")
                site = pg.evaluate("""() => { const a = [...document.querySelectorAll('main a[href^="http"]')]
                  .find(a => /^visit /i.test(a.innerText.trim())); return a ? a.href : ''; }""")
            except Exception as e:  # noqa: BLE001
                txt, site = f"ERRO {e}", ""
            linhas = [x.strip() for x in txt.split("\n") if x.strip()]
            campos, desc = {}, []
            for j, l in enumerate(linhas):
                if l.upper() in ROTULOS and j + 1 < len(linhas):
                    campos[l.upper()] = linhas[j + 1]
            # descrição = linhas entre o nome e "Visit ..."
            for l in linhas[1:]:
                if l.lower().startswith("visit ") or l.upper() in ROTULOS:
                    break
                desc.append(l)
            hq = campos.get("HQ", "")
            res.append({"nome": linhas[0] if linhas else tit, "txt": " | ".join(v for v in (campos.get("YEAR INVESTED", ""),
                        pais_da_sede(hq) if hq else "") if v), "site": site, "status": status, "fonte": BASE + href,
                        "desc": " ".join(desc)[:900], "sede": hq, "setor_tb": campos.get("SECTOR", ""),
                        "plataforma": campos.get("PLATFORM", "")})
            if i % 25 == 0:
                print(f"{i + 1}/{len(situacao)} {href}", flush=True)
        nav.close()
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
