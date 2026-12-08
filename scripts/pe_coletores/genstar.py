# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da Genstar Capital.

https://www.gencap.com/companies/ traz cada empresa num pop-up escondido (.popup-content-box): nome (h2), parágrafo,
link do site, "Status: Current / 2021 Investment" ou "Status: Past", "Sector: ...". Os blocos por filtro repetem as
mesmas empresas; fica uma por nome. A página "complete list of investments" tem mais saídas, mas só o nome (sem
nenhuma informação), e por isso não entram.

Uso: py3127 -I scripts/pe_coletores/genstar.py <cartoes.json> <compacto.txt>
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

URL = "https://www.gencap.com/companies/"
LER = r"""() => [...document.querySelectorAll('.popup-content-box')].map(b => {
  const campo = c => { const e = b.querySelector('.' + c); if (!e) return ''; const r = e.querySelector('b');
    return e.textContent.replace(r ? r.textContent : '', '').trim(); };
  const a = b.querySelector('p a[href^="http"]'); const h = b.querySelector('h2');
  return { nome: h ? h.textContent.trim() : '', status: campo('status'), setor_site: campo('sector'), site: a ? a.href : '',
           desc: [...b.querySelectorAll('.text > p')].filter(p => !p.querySelector('a')).map(p => p.textContent.trim()).join(' ') }; })"""


def main() -> int:
    from playwright.sync_api import sync_playwright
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
    res, linhas, vistos = [], [], set()
    for b in brutos:
        if not b["nome"] or b["nome"].lower() in vistos:
            continue
        vistos.add(b["nome"].lower())
        st = b["status"].lower()
        ano = re.search(r"\b(19|20)\d\d\b", b["status"])
        status = "Ativo no portfólio" if st.startswith("current") else "Exited" if st.startswith("past") else ""
        res.append({"nome": b["nome"], "txt": ano.group(0) if ano else "", "site": b["site"], "status": status,
                    "fonte": URL, "desc": b["desc"][:900], "setor_site": b["setor_site"]})
        linhas.append(f"{len(res) - 1} {b['nome']} [{b['setor_site']} / {status}] :: {b['desc'][:330]}")
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    print(f"total {len(res)} -> {sys.argv[1]}; atuais {sum(1 for r in res if r['status'].startswith('Ativo'))}; "
          f"sem descrição {sum(1 for r in res if not r['desc'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
