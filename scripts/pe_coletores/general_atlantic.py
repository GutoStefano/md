"""General Atlantic: lê todas as páginas (?pg=N) do portfólio atual e do passado, cartão por cartão (logo, descrição, setor, região, ano, site)."""
import sys, os, re, json
sys.path.insert(0, os.path.join(os.environ["LOCALAPPDATA"], "BatisAnalyser", "_toolchain", "pwlibs"))
from playwright.sync_api import sync_playwright
JS = r"""() => {
  const out = [], vistos = new Set();
  for (const img of document.querySelectorAll('main img, img')) {
    let e = img.parentElement, row = null;
    for (let i = 0; i < 7 && e; i++) { const t = (e.innerText || ''); if (/\b(19|20)\d\d\b/.test(t) && t.length < 900) row = e; if (t.length >= 900) break; e = e.parentElement; }
    if (!row || vistos.has(row)) continue; vistos.add(row);
    const a = [...row.querySelectorAll('a[href]')].map(x => x.href).filter(h => !h.includes('generalatlantic.com'))[0] || '';
    let src = ''; try { src = decodeURIComponent(new URL(img.currentSrc || img.src, location.href).pathname.split('/').pop()); } catch (e) {}
    out.push({ alt: (img.alt || '').trim(), img: src, site: a, txt: (row.innerText || '').trim().replace(/\s*\n\s*/g, ' | ') });
  }
  return out;
}"""
res = {}
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    pg = b.new_page(viewport={"width": 1440, "height": 1000})
    for status, q in (("Exited", "status=Past&"), ("Ativo no portfólio", "status=Current&"), ("", "")):
        ult = None
        for n in range(1, 60):
            pg.goto(f"https://www.generalatlantic.com/investments/?{q}pg={n}", wait_until="domcontentloaded", timeout=45000)
            pg.wait_for_timeout(2200)
            cards = pg.evaluate(JS)
            chave = json.dumps(cards[:3])
            if not cards or chave == ult: break
            ult = chave
            novos = 0
            for c in cards:
                k = c["site"] or c["txt"][:80]
                if k not in res: res[k] = {**c, "status": status}; novos += 1
            print(status, n, len(cards), novos, flush=True)
    b.close()
json.dump(list(res.values()), open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
print("total", len(res))
