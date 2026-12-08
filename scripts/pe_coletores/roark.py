# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da Roark Capital.

https://www.roarkcapital.com/portfolio/all-industries tem duas seções (section.portfolio-section, "--current" e
"--previous"); cada empresa é um article com um <dialog> escondido: nome (h2), uma frase, link do site e "Market
Sectors". O site não informa ano nem país. O aviso de cookies só tem "Continue to site" (não é clicado; a página é
lida sem aceitar nada).

Uso: py3127 -I scripts/pe_coletores/roark.py <cartoes.json> <compacto.txt>
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

URL = "https://www.roarkcapital.com/portfolio/all-industries"
LER = r"""() => [...document.querySelectorAll('section.portfolio-section')].flatMap(s => {
  const atual = /--current/.test(s.className) ? 'atual' : /--previous|--past|--former/.test(s.className) ? 'saida' : s.className;
  return [...s.querySelectorAll('article.portfolio-section__portfolio')].map(a => {
    const t = a.querySelector('.portfolio-section__dialog-title'), l = a.querySelector('.portfolio-section__dialog-link');
    const img = a.querySelector('.portfolio-section__logo img');
    return { nome: t ? t.textContent.trim() : (img ? img.alt : ''), situacao: atual, site: l ? l.href : '',
             desc: [...a.querySelectorAll('.portfolio-section__dialog-content p')].map(p => p.textContent.trim()).join(' '),
             setor_site: [...a.querySelectorAll('.category')].map(c => c.textContent.trim()).join(', ') }; }); })"""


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
        status = "Ativo no portfólio" if b["situacao"] == "atual" else "Exited" if b["situacao"] == "saida" else ""
        res.append({"nome": b["nome"], "txt": "", "site": b["site"], "status": status, "fonte": URL,
                    "desc": b["desc"][:900], "setor_site": b["setor_site"]})
        linhas.append(f"{len(res) - 1} {b['nome']} [{b['setor_site']} / {status or b['situacao']}] :: {b['desc'][:300]}")
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    print(f"total {len(res)}; atuais {sum(1 for r in res if r['status'].startswith('Ativo'))}; "
          f"saídas {sum(1 for r in res if r['status'] == 'Exited')}; sem descrição {sum(1 for r in res if not r['desc'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
