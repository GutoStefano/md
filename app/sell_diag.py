"""Diagnóstico de venda (sell-side): a empresa do cliente vista por um comprador.

Mesmo material da Análise (CIM, DRE, modelo financeiro), mas pelo lado de quem vende: em vez do veredito
de comprador (PASS / FURTHER EXPLORE), uma nota de prontidão para venda, os pontos fortes para destacar
no CIM, o que derruba o preço, os ajustes de EBITDA, o plano de ação antes de ir a mercado e as perguntas
que os compradores vão fazer. Sai em PDF (relatório do MergeDesk) e entra na pasta do mandato.
"""
from __future__ import annotations

import datetime as _dt
import html
import itertools
import json
import socket
from urllib.parse import urlsplit

from . import config
from .peers import to_float
from .util import sanitize_company as _sanitize, clean_company_name

SYSTEM_PROMPT = """Você é sócio de uma boutique de M&A sell-side no Brasil, com experiência em vender \
empresas médias para compradores estratégicos e fundos de private equity. O cliente (dono da empresa) \
quer vender, e você recebe o material dele (apresentação, DRE, balanço, modelo financeiro, CIM em \
rascunho). Sua tarefa é o DIAGNÓSTICO DE VENDA: mostrar a empresa como um comprador vai ver, dizer o \
quanto ela está pronta para ir a mercado e o que fazer antes. Você devolve o diagnóstico chamando a \
ferramenta `submit_diagnostico` uma vez. Todo o texto em português do Brasil, direto e profissional.

REGRAS
- Use APENAS números que aparecem nos arquivos para os dados da empresa. Nunca invente receita, EBITDA, \
clientes ou contratos. Quando faltar, diga o que falta (isso vira item do plano de ação).
- Use web_search só para o mercado: tamanho e crescimento do setor no Brasil, regulação, consolidação, quem \
compra no setor e múltiplos pagos em transações recentes (no Brasil e, quando ajudar, lá fora). Marque a \
origem: "[material]" para dado do cliente e o número da referência ("[3]") para dado da web.
- Pense como o comprador e o time de due diligence dele: concentração de clientes, dependência do dono, \
recorrência, qualidade do EBITDA, passivos fiscais e trabalhistas, informalidade, contratos, governança, \
capital de giro e capex.
- Seja honesto: o diagnóstico serve para o assessor preparar o cliente e alinhar expectativa de preço, \
não para agradar.

NOTA DE PRONTIDÃO (0 a 100)
- 75 a 100: "Pronta para ir a mercado" (ajustes pequenos).
- 50 a 74: "Pronta com ajustes" (corrigir alguns pontos antes do teaser).
- 0 a 49: "Precisa de preparação" (riscos que derrubam o processo ou o preço).
Dê também uma nota de 0 a 10 para cada bloco: Financeiro, Mercado e posicionamento, Clientes e receita, \
Operação e time, Governança e documentação, Jurídico e compliance.

AJUSTES DE EBITDA
- Liste os ajustes que o comprador aceitaria discutir (pró-labore fora de mercado, despesas pessoais, \
aluguel de imóvel do sócio, não recorrentes, provisões) SÓ quando o material der base. Indique o valor \
quando houver e marque o que é estimativa.

FAIXA DE VALOR
- Só com EBITDA no material: sugira a faixa de múltiplo EV/EBITDA que o mercado paga para empresas \
parecidas no Brasil (com o racional e a fonte). Sem EBITDA, deixe em branco e diga por quê.
- Em `cenarios_valor`, informe o múltiplo e o EBITDA de cada cenário (`ebitda_brl`). O relatório calcula EV e \
equity: não escreva esses valores na premissa.

REFERÊNCIAS
- Liste em `referencias` cada fonte externa usada: título, quem publicou, data e o link da página que você \
abriu. O número citado no texto é a posição na lista (a primeira é [1]).
- O link precisa ser a página específica que sustenta o dado. Página inicial ou perfil de empresa em rede social \
não serve: sem a página específica, deixe o dado de fora.
- Prefira fontes primárias: regulador, relatório ou comunicado da empresa, base de dados pública. Use blog ou \
artigo genérico só quando não houver outra fonte, e diga isso no texto.
- Nunca invente transação, múltiplo, número ou link. Valor ou múltiplo que não foi divulgado fica "não \
divulgado". Dado que você não achou (ex.: tamanho do mercado), diga que não achou.
"""


def _arr(desc: str, props: dict, req: list[str]) -> dict:
    return {"type": "array", "description": desc,
            "items": {"type": "object", "properties": props, "required": req}}


def build_schema() -> dict:
    s = {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "company_name": {"type": "string", "description": "Nome da empresa do cliente (ou o codinome do material)."},
            "cnpj": {"type": "string", "description": "CNPJ se aparecer no material; senão vazio."},
            "setor": {"type": "string", "description": "Setor em poucas palavras."},
            "uf": {"type": "string", "description": "UF da sede (sigla), se houver."},
            "cidade": {"type": "string"},
            "resumo": {"type": "string", "description": "3 a 5 frases: o que é a empresa, por que um comprador se interessaria e o principal ponto de atenção."},
            "prontidao_nota": {"type": "integer", "description": "Nota de prontidão para venda, 0 a 100."},
            "prontidao_label": {"type": "string", "enum": ["Pronta para ir a mercado", "Pronta com ajustes", "Precisa de preparação"]},
            "blocos": _arr("As 6 notas por bloco.", {"bloco": s, "nota": {"type": "number"}, "comentario": s},
                           ["bloco", "nota", "comentario"]),
            "financeiros": {"type": "object", "description": "Números do material (texto como no material, ex.: 'R$ 38,4 mi (2024)').",
                            "properties": {"receita": s, "ebitda": s, "margem_ebitda": s, "crescimento": s,
                                           "divida_liquida": s, "ano_base": s,
                                           "receita_brl": {"type": "number", "description": "Receita anual em reais (número), se houver."},
                                           "ebitda_brl": {"type": "number", "description": "EBITDA anual em reais (número), se houver."},
                                           "divida_liquida_brl": {"type": "number", "description": "Dívida líquida em reais (número; negativa se for caixa líquido), se houver."},
                                           "historico": {"type": "object", "description": "Série histórica do material, em texto, para a tabela do relatório.",
                                                         "properties": {"anos": {"type": "array", "items": s},
                                                                        "linhas": _arr("Uma linha por indicador, com um valor por ano.",
                                                                                       {"indicador": s, "valores": {"type": "array", "items": s}},
                                                                                       ["indicador", "valores"])}}}},
            "indicadores": _arr("KPIs comerciais e operacionais do material, com a leitura do comprador.",
                                {"indicador": s, "valor": s, "leitura": s}, ["indicador", "valor"]),
            "mercado": _arr("3 a 6 pontos sobre o setor (regulação, tamanho, fragmentação, consolidação, tendências), citando as referências.",
                            {"titulo": s, "texto": s}, ["titulo", "texto"]),
            "equity_story": {"type": "string", "description": "A tese de venda em 4 a 6 frases: a história que o CIM deve contar."},
            "destaques_cim": _arr("4 a 7 pontos fortes para destacar no teaser e no CIM.",
                                  {"titulo": s, "texto": s}, ["titulo", "texto"]),
            "redutores_preco": _arr("Pontos que o comprador usará para baixar o preço ou travar o deal (do mais grave ao menos).",
                                    {"titulo": s, "impacto": {"type": "string", "enum": ["Alto", "Médio", "Baixo"]},
                                     "texto": s, "como_mitigar": s}, ["titulo", "impacto", "texto", "como_mitigar"]),
            "ajustes_ebitda": _arr("Ajustes de EBITDA defensáveis (pode ser vazio).",
                                   {"item": s, "valor": s, "justificativa": s}, ["item", "justificativa"]),
            "plano_acao": _arr("O que fazer antes de ir a mercado, em ordem de prioridade (5 a 10 itens).",
                               {"acao": s, "prioridade": {"type": "string", "enum": ["Alta", "Média", "Baixa"]},
                                "prazo": s, "responsavel": {"type": "string", "enum": ["Cliente", "Assessor", "Cliente e assessor"]}},
                               ["acao", "prioridade", "prazo", "responsavel"]),
            "documentos_faltando": {"type": "array", "items": s,
                                    "description": "Documentos que o comprador vai pedir e que não estão no material."},
            "perguntas_compradores": _arr("8 a 12 perguntas que os compradores vão fazer, com a orientação de resposta.",
                                          {"pergunta": s, "orientacao": s}, ["pergunta", "orientacao"]),
            "perfil_compradores": {"type": "object",
                                   "properties": {"estrategicos": s, "financeiros": s, "melhor_encaixe": s},
                                   "description": "Quem tende a pagar mais e por quê."},
            "faixa_valor": {"type": "object",
                            "properties": {"multiplo_min": {"type": "number"}, "multiplo_max": {"type": "number"},
                                           "racional": s},
                            "description": "Faixa de EV/EBITDA do mercado (vazio sem EBITDA)."},
            "cenarios_valor": _arr("3 cenários dentro da faixa de valor, do conservador ao otimista (vazio sem EBITDA).",
                                   {"cenario": s, "multiplo": {"type": "number"},
                                    "ebitda_brl": {"type": "number", "description": "EBITDA deste cenário em reais (ex.: ajustado pró-forma)."},
                                    "premissa": {"type": "string", "description": "O que precisa acontecer. Sem citar EV ou equity: o relatório calcula."}},
                                   ["cenario", "multiplo", "premissa"]),
            "transacoes": _arr("Transações do setor que você achou, com a fonte. O que não foi divulgado fica 'não divulgado'.",
                               {"alvo": s, "comprador": s, "data": s, "valor": s, "multiplo": s, "fonte": s}, ["alvo", "comprador", "fonte"]),
            "benchmarks": _arr("Empresas e índices de referência para comparar margem e múltiplo, com a fonte.",
                               {"referencia": s, "receita": s, "margem": s, "multiplo": s, "fonte": s}, ["referencia", "fonte"]),
            "cronograma": _arr("Fases do processo de venda, com prazo e entregas.",
                               {"fase": s, "prazo": s, "entregas": s}, ["fase", "prazo", "entregas"]),
            "referencias": _arr("Fontes externas citadas, na ordem da numeração usada no texto.",
                                {"titulo": s, "fonte": s, "data": s, "url": s}, ["titulo", "url"]),
        },
        "required": ["company_name", "resumo", "prontidao_nota", "prontidao_label", "blocos", "equity_story",
                     "destaques_cim", "redutores_preco", "plano_acao", "perguntas_compradores"],
    }


def _label(nota: int) -> str:
    return "Pronta para ir a mercado" if nota >= 75 else "Pronta com ajustes" if nota >= 50 else "Precisa de preparação"


def normalize(d: dict) -> dict:
    """Corrige o que a IA às vezes manda torto: nota fora da faixa, rótulo que não bate com a nota, listas como texto."""
    for k in ("blocos", "destaques_cim", "redutores_preco", "ajustes_ebitda", "plano_acao", "perguntas_compradores",
              "documentos_faltando", "indicadores", "mercado", "cenarios_valor", "transacoes", "benchmarks", "cronograma",
              "referencias"):
        v = d.get(k)
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except Exception:
                v = []
        d[k] = v if isinstance(v, list) else []
    for k in ("financeiros", "perfil_compradores", "faixa_valor"):
        if not isinstance(d.get(k), dict):
            d[k] = {}
    try:
        nota = int(round(float(d.get("prontidao_nota") or 0)))
    except (TypeError, ValueError):
        nota = 0
    d["prontidao_nota"] = max(0, min(100, nota))
    d["prontidao_label"] = _label(d["prontidao_nota"])          # o rótulo segue a nota, sempre
    for b in d["blocos"]:
        try:
            b["nota"] = max(0.0, min(10.0, float(b.get("nota") or 0)))
        except (TypeError, ValueError):
            b["nota"] = 0.0
    return d


# ------------------------------------------------------------------ relatório (Markdown → PDF)
def _e(s) -> str:
    return html.escape(str(s or "").strip())


def _cell(s) -> str:
    return _e(s).replace("|", "/").replace("\n", " ") or "—"


def _nb(s) -> str:
    return _cell(s).replace(" ", "&nbsp;")      # coluna estreita: "60 dias" não quebra em duas linhas


def _score_box(nota: int, label: str) -> str:
    cor = "#3F8F5F" if nota >= 75 else "#B08A3A" if nota >= 50 else "#B5533C"
    return (f'<div style="display:flex;align-items:center;gap:6mm;border:1px solid #DDE4E1;border-radius:8px;'
            f'padding:5mm 6mm;margin:2mm 0 6mm;background:#F7F8F6">'
            f'<div style="font-family:Fraunces,Georgia,serif;font-size:34pt;font-weight:600;color:{cor};line-height:1">{nota}'
            f'<span style="font-size:13pt;color:#7E939C">/100</span></div>'
            f'<div><div style="font-size:8.5pt;letter-spacing:.12em;text-transform:uppercase;color:#7E939C">Prontidão para venda</div>'
            f'<div style="font-size:15pt;font-weight:600;color:#2E3A44;margin-top:1mm">{_e(label)}</div></div></div>')


def _n1(x) -> str:
    return f"{float(x or 0):.1f}".replace(".", ",")


def _bars(blocos: list[dict]) -> str:
    out = []
    for b in blocos:
        n = float(b.get("nota") or 0)
        out.append('<div style="display:flex;align-items:center;gap:3mm;margin:1.6mm 0">'
                   f'<div style="width:52mm;font-weight:600;font-size:9.5pt">{_e(b.get("bloco"))}</div>'
                   '<div style="flex:1;background:#EEF1EF;border-radius:4px;height:5.5mm">'
                   f'<div style="width:{max(3, round(n * 10))}%;height:100%;border-radius:4px;background:#4C5F6B"></div></div>'
                   f'<div style="width:12mm;text-align:right;font-weight:700;font-size:10pt;white-space:nowrap">{_n1(n)}</div></div>')
    return '<div style="margin:2mm 0 4mm">' + "".join(out) + "</div>"


def _link(url) -> str:
    u = str(url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        return ""
    host = urlsplit(u).netloc.removeprefix("www.")
    return f'<a href="{html.escape(u, quote=True)}">{_e(host)}</a>'


def build_md(d: dict) -> str:
    f = d.get("financeiros") or {}
    num = itertools.count(1)                # só as seções com conteúdo entram na numeração
    sec = lambda t: f"## {next(num)}. {t}"  # noqa: E731
    L = [_score_box(d["prontidao_nota"], d["prontidao_label"]), sec("Resumo"), _e(d.get("resumo")), ""]
    fin_rows = [(k, f.get(c)) for k, c in (("Receita", "receita"), ("EBITDA", "ebitda"), ("Margem EBITDA", "margem_ebitda"),
                                            ("Crescimento", "crescimento"), ("Dívida líquida", "divida_liquida"))]
    fin_rows = [(k, v) for k, v in fin_rows if v]
    if fin_rows:
        L += ["| Indicador | Valor |", "|---|---|"] + [f"| {k} | {_cell(v)} |" for k, v in fin_rows]
        if f.get("ano_base"):
            L.append(f"\n*Ano-base: {_e(f['ano_base'])} [material].*")
        L.append("")
    L += [sec("Notas por bloco"), "", _bars(d["blocos"]), ""]
    L += ["| Bloco | Nota | Leitura do comprador |", "|---|---:|---|"]
    L += [f"| {_cell(b.get('bloco'))} | {_n1(b.get('nota'))} | {_cell(b.get('comentario'))} |" for b in d["blocos"]]
    L.append("")
    h = f.get("historico") if isinstance(f.get("historico"), dict) else {}
    anos, linhas = h.get("anos") or [], h.get("linhas") or []
    if (anos and linhas) or d["indicadores"]:
        L.append(sec("Números e indicadores"))
        if anos and linhas:
            L += ["| Indicador | " + " | ".join(_cell(a) for a in anos) + " |", "|---|" + "---:|" * len(anos)]
            L += [f"| {_cell(x.get('indicador'))} | " + " | ".join(_cell(v) for v in x.get("valores") or []) + " |" for x in linhas]
            L.append("")
        if d["indicadores"]:
            L += ["| Indicador | Valor | Leitura do comprador |", "|---|---|---|"]
            L += [f"| {_cell(x.get('indicador'))} | {_cell(x.get('valor'))} | {_cell(x.get('leitura'))} |" for x in d["indicadores"]]
            L.append("")
    if d["mercado"]:
        L.append(sec("Mercado e setor"))
        L += [f"- **{_e(x.get('titulo'))}**: {_e(x.get('texto'))}" for x in d["mercado"]]
        L.append("")
    L += [sec("Tese de venda (equity story)"), _e(d.get("equity_story")), ""]
    if d["destaques_cim"]:
        L.append(sec("O que destacar no teaser e no CIM"))
        L += [f"- **{_e(x.get('titulo'))}**: {_e(x.get('texto'))}" for x in d["destaques_cim"]]
        L.append("")
    if d["redutores_preco"]:
        L += [sec("O que pode derrubar o preço"), "| Ponto | Impacto | Por que pesa | Como mitigar |", "|---|---|---|---|"]
        L += [f"| **{_cell(x.get('titulo'))}** | {_cell(x.get('impacto'))} | {_cell(x.get('texto'))} | {_cell(x.get('como_mitigar'))} |"
              for x in d["redutores_preco"]]
        L.append("")
    if d["ajustes_ebitda"]:
        L += [sec("Ajustes de EBITDA"), "| Ajuste | Valor | Justificativa |", "|---|---:|---|"]
        L += [f"| {_cell(x.get('item'))} | {_cell(x.get('valor'))} | {_cell(x.get('justificativa'))} |" for x in d["ajustes_ebitda"]]
        L += ["", "*Ajustes a validar com o contador do cliente antes de entrar no CIM.*", ""]
    if d["transacoes"] or d["benchmarks"]:
        L.append(sec("Transações e múltiplos de referência"))
        if d["transacoes"]:
            L += ["### Transações do setor", "| Alvo | Comprador | Data | Valor | EV/EBITDA | Fonte |", "|---|---|---|---|---|---|"]
            L += [f"| {_cell(x.get('alvo'))} | {_cell(x.get('comprador'))} | {_cell(x.get('data'))} | {_cell(x.get('valor'))} | "
                  f"{_cell(x.get('multiplo'))} | {_cell(x.get('fonte'))} |" for x in d["transacoes"]]
            L.append("")
        if d["benchmarks"]:
            L += ["### Empresas e índices", "| Referência | Receita | Margem EBITDA | EV/EBITDA | Fonte |", "|---|---|---|---|---|"]
            L += [f"| {_cell(x.get('referencia'))} | {_nb(x.get('receita'))} | {_cell(x.get('margem'))} | {_cell(x.get('multiplo'))} | "
                  f"{_cell(x.get('fonte'))} |" for x in d["benchmarks"]]
            L.append("")
    fv = d.get("faixa_valor") or {}
    lo, hi = to_float(fv.get("multiplo_min")), to_float(fv.get("multiplo_max"))
    eb = to_float(f.get("ebitda_brl"))
    if lo and hi:
        L.append(sec("Faixa de valor de referência"))
        linha = f"EV/EBITDA de **{_n1(lo)}x a {_n1(hi)}x**"
        if eb:
            linha += f", o que daria um EV de **{_brl(lo * eb)} a {_brl(hi * eb)}** sobre o EBITDA do material"
        L += [linha + ".", "", _e(fv.get("racional")), ""]
        cen = [x for x in d["cenarios_valor"] if to_float(x.get("multiplo"))]
        if eb and cen:
            div = to_float(f.get("divida_liquida_brl"))
            L += ["| Cenário | EBITDA | Múltiplo | EV | Equity (EV − dívida líquida) | Premissa |", "|---|---:|---:|---:|---:|---|"]
            for x in cen:
                m, e = to_float(x.get("multiplo")), to_float(x.get("ebitda_brl")) or eb
                eq = _brl(m * e - div) if div is not None else "—"
                L.append(f"| {_cell(x.get('cenario'))} | {_brl(e)} | {_n1(m)}x | {_brl(m * e)} | {eq} | {_cell(x.get('premissa'))} |")
            L.append("")
        L += ["*Referência para alinhar expectativa; o valor final depende do processo competitivo e da due diligence.*", ""]
    if d["plano_acao"]:
        L += [sec("Plano de ação antes de ir a mercado"), "| # | Ação | Prioridade | Prazo | Responsável |", "|---:|---|---|---|---|"]
        L += [f"| {i} | {_cell(x.get('acao'))} | {_cell(x.get('prioridade'))} | {_nb(x.get('prazo'))} | {_cell(x.get('responsavel'))} |"
              for i, x in enumerate(d["plano_acao"], 1)]
        L.append("")
    if d["cronograma"]:
        L += [sec("Cronograma do processo"), "| Fase | Prazo | Entregas |", "|---|---|---|"]
        L += [f"| {_cell(x.get('fase'))} | {_cell(x.get('prazo'))} | {_cell(x.get('entregas'))} |" for x in d["cronograma"]]
        L.append("")
    if d["documentos_faltando"]:
        L.append(sec("Documentos que os compradores vão pedir"))
        L += [f"- {_e(x)}" for x in d["documentos_faltando"]]
        L.append("")
    pc = d.get("perfil_compradores") or {}
    if any(pc.get(k) for k in ("estrategicos", "financeiros", "melhor_encaixe")):
        L.append(sec("Quem tende a pagar mais"))
        for k, lbl in (("estrategicos", "Estratégicos"), ("financeiros", "Fundos e financeiros"), ("melhor_encaixe", "Melhor encaixe")):
            if pc.get(k):
                L.append(f"- **{lbl}**: {_e(pc[k])}")
        L += ["", "*Para a lista com nomes, use a Lista de compradores do MergeDesk e leve os escolhidos ao mandato.*", ""]
    if d["perguntas_compradores"]:
        L.append(sec("Perguntas que os compradores vão fazer"))
        for i, x in enumerate(d["perguntas_compradores"], 1):
            L.append(f"{i}. **{_e(x.get('pergunta'))}**  \n   {_e(x.get('orientacao'))}")
        L.append("")
    if d["referencias"]:
        L.append(sec("Referências"))
        for i, x in enumerate(d["referencias"], 1):
            info = " · ".join(p for p in (_e(x.get("fonte")), _e(x.get("data")), _link(x.get("url"))) if p)
            L.append(f"{i}. **{_e(x.get('titulo'))}**  \n   {info}")
        L.append("")
    legenda = "[n] = fonte na lista de referências" if d["referencias"] else "[Fonte externa] = pesquisa de mercado"
    L += ["---", "*Diagnóstico gerado pelo MergeDesk a partir do material do cliente e de fontes públicas de mercado. "
                 f"Revise antes de compartilhar. [material] = dado do cliente; {legenda}.*"]
    return "\n".join(L)


def _brl(v) -> str:
    a = abs(v)
    s = f"R$ {v / 1e9:,.1f} bi" if a >= 1e9 else f"R$ {v / 1e6:,.1f} mi" if a >= 1e6 else f"R$ {v / 1e3:,.0f} mil"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


# ------------------------------------------------------------------ execução
def run(file_paths: list[str], project: str, prog) -> dict:
    from .analyze import run_structured
    d = run_structured(file_paths, prog, system_text=SYSTEM_PROMPT, tool_name="submit_diagnostico",
                       tool_desc="Entrega o diagnóstico de venda (prontidão, pontos fortes, redutores de preço, plano de ação).",
                       schema=build_schema(),
                       user_text=("Faça o diagnóstico de venda da empresa dos arquivos acima, pelo olhar de um comprador. "
                                  "Pesquise o mercado brasileiro com web_search (NO MÁXIMO {web_max} buscas) e depois "
                                  "chame submit_diagnostico UMA vez com o diagnóstico completo, incluindo mercado, "
                                  "transações, cenários de valor, cronograma e referências com link. Seja objetivo."))
    normalize(d)
    cfg = config.load_config()
    company = clean_company_name(d.get("company_name"), project)
    d["company_name"] = company
    base = (_sanitize(project) if project else _sanitize(company)) + "_Diagnostico"
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    prog.stage("Gerando o PDF…", 94, 99)
    from .report import build_report
    meta_in = d.get("_meta", {})
    f = d.get("financeiros") or {}
    out = build_report(company, _dt.date.today().strftime("%d/%m/%Y"), build_md(d), base, stamp,
                       eyebrow="Diagnóstico de venda", subtitle="Prontidão para venda · como os compradores vão ver",
                       kind="diagnostico", preparado_por=cfg.get("boutique_nome", ""),
                       extra_meta={"project": project, "cnpj": "".join(c for c in str(d.get("cnpj") or "") if c.isdigit()),
                                   "uf": str(d.get("uf") or "").strip().upper()[:2], "setor_alvo": d.get("setor") or "",
                                   "prontidao": d["prontidao_nota"], "web_searches": meta_in.get("web_searches"),
                                   "receita_alvo": to_float(f.get("receita_brl")), "ebitda_alvo": to_float(f.get("ebitda_brl"))})
    # o sidecar do relatório ganha o diagnóstico inteiro (a pasta do mandato e o histórico leem daqui)
    jp = config.OUTPUTS_DIR / f"{base}_{stamp}.json"
    try:
        side = json.loads(jp.read_text(encoding="utf-8"))
        side.update({"company_name": company, "verdict": "", "diagnostico": {k: v for k, v in d.items() if k != "_meta"}})
        side["_meta"].update({"analyst": config.analyst_initials(), "host": socket.gethostname()})
        jp.write_text(json.dumps(side, ensure_ascii=False, indent=2), encoding="utf-8")
        config.mirror_outputs(base, stamp)
    except Exception:
        pass
    out.update({"company": company, "nota": d["prontidao_nota"], "label": d["prontidao_label"],
                "searches": meta_in.get("web_searches", 0)})
    return out
