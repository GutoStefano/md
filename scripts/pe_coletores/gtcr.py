# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da GTCR.

O site (Vue) mostra os dados de uma empresa por vez:
- portfólio atual: 4 páginas de setor (/investments/<setor>/); cada empresa é um botão em nav.company-list e, ao clicar,
  o painel mostra nome, descrição, "Location: ...", "Initial Investment: Mês AAAA" e "Visit website";
- saídas: /investments/past-investments/, uma lista de nomes; só os que têm "+" abrem um texto ao clicar.
Para cada clique guarda as linhas novas do texto da página (o que o clique fez aparecer). Nomes de saídas sem "+"
(sem nenhuma informação no site) não entram.

Uso: py3127 -I scripts/pe_coletores/gtcr.py <bruto.json>
     python -I scripts/pe_coletores/gtcr.py --cartoes <bruto.json> <cartoes.json> <compacto.txt>
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

BASE = "https://www.gtcr.com/investments/"
SETORES = ["financial-services-technology", "healthcare", "technology-media-telecommunications",
           "business-and-consumer-services"]
TEXTO = "() => (document.querySelector('main') || document.body).innerText"
SITE = """() => { const a = [...document.querySelectorAll('a[href^="http"]')].find(a => /visit website/i.test(a.innerText));
  return a ? a.href : ''; }"""


def novas(antes: str, depois: str) -> list[str]:
    base = set(l.strip() for l in antes.split("\n"))
    return [l.strip() for l in depois.split("\n") if l.strip() and l.strip() not in base]


def cartoes(bruto: str, saida: str, compacto: str) -> int:
    """Converte o bruto em cartões do montar_cartoes.py + texto curto para a tradução."""
    import re
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from detalhes_para_cartoes import pais_da_sede
    d = json.load(open(bruto, encoding="utf-8"))
    res, linhas = [], []
    for x in d:
        t = x["texto"]
        if x["situacao"] == "atual":
            k = t.find("Portfolio Companies\nLeadership Case Studies\n")
            t = t[k + 44:] if k >= 0 else t
        ls = [l.strip() for l in t.split("\n") if l.strip()]
        campo = lambda r: next((l.split(":", 1)[1].strip() for l in ls if l.lower().startswith(r)), "")  # noqa: E731
        sede, ini = campo("location"), campo("initial investment")
        if x["situacao"] == "atual":      # nome, descrição..., Location, Initial Investment, Visit website, bio do CEO
            j = next((i for i, l in enumerate(ls) if l.lower().startswith("location:")), len(ls))
            desc = " ".join(ls[1:j])
            status = "Ativo no portfólio"
        else:                              # nome, Location, Initial/Exit Investment, IPO, descrição
            desc = " ".join(l for l in ls[1:] if not re.match(r"^(location|initial investment|exit investment|ipo):", l, re.I))
            status = "Exited (IPO)" if campo("ipo") else "Exited"
        ano = re.search(r"\b(19|20)\d\d\b", ini)
        pais = pais_da_sede(sede) if sede else ""
        res.append({"nome": x["nome"], "txt": " | ".join(v for v in (ano.group(0) if ano else "", pais) if v),
                    "site": x.get("site", ""), "status": status, "desc": desc[:900], "sede": sede,
                    "fonte": BASE + (x["setor_site"] + "/" if x["setor_site"] else "past-investments/")})
        linhas.append(f"{len(res) - 1} {x['nome']} [{sede} / {x['setor_site']} / {status}] :: {desc[:300]}")
    json.dump(res, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    open(compacto, "w", encoding="utf-8").write("\n".join(linhas))
    print(f"{len(res)} cartões; sem descrição: {sum(1 for r in res if not r['desc'])}")
    return 0


def main() -> int:
    if sys.argv[1] == "--cartoes":
        return cartoes(*sys.argv[2:5])
    from playwright.sync_api import sync_playwright
    res = []
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page(viewport={"width": 1440, "height": 1000})
        for setor in SETORES:
            pg.goto(BASE + setor + "/", wait_until="networkidle", timeout=60000)
            pg.wait_for_timeout(1500)
            botoes = pg.query_selector_all("nav.company-list button")
            print(f"{setor}: {len(botoes)} empresas", flush=True)
            for b in botoes:
                nome = (b.inner_text() or "").strip()
                try:
                    b.click()
                    pg.wait_for_timeout(700)
                    txt = pg.evaluate(TEXTO)
                except Exception as e:  # noqa: BLE001
                    txt = f"ERRO {e}"
                ini = txt.find("Leadership Case Studies\n")
                fim = txt.find("Please click here")
                res.append({"nome": nome, "situacao": "atual", "setor_site": setor, "site": pg.evaluate(SITE),
                            "texto": txt[ini + 24:fim if fim > 0 else None][:2500] if ini >= 0 else txt[:2500]})
        pg.goto(BASE + "past-investments/", wait_until="networkidle", timeout=60000)
        pg.wait_for_timeout(1500)
        botoes = pg.query_selector_all("li > button")
        print(f"saídas com texto: {len(botoes)}", flush=True)
        for b in botoes:
            nome = (b.inner_text() or "").replace("+", "").replace("\xa0", " ").strip()
            try:
                antes = pg.evaluate(TEXTO)
                b.click()
                pg.wait_for_timeout(600)
                linhas = novas(antes, pg.evaluate(TEXTO))
                site = pg.evaluate(SITE)
                b.click()            # fecha de novo
                pg.wait_for_timeout(300)
            except Exception as e:  # noqa: BLE001
                linhas, site = [f"ERRO {e}"], ""
            res.append({"nome": nome, "situacao": "saida", "setor_site": "", "site": site, "texto": "\n".join(linhas)[:2500]})
        nav.close()
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {sys.argv[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
