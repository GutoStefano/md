# -*- coding: utf-8 -*-
"""Gera as imagens do instalador (Inno Setup) nas cores do site do MergeDesk.
Saída: installer/art/  (lateral grande, logo pequeno e fundo das páginas, em vários tamanhos de DPI).
Uso:  python scripts/make_installer_art.py"""
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "installer" / "art"
ICON = ROOT.parent / "MergeDesk Site" / "assets" / "icon-512.png"
FONTS = Path("C:/Windows/Fonts")
INK, INK2 = (11, 13, 18), (20, 24, 36)
GOLD = (214, 178, 124)
FG = (242, 239, 234)


def font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


def gradient(w, h, top, bottom):
    g = Image.new("RGB", (w, h), top)
    d = ImageDraw.Draw(g)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return g


def radar(size, cx, cy, r, alpha):
    """Anéis e cruz de radar em dourado translúcido, com um feixe suave."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    lw = max(1, int(r * 0.012))
    for k in (1.0, 0.72, 0.44, 0.18):
        rr = r * k
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=GOLD + (alpha,), width=lw)
    d.line([(cx - r, cy), (cx + r, cy)], fill=GOLD + (int(alpha * .7),), width=lw)
    d.line([(cx, cy - r), (cx, cy + r)], fill=GOLD + (int(alpha * .7),), width=lw)
    beam = Image.new("RGBA", size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(beam)
    bd.pieslice([cx - r, cy - r, cx + r, cy + r], -75, -30, fill=GOLD + (int(alpha * 1.1),))
    beam = beam.filter(ImageFilter.GaussianBlur(r * 0.06))
    layer = Image.alpha_composite(beam, layer)
    ang = math.radians(-30)
    px, py = cx + r * 0.72 * math.cos(ang), cy + r * 0.72 * math.sin(ang)
    dot = r * 0.035
    d = ImageDraw.Draw(layer)
    d.ellipse([px - dot, py - dot, px + dot, py + dot], fill=GOLD + (min(255, alpha * 3),))
    return layer


def app_icon(px):
    """Ícone do app (quadrado arredondado) com cantos transparentes."""
    im = Image.open(ICON).convert("RGBA")
    box = (42, 42, 470, 470)
    im = im.crop(box).resize((px, px), Image.LANCZOS)
    mask = Image.new("L", (px * 4, px * 4), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, px * 4 - 1, px * 4 - 1], radius=int(px * 4 * 0.2), fill=255)
    im.putalpha(mask.resize((px, px), Image.LANCZOS))
    return im


def big(scale):
    """Imagem lateral das páginas de boas-vindas e de conclusão (base 164x314)."""
    W, H = 164 * 4, 314 * 4
    img = gradient(W, H, INK2, INK).convert("RGBA")
    img = Image.alpha_composite(img, radar((W, H), W * 0.5, H * 0.82, W * 0.64, 34))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([W * .1, H * .08, W * .9, H * .42], fill=GOLD + (38,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(W * .12)))
    ic = app_icon(int(W * 0.42))
    img.alpha_composite(ic, (int((W - ic.width) / 2), int(H * 0.13)))
    d = ImageDraw.Draw(img)
    f1, f2 = font("segoeuil.ttf", int(W * 0.125)), font("segoeuisl.ttf", int(W * 0.035))
    t = "MergeDesk"
    w = d.textlength(t, font=f1)
    d.text(((W - w) / 2, H * 0.40), t, font=f1, fill=FG)
    t2 = "F I N A N C I A L   M A R K E T   I N T E L L I G E N C E"
    w2 = d.textlength(t2, font=f2)
    d.text(((W - w2) / 2, H * 0.40 + W * 0.18), t2, font=f2, fill=GOLD)
    y = H * 0.40 + W * 0.27
    d.line([(W * .38, y), (W * .62, y)], fill=GOLD + (170,), width=max(2, W // 260))
    w_, h_ = int(164 * scale), int(314 * scale)
    return img.convert("RGB").resize((w_, h_), Image.LANCZOS)


def small(scale):
    """Logo do canto superior direito das páginas internas (base 55x55)."""
    s = int(round(55 * scale))
    return app_icon(s * 4).resize((s, s), Image.LANCZOS)


def back(w, h):
    """Fundo das páginas internas: escuro, com o radar dourado bem sutil no canto."""
    W, H = w * 2, h * 2
    img = gradient(W, H, INK2, INK).convert("RGBA")
    img = Image.alpha_composite(img, radar((W, H), W * 0.98, H * 1.02, W * 0.48, 26))
    return img.convert("RGB").resize((w, h), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for f in OUT.glob("*.png"):
        f.unlink()
    for pct in (100, 125, 150, 175, 200, 225, 250):
        sc = pct / 100
        big(sc).save(OUT / f"lateral_{pct}.png", optimize=True)
        small(sc).save(OUT / f"logo_{pct}.png", optimize=True)
    for w, h in ((596, 432), (894, 648), (1192, 864), (1630, 1180)):
        back(w, h).save(OUT / f"fundo_{w}.png", optimize=True)
    print("ok:", len(list(OUT.glob("*.png"))), "imagens em", OUT)
