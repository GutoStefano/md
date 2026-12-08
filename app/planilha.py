"""Visual único das planilhas que o app gera (06/12/2026, a partir do Q&A redesenhado: "minimalista e bonito").

Duas formas:
- tabela: listas de empresas, contatos, fundos. O cabeçalho fica SEMPRE na linha 1, sem título em cima: CRM
  (Pipedrive, HubSpot, RD), Power Query e o próprio importador do app leem a linha 1 como cabeçalho. Sem faixa colorida:
  título da coluna em negrito cinza com uma régua escura embaixo, linhas separadas por um fio claro, filtro em cada coluna.
- página: abas de texto (Resumo, Como ler, Método e fontes). Bloco de título grande, como o Q&A, e parágrafos.

O Q&A (app/qa.py) é um documento que vai ao vendedor: tem desenho próprio, com as cores e as fontes daqui.
"""
from __future__ import annotations

import math

TINTA, CINZA, CLARO, APAGADO, REGUA, COR = "1F2A30", "6B7780", "A7B1B6", "C2CBCF", "E3E8EA", "2E7D88"
CAB = "4A565D"                                     # texto do cabeçalho da tabela
VERDE, AZUL, AMBAR, ROXO = "2F8A5B", "2563A8", "B7791F", "6B4FA0"
FONTE, FONTE_TITULO, FONTE_CODIGO = "Aptos", "Aptos Display", "Consolas"
FORMATOS = {"int": "#,##0", "dinheiro": "#,##0", "num1": "#,##0.0", "num2": "#,##0.00", "pct": '0.0"%"',
            "fracao": "0.0%", "data": "DD/MM/YYYY", "ano": "0"}
_CENTRO = {"centro", "simnao"}


def fonte(tam: float = 10.5, cor: str = TINTA, negrito: bool = False, nome: str = FONTE, **kw):
    from openpyxl.styles import Font
    return Font(name=nome, size=tam, color=cor, bold=negrito, **kw)


def livro():
    from openpyxl import Workbook
    wb = Workbook()
    wb.properties.creator = "MergeDesk"
    return wb


def aba(wb, nome: str, cor_aba: str | None = None):
    """Aba nova, sem grade. A primeira chamada aproveita a aba vazia que o Workbook já traz."""
    ws = wb.active
    novo = len(wb.worksheets) == 1 and ws.title == "Sheet" and ws.max_row == 1 and ws["A1"].value is None
    if not novo:
        ws = wb.create_sheet(nome)
    ws.title = nome
    ws.sheet_view.showGridLines = False
    if cor_aba:
        ws.sheet_properties.tabColor = cor_aba
    return ws


def _chave(tipo: str, quebra: bool) -> str:
    if quebra:
        return "quebra"
    return "centro" if tipo in _CENTRO else tipo if tipo in FORMATOS else "txt"


def _estilos(wb) -> None:
    """Estilos nomeados das células da tabela, um por tipo de coluna: bem mais rápido que vestir célula por célula
    (a Prospecção sai com até 10 mil linhas)."""
    from openpyxl.styles import Alignment, Border, NamedStyle, Side
    fio = Border(bottom=Side(style="thin", color=REGUA))
    for chave in ("txt", "quebra", "centro", *FORMATOS):
        nome = "md_" + chave
        if nome in wb.named_styles:
            continue
        st = NamedStyle(name=nome)
        st.font, st.border = fonte(), fio
        lado = "right" if chave in FORMATOS else "center" if chave == "centro" else "left"
        # número à direita com um recuo: não encosta no texto da coluna seguinte, que começa colado à esquerda
        st.alignment = Alignment(horizontal=lado, vertical="top" if chave == "quebra" else "center", wrap_text=chave == "quebra",
                                 indent=1 if chave in FORMATOS else 0)
        if chave in FORMATOS:
            st.number_format = FORMATOS[chave]
        wb.add_named_style(st)


def cabecalho(ws, titulos, linha: int = 1, altura: float = 30, tipos=None, col: int = 1) -> None:
    """Linha de títulos: negrito cinza, régua escura embaixo, sem fundo colorido."""
    from openpyxl.styles import Alignment, Border, Side
    regua = Border(bottom=Side(style="medium", color=TINTA))
    for j, t in enumerate(titulos):
        c = ws.cell(linha, col + j, t)
        c.font, c.border = fonte(9.5, CAB, True), regua
        tipo = tipos[j] if tipos else "txt"
        lado = "center" if tipo in _CENTRO else "right" if tipo in FORMATOS else "left"    # alinha com os valores
        c.alignment = Alignment(horizontal=lado, vertical="center", wrap_text=True, indent=1 if lado == "right" else 0)
    ws.row_dimensions[linha].height = altura


def tabela(ws, colunas, linhas, *, linha: int = 1, col: int = 1, fixas: int = 0, filtro: bool = True,
           quebra=(), altura: float | None = 20, cab_altura: float = 30, vazio: str = "", congelar: bool = True) -> int:
    """Escreve uma tabela e devolve a última linha usada.

    colunas: [(título, largura, tipo)]; tipo: txt, centro, simnao, int, dinheiro, num1, num2, pct, fracao, data, ano.
    quebra: posições (base 1) das colunas de texto longo, que quebram linha (a linha cresce sozinha no Excel).
    fixas: colunas que ficam paradas ao rolar para o lado."""
    from openpyxl.utils import get_column_letter
    _estilos(ws.parent)
    tipos = [c[2] if len(c) > 2 else "txt" for c in colunas]
    cabecalho(ws, [c[0] for c in colunas], linha, cab_altura, tipos, col)
    estilo = ["md_" + _chave(t, j in quebra) for j, t in enumerate(tipos, 1)]
    r = linha
    for valores in linhas:
        r += 1
        for j, v in enumerate(valores):
            ws.cell(r, col + j, v).style = estilo[j]
        if altura and not quebra:
            ws.row_dimensions[r].height = altura
    if not linhas and vazio:
        r += 1
        ws.cell(r, col, vazio).font = fonte(10.5, CINZA)
    for j, c in enumerate(colunas):
        if c[1]:
            ws.column_dimensions[get_column_letter(col + j)].width = c[1]
    if congelar:
        ws.freeze_panes = f"{get_column_letter(col + fixas)}{linha + 1}"
    if filtro and linhas:
        ws.auto_filter.ref = f"{get_column_letter(col)}{linha}:{get_column_letter(col + len(colunas) - 1)}{r}"
    return r


def link(cel, url: str) -> None:
    cel.hyperlink = url
    cel.font = fonte(10.5, AZUL, underline="single")


def _linhas_de(txt: str, largura: float) -> int:
    """Linhas que um texto ocupa numa célula com quebra (Aptos 10,5: ~1,05 letra por unidade de largura)."""
    por_linha = max(int(largura * 1.05), 10)
    return sum(max(math.ceil(len(p) / por_linha), 1) for p in str(txt or "").split("\n"))


def pagina(ws, rotulo: str, titulo: str, sub: str = "", blocos=(), larguras=(30, 100)) -> int:
    """Aba de texto: bloco de título (como o Q&A) e os blocos. Devolve a próxima linha livre.

    blocos: ("h", texto) seção; ("p", texto) parágrafo; ("kv", rótulo, valor) par; ("",) espaço.
    larguras: colunas B em diante (a A é margem). Parágrafo ocupa todas; no par, o rótulo fica na B e o valor no resto."""
    from openpyxl.styles import Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    ultima = get_column_letter(1 + len(larguras))
    ws.column_dimensions["A"].width = 3
    for j, w in enumerate(larguras, 2):
        ws.column_dimensions[get_column_letter(j)].width = w
    for r, h in ((1, 14), (2, 16), (3, 34), (4, 18), (5, 8), (6, 12)):
        ws.row_dimensions[r].height = h
    ws["B2"], ws["B2"].font = rotulo.upper(), fonte(9, COR, True)
    ws["B3"], ws["B3"].font = titulo, fonte(22, TINTA, nome=FONTE_TITULO)
    if sub:
        ws["B4"], ws["B4"].font = sub, fonte(10, CINZA)
    for c in ("B2", "B3", "B4"):
        ws[c].alignment = Alignment(vertical="center")
    regua = Border(bottom=Side(style="thin", color=TINTA))
    for j in range(2, 2 + len(larguras)):
        ws.cell(5, j).border = regua
    total, resto = sum(larguras), sum(larguras[1:]) or larguras[0]
    topo = Alignment(wrap_text=True, vertical="top")
    r = 7
    for b in blocos:
        tipo = b[0] if b else ""
        if tipo == "h":
            if r > 7:
                ws.row_dimensions[r].height = 10
                r += 1
            ws.cell(r, 2, str(b[1]).upper()).font = fonte(9, COR, True)
            ws.row_dimensions[r].height = 20
        elif tipo == "p":
            c = ws.cell(r, 2, b[1])
            c.font, c.alignment = fonte(), topo
            if len(larguras) > 1:
                ws.merge_cells(f"B{r}:{ultima}{r}")
            ws.row_dimensions[r].height = 15 * _linhas_de(b[1], total) + 5
        elif tipo == "kv":
            k = ws.cell(r, 2, b[1])
            k.font, k.alignment = fonte(10, CINZA, True), topo
            v = ws.cell(r, 3 if len(larguras) > 1 else 2, b[2])
            v.font, v.alignment = fonte(), topo
            if len(larguras) > 2:
                ws.merge_cells(f"C{r}:{ultima}{r}")
            ws.row_dimensions[r].height = 15 * max(_linhas_de(b[2], resto), _linhas_de(b[1], larguras[0])) + 5
        else:
            ws.row_dimensions[r].height = 8
        r += 1
    return r


def salvar(wb, caminho, marca: bool = True) -> None:
    wb.save(str(caminho))
    if marca:
        from .marca import stamp
        stamp(str(caminho))                                      # marca d'água invisível (licença que gerou)
