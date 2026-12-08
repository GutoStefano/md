# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da Veritas Capital.

https://www.veritascapital.com/portfolio/ traz cada empresa num modal escondido (.portfolio--modal, data-title = nome)
com o texto (.portfolio--modal__copy) e os campos Sector, Status (Current/Realized) e Strategies (Flagship, Vantage...).
O site não informa ano nem país.

Uso: py3127 -I scripts/pe_coletores/veritas.py <cartoes.json> <compacto.txt>
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

URL = "https://www.veritascapital.com/portfolio/"
LER = r"""() => [...document.querySelectorAll('.portfolio--modal')].map(m => {
  const meta = {}; m.querySelectorAll('.portfolio--modal__meta p').forEach(p => { const r = p.querySelector('strong');
    if (r) meta[r.textContent.trim().toLowerCase()] = p.textContent.replace(r.textContent, '').trim(); });
  const a = [...m.querySelectorAll('a[href^="http"]')].map(a => a.href).find(u => !u.includes('veritascapital.com'));
  const c = m.querySelector('.portfolio--modal__copy');
  return { nome: m.dataset.title || '', desc: c ? c.textContent.replace(/\s+/g, ' ').trim() : '', site: a || '', ...meta }; })"""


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
        st = b.get("status", "").lower()
        status = "Ativo no portfólio" if st.startswith("current") else "Exited" if st.startswith("realized") else ""
        res.append({"nome": b["nome"], "txt": "", "site": b["site"], "status": status, "fonte": URL,
                    "desc": b["desc"][:900], "setor_site": b.get("sector", ""), "estrategia": b.get("strategies", "")})
        linhas.append(f"{len(res) - 1} {b['nome']} [{b.get('sector', '')} / {b.get('strategies', '')} / {status}] :: {b['desc'][:330]}")
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write("\n".join(linhas))
    print(f"total {len(res)}; atuais {sum(1 for r in res if r['status'].startswith('Ativo'))}; "
          f"sem descrição {sum(1 for r in res if not r['desc'])}; com site {sum(1 for r in res if r['site'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
