"""Preenche o novo template (assets/PIM_Template.pptx) com a análise.

Layout FIXO (16:9, 20"x11.25", fonte Archivo). As caixas de conteúdo vêm VAZIAS;
aqui a gente as localiza por geometria e preenche.

Para NÃO haver sobreposição e ter espaçamento/tamanho padronizados, cada REGIÃO
(coluna/célula) vira UMA caixa de reflow: os bullets entram como parágrafos com
espaçamento vertical, marcador quadrado verde e a caixa faz auto-fit uniforme.

Mapa por índice de slide (0-based):
 0 scorecard + business description   10 competition
 1 considerations (2 col)             11 operations
 2 investment perspective             12 suppliers
 3 cover                              13 team
 4 investment thesis                  14 regulatory
 5 risks                              15 growth
 6 products & services                16 exit
 7 business model                     17 métricas financeiras (grid)
 8 market 1/2 (3 subtópicos)          18 market 2/2 (4 subtópicos)
 9 customers 1/2 (3 subtópicos)       19 customers 2/2 (4 subtópicos)
"""
from __future__ import annotations

import json
import math
import re

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from .template_map import CRITERIA, FINANCIAL_METRICS, PIM_SLIDES, normalize_label, relabel_ev_multiple

EMU = 914400
FONT = "Archivo"                       # fonte única do deck — nunca Calibri
GREEN = RGBColor(0x8F, 0xDC, 0xAF)     # verde do checkbox / marcador
BODY = RGBColor(0x27, 0x35, 0x2F)      # cor do corpo (#27352F)
BORDER = RGBColor(0xCF, 0xDA, 0xD5)    # borda leve dos checkboxes (uniforme)


# --------------------------------------------------------------------------- #
# helpers de tipo (blindagem contra campos malformados do modelo)
# --------------------------------------------------------------------------- #
def _salvage_json(s):
    """Recupera um objeto/lista de uma string JSON — inclusive TRUNCADA (o modelo às
    vezes serializa um campo aninhado como string e ela é cortada por limite de
    tokens). Fecha os brackets abertos e corta o item incompleto do fim."""
    if not isinstance(s, str):
        return s
    t = s.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\n?", "", t)
        t = re.sub(r"\n?```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        pass

    def _open_stack(chunk):
        stack, instr, esc = [], False, False
        for ch in chunk:
            if esc:
                esc = False
                continue
            if instr and ch == "\\":
                esc = True
                continue
            if ch == '"':
                instr = not instr
            elif not instr:
                if ch in "{[":
                    stack.append(ch)
                elif ch in "}]" and stack:
                    stack.pop()
        return stack, instr

    # último ponto "seguro" = logo após uma vírgula / fecha-chave / fecha-colchete
    last_safe, instr, esc = 0, False, False
    for i, ch in enumerate(t):
        if esc:
            esc = False
            continue
        if instr and ch == "\\":
            esc = True
            continue
        if ch == '"':
            instr = not instr
        elif not instr and ch in ",}]":
            last_safe = i + 1
    chunk = t[:last_safe].rstrip().rstrip(",")
    stack, instr = _open_stack(chunk)
    if instr:
        return {}
    closing = "".join("}" if o == "{" else "]" for o in reversed(stack))
    try:
        return json.loads(chunk + closing)
    except Exception:
        return {}


def _coerce(v):
    """Garante dict/list: se veio como string JSON (mesmo truncada), recupera."""
    if isinstance(v, str):
        return _salvage_json(v)
    return v


def _normalize(analysis: dict) -> None:
    """Conserta campos que o modelo às vezes devolve como string JSON em vez de
    objeto/lista — evita páginas em branco quando isso acontece."""
    if not isinstance(analysis, dict):
        return
    for k in ("pim", "scorecard", "slide2", "slide3", "financial_metrics", "pass_flags", "fontes_web"):
        if isinstance(analysis.get(k), str):
            analysis[k] = _coerce(analysis[k])
    pim = analysis.get("pim")
    if isinstance(pim, dict):
        for k, v in list(pim.items()):
            if isinstance(v, str) and v.strip()[:1] in "[{":
                pim[k] = _coerce(v)


def _D(v):
    return v if isinstance(v, dict) else {}


def _L(v):
    return list(v) if isinstance(v, (list, tuple)) else []


def _geo(sh):
    return ((sh.left or 0) / EMU, (sh.top or 0) / EMU, (sh.width or 0) / EMU, (sh.height or 0) / EMU)


def _txt(sh):
    return sh.text_frame.text.strip() if sh.has_text_frame else ""


def _remove(shape):
    shape._element.getparent().remove(shape._element)


def _set(sh, text, size=None):
    """Escreve uma linha simples preservando formatação e FORÇANDO Archivo."""
    if not sh.has_text_frame:
        return
    tf = sh.text_frame
    paras = tf.paragraphs
    if not paras:
        tf.text = str(text)
        run = tf.paragraphs[0].runs[0]
    else:
        p0 = paras[0]
        if p0.runs:
            run = p0.runs[0]
            run.text = str(text)
            for r in p0.runs[1:]:
                r.text = ""
        else:
            run = p0.add_run()
            run.text = str(text)
        for p in paras[1:]:
            for r in p.runs:
                r.text = ""
    run.font.name = FONT
    if size:
        run.font.size = Pt(size)


def _paint_green(shape):
    try:
        shape.fill.solid()
        shape.fill.fore_color.rgb = GREEN
    except Exception:
        pass


def _clear_fill(shape):
    try:
        shape.fill.background()
    except Exception:
        pass


def _outline(shape):
    """Borda leve uniforme — garante que o checkbox VAZIO apareça como quadradinho."""
    try:
        shape.line.color.rgb = BORDER
        shape.line.width = Pt(0.75)
    except Exception:
        pass


def _empty_boxes(slide, ymin=2.2, ymax=9.85, wmin=2.0, hmin=0.3):
    """Caixas de texto VAZIAS na área de corpo = slots preenchíveis."""
    out = []
    for sh in slide.shapes:
        if not sh.has_text_frame:
            continue
        x, y, w, h = _geo(sh)
        if ymin <= y <= ymax and w >= wmin and h >= hmin and not _txt(sh):
            out.append(sh)
    return out


def _bullet(paragraph, on=True):
    """Marcador quadrado verde com recuo pendente (linhas quebradas alinham)."""
    pPr = paragraph._p.get_or_add_pPr()
    for tag in ("a:buClrTx", "a:buClr", "a:buSzTx", "a:buSzPct", "a:buSzPts",
                "a:buFontTx", "a:buFont", "a:buNone", "a:buAutoNum", "a:buChar"):
        for e in pPr.findall(qn(tag)):
            pPr.remove(e)
    if not on:
        pPr.set("marL", "0")
        pPr.set("indent", "0")
        pPr.append(pPr.makeelement(qn("a:buNone"), {}))
        return
    pPr.set("marL", "228600")       # 0.25"
    pPr.set("indent", "-228600")    # recuo pendente
    buClr = pPr.makeelement(qn("a:buClr"), {})
    srgb = pPr.makeelement(qn("a:srgbClr"), {"val": "8FDCAF"})
    buClr.append(srgb)
    buSz = pPr.makeelement(qn("a:buSzPct"), {"val": "80000"})
    buFont = pPr.makeelement(qn("a:buFont"), {"typeface": "Arial"})
    buChar = pPr.makeelement(qn("a:buChar"), {"char": "▪"})
    for e in (buClr, buSz, buFont, buChar):
        pPr.append(e)


def _fit_size(items, width_in, height_in, base, gap_pt, bullets, min_size=7):
    """Maior tamanho de fonte (<= base) em que TODOS os itens cabem na altura da
    caixa, dado a largura. Estimativa conservadora (largura de char ~0.52em,
    entrelinha 1.3) para GARANTIR que nada vaze do shape."""
    items = [i for i in items if i]
    if not items or width_in <= 0 or height_in <= 0:
        return base
    w_eff = max(0.5, width_in - (0.35 if bullets else 0.15))   # margem/recuo
    for s in range(int(base), min_size - 1, -1):
        line_h = s * 1.3 / 72.0
        cpl = max(6.0, 138.0 * w_eff / s)
        total = 0.0
        for it in items:
            lines = max(1, math.ceil(len(it) / cpl))
            total += lines * line_h
        total += len(items) * (gap_pt / 72.0)                  # space_after
        if total <= height_in * 0.94:                          # margem de segurança
            return s
    return min_size


def _region_fit(boxes, items, base):
    """Tamanho que cabe numa região (sem mexer no slide). None se vazia."""
    boxes = list(boxes)
    items = [str(i).strip() for i in _L(items) if str(i).strip()]
    if not boxes or not items:
        return None
    gs = [_geo(b) for b in boxes]
    x = min(g[0] for g in gs); top = min(g[1] for g in gs)
    right = max(g[0] + g[2] for g in gs); bottom = max(g[1] + g[3] for g in gs)
    return _fit_size(items, right - x, bottom - top, base, 7, True)


def _uniform(cells, base):
    """Menor tamanho que cabe em TODAS as células — padroniza a fonte no slide."""
    sizes = [s for s in (_region_fit(b, i, base) for b, i in cells) if s]
    return min(sizes) if sizes else base


def _reflow(slide, boxes, items, size=15, gap=7, bullets=True, fit=True, bottom=None):
    """Funde as caixas de uma região numa só e escreve os itens como parágrafos
    com espaçamento. Com fit=True o tamanho é REDUZIDO se necessário para caber no
    shape (respeitando `size` como teto); com fit=False usa `size` fixo. `bottom`
    (em polegadas) expande a região para baixo (mais espaço p/ a fonte)."""
    boxes = list(boxes)
    if not boxes:
        return
    items = [str(i).strip() for i in items if str(i).strip()]
    boxes.sort(key=lambda s: (_geo(s)[1], _geo(s)[0]))
    anchor = boxes[0]
    gs = [_geo(b) for b in boxes]
    x = min(g[0] for g in gs)
    top = min(g[1] for g in gs)
    right = max(g[0] + g[2] for g in gs)
    bottom = bottom if bottom else max(g[1] + g[3] for g in gs)
    anchor.left = Emu(int(x * EMU)); anchor.top = Emu(int(top * EMU))
    anchor.width = Emu(int((right - x) * EMU)); anchor.height = Emu(int((bottom - top) * EMU))
    # calcula o tamanho que cabe de fato na caixa (não confia no auto-fit do PPT)
    if fit:
        size = _fit_size(items, right - x, bottom - top, size, gap, bullets)
    # remove as demais caixas da região
    for b in boxes[1:]:
        _remove(b)
    # remove os marcadores-quadrado da região (usaremos bullet de parágrafo)
    for sh in list(slide.shapes):
        gx, gy, gw, gh = _geo(sh)
        if 0.05 < gw < 0.17 and 0.05 < gh < 0.17 and x - 0.5 <= gx <= right and top - 0.3 <= gy <= bottom + 0.3:
            _remove(sh)
    tf = anchor.text_frame
    tf.word_wrap = True
    try:
        tf.vertical_anchor = MSO_ANCHOR.TOP
    except Exception:
        pass
    # limpa parágrafos
    for p in tf.paragraphs[1:]:
        _remove_p(p)
    _clear_para(tf.paragraphs[0])
    for idx, it in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        run = p.add_run(); run.text = it
        run.font.name = FONT; run.font.size = Pt(size); run.font.color.rgb = BODY
        p.space_after = Pt(gap); p.space_before = Pt(0); p.line_spacing = 1.08
        _bullet(p, on=bullets)
    try:
        tf.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    except Exception:
        pass


def _remove_p(paragraph):
    paragraph._p.getparent().remove(paragraph._p)


def _clear_para(paragraph):
    for r in list(paragraph.runs):
        r._r.getparent().remove(r._r)


# --------------------------------------------------------------------------- #
# cabeçalhos (empresa + data)
# --------------------------------------------------------------------------- #
def _fill_header(slide, company, project, date, title_slide=False, cover=False):
    empties = [sh for sh in slide.shapes if sh.has_text_frame and not _txt(sh)]
    if cover:
        name_box = max((s for s in empties if 4.0 < _geo(s)[1] < 6.5 and _geo(s)[2] > 8),
                       key=lambda s: _geo(s)[2], default=None)
        if name_box is not None:
            _set(name_box, company.upper(), size=32)
        # caixa da data no rodapé da capa: a da direita; a linha fininha logo acima também é uma "forma vazia" e não serve
        date_box = max((s for s in empties if 9.5 < _geo(s)[1] < 10.8 and _geo(s)[3] > 0.15),
                       key=lambda s: _geo(s)[0], default=None)
        if date_box is not None and date:
            _set(date_box, date, size=14)
        return
    head = [s for s in empties if _geo(s)[1] < 1.35 and _geo(s)[3] > 0.15]
    date_box = next((s for s in head if _geo(s)[0] > 16), None)
    if date_box is not None and date:
        _set(date_box, date, size=18)
    title_box = max((s for s in head if _geo(s)[0] <= 16),
                    key=lambda s: _geo(s)[2], default=None)
    if title_box is not None:
        if title_slide and project:
            codename = re.sub(r"^\s*projeto\s+", "", project, flags=re.I)
            _set(title_box, f"{company} – Projeto {codename}".upper(), size=18)
        else:
            _set(title_box, company.upper(), size=18)


# --------------------------------------------------------------------------- #
# slide 1 — scorecard + business description
# --------------------------------------------------------------------------- #
def _fill_scorecard(slide, analysis):
    scorecard = _D(analysis.get("scorecard"))
    label_to_key = {normalize_label(l): k for k, l, _c in CRITERIA}
    for sh in slide.shapes:
        if not sh.has_text_frame:
            continue
        key = label_to_key.get(normalize_label(_txt(sh)))
        if not key:
            continue
        lx, ly, lw, lh = _geo(sh)
        ans = str((_D(scorecard.get(key)) or {}).get("answer", "?")).upper().strip()
        col = {"Y": 0, "N": 1}.get(ans, 2)
        right = lx + lw
        boxes = []
        for o in slide.shapes:
            ox, oy, ow, oh = _geo(o)
            if (0.15 < ow < 0.35 and 0.15 < oh < 0.35 and abs(oy - ly) < 0.4
                    and right - 0.6 < ox < right + 1.8):
                boxes.append((ox, o))
        boxes.sort()
        if len(boxes) >= 3:
            for _x, b in boxes[:3]:
                _clear_fill(b)
                _outline(b)                  # borda uniforme nas 3 (vazias aparecem)
            _paint_green(boxes[col][1])
    # business description: caixa à DIREITA do rótulo
    lbl = next((sh for sh in slide.shapes
                if normalize_label(_txt(sh)) == normalize_label("business description")), None)
    if lbl is not None:
        lx = _geo(lbl)[0] + _geo(lbl)[2]
        cand = [sh for sh in slide.shapes if sh.has_text_frame and not _txt(sh)
                and _geo(sh)[1] > 9.0 and _geo(sh)[0] > lx - 0.3 and _geo(sh)[2] > 6]
        cand.sort(key=lambda s: _geo(s)[0])
        if cand:
            box = cand[0]
            # expande a caixa p/ ocupar o painel inteiro (descrição mais longa cabe)
            box.top = Emu(int(9.45 * EMU))
            box.height = Emu(int(1.12 * EMU))
            _reflow(slide, [box], [str(analysis.get("business_description") or "").strip()],
                    size=20, bullets=False)


# --------------------------------------------------------------------------- #
# slide 2 — considerations | slide 3 — perspective
# --------------------------------------------------------------------------- #
def _fill_considerations(slide, analysis):
    s2 = _D(analysis.get("slide2"))
    boxes = _empty_boxes(slide)
    left = [b for b in boxes if _geo(b)[0] < 8]
    right = [b for b in boxes if _geo(b)[0] >= 8]
    uni = _uniform([(left, s2.get("key_considerations")), (right, s2.get("questions"))], 15)
    _reflow(slide, left, _L(s2.get("key_considerations")), size=uni, fit=False)
    _reflow(slide, right, _L(s2.get("questions")), size=uni, fit=False)


def _fill_perspective(slide, analysis):
    s3 = _D(analysis.get("slide3"))
    verdict = "PASS" if str(analysis.get("verdict", "")).upper().strip() == "PASS" else "FURTHER EXPLORE"
    boxes = _empty_boxes(slide)
    # veredito na coluna esquerda; bullets na coluna DIREITA (x>=7)
    vbox = next((b for b in boxes if _geo(b)[0] < 7 and 3.3 < _geo(b)[1] < 4.4), None)
    body = [b for b in boxes if _geo(b)[0] >= 7]
    if vbox is not None:
        _set(vbox, verdict + ".")
    _reflow(slide, body, _L(s3.get("bullets")), size=20)


# --------------------------------------------------------------------------- #
# slides estruturados (market / customers) — por subtópico (célula)
# --------------------------------------------------------------------------- #
def _fill_structured(slide, analysis, field, subtopic_keys):
    data = _D(_D(analysis.get("pim")).get(field))
    disp_to_key = {}
    for _sn, tp in {9: PIM_SLIDES[9]["topics"], 10: PIM_SLIDES[10]["topics"]}.items():
        for disp, k in tp:
            disp_to_key[normalize_label(disp)] = k
    head_shapes = []
    for sh in slide.shapes:
        k = disp_to_key.get(normalize_label(_txt(sh)))
        if k and k in subtopic_keys:
            hx, hy, _w, _h = _geo(sh)
            head_shapes.append((sh, hx, hy, k))
    if not head_shapes:
        return
    # rebalanceia o grid 2x2: se há uma faixa de cabeçalhos EMBAIXO, desce ela (e as
    # linhas sob ela) p/ dar mais altura às células de cima — assim 17pt cabe em todas.
    top_y = min(hy for _s, _x, hy, _k in head_shapes)
    lower = [(s, x, hy, k) for s, x, hy, k in head_shapes if hy > top_y + 1.5]
    if lower:
        delta = 0.55
        low_top = min(hy for _s, _x, hy, _k in lower)
        low_set = {id(s._element) for s, _x, _hy, _k in lower}
        # desce a faixa de baixo inteira: cabeçalhos + linhas + caixas de conteúdo
        for sh in slide.shapes:
            gx, gy, gw, gh = _geo(sh)
            if id(sh._element) in low_set or (not _txt(sh) and gw > 0.5
                                              and low_top - 0.15 < gy < low_top + 0.9):
                sh.top = Emu(int((gy + delta) * EMU))
    # (re)lê os cabeçalhos já com as posições atualizadas
    heads = [(hx, _geo(sh)[1], k) for sh, hx, hy, k in head_shapes]
    head_of = {k: (hx, hy) for hx, hy, k in heads}
    groups = {k: [] for _x, _y, k in heads}
    for b in _empty_boxes(slide):
        bx, by, _w, _h = _geo(b)
        cands = [(hy, k) for hx, hy, k in heads if abs(hx - bx) < 2.6 and hy < by]
        if cands:
            groups[max(cands)[1]].append(b)
    # expande cada célula até o próximo cabeçalho abaixo (mesma coluna) ou o rodapé
    for k in subtopic_keys:
        hx, hy = head_of.get(k, (0, 0))
        lowers = [hy2 for hx2, hy2, k2 in heads if k2 != k and abs(hx2 - hx) < 2.6 and hy2 > hy + 0.3]
        bottom = (min(lowers) - 0.2) if lowers else 9.35
        _reflow(slide, groups.get(k, []), _L(data.get(k)), size=17, fit=False, bottom=bottom)


# --------------------------------------------------------------------------- #
# slide 11 — competition
# --------------------------------------------------------------------------- #
def _fill_competition(slide, analysis):
    comp = _D(_D(analysis.get("pim")).get("competition"))
    boxes = _empty_boxes(slide)
    top = [b for b in boxes if _geo(b)[1] < 5.2 and _geo(b)[2] < 12]
    # ignora o PAINEL de fundo largo (w>=12) da faixa de perfis
    bottom = [b for b in boxes if _geo(b)[1] >= 5.2 and _geo(b)[2] < 8]
    tl = [b for b in top if _geo(b)[0] < 10]
    tr = [b for b in top if _geo(b)[0] >= 10]
    profiles = [p for p in _L(comp.get("profiles")) if isinstance(p, dict)]
    names = sorted([b for b in bottom if _geo(b)[3] < 0.55], key=lambda s: _geo(s)[0])
    pts = sorted([b for b in bottom if _geo(b)[3] >= 0.55], key=lambda s: _geo(s)[0])
    # UM tamanho para todo o corpo da competition (dinâmica, posicionamento, perfis)
    cells = [(tl, comp.get("dynamics")), (tr, comp.get("positioning"))]
    cells += [([pts[i]], pr.get("points")) for i, pr in enumerate(profiles[:len(pts)])]
    uni = _uniform(cells, 20)
    _reflow(slide, tl, _L(comp.get("dynamics")), size=uni, fit=False)
    _reflow(slide, tr, _L(comp.get("positioning")), size=uni, fit=False)
    for i, pr in enumerate(profiles[:len(names)]):
        _set(names[i], str(pr.get("name") or "").strip(), size=20)
    for i, pr in enumerate(profiles[:len(pts)]):
        _reflow(slide, [pts[i]], _L(pr.get("points")), size=uni, fit=False)


# --------------------------------------------------------------------------- #
# slide 18 — métricas financeiras (rótulo fixo + valor)
# --------------------------------------------------------------------------- #
def _fill_metrics(slide, analysis):
    fm = _D(analysis.get("financial_metrics"))
    label_to_key = {normalize_label(l): k for l, k in FINANCIAL_METRICS}
    empties = _empty_boxes(slide, ymin=2.0)
    used = set()
    for sh in slide.shapes:
        key = label_to_key.get(normalize_label(_txt(sh)))
        if not key:
            continue
        lx, ly, lw, lh = _geo(sh)
        cand = [b for b in empties if id(b) not in used and abs(_geo(b)[0] - lx) < 2.5
                and 0 < (_geo(b)[1] - ly) < 1.2]
        cand.sort(key=lambda s: _geo(s)[1])
        if cand:
            box = cand[0]
            used.add(id(box))
            # uniformiza a altura da caixa de valor (cabe 2 linhas em 16pt em todas)
            box.height = Emu(int(0.95 * EMU))
            _reflow(slide, [box], [str(fm.get(key) or "não informado no CIM")],
                    size=16, bullets=False, fit=False)


# --------------------------------------------------------------------------- #
# orquestrador
# --------------------------------------------------------------------------- #
# NOVA ordem (2/2 logo após 1/2). índice do slide -> ("flat", campo)
FLAT = {4: "investment_thesis", 6: "risks", 7: "products_services",
        8: "business_model", 14: "operations", 15: "suppliers", 16: "team",
        17: "regulatory", 18: "growth", 19: "exit"}
BODY_SIZE = 20


def _neutral_props(prs) -> None:
    """Propriedades do arquivo (Arquivo › Informações): sempre "MergeDesk", nunca o autor do template."""
    cp = prs.core_properties
    cp.author = "MergeDesk"
    cp.last_modified_by = "MergeDesk"
    cp.title = "Scorecard e PIM"
    cp.comments = ""
    cp.keywords = ""


def _strip_brand(prs) -> int:
    """Apaga qualquer texto "Batis Capital" (rodapé de modelos antigos) em todos os slides, inclusive nos
    clonados na paginação. A forma é mantida, só o texto some. Devolve quantos foram limpos."""
    n = 0
    def walk(shapes):
        nonlocal n
        for sh in shapes:
            if sh.shape_type == 6 and hasattr(sh, "shapes"):
                walk(sh.shapes)
            if getattr(sh, "has_text_frame", False) and re.search(r"batis\s*capital", sh.text_frame.text, re.I):
                for para in sh.text_frame.paragraphs:
                    for r in para.runs:
                        r.text = ""
                n += 1
    for sl in prs.slides:
        walk(sl.shapes)
    return n


def fill(template_path, analysis: dict, out_path):
    if not isinstance(analysis, dict):
        analysis = {}
    _normalize(analysis)                       # recupera campos vindos como string JSON
    company = (analysis.get("company_name") or "Empresa").strip()
    project = (_D(analysis.get("_meta")).get("project") or "").strip()
    date = (analysis.get("date") or "").strip()

    prs = Presentation(str(template_path))
    slides = list(prs.slides)

    for i, slide in enumerate(slides):
        if i == 3:
            _fill_header(slide, company, project, date, cover=True)
            continue
        _fill_header(slide, company, project, date, title_slide=(i == 0))

        if i == 0:
            _fill_scorecard(slide, analysis)
        elif i == 1:
            _fill_considerations(slide, analysis)
        elif i == 2:
            _fill_perspective(slide, analysis)
        elif i in FLAT:
            _reflow(slide, _empty_boxes(slide), _L(_D(analysis.get("pim")).get(FLAT[i])), size=BODY_SIZE)
        elif i == 5:
            _fill_metrics(slide, analysis)                 # Investment Thesis (2/2)
        elif i == 9:
            _fill_structured(slide, analysis, "market",
                             ["market_definition", "value_chain", "industry_dynamics"])
        elif i == 10:
            _fill_structured(slide, analysis, "market",
                             ["market_drivers", "market_size", "growth_potential", "regulatory_landscape"])
        elif i == 11:
            _fill_structured(slide, analysis, "customers",
                             ["customer_segmentation", "revenue_concentration", "kyc"])
        elif i == 12:
            _fill_structured(slide, analysis, "customers",
                             ["churn", "revenue_recurrence", "channel_assessment", "key_account_profiles"])
        elif i == 13:
            _fill_competition(slide, analysis)

    _strip_brand(prs)
    relabel_ev_multiple(prs, _D(analysis.get("_meta")).get("ev_multiple"))   # "@5x EBITDA" -> múltiplo da tese da análise
    from . import tese
    from .pptx_filler import _tese_of
    tese.relabel(prs, _tese_of(analysis))    # "EBITDA margin > 15%" -> limites da tese do fundo
    _neutral_props(prs)
    prs.save(str(out_path))
    from .marca import stamp as _marca; _marca(out_path)          # marca d'água invisível (licença que gerou)
