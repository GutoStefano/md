"""Generate the MergeDesk app icon (radar mark, slate light palette).

Matches the in-app header logo: a light card with thin slate radar rings,
a crosshair, a soft sweep wedge and a blip dot. Monochrome slate — not tied
to any company brand.

Outputs:
  assets/batis_icon.ico   (multi-size, for the exe + shortcut)
  static/favicon.png      (window/tab icon)
  assets/batis_icon.png   (512px preview)
"""
import math
import os
from PIL import Image, ImageDraw, ImageFilter

S = 1024
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- slate light palette (mesma do app) ---
INK   = (46, 58, 68)     # #2E3A44
INK2  = (76, 95, 107)    # #4C5F6B
MUTED = (126, 147, 156)  # #7E939C
SOFT  = (176, 194, 198)  # #B0C2C6
LINE  = (221, 228, 225)  # #DDE4E1
CREAM = (246, 244, 238)  # #F6F4EE
CARD  = (253, 252, 249)  # #FDFCF9


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def vgrad(size, top, bottom):
    """Vertical gradient image."""
    w, h = size
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        c = lerp(top, bottom, y / max(h - 1, 1))
        for x in range(w):
            px[x, y] = c
    return img


def pt(cx, cy, r, deg):
    a = math.radians(deg)
    return (cx + r * math.cos(a), cy + r * math.sin(a))


def build():
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # --- rounded-square background: cream -> soft line, faint radial lift ---
    bg = vgrad((S, S), CARD, LINE).convert("RGBA")
    glow = Image.new("L", (S, S), 0)
    ImageDraw.Draw(glow).ellipse([S*0.10, S*0.04, S*0.90, S*0.74], fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(S*0.11))
    lift = Image.new("RGBA", (S, S), CREAM + (255,))
    bg = Image.composite(lift, bg, glow)

    radius = int(S * 0.225)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S-1, S-1], radius=radius, fill=255)
    canvas.paste(bg, (0, 0), mask)
    # thin inner border
    ImageDraw.Draw(canvas).rounded_rectangle(
        [7, 7, S-8, S-8], radius=radius-5, outline=SOFT + (150,), width=3)

    cx, cy = S/2, S*0.505
    R = S * 0.335
    d = ImageDraw.Draw(canvas)

    # --- radar sweep wedge (fan of fading slate wedges behind the strokes) ---
    lead = -32.0            # leading edge points to upper-right (toward the blip)
    span = 62.0
    steps = 26
    sweep = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sweep)
    circ = Image.new("L", (S, S), 0)
    ImageDraw.Draw(circ).ellipse([cx-R, cy-R, cx+R, cy+R], fill=255)
    for i in range(steps):
        a1 = lead - (i)     * (span / steps)
        a0 = lead - (i + 1) * (span / steps)
        alpha = int(120 * (1 - i / steps))
        if alpha <= 0:
            continue
        sd.pieslice([cx-R, cy-R, cx+R, cy+R], a0, a1, fill=INK2 + (alpha,))
    sweep.putalpha(Image.composite(sweep.getchannel("A"),
                                   Image.new("L", (S, S), 0), circ))
    canvas = Image.alpha_composite(canvas, sweep)
    d = ImageDraw.Draw(canvas)

    # bright leading edge of the sweep
    d.line([(cx, cy), pt(cx, cy, R, lead)], fill=INK2 + (235,), width=int(S*0.016))

    # --- concentric rings ---
    for k, col, w in ((1.0, INK, int(S*0.024)),
                      (0.66, INK2, int(S*0.014)),
                      (0.34, MUTED, int(S*0.012))):
        rr = R * k
        d.ellipse([cx-rr, cy-rr, cx+rr, cy+rr], outline=col + (255,), width=w)

    # --- crosshair ---
    d.line([(cx-R, cy), (cx+R, cy)], fill=MUTED + (210,), width=int(S*0.010))
    d.line([(cx, cy-R), (cx, cy+R)], fill=MUTED + (210,), width=int(S*0.010))

    # center hub
    hub = int(S*0.016)
    d.ellipse([cx-hub, cy-hub, cx+hub, cy+hub], fill=INK + (255,))

    # --- blip: soft halo + solid dot near the leading edge ---
    bx, by = pt(cx, cy, R*0.62, lead)
    halo = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hr = int(S*0.055)
    hd.ellipse([bx-hr, by-hr, bx+hr, by+hr], fill=INK2 + (150,))
    halo = halo.filter(ImageFilter.GaussianBlur(S*0.020))
    canvas = Image.alpha_composite(canvas, halo)
    d = ImageDraw.Draw(canvas)
    br = int(S*0.028)
    d.ellipse([bx-br, by-br, bx+br, by+br], fill=INK + (255,))
    d.ellipse([bx-br, by-br, bx+br, by+br], outline=CARD + (255,), width=int(S*0.006))

    os.makedirs(os.path.join(ROOT, "assets"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "static"), exist_ok=True)
    ico_path = os.path.join(ROOT, "assets", "batis_icon.ico")
    canvas.save(ico_path, format="ICO",
                sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    canvas.resize((256, 256), Image.LANCZOS).save(
        os.path.join(ROOT, "static", "favicon.png"))
    canvas.resize((512, 512), Image.LANCZOS).save(
        os.path.join(ROOT, "assets", "batis_icon.png"))
    print("icon written:", ico_path)


if __name__ == "__main__":
    build()
