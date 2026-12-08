# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da Insight Partners.

A lista vem do mesmo endereço que a página usa (/wp-json/insight/v1/get-companies?page=N&sort=az: nome, slug e
"location" = "Cidade, Estado, País"). Depois abre /portfolio/<slug>/ de cada uma: o texto entre "Go to home page" e
"Investment Team" é a descrição; os campos Sectors, Initial Investment (Mês AAAA) e Status (Current/Prior Investment)
vêm logo abaixo. A Insight é investidora de growth: o papel padrão é "growth equity".

Uso: py3127 -I scripts/pe_coletores/insight.py <bruto.json> [máx.]
     python -I scripts/pe_coletores/insight.py --cartoes <bruto.json> <cartoes.json> <compacto.txt>
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

BASE = "https://www.insightpartners.com"
LISTA = BASE + "/wp-json/insight/v1/get-companies?page={n}&search=&sort=az"
TEXTO = "() => (document.querySelector('main') || document.body).innerText"


def cartoes(bruto: str, saida: str, compacto: str) -> int:
    d = json.load(open(bruto, encoding="utf-8"))
    res, linhas = [], []
    for x in d:
        t = x.get("texto", "")
        k = t.rfind("Go to home page")
        t = t[k + 15:] if k >= 0 else t
        fim = t.find("Investment Team")
        desc = re.sub(r"\s+", " ", t[:fim if fim >= 0 else 1200]).strip()
        ls = [l.strip() for l in t.split("\n") if l.strip()]
        campo = lambda r: next((ls[i + 1] for i, l in enumerate(ls[:-1]) if l.lower() == r), "")  # noqa: E731
        ini, st, setor = campo("initial investment"), campo("status").lower(), campo("sectors")
        ano = re.search(r"\b(19|20)\d\d\b", ini)
        status = "Ativo no portfólio" if st.startswith("current") else "Exited" if st.startswith(("prior", "past", "former")) else ""
        pais = (x.get("location") or "").split(",")[-1].strip()
        pais = {"U.S.": "United States", "U.K.": "United Kingdom", "No Data Available": ""}.get(pais, pais)
        res.append({"nome": x["nome"], "txt": " | ".join(v for v in (ano.group(0) if ano else "", pais) if v),
                    "site": x.get("site", ""), "status": status, "desc": desc[:900], "fonte": x["url"],
                    "setor_site": setor, "sede": x.get("location", "")})
        linhas.append(f"{len(res) - 1} {x['nome']} [{setor} / {status}] :: {desc[:260]}")
    json.dump(res, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    open(compacto, "w", encoding="utf-8").write("\n".join(linhas))
    print(f"{len(res)} cartões; sem descrição: {sum(1 for r in res if not r['desc'])}; "
          f"atuais {sum(1 for r in res if r['status'].startswith('Ativo'))}, saídas {sum(1 for r in res if r['status'] == 'Exited')}")
    return 0


def main() -> int:
    if sys.argv[1] == "--cartoes":
        return cartoes(*sys.argv[2:5])
    from playwright.sync_api import sync_playwright
    res = []
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page(viewport={"width": 1440, "height": 1000})
        pg.goto(BASE + "/portfolio/", wait_until="domcontentloaded", timeout=60000)
        lista, vistos = [], set()
        for n in range(1, 200):
            d = pg.request.get(LISTA.format(n=n)).json()
            d = json.loads(d) if isinstance(d, str) else d
            novos = [r for r in d.get("rows", []) if r.get("slug") and r["slug"] not in vistos]
            if not novos:
                break
            for r in novos:
                vistos.add(r["slug"])
                lista.append(r)
        lista = lista[:int(sys.argv[2])] if len(sys.argv) > 2 else lista
        print(f"{len(lista)} empresas na lista", flush=True)
        for i, r in enumerate(lista):
            url = f"{BASE}/portfolio/{r['slug']}/"
            try:
                pg.goto(url, wait_until="domcontentloaded", timeout=45000)
                pg.wait_for_timeout(1200)
                txt = pg.evaluate(TEXTO)
                site = pg.evaluate("""() => { const a = [...document.querySelectorAll('a.link[href^="http"]')].map(a => a.href)
                  .find(u => !/insightpartners|go-scale|linkedin|twitter|x\\.com|facebook|instagram|youtube|google|cookielaw|onetrust/i.test(u));
                  return a || ''; }""")
            except Exception as e:  # noqa: BLE001
                txt, site = f"ERRO {str(e)[:150]}", ""
            res.append({"nome": r.get("name", ""), "location": r.get("location", ""), "url": url, "site": site,
                        "texto": txt[-3500:]})
            if i % 50 == 0:
                print(f"{i + 1}/{len(lista)} {url}", flush=True)
        nav.close()
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {sys.argv[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
