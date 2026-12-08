"""Modelo dos relatórios em PowerPoint editável (Config › Modelo dos relatórios › Abrir no PowerPoint).

O app monta um PowerPoint com o modelo que está na tela (capa da Análise, uma página interna e uma página de
instruções). O cliente troca logo, cores, fonte e textos no PowerPoint e salva; o app lê o arquivo salvo (sozinho,
quando a data do arquivo muda, ou por envio) e devolve um RASCUNHO para a tela. Nada é salvo até "Salvar modelo".
Sem IA: cada parte do design é uma caixa com nome fixo (MD_...), que o PowerPoint mantém ao trocar cor, texto ou
imagem ("Alterar imagem").

Caixas lidas:
  slide 1 (capa)   MD_Capa_Fundo (cor ou imagem de fundo), MD_Logo_Capa, MD_Titulo (texto e fonte), MD_Aviso
  slide 2 (página) MD_Titulo_Pagina (cor dos títulos na capa clara), MD_Destaque (cor de destaque), MD_Logo_Pagina,
                   MD_Nome_Fundo

Desenho livre (precisa do PowerPoint no Windows): cada slide vira imagem e o app escreve por cima só os dados.
  slide 1 e 2      capa e página da Análise (pela posição)
  MD_Pagina_A4     capa dos estudos em A4 (o slide que tem a moldura com esse nome)
  MD_Pagina_A4_Interna         páginas dos relatórios em A4: cada caixa MD_A4P_* é um exemplo de estilo (título,
                               faixa, tabela, citação, indicador...) que sai do desenho; o resto vira o fundo de toda página
  MD_Pagina_A4_Investidores    capa dos relatórios para investidores e clientes (pipeline e processo de venda)
PowerPoint de versão anterior (só 4 slides) ganha os slides novos ao abrir de novo pelo app.
"""
from __future__ import annotations

import base64
import colorsys
import datetime as _dt
import glob
import hashlib
import io
import os
import re
import shutil
import threading
import zipfile
from pathlib import Path

from . import config, modelo

EDITAVEL = config.DATA_DIR / "modelo_editavel"
NOME_ARQUIVO = "Modelo dos relatorios.pptx"
NOME_PADRAO_FUNDO = "Nome do fundo"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
LARG, ALT = 13.333, 7.5                     # polegadas: o mesmo 16:9 do PDF da Análise
MX = 0.77                                   # margem lateral do PDF (73,6 px)
A4_H = 7.1                                  # moldura da capa A4 no slide 3 (em pé, proporção 210 x 297)
A4_W = round(A4_H * 210 / 297, 3)
A4_X, A4_Y = round((LARG - A4_W) / 2, 3), 0.2
A4_MOLDURA = "MD_Pagina_A4"                 # capa dos estudos
A4_INT = "MD_Pagina_A4_Interna"             # páginas dos relatórios em A4
A4_INV = "MD_Pagina_A4_Investidores"        # capa dos relatórios para investidores
PREF_INT = "MD_A4P_"                        # exemplos de estilo da página A4: saem do desenho, o app lê o estilo
A4_PROP = 297 / 210
GERADO = ".gerado"                          # sha1 do último PowerPoint montado do zero pelo app (sem desenho do cliente)
ROTULOS = {A4_MOLDURA: "capa dos estudos", A4_INT: "páginas dos relatórios em A4", A4_INV: "capa para investidores"}


def caminho() -> Path:
    return EDITAVEL / NOME_ARQUIVO


def arquivo_editavel(nome: str) -> Path | None:
    """Para abrir pelo app (rota /api/open) e baixar na web: só o arquivo do modelo editável."""
    p = caminho()
    return p if Path(str(nome or "")).name == NOME_ARQUIVO and p.is_file() else None


def estado() -> dict:
    p = caminho()
    return {"existe": p.is_file(), "mtime": p.stat().st_mtime if p.is_file() else 0, "arquivo": NOME_ARQUIVO}


# ------------------------------------------------------------------ fontes (lista do app e instaladas no Windows)
_SERIFADAS = re.compile(r"garamond|times|georgia|baskerville|caslon|didot|bodoni|playfair|merriweather|minion|cambria|"
                        r"palatino|book antiqua|lora|crimson|tiempos|freight|chronicle|sabon|trajan|constantia|century", re.I)
_DIRETO = [(r"archivo", "archivo"), (r"arial|helvetica|arimo|liberation sans|nimbus sans", "arial"),
           (r"calibri|carlito", "calibri"), (r"segoe", "segoe"), (r"verdana|tahoma", "verdana"), (r"georgia", "georgia"),
           (r"garamond", "garamond"), (r"times|tinos|liberation serif", "times")]
_NOME_DA_LISTA = {"archivo": "Archivo", "arial": "Arial", "calibri": "Calibri", "segoe": "Segoe UI", "verdana": "Verdana",
                  "georgia": "Georgia", "garamond": "Garamond", "times": "Times New Roman"}


def fonte_da_lista(nome: str) -> str | None:
    """id da lista do app para a fonte, ou None quando ela não está na lista."""
    for rx, fid in _DIRETO:
        if re.search(rx, str(nome or ""), re.I):
            return fid
    return None


def parecida(nome: str) -> str:
    return fonte_da_lista(nome) or ("georgia" if _SERIFADAS.search(str(nome or "")) else "arial")


_FONTES_PC: dict | None = None
_lock_fontes = threading.Lock()


def _fontes_instaladas() -> dict:
    """família (minúscula, sem espaços) -> {estilo: arquivo}, das pastas de fontes do Windows. Lido uma vez."""
    global _FONTES_PC
    with _lock_fontes:
        if _FONTES_PC is not None:
            return _FONTES_PC
        from PIL import ImageFont
        pastas = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")]
        if os.environ.get("LOCALAPPDATA"):
            pastas.append(os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Windows", "Fonts"))
        out: dict = {}
        for pasta in pastas:
            for f in glob.glob(os.path.join(pasta, "*.ttf")) + glob.glob(os.path.join(pasta, "*.otf")):
                try:
                    fam, est = ImageFont.truetype(f, 10).getname()
                except Exception:  # noqa: BLE001
                    continue
                out.setdefault(re.sub(r"\s", "", str(fam)).lower(), {})[str(est or "").lower()] = f
        _FONTES_PC = out
        return out


def fonte_instalada(nome: str) -> tuple[str, str | None] | None:
    """(arquivo normal, arquivo negrito ou None) da fonte, se estiver instalada neste computador."""
    if not nome or os.name != "nt":
        return None
    est = _fontes_instaladas().get(re.sub(r"\s", "", nome).lower())
    if not est:
        return None
    normal = next((est[k] for k in ("regular", "normal", "book", "roman", "medium") if k in est), None)
    negrito = next((est[k] for k in ("bold", "semibold", "demibold") if k in est), None)
    return (normal, negrito) if normal else None


def _familia_do_modelo(m: dict) -> str:
    if m.get("fonte") == "propria" and m.get("fonte_arq"):
        try:
            from PIL import ImageFont
            return ImageFont.truetype(io.BytesIO(base64.b64decode(m["fonte_arq"]["b64"])), 10).getname()[0]
        except Exception:  # noqa: BLE001
            return "Arial"
    return _NOME_DA_LISTA.get(m.get("fonte") or "archivo", "Arial")


# ------------------------------------------------------------------ gerar o PowerPoint
def _png_vaga(texto: str, escuro: bool) -> bytes:
    """Imagem "SEU LOGO AQUI" (o cliente troca por Alterar imagem). Sempre os mesmos bytes: o app reconhece."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGBA", (600, 180), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cor = (255, 255, 255, 200) if escuro else (90, 105, 100, 220)
    for x in range(0, 600, 24):
        d.line([(x, 2), (x + 12, 2)], fill=cor, width=4)
        d.line([(x, 177), (x + 12, 177)], fill=cor, width=4)
    for y in range(0, 180, 24):
        d.line([(2, y), (2, y + 12)], fill=cor, width=4)
        d.line([(597, y), (597, y + 12)], fill=cor, width=4)
    try:
        f = ImageFont.load_default(size=42)
    except TypeError:  # Pillow antigo
        f = ImageFont.load_default()
    w = d.textlength(texto, font=f)
    d.text(((600 - w) / 2, 64), texto, font=f, fill=cor)
    o = io.BytesIO()
    im.save(o, "PNG")
    return o.getvalue()


VAGA_ESCURA = None
VAGA_CLARA = None


def _vagas() -> tuple[bytes, bytes]:
    global VAGA_ESCURA, VAGA_CLARA
    if VAGA_ESCURA is None:
        VAGA_ESCURA, VAGA_CLARA = _png_vaga("SEU LOGO AQUI", True), _png_vaga("SEU LOGO AQUI", False)
    return VAGA_ESCURA, VAGA_CLARA


def _rgb(h: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(h.lstrip("#").upper())


def _texto(slide, nome, txt, x, y, w, h, *, tam, cor, familia, negrito=False, caixa_alta=False, espaco=0, alinhar=None):
    from pptx.util import Inches, Pt
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.name = nome
    tf = tb.text_frame
    tf.word_wrap = True
    for lado in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, lado, 0)
    p = tf.paragraphs[0]
    if alinhar:
        p.alignment = alinhar
    r = p.add_run()
    r.text = txt
    r.font.size, r.font.bold, r.font.name = Pt(tam), negrito, familia
    r.font.color.rgb = _rgb(cor)
    rpr = r._r.get_or_add_rPr()
    if caixa_alta:
        rpr.set("cap", "all")                                    # mostra em maiúsculas, mas guarda o texto como foi digitado
    if espaco:
        rpr.set("spc", str(int(espaco)))
    return tb


def _ret(slide, nome, x, y, w, h, cor):
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    s.name = nome
    s.fill.solid()
    s.fill.fore_color.rgb = _rgb(cor)
    s.line.fill.background()
    s.shadow.inherit = False
    return s


def _imagem(slide, nome, png: bytes, x, y, alt_max, larg_max):
    from PIL import Image
    from pptx.util import Inches
    im = Image.open(io.BytesIO(png))
    prop = im.width / max(1, im.height)
    alt = min(alt_max, larg_max / prop)
    pic = slide.shapes.add_picture(io.BytesIO(png), Inches(x), Inches(y), height=Inches(alt))
    pic.name = nome
    return pic


def _png_de(a: dict | None) -> bytes | None:
    """Logo do modelo em PNG (SVG não entra no PowerPoint antigo: fica a vaga para o cliente pôr o PNG)."""
    if not a or a.get("mime") != "image/png":
        return None
    return base64.b64decode(a["b64"])


def _modelo_de(d: dict) -> dict:
    try:
        return modelo.limpar(d)
    except ValueError:                          # rascunho incompleto (ex.: "Fonte própria" sem arquivo): sem a fonte
        try:
            return modelo.limpar({k: v for k, v in d.items() if k not in ("fonte", "fonte_arq", "fonte_arq_negrito", "ppt")})
        except ValueError:
            return modelo.limpar({})


def _sha(b: bytes) -> str:
    return hashlib.sha1(b).hexdigest()


def _lido_em(d: dict) -> float:
    try:
        return _dt.datetime.fromisoformat(str((d.get("ppt") or {}).get("lido_em") or "")).timestamp()
    except (ValueError, TypeError, AttributeError):
        return 0.0


AVISOS_GERAR: list[str] = []                    # o que o último gerar() mudou no PowerPoint do cliente (para a tela)


def gerar(d: dict, recomecar: bool = False) -> Path:
    """Monta o PowerPoint com o modelo da tela. Nunca perde desenho do cliente: se o arquivo do disco foi editado (e
    é mais novo que a última leitura), abre esse; senão o desenho já lido (ppt.pptx); senão monta do zero com as cores
    da tela. PowerPoint de versão anterior ganha os slides novos. `recomecar` monta um novo do zero. Se o arquivo
    estiver aberto no PowerPoint, fica o que já existe."""
    d = d if isinstance(d, dict) else {}
    AVISOS_GERAR.clear()
    destino = caminho()
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name("~gerando.pptx")
    marca = destino.with_name(GERADO)
    fonte = None
    if isinstance(d.get("ppt"), dict) and d["ppt"].get("pptx"):
        try:
            fonte = base64.b64decode(d["ppt"]["pptx"])
            fonte = fonte if fonte[:2] == b"PK" else None
        except Exception:  # noqa: BLE001
            fonte = None
    base = None
    if not recomecar:
        try:
            disco = destino.read_bytes() if destino.is_file() else None
        except OSError:
            disco = None
        gerado = marca.read_text(encoding="utf-8").strip() if marca.is_file() else ""
        editado = bool(disco) and _sha(disco) != gerado            # o cliente salvou no PowerPoint depois do app
        if disco and editado and (not fonte or (destino.stat().st_mtime > _lido_em(d) + 1 and _sha(disco) != _sha(fonte))):
            base = disco                                           # edição que o app ainda não leu: fica
        elif fonte:
            base = fonte
    m = _modelo_de(d)
    if base:
        try:
            from pptx import Presentation
            prs = Presentation(io.BytesIO(base))
            msgs = _atualizar(prs, m)
            if msgs or base is not disco:
                prs.save(str(tmp))
                if not _trocar(tmp, destino) and msgs:
                    msgs = ["O PowerPoint do modelo está aberto: feche o arquivo e clique de novo em Abrir no PowerPoint "
                            "para ganhar os slides novos."]
            AVISOS_GERAR.extend(msgs)
            marca.unlink(missing_ok=True)                          # é desenho do cliente: nunca é trocado sem pedir
            return destino
        except Exception:  # noqa: BLE001 — arquivo estragado: monta um novo
            tmp.unlink(missing_ok=True)
            AVISOS_GERAR.clear()
    prs = _montar(m)
    prs.save(str(tmp))
    novo = tmp.read_bytes()
    if _trocar(tmp, destino):
        marca.write_text(_sha(novo), encoding="utf-8")
    return destino


_PALAVRAS = ("textotextotexto", "textotexto", "textotextotextotexto", "texto", "textotextotexto", "textotexto",
             "textotextotexto")


def textos(n: int) -> str:
    """Texto de exemplo ("textotexto…"): mostra onde vai texto, sem parecer conteúdo de verdade nem uma faixa."""
    return " ".join(_PALAVRAS[i % len(_PALAVRAS)] for i in range(max(1, n)))


def _layout_branco(prs):
    """O layout sem caixas prontas ("Em branco"); se o arquivo não tiver, o com menos caixas."""
    return min(prs.slide_layouts, key=lambda lay: len(lay.placeholders))


def _renumerar(prs) -> None:
    """slide1.xml, slide2.xml… na ordem: o python-pptx dá ao slide novo o nº (quantidade + 1), que repete o nome de
    um slide que já existe quando o arquivo teve slides apagados (e o PowerPoint perde um dos dois)."""
    prs.part.rename_slide_parts([el.rId for el in prs.slides._sldIdLst])


def _novo_slide(prs):
    _renumerar(prs)
    s = prs.slides.add_slide(_layout_branco(prs))
    for ph in list(s.placeholders):
        ph._element.getparent().remove(ph._element)
    return s


def _cores_a4(m: dict) -> dict:
    """As cores das páginas em A4 (as mesmas do templates/report.html com o modelo)."""
    c = modelo.paleta(m)
    prop = modelo.cores_proprias(m)
    ink = c["tinta"] if prop else "#2E3A44"
    ink2 = c["ink2"] if prop else "#4C5F6B"
    return {"ink": ink, "ink2": ink2, "acc": c["verde"] if prop else ink2, "mut": "#7E939C", "line": "#DDE4E1",
            "surface": "#EEF1EF"}


def _montar(m: dict):
    """O PowerPoint do zero, com o modelo da tela."""
    from pptx import Presentation
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches
    c = modelo.paleta(m)
    fam = _familia_do_modelo(m)
    clara = m.get("estilo_capa") == "clara"
    vaga_esc, vaga_cla = _vagas()
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(LARG), Inches(ALT)
    hoje = _dt.date.today().strftime("%d/%m/%Y")

    # 1) capa da Análise
    s1 = _novo_slide(prs)
    _ret(s1, "MD_Capa_Fundo", 0, 0, LARG, ALT, "#FFFFFF" if clara else m["cor_principal"])
    if clara:
        _ret(s1, "MD_Capa_Faixa", 0, 0, 0.19, ALT, m["cor_principal"])
    if m.get("capa_analise"):                   # a arte que já está no modelo entra no PowerPoint
        arte = s1.shapes.add_picture(io.BytesIO(base64.b64decode(m["capa_analise"]["b64"])), 0, 0, Inches(LARG), Inches(ALT))
        arte.name = "MD_Capa_Imagem"
    escura = not clara and modelo.lum(m["cor_principal"]) < 0.4
    if not m.get("capa_analise"):
        logo_capa = _png_de(m.get("logo_claro")) if escura and m.get("logo_claro") else _png_de(m.get("logo"))
        _imagem(s1, "MD_Logo_Capa", logo_capa or (vaga_esc if escura else vaga_cla), MX, 0.67, 0.875, 3.3)
    tt = c["tinta"] if clara else c["capa_txt"]
    nm = c["verde"] if clara else c["capa_nm"]
    ft = "#7C8D86" if clara else c["capa_ft"]
    _texto(s1, "MD_Empresa", "Nome da empresa analisada", MX, 3.1, 10, 0.45, tam=19.5, cor=nm, familia=fam,
           caixa_alta=True, espaco=500)
    _texto(s1, "MD_Titulo", m["titulo_analise"], MX, 3.65, 9.4, 1.9, tam=54, cor=tt, familia=fam)
    _ret(s1, "MD_Linha", MX, 6.56, LARG - 2 * MX, 0.012, "#DFE6E2" if clara else c["capa_rg"])
    _texto(s1, "MD_Aviso", m["aviso"], MX, 6.75, 7, 0.35, tam=13, cor=ft, familia=fam, caixa_alta=True, espaco=200)
    _texto(s1, "MD_Data", hoje, LARG - MX - 3, 6.75, 3, 0.35, tam=13, cor=ft, familia=fam, espaco=200, alinhar=PP_ALIGN.RIGHT)
    s1.notes_slide.notes_text_frame.text = (
        "Capa da Análise. Mude o que quiser: cores, imagens, formas, textos, fonte e o lugar de cada coisa. O app usa o slide "
        "como está e escreve por cima só o nome da empresa e a data, nas caixas e no estilo delas.")

    # 2) página da Análise
    s2 = _novo_slide(prs)
    _texto(s2, "MD_Topo", m["titulo_analise"], MX, 0.5, 8, 0.3, tam=12, cor=c["verde"], familia=fam, caixa_alta=True, espaco=300)
    _texto(s2, "MD_Topo_Empresa", "Nome da empresa analisada", LARG - MX - 4, 0.5, 4, 0.3, tam=12, cor="#7C8D86",
           familia=fam, caixa_alta=True, espaco=150, alinhar=PP_ALIGN.RIGHT)
    _ret(s2, "MD_Regua", MX, 0.8, LARG - 2 * MX, 0.01, "#DFE6E2")
    _texto(s2, "MD_Titulo_Pagina", "1. Investment Thesis", MX, 1.0, 11, 0.6, tam=30, cor=c["tinta"], familia=fam, negrito=True)
    _ret(s2, "MD_Destaque", MX, 1.72, 1.6, 0.05, m["cor_destaque"])
    _area(s2, "MD_Area_Conteudo", MX, 1.79, LARG - 2 * MX, 4.83,
          "Área do texto do relatório: mova e mude o tamanho à vontade (esta caixa não aparece no PDF)",
          exemplo=[textos(n) for n in (11, 9, 10, 8)])
    _ret(s2, "MD_Regua_Rodape", MX, 6.76, LARG - 2 * MX, 0.01, "#EDF1EF")
    _imagem(s2, "MD_Logo_Pagina", _png_de(m.get("logo")) or vaga_cla, MX, 6.86, 0.3, 1.6)
    _texto(s2, "MD_Nome_Fundo", m.get("nome") or NOME_PADRAO_FUNDO, MX + 1.8, 6.9, 6, 0.3, tam=11, cor="#9AAAA3", familia=fam)
    _texto(s2, "MD_Numero", "02", LARG - MX - 1, 6.9, 1, 0.3, tam=12, cor="#9AAAA3", familia=fam, alinhar=PP_ALIGN.RIGHT)
    s2.notes_slide.notes_text_frame.text = (
        "Página da Análise (vale para todas). O app escreve por cima o título da seção, o nome da empresa no topo e o número "
        "da página, e põe o texto do relatório dentro da área tracejada. Todo o resto sai como você desenhar.")

    # 3) capa dos estudos em A4, 4) páginas dos relatórios em A4, 5) capa dos relatórios para investidores
    _slide_capa_a4(_novo_slide(prs), m, A4_MOLDURA)
    _slide_pagina_a4(_novo_slide(prs), m)
    _slide_capa_a4(_novo_slide(prs), m, A4_INV)
    _slide_instrucoes(_novo_slide(prs))
    return prs


_CAPAS_A4 = {
    A4_MOLDURA: ("Estudo setorial", "Título do relatório", "Subtítulo do relatório", "Explicacao_A4",
                 "Capa dos estudos em A4 (em pé): estudo setorial, diagnóstico de venda e os outros relatórios em A4. "
                 "Desenhe dentro da página; o que ficar fora dela não entra."),
    A4_INV: ("Relatório para investidores", "Pipeline de deals", "Período do relatório", "Explicacao_A4I",
             "Capa dos relatórios para investidores e clientes: o relatório do pipeline e o do processo de venda. "
             "Começa igual à capa dos estudos; mude se quiser uma capa diferente. Desenhe dentro da página."),
}


def _slide_capa_a4(s, m: dict, moldura: str) -> None:
    """Capa em A4 (em pé) dentro da moldura: a dos estudos ou a dos relatórios para investidores."""
    from pptx.enum.text import PP_ALIGN
    c = modelo.paleta(m)
    fam = _familia_do_modelo(m)
    clara = m.get("estilo_capa") == "clara"
    escura = not clara and modelo.lum(m["cor_principal"]) < 0.4
    vaga_esc, vaga_cla = _vagas()
    hoje = _dt.date.today().strftime("%d/%m/%Y")
    tipo, titulo, sub, nome_exp, explicacao = _CAPAS_A4[moldura]
    _travar(_ret(s, "Fora_da_pagina", 0, 0, LARG, ALT, "#E4E8E6"), selecionar=False)
    _travar(_texto(s, nome_exp, explicacao, 0.35, 0.4, 3.4, 2.6, tam=12, cor="#5C6B66", familia="Arial"))
    fx, fy, fw, fh = A4_X, A4_Y, A4_W, A4_H
    _travar(_ret(s, moldura, fx, fy, fw, fh, m["cor_principal"] if escura else "#F6F4EE"))
    k = fw / 8.27                                # tamanho da letra na moldura (A4 de verdade tem 8,27 pol de largura)
    t4 = c["capa_txt"] if escura else c["tinta"]
    s4 = c["capa_ft"] if escura else "#7E939C"
    logo_a4 = _png_de(m.get("logo_claro")) if escura and m.get("logo_claro") else _png_de(m.get("logo"))
    _imagem(s, "MD_A4_Logo", logo_a4 or (vaga_esc if escura else vaga_cla), fx + fw / 2 - 0.75, fy + 1.55, 0.5, 1.5)
    _texto(s, "MD_A4_Tipo", tipo, fx + 0.3, fy + 2.35, fw - 0.6, 0.25, tam=11.5 * k, cor=s4, familia=fam,
           caixa_alta=True, espaco=300, alinhar=PP_ALIGN.CENTER)
    _texto(s, "MD_A4_Titulo", titulo, fx + 0.3, fy + 2.7, fw - 0.6, 0.9, tam=32 * k, cor=t4, familia=fam,
           alinhar=PP_ALIGN.CENTER)
    _ret(s, "MD_A4_Linha", fx + fw / 2 - 0.19, fy + 3.72, 0.38, 0.025, m["cor_destaque"])
    _texto(s, "MD_A4_Subtitulo", sub, fx + 0.3, fy + 3.95, fw - 0.6, 0.3, tam=12.5 * k, cor=s4,
           familia=fam, alinhar=PP_ALIGN.CENTER)
    _texto(s, "MD_A4_Data", "Data: " + hoje, fx + 0.3, fy + fh - 1.25, fw - 0.6, 0.22, tam=10.5 * k, cor=s4, familia=fam,
           alinhar=PP_ALIGN.CENTER)
    _texto(s, "MD_A4_Preparado", "Preparado por " + (m.get("nome") or NOME_PADRAO_FUNDO), fx + 0.3, fy + fh - 1.0, fw - 0.6,
           0.22, tam=10.5 * k, cor=s4, familia=fam, alinhar=PP_ALIGN.CENTER)
    _texto(s, "MD_A4_Aviso", m["aviso"], fx + 0.3, fy + fh - 0.62, fw - 0.6, 0.22, tam=9 * k, cor=s4, familia=fam,
           caixa_alta=True, espaco=200, alinhar=PP_ALIGN.CENTER)
    s.notes_slide.notes_text_frame.text = (
        ("Capa dos relatórios para investidores e clientes (relatório do pipeline e do processo de venda). "
         if moldura == A4_INV else "Capa dos estudos em A4. ")
        + "O app escreve por cima o tipo do relatório, o título, o subtítulo e a data, nas caixas e no estilo delas. "
          "Todo o resto dentro da página sai como você desenhar.")


def _slide_pagina_a4(s, m: dict) -> None:
    """Páginas dos relatórios em A4: cada exemplo na área tracejada dita o estilo do elemento (MD_A4P_*); o que
    ficar fora deles (faixas, logo, régua do rodapé) é o fundo de toda página. Medidas em mm da folha A4."""
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    fx, fy, fw, fh = A4_X, A4_Y, A4_W, A4_H
    u = fw / 210                                 # polegadas por mm da folha
    k = fw / 8.27                                # tamanho da letra
    X = lambda mm: fx + mm * u                   # noqa: E731
    Y = lambda mm: fy + mm * u                   # noqa: E731
    cr = _cores_a4(m)
    fam = _familia_do_modelo(m)
    f_tit, f_txt = ("Fraunces", "Manrope") if (m.get("fonte") or "archivo") == "archivo" else (fam, fam)
    _travar(_ret(s, "Fora_da_pagina", 0, 0, LARG, ALT, "#E4E8E6"), selecionar=False)
    _travar(_texto(s, "Explicacao_A4P",
                   "Páginas dos relatórios em A4: estudos, relatórios para investidores e diagnóstico de venda. Cada "
                   "exemplo dentro da área tracejada dita o estilo daquele elemento em todo o relatório: mude a fonte, o "
                   "tamanho, a cor e o fundo. O que você desenhar fora da área (faixas, logo, rodapé) se repete em todas "
                   "as páginas.", 0.35, 0.4, 3.4, 3.8, tam=12, cor="#5C6B66", familia="Arial"))
    _travar(_ret(s, A4_INT, fx, fy, fw, fh, "#FFFFFF"))
    _area(s, "MD_A4P_Area", X(14), Y(20), 182 * u, 253 * u, "Área do texto (não aparece no PDF)", tam=8,
          ancora=MSO_ANCHOR.BOTTOM)
    t = dict(familia=f_txt)
    _texto(s, "MD_A4P_Titulo", "Visão geral do setor", X(14), Y(23), 182 * u, 9 * u, tam=19 * k, cor=cr["ink"],
           familia=f_tit, negrito=True)
    _texto(s, "MD_A4P_Texto", textos(13), X(14), Y(34), 182 * u, 12 * u, tam=10.5 * k, cor=cr["ink"],
           alinhar=PP_ALIGN.JUSTIFY, **t)
    _caixa(s, "MD_A4P_Faixa", X(14), Y(49), 182 * u, 11 * u, "Tamanho do mercado", tam=15 * k, cor="#FFFFFF",
           familia=f_tit, negrito=True, grad=(cr["ink"], cr["ink2"], 45), raio=6 / 3.78 * u, ins=(5 * u, 0, 5 * u, 0))
    _caixa(s, "MD_A4P_Tabela_Cabecalho", X(14), Y(64), 182 * u, 7 * u, "Indicador", tam=9 * k, cor="#FFFFFF",
           negrito=True, fundo=cr["ink"], ins=(3 * u, 0, 3 * u, 0), **t)
    _caixa(s, "MD_A4P_Tabela_Linha", X(14), Y(71), 182 * u, 7 * u, textos(1), tam=9 * k, cor=cr["ink"],
           fundo="#FFFFFF", linha=cr["line"], ins=(3 * u, 0, 3 * u, 0), **t)
    _caixa(s, "MD_A4P_Tabela_Linha_Alternada", X(14), Y(78), 182 * u, 7 * u, textos(2), tam=9 * k,
           cor=cr["ink"], fundo=cr["surface"], ins=(3 * u, 0, 3 * u, 0), **t)
    for i, (y, a, b, cor, neg) in enumerate(((64, "2024", "2025", "#FFFFFF", True), (71, "12,4", "13,9", cr["ink"], False),
                                              (78, "8.120", "8.430", cr["ink"], False))):
        for j, (x, v) in enumerate(((140, a), (170, b))):
            _caixa(s, f"MD_A4P_Exemplo_t{i}{j}", X(x), Y(y), 23 * u, 7 * u, v, tam=9 * k, cor=cor, negrito=neg,
                   alinhar=PP_ALIGN.RIGHT, ins=(0, 0, 0, 0), **t)
    _ret(s, "MD_A4P_Subtitulo_Barra", X(14), Y(90), 0.8 * u, 6 * u, cr["acc"])
    _caixa(s, "MD_A4P_Subtitulo", X(17.6), Y(90), 178 * u, 6 * u, "Principais tendências", tam=12 * k, cor=cr["ink"],
           negrito=True, ins=(0, 0, 0, 0), **t)
    lista = _texto(s, "MD_A4P_Lista", "•  " + textos(6), X(14), Y(99),
                   182 * u, 11 * u, tam=10.5 * k, cor=cr["ink"], **t)
    _mais_linha(lista, "•  " + textos(5))
    _ret(s, "MD_A4P_Citacao_Barra", X(14), Y(114), 0.8 * u, 10 * u, cr["acc"])
    _caixa(s, "MD_A4P_Citacao", X(14.8), Y(114), 181.2 * u, 10 * u, textos(8),
           tam=10.5 * k, cor=cr["ink2"], fundo=cr["surface"], ins=(5 * u, 0, 5 * u, 0), **t)
    larg = (182 - 2 * 2.6) / 3
    for i, (v, r) in enumerate((("42", textos(1)), ("18", textos(2)), ("3", textos(1)))):
        x = 14 + i * (larg + 2.6)
        _caixa(s, "MD_A4P_Indicador" if i == 0 else f"MD_A4P_Exemplo_k{i}", X(x), Y(129), larg * u, 18 * u, v, tam=19 * k,
               cor=cr["ink"], familia=f_tit, negrito=True, fundo=cr["surface"], linha=cr["line"], raio=6 / 3.78 * u,
               alinhar=PP_ALIGN.CENTER, ancora=MSO_ANCHOR.TOP, ins=(0, 3.2 * u, 0, 0))
        _caixa(s, "MD_A4P_Indicador_Rotulo" if i == 0 else f"MD_A4P_Exemplo_r{i}", X(x), Y(140), larg * u, 5 * u, r,
               tam=8.2 * k, cor=cr["mut"], alinhar=PP_ALIGN.CENTER, ins=(0, 0, 0, 0), **t)
    _caixa(s, "MD_A4P_Exemplo_bl", X(14), Y(152), 30 * u, 6.5 * u, textos(1), tam=9.5 * k, cor=cr["ink"], negrito=True,
           ins=(0, 0, 0, 0), **t)
    _caixa(s, "MD_A4P_Exemplo_bt", X(47), Y(152), 100 * u, 6.5 * u, "", fundo=cr["surface"], raio=4 / 3.78 * u)
    _caixa(s, "MD_A4P_Grafico", X(47), Y(152), 70 * u, 6.5 * u, "", grad=(cr["ink"], cr["mut"], 0), raio=4 / 3.78 * u)
    _caixa(s, "MD_A4P_Exemplo_bn", X(150), Y(152), 12 * u, 6.5 * u, "42", tam=10 * k, cor=cr["ink"], negrito=True,
           alinhar=PP_ALIGN.RIGHT, ins=(0, 0, 0, 0), **t)
    _caixa(s, "MD_A4P_Exemplo_bd", X(165), Y(152), 31 * u, 6.5 * u, textos(1), tam=8.3 * k, cor=cr["mut"],
           ins=(0, 0, 0, 0), **t)
    _ret(s, "Regua_Rodape_A4", X(14), Y(273), 182 * u, 0.26 * u, cr["line"])     # fica no fundo de toda página
    _texto(s, "MD_A4P_Rodape", (m.get("nome") or NOME_PADRAO_FUNDO) + " · Estudo setorial — Título do relatório",
           X(14), Y(275), 120 * u, 4 * u, tam=7 * k, cor=cr["mut"], **t)
    _texto(s, "MD_A4P_Numero", f"{m['aviso']} · 2", X(136), Y(275), 60 * u, 4 * u, tam=7 * k, cor=cr["mut"],
           alinhar=PP_ALIGN.RIGHT, **t)
    for y, txt in ((23, "Título"), (34, "Texto"), (49, "Faixa de seção"), (64, "Tabela: cabeçalho e linhas"),
                   (90, "Subtítulo"), (99, "Lista"), (114, "Citação"), (129, "Indicadores"), (152, "Gráfico de barras"),
                   (273, "Rodapé e número da página")):
        _travar(_texto(s, "Rotulo_" + txt.split(":")[0].replace(" ", "_"), "← " + txt, fx + fw + 0.15, Y(y), 2.6, 0.25,
                       tam=10, cor="#5C6B66", familia="Arial"))
    s.notes_slide.notes_text_frame.text = (
        "Páginas dos relatórios em A4. Os exemplos na área tracejada (título, texto, faixa, tabela, subtítulo, lista, "
        "citação, indicadores e gráfico) ditam o estilo de cada elemento: o app tira os exemplos e usa a fonte, o tamanho, "
        "a cor e o fundo de cada um. O rodapé recebe o nome do fundo e do relatório; a caixa do número recebe o número da "
        "página. Todo o resto da página sai igual em todas as páginas.")


def _slide_instrucoes(s) -> None:
    _texto(s, "Instrucoes_Titulo", "Como editar este modelo", MX, 0.55, 11, 0.6, tam=28, cor="#0F1F1A", familia="Arial", negrito=True)
    passos = [
        "Os 5 primeiros slides são o desenho dos relatórios: capa e página da Análise, capa dos estudos em A4, páginas "
        "dos relatórios em A4 e capa dos relatórios para investidores.",
        "Mude o que quiser: cores, fontes, imagens, formas, textos e o lugar e o tamanho de cada coisa. O PDF sai igual ao slide.",
        "O app só escreve por cima das caixas com os dados de cada relatório: nome da empresa, data, título da seção, "
        "número da página, tipo, título e subtítulo do relatório. Pode mover e mudar fonte, cor e tamanho; não apague.",
        "Nas páginas em A4, cada exemplo dentro da área tracejada (título, faixa, tabela, citação, indicador) dita o "
        "estilo daquele elemento em todo o relatório.",
        "As áreas tracejadas são onde entra o texto: mova e mude o tamanho; elas não aparecem no PDF.",
        "Logo: clique com o botão direito no logo › Alterar imagem.",
        "Salve (Ctrl+S). O MergeDesk lê o arquivo e mostra a prévia; depois clique em Salvar modelo no app.",
        "Este slide não entra nos relatórios.",
    ]
    for i, t in enumerate(passos):
        _texto(s, f"Instrucoes_{i + 1}", f"{i + 1}. {t}" if i < len(passos) - 1 else t, MX, 1.35 + i * 0.72, 11.8, 0.62,
               tam=15, cor="#27352F", familia="Arial")


def _trocar(tmp: Path, destino: Path) -> bool:
    try:
        tmp.replace(destino)
        return True
    except PermissionError:                     # aberto no PowerPoint: fica o que o cliente está editando
        tmp.unlink(missing_ok=True)
        return False


def _area(slide, nome, x, y, w, h, texto, tam=14, ancora=None, exemplo=None):
    """Caixa tracejada da área do texto (só no PowerPoint: o app tira antes de desenhar). exemplo: linhas de
    "textotexto…" no alto da área, para mostrar que ali vai texto."""
    from pptx.dml.color import RGBColor
    from pptx.enum.dml import MSO_LINE_DASH_STYLE
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    s.name = nome
    s.fill.background()
    s.line.color.rgb = RGBColor(0x9A, 0xAA, 0xA3)
    s.line.width = Pt(1.25)
    s.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    s.shadow.inherit = False
    tf = s.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP if exemplo else (ancora or MSO_ANCHOR.MIDDLE)
    p = tf.paragraphs[0]
    for linha in exemplo or []:
        p.alignment = PP_ALIGN.LEFT
        p.space_after = Pt(6)
        r = p.add_run()
        r.text = "•  " + linha
        r.font.size, r.font.name = Pt(tam), "Arial"
        r.font.color.rgb = RGBColor(0xB4, 0xC0, 0xBB)
        p = tf.add_paragraph()
    if exemplo:
        p.space_before = Pt(10)
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = texto
    r.font.size, r.font.name = Pt(tam), "Arial"
    r.font.color.rgb = RGBColor(0x9A, 0xAA, 0xA3)
    return s


def _caixa(slide, nome, x, y, w, h, texto, *, tam=10, cor="#000000", familia="Arial", negrito=False, fundo=None, grad=None,
           linha=None, raio=0.0, alinhar=None, ancora=None, ins=(0, 0, 0, 0)):
    """Forma com texto (faixa, cabeçalho da tabela, citação, indicador): fundo, borda, cantos e o estilo do texto."""
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt
    sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if raio else MSO_SHAPE.RECTANGLE,
                                Inches(x), Inches(y), Inches(w), Inches(h))
    sh.name = nome
    sh.shadow.inherit = False
    if raio:
        sh.adjustments[0] = min(0.5, raio / max(0.001, min(w, h)))
    if grad:
        sh.fill.gradient()
        st = sh.fill.gradient_stops
        st[0].color.rgb, st[1].color.rgb = _rgb(grad[0]), _rgb(grad[1])
        st[0].position, st[1].position = 0.0, 1.0
        lin = sh._element.spPr.find(f"{_A}gradFill/{_A}lin")
        if lin is not None:
            lin.set("ang", str(int(grad[2] * 60000)))            # graus no sentido do relógio (0 = da esquerda para a direita)
    elif fundo:
        sh.fill.solid()
        sh.fill.fore_color.rgb = _rgb(fundo)
    else:
        sh.fill.background()
    if linha:
        sh.line.color.rgb = _rgb(linha)
        sh.line.width = Pt(0.75)
    else:
        sh.line.fill.background()
    tf = sh.text_frame
    tf.word_wrap = True
    tf.margin_left, tf.margin_top, tf.margin_right, tf.margin_bottom = (Inches(v) for v in ins)
    tf.vertical_anchor = ancora or MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = alinhar if alinhar is not None else PP_ALIGN.LEFT      # forma vem centralizada; o relatório é à esquerda
    if texto:
        r = p.add_run()
        r.text = texto
        r.font.size, r.font.bold, r.font.name = Pt(tam), negrito, familia
        r.font.color.rgb = _rgb(cor)
    return sh


def _mais_linha(tb, texto: str) -> None:
    """Mais um parágrafo na caixa, com o mesmo estilo do primeiro."""
    import copy
    tf = tb.text_frame
    p = tf.add_paragraph()
    p0 = tf.paragraphs[0]
    if p0._p.find(_A + "pPr") is not None:
        p._p.insert(0, copy.deepcopy(p0._p.find(_A + "pPr")))
    r = p.add_run()
    r.text = texto
    rpr0 = p0.runs[0]._r.find(_A + "rPr") if p0.runs else None
    if rpr0 is not None:
        velho = r._r.find(_A + "rPr")
        if velho is not None:
            r._r.remove(velho)
        r._r.insert(0, copy.deepcopy(rpr0))


def _travar(sh, selecionar: bool = True):
    """Trava a forma (não move, não muda de tamanho nem gira; a cor dá para mudar). O PowerPoint respeita."""
    from lxml import etree
    c = sh._element.find(f"{_P}nvSpPr/{_P}cNvSpPr")
    if c is None:
        return sh
    lk = c.find(_A + "spLocks")
    if lk is None:
        lk = etree.Element(_A + "spLocks")
        c.insert(0, lk)
    for k in ("noMove", "noResize", "noRot", "noChangeAspect"):
        lk.set(k, "1")
    if not selecionar:
        lk.set("noSelect", "1")
    return sh


# ------------------------------------------------------------------ PowerPoint de versão anterior: slides novos
def _todas(slide) -> list:
    """Todas as formas do slide, inclusive dentro de grupos."""
    out = []

    def andar(shapes):
        for sh in shapes:
            out.append(sh)
            if sh.shape_type == 6:
                andar(sh.shapes)
    andar(slide.shapes)
    return out


def _achar(slides, nome: str) -> int | None:
    """Índice do slide que tem uma forma com esse nome."""
    for i, s in enumerate(slides):
        if any(sh.name == nome for sh in _todas(s)):
            return i
    return None


def _moldura(slide, nome: str):
    """A moldura da página (a maior forma com o nome: cópias menores dela são desenho do cliente)."""
    c = [sh for sh in slide.shapes if sh.name == nome]
    return max(c, key=lambda sh: (sh.width or 0) * (sh.height or 0)) if c else None


def _endireitar(mol, alt_slide: int) -> bool:
    """A página que foi esticada ou encolhida volta ao formato A4 (mesma largura e centro; cabe no slide)."""
    if not mol.width or abs((mol.height / mol.width) / A4_PROP - 1) <= 0.03:
        return False
    cx = mol.left + mol.width / 2
    h = mol.width * A4_PROP
    lim = alt_slide * (A4_H / ALT)
    if h > lim:
        h = lim
    w = h / A4_PROP
    mol.width, mol.height = int(w), int(h)
    mol.left, mol.top = int(cx - w / 2), int((alt_slide - h) / 2)
    return True


def _duplicar(prs, origem):
    """Cópia do slide no fim da apresentação (formas, imagens e fundo)."""
    import copy
    _renumerar(prs)
    novo = prs.slides.add_slide(origem.slide_layout)
    for ph in list(novo.shapes):
        ph._element.getparent().remove(ph._element)
    mapa = {}
    for rid, rel in origem.part.rels.items():
        if rel.reltype.endswith("/slideLayout") or rel.reltype.endswith("/notesSlide"):
            continue
        try:
            mapa[rid] = (novo.part.relate_to(rel.target_ref, rel.reltype, is_external=True) if rel.is_external
                         else novo.part.relate_to(rel.target_part, rel.reltype))
        except Exception:  # noqa: BLE001
            continue
    arvore = novo.shapes._spTree
    for el in origem.shapes._spTree:
        if el.tag in (f"{_P}nvGrpSpPr", f"{_P}grpSpPr"):
            continue
        arvore.append(copy.deepcopy(el))
    novos = [arvore]
    bg = origem._element.find(f"{_P}cSld/{_P}bg")
    if bg is not None:
        bg2 = copy.deepcopy(bg)
        novo._element.find(f"{_P}cSld").insert(0, bg2)
        novos.append(bg2)
    for raiz in novos:
        for el in raiz.iter():
            for att, v in list(el.attrib.items()):
                if att.startswith(_R) and v in mapa:
                    el.set(att, mapa[v])
    return novo


def _trocar_texto(sh, texto: str) -> None:
    """Troca o texto da caixa mantendo o estilo do primeiro trecho."""
    tf = sh.text_frame
    ps = tf.paragraphs
    for p in ps[1:]:
        p._p.getparent().remove(p._p)
    runs = ps[0].runs
    if not runs:
        ps[0].add_run().text = texto
        return
    runs[0].text = texto
    for r in runs[1:]:
        r._r.getparent().remove(r._r)


def _atualizar(prs, m: dict) -> list[str]:
    """PowerPoint feito numa versão anterior: ganha as páginas em A4 e a capa para investidores (cópia da capa dos
    estudos, com o desenho do cliente), as instruções novas, e a página A4 que foi esticada volta ao formato certo."""
    msgs = []
    slides = list(prs.slides)
    i_a4, i_int, i_inv = _achar(slides, A4_MOLDURA), _achar(slides, A4_INT), _achar(slides, A4_INV)
    novos = []
    if i_int is None:
        s = _novo_slide(prs)
        _slide_pagina_a4(s, m)
        novos.append(s)
    if i_inv is None:
        if i_a4 is not None:
            s = _duplicar(prs, slides[i_a4])
            mol = _moldura(s, A4_MOLDURA)
            if mol is not None:
                mol.name = A4_INV
            for sh in s.shapes:
                if sh.name == A4_MOLDURA:
                    sh.name = "Desenho copiado"
            f = {sh.name: sh for sh in s.shapes}
            if "MD_A4_Tipo" in f and f["MD_A4_Tipo"].has_text_frame:
                _trocar_texto(f["MD_A4_Tipo"], _CAPAS_A4[A4_INV][0])
            if "Explicacao_A4" in f and f["Explicacao_A4"].has_text_frame:
                f["Explicacao_A4"].name = _CAPAS_A4[A4_INV][3]
                _trocar_texto(f["Explicacao_A4"], _CAPAS_A4[A4_INV][4])
        else:
            s = _novo_slide(prs)
            _slide_capa_a4(s, m, A4_INV)
        novos.append(s)
    lista = prs.slides._sldIdLst
    if novos:
        ids = list(lista)
        ref = ids[i_a4] if i_a4 is not None and i_a4 < len(ids) - len(novos) else None
        for s in novos:                                            # logo depois da capa dos estudos, na ordem
            el = next(x for x in lista if prs.slides.get(int(x.get("id"))) is s)
            lista.remove(el)
            if ref is not None:
                ref.addnext(el)
                ref = el
            else:
                lista.append(el)
        i_ins = _achar(list(prs.slides), "Instrucoes_Titulo")
        if i_ins is not None:                                      # instruções novas, no fim
            el = list(lista)[i_ins]
            prs.part.drop_rel(el.rId)
            lista.remove(el)
            _slide_instrucoes(_novo_slide(prs))
        msgs.append("O PowerPoint ganhou slides novos: as páginas dos relatórios em A4 e a capa dos relatórios para "
                    "investidores" + (" (começa igual à sua capa dos estudos)" if i_inv is None and i_a4 is not None else "")
                    + ". Edite e salve.")
    alt = prs.slide_height
    for nome in (A4_MOLDURA, A4_INT, A4_INV):
        i = _achar(list(prs.slides), nome)
        mol = _moldura(list(prs.slides)[i], nome) if i is not None else None
        if mol is None:
            continue
        if _endireitar(mol, alt):
            msgs.append(f"A página do slide “{ROTULOS[nome]}” tinha sido esticada ou encolhida: voltou ao formato A4. "
                        "Confira se o desenho dentro dela continua no lugar.")
        _travar(mol)
    if novos:
        _renumerar(prs)
    return msgs


# ------------------------------------------------------------------ ler o PowerPoint salvo
def _tema(z: zipfile.ZipFile) -> tuple[dict, dict]:
    from lxml import etree
    nomes = sorted(n for n in z.namelist() if re.match(r"ppt/theme/theme\d+\.xml$", n))
    cores, fontes = {}, {}
    if not nomes:
        return cores, fontes
    x = etree.fromstring(z.read(nomes[0]))
    cs = x.find(f".//{_A}clrScheme")
    if cs is not None:
        for el in cs:
            h = _cor(el, {})
            if h:
                cores[el.tag.replace(_A, "")] = h
    for papel, tag in (("+mj-lt", "majorFont"), ("+mn-lt", "minorFont")):
        f = x.find(f".//{_A}{tag}/{_A}latin")
        if f is not None and f.get("typeface"):
            fontes[papel] = f.get("typeface")
    return cores, fontes


def _mods(h: str, el) -> str:
    """Variações de cor do PowerPoint ("Mais escuro 25%" = lumMod/lumOff, shade, tint)."""
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    for m in el:
        tag, v = m.tag.replace(_A, ""), int(m.get("val") or 0) / 100000
        if tag == "lumMod":
            ll *= v
        elif tag == "lumOff":
            ll += v
        elif tag in ("shade", "tint"):
            r, g, b = colorsys.hls_to_rgb(hh, max(0.0, min(1.0, ll)), ss)
            alvo = 0.0 if tag == "shade" else 1.0
            r, g, b = (c * v + alvo * (1 - v) for c in (r, g, b))
            hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb(hh, max(0.0, min(1.0, ll)), ss)
    return "#%02X%02X%02X" % tuple(round(c * 255) for c in (r, g, b))


def _cor(el, tema: dict) -> str | None:
    """Cor de um elemento de preenchimento (srgbClr, sysClr ou cor do tema, com as variações)."""
    if el is None:
        return None
    for tag in ("srgbClr", "sysClr", "schemeClr"):
        c = el.find(_A + tag)
        if c is None:
            continue
        if tag == "srgbClr":
            h = "#" + (c.get("val") or "").upper()
        elif tag == "sysClr":
            h = "#" + (c.get("lastClr") or "").upper()
        else:
            mapa = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}
            h = tema.get(mapa.get(c.get("val"), c.get("val")))
        if not h or not re.match(r"^#[0-9A-F]{6}$", h):
            return None
        return _mods(h, c)
    return None


def _formas(slide) -> dict:
    """nome -> forma, olhando dentro de grupos também (vale a primeira com cada nome)."""
    out = {}

    def andar(shapes):
        for sh in shapes:
            out.setdefault(sh.name, sh)
            if sh.shape_type == 6:              # grupo
                andar(sh.shapes)
    andar(slide.shapes)
    return out


def _preench(sh, tema) -> tuple[str | None, bytes | None]:
    """(cor sólida, imagem de preenchimento) de uma forma."""
    sppr = sh._element.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}spPr")
    if sppr is None:
        return None, None
    blip = sppr.find(f"{_A}blipFill/{_A}blip")
    if blip is not None and blip.get(_R + "embed"):
        try:
            return None, sh.part.related_part(blip.get(_R + "embed")).blob
        except Exception:  # noqa: BLE001
            return None, None
    return _cor(sppr.find(_A + "solidFill"), tema), None


def _run(sh):
    """Primeiro trecho de texto da caixa (texto, fonte, cor)."""
    if not getattr(sh, "has_text_frame", False):
        return "", None, None
    texto = " ".join(" ".join(p.text for p in sh.text_frame.paragraphs).split())
    for p in sh.text_frame.paragraphs:
        for r in p.runs:
            rpr = r._r.find(_A + "rPr")
            fonte = None
            cor = None
            if rpr is not None:
                lat = rpr.find(_A + "latin")
                fonte = lat.get("typeface") if lat is not None else None
                cor = rpr.find(_A + "solidFill")
            return texto, fonte, cor
    return texto, None, None


def _figura(sh) -> bytes | None:
    try:
        return sh.image.blob if sh.shape_type == 13 else None     # 13 = imagem
    except Exception:  # noqa: BLE001
        return None


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


# ------------------------------------------------------------------ desenho livre: o slide vira a capa / a página
# O app tira do slide só as caixas que ele preenche em cada relatório (guarda o lugar e o estilo delas), pede ao
# PowerPoint a imagem do resto e escreve por cima no PDF. Medidas no espaço do PDF: 1280 x 720 px (Análise, 96 px por
# polegada) e 794 x 1123 px (A4 em pé).
DINAMICOS = [
    {"MD_Empresa": "empresa", "MD_Data": "data"},
    {"MD_Topo_Empresa": "empresa", "MD_Titulo_Pagina": "titulo", "MD_Numero": "numero", "MD_Area_Conteudo": "area"},
    {"MD_A4_Tipo": "tipo", "MD_A4_Titulo": "titulo", "MD_A4_Subtitulo": "subtitulo", "MD_A4_Data": "data"},
]
REF_ANALISE, REF_A4 = (1280, 720), (794, 1123)
_RX_DATA = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}")
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_lock_ppt = threading.Lock()


def powerpoint_disponivel() -> bool:
    if os.name != "nt" or not shutil.which("powershell"):
        return False
    try:
        import winreg
        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "PowerPoint.Application").Close()
        return True
    except OSError:
        return False


def _estilo(sh, tema: dict, fontes_tema: dict, k: float) -> dict:
    """Estilo do primeiro trecho de texto da caixa, já em px do espaço do PDF (k = px por EMU)."""
    out = {"fonte": fontes_tema.get("+mn-lt", ""), "tam": 18 * 12700 * k, "negrito": False, "italico": False,
           "cor": tema.get("dk1") or "#000000", "alinhar": "left", "ancora": "top", "caixa_alta": False, "espaco": 0.0,
           "pad": [91440 * k, 45720 * k, 91440 * k, 45720 * k], "quebra": True, "texto": ""}
    body = sh._element.find(f".//{_P}txBody")
    if body is None:
        return out
    bp = body.find(_A + "bodyPr")
    if bp is not None:
        out["ancora"] = {"t": "top", "ctr": "middle", "b": "bottom"}.get(bp.get("anchor"), "top")
        out["pad"] = [int(bp.get(n) or d) * k for n, d in (("lIns", 91440), ("tIns", 45720), ("rIns", 91440), ("bIns", 45720))]
        out["quebra"] = bp.get("wrap") != "none"
    paras = list(body.iter(_A + "p"))
    out["texto"] = " ".join(" ".join("".join(t.text or "" for t in p.iter(_A + "t")) for p in paras).split())
    p0 = next((p for p in paras if p.find(_A + "r") is not None), None)
    if p0 is not None:
        ppr = p0.find(_A + "pPr")
        if ppr is not None:
            out["alinhar"] = {"l": "left", "ctr": "center", "r": "right", "just": "justify"}.get(ppr.get("algn"), "left")
        rpr = p0.find(_A + "r").find(_A + "rPr")
        if rpr is not None:
            if rpr.get("sz"):
                out["tam"] = int(rpr.get("sz")) / 100 * 12700 * k
            out["negrito"] = rpr.get("b") in ("1", "true")
            out["italico"] = rpr.get("i") in ("1", "true")
            out["caixa_alta"] = rpr.get("cap") == "all"
            if rpr.get("spc"):
                out["espaco"] = int(rpr.get("spc")) / 100 * 12700 * k
            cor = _cor(rpr.find(_A + "solidFill"), tema)
            if cor:
                out["cor"] = cor
            lat = rpr.find(_A + "latin")
            if lat is not None and lat.get("typeface"):
                out["fonte"] = fontes_tema.get(lat.get("typeface"), lat.get("typeface"))
    return out


def _comprimir(png: bytes, largura_max: int | None = None) -> dict:
    """Imagem do slide para o modelo: PNG quando é pequena (traço nítido), JPEG quando passa de ~1,2 MB (fotos)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png))
    im.load()
    if largura_max and im.width > largura_max:
        im = im.resize((largura_max, round(im.height * largura_max / im.width)), Image.LANCZOS)
    im = im.convert("RGB")
    o = io.BytesIO()
    im.save(o, "PNG", optimize=True)
    mime = "image/png"
    if o.tell() > 1_200_000:
        o = io.BytesIO()
        im.save(o, "JPEG", quality=90, optimize=True, progressive=True)
        mime = "image/jpeg"
    return {"mime": mime, "b64": _b64(o.getvalue()), "w": im.width, "h": im.height}


def _exportar_slides(pptx: Path, saidas: list, prazo: float = 90) -> str:
    """Pede ao PowerPoint a imagem de cada slide (sem janela). Devolve "" ou o motivo da falha.
    Se o PowerPoint já estava aberto (o cliente editando), usa o mesmo e não fecha; senão fecha no fim. Cada pedido é
    repetido por até 15 s: logo depois do Ctrl+S o PowerPoint ainda está ocupado gravando e recusa."""
    import subprocess
    q = lambda s: "'" + str(s).replace("'", "''") + "'"
    linhas = "\n".join(f"    Tentar {{ $pres.Slides.Item({i}).Export({q(p)}, 'PNG', {w}, {h}) }}" for i, p, w, h in saidas)
    ps = f"""$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
function Tentar([scriptblock]$b) {{
  for ($i = 1; ; $i++) {{
    try {{ return (& $b) }} catch {{ if ($i -ge 30) {{ throw }}; Start-Sleep -Milliseconds 500 }}
  }}
}}
$ja = [bool](Get-Process POWERPNT -ErrorAction SilentlyContinue)
$pp = Tentar {{ New-Object -ComObject PowerPoint.Application }}
try {{
  $pres = Tentar {{ $pp.Presentations.Open({q(pptx)}, -1, 0, 0) }}
  try {{
{linhas}
  }} finally {{ Tentar {{ $pres.Close() }} }}
}} finally {{
  if (-not $ja -and $pp.Presentations.Count -eq 0) {{ $pp.Quit() }}
  [void][Runtime.InteropServices.Marshal]::ReleaseComObject($pp)
}}"""
    enc = base64.b64encode(ps.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc], capture_output=True,
                           text=True, timeout=prazo, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return "O PowerPoint demorou demais para desenhar os slides."
    except OSError:
        return "Não consegui abrir o PowerPoint neste computador."
    falta = [p for _, p, _, _ in saidas if not Path(p).is_file()]
    if falta:
        try:                                                     # o motivo técnico fica no registro, para o suporte
            with open(config.OUTPUTS_DIR / "_last_run.log", "a", encoding="utf-8") as fh:
                fh.write(f"\n[modelo_pptx] exportar falhou ({r.returncode}): {(r.stderr or '')[-600:]}\n")
        except OSError:
            pass
        return "O PowerPoint não desenhou os slides" + (f" (código {r.returncode})" if r.returncode else "") + "."
    return ""


ESPERA_REPETIR = 2.0                                             # s antes da 2ª tentativa de desenhar


def _tirar(slide, mapa: dict, bx: int, by: int, k: float, tema: dict, fontes_tema: dict) -> list:
    """Tira do slide as caixas que o app preenche e devolve o lugar e o estilo delas (px do PDF)."""
    f = _formas(slide)
    out = []
    for nome, campo in mapa.items():
        sh = f.get(nome)
        if sh is None:
            continue
        c = {"campo": campo, "x": (sh.left - bx) * k, "y": (sh.top - by) * k, "w": sh.width * k, "h": sh.height * k,
             "rot": float(getattr(sh, "rotation", 0) or 0)}
        if campo != "area":
            c.update(_estilo(sh, tema, fontes_tema, k))
            if campo == "data":
                c["modelo_texto"] = _RX_DATA.sub("{data}", c["texto"], count=1) if _RX_DATA.search(c["texto"]) else "{data}"
        out.append(c)
        sh._element.getparent().remove(sh._element)       # sai do desenho: o app escreve por cima
    return out


def _fundo(sh, tema: dict) -> dict | None:
    """Preenchimento da forma: {"cor"} ou {"grad": [[cor, %]...], "ang": graus do CSS}; None = sem fundo."""
    sppr = sh._element.find(f"{_P}spPr")
    if sppr is None or sppr.find(_A + "noFill") is not None:
        return None
    sf = sppr.find(_A + "solidFill")
    if sf is not None:
        c = _cor(sf, tema)
        return {"cor": c} if c else None
    gf = sppr.find(_A + "gradFill")
    if gf is not None:
        par = []
        for gs in gf.iter(_A + "gs"):
            c = _cor(gs, tema)
            if c:
                par.append([c, round(int(gs.get("pos") or 0) / 1000, 1)])
        par.sort(key=lambda p: p[1])
        lin = gf.find(_A + "lin")
        ang = int(lin.get("ang") or 0) / 60000 if lin is not None else 0
        if len(par) >= 2:
            return {"grad": par[:8], "ang": round((ang + 90) % 360, 1)}
        return {"cor": par[0][0]} if par else None
    ref = sh._element.find(f"{_P}style/{_A}fillRef")              # cor do estilo da forma (sem preenchimento próprio)
    if ref is not None and ref.get("idx") not in (None, "0"):
        c = _cor(ref, tema)
        return {"cor": c} if c else None
    return None


def _linha(sh, tema: dict, k: float) -> dict | None:
    """Borda da forma: {"cor", "w" (px)}; {"w": 0} = sem borda; None = não dá para saber."""
    ln = sh._element.find(f"{_P}spPr/{_A}ln")
    if ln is None:
        return None
    if ln.find(_A + "noFill") is not None:
        return {"w": 0}
    c = _cor(ln.find(_A + "solidFill"), tema)
    if not c:
        return None
    return {"cor": c, "w": max(0.5, int(ln.get("w") or 9525) * k)}


def _raio(sh, k: float) -> float:
    g = sh._element.find(f"{_P}spPr/{_A}prstGeom")
    if g is None or g.get("prst") != "roundRect":
        return 0.0
    adj = 16667
    gd = g.find(f"{_A}avLst/{_A}gd")
    if gd is not None and str(gd.get("fmla") or "").startswith("val "):
        try:
            adj = int(gd.get("fmla").split()[1])
        except ValueError:
            pass
    return min(sh.width, sh.height) * adj / 100000 * k


EST_INT = {"MD_A4P_Area": "area", "MD_A4P_Titulo": "h1", "MD_A4P_Texto": "texto", "MD_A4P_Faixa": "h2",
           "MD_A4P_Tabela_Cabecalho": "th", "MD_A4P_Tabela_Linha": "td", "MD_A4P_Tabela_Linha_Alternada": "td_alt",
           "MD_A4P_Subtitulo": "h3", "MD_A4P_Subtitulo_Barra": "h3_barra", "MD_A4P_Lista": "lista",
           "MD_A4P_Citacao": "citacao", "MD_A4P_Citacao_Barra": "citacao_barra", "MD_A4P_Indicador": "kpi",
           "MD_A4P_Indicador_Rotulo": "kpi_rotulo", "MD_A4P_Grafico": "barra", "MD_A4P_Rodape": "rodape",
           "MD_A4P_Numero": "numero"}
_RX_NUM = re.compile(r"\d+(?!.*\d)")


def _estilos_pagina(slide, mol, k: float, tema: dict, fontes_tema: dict, avisos: list) -> dict:
    """Estilo de cada exemplo da página A4 (px da folha) e tira todos os MD_A4P_* do desenho."""
    est = {}
    for sh in _todas(slide):
        if not sh.name.startswith(PREF_INT):
            continue
        chave = EST_INT.get(sh.name)
        if chave and chave not in est:
            e = {"x": (sh.left - mol.left) * k, "y": (sh.top - mol.top) * k, "w": sh.width * k, "h": sh.height * k}
            if chave != "area" and getattr(sh, "has_text_frame", False) and sh.text_frame.text.strip():
                e.update(_estilo(sh, tema, fontes_tema, k))
                if chave == "numero":
                    t = e.get("texto") or ""
                    e["modelo_texto"] = _RX_NUM.sub("{n}", t, count=1) if _RX_NUM.search(t) else (t + " {n}").strip()
                e.pop("texto", None)
            if sh.shape_type != 13:                                  # imagem não tem fundo de forma
                f = _fundo(sh, tema)
                if f:
                    e["fundo"] = f
                ln = _linha(sh, tema, k)
                if ln:
                    e["linha"] = ln
                r = _raio(sh, k)
                if r:
                    e["raio"] = r
            est[chave] = e
        el = sh._element
        if el.getparent() is not None:
            el.getparent().remove(el)
    if "area" not in est:
        avisos.append("As páginas dos relatórios em A4 estão sem a área tracejada do texto: o texto vai nas margens padrão.")
    return est


def _checar_moldura(slide, mol, nome: str) -> list[str]:
    """Página fora do formato A4 e desenho fora da página (não entra no PDF)."""
    av = []
    if mol.width and abs((mol.height / mol.width) / A4_PROP - 1) > 0.03:
        av.append(f"A página do slide “{ROTULOS[nome]}” não está mais no formato A4 (foi esticada ou encolhida): o PDF "
                  "sai deformado. Clique em Abrir no PowerPoint: o app endireita a página.")
    x0, y0, x1, y1 = mol.left, mol.top, mol.left + mol.width, mol.top + mol.height
    fora = 0
    for sh in slide.shapes:
        if sh._element is mol._element or sh.name == "Fora_da_pagina" or sh.name.startswith(("Explicacao_", "Rotulo_")):
            continue
        l, t, w, h = sh.left or 0, sh.top or 0, sh.width or 0, sh.height or 0
        dentro_w = max(0, min(x1, l + w) - max(x0, l))
        dentro_h = max(0, min(y1, t + h) - max(y0, t))
        if w * h > 0:
            frac = dentro_w * dentro_h / (w * h)
        else:                                                       # linha reta: olha o meio
            frac = 1.0 if x0 <= l + w / 2 <= x1 and y0 <= t + h / 2 <= y1 else 0.0
        if frac < 0.5:
            fora += 1
    if fora:
        av.append(f"No slide “{ROTULOS[nome]}”, {fora} desenho{'s ficaram' if fora > 1 else ' ficou'} fora da página e "
                  "não entra no PDF.")
    return av


def desenhar(dados: bytes, tema: dict, fontes_tema: dict) -> tuple[dict | None, list[str]]:
    """Imagens dos slides do desenho e o lugar/estilo das caixas que o app preenche. (None, [motivo]) se não deu."""
    import shutil as _sh
    import tempfile
    import time
    from PIL import Image
    from pptx import Presentation
    prs = Presentation(io.BytesIO(dados))
    slides = list(prs.slides)
    W, H = prs.slide_width, prs.slide_height
    avisos: list[str] = []
    a4 = {n: _achar(slides, n) for n in (A4_MOLDURA, A4_INT, A4_INV)}
    usados = {i for i in a4.values() if i is not None}
    campos = {"capa": [], "pagina": []}
    for i, chave in ((0, "capa"), (1, "pagina")):                  # a Análise: os 2 primeiros slides
        if i < len(slides) and i not in usados:
            campos[chave] = _tirar(slides[i], DINAMICOS[i], 0, 0, REF_ANALISE[0] / W, tema, fontes_tema)
    caixas, estilos = {}, None
    for nome, chave in ((A4_MOLDURA, "a4"), (A4_INV, "a4_inv"), (A4_INT, "pag_a4")):
        i = a4[nome]
        if i is None:
            continue
        s = slides[i]
        mol = _moldura(s, nome)
        k = REF_A4[0] / mol.width
        if nome == A4_INT:
            estilos = _estilos_pagina(s, mol, k, tema, fontes_tema, avisos)
        else:
            campos[chave] = _tirar(s, DINAMICOS[2], mol.left, mol.top, k, tema, fontes_tema)
        avisos += _checar_moldura(s, mol, nome)
        caixas[chave] = (i, (mol.left / W, mol.top / H, (mol.left + mol.width) / W, (mol.top + mol.height) / H))
    if slides and 0 not in usados and not any(c["campo"] == "empresa" for c in campos["capa"]):
        avisos.append("A capa da Análise está sem a caixa do nome da empresa: o PDF vai sair sem o nome. "
                      "Use “Começar um PowerPoint novo” para recuperar a caixa.")
    if len(slides) > 1 and 1 not in usados and not any(c["campo"] == "area" for c in campos["pagina"]):
        avisos.append("A página da Análise está sem a área tracejada do texto: o texto vai no lugar padrão.")
    if len(slides) > 2 and "a4" not in caixas:
        avisos.append("Este PowerPoint não tem a capa dos relatórios em A4 (o slide com a página em pé). "
                      "Para ter, use “Começar um PowerPoint novo”.")
    elif "a4" in caixas and ("pag_a4" not in caixas or "a4_inv" not in caixas):
        avisos.append("Este PowerPoint é de uma versão anterior: clique em Abrir no PowerPoint para ganhar os slides novos "
                      "(páginas dos relatórios em A4 e capa para investidores).")
    pasta = Path(tempfile.mkdtemp(prefix="sfa_ppt_"))
    try:
        copia = pasta / "desenho.pptx"
        prs.save(str(copia))
        saidas = [(1, pasta / "s1.png", 2560, 1440)] if 0 not in usados else []
        if len(slides) > 1 and 1 not in usados:
            saidas.append((2, pasta / "s2.png", 2560, 1440))
        for i, _ in caixas.values():
            saidas.append((i + 1, pasta / f"s{i + 1}.png", 5120, 2880))
        motivo = ""
        for tentativa in range(2):
            with _lock_ppt:
                motivo = _exportar_slides(copia, saidas)
            if not motivo:
                break
            if tentativa == 0:
                time.sleep(ESPERA_REPETIR)
        if motivo:
            return None, [motivo]
        out = {"capa": _comprimir((pasta / "s1.png").read_bytes()) if 0 not in usados else None,
               "pagina": _comprimir((pasta / "s2.png").read_bytes()) if len(slides) > 1 and 1 not in usados else None,
               "a4": None, "a4_inv": None, "pag_a4": None,
               "campos_capa": campos["capa"], "campos_pagina": campos["pagina"],
               "campos_a4": campos.get("a4", []), "campos_a4_inv": campos.get("a4_inv", []), "estilos_a4": estilos}
        for chave, (i, fr) in caixas.items():
            im = Image.open(pasta / f"s{i + 1}.png")
            caixa = tuple(round(v) for v in (fr[0] * im.width, fr[1] * im.height, fr[2] * im.width, fr[3] * im.height))
            o = io.BytesIO()
            im.crop(caixa).save(o, "PNG")
            out[chave] = _comprimir(o.getvalue(), 1654)
        return out, avisos
    finally:
        _sh.rmtree(pasta, ignore_errors=True)


def ler(dados: bytes | None = None) -> tuple[dict, list[str]]:
    """Lê o PowerPoint (o arquivo do modelo editável, ou o enviado) e devolve (campos do rascunho, avisos)."""
    from pptx import Presentation
    if dados is None:
        p = caminho()
        if not p.is_file():
            raise ValueError("Ainda não há PowerPoint do modelo. Clique em Abrir no PowerPoint.")
        try:
            dados = p.read_bytes()
        except PermissionError:
            raise ValueError("O PowerPoint ainda está gravando o arquivo. Tente de novo em alguns segundos.")
    if not dados or dados[:2] != b"PK":
        raise ValueError("Este arquivo não é um PowerPoint (.pptx).")
    try:
        z = zipfile.ZipFile(io.BytesIO(dados))
        if "ppt/presentation.xml" not in z.namelist():
            raise ValueError
        prs = Presentation(io.BytesIO(dados))
    except Exception:  # noqa: BLE001
        raise ValueError("Não consegui abrir este PowerPoint. Salve como .pptx e tente de novo.")
    tema, fontes_tema = _tema(z)
    slides = list(prs.slides)
    if not slides:
        raise ValueError("O PowerPoint está sem slides.")
    f1 = _formas(slides[0])
    f2 = _formas(slides[1]) if len(slides) > 1 else {}
    campos, avisos = {}, []
    vagas = {hashlib.sha1(v).hexdigest() for v in _vagas()}

    def imagem_real(b):
        return b if b and hashlib.sha1(b).hexdigest() not in vagas else None

    # capa: cor ou imagem do fundo
    cor_fundo, img_fundo = _preench(f1["MD_Capa_Fundo"], tema) if "MD_Capa_Fundo" in f1 else (None, None)
    if not img_fundo and "MD_Capa_Imagem" in f1:
        img_fundo = _figura(f1["MD_Capa_Imagem"])
    if not img_fundo:                                         # imagem posta pelo cliente, cobrindo a capa
        area = prs.slide_width * prs.slide_height
        for sh in slides[0].shapes:
            b = _figura(sh)
            if b and not sh.name.startswith("MD_") and (sh.width * sh.height) / area >= 0.8:
                img_fundo = b
                break
    cor_titulo = _cor(_run(f2["MD_Titulo_Pagina"])[2], tema) if "MD_Titulo_Pagina" in f2 else None
    cor_faixa = _preench(f1["MD_Capa_Faixa"], tema)[0] if "MD_Capa_Faixa" in f1 else None
    if cor_fundo and modelo.lum(cor_fundo) >= 0.7:            # fundo claro: capa clara, cor principal vem do título
        campos["estilo_capa"] = "clara"
        principal = cor_titulo or cor_faixa
    else:
        campos["estilo_capa"] = "escura"
        principal = cor_fundo or cor_titulo
    principal = principal or tema.get("dk2")
    if principal:
        campos["cor_principal"] = principal
    destaque = _preench(f2["MD_Destaque"], tema)[0] if "MD_Destaque" in f2 else None
    if destaque:
        campos["cor_destaque"] = destaque
    if img_fundo:
        try:
            campos["capa_analise"] = modelo.preparar_arquivo("capa_analise", "capa.png", _b64(img_fundo))
        except ValueError as e:
            avisos.append(f"A imagem do fundo da capa não serviu: {e}")
    else:
        campos["capa_analise"] = None

    # textos
    for nome, campo in (("MD_Titulo", "titulo_analise"), ("MD_Aviso", "aviso")):
        if nome in f1:
            t = _run(f1[nome])[0]
            if t:
                campos[campo] = t[:80 if campo == "titulo_analise" else 60]
    if "MD_Nome_Fundo" in f2:
        t = _run(f2["MD_Nome_Fundo"])[0]
        campos["nome"] = "" if t == NOME_PADRAO_FUNDO else t[:80]

    # logos: o da página (fundo branco) é o logo; o da capa escura, a versão clara
    logo_pag = imagem_real(_figura(f2["MD_Logo_Pagina"])) if "MD_Logo_Pagina" in f2 else None
    logo_capa = imagem_real(_figura(f1["MD_Logo_Capa"])) if "MD_Logo_Capa" in f1 else None
    if not logo_capa and not img_fundo:                        # o cliente apagou a vaga e pôs o logo como imagem nova
        area = prs.slide_width * prs.slide_height
        for sh in slides[0].shapes:
            b = _figura(sh)
            if b and not sh.name.startswith("MD_") and (sh.width * sh.height) / area < 0.25:
                logo_capa = imagem_real(b)
                break
    capa_escura = campos["estilo_capa"] == "escura" and modelo.lum(principal or "#000000") < 0.4 and not img_fundo
    # só entra o logo que o cliente pôs: com a vaga "SEU LOGO AQUI", fica o logo que já está na tela (ex.: SVG)
    for tipo, b in (("logo", logo_pag or (None if capa_escura or img_fundo else logo_capa)),
                    ("logo_claro", logo_capa if capa_escura and logo_capa and logo_capa != logo_pag else None)):
        if b:
            try:
                campos[tipo] = modelo.preparar_arquivo(tipo, f"{tipo}.png", _b64(b))
            except ValueError as e:
                avisos.append(f"O {'logo' if tipo == 'logo' else 'logo da capa'} não serviu: {e}")

    # fonte: a do título da capa; arquivo da fonte se estiver instalada aqui
    fonte = _run(f1["MD_Titulo"])[1] if "MD_Titulo" in f1 else None
    fonte = fontes_tema.get(fonte, fonte) or fontes_tema.get("+mj-lt")
    if fonte:
        fid = fonte_da_lista(fonte)
        if fid:
            campos["fonte"] = fid
        else:
            inst = fonte_instalada(fonte)
            try:
                if not inst:
                    raise ValueError
                campos["fonte_arq"] = modelo.preparar_arquivo("fonte_arq", Path(inst[0]).name, _b64(Path(inst[0]).read_bytes()))
                campos["fonte_arq_negrito"] = (modelo.preparar_arquivo("fonte_arq_negrito", Path(inst[1]).name,
                                                                        _b64(Path(inst[1]).read_bytes())) if inst[1] else None)
                campos["fonte"] = "propria"
            except ValueError:
                campos["fonte"] = parecida(fonte)
                avisos.append(f"A fonte {fonte} não está instalada neste computador; usei a mais parecida da lista. "
                              "Se o fundo tiver o arquivo da fonte, envie em “Fonte própria”.")

    # desenho livre: o slide como está (precisa do PowerPoint neste computador). Se o PowerPoint falhar, o "ppt" não
    # vem: a tela mantém o desenho que já tinha e avisa (nunca cai no modelo simples sem o cliente pedir).
    if powerpoint_disponivel():
        desenho, av = desenhar(dados, tema, fontes_tema)
        avisos += av
        if desenho:
            desenho.update({"pptx": _b64(dados), "lido_em": _dt.datetime.now().isoformat(timespec="seconds")})
            campos["ppt"] = desenho
    else:
        avisos.append("O desenho livre (mudar o lugar das coisas) precisa do app no Windows com o PowerPoint instalado. "
                      "Aqui valem as cores, o logo e os textos.")
        campos["ppt"] = None
    return campos, avisos
