# -*- coding: utf-8 -*-
"""Gera o ícone do site (favicon) do MergeDesk: o M de fita dobrada (logo "Dobra", marketing/logo/) sobre fundo escuro,
para o Google (que recorta em círculo), abas do navegador, iPhone/Android e o manifest.
Até 15/11/2026 o ícone era o radar dourado (cópia em scratchpad/make_favicon_radar.py da sessão daquela data).
Saída em MergeDesk Site/: favicon.ico (raiz) e assets/favicon.svg, favicon-48/96/192.png,
apple-touch-icon.png (180), icon-192.png, icon-512.png.
Uso:  python scripts/make_favicon.py"""
from pathlib import Path
from PIL import Image, ImageDraw

SITE = Path(__file__).resolve().parents[2] / "MergeDesk Site"
A = SITE / "assets"
BG1, BG2 = (24, 29, 42), (9, 11, 16)          # gradiente radial escuro (centro -> borda)

# o M no espaço 400x400 da logo original (mesma ordem de desenho do SVG): pernas por cima das diagonais
M_PARTES = [
    ("poly", [(70, 80), (130, 80), (230, 270), (170, 270)], "#AEB4BD"),
    ("poly", [(330, 80), (270, 80), (170, 270), (230, 270)], "#A97C42"),
    ("poly", [(200, 213), (230, 270), (170, 270)], "#F6DFAE"),
    ("poly", [(70, 80), (130, 80), (130, 320), (70, 320)], "#F2EFEA"),
    ("poly", [(270, 80), (330, 80), (330, 320), (270, 320)], "#D6B27C"),
]
M_SVG = ('<polygon points="70,80 130,80 230,270 170,270" fill="#AEB4BD"/>'
         '<polygon points="330,80 270,80 170,270 230,270" fill="#A97C42"/>'
         '<polygon points="200,213 230,270 170,270" fill="#F6DFAE"/>'
         '<rect x="70" y="80" width="60" height="240" fill="#F2EFEA"/>'
         '<rect x="270" y="80" width="60" height="240" fill="#D6B27C"/>')

# favicon.svg: M com 76% da largura, centrado (o M ocupa 260x240 em torno de 200,200); grande para ler na aba de 16 px
SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<defs><radialGradient id="g" cx="50%" cy="45%" r="65%"><stop offset="0" stop-color="#181D2A"/><stop offset="1" stop-color="#090B10"/></radialGradient></defs>
<rect width="64" height="64" fill="url(#g)"/>
<g transform="translate(32 32) scale(0.187) translate(-200 -200)">{M_SVG}</g>
</svg>
"""


def _hex(c: str):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def render(px: int, largura: float = 0.76) -> Image.Image:
    """Desenha em 4x e reduz (bordas suaves). largura = fração do quadrado ocupada pelo M (menor nos ícones com máscara)."""
    S = px * 4
    img = Image.new("RGB", (S, S), BG2)
    d = ImageDraw.Draw(img)
    cx, cy = S / 2, S * 0.45
    R = S * 0.65
    for i in range(int(R), 0, -2):                      # gradiente radial
        t = i / R
        col = tuple(int(BG1[k] + (BG2[k] - BG1[k]) * t) for k in range(3))
        d.ellipse([cx - i, cy - i, cx + i, cy + i], fill=col)
    k = S * largura / 260                                # 260 = largura do M no desenho original
    for _tipo, pts, cor in M_PARTES:
        d.polygon([(S / 2 + (x - 200) * k, S / 2 + (y - 200) * k) for x, y in pts], fill=_hex(cor))
    return img.resize((px, px), Image.LANCZOS)


if __name__ == "__main__":
    (A / "favicon.svg").write_text(SVG, encoding="utf-8")
    for px in (48, 96, 192):
        render(px).save(A / f"favicon-{px}.png", optimize=True)
    render(180, 0.6).save(A / "apple-touch-icon.png", optimize=True)
    render(192, 0.52).save(A / "icon-192.png", optimize=True)    # Android recorta: M um pouco menor
    render(512, 0.52).save(A / "icon-512.png", optimize=True)
    render(96).save(A / "favicon.png", optimize=True)            # nome antigo (páginas que ainda apontam p/ ele)
    big = render(256)
    big.save(SITE / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("ok: ícones gerados em", A)
