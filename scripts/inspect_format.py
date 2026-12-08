"""Dump run-level formatting for key shapes to learn the template styling."""
from pptx import Presentation
from pptx.util import Pt

TEMPLATE = "assets/Scorecard_Template.pptx"


def color_str(c):
    try:
        if c.type is None:
            return "none"
        if str(c.type) == "MSO_THEME_COLOR.NOT_THEME_COLOR" or c.type == 1:
            return f"rgb#{c.rgb}"
        return f"theme:{c.theme_color} bright={c.brightness}"
    except Exception as e:
        return f"err:{e}"


def dump_shape(prs, sidx, shape_id):
    slide = prs.slides[sidx]
    shp = next((s for s in slide.shapes if s.shape_id == shape_id), None)
    if shp is None:
        print(f"slide{sidx+1} id{shape_id}: NOT FOUND")
        return
    print(f"\n-- slide{sidx+1} id{shape_id} name={shp.name!r} --")
    tf = shp.text_frame
    for pi, p in enumerate(tf.paragraphs):
        print(f"  para[{pi}] align={p.alignment} level={p.level} text={p.text!r}")
        for ri, r in enumerate(p.runs):
            f = r.font
            sz = f.size.pt if f.size else None
            print(f"     run[{ri}] {r.text!r:<30} font={f.name} size={sz} "
                  f"bold={f.bold} italic={f.italic} color={color_str(f.color)}")


if __name__ == "__main__":
    prs = Presentation(TEMPLATE)
    # slide1: title(3), Company label(7), Company val(8), criterion label(125),
    #         PASS box(216), FURTHER(217), notes(2)
    dump_shape(prs, 0, 3)
    dump_shape(prs, 0, 7)
    dump_shape(prs, 0, 8)
    dump_shape(prs, 0, 125)
    dump_shape(prs, 0, 216)
    dump_shape(prs, 0, 217)
    dump_shape(prs, 0, 2)
    # slide2 title + section header + body
    dump_shape(prs, 1, 2)
    dump_shape(prs, 1, 4)
    dump_shape(prs, 1, 6)
    # slide3 title + question
    dump_shape(prs, 2, 2)
    dump_shape(prs, 2, 6)
    # slide5 title + question
    dump_shape(prs, 4, 3)
    dump_shape(prs, 4, 6)
    # slide9 topics textbox
    dump_shape(prs, 8, 3)
