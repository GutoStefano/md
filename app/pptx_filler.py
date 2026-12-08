"""Deterministically fill Scorecard_Template.pptx from a structured analysis dict.

The analysis dict is produced by app.analyze (Claude). This module never calls an
LLM - it only maps fields into the template while preserving its fonts, colors and
layout. See app/template_map.py for the template structure.
"""
from __future__ import annotations

import copy
import re

from lxml import etree

from pptx import Presentation
from pptx.util import Pt, Inches, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn

from .template_map import (
    BODY_FONT, BODY_COLOR, HEADER_COLOR, GREY_FILL, BODY_SIZE_PT, FIELD_SIZE_PT,
    CHECK_MARK, CRITERIA, LABEL_TO_KEY, normalize_label, PIM_SLIDES,
    FINANCIAL_METRICS,
)

# Canonical on-canvas slot for the chosen verdict box, and off-canvas park slot.
VERDICT_SLOT = (8.89, 0.70)
VERDICT_PARK = (13.58, 1.43)


# --------------------------------------------------------------------------- #
# low level helpers
# --------------------------------------------------------------------------- #
def _rgb(t):
    return RGBColor(*t)


def _in(shp):
    """(left, top, width, height) in inches."""
    return (Emu(shp.left).inches, Emu(shp.top).inches,
            Emu(shp.width).inches, Emu(shp.height).inches)


def _center(shp):
    l, t, w, h = _in(shp)
    return (l + w / 2, t + h / 2)


def _apply_run(run, text, size, color, bold=False, font=BODY_FONT):
    run.text = text
    f = run.font
    f.name = font
    f.size = Pt(size)
    f.bold = bold
    f.color.rgb = _rgb(color)


def _zero_margins(tf):
    tf.margin_left = Inches(0.05)
    tf.margin_right = Inches(0.05)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)


def _no_bullet(paragraph):
    """Disable any inherited bullet/numbering so only our own prefixes show.

    Pre-existing template boxes (slides 2 & 3) carry list formatting on their
    first paragraph that survives clear(); we add explicit <a:buNone/>.
    """
    pPr = paragraph._p.get_or_add_pPr()
    for tag in ("a:buChar", "a:buAutoNum", "a:buNone", "a:buFont",
                "a:buClr", "a:buClrTx", "a:buSzPct", "a:buSzPts", "a:buSzTx",
                "a:buFontTx"):
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    bu_none = pPr.makeelement(qn("a:buNone"), {})
    pPr.insert_element_before(bu_none, "a:tabLst", "a:defRPr", "a:extLst")


def _new_para(tf, state):
    if state["first"]:
        p = tf.paragraphs[0]
        # strip any inherited runs on the reused first paragraph
        for r in list(p.runs):
            r._r.getparent().remove(r._r)
        state["first"] = False
    else:
        p = tf.add_paragraph()
    p.alignment = PP_ALIGN.LEFT
    p.space_before = Pt(0)
    p.space_after = Pt(3)
    _no_bullet(p)
    return p


def _render(tf, lines, clear=True):
    """Render a list of styled lines into a text frame.

    Each line is a tuple:
      ('header', text)            bold institutional header
      ('verdict', text)           bold grey, larger (slide 3 first line)
      ('bullet', text)            '|' grey bullet
      ('sub', text)               indented sub-bullet
      ('num', n, text)            numbered item
      ('plain', text)             plain grey paragraph
      ('profile', name, text)     bold name + normal description
    """
    tf.word_wrap = True
    try:
        tf.auto_size = MSO_AUTO_SIZE.NONE
    except Exception:
        pass
    if clear:
        tf.clear()
    state = {"first": True}
    for line in lines:
        kind = line[0]
        p = _new_para(tf, state)
        if kind == "header":
            p.space_before = Pt(7)
            _apply_run(p.add_run(), line[1], BODY_SIZE_PT, HEADER_COLOR, bold=True)
        elif kind == "verdict":
            _apply_run(p.add_run(), line[1], FIELD_SIZE_PT, BODY_COLOR, bold=True)
        elif kind == "bullet":
            _apply_run(p.add_run(), "• " + line[1], BODY_SIZE_PT, BODY_COLOR)
        elif kind == "sub":
            _apply_run(p.add_run(), "      – " + line[1], BODY_SIZE_PT, BODY_COLOR)
        elif kind == "num":
            _apply_run(p.add_run(), f"{line[1]}. {line[2]}", BODY_SIZE_PT, BODY_COLOR)
        elif kind == "profile":
            _apply_run(p.add_run(), "• " + line[1] + ": ", BODY_SIZE_PT,
                       HEADER_COLOR, bold=True)
            _apply_run(p.add_run(), line[2], BODY_SIZE_PT, BODY_COLOR)
        else:  # plain
            _apply_run(p.add_run(), line[1], BODY_SIZE_PT, BODY_COLOR)


def _set_box_text_preserve(shp, text):
    """Set a shape's text keeping the first run's existing formatting."""
    p = shp.text_frame.paragraphs[0]
    runs = list(p.runs)
    if runs:
        runs[0].text = text
        for extra in runs[1:]:
            extra._r.getparent().remove(extra._r)
    else:
        p.add_run().text = text


def _remove_shape(shp):
    shp._element.getparent().remove(shp._element)


# --------------------------------------------------------------------------- #
# shape lookups
# --------------------------------------------------------------------------- #
def _find_text_shape(slide, exact):
    norm = normalize_label(exact)
    for shp in slide.shapes:
        if shp.has_text_frame and normalize_label(shp.text_frame.text) == norm:
            return shp
    return None


def _value_box(slide, label_text):
    """The text box immediately to the right of a header label, same row."""
    lab = _find_text_shape(slide, label_text)
    if lab is None:
        return None
    ll, lt, lw, lh = _in(lab)
    ly = lt + lh / 2
    label_right = ll + lw
    best, best_d = None, 1e9
    for shp in slide.shapes:
        if shp is lab or not shp.has_text_frame:
            continue
        cx, cy = _center(shp)
        if abs(cy - ly) < 0.12 and cx > label_right:
            d = cx - label_right
            if d < best_d:
                best, best_d = shp, d
    return best


def _is_checkbox(shp):
    if not shp.has_text_frame or not shp.name.startswith("Rectangle "):
        return False
    _, _, w, h = _in(shp)
    return 0.25 <= w <= 0.40 and 0.18 <= h <= 0.32 and not shp.text_frame.text.strip()


def _mark_checkbox(rect):
    tf = rect.text_frame
    tf.clear()
    tf.word_wrap = False
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    _apply_run(p.add_run(), CHECK_MARK, 11, HEADER_COLOR, bold=True)


def _verdict_boxes(slide):
    pass_box = fe_box = None
    for shp in slide.shapes:
        if not shp.has_text_frame:
            continue
        _, t, w, _h = _in(shp)
        if w > 3.5 and t < 2.2:
            txt = shp.text_frame.text.strip().upper()
            if txt.startswith("PASS"):
                pass_box = shp
            elif "EXPLORE" in txt:
                fe_box = shp
    return pass_box, fe_box


# --------------------------------------------------------------------------- #
# slide 1 - scorecard
# --------------------------------------------------------------------------- #
def _tese_of(analysis):
    """A tese do fundo que valeu nesta análise (_meta.tese); sem ela, a atual."""
    from . import tese
    t = ((analysis or {}).get("_meta") or {}).get("tese")
    try:
        return tese.clean(t) if isinstance(t, dict) else tese.current()
    except ValueError:
        return tese.current()


def _fill_scorecard(slide, analysis):
    # header fields
    for label, value in (
        ("Company", analysis.get("company_name", "")),
        ("Analyst", analysis.get("analyst", "PA")),
        ("Date", analysis.get("date", "")),
    ):
        box = _value_box(slide, label)
        if box is not None:
            _set_box_text_preserve(box, str(value))

    # criteria checkboxes
    checkboxes = [s for s in slide.shapes if _is_checkbox(s)]
    scorecard = analysis.get("scorecard", {})
    for key, label, _cat in CRITERIA:
        lab = None
        for shp in slide.shapes:
            if shp.has_text_frame and normalize_label(shp.text_frame.text) == normalize_label(label):
                lab = shp
                break
        if lab is None:
            continue
        ll, lt, lw, lh = _in(lab)
        ly = lt + lh / 2
        group = []
        for cb in checkboxes:
            cx, cy = _center(cb)
            if abs(cy - ly) < 0.18 and 2.0 <= (cx - ll) <= 4.2:
                group.append((cx, cb))
        group.sort(key=lambda x: x[0])          # left->right = Y, N, ?
        ans = (scorecard.get(key, {}) or {}).get("answer", "?")
        idx = {"Y": 0, "N": 1, "?": 2}.get(str(ans).upper().strip(), 2)
        if len(group) >= 3:
            _mark_checkbox(group[idx][1])

    # verdict
    _set_verdict(slide, analysis.get("verdict", "FURTHER EXPLORE"))

    # notes (3 'XXX' boxes on the footer row, ordered left->right)
    note_boxes = sorted(
        [s for s in slide.shapes
         if s.has_text_frame and s.text_frame.text.strip() == "XXX" and _in(s)[1] > 5.5],
        key=lambda s: _in(s)[0],
    )
    notes = analysis.get("notes", {})
    for box, key in zip(note_boxes, ("industry", "financial", "business")):
        _set_box_text_preserve(box, (notes.get(key) or "").strip()[:260])


def _set_verdict(slide, verdict):
    verdict = "PASS" if str(verdict).upper().strip() == "PASS" else "FURTHER EXPLORE"
    pass_box, fe_box = _verdict_boxes(slide)
    if pass_box is None or fe_box is None:
        return
    if verdict == "PASS":
        chosen, other, label = pass_box, fe_box, "PASS"
    else:
        chosen, other, label = fe_box, pass_box, "FURTHER EXPLORE"

    chosen.left, chosen.top = Inches(VERDICT_SLOT[0]), Inches(VERDICT_SLOT[1])
    _set_box_text_preserve(chosen, label)

    other.left, other.top = Inches(VERDICT_PARK[0]), Inches(VERDICT_PARK[1])
    other.fill.solid()
    other.fill.fore_color.rgb = _rgb(GREY_FILL)
    _set_box_text_preserve(other, "")


# --------------------------------------------------------------------------- #
# slide 2 - considerations & questions / slide 3 - investment perspective
# --------------------------------------------------------------------------- #
def _content_boxes_below(slide, y_min=1.3, y_max=2.2):
    return [s for s in slide.shapes
            if s.has_text_frame and y_min <= _in(s)[1] <= y_max]


def _fill_considerations(slide, analysis):
    s2 = _as_d(analysis.get("slide2"))
    boxes = _content_boxes_below(slide)
    left = sorted([b for b in boxes if _in(b)[0] < 3.5], key=lambda b: _in(b)[0])
    right = sorted([b for b in boxes if _in(b)[0] > 5.5], key=lambda b: _in(b)[0])
    if left:
        lines = [("bullet", x) for x in _as_l(s2.get("key_considerations"))]
        _render(left[0].text_frame, lines or [("bullet", "Informação insuficiente.")])
    if right:
        qs = _as_l(s2.get("questions"))
        lines = [("num", i + 1, q) for i, q in enumerate(qs)]
        _render(right[0].text_frame, lines or [("num", 1, "Informação insuficiente.")])


def _fill_perspective(prs, slide, analysis):
    s3 = _as_d(analysis.get("slide3"))
    # remove a caixa larga de conteúdo do template (vamos renderizar com acento)
    for s in list(slide.shapes):
        if s.has_text_frame and _in(s)[1] > 1.2 and _in(s)[2] > 9:
            _remove_shape(s)
    verdict = "PASS" if str(analysis.get("verdict", "")).upper().strip() == "PASS" else "FURTHER EXPLORE"
    line1 = s3.get("verdict_line") or f"Veredito: {verdict}."
    bullets = _as_l(s3.get("bullets")) or ["Informação insuficiente."]
    blocks = [{"label": line1, "bullets": bullets}]
    ts = _title_shape(slide)
    title_text = ts.text_frame.text.strip() if ts is not None else ""
    _render_section(prs, slide, title_text, blocks)


# --------------------------------------------------------------------------- #
# PIM slides 4-17
# --------------------------------------------------------------------------- #
def _content_top(slide):
    bottoms = []
    for shp in slide.shapes:
        if not shp.has_text_frame:
            continue
        l, t, w, h = _in(shp)
        if t < 1.2:
            txt = shp.text_frame.text.strip()
            if txt and txt.lower() != "topics to explore":
                bottoms.append(t + h)
    top = (max(bottoms) if bottoms else 0.57) + 0.16
    return max(top, 1.05)


def _add_content_box(slide, top_in):
    box = slide.shapes.add_textbox(
        Inches(0.45), Inches(top_in), Inches(12.44), Inches(max(7.25 - top_in, 1.0)))
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    _zero_margins(tf)
    return tf


def _metrics_lines(analysis):
    fm = analysis.get("financial_metrics", {}) or {}
    out = [("header", "Métricas Financeiras-Chave [CIM]")]
    for label, key in FINANCIAL_METRICS:
        val = fm.get(key)
        out.append(("bullet", f"{label}: {val if val else 'não informado no CIM'}"))
    return out


# --------------------------------------------------------------------------- #
# accent-bar renderer (single column, teal bar per section) — o layout escolhido
# --------------------------------------------------------------------------- #
ACCENT = HEADER_COLOR                 # teal institucional #3B8897
LABEL_SIZE_PT = 13                     # rótulo/subtítulo da seção (fixo)
BULLET_SIZE_PT = 12                    # corpo dos bullets (fixo)
SRC_SIZE_PT = 8.5                      # texto do chip de fonte
# estimativa de altura (p/ paginar sem encolher a fonte) — calibrada p/ 12pt
_CHARS_PER_LINE = 100
_LINE_H = 0.205                        # polegadas por linha de bullet
_LABEL_H = 0.24                        # polegadas do rótulo/subtítulo
_PARA_GAP = 0.035
_BLOCK_GAP = 0.11
_AVAIL_H = 6.05                        # altura útil do slide p/ conteúdo
# chip de fonte: (cor do texto, cor de realce/fundo)
CHIP_CIM = ((0x5A, 0x5A, 0x5A), (0xEC, 0xEC, 0xEA))
CHIP_EXT = ((0x2C, 0x6A, 0x74), (0xDD, 0xEC, 0xEE))
_TAG_RE = re.compile(r"\[([^\[\]]{1,42})\]")


def _split_label(text):
    """Se o bullet começa com um rótulo curto 'Rótulo: descrição', separa-o."""
    if ": " in text:
        lab, rest = text.split(": ", 1)
        if len(lab) <= 46 and ". " not in lab:
            return lab.strip(), rest.strip()
    return None, text


def _chip_style(inner):
    s = inner.lower()
    ext = "extern" in s or "web" in s or ("fonte" in s and "cim" not in s)
    label = inner
    if s == "cim":
        label = "CIM"
    elif "cim" in s and "extern" in s:
        label = "CIM/ext"
    elif "extern" in s:
        label = "Externa"
    return label, (CHIP_EXT if ext else CHIP_CIM)


def _add_highlight(run, rgb):
    """Realce (fundo) atrás do texto do run — faz o chip inline no PowerPoint."""
    rPr = run._r.get_or_add_rPr()
    for e in rPr.findall(qn("a:highlight")):
        rPr.remove(e)
    hl = rPr.makeelement(qn("a:highlight"), {})
    clr = rPr.makeelement(qn("a:srgbClr"), {"val": "%02X%02X%02X" % rgb})
    hl.append(clr)
    latin = rPr.find(qn("a:latin"))
    if latin is not None:
        latin.addprevious(hl)
    else:
        rPr.append(hl)


def _emit_body(p, text):
    """Escreve o corpo do bullet trocando cada [fonte] por um chip realçado."""
    pos = 0
    for m in _TAG_RE.finditer(text or ""):
        pre = text[pos:m.start()].rstrip()
        if pre:
            _apply_run(p.add_run(), pre + " ", BULLET_SIZE_PT, BODY_COLOR)
        label, (txt_c, bg_c) = _chip_style(m.group(1).strip())
        r = p.add_run()
        _apply_run(r, " " + label + " ", SRC_SIZE_PT, txt_c, bold=True)
        _add_highlight(r, bg_c)
        pos = m.end()
    tail = (text or "")[pos:].strip()
    if tail:
        lead = "" if (pos == 0 or tail[0] in ".,;:)»") else " "
        _apply_run(p.add_run(), lead + tail, BULLET_SIZE_PT, BODY_COLOR)


def _strip_table_style(table):
    tblPr = table._tbl.tblPr
    for e in list(tblPr):
        if e.tag == qn("a:tableStyleId"):
            tblPr.remove(e)
    tblPr.set("firstRow", "0")
    tblPr.set("bandRow", "0")


def _clear_borders(cell):
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnB", "a:lnT", "a:lnR", "a:lnL"):     # inseridos no topo, ordem final L,R,T,B
        for e in tcPr.findall(qn(tag)):
            tcPr.remove(e)
        ln = tcPr.makeelement(qn(tag), {"w": "0", "cap": "flat"})
        ln.append(tcPr.makeelement(qn("a:noFill"), {}))
        tcPr.insert(0, ln)


def _cell_pad(cell, l, t, r, b):
    cell.margin_left, cell.margin_top, cell.margin_right, cell.margin_bottom = l, t, r, b


def _fill_block_cell(cell, block, body_pt, label_pt):
    tf = cell.text_frame
    tf.word_wrap = True
    tf.clear()
    state = {"first": True}
    label = block.get("label")
    if label:
        p = _new_para(tf, state)
        p.space_before = Pt(0); p.space_after = Pt(1); p.line_spacing = 1.0
        _apply_run(p.add_run(), label, label_pt, ACCENT, bold=True)
    for body in block["bullets"]:
        p = _new_para(tf, state)
        p.space_after = Pt(1); p.line_spacing = 1.0
        _apply_run(p.add_run(), "▪  ", body_pt, ACCENT, bold=True)
        _emit_body(p, body)


def _est_block_height(block):
    """Estima a altura (polegadas) de um bloco, p/ decidir a paginação."""
    h = _LABEL_H if block.get("label") else 0.0
    for b in block["bullets"]:
        txt = _TAG_RE.sub("____", b or "")
        lines = max(1, -(-len(txt) // _CHARS_PER_LINE))     # ceil
        h += lines * _LINE_H + _PARA_GAP
    return h + _BLOCK_GAP


def _paginate(blocks):
    """Divide os blocos em páginas sem encolher a fonte. Quando precisa de mais de
    uma página, equilibra a quantidade por página (evita a última quase vazia)."""
    heights = [_est_block_height(b) for b in blocks]
    total = sum(heights)
    n, used = 1, 0.0                              # nº mínimo de páginas (greedy)
    for h in heights:
        if used and used + h > _AVAIL_H:
            n += 1; used = 0.0
        used += h
    if n <= 1:
        return [blocks]
    target = total / n                            # altura-alvo por página (equilíbrio)
    pages, cur, used = [], [], 0.0
    for blk, h in zip(blocks, heights):
        if cur and (used + h > _AVAIL_H or
                    (used + h > target and len(pages) < n - 1)):
            pages.append(cur); cur, used = [], 0.0
        cur.append(blk); used += h
    if cur:
        pages.append(cur)
    return pages


def _render_accent(slide, top_in, blocks):
    """Coluna única com barra de acento teal por seção (fontes fixas 13/12)."""
    left, width = Inches(0.45), Inches(12.44)
    bar_w = Inches(0.03)
    rows = max(len(blocks) * 2 - 1, 1)          # bloco, gap, bloco, gap, …
    gfx = slide.shapes.add_table(rows, 2, left, Inches(top_in), width, Inches(0.4))
    table = gfx.table
    _strip_table_style(table)
    table.columns[0].width = bar_w
    table.columns[1].width = width - bar_w
    for ri in range(rows):
        for ci in (0, 1):
            _clear_borders(table.cell(ri, ci))
    for i, block in enumerate(blocks):
        r = i * 2
        bar = table.cell(r, 0)
        bar.fill.solid(); bar.fill.fore_color.rgb = RGBColor(*ACCENT)
        _cell_pad(bar, 0, 0, 0, 0)
        body = table.cell(r, 1)
        body.fill.background()
        _cell_pad(body, Inches(0.12), Inches(0.01), Inches(0.04), Inches(0.02))
        body.vertical_anchor = MSO_ANCHOR.TOP
        _fill_block_cell(body, block, BULLET_SIZE_PT, LABEL_SIZE_PT)
        table.rows[r].height = Inches(0.05)
        if r + 1 < rows:                         # linha-espaçador (gap entre barras)
            for ci in (0, 1):
                g = table.cell(r + 1, ci)
                g.fill.background(); _cell_pad(g, 0, 0, 0, 0)
            table.rows[r + 1].height = Inches(0.06)


def _title_rule(slide, top_in):
    """Régua fina teal logo abaixo do título da seção."""
    from pptx.enum.shapes import MSO_SHAPE
    ln = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.47),
                                Inches(max(top_in - 0.16, 0.60)), Inches(2.4), Pt(2.4))
    ln.fill.solid(); ln.fill.fore_color.rgb = RGBColor(*ACCENT)
    ln.line.fill.background()
    ln.shadow.inherit = False


def _as_d(v):
    return v if isinstance(v, dict) else {}


def _as_l(v):
    """Lista a partir de v; vazio se v não for lista/tupla (tolera bool/None/str)."""
    return list(v) if isinstance(v, (list, tuple)) else []


def _blocks_for(spec, analysis):
    pim = _as_d(analysis.get("pim"))
    kind = spec["kind"]
    blocks = []
    if kind == "flat":
        items = _as_l(pim.get(spec["field"])) or ["Informação insuficiente no CIM."]
        for it in items:
            lab, rest = _split_label(it if isinstance(it, str) else str(it))
            blocks.append({"label": lab, "bullets": [rest]})
        if spec.get("metrics"):
            fm = _as_d(analysis.get("financial_metrics"))
            mb = [f"{label}: {fm.get(key) or 'não informado no CIM'}"
                  for label, key in FINANCIAL_METRICS]
            blocks.append({"label": "Métricas Financeiras-Chave", "bullets": mb})
    elif kind == "structured":
        data = _as_d(pim.get(spec["field"]))
        for display, jkey in spec["topics"]:
            bl = _as_l(data.get(jkey)) or ["Informação insuficiente no CIM."]
            blocks.append({"label": display, "bullets": bl})
    elif kind == "competition":
        data = _as_d(pim.get(spec["field"]))
        blocks.append({"label": "Competitive Dynamics",
                       "bullets": _as_l(data.get("dynamics")) or ["Informação insuficiente."]})
        blocks.append({"label": "Players' Strategic Positioning",
                       "bullets": _as_l(data.get("positioning")) or ["Informação insuficiente."]})
        for pr in _as_l(data.get("profiles")):
            if not isinstance(pr, dict):
                continue
            name = (pr.get("name") or "Competidor").strip()
            blocks.append({"label": name, "bullets": _as_l(pr.get("points")) or ["—"]})
    return blocks


def _clean_scaffold(slide):
    """Remove o andaime do topo: 'Topics to explore', grupo de tópicos e a caixa
    de perguntas-guia — não é informação, é gabarito."""
    for shp in list(slide.shapes):
        if shp.shape_type == MSO_SHAPE_TYPE.GROUP:
            _remove_shape(shp)
        elif shp.has_text_frame:
            txt = shp.text_frame.text.strip()
            t = _in(shp)[1]
            if txt.lower() == "topics to explore":
                _remove_shape(shp)
            elif t < 1.9 and shp.shape_type == MSO_SHAPE_TYPE.TEXT_BOX and (
                    "?" in txt or txt.lower().startswith(("quais", "por que", "como"))):
                _remove_shape(shp)


def _title_shape(slide):
    """A caixa de título da seção (placeholder no topo)."""
    cands = [s for s in slide.shapes
             if s.has_text_frame and _in(s)[1] < 0.65 and s.text_frame.text.strip()]
    return min(cands, key=lambda s: _in(s)[1]) if cands else None


def _set_title(slide, text):
    ts = _title_shape(slide)
    if ts is not None:
        _set_box_text_preserve(ts, text)


def _slide_index(prs, slide):
    for i, s in enumerate(prs.slides):
        if s._element is slide._element:
            return i
    return -1


def _duplicate_section_slide(prs, base):
    """Cria um novo slide (mesmo layout) só com o título da seção, logo após base."""
    dst = prs.slides.add_slide(base.slide_layout)
    for shp in list(dst.shapes):                 # limpa placeholders auto do layout
        shp._element.getparent().remove(shp._element)
    for shp in base.shapes:                       # copia só o que não tem relação externa
        xml = etree.tostring(shp._element)
        if b"r:embed" in xml or b"r:link" in xml or b"r:id" in xml:
            continue                              # pula OLE/imagens (evita copiar rels)
        dst.shapes._spTree.append(copy.deepcopy(shp._element))
    # move o novo slide (hoje no fim) p/ logo após 'base'
    lst = prs.slides._sldIdLst
    node = list(lst)[_slide_index(prs, dst)]
    lst.remove(node)
    lst.insert(_slide_index(prs, base) + 1, node)
    return dst


def _render_section(prs, base, title_text, blocks):
    """Renderiza os blocos em 1+ páginas; se não couber, cria (1/2), (2/2)…"""
    pages = _paginate(blocks)
    n = len(pages)
    # cria os shells LIMPOS primeiro (base ainda sem conteúdo), preservando a ordem
    targets = [base]
    prev = base
    for _ in range(1, n):
        prev = _duplicate_section_slide(prs, prev)
        targets.append(prev)
    # agora preenche cada página
    for i, (target, page_blocks) in enumerate(zip(targets, pages)):
        if n > 1 and title_text:
            _set_title(target, f"{title_text} ({i + 1}/{n})")
        top = _content_top(target)
        _title_rule(target, top)
        _render_accent(target, top, page_blocks)


def _fill_pim_slide(prs, slide, num, spec, analysis):
    _clean_scaffold(slide)
    ts = _title_shape(slide)
    title_text = ts.text_frame.text.strip() if ts is not None else ""
    _render_section(prs, slide, title_text, _blocks_for(spec, analysis))


# --------------------------------------------------------------------------- #
# public entry point
# --------------------------------------------------------------------------- #
def _coerce_shapes(analysis: dict) -> None:
    """Garante que os contêineres esperados são do tipo certo. O modelo às vezes
    devolve um bool/None/str onde o preenchimento espera dict — sem isto, um
    `campo.get(...)` derruba a geração do PowerPoint no fim da análise."""
    if not isinstance(analysis, dict):
        return
    for k in ("scorecard", "notes", "slide2", "slide3", "financial_metrics", "pim"):
        if not isinstance(analysis.get(k), dict):
            analysis[k] = {}
    # entradas do scorecard (cada critério deve ser um objeto {answer, justification})
    for key, val in list(analysis["scorecard"].items()):
        if not isinstance(val, dict):
            analysis["scorecard"][key] = {"answer": "?"} if not isinstance(val, str) else {"answer": val}


def fill(template_path, analysis: dict, out_path):
    _coerce_shapes(analysis)
    prs = Presentation(str(template_path))
    slides = prs.slides

    _fill_scorecard(slides[0], analysis)
    _fill_considerations(slides[1], analysis)

    # captura os slides-base por objeto ANTES de paginar (a inserção de páginas
    # extras desloca os índices dos slides seguintes).
    persp = slides[2]
    bases = {num: slides[num - 1] for num, spec in PIM_SLIDES.items()
             if spec["kind"] != "divider"}

    _fill_perspective(prs, persp, analysis)
    for num, spec in PIM_SLIDES.items():
        if spec["kind"] == "divider":
            continue
        _fill_pim_slide(prs, bases[num], num, spec, analysis)

    from .template_map import relabel_ev_multiple
    from . import tese
    relabel_ev_multiple(prs, (analysis.get("_meta") or {}).get("ev_multiple") if isinstance(analysis.get("_meta"), dict) else None)
    tese.relabel(prs, _tese_of(analysis))                     # "EBITDA margin > 15%" -> limites da tese do fundo
    from .pim_filler import _neutral_props
    _neutral_props(prs)
    prs.save(str(out_path))
    from .marca import stamp as _marca; _marca(out_path)          # marca d'água invisível (licença que gerou)
    return out_path
