"""Sectoral (industry) deep-dive study → branded MergeDesk PDF report.

The user types a sector; Claude researches the Brazilian market (web search) and
writes a McKinsey-style report in Markdown, which we render into a standardized,
branded PDF.
"""
from __future__ import annotations

import datetime as _dt
import re
import uuid
from pathlib import Path

from . import config, claude_cli, ai
from .report import build_report
from .util import sanitize_company

STUDY_TIMEOUT = 1500  # 25 min — the report is long and research-heavy


def _study_prompt(sector: str, date: str) -> str:
    return f"""Você é um consultor sênior (padrão McKinsey) escrevendo um deep-dive \
setorial para gestores institucionais (buy-side) de um fundo de investimento.

ESCOPO
- Setor: {sector}
- Foco geográfico: BRASIL
- Horizonte: 2020-2030
- Moeda: BRL (R$)
- Data do relatório: {date}
- Fontes: apenas informação pública (web), filings de empresas, dados de governo \
(IBGE, BCB, ministérios, agências reguladoras), associações setoriais, pesquisa \
acadêmica, mídia reputada e datasets abertos.

PESQUISA (use a ferramenta WebSearch) — SEM DESPERDÍCIO
- Pesquise de forma iterativa (6 a 12 buscas) até ter cobertura sólida de dados \
sobre o setor NO BRASIL: tamanho de mercado, CAGR histórico, players, M&A, \
regulação, custos/margens, tendências.
- Seja eficiente: combine temas relacionados numa mesma busca e NÃO repita buscas \
parecidas; pare assim que a cobertura estiver sólida (não busque por buscar).
- Para crescimento, prefira séries históricas; sinalize quando algo for projeção.

SEÇÕES OBRIGATÓRIAS (numeradas, nesta ordem)
1. Sumário Executivo — 400 a 600 palavras, com bullets de destaque e uma frase \
de conclusão ("bottom line") ao final.
2. Definição e Segmentação do Setor — escopo, principais sub-segmentos e elos da \
cadeia de valor.
3. Tamanho de Mercado e Perspectiva de Crescimento — TAM atual, CAGR histórico e \
projeção de 5 anos com pelo menos DOIS cenários. Resuma drivers e inibidores.
4. Contexto Macro — fatores macroeconômicos, demográficos e de política pública.
5. Cenário Competitivo — top 10 empresas por receita, tabela de market share, \
M&A recente e atividade de private equity.
6. Cinco Forças de Porter — classifique cada força (Baixa/Média/Alta) com evidência.
7. Estrutura de Custos e Economics — margem bruta típica, intensidade de capex e \
ciclo de capital de giro.
8. Tecnologia e Tendências de Inovação — temas de P&D, novos modelos de negócio.
9. Regulatório e ESG — regras atuais, legislação pendente, riscos ESG materiais.
10. Nuances Regionais — compare regiões do Brasil (demanda, cadeia, política).
11. Matriz de Riscos — top 5 riscos por probabilidade e impacto, com indicadores \
de alerta antecipado.
12. Implicações Estratégicas para Investidores — três teses acionáveis, cada uma \
com gatilhos, KPIs a monitorar e ilustração de upside/downside.
13. Apêndice — tabelas detalhadas, notas de metodologia e bibliografia completa.

ESTILO E PROFUNDIDADE
- Escreva para leitores buy-side sofisticados; jargão financeiro é ok.
- Alvo: 5000 a 8000 palavras. Denso, preciso, baseado em evidências, sem enrolação.
- NÃO use travessões (—). Use vírgula, parênteses ou ponto.
- Inclua TABELAS em Markdown logo após o parágrafo que as cita; rotule cada tabela.
- Cite fontes com notas numeradas e liste a bibliografia ao final (seção 13).

FORMATO E EXECUÇÃO (EFICIENTE)
- O relatório inteiro deve ser MARKDOWN: títulos com #/##/###, seções numeradas, \
listas com -, tabelas em Markdown (| col | col |).
- NÃO inclua um título de capa (a capa é gerada automaticamente). Comece em \
"## 1. Sumário Executivo".
- Trabalhe assim: primeiro faça as buscas, depois escreva o relatório DE UMA VEZ. \
NÃO escreva rascunhos, NÃO releia o que já escreveu, NÃO reescreva, NÃO faça \
revisão extra — uma passada só (evita retrabalho e acelera bastante).
- Use a ferramenta Write UMA única vez para salvar TODO o relatório em \
'relatorio.md' (apenas o Markdown, nada fora dele) e ENCERRE imediatamente.
- NÃO responda em texto solto: a única saída esperada é o arquivo 'relatorio.md'."""


def _strip_fences(md: str) -> str:
    t = md.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\n", "", t)
        t = re.sub(r"\n```$", "", t)
    return t.strip()


def run_study(sector: str, prog) -> dict:
    sector = (sector or "").strip()
    if not sector:
        raise RuntimeError("Digite o setor que deseja estudar.")

    wd = config.UPLOADS_DIR / ("study_" + uuid.uuid4().hex[:10])
    wd.mkdir(parents=True, exist_ok=True)
    date = _dt.datetime.now().strftime("%d/%m/%Y")

    prog.stage("Iniciando o estudo…", 3, 8)
    prompt = _study_prompt(sector, date)
    try:
        from . import pubdata
        m = pubdata.macro()
        if m.get("selic") is not None:
            prompt = (f"CONTEXTO MACRO ATUAL (Banco Central, {m.get('selic_data','')}): "
                      f"Selic meta {m.get('selic')}% a.a.; IPCA 12m {m.get('ipca_12m')}%; "
                      f"USD/BRL {m.get('usd_brl')}. Use nos números e no cenário.\n\n") + prompt
    except Exception:
        pass
    ibge_cnae, ibge_ind = None, []
    try:                                       # dados oficiais do IBGE (receita por pessoa ocupada do setor)
        from . import ibge
        block, ibge_cnae, ibge_ind = ibge.prompt_block(sector)
        if block:
            prompt = block + "\n\n" + prompt
    except Exception:
        pass
    rais_r, rais_cnae = None, None
    try:                                       # RAIS (Ministério do Trabalho): estabelecimentos por porte, empregos, salário
        from . import ibge, rais
        if not ibge_cnae:
            ibge_cnae = ibge.resolve_cnae(sector)
        if ibge_cnae:
            rais_cnae = ibge.fmt_cnae(ibge_cnae["id"])
            block, rais_r = rais.prompt_block(ibge_cnae["id"])
            if block:
                prompt = block + "\n\n" + prompt
    except Exception:
        pass
    try:
        from . import search as _search
        if _search.available():
            prog.stage("Buscando fontes na web…", 4, 8)
            brief = _search.search_brief(
                f"setor {sector} Brasil tamanho de mercado crescimento players 2025",
                n=6,
                header=(f"FONTES WEB EXTERNAS (busca automática sobre “{sector}” no Brasil) "
                        "— use como ponto de partida e cite as URLs úteis:"))
            if brief:
                prompt = prompt + "\n\n" + brief
    except Exception:
        pass
    md_text, last_result, searches = ai.engine_run(
        str(wd), prompt, "relatorio.md", prog,
        timeout=STUDY_TIMEOUT, write_label="Escrevendo o relatório…", effort="medium")

    md_text = _strip_fences(md_text or last_result or "")
    if len(md_text) < 200:
        raise RuntimeError("O estudo não gerou conteúdo suficiente. Tente de novo.")

    try:                                       # anexo fixo com os números oficiais (não depende da IA)
        from . import ibge
        anexo = ibge.appendix_md(ibge_cnae, ibge_ind)
        if anexo:
            md_text = md_text.rstrip() + "\n\n" + anexo + "\n"
    except Exception:
        pass
    try:                                       # anexo fixo da RAIS (números direto da base)
        from . import rais
        anexo = rais.appendix_md(rais_r, rais_cnae)
        if anexo:
            md_text = md_text.rstrip() + "\n\n" + anexo + "\n"
    except Exception:
        pass

    prog.stage("Montando o relatório…", 95, 99)
    base = sanitize_company(sector)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = build_report(sector, date, md_text, base, stamp,
                       extra_meta={"cnae": ibge_cnae["id"] if ibge_cnae else None})
    out.update({"sector": sector, "searches": searches})
    return out
