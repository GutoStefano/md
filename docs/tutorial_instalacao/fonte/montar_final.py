# -*- coding: utf-8 -*-
"""Monta a última tela do instalador ("Tudo pronto") a partir da tela real de boas-vindas,
com os textos do MergeDesk_Instalador.iss ([Messages] FinishedHeadingLabel/FinishedLabel e [Run])."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

D = Path(__file__).resolve().parent / "img"
F = r"C:\Windows\Fonts"


def fit(font_file, text, width):
    for s in range(10, 40):
        f = ImageFont.truetype(font_file, s)
        if f.getlength(text) >= width:
            return s
    return 40


bold, reg = F + r"\segoeuib.ttf", F + r"\segoeui.ttf"
print("titulo", fit(bold, "Bem-vindo ao MergeDesk", 277), "texto", fit(reg, "Este instalador baixa a versão mais recente do MergeDesk direto do", 451))

im = Image.open(D / "win_01_boasvindas.png").convert("RGB")
tasks = Image.open(D / "win_02_tarefas.png").convert("RGB")
px = im.load()


def clear(x0, y0, x1, y1, ref_y):
    """Apaga um retângulo copiando, coluna a coluna, a cor de uma linha limpa (o fundo é um degradê suave)."""
    for x in range(x0, x1):
        c = px[x, ref_y]
        for y in range(y0, y1):
            px[x, y] = c


def clear_text(x0, y0, x1, y1, thr=120):
    """Acha as faixas de texto claro e apaga cada uma interpolando, coluna a coluna, o fundo de cima e de baixo."""
    rows = [y for y in range(y0, y1) if any(sum(px[x, y]) / 3 > thr for x in range(x0, x1))]
    bands, cur = [], []
    for y in rows:
        if cur and y - cur[-1] > 2:
            bands.append(cur); cur = []
        cur.append(y)
    if cur:
        bands.append(cur)
    for b in bands:
        top, bot = b[0] - 2, b[-1] + 2
        xs = [x for x in range(x0, x1) if any(sum(px[x, y]) / 3 > thr for y in b)]
        for x in range(min(xs) - 2, max(xs) + 3):
            a, c = px[x, top], px[x, bot]
            for y in range(top + 1, bot):
                t = (y - top) / (bot - top)
                px[x, y] = tuple(int(a[i] + (c[i] - a[i]) * t) for i in range(3))


clear_text(288, 60, 790, 270)
d = ImageDraw.Draw(im)
ts = fit(bold, "Bem-vindo ao MergeDesk", 277)
bs = fit(reg, "Este instalador baixa a versão mais recente do MergeDesk direto do", 451)
ft, fb = ImageFont.truetype(bold, ts), ImageFont.truetype(reg, bs)
d.text((290, 66), "Tudo pronto", font=ft, fill=(255, 255, 255))
y = 125
for line in ["O MergeDesk foi instalado. Abra o app para começar o seu", "teste grátis ou ativar a sua chave de licença."]:
    d.text((290, y), line, font=fb, fill=(230, 232, 236))
    y += 20
y += 22
# caixa marcada copiada da tela real de tarefas
box = tasks.crop((61, 226, 81, 246))
im.paste(box, (290, y))
d.text((318, y - 1), "Abrir o MergeDesk agora", font=fb, fill=(230, 232, 236))
y_check = y
y += 42
d.text((290, y), "Clique em Concluir para sair do instalador.", font=fb, fill=(230, 232, 236))

# botões: "Avançar" vira "Concluir"; "Cancelar" some
btn = im.crop((583, 571, 683, 602))
bp = btn.load()
fill = bp[12, 6]
for x in range(4, 96):
    for yy in range(5, 26):
        bp[x, yy] = fill
bd = ImageDraw.Draw(btn)
fbt = ImageFont.truetype(reg, bs - 1)
w = fbt.getlength("Concluir")
bd.text(((100 - w) / 2, 6), "Concluir", font=fbt, fill=(255, 255, 255))
im.paste(btn, (583 + 113, 571))     # o Concluir fica onde estava o Cancelar
clear(580, 566, 690, 606, 560)
im.save(D / "win_09_concluido.png")
print("ok", y_check)
