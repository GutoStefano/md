"""Q&A (data request) de uma empresa analisada: a lista de perguntas para o vendedor/assessor, em Excel.

Parte da análise já feita (Scorecard + PIM: números, justificativas, riscos, red team, pontos em aberto)
e, quando os arquivos originais ainda estão neste computador, do texto deles. Uma chamada à IA do
MergeDesk devolve as perguntas por tópico; o Excel segue o modelo de Q&A (ID · Tópico · Item · Status),
neutro: sem nome de fundo, investidor ou da avaliação interna.
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import re
import socket
from pathlib import Path

from . import ai, config, tese

TOPICS = ["Transação", "Estratégia e posicionamento", "Comercial", "Operacional", "Pessoas e gestão", "Financeiro",
          "Fiscal e tributário", "Jurídico e regulatório", "Tecnologia e sistemas", "ESG"]
STATUS = ["Pendente", "Em andamento", "Respondido", "Não se aplica"]
_SRC_MAX = 150_000                     # caracteres do texto original dos arquivos (o resto da análise vai inteiro)

SYSTEM = f"""Você é analista sênior de M&A no Brasil e prepara o Q&A (data request) que será ENVIADO à empresa-alvo e ao
assessor do vendedor, na fase de due diligence de uma aquisição.

Recebe a análise interna já feita (scorecard com justificativas, métricas financeiras, PIM, riscos, red team e
perguntas em aberto) e, às vezes, o texto dos documentos originais (CIM, teaser, planilhas).

Escreva de 30 a 45 itens que esclareçam o que falta para decidir e precificar o deal:
- Perguntas ESPECÍFICAS desta empresa, citando números, anos, linhas e fatos do material. Exemplos de tom:
  "O que explica o salto de receita (+28%) e de margem EBITDA (17,9% → 24,3%) em 2025?";
  "Qual % da receita é recorrente/contratada vs. spot, e qual a duração média e as cláusulas dos contratos?";
  "Há algum fator que explique a volatilidade da linha 'Serviços profissionais contratados - PJ'?".
- Priorize: pontos marcados como incertos (?) no scorecard, riscos e contrapontos do red team, premissas não
  comprovadas, saltos e inconsistências nos números, concentração de clientes e fornecedores, dependência de
  pessoas-chave, qualidade do EBITDA (ajustes, itens não recorrentes), capital de giro, capex, dívidas e
  contingências, contratos relevantes, licenças e regulação, e a motivação e o formato da transação.
- Inclua também pedidos objetivos de dados quando fizer sentido (ex.: "Enviar a receita por cliente (top 20) dos
  últimos 3 anos, com a margem de cada um").
- Tópicos permitidos, nesta ordem: {", ".join(TOPICS)}. Dentro de cada tópico, as mais importantes primeiro.
  Não precisa usar todos os tópicos.
- Uma pergunta (ou pedido) por item, direta, em português do Brasil, com no máximo ~230 caracteres. Sem numeração.

O documento vai para o vendedor, então seja neutro e profissional:
- NÃO mencione fundo, investidor, search fund, comprador, veredito, nota, scorecard, "red flag", "PASS",
  "EXPLORE" nem a avaliação interna. Não cite pessoas físicas pelo nome (use "o sócio-fundador", "o CEO").
- NUNCA revele limites, tetos ou critérios de quem compra, mesmo que apareçam na análise (ex.: "acima do limite de
  8%", "teto de R$ 100 mi"): pergunte o fato, sem dizer qual valor seria aceitável.
- Não faça perguntas cuja resposta já está clara no material.

Entregue chamando a ferramenta submit_qa UMA vez."""


def _schema() -> dict:
    return {"type": "object", "properties": {"items": {"type": "array", "minItems": 15, "maxItems": 60, "items": {
        "type": "object", "properties": {"topico": {"type": "string", "enum": TOPICS}, "item": {"type": "string"}},
        "required": ["topico", "item"]}}}, "required": ["items"]}


# ---------------------------------------------------------------------------- análise de origem
def find_analysis(file: str) -> Path:
    """Arquivo da análise (.pptx ou .json) → o JSON da análise, aqui ou na pasta da equipe."""
    stem = Path(str(file or "")).stem
    if not stem or "/" in file or "\\" in file:
        raise FileNotFoundError("Análise não encontrada.")
    for d in config.output_dirs():
        p = d / f"{stem}.json"
        if p.exists():
            return p
    raise FileNotFoundError("Não encontrei os dados desta análise. Rode a análise de novo para gerar o Q&A.")


def source_text(analysis: dict) -> str:
    """Texto dos arquivos originais da análise, se ainda estiverem neste computador."""
    m = analysis.get("_meta") or {}
    d, files = m.get("src_dir") or "", m.get("src_files") or []
    if not d or not files or "/" in d or "\\" in d:
        return ""
    folder = config.UPLOADS_DIR / d
    paths = [str(folder / f) for f in files if (folder / f).exists() and "/" not in f and "\\" not in f]
    if not paths:
        return ""
    try:
        from .extract import extract_text
        txt = extract_text(paths)
    except Exception:
        return ""
    return txt[:_SRC_MAX]


def _brief(analysis: dict) -> str:
    # fora o que só serve à decisão interna e traz os limites do comprador; o que importa para as perguntas segue no scorecard, no PIM e no red team
    keep = {k: v for k, v in analysis.items() if k not in ("_meta", "analyst", "date", "verdict", "pass_flags", "slide3")}
    fm = keep.get("financial_metrics")
    if isinstance(fm, dict):
        keep["financial_metrics"] = {k: v for k, v in fm.items() if k != "ev_vs_bar"}
    return json.dumps(keep, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------------------- IA
def generate(analysis: dict, src: str, prog) -> list[dict]:
    s = ai.current()
    content = [{"type": "text", "text": "ANÁLISE INTERNA (JSON):\n" + _brief(analysis)}]
    if src:
        content.append({"type": "text", "text": "TEXTO DOS DOCUMENTOS ORIGINAIS (pode estar cortado):\n" + src})
    content.append({"type": "text", "text": "Monte o Q&A desta empresa e chame submit_qa."})
    tools = [{"name": "submit_qa", "description": "Entrega a lista de perguntas do Q&A, por tópico.", "input_schema": _schema()}]
    messages = [{"role": "user", "content": content}]
    prog.stage("Escrevendo as perguntas…", 20, 80)
    model = ai.MODEL
    msg = ai.stream(s, system=SYSTEM, tools=tools, messages=messages, prog=prog, model=model, max_tokens=min(s.max_tokens, 24000))
    if getattr(msg, "stop_reason", None) == "refusal":
        msg = ai.stream(s, system=SYSTEM, tools=tools, messages=messages, prog=prog, model=ai.MODEL_FALLBACK,
                        max_tokens=min(s.max_tokens, 24000))
    block = next((b for b in msg.content if getattr(b, "type", None) == "tool_use" and b.name == "submit_qa"), None)
    if block is None:
        messages += [{"role": "assistant", "content": msg.content}, {"role": "user", "content": "Agora chame submit_qa."}]
        msg = ai.stream(s, system=SYSTEM, tools=tools, messages=messages, prog=prog, model=model, max_tokens=min(s.max_tokens, 24000))
        block = next((b for b in msg.content if getattr(b, "type", None) == "tool_use" and b.name == "submit_qa"), None)
    if block is None:
        raise RuntimeError("A IA não devolveu as perguntas. Tente de novo.")
    return sem_limites(clean_items((block.input or {}).get("items") or []), analysis)


_BAN = re.compile(r"\b(search fund|fundo de (investimento|private equity)|red flag|veredito|scorecard|batis|deal-?breakers?"
                  r"|tese (do fundo|de investimento)|limites? (do|da|de nosso|de nossa) (fundo|tese|comprador|investidor))\b", re.I)
_RX_LIMITE = re.compile(r"\b(limites?|tetos?|m[aá]ximo|m[ií]nimo|aceit[aá]ve(l|is))\b", re.I)


def sem_limites(items: list[dict], analysis: dict) -> list[dict]:
    """O documento vai ao vendedor: item que fala em limite junto com o valor de um limite próprio do usuário sai."""
    t = (analysis.get("_meta") or {}).get("tese")
    limites = t.get("custom_limits") if isinstance(t, dict) else None
    if not isinstance(limites, list):
        return items
    valores = []
    for c in limites:
        if not isinstance(c, dict) or tese.tipo_proprio(c) == "simnao":      # sim/não não tem número para vazar
            continue
        for campo in ("valor", "valor2"):                                    # na faixa, os dois extremos são limites
            if isinstance(c.get(campo), (int, float)) and not isinstance(c.get(campo), bool):
                # com a unidade: "10%" é o limite; "os 10 maiores contratos" não é (o Q&A real da Bremmen perdeu uma pergunta assim)
                partes = re.findall(r"[\d.,]+|[^\d\s]+", tese.fmt_limite(c[campo], str(c.get("unidade") or "")))
                valores.append(re.compile(r"(?<![\d.,])" + r"\s*".join(map(re.escape, partes)) + r"(?![\d]|[.,]\d)", re.I))
    return [it for it in items if not (_RX_LIMITE.search(it["item"]) and any(v.search(it["item"]) for v in valores))]


def clean_items(items: list) -> list[dict]:
    """Ordem dos tópicos, sem repetição e sem termos internos."""
    order = {t: i for i, t in enumerate(TOPICS)}
    seen, out = set(), []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        t = it.get("topico") if it.get("topico") in order else "Estratégia e posicionamento"
        q = re.sub(r"\s+", " ", str(it.get("item") or "")).strip().lstrip("-•0123456789. ").strip()
        k = q.lower()
        if len(q) < 8 or k in seen or _BAN.search(q):
            continue
        seen.add(k)
        out.append((order[t], i, {"topico": t, "item": q}))
    return [x[2] for x in sorted(out, key=lambda x: (x[0], x[1]))]


# ---------------------------------------------------------------------------- Excel (Q&A)
# Desenho de 06/12/2026 (pedido: "minimalista e bonito que gera impacto"): sem faixas coloridas; título grande, resumo
# vivo (quanto já foi concluído), cabeçalho com régua fina, tópico em cor só na 1ª linha do grupo e status com um ponto
# colorido ("● Pendente"): pendente fica cinza e só o que avança ganha cor. Sem setas de filtro (Ctrl+Shift+L liga).
# O documento vai para o vendedor: sem marca, sem nome de fundo.
from .planilha import APAGADO as _REPETIDO, AZUL, CINZA as _CINZA, CLARO as _CLARO, COR as _COR, REGUA as _REGUA,     TINTA as _TINTA, VERDE                    # noqa: E402  (mesma paleta das outras planilhas do app)
_STATUS_COR = {"Pendente": "8A969C", "Em andamento": AZUL, "Respondido": VERDE, "Não se aplica": "B5BFC4"}
_FMT_STATUS = ';;;"●  "@'                 # o ponto é só formato: o valor da célula continua "Pendente" (lista e contas)
from .planilha import FONTE as _FONTE, FONTE_TITULO as _FONTE_TITULO  # noqa: E402
_CAB = 7                                   # linha do cabeçalho da tabela; os itens começam na seguinte


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def write_xlsx(items: list[dict], title: str, out_path: str, data: _dt.date | None = None) -> None:
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.worksheet.datavalidation import DataValidation

    def fonte(tam=11, cor=_TINTA, negrito=False, nome=_FONTE):
        return Font(name=nome, size=tam, color=cor, bold=negrito)

    nome = re.sub(r"^\s*Q&A\s*·\s*", "", str(title or "")).strip() or "Q&A"
    hoje = (data or _dt.date.today()).strftime("%d/%m/%Y")
    n, f0 = len(items), _CAB + 1
    ult = f0 + max(n, 1) - 1
    col = lambda c: f"{c}{f0}:{c}{ult}"                                           # noqa: E731
    wb = Workbook()
    wb.properties.creator = ""
    ws = wb.active
    ws.title = "Data Request"
    ws.sheet_view.showGridLines = False
    ws.sheet_view.showRowColHeaders = False
    ws.sheet_properties.tabColor = _COR
    for c, w in (("A", 3), ("B", 7), ("C", 27), ("D", 86), ("E", 17), ("F", 3)):
        ws.column_dimensions[c].width = w
    for r, h in ((1, 14), (2, 16), (3, 38), (4, 18), (5, 8), (6, 14), (_CAB, 24)):
        ws.row_dimensions[r].height = h

    # topo: rótulo, nome do projeto e o resumo; à direita, quanto já foi concluído (recalcula ao mudar o status)
    topicos = len({it["topico"] for it in items})
    ws["B2"], ws["B2"].font = "Q&A  ·  DATA REQUEST", fonte(9, _COR, True)
    ws["B3"], ws["B3"].font = nome, fonte(24, _TINTA, nome=_FONTE_TITULO)
    ws["B4"] = f"{_plural(n, 'item', 'itens')} em {_plural(topicos, 'tópico', 'tópicos')}  ·  emitido em {hoje}"
    ws["B4"].font = fonte(10, _CINZA)
    ws["E2"], ws["E2"].font = "CONCLUÍDO", fonte(9, _CINZA, True)
    feitos = f'(COUNTIF({col("E")},"Respondido")+COUNTIF({col("E")},"Não se aplica"))'
    ws["E3"] = f"=IFERROR({feitos}/COUNTA({col('D')}),0)"
    ws["E3"].font, ws["E3"].number_format = fonte(24, _COR, nome=_FONTE_TITULO), "0%"
    ws["E4"] = f'={feitos}&" de "&COUNTA({col("D")})&" itens"'
    ws["E4"].font = fonte(9, _CINZA)
    for c in ("B2", "B3", "B4"):
        ws[c].alignment = Alignment(vertical="center")
    for c in ("E2", "E3", "E4"):
        ws[c].alignment = Alignment(horizontal="right", vertical="center")
    regua = Side(style="thin", color=_TINTA)
    for c in "BCDE":
        ws[f"{c}5"].border = Border(bottom=regua)

    # tabela
    for c, h, lado in zip("BCDE", ("ID", "TÓPICO", "ITEM", "STATUS"), ("center", "left", "left", "center")):
        cel = ws[f"{c}{_CAB}"]
        cel.value, cel.font = h, fonte(9, _CINZA, True)
        cel.alignment = Alignment(horizontal=lado, vertical="center")
        cel.border = Border(bottom=Side(style="medium", color=_TINTA))
    linha = Border(bottom=Side(style="thin", color=_REGUA))
    for i, it in enumerate(items):
        r = f0 + i
        ws.cell(r, 2, i + 1).number_format = "00"                               # ID fixo: a resposta cita o número
        ws.cell(r, 3, it["topico"])
        ws.cell(r, 4, it["item"])
        ws.cell(r, 5, STATUS[0]).number_format = _FMT_STATUS
        estilo = {2: (fonte(10, _CINZA), "center"), 3: (fonte(10, _COR, True), "left"),
                  4: (fonte(11), "left"), 5: (fonte(9.5, _CINZA, True), "center")}
        for c, (fnt, lado) in estilo.items():
            cel = ws.cell(r, c)
            cel.font, cel.border = fnt, linha
            cel.alignment = Alignment(horizontal=lado, vertical="center", wrap_text=c in (3, 4))
        linhas = max(math.ceil(len(it["item"]) / 94), math.ceil(len(it["topico"]) / 30), 1)     # ~96 letras por linha
        ws.row_dimensions[r].height = max(26, 15 * linhas + 11)
    nota = ult + 2
    ws.cell(nota, 2, "Atualize o status de cada item na última coluna; o percentual concluído, no topo, é recalculado.")
    ws.cell(nota, 2).font = fonte(9, _CLARO)

    if items:
        for st, cor in _STATUS_COR.items():                                    # cor do ponto e do texto do status
            ws.conditional_formatting.add(col("E"), FormulaRule(formula=[f'$E{f0}="{st}"'], font=Font(color=cor, bold=True)))
        ws.conditional_formatting.add(col("C"), FormulaRule(                     # tópico repetido fica apagado
            formula=[f"$C{f0}=$C{f0 - 1}"], font=Font(color=_REPETIDO, bold=False)))
        ws.conditional_formatting.add(f"B{f0}:D{ult}", FormulaRule(              # item concluído fica cinza
            formula=[f'OR($E{f0}="Respondido",$E{f0}="Não se aplica")'], font=Font(color=_CLARO)))
        dv = DataValidation(type="list", formula1='"' + ",".join(STATUS) + '"', allow_blank=True)
        dv.error, dv.prompt = "Escolha um status da lista.", "Pendente, Em andamento, Respondido ou Não se aplica"
        ws.add_data_validation(dv)
        dv.add(col("E"))
    ws.freeze_panes = f"A{f0}"

    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top, ws.page_margins.bottom = 0.5, 0.6
    ws.print_title_rows = f"{_CAB}:{_CAB}"
    ws.print_area = f"B1:E{nota}"
    ws.oddFooter.center.text, ws.oddFooter.center.size, ws.oddFooter.center.color = "&P / &N", 8, _CLARO
    wb.save(out_path)
    _valores_iniciais(out_path, {"E3": ("n", "0"), "E4": ("str", f"0 de {n} itens")})
    from .marca import stamp as _marca; _marca(out_path)          # marca d'água invisível (licença que gerou)


def _valores_iniciais(path: str, valores: dict) -> None:
    """Grava o resultado inicial das fórmulas do topo: no Modo Protegido (arquivo vindo por e-mail) o Excel não recalcula
    e mostraria as células vazias. O openpyxl salva a fórmula sem valor."""
    import os
    import tempfile
    import zipfile
    from xml.sax.saxutils import escape
    alvo = "xl/worksheets/sheet1.xml"
    with zipfile.ZipFile(path) as z:
        partes = {i: z.read(i.filename) for i in z.infolist()}
    info = next(i for i in partes if i.filename == alvo)
    xml = partes[info].decode("utf-8")
    for ref, (tipo, v) in valores.items():
        m = re.search(rf'<c r="{ref}"([^>]*)>(<f>.*?</f>)(?:<v\s*/>|<v>[^<]*</v>)?</c>', xml)
        if not m:
            continue
        attrs = re.sub(r'\s+t="[^"]*"', "", m.group(1)) + ("" if tipo == "n" else f' t="{tipo}"')
        xml = xml[:m.start()] + f'<c r="{ref}"{attrs}>{m.group(2)}<v>{escape(v)}</v></c>' + xml[m.end():]
    partes[info] = xml.encode("utf-8")
    fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=str(Path(path).parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for i, dados in partes.items():
                z.writestr(i, dados)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _sanitize(s: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", str(s or "").strip(), flags=re.UNICODE).strip("_")
    return s[:60] or "Empresa"


def run(file: str, prog) -> dict:
    """Gera o Q&A de uma análise: devolve {output, n, company}."""
    src_json = find_analysis(file)
    analysis = json.loads(src_json.read_text(encoding="utf-8"))
    meta = analysis.get("_meta") or {}
    company = analysis.get("company_name") or ""
    project = (meta.get("project") or "").strip()
    prog.stage("Lendo a análise e os documentos…", 5, 15)
    src = source_text(analysis)
    items = generate(analysis, src, prog)
    if len(items) < 5:
        raise RuntimeError("A IA devolveu poucas perguntas. Tente de novo.")
    prog.stage("Montando o Excel…", 90, 97)
    title = project or company
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = "QA_" + _sanitize(project or company)
    out = config.OUTPUTS_DIR / f"{base}_{stamp}.xlsx"
    config.ensure_dirs()
    write_xlsx(items, title, str(out))
    side = {"kind": "qa", "project": project, "source": Path(file).name, "host": socket.gethostname(),
            "author": config.user_name(), "analyst": config.analyst_initials(),
            "n_items": len(items), "with_docs": bool(src)}
    (config.OUTPUTS_DIR / f"{base}_{stamp}.json").write_text(
        json.dumps({"company_name": company, "verdict": "", "_meta": side}, ensure_ascii=False, indent=2), encoding="utf-8")
    config.mirror_outputs(base, stamp)
    return {"output": out.name, "n": len(items), "company": company, "project": project, "with_docs": bool(src)}
