# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da Hellman & Friedman.

https://hf.com/our-portfolio/ traz cada empresa num pop-up escondido (.popup-content-box) com o nome (h2), Sectors,
Status (Current/Past), Geography (região) e um parágrafo que costuma começar com o ano ("In 2014, H&F acquired ...").
Lê só o bloco "All Sectors" (os outros blocos repetem as mesmas empresas). Ano = primeiro ano do parágrafo; quando o
parágrafo diz "minority investment/stake", o cartão leva "minority investment".

Uso: py3127 -I scripts/pe_coletores/hellman_friedman.py <cartoes.json>
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

URL = "https://hf.com/our-portfolio/"
LER = r"""() => [...document.querySelectorAll('.show-all-sectors .popup-content-box')].map(b => {
  // pop-up escondido: innerText perde as quebras, então separa o rótulo (<b>) do resto pelos nós de texto
  const ps = [...b.querySelectorAll('.col-lg-4 p')].map(p => { const r = p.querySelector('b');
    return [(r ? r.textContent : '').trim().toLowerCase(), [...p.childNodes].filter(n => n !== r && n.nodeType === 3)
      .map(n => n.textContent.trim()).filter(Boolean).join(', ')]; });
  const campo = n => { const p = ps.find(x => x[0].startsWith(n)); return p ? p[1] : ''; };
  const h = b.querySelector('h2');
  return { id: b.id, nome: h ? h.textContent.trim() : '', setor_site: campo('sector'), status: campo('status'),
           regiao: campo('geograph'), desc: [...b.querySelectorAll('.col-lg-8 p')].map(p => p.textContent.trim()).join(' ') }; })"""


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
    res, vistos = [], set()
    for b in brutos:
        if not b["nome"] or b["id"] in vistos:
            continue
        vistos.add(b["id"])
        ano = re.search(r"\b(19[6-9]\d|20[0-3]\d)\b", b["desc"])
        oper = "minority investment" if re.search(r"minority (investment|stake|position)", b["desc"], re.I) else ""
        st = b["status"].lower()
        status = "Ativo no portfólio" if st.startswith("current") else "Exited" if st.startswith("past") else ""
        res.append({"nome": b["nome"], "txt": " | ".join(x for x in (ano.group(0) if ano else "", b["regiao"], oper) if x),
                    "site": "", "status": status, "fonte": URL, "desc": b["desc"][:900], "setor_site": b["setor_site"],
                    "regiao": b["regiao"]})
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {sys.argv[1]}; atuais {sum(1 for r in res if r['status'].startswith('Ativo'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
