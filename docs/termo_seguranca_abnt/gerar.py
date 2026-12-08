"""Gera o Termo de Segurança em formato ABNT (NBR 14724, 6024, 6027, 6023, 10520), em .docx, e o PDF pelo Word.

Uso: python gerar.py <pasta_saida>
Duas passagens: a primeira descobre em que página cai cada seção primária; a segunda escreve o sumário com elas.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import docx
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

AQUI = Path(__file__).resolve().parent
FONTE = "Times New Roman"
NOME = "Termo de Segurança da Informação e Proteção de Dados - ABNT"

QUADRO1 = {
    "titulo": "Quadro 1 – Suboperadores, funções, dados recebidos e local do tratamento",
    "larguras": [3.3, 3.9, 5.8, 3.0],
    "linhas": [
        ["Suboperador", "Função", "Dados que recebe", "Local"],
        ["Provedor de inteligência artificial contratado", "Processar as análises",
         "Conteúdo dos DOCUMENTOS DO CLIENTE selecionados, durante a análise", "Estados Unidos"],
        ["Cloudflare", "SERVIDOR CENTRAL, rede de borda, DNS e guarda das cópias de segurança",
         "Licenças, cadastros e METADADOS TÉCNICOS; conteúdo das análises só em trânsito; cópias já cifradas", "Rede global"],
        ["Hetzner Online", "Servidor da VERSÃO WEB",
         "Contas, RELATÓRIOS e, por até 24 horas, DOCUMENTOS DO CLIENTE enviados pela web", "Alemanha (União Europeia)"],
        ["Supabase", "~Login~ da VERSÃO WEB", "E-mail e código de acesso de uso único", "Estados Unidos (empresa)"],
        ["Resend", "E-mails do serviço", "E-mail, código de acesso e chave de licença", "Estados Unidos"],
        ["Google Workspace", "E-mail de contato e suporte", "Mensagens enviadas pelo CLIENTE ao suporte", "Estados Unidos"],
        ["Asaas", "Cobrança e pagamentos", "Dados de cobrança; o número do cartão não passa pela MERGEDESK", "Brasil"],
        ["SerpApi", "Busca na web do Estudo Setorial", "Somente o termo pesquisado; nenhum documento", "Estados Unidos"],
    ],
}

QUADRO2 = {
    "titulo": "Quadro 2 – Local, cifragem, acesso e eliminação de cada tipo de dado",
    "larguras": [3.0, 2.3, 2.4, 3.0, 2.8, 2.5],
    "linhas": [
        ["Dado", "Onde fica", "Cifra em trânsito", "Cifra em repouso", "Quem acessa", "Eliminação"],
        ["DOCUMENTOS DO CLIENTE no APLICATIVO", "Computador do CLIENTE", "TLS 1.2/1.3 até o provedor de IA",
         "Cifragem do disco, a cargo do CLIENTE", "Só o CLIENTE", "Pelo CLIENTE; provedor de IA em até 30 dias"],
        ["DOCUMENTOS DO CLIENTE na VERSÃO WEB", "Servidor na Alemanha", "TLS 1.2/1.3",
         "Controles de acesso do sistema (pasta 0700, usuário por conta)",
         "Titular da conta; administrador só nas hipóteses da seção 8.4", "Automática em 24 horas"],
        ["RELATÓRIOS no APLICATIVO", "Computador do CLIENTE", "Não trafegam", "Cifragem do disco, a cargo do CLIENTE",
         "Só o CLIENTE", "Pelo CLIENTE"],
        ["RELATÓRIOS na equipe na nuvem", "Cloudflare", "TLS e ponta a ponta",
         "AES-256-GCM, chave só nos computadores da equipe", "Só os computadores aprovados da equipe",
         "Pelo autor, a qualquer tempo"],
        ["RELATÓRIOS na VERSÃO WEB", "Servidor na Alemanha", "TLS 1.2/1.3", "Controles de acesso do sistema",
         "Titular da conta; administrador só nas hipóteses da seção 8.4", "Pelo CLIENTE ou na exclusão da conta"],
        ["Cópias de segurança da VERSÃO WEB", "Cloudflare R2", "TLS", "X25519, HKDF-SHA-256 e AES-256-GCM",
         "Só quem tem a chave privada, guardada fora do servidor", "Em até 30 dias"],
        ["Licenças, cadastros e METADADOS TÉCNICOS", "Cloudflare KV", "TLS", "AES-256 (fornecedor)",
         "Titular da MERGEDESK", "Metadados em 400 dias; cadastro e cobrança até 5 anos após o fim"],
        ["Código de sessão da VERSÃO WEB", "Banco do servidor web", "TLS, ~cookie~ Secure e HttpOnly",
         "Guardado só como resumo SHA-256", "Ninguém lê o código original", "14 dias ou na saída"],
        ["Registros de acesso", "Servidor web", "Não se aplica", "Controles de acesso do sistema",
         "Titular da MERGEDESK", "6 meses"],
    ],
}

FIGURA1 = "Figura 1 – Fluxo dos dados entre o aplicativo, o servidor central, o provedor de inteligência artificial, a versão web e as cópias de segurança"
FONTE_ILUSTRACAO = "Fonte: elaborado pela MERGEDESK (2026)."
FONTE_FIGURA = "Fonte: elaborada pela MERGEDESK (2026)."
NATUREZA = ("Termo pelo qual a MERGEDESK declara as medidas técnicas e administrativas de segurança da informação e de "
            "proteção de dados pessoais adotadas no tratamento dos dados dos usuários de seu ~software~, em conformidade "
            "com a Lei nº 13.709, de 14 de agosto de 2018 (Lei Geral de Proteção de Dados Pessoais).")


# --------------------------------------------------------------------------------------------------------------------
def _fontes(rpr, tamanho: float | None = None):
    for f in rpr.findall(qn("w:rFonts")):
        rpr.remove(f)
    rf = OxmlElement("w:rFonts")
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), FONTE)
    rpr.insert(0, rf)
    if tamanho:
        for tag in ("w:sz", "w:szCs"):
            for e in rpr.findall(qn(tag)):
                rpr.remove(e)
            e = OxmlElement(tag)
            e.set(qn("w:val"), str(int(tamanho * 2)))
            rpr.append(e)


def _estilos(d):
    st = d.styles
    # padrão do documento: Times 12, português, espaçamento 1,5, sem espaço antes/depois
    rpr_def = d.styles.element.find(qn("w:docDefaults")).find(qn("w:rPrDefault")).find(qn("w:rPr"))
    _fontes(rpr_def, 12)
    for e in rpr_def.findall(qn("w:lang")):
        rpr_def.remove(e)
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "pt-BR"); lang.set(qn("w:eastAsia"), "pt-BR"); lang.set(qn("w:bidi"), "ar-SA")
    rpr_def.append(lang)
    n = st["Normal"]
    n.font.name = FONTE; n.font.size = Pt(12)
    _fontes(n.element.get_or_add_rPr(), 12)
    pf = n.paragraph_format
    pf.space_before = Pt(0); pf.space_after = Pt(0)
    pf.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    pf.widow_control = True
    for nome, negrito in (("Heading 1", True), ("Heading 2", False)):
        h = st[nome]
        rpr = h.element.get_or_add_rPr()
        for tag in ("w:color", "w:i", "w:iCs", "w:sz", "w:szCs", "w:b", "w:bCs", "w:caps", "w:spacing", "w:kern"):
            for e in rpr.findall(qn(tag)):
                rpr.remove(e)
        _fontes(rpr, 12)
        h.font.bold = negrito
        h.font.italic = False
        h.font.color.rgb = None
        hp = h.paragraph_format
        hp.space_before = Pt(0); hp.space_after = Pt(0)
        hp.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
        hp.keep_with_next = True
        hp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        hp.left_indent = Cm(0); hp.first_line_indent = Cm(0)


_TOKEN = re.compile(r"(\*\*|~|\^)")


def _runs(p, texto: str, tamanho: float | None = None, negrito_base: bool = False):
    b = i = sup = False
    for parte in _TOKEN.split(texto):
        if parte == "**":
            b = not b; continue
        if parte == "~":
            i = not i; continue
        if parte == "^":
            sup = not sup; continue
        if not parte:
            continue
        r = p.add_run(parte)
        r.bold = (b or negrito_base) or None
        r.italic = i or None
        if sup:
            r.font.superscript = True
        if tamanho:
            r.font.size = Pt(tamanho)
    if b or i or sup:
        raise ValueError(f"marcação aberta em: {texto[:80]}")
    return p


def _par(d, texto="", *, recuo1=None, alinhar=WD_ALIGN_PARAGRAPH.JUSTIFY, simples=False, tamanho=None,
         negrito=False, manter=False, quebra=False, estilo=None, esq=None):
    p = d.add_paragraph(style=estilo) if estilo else d.add_paragraph()
    pf = p.paragraph_format
    pf.alignment = alinhar
    if recuo1 is not None:
        pf.first_line_indent = Cm(recuo1)
    if esq is not None:
        pf.left_indent = Cm(esq)
    if simples:
        pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    if manter:
        pf.keep_with_next = True
    if quebra:
        pf.page_break_before = True
    if texto:
        _runs(p, texto, tamanho, negrito)
    return p


def _branco(d, simples=False, manter=True):
    p = d.add_paragraph()
    if simples:
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    p.paragraph_format.keep_with_next = manter
    return p


def _bordas(tabela):
    tblPr = tabela._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for lado in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{lado}")
        e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "4"); e.set(qn("w:space"), "0"); e.set(qn("w:color"), "000000")
        b.append(e)
    tblPr.append(b)


def _quadro(d, q, logo_apos_titulo=False):
    if not logo_apos_titulo:
        _branco(d)
    ident = _par(d, q["titulo"], alinhar=WD_ALIGN_PARAGRAPH.LEFT, simples=True, tamanho=10, manter=True)
    ident.paragraph_format.space_after = Pt(3)
    linhas, larg = q["linhas"], q["larguras"]
    t = d.add_table(rows=len(linhas), cols=len(larg))
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    t.autofit = False
    _bordas(t)
    for ri, linha in enumerate(linhas):
        row = t.rows[ri]
        if ri == 0:                                   # cabeçalho repetido em cada página
            trPr = row._tr.get_or_add_trPr()
            h = OxmlElement("w:tblHeader"); h.set(qn("w:val"), "true"); trPr.append(h)
        trPr = row._tr.get_or_add_trPr()
        cs = OxmlElement("w:cantSplit"); cs.set(qn("w:val"), "true"); trPr.append(cs)
        for ci, txt in enumerate(linha):
            c = row.cells[ci]
            c.width = Cm(larg[ci])
            p = c.paragraphs[0]
            p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
            p.paragraph_format.first_line_indent = Cm(0)
            _runs(p, txt, 10, negrito_base=(ri == 0))
    grid = t._tbl.tblGrid
    for gi, gc in enumerate(grid.findall(qn("w:gridCol"))):
        gc.set(qn("w:w"), str(int(larg[gi] / 2.54 * 1440)))
    fonte = _par(d, FONTE_ILUSTRACAO, alinhar=WD_ALIGN_PARAGRAPH.LEFT, simples=True, tamanho=10)
    fonte.paragraph_format.space_before = Pt(3)
    _branco(d, manter=False)


def _figura(d, imagem: Path):
    ident = _par(d, FIGURA1, alinhar=WD_ALIGN_PARAGRAPH.LEFT, simples=True, tamanho=10, manter=True)
    ident.paragraph_format.left_indent = Cm(1.55)
    ident.paragraph_format.first_line_indent = Cm(-1.55)
    ident.paragraph_format.space_after = Pt(3)
    p = _par(d, alinhar=WD_ALIGN_PARAGRAPH.CENTER, simples=True, manter=True)
    p.add_run().add_picture(str(imagem), width=Cm(16))
    fonte = _par(d, FONTE_FIGURA, alinhar=WD_ALIGN_PARAGRAPH.LEFT, simples=True, tamanho=10)
    fonte.paragraph_format.space_before = Pt(3)
    _branco(d, manter=False)


def _campo_pagina(p):
    r = p.add_run()
    for tipo, texto in (("begin", None), (None, " PAGE "), ("separate", None), (None, "1"), ("end", None)):
        if tipo:
            e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), tipo); r._r.append(e)
        elif texto.strip() == "PAGE":
            e = OxmlElement("w:instrText"); e.set(qn("xml:space"), "preserve"); e.text = texto; r._r.append(e)
        else:
            e = OxmlElement("w:t"); e.text = texto; r._r.append(e)
    r.font.size = Pt(10)


# --------------------------------------------------------------------------------------------------------------------
def montar(paginas: dict[str, int], destino: Path, imagem: Path, ajuste_rosto: float) -> list[str]:
    d = docx.Document()
    _estilos(d)
    cp = d.core_properties
    cp.title = "Termo de Segurança da Informação e Proteção de Dados Pessoais"
    cp.author = "MERGEDESK"; cp.subject = "Segurança da informação e proteção de dados pessoais"
    cp.language = "pt-BR"

    s0 = d.sections[0]
    for s in (s0,):
        s.page_width, s.page_height = Cm(21), Cm(29.7)
        s.top_margin, s.left_margin, s.bottom_margin, s.right_margin = Cm(3), Cm(3), Cm(2), Cm(2)
        s.header_distance, s.footer_distance = Cm(2), Cm(1.25)

    # ---------------- folha de rosto ----------------
    _par(d, "MERGEDESK", alinhar=WD_ALIGN_PARAGRAPH.CENTER)
    t = _par(d, "TERMO DE SEGURANÇA DA INFORMAÇÃO E PROTEÇÃO DE DADOS PESSOAIS", alinhar=WD_ALIGN_PARAGRAPH.CENTER,
             negrito=True)
    t.paragraph_format.space_before = Pt(230)
    _par(d, "Versão 1.0 – vigente a partir de 7 de dezembro de 2026", alinhar=WD_ALIGN_PARAGRAPH.CENTER)
    nat = _par(d, NATUREZA, alinhar=WD_ALIGN_PARAGRAPH.JUSTIFY, simples=True, esq=8)
    nat.paragraph_format.space_before = Pt(70)
    loc = _par(d, "São Carlos", alinhar=WD_ALIGN_PARAGRAPH.CENTER)
    loc.paragraph_format.space_before = Pt(ajuste_rosto)
    _par(d, "2026", alinhar=WD_ALIGN_PARAGRAPH.CENTER)

    # ---------------- sumário (NBR 6027) ----------------
    _par(d, "SUMÁRIO", alinhar=WD_ALIGN_PARAGRAPH.CENTER, negrito=True, quebra=True)
    _branco(d)
    linhas = [l.rstrip("\n") for l in (AQUI / "texto.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    titulos = [l.split("|", 1)[1] for l in linhas if l.startswith(("H1|", "HP|"))]
    for tit in titulos:
        p = d.add_paragraph()
        pf = p.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.left_indent = Cm(1.0); pf.first_line_indent = Cm(-1.0)
        pf.tab_stops.add_tab_stop(Cm(1.0))
        pf.tab_stops.add_tab_stop(Cm(16), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        m = re.match(r"^(\d+) (.+)$", tit)
        texto = f"{m.group(1)}\t{m.group(2)}" if m else tit
        r = p.add_run(f"{texto}\t{paginas.get(tit, 0)}")
        r.bold = True

    # ---------------- parte textual ----------------
    s1 = d.add_section(WD_SECTION.NEW_PAGE)
    s1.header.is_linked_to_previous = False
    hp = s1.header.paragraphs[0]
    hp.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hp.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    _campo_pagina(hp)

    primeira = True
    anterior = ""
    for l in linhas:
        tipo, _, resto = l.partition("|")
        if tipo == "H1":
            p = _par(d, resto, alinhar=WD_ALIGN_PARAGRAPH.LEFT, estilo="Heading 1", quebra=not primeira)
            primeira = False
            _branco(d)
        elif tipo == "HP":
            p = _par(d, resto, alinhar=WD_ALIGN_PARAGRAPH.CENTER, estilo="Heading 1", quebra=True)
            _branco(d)
        elif tipo == "H2":
            if anterior not in ("H1", "HP"):
                _branco(d)
            _par(d, resto, alinhar=WD_ALIGN_PARAGRAPH.LEFT, estilo="Heading 2")
            _branco(d)
        elif tipo == "P":                       # frase que abre alíneas (termina em ":") fica na página delas
            _par(d, resto, recuo1=1.25, manter=resto.rstrip().endswith(":"))
        elif tipo == "N":
            num, _, txt = resto.partition("|")
            _par(d, f"{num} {txt}", recuo1=0, manter=txt.rstrip().endswith(":"))
        elif tipo == "A":
            letra, _, txt = resto.partition("|")
            p = _par(d, f"{letra}\t{txt}", esq=2.0, recuo1=-0.75)
            p.paragraph_format.tab_stops.add_tab_stop(Cm(2.0))
        elif tipo == "R":
            if anterior == "R":
                _branco(d, simples=True, manter=False)
            p = _par(d, resto, alinhar=WD_ALIGN_PARAGRAPH.LEFT, simples=True)
            p.paragraph_format.first_line_indent = Cm(0)
        elif l == "QUADRO1":
            _quadro(d, QUADRO1)
        elif l == "QUADRO2":
            _quadro(d, QUADRO2, logo_apos_titulo=(anterior == "HP"))
        elif l == "FIGURA1":
            _figura(d, imagem)
        elif l == "ASSINATURA":
            d.paragraphs[-1].paragraph_format.keep_with_next = True
            _branco(d)
            _par(d, "São Carlos, 7 de dezembro de 2026.", alinhar=WD_ALIGN_PARAGRAPH.RIGHT, manter=True)
            _branco(d); _branco(d)
            for i, txt in enumerate(("_____________________________________________", "**MERGEDESK**",
                                     "CNPJ nº 67.715.244/0001-21", "Antonio Augusto Rigoni Stefano",
                                     "Titular e Encarregado pelo Tratamento de Dados Pessoais")):
                _par(d, txt, alinhar=WD_ALIGN_PARAGRAPH.CENTER, simples=True, manter=(i < 4))
        else:
            raise ValueError(f"linha não reconhecida: {l[:60]}")
        anterior = tipo if "|" in l else l
    d.save(str(destino))
    return titulos


def pdf_do_word(docx_path: Path, pdf_path: Path):
    ps = (f"$w = New-Object -ComObject Word.Application; $w.Visible = $false; $w.DisplayAlerts = 0; "
          f"try {{ $d = $w.Documents.Open('{docx_path}', $false, $true); $d.SaveAs2('{pdf_path}', 17); $d.Close(0) }} "
          f"finally {{ $w.Quit() }}")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], check=True, timeout=300)


def paginas_das_secoes(pdf_path: Path, titulos: list[str]) -> tuple[dict[str, int], dict]:
    import pymupdf
    doc = pymupdf.open(str(pdf_path))
    achou: dict[str, int] = {}
    for i, pg in enumerate(doc):
        if i < 1:
            continue
        linhas = [ln.strip() for ln in pg.get_text("text").splitlines()]
        if "SUMÁRIO" in linhas:
            continue
        for t in titulos:
            if t not in achou and t in linhas:
                achou[t] = i + 1
    rosto = doc[0]
    blocos = rosto.get_text("dict")["blocks"]
    ys = [l["bbox"][3] for b in blocos for l in b.get("lines", [])]
    info = {"paginas": len(doc), "rosto_ultimo_y": max(ys) if ys else 0, "rosto_altura": rosto.rect.height,
            "p2": doc[1].get_text("text").strip()[:20]}
    return achou, info


def main():
    saida = Path(sys.argv[1]).resolve()
    saida.mkdir(parents=True, exist_ok=True)
    imagem = AQUI / "figura1.png"
    docx_path, pdf_path = saida / f"{NOME}.docx", saida / f"{NOME}.pdf"
    ajuste = 220.0
    paginas: dict[str, int] = {}
    for passagem in range(4):
        titulos = montar(paginas, docx_path, imagem, ajuste)
        pdf_do_word(docx_path, pdf_path)
        novas, info = paginas_das_secoes(pdf_path, titulos)
        print(f"passagem {passagem + 1}: {info}")
        faltam = [t for t in titulos if t not in novas]
        if faltam:
            print("títulos não achados no PDF:", faltam)
        # folha de rosto: "São Carlos / 2026" no pé da página, sem passar para a seguinte
        alvo = info["rosto_altura"] - Cm(2).pt - 4
        if not info["p2"].startswith("SUMÁRIO"):
            ajuste -= 40
        elif abs(info["rosto_ultimo_y"] - alvo) > 6:
            ajuste += alvo - info["rosto_ultimo_y"]
        if novas == paginas and abs(info["rosto_ultimo_y"] - alvo) <= 6 and info["p2"].startswith("SUMÁRIO"):
            break
        paginas = novas
    print({t: paginas.get(t) for t in titulos})
    print("ok:", docx_path, pdf_path)


if __name__ == "__main__":
    main()
