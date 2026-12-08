# -*- coding: utf-8 -*-
"""Gera static/dark.css (modo noturno) a partir de static/style.css.

O CSS do app tem cores fixas espalhadas (fundos brancos, bordas claras, textos escuros, selos
coloridos). Este script lê cada regra e, para cada cor fixa, cria a versão escura conforme o PAPEL
da cor na regra:
  - fundo (background…): claro vira superfície escura com o mesmo tom; escuro (botões) fica;
  - texto (color, fill…): escuro vira claro; colorido (verde, vermelho, âmbar) fica mais claro;
  - borda: clara vira borda escura discreta.
As regras geradas valem só com <html data-theme="dark"> e ficam DEPOIS do style.css.
Ajustes feitos à mão ficam no fim de dark.css (bloco MANUAL), que o script preserva.

Uso: python scripts/gerar_tema_escuro.py   (rodar de novo sempre que style.css mudar)
"""
from __future__ import annotations

import colorsys
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "static" / "style.css"
OUT = ROOT / "static" / "dark.css"
PFX = 'html[data-theme="dark"]'
MANUAL_MARK = "/* ===== MANUAL (preservado pelo gerador) ===== */"

BG_PROPS = {"background", "background-color", "background-image"}
TEXT_PROPS = {"color", "caret-color", "text-decoration-color", "-webkit-text-fill-color"}
# em SVG, "fill" é fundo da forma; só em elementos de texto ele é cor de letra
SVG_TEXT_SEL = re.compile(r"txt|text|tspan|lbl|label|num|sub|title|legend|tick|axis", re.I)
BORDER_PROPS = {"border", "border-color", "border-top", "border-bottom", "border-left", "border-right",
                "border-top-color", "border-bottom-color", "border-left-color", "border-right-color",
                "outline", "outline-color", "stroke", "column-rule"}

COLOR_RX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|rgba?\([^)]*\)|\bwhite\b")
# variáveis que no tema escuro viram cor de TEXTO: quando aparecem como fundo, trocamos por um tom de destaque
INK_AS_BG = re.compile(r"var\(--(ink|ink2)\)")
LINK_VARS = re.compile(r"var\(--(teal|teal2|green)\)")


def _parse(c: str):
    c = c.strip()
    if c.lower() == "white":
        return (255, 255, 255, None)
    if c.startswith("#"):
        h = c[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), None)
    nums = [x.strip() for x in c[c.index("(") + 1:-1].split(",")]
    r, g, b = (int(float(x)) for x in nums[:3])
    a = nums[3] if len(nums) > 3 else None
    return (r, g, b, a)


def _fmt(r, g, b, a):
    r, g, b = (max(0, min(255, round(x))) for x in (r, g, b))
    return f"rgba({r},{g},{b},{a})" if a is not None else f"#{r:02X}{g:02X}{b:02X}"


def _hls(r, g, b):
    return colorsys.rgb_to_hls(r / 255, g / 255, b / 255)


def _rgb(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return r * 255, g * 255, b * 255


def map_color(c: str, role: str) -> str:
    r, g, b, a = _parse(c)
    h, l, s = _hls(r, g, b)
    if role == "bg":
        if a is not None and (r, g, b) == (255, 255, 255):       # véu branco: vira véu claro sutil
            return _fmt(255, 255, 255, round(min(float(a), 0.06), 3))
        if l >= 0.8:                                   # superfície clara: vira superfície escura do mesmo tom
            l2, s2 = 0.105 + (1 - l) * 0.55, (s * 0.15 if s < 0.5 else 0.45 * 0.55)   # creme/cinza: neutro; selo colorido: tingido
        elif l >= 0.55 and s <= 0.4:                   # cinza médio (trilhos, faixas): cinza escuro
            l2, s2 = 0.27, s * 0.4
        else:                                          # cor de destaque (status, botões, barras): fica
            return c
        return _fmt(*_rgb(h, l2, s2), a)
    if role == "text":
        if l <= 0.5:
            l2, s2 = (0.70, min(1.0, s * 0.95)) if s > 0.28 else (0.93 - l * 0.45, s * 0.6)
            return _fmt(*_rgb(h, l2, s2), a)
        return c
    if role == "border":
        if a is not None and l > 0.6:
            return _fmt(255, 255, 255, round(min(float(a) * 0.6, 0.12), 3))
        if l >= 0.7:
            return _fmt(*_rgb(h, 0.22 + (1 - l) * 0.45, s * 0.45), a)
        return c
    return c


def _role(prop: str) -> str | None:
    if prop in BG_PROPS:
        return "bg"
    if prop in TEXT_PROPS:
        return "text"
    if prop in BORDER_PROPS:
        return "border"
    return None


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _blocks(css: str):
    """(prelude, corpo) no nível atual; @media/@supports recursivos são devolvidos com o corpo bruto."""
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            return
        prelude = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            if css[k] == "{":
                depth += 1
            elif css[k] == "}":
                depth -= 1
            k += 1
        yield prelude, css[j + 1:k - 1]
        i = k


def _prefix(selectors: str) -> str | None:
    out = []
    for sel in selectors.split(","):
        sel = sel.strip()
        if not sel or sel.startswith(":root"):
            continue
        if sel.startswith("html"):
            out.append(PFX + sel[4:])
        else:
            out.append(f"{PFX} {sel}")
    return ",\n".join(out) if out else None


def _decls(body: str):
    for part in body.split(";"):
        if ":" not in part:
            continue
        prop, val = part.split(":", 1)
        yield prop.strip().lower(), val.strip()


def _convert_rule(selectors: str, body: str) -> str | None:
    if selectors.startswith("@") or "{" in body:
        return None
    new = []
    for prop, val in _decls(body):
        role = _role(prop)
        if prop == "fill":
            role = "text" if SVG_TEXT_SEL.search(selectors) else "bg"
        if not role:
            continue
        v2 = val
        if role == "bg" and INK_AS_BG.search(v2):
            v2 = INK_AS_BG.sub("var(--accent-bg)", v2)
        if role == "text" and LINK_VARS.search(v2):
            v2 = LINK_VARS.sub("var(--link)", v2)
        v2 = COLOR_RX.sub(lambda m: map_color(m.group(0), role), v2)
        if v2 != val:
            new.append(f"  {prop}: {v2};")
    if not new:
        return None
    pre = _prefix(selectors)
    return f"{pre} {{\n" + "\n".join(new) + "\n}" if pre else None


def generate(css: str) -> str:
    out = []
    for prelude, body in _blocks(_strip_comments(css)):
        if prelude.startswith("@media") or prelude.startswith("@supports"):
            inner = [r for r in (_convert_rule(p, b) for p, b in _blocks(body)) if r]
            if inner:
                out.append(prelude + " {\n" + "\n".join(inner) + "\n}")
        elif prelude.startswith("@"):
            continue                                 # @keyframes, @font-face…
        else:
            r = _convert_rule(prelude, body)
            if r:
                out.append(r)
    return "\n".join(out)


BASE = f"""/* Modo noturno do MergeDesk — GERADO por scripts/gerar_tema_escuro.py a partir de style.css.
   Não edite a parte gerada à mão: rode o script de novo. Ajustes manuais ficam no fim (bloco MANUAL). */
{PFX} {{
  color-scheme: dark;
  --bg0:#121619; --bg1:#171C20; --card:#1C2328; --card-bd:#2C363D;
  --ink:#E4EAED; --ink2:#C2CED4; --muted:#8FA3AB; --soft:#5E6F77; --line:#283238;
  --accent-bg:#566C79; --link:#A9C2CE;
  --glow:0 10px 26px -18px rgba(0,0,0,.6), 0 1px 0 rgba(255,255,255,.03) inset;
  --lift:0 12px 26px -14px rgba(0,0,0,.65);
}}
"""


def main() -> None:
    css = SRC.read_text(encoding="utf-8")
    manual = ""
    if OUT.exists():
        old = OUT.read_text(encoding="utf-8")
        if MANUAL_MARK in old:
            manual = old[old.index(MANUAL_MARK):]
    body = generate(css)
    OUT.write_text(BASE + "\n/* ===== GERADO ===== */\n" + body + "\n\n" + (manual or MANUAL_MARK + "\n"),
                   encoding="utf-8")
    print(f"ok: {body.count('{')} regras geradas em {OUT.name}" + (" (bloco manual preservado)" if manual else ""))


if __name__ == "__main__":
    main()
