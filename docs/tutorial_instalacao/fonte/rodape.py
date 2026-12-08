# -*- coding: utf-8 -*-
"""Põe o rodapé (nome do guia e página) em todas as páginas, menos na capa."""
import sys
import fitz
src, dst = sys.argv[1], sys.argv[2]
d = fitz.open(src)
n = d.page_count
for i, pg in enumerate(d):
    if i == 0:
        continue
    w, h = pg.rect.width, pg.rect.height
    y = h - 8.5 * 72 / 25.4
    cor = (0.48, 0.53, 0.58)
    pg.insert_font(fontname="segoe", fontfile=r"C:\Windows\Fonts\segoeui.ttf")
    pg.insert_text((15 * 72 / 25.4, y), "MergeDesk · Guia de instalação", fontname="segoe", fontsize=7.5, color=cor)
    t = f"{i + 1} / {n}"
    tw = fitz.get_text_length(t, fontname="helv", fontsize=7.5)
    pg.insert_text((w - 15 * 72 / 25.4 - tw, y), t, fontname="segoe", fontsize=7.5, color=cor)
d.set_metadata({"title": "MergeDesk · Guia de instalação", "author": "MergeDesk", "subject": "Como baixar, instalar e configurar o MergeDesk", "creator": "MergeDesk", "producer": "MergeDesk"})
d.save(dst, garbage=3, deflate=True)
print("paginas", n)
