# -*- coding: utf-8 -*-
"""Monta a pasta pública do site (sem arquivos internos) em MergeDesk Site/_publicar,
pronta para `wrangler pages deploy`. Não apaga nada da pasta original."""
import hashlib
import re
import shutil
from pathlib import Path

SITE = Path(r"C:\Users\gutos\OneDrive\Desktop\MergeDesk Site")
OUT = SITE / "_publicar"
IGNORAR = {"_publicar", "LEIA-ME.txt", "montagens.html"}

if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir()
for item in SITE.iterdir():
    if item.is_file() and item.name.startswith("image-") and item.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        print("ignorado (imagem solta na raiz, não faz parte do site):", item.name)
        continue
    if item.name in IGNORAR or item.name.startswith("_teste") or item.name.startswith("_assinar") or item.name.startswith("_obrigado"):
        continue
    if item.is_dir():
        # assets/video: os vídeos saíram do site (out/2026, o tour clicável os substituiu); ficam na pasta, mas não sobem
        shutil.copytree(item, OUT / item.name, ignore=shutil.ignore_patterns("_offer_test.js", "*.tmp", "video"))
    else:
        shutil.copy2(item, OUT / item.name)

# Versão nas imagens e vídeos (?v=<hash>): o _headers manda o navegador guardar assets/img e assets/video por 1 ano
# (immutable), então um arquivo trocado com o MESMO nome nunca aparecia para quem já visitou o site. Com o hash do
# conteúdo no endereço, cada arquivo novo vira um endereço novo. Só mexe na cópia publicada.
def _h(p):
    return hashlib.sha1(p.read_bytes()).hexdigest()[:10]


MIDIA = [f for d in ("img", "video") for f in (OUT / "assets" / d).rglob("*") if f.is_file()]
GERAL = hashlib.sha1("".join(sorted(_h(f) for f in MIDIA)).encode()).hexdigest()[:10]   # p/ caminhos montados no JS
RX = re.compile(r"assets/(img|video)/([A-Za-z0-9_./-]+?\.(?:webp|png|jpe?g|svg|gif|webm|mp4|ico))(?![?\w])")
for pg in list(OUT.rglob("*.html")) + list((OUT / "assets" / "js").rglob("*.js")):
    s0 = s = pg.read_text(encoding="utf-8")

    def _v(m):
        f = OUT / "assets" / m.group(1) / m.group(2)
        return m.group(0) + ("?v=" + _h(f) if f.is_file() else "")
    s = RX.sub(_v, s)
    for a in ('".webp"', "'.webp\"", '.webm" type', '.mp4" type'):           # src = "assets/img/" + nome + ".webp"
        ext = a.strip("\"'").split('"')[0]
        s = s.replace(a, a.replace(ext, ext + "?v=" + GERAL, 1))
    if s != s0:
        pg.write_text(s, encoding="utf-8")
print("versão das imagens/vídeos:", GERAL)
total = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
grandes = [f for f in OUT.rglob("*") if f.is_file() and f.stat().st_size > 25 * 1024 * 1024]
print(f"ok: {sum(1 for _ in OUT.rglob('*') if _.is_file())} arquivos, {total/1e6:.1f} MB em {OUT}")
if grandes:
    print("ATENÇÃO: arquivos acima de 25 MB (limite do Cloudflare Pages):", grandes)
