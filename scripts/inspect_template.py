"""Dump every shape of the template so we can build a stable fill map.

Run:  python scripts/inspect_template.py [slide_index]
"""
import sys
from pptx import Presentation
from pptx.util import Emu

TEMPLATE = "assets/Scorecard_Template.pptx"


def emu_to_in(v):
    try:
        return round(Emu(v).inches, 2)
    except Exception:
        return None


def shape_text(shp):
    if not shp.has_text_frame:
        return ""
    return " | ".join(p.text for p in shp.text_frame.paragraphs if p.text)


def dump_slide(prs, idx):
    slide = prs.slides[idx]
    print(f"\n===== SLIDE {idx+1} (index {idx}) =====")
    for shp in slide.shapes:
        l, t, w, h = (emu_to_in(shp.left), emu_to_in(shp.top),
                      emu_to_in(shp.width), emu_to_in(shp.height))
        txt = shape_text(shp)
        txt = (txt[:70] + "…") if len(txt) > 70 else txt
        ph = ""
        try:
            if shp.is_placeholder:
                ph = f" PH[{shp.placeholder_format.type},idx={shp.placeholder_format.idx}]"
        except Exception:
            pass
        print(f"  id={shp.shape_id:<4} name={shp.name!r:<40} "
              f"x={l} y={t} w={w} h={h}{ph}  txt={txt!r}")


if __name__ == "__main__":
    prs = Presentation(TEMPLATE)
    print(f"Slides: {len(prs.slides)}  "
          f"size={emu_to_in(prs.slide_width)}x{emu_to_in(prs.slide_height)} in")
    if len(sys.argv) > 1:
        dump_slide(prs, int(sys.argv[1]))
    else:
        for i in range(len(prs.slides)):
            dump_slide(prs, i)
