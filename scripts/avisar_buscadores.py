"""Avisa o Bing (buscador do Edge) e os outros buscadores do IndexNow de todas as páginas do sitemap.

Rodar depois de publicar o site (scripts/publicar_site.py + wrangler deploy). A chave é o arquivo
<chave>.txt na raiz do site (o IndexNow confere esse arquivo antes de aceitar o aviso)."""
import json
import re
import sys
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parents[2] / "MergeDesk Site"
HOST = "mergedesk.com.br"


def main() -> int:
    keys = [p for p in SITE.glob("*.txt") if re.fullmatch(r"[0-9a-f]{32}", p.stem)]
    if not keys:
        print("chave do IndexNow não encontrada na raiz do site"); return 1
    key = keys[0].stem
    urls = re.findall(r"<loc>([^<]+)</loc>", (SITE / "sitemap.xml").read_text(encoding="utf-8"))
    body = json.dumps({"host": HOST, "key": key, "keyLocation": f"https://{HOST}/{key}.txt",
                       "urlList": urls}).encode()
    req = urllib.request.Request("https://www.bing.com/indexnow", data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"IndexNow: {r.status} · {len(urls)} páginas avisadas")
    except urllib.error.HTTPError as e:
        print(f"IndexNow: erro {e.code} {e.read()[:200]!r}"); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
