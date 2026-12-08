# -*- coding: utf-8 -*-
"""Refaz as telas da Config e da Análise numa janela mais estreita (texto maior no PDF), sem o aviso flutuante da equipe."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pw312"))
from playwright.sync_api import sync_playwright  # noqa: E402

URL = sys.argv[1]
OUT = Path(__file__).resolve().parent / "img"
MF = OUT / "marks_app.json"
MARKS = json.loads(MF.read_text(encoding="utf-8"))
H = 1000


def bb(page, sel):
    return page.locator(sel).first.bounding_box()


def to_top(page, sel, y=250):
    page.evaluate("([s,y])=>{const e=document.querySelector(s); window.scrollTo(0, e.getBoundingClientRect().top + window.scrollY - y)}", [sel, y])
    time.sleep(0.7)


def shot(page, name, clip, marks):
    page.screenshot(path=str(OUT / f"{name}.png"), clip=clip)
    ms = []
    for sel, lab in marks:
        b = bb(page, sel)
        ms.append({"label": lab, "x": (b["x"] - clip["x"]) / clip["width"], "y": (b["y"] - clip["y"]) / clip["height"],
                   "w": b["width"] / clip["width"], "h": b["height"] / clip["height"]})
    MARKS[name] = {"w": clip["width"], "h": clip["height"], "marks": ms}
    print("ok", name, flush=True)


def card(page, sel, pad=10, bottom_sel=None):
    c = bb(page, sel)
    y0 = c["y"] - 2
    y1 = c["y"] + c["height"] + pad
    if bottom_sel:
        r = bb(page, bottom_sel)
        y1 = r["y"] + r["height"] + 22
    return {"x": c["x"] - pad, "y": y0, "width": c["width"] + 2 * pad, "height": min(y1, H) - y0}


with sync_playwright() as p:
    br = p.chromium.launch(channel="msedge", headless=True)
    ctx = br.new_context(viewport={"width": 1040, "height": H}, device_scale_factor=2, locale="pt-BR")
    page = ctx.new_page()
    page.goto(URL + "/__tut/state?s=ok")
    page.goto(URL)
    time.sleep(3)
    page.add_style_tag(content="#tmBanner{display:none!important}")
    for sel in ("#obSkip", ".driver-popover-close-btn"):
        if page.locator(sel).count() and page.locator(sel).first.is_visible():
            page.locator(sel).first.click()
            time.sleep(0.5)
    page.evaluate("window.switchTab('settings')")
    time.sleep(2)

    to_top(page, "#licCard")
    shot(page, "app_05_licenca", card(page, "#licCard"),
         [("#licPill >> xpath=../..", "1"), ("#licCust >> xpath=..", "2"), ("#licPaid >> xpath=..", "3"), ("#licTeam", "4")])
    to_top(page, "#aiCard")
    shot(page, "app_06_cota", card(page, "#aiCard"), [])

    page.fill("#userName", "Analista 1")
    page.locator("#userName").blur()
    time.sleep(1.0)
    to_top(page, "#teamCard")
    marks = [("#userName", "1")]
    if page.locator("#tmMembers [data-ap]").count():
        marks.append(("#tmMembers [data-ap]", "2"))
    shot(page, "app_07_equipe", card(page, "#teamCard"), marks)

    to_top(page, "#teseCard")
    shot(page, "app_08_tese", card(page, "#teseCard", bottom_sel="#tsResumo"), [("#tsPerfis", "1")])

    page.set_viewport_size({"width": 1366, "height": 860})
    page.evaluate("window.switchTab('analyze')")
    time.sleep(1.5)
    page.evaluate("window.scrollTo(0,0)")
    time.sleep(0.6)
    shot(page, "app_09_analise", {"x": 0, "y": 0, "width": 1366, "height": 860},
         [("#projectName", "1"), ("#dropzone", "2"), ("#analyzeBtn", "3")])
    br.close()

MF.write_text(json.dumps(MARKS, ensure_ascii=False, indent=1), encoding="utf-8")
print("fim")
