# -*- coding: utf-8 -*-
"""Captura as telas do app para o tutorial (Edge via Playwright). Salva PNG 2x e as caixas das marcações em JSON."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pw312"))
from playwright.sync_api import sync_playwright  # noqa: E402

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8931"
OUT = Path(__file__).resolve().parent / "img"
OUT.mkdir(exist_ok=True)
MARKS = {}
W, H = 1366, 820


def box(page, sel):
    b = page.locator(sel).first.bounding_box()
    if not b:
        raise RuntimeError("sem caixa: " + sel)
    return b


def shot(page, name, clip=None, marks=(), pad=0):
    """clip: seletor ou dict(x,y,width,height) em px CSS; marks: lista de (seletor, rótulo)."""
    if isinstance(clip, str):
        b = box(page, clip)
        clip = {"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad),
                "width": min(W, b["width"] + 2 * pad), "height": min(H, b["height"] + 2 * pad)}
    elif clip is None:
        clip = {"x": 0, "y": 0, "width": W, "height": H}
    page.screenshot(path=str(OUT / f"{name}.png"), clip=clip)
    ms = []
    for sel, lab in marks:
        b = box(page, sel)
        ms.append({"label": lab, "x": (b["x"] - clip["x"]) / clip["width"], "y": (b["y"] - clip["y"]) / clip["height"],
                   "w": b["width"] / clip["width"], "h": b["height"] / clip["height"]})
    MARKS[name] = {"w": clip["width"], "h": clip["height"], "marks": ms}
    print("ok", name, flush=True)


with sync_playwright() as p:
    br = p.chromium.launch(channel="msedge", headless=True)
    ctx = br.new_context(viewport={"width": W, "height": H}, device_scale_factor=2, locale="pt-BR")
    page = ctx.new_page()
    page.goto(URL + "/__tut/state?s=lock")
    page.goto(URL)
    page.wait_for_selector("#licLock:not(.hidden)", timeout=20000)
    time.sleep(1.2)
    card = "#licLock .lic-lock-card, #licLock > div"
    shot(page, "app_01_bloqueio", "#licLock > div", [("#licHaveKey", "1")], pad=16)

    page.click("#licHaveKey")
    time.sleep(0.4)
    page.fill("#licLockKey", "SFA-7K2M-Q9XD-4PLC-T8RW")
    time.sleep(0.3)
    shot(page, "app_02_chave", "#licLock > div", [("#licLockKey", "2"), ("#licLockAct", "3")], pad=16)

    page.click("#licLockAct")
    page.wait_for_selector("#obGo", timeout=20000)
    time.sleep(1.0)
    shot(page, "app_03_boasvindas", None, [(".ob-lado .ld-opt[data-lado-opt='compra']", "1"), ("#obGo", "2")])
    page.click("#obGo")
    time.sleep(1.5)
    shot(page, "app_04_tour", None, [])
    # fecha o tour
    for _ in range(14):
        nxt = page.locator(".driver-popover-next-btn")
        if nxt.count() == 0:
            break
        nxt.first.click()
        time.sleep(0.5)
    time.sleep(0.8)
    shot(page, "app_04b_tour_fim", None, [])
    for sel in ("#obDone", ".driver-popover-close-btn"):
        if page.locator(sel).count():
            page.locator(sel).first.click()
            time.sleep(0.6)

    page.evaluate("window.switchTab && window.switchTab('settings')")
    time.sleep(1.5)
    page.locator("#licCard").scroll_into_view_if_needed()
    page.evaluate("document.querySelector('#licCard').scrollIntoView({block:'start'}); window.scrollBy(0,-90)")
    time.sleep(0.8)
    shot(page, "app_05_licenca", "#licCard", [("#licPill", "1"), ("#licCust", "2"), ("#licPaid", "3"), ("#licTeam", "4")], pad=14)
    page.evaluate("document.querySelector('#aiCard').scrollIntoView({block:'center'})")
    time.sleep(0.5)
    shot(page, "app_06_cota", "#aiCard", [], pad=14)

    page.evaluate("document.querySelector('#teamCard').scrollIntoView({block:'start'}); window.scrollBy(0,-90)")
    time.sleep(0.6)
    shot(page, "app_07_equipe", "#teamCard", [("#userName", "1")], pad=14)
    page.evaluate("document.querySelector('#teseCard').scrollIntoView({block:'start'}); window.scrollBy(0,-90)")
    time.sleep(0.6)
    shot(page, "app_08_tese", None, [("#tsPerfis", "1")])

    page.evaluate("window.switchTab && window.switchTab('analyze')")
    time.sleep(1.2)
    page.evaluate("window.scrollTo(0,0)")
    time.sleep(0.5)
    shot(page, "app_09_analise", None, [("#projectName", "1"), ("#dropzone", "2"), ("#analyzeBtn", "3")])
    page.evaluate("window.switchTab && window.switchTab('inicio')")
    time.sleep(1.5)
    shot(page, "app_10_inicio", None, [])
    br.close()

(OUT / "marks_app.json").write_text(json.dumps(MARKS, ensure_ascii=False, indent=1), encoding="utf-8")
print("fim")
