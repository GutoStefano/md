# -*- coding: utf-8 -*-
"""Coletor (sem IA) do portfólio da L Catterton.

A página https://www.lcatterton.com/Investments.html lista os logos (atuais e históricos) com classes que dizem a
plataforma, a situação e o setor; cada logo abre Investments-<nome>.html, que traz a descrição, o ano do investimento,
a situação, a estratégia e o site.

Uso: py3127 -I scripts/pe_coletores/l_catterton.py <saida.json>
     python -I scripts/pe_coletores/l_catterton.py --cartoes <coleta.json> <cartoes.json>   (formato do montar_cartoes.py)
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.environ.get("LOCALAPPDATA", ""), "BatisAnalyser", "_toolchain", "pwlibs"))

BASE = "https://www.lcatterton.com/"
LOGOS = r"""() => [...document.querySelectorAll('a[href*="M:nag_major/"]')].map(a => ({
  slug: a.getAttribute('href').split('/').pop(), classes: (a.className || '').toString(),
  img: (a.querySelector('img') || {}).getAttribute ? a.querySelector('img').getAttribute('src') : ''
})).filter(x => x.slug && x.slug !== 'List_of_Catterton_Transactions')"""
DETALHE = r"""() => {
  const q = s => { const e = document.querySelector(s); return e ? e.innerText.trim() : ''; };
  const dir = q('.popup-brand-right');
  const campos = {}; const ls = dir.split('\n').map(x => x.trim()).filter(Boolean);
  for (let i = 0; i + 1 < ls.length; i += 2) campos[ls[i]] = ls[i + 1];
  const t = document.querySelector('.popup-brands-content .title, .title');
  return { nome: (t ? t.textContent.trim() : '') || (document.title || '').trim(), resumo: q('.popup-brand-left'),
           texto: q('.popup-brand-center'), campos };
}"""


ESTRATEGIA = {"flagship buyout": "buyout", "growth": "growth equity", "middle market": "buyout", "real estate": "real estate",
              "asia": "Asia", "europe": "Europe", "latin america": "Latin America"}


def cartoes(entrada: str, saida: str) -> int:
    """Converte a coleta no formato de cartões do montar_cartoes.py (ano | estratégia | região | operação)."""
    d = json.load(open(entrada, encoding="utf-8"))
    res = []
    for x in d:
        c = x.get("campos", {})
        partes = [c.get("Year of Investment", "")]
        for e in c.get("Strategy", "").split(","):
            v = ESTRATEGIA.get(e.strip().lower())
            if v:
                partes.append(v)
        st = c.get("Investment Status", "").strip().lower()
        status = ("Ativo no portfólio" if st.startswith("current") else "Exited (IPO)" if st.startswith("ipo")
                  else "Exited" if st else "")
        site = (c.get("Website") or c.get("Websites") or "").split()[0] if (c.get("Website") or c.get("Websites")) else ""
        if site and not site.startswith("http"):
            site = "https://" + site
        res.append({"nome": x.get("nome") or x["slug"], "txt": " | ".join(p for p in partes if p), "site": site,
                    "status": status, "fonte": x["fonte"]})
    json.dump(res, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"{len(res)} cartões -> {saida}")
    return 0


def main() -> int:
    if sys.argv[1] == "--cartoes":
        return cartoes(sys.argv[2], sys.argv[3])
    from playwright.sync_api import sync_playwright
    saida = sys.argv[1]
    res = []
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pg = nav.new_page(viewport={"width": 1440, "height": 1000})
        pg.goto(BASE + "Investments.html#!/current", wait_until="networkidle", timeout=60000)
        pg.wait_for_timeout(2000)
        logos = pg.evaluate(LOGOS)
        vistos = {}
        for lg in logos:                      # o mesmo logo pode aparecer mais de uma vez; junta as classes
            v = vistos.setdefault(lg["slug"], lg)
            if v is not lg:
                v["classes"] = " ".join(dict.fromkeys((v["classes"] + " " + lg["classes"]).split()))
        print(f"{len(vistos)} investidas na lista", flush=True)
        det = nav.new_page()
        for i, (slug, lg) in enumerate(vistos.items()):
            try:
                r = pg.request.get(BASE + f"Investments-{slug}.html", timeout=30000)
                html = r.text() if r.ok else ""
                det.set_content(html or "<html></html>", wait_until="domcontentloaded")
                d = det.evaluate(DETALHE)
            except Exception as e:  # noqa: BLE001
                d = {"erro": str(e)[:200]}
            d.update(slug=slug, classes=lg["classes"], img=lg["img"], fonte=BASE + f"Investments.html#!/current/M:nag_major/{slug}")
            res.append(d)
            if i % 25 == 0:
                print(f"{i + 1}/{len(vistos)} {slug}", flush=True)
            pg.wait_for_timeout(250)
        nav.close()
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=0)
    print(f"total {len(res)} -> {saida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
