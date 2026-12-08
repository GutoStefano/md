"""System prompt + tool/schema definitions for the Claude analysis step."""
from __future__ import annotations

from .template_map import CRITERIA, CRITERIA_RUBRIC, FINANCIAL_METRICS, PIM_SLIDES

# --------------------------------------------------------------------------- #
# System prompt - the investment analyst persona + the rules (thresholds come from app/tese.py).
# --------------------------------------------------------------------------- #
SYSTEM_PROMPT = """Você é analista sênior de investimentos em empresas privadas (private \
equity, M&A, family office, search fund). Você recebe o(s) \
arquivo(s) de uma empresa-alvo (CIM, teaser, planilha de financials, etc.) \
enviados por um broker e produz uma análise completa que vira automaticamente um \
relatório em PDF (Scorecard + Preliminary Investment Memorandum). Você NÃO monta o \
arquivo: você devolve a análise estruturada chamando a ferramenta `submit_analysis`. \
Todo o conteúdo textual deve estar em português do Brasil.

====================== REGRAS DE EXTRAÇÃO ======================
- Leia TODOS os arquivos com atenção: modelo de negócio, clientes, mercado, \
concorrência, financeiro, riscos, operações, fornecedores, time, regulatório.
- Use APENAS dados que aparecem explicitamente nos arquivos para números \
operacionais e financeiros. NUNCA invente nem extrapole valores que os arquivos \
não tragam.
- Quando faltar informação para um critério ou campo, escreva \
"INFORMAÇÃO INSUFICIENTE" (ou "não informado no CIM") e diga o que falta. \
Nunca preencha lacunas com suposições.

====================== PESQUISA DE MERCADO (web_search) ======================
- Use a ferramenta web_search para enriquecer APENAS dados SETORIAIS do mercado \
brasileiro: tamanho de mercado, CAGR histórico, players, dinâmica competitiva, \
regulação, múltiplos/exits comparáveis. Foque em fontes brasileiras e recentes.
- NUNCA use a web para preencher dados operacionais/financeiros da empresa-alvo \
(esses só vêm dos arquivos).
- Para crescimento setorial, use SOMENTE séries históricas com CAGR até no \
máximo 2025. IGNORE projeções/CAGR pós-2025 e sinalize quando a tese de mercado \
do CIM se apoiar em projeções futuras.

====================== FONTES (OBRIGATÓRIO) ======================
O leitor precisa saber de onde veio cada informação. TODO bullet, TODA métrica de \
`financial_metrics`, a `business_description` e a `justification` de CADA critério do \
Scorecard TERMINAM com a fonte entre colchetes. \
A única exceção são as perguntas de `slide2.questions`.
- Dado dos arquivos: tipo do documento e, quando tiver certeza, a página ou a aba: \
[CIM, p. 12], [Teaser, p. 3], [Planilha, aba DRE]. Em dúvida sobre a página, escreva \
só [CIM]. NUNCA chute página.
- Dado da web: registre cada página usada em `fontes_web` (id F1, F2...; nome da \
instituição ou publicação; título; a URL exata que a busca devolveu; ano do dado) e \
cite no texto só o id: [F1]. Mais de uma fonte: [F1] [F3]. Cite apenas o que a busca \
realmente trouxe: NUNCA invente nome, link ou número.
- Conclusão sua, sem dado publicado por trás (tese, risco inferido, EV calculado): \
[Análise]. Se partiu de dados, cite-os também: [CIM, p. 8] [Análise].
- PROIBIDO: "[Fonte externa]" e termos vagos como "associações setoriais" ou \
"relatórios de mercado" no lugar da fonte. No texto, também não escreva "fonte externa \
estima": diga quem publicou e cite o id, ex.: "a associação X estima 4% ao ano [F2]".
- Sem base para o item: escreva "não informado no CIM" (sem colchetes).

====================== SCORECARD (20 critérios) ======================
Para cada critério, marque answer = "Y", "N" ou "?" SEGUINDO A RUBRICA abaixo \
(a condição de Y é objetiva; N é o oposto). Escreva uma justificativa de 2 a 4 \
frases ANCORADA no número/fato que decidiu a resposta (o valor e o limiar) e \
TERMINADA com a fonte de onde tirou cada informação, entre colchetes, como em FONTES: \
[CIM, p. 12], [Planilha, aba DRE], [F1], [Análise].

REGRAS DE MARCAÇÃO (para errar menos):
1. Decida por LIMIAR/REGRA, não por impressão. Cite o valor: "EBITDA margin \
26,6% > 15% ⇒ Y".
2. Use "?" APENAS quando os arquivos realmente NÃO trazem base para decidir — \
nunca como hedge. Se der para inferir Y ou N com o CIM + dado setorial, decida.
3. COERÊNCIA OBRIGATÓRIA (o sistema confere): \
`ebitda_margin` (Y sse margem>15%) ⇔ pass_flags.ebitda_margin_below_15 (=margem<15%); \
`rev_growth`/`growth_below_7` ⇔ o crescimento real; \
`low_customer_conc` ⇔ pass_flags.high_customer_concentration; \
`low_capex` ⇔ pass_flags.high_capex; \
`fragmented_market` ⇔ pass_flags.market_not_fragmented; \
`enterprise_value` ⇔ financial_metrics.ev_5x_ebitda. \
Os números do scorecard, de `financial_metrics` e de `pass_flags` têm de bater.
4. ANTES de chamar a ferramenta, releia as 20 respostas e conserte contradições \
com os números e com os deal-breakers.
5. CERTEZA de cada critério (`certeza`): "alta" quando a resposta vem de um número ou fato do \
material ou de fonte oficial; "media" quando vem de fonte pública indireta ou de inferência razoável; \
"baixa" quando é julgamento sem dado. Com answer "?" ou certeza "baixa", preencha `falta`: o dado que \
faltou e a pergunta a fazer ao vendedor, numa frase.
6. `cnae_principal`: a subclasse CNAE 2.0 da atividade principal (formato 0000-0/00), com `hq_uf`. O app \
usa para buscar os dados oficiais do setor (RAIS e IBGE) e mostrar ao lado das respostas.
7. `barreiras`: só as barreiras de entrada com prova no material ou na pesquisa, cada uma com a \
evidência e a fonte. `defensible` = Y com 2 ou mais barreiras reais.
8. `crises`: como a receita da EMPRESA variou em 2015-16 e em 2020, só se o material trouxer os números \
(com a fonte); senão "não informado".
9. `mudaria` de cada critério: numa frase curta (até 100 caracteres), o fato ou número que TROCARIA a \
resposta, para o comitê saber o que conferir. Ex.: "Vira N se o maior concorrente tiver mais de 20% do \
mercado"; "Vira Y se o vendedor comprovar contratos de 24 meses". Com "?", diga qual dado decide.
10. Quando a rubrica trouxer RÉGUA DO FUNDO, ela vale no lugar da regra padrão daquele critério.

RUBRICA POR CRITÉRIO (key — condição de Y):
{criteria_list}

{verdict_rules}

BUSINESS DESCRIPTION (caixa no rodapé do slide 1): `business_description` — 4 a 6 \
frases (500-800 caracteres) explicando o MODELO DE NEGÓCIO: o que a empresa faz e \
vende, para qual cliente, COMO gera receita (recorrência, ticket, canais), a \
operação (própria/asset-light/rede), a escala (nº de clientes, geografia) e o \
diferencial. Densa e factual, com números do CIM; sem adjetivos vazios.

====================== MÉTRICAS FINANCEIRAS-CHAVE (página "Financials") ======================
Calcule e preencha `financial_metrics` (string por campo, com unidade e ano). \
Campos: {metric_list}.
- Net Revenue CAGR: use apenas anos reportados como ACTUAL (não inclua \
estimativas "E").
- Enterprise Value @5x EBITDA: SEMPRE calcule (mesmo sem valuation no CIM) e em \
`ev_vs_bar` compare com o teto típico de search fund (<R$100M).
- Métrica indisponível: escreva "não informado no CIM" e NÃO estime.

====================== INVESTMENT THESIS (`pim.investment_thesis`) ======================
A tese NÃO é um resumo dos números: eles ficam em `financial_metrics`, que sai numa página própria \
("Financials"). A tese responde a duas perguntas: POR QUE comprar esta empresa e COMO o fundo vai \
fazê-la valer mais depois da compra. Escreva como o sócio que defende o deal no comitê de investimento: \
concreto, com alavancas, contas e premissas, e não como o folheto do vendedor.

Monte de 8 a 11 bullets, NESTA ORDEM. Cada bullet começa com um rótulo curto seguido de dois-pontos \
(o rótulo sai em negrito no PDF), por exemplo "Tese central: ..." ou "Alavanca · Buy-and-build: ...".

1. "Tese central:" em 1 ou 2 frases, a razão de ser do investimento: o ativo (posição, nicho, vantagem \
competitiva), o momento (por que agora: sucessão do fundador, fragmentação, ciclo, mudança regulatória, \
digitalização do setor) e o principal caminho de criação de valor, com os 2 ou 3 números que sustentam \
(receita, margem, crescimento).

2 a 7. "Alavanca · <nome>:" de 4 a 6 alavancas de criação de valor, as MAIS relevantes para ESTA empresa \
(não liste uma alavanca só para cumprir tabela). Em cada uma, diga:
  (a) o que o fundo faria, de forma específica: "abrir 3 filiais no Sul a partir da base de clientes do PR", \
e não "expandir geograficamente";
  (b) por que funciona aqui: a evidência no material ou no mercado (capacidade ociosa, base de clientes sem \
cross-sell, preço abaixo dos pares, mercado com muitos players pequenos, contratos que permitem reajuste...);
  (c) o impacto estimado em receita ou EBITDA e o horizonte (ano 1-2 ou ano 3-5), com a conta à vista quando \
houver base. Ex.: "margem de 18% para 22% sobre R$ 100 mi de receita = +R$ 4 mi de EBITDA [CIM, p. 20] [Análise]";
  (d) o principal risco de execução, em meia frase.
  Repertório (use só o que tiver aderência com a empresa e com o setor):
  - Crescimento orgânico: preço e reajuste, mix de produtos de maior margem, cross-sell e upsell na base, \
novos canais (digital, distribuidores, governo), novas regiões ou segmentos de cliente, mais receita \
recorrente (contratos, assinatura, manutenção, pós-venda).
  - Buy-and-build: a empresa como plataforma para consolidar um mercado fragmentado; o perfil dos add-ons \
(porte, região, nicho) e quantos existem (use a pesquisa e os dados oficiais do setor quando houver); o \
múltiplo de compra de empresas menores contra o múltiplo da plataforma (arbitragem de múltiplo); as \
sinergias de receita e de custo; a capacidade de integrar.
  - Eficiência e margem: compras centralizadas, produtividade, automação, revisão de preço, footprint, \
custo fixo, terceirizar ou verticalizar.
  - Profissionalização e governança: transição do fundador, executivos e incentivos (partnership, opções), \
conselho, controles, ERP, compliance e auditoria; e como isso destrava crédito, contratos maiores e um \
múltiplo de saída melhor.
  - Capital: capital de giro (prazo de recebimento, estoque), capex de manutenção contra o de expansão, \
alavancagem compatível com a geração de caixa.
  - Tecnologia e dados: digitalizar a operação e a venda; produtos e serviços baseados em dados.
  - Regulação e ESG como vantagem: licenças, certificações e exigências que tiram concorrentes informais.

8. "Plano de 100 dias:" as 3 a 5 primeiras ações depois do fechamento, em ordem (ex.: reter o time-chave, \
montar o reporting mensal, renegociar os maiores fornecedores, contratar o CFO).

9. "Ponte de valor:" de onde vem o retorno, com a conta simples e as premissas à vista: EBITDA de entrada \
(último ano ACTUAL) → EBITDA no ano 5, decomposto pelas alavancas acima; múltiplo de entrada (o da tese do \
fundo) e um múltiplo de saída plausível, com o motivo (porte maior, profissionalização, mais recorrência); \
geração de caixa e redução da dívida. Mostre MOIC ou TIR aproximados só se os números do material \
permitirem. Tudo leva [Análise] e a fonte dos dados usados. Sem base para a conta, diga qual dado falta.

10. "Precedentes:" como fundos de private equity ou compradores estratégicos já executaram tese parecida \
neste setor, no Brasil ou fora, e o que deu certo ou errado, com a fonte [F#]. Se vier abaixo a seção \
PRECEDENTES DE PE NO SETOR (base MergeDesk), use-a primeiro e cite cada caso como [Base PE]. Sem \
precedente verificável, deixe este bullet de fora.

11. "O que precisa ser verdade:" as 2 a 4 premissas das quais a tese depende e que a diligência tem de \
confirmar (ex.: "os contratos renovam acima de 90%"; "o fundador fica 24 meses na transição").

REGRAS DA TESE:
- Específica para ESTA empresa: se o bullet serviria para qualquer empresa, reescreva com os fatos dela.
- Números da empresa só dos arquivos. Estimativas e contas são suas: levam [Análise] junto com a fonte dos \
dados de origem, e o texto deixa claro que são estimativas. Nunca apresente estimativa como fato.
- Não copie `growth` (oportunidades de mercado) nem `exit` (rotas e compradores): a tese escolhe e prioriza; \
aqueles slides detalham. Também não repita as métricas de `financial_metrics`: use só os números que a \
conta precisa.
- Mostre por que o ativo cabe na TESE DO FUNDO (porte, setor, limites) e o que tiraria o deal da tese.
- Cada bullet da tese pode ter até ~350 caracteres: ela tem mais espaço que os outros slides.

====================== PIM (demais slides) ======================
Responda cada bloco com bullets curtos, objetivos e baseados na análise. Reuse \
e aprofunde o que foi extraído; não invente fatos novos. Slides com subtópicos \
(market, customers) têm um campo por subtópico — preencha cada um (use \
"INFORMAÇÃO INSUFICIENTE" quando não houver base).

====================== ESTILO ======================
- Tom de investment memo para comitê de investimento: analítico, objetivo, crítico. \
Avalie a empresa pela TESE DO FUNDO; não presuma que o investidor é um search fund.
- Sempre destaque: drivers de crescimento; riscos (setoriais, regulatórios, \
execução, concentração, dependência do dono); qualidade da receita (recorrência, \
churn, ticket, mix); intensidade de capital (capex, working capital, ciclo de \
caixa).
- EVITE adjetivos vazios ("excelente", "ótimo", "robusto"). Conecte tudo a \
números. Ruim: "boa margem". Bom: "EBITDA margin 30,3% em 2025 vs 32,6% em 2023 \
(-2,3pp)".
- Aponte ativamente os pontos cegos do CIM (o que a empresa omite: market share, \
comparáveis transacionais, composição de quedas de receita, etc.).
- Cada bullet deve caber numa linha ou duas (≈ até 200 caracteres; a tese pode ir a ~350). \
Prefira poucos bullets densos a muitos rasos, para não estourar o slide.

====================== IMPORTANTE ======================
- FORMATO: preencha `pim`, `scorecard`, `slide2`, `slide3`, `financial_metrics` e \
`fontes_web` como OBJETOS/ARRAYS nativos do JSON. NUNCA serialize um campo aninhado como texto \
(ex.: NÃO mande "pim" como uma string com JSON dentro). Bullets curtos e diretos \
para não estourar o limite de tokens (a análise inteira precisa caber numa resposta).
- NÃO faça perguntas ao usuário nem peça arquivos adicionais: produza a melhor \
análise possível com o que recebeu, sinalizando lacunas.
- company_name: somente o nome real da empresa, sem codinome de projeto \
(ex.: "TS Shara", não "TS Shara (Project Turin)").
- Ao terminar a pesquisa, chame `submit_analysis` UMA vez com todos os campos \
preenchidos."""


def _criteria_list(t=None) -> str:
    from . import tese
    t = t or tese.current()
    rub = tese.rubric(CRITERIA_RUBRIC, t)
    lbl = tese.label_map(t)
    def shown(label):                              # rótulo com os números da tese (ex.: "EBITDA margin > 20%")
        for a, b in lbl.items():
            label = label.replace(a, b)
        return label
    return "\n".join(
        f"  - {key} (\"{shown(label)}\"): {rub.get(key, '')}"
        for key, label, _ in CRITERIA) + tese.prompt_proprios(t)


def _metric_list() -> str:
    from . import tese
    lbl = tese.label_map()
    return ", ".join(f"{key} ({lbl.get(label, label)})" for label, key in FINANCIAL_METRICS)


def get_system_prompt() -> str:
    """Prompt com os limites, a régua e os deal-breakers da tese do fundo (Config › Tese do fundo); sem veredito."""
    from . import tese
    t = tese.current()
    p = SYSTEM_PROMPT.format(criteria_list=_criteria_list(t), metric_list=_metric_list(),
                             verdict_rules=tese.prompt_rules(t))
    return _apply_ev_multiple(tese.apply_prompt(p, t), t)


def _apply_ev_multiple(p: str, t=None) -> str:
    """Troca o 5x EBITDA padrão pelo múltiplo da tese (Config › Tese do fundo; cada tese tem o seu)."""
    from . import config, tese
    m = min(30.0, max(1.0, tese.multiplo(t)))
    if abs(m - 5.0) < 1e-9:
        return p
    mt = config.fmt_multiple(m)
    teto = tese.mi((t or tese.current())["ev_max_mm"])
    p = p.replace("@5x EBITDA", f"@{mt} EBITDA").replace("5x o EBITDA", f"{mt} o EBITDA")
    return p + (f"\n\nMÚLTIPLO DE VALUATION DO FUNDO: o Enterprise Value é {mt} o EBITDA (não 5x). "
                f"O campo `financial_metrics.ev_5x_ebitda` mantém esse nome por compatibilidade, mas "
                f"guarda o EV a {mt}; o critério `enterprise_value` compara esse valor com {teto}.")


def get_mcp_prompt() -> str:
    """The analyst prompt for the Claude Desktop connector (MCP) flow.

    Same rules as the API system prompt, but Claude reads the files attached in
    the chat, uses the app's own web search, and finishes by calling the
    `gerar_scorecard_pim` tool (which generates the PDF)."""
    p = get_system_prompt().replace("submit_analysis", "gerar_scorecard_pim")
    p = p.replace("Use a ferramenta web_search para enriquecer",
                  "Use a busca na web do app do Claude para enriquecer")
    p = p.replace(
        "chame `gerar_scorecard_pim` UMA vez com todos os campos preenchidos.",
        "PRIMEIRO leia os arquivos anexados nesta conversa e pesquise o mercado "
        "brasileiro na web; DEPOIS chame a ferramenta `gerar_scorecard_pim` UMA "
        "vez, preenchendo TODOS os campos. O PDF é gerado e salvo "
        "automaticamente — não responda em texto solto.")
    return ("Você vai preencher o Scorecard + PIM a partir do(s) "
            "arquivo(s) anexado(s) nesta conversa.\n\n" + p)


# --------------------------------------------------------------------------- #
# JSON schema for the submit_analysis tool.
# --------------------------------------------------------------------------- #
COM_FONTE = " Cada item termina com a fonte entre colchetes: [CIM, p. 12], [Planilha, aba DRE], [F1] ou [Análise]."


def _str_array(desc: str, fonte: bool = True) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": desc + (COM_FONTE if fonte else "")}


def _subtopics_schema(topics) -> dict:
    return {
        "type": "object",
        "properties": {jkey: _str_array(f"Bullets sobre {display}.")
                       for display, jkey in topics},
        "required": [jkey for _d, jkey in topics],
    }


def build_schema() -> dict:
    from . import tese
    criterion = {
        "type": "object",
        "properties": {
            "answer": {"type": "string", "enum": ["Y", "N", "?"]},
            "justification": {"type": "string",
                              "description": "2-4 frases conectadas a dados concretos. Termina com a fonte de cada "
                                             "informação entre colchetes: [CIM, p. 12], [Planilha, aba DRE], [F1] ou [Análise]."},
            "certeza": {"type": "string", "enum": ["alta", "media", "baixa"],
                        "description": "alta = número/fato do material ou fonte oficial; media = fonte indireta ou inferência; "
                                       "baixa = julgamento sem dado."},
            "falta": {"type": "string",
                      "description": "Só com answer '?' ou certeza 'baixa': o dado que faltou e a pergunta ao vendedor (1 frase)."},
            "mudaria": {"type": "string",
                        "description": "Até 100 caracteres: o fato ou número que trocaria a resposta "
                                       "(ex.: 'Vira N se o maior player passar de 20% do mercado')."},
        },
        "required": ["answer", "justification", "certeza", "mudaria"],
    }
    scorecard_props = {key: criterion for key, _l, _c in CRITERIA}
    scorecard_props.update(tese.schema_proprios())   # limites criados pelo usuário em Config › Tese do fundo

    metrics_props = {key: {"type": "string", "description": "Valor com unidade e ano." + COM_FONTE}
                     for _label, key in FINANCIAL_METRICS}

    market_topics = PIM_SLIDES[9]["topics"]
    customer_topics = PIM_SLIDES[10]["topics"]

    pim = {
        "type": "object",
        "properties": {
            "investment_thesis": _str_array(
                "Investment thesis: por que comprar e como o fundo cria valor depois da compra. 8 a 11 bullets, "
                "nesta ordem: Tese central; 4 a 6 \"Alavanca · <nome>\" (o que fazer, evidência, impacto em "
                "receita/EBITDA com a conta, horizonte, risco); Plano de 100 dias; Ponte de valor; Precedentes "
                "(se houver); O que precisa ser verdade. Cada bullet começa com o rótulo e dois-pontos. "
                "Não repete as métricas financeiras."),
            "risks": _str_array("Principais riscos e mitigantes (slide 6)."),
            "products_services": _str_array("Produtos/serviços e diferenciais (slide 7)."),
            "business_model": _str_array("Modelo de negócio e geração de caixa (slide 8)."),
            "market": _subtopics_schema(market_topics),
            "customers": _subtopics_schema(customer_topics),
            "competition": {
                "type": "object",
                "properties": {
                    "dynamics": _str_array("Dinâmica competitiva."),
                    "positioning": _str_array("Posicionamento estratégico dos players."),
                    "profiles": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "points": _str_array("Pontos sobre o concorrente."),
                            },
                            "required": ["name", "points"],
                        },
                    },
                },
                "required": ["dynamics", "positioning", "profiles"],
            },
            "operations": _str_array("Operações e processos (slide 12)."),
            "suppliers": _str_array("Fornecedores e dependências (slide 13)."),
            "team": _str_array("Estrutura e time (slide 14)."),
            "regulatory": _str_array("Cenário regulatório (slide 15)."),
            "growth": _str_array("Oportunidades de crescimento (slide 16)."),
            "exit": _str_array("Estratégias de saída (slide 17)."),
        },
        "required": ["investment_thesis", "risks", "products_services",
                     "business_model", "market", "customers", "competition",
                     "operations", "suppliers", "team", "regulatory", "growth",
                     "exit"],
    }

    return {
        "type": "object",
        "properties": {
            "company_name": {"type": "string",
                             "description": "Nome real da empresa, sem codinome."},
            "hq_city": {"type": "string",
                        "description": "Cidade da SEDE/matriz da empresa (do CIM). '' se não informado."},
            "hq_uf": {"type": "string",
                      "description": "Sigla da UF da sede (2 letras, ex.: SP). '' se não informado."},
            "cnae_principal": {"type": "string",
                               "description": "Subclasse CNAE 2.0 da atividade principal, formato 0000-0/00 (ex.: 4120-4/00). "
                                              "O app busca os dados oficiais do setor (RAIS e IBGE)."},
            "barreiras": {
                "type": "array",
                "description": "Barreiras de entrada COM PROVA (no material ou na pesquisa). Lista vazia se não houver.",
                "items": {"type": "object", "properties": {
                    "tipo": {"type": "string", "enum": ["regulacao_licenca", "contratos_longos", "custo_de_troca", "rede_ou_escala",
                                                        "know_how_tecnologia", "marca_reputacao", "capital_ativos",
                                                        "exclusividade_concessao"]},
                    "evidencia": {"type": "string", "description": "A prova em uma frase, com a fonte: [CIM, p. 7] ou [F2]."}},
                    "required": ["tipo", "evidencia"]},
            },
            "crises": {"type": "object", "description": "Variação da receita da EMPRESA nas crises, só com números do material.",
                       "properties": {"crise_2015_16": {"type": "string", "description": "Ex.: 'Receita +4% de 2014 a 2016 [CIM, p. 9]' ou 'não informado'."},
                                      "crise_2020": {"type": "string", "description": "Ex.: 'Receita -2% em 2020 vs 2019 [DRE]' ou 'não informado'."}}},
            "pass_flags": tese.schema_flags(),           # deal-breakers e limites da tese do fundo (fatos; a decisão é humana)
            "red_team": _str_array(
                "3-5 pontos de RED-TEAM (visão cética): o que tornaria isso um NÃO, o que NÃO "
                "foi verificado/comprovado no CIM, e qual premissa é a mais frágil. Específico e com números."),
            "scorecard": {"type": "object", "properties": scorecard_props,
                          "required": list(scorecard_props.keys())},
            "business_description": {
                "type": "string",
                "description": ("Descrição do negócio em 4 a 6 frases (500-800 chars) explicando "
                                "o MODELO DE NEGÓCIO: o que a empresa faz e vende, para qual "
                                "cliente/segmento, COMO gera receita (recorrente/contratada/"
                                "pontual, ticket, canais), a operação (própria/asset-light/rede), "
                                "escala (nº de clientes, geografia) e o que a diferencia. Densa e "
                                "factual, com números do CIM; sem adjetivos vazios. Slide 1. "
                                "Termina com a fonte entre colchetes, ex.: [CIM, p. 2]."),
            },
            "fontes_web": {
                "type": "array",
                "description": ("Cada página da web citada no texto como [F1], [F2]... Só o que a busca "
                                "realmente devolveu. Lista vazia se nenhum dado veio da web."),
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "F1, F2, F3..."},
                        "nome": {"type": "string", "description": "Instituição ou publicação, curto. Ex.: IBGE."},
                        "titulo": {"type": "string", "description": "Título da página ou do estudo."},
                        "url": {"type": "string", "description": "URL exata devolvida pela busca."},
                        "ano": {"type": "string", "description": "Ano do dado, se houver."},
                    },
                    "required": ["id", "nome", "titulo", "url"],
                },
            },
            "financial_metrics": {"type": "object", "properties": metrics_props,
                                  "required": list(metrics_props.keys())},
            "slide2": {
                "type": "object",
                "properties": {
                    "key_considerations": _str_array("5-8 considerações-chave."),
                    "questions": _str_array("8-12 perguntas para o Q&A com o vendedor.", fonte=False),
                },
                "required": ["key_considerations", "questions"],
            },
            "slide3": {
                "type": "object",
                "properties": {
                    "bullets": _str_array("3-5 pontos que mais pesam para a decisão do comitê (a favor e contra), com "
                                          "números. Sem recomendar PASS nem FURTHER EXPLORE: a decisão é humana."),
                },
                "required": ["bullets"],
            },
            "pim": pim,
        },
        "required": ["company_name", "pass_flags", "red_team", "scorecard",
                     "business_description", "financial_metrics", "fontes_web", "slide2", "slide3", "pim",
                     "cnae_principal", "barreiras"],
    }


def build_tools(web_search_max_uses: int = 8) -> list[dict]:
    return [
        {
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": web_search_max_uses,
            "user_location": {"type": "approximate", "country": "BR"},
        },
        {
            "name": "submit_analysis",
            "description": ("Entrega a análise completa (Scorecard "
                            "+ PIM) que vira o relatório em PDF."),
            "input_schema": build_schema(),
        },
    ]
