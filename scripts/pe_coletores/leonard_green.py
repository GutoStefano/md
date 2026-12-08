# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da Leonard Green & Partners.

https://www.leonardgreen.com/portfolio/ traz todas as empresas (atuais e passadas) na mesma página, cada uma num
.custom-content: h2 = nome, h3 = sede ("Draper, UT"), link = site, h4 = descrição, h5 = "Sector: ...", "Deal Type: ...",
"Status: Current/Past". O site não informa o ano do investimento. Sede vira país (UF dos EUA → United States).

Uso: py3127 -I scripts/pe_coletores/leonard_green.py <cartoes.json>
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

URL = "https://www.leonardgreen.com/portfolio/"
LER = r"""() => [...document.querySelectorAll('.custom-content')].map(c => {
  const t = s => { const e = c.querySelector(s); return e ? e.textContent.trim().replace(/\s+/g, ' ') : ''; };
  const h5 = {}; c.querySelectorAll('h5').forEach(e => { const [k, ...v] = e.textContent.split(':'); h5[k.trim().toLowerCase()] = v.join(':').trim(); });
  const a = c.querySelector('a[href^="http"]');
  return { nome: t('h2'), sede: t('h3'), site: a ? a.href : '', desc: t('h4'), setor_site: h5['sector'] || '',
           tipo: h5['deal type'] || '', status: h5['status'] || '' }; })"""
# tipo de operação do site → texto que o montar_cartoes reconhece
TIPO = {"buyout": "buyout", "growth equity": "growth equity", "recapitalization": "recapitalization",
        "take-private": "public-to-private", "single-asset continuation vehicle": "single-asset continuation vehicle"}


def tipo(t: str) -> str:
    t = t.lower().replace("single asset", "single-asset").strip()
    return TIPO.get(t) or ("buyout" if t.startswith("buyout") else "")


def main() -> int:
    from playwright.sync_api import sync_playwright
    from detalhes_para_cartoes import pais_da_sede
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page(viewport={"width": 1440, "height": 1000})
        pg.goto(URL, wait_until="domcontentloaded", timeout=60000)
        try:
            pg.wait_for_load_state("networkidle", timeout=15000)
        except Exception:  # noqa: BLE001
            pass
        brutos = pg.evaluate(LER)
        nav.close()
    res, vistos = [], set()
    for b in brutos:
        if not b["nome"] or b["nome"] in vistos:
            continue
        vistos.add(b["nome"])
        st = b["status"].lower()
        status = "Ativo no portfólio" if st.startswith("current") else "Exited" if st.startswith("past") else ""
        partes = [pais_da_sede(b["sede"]) if b["sede"] else "", tipo(b["tipo"])]
        res.append({"nome": b["nome"], "txt": " | ".join(x for x in partes if x), "site": b["site"], "status": status,
                    "fonte": URL, "desc": b["desc"][:900], "sede": b["sede"], "setor_site": b["setor_site"],
                    "tipo": b["tipo"]})
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {sys.argv[1]}; atuais {sum(1 for r in res if r['status'].startswith('Ativo'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
