"""Stable map of the Scorecard_Template.pptx structure.

The template never changes, so we identify shapes by their *content* (criterion
label text) and *geometry* (relative position of the Y/N/? checkboxes), never by
fragile shape ids. This keeps the filler robust even if the template is re-saved.
"""
import re

# ---------------------------------------------------------------------------
# Visual identity (extracted from the template theme - DO NOT introduce new colors)
# ---------------------------------------------------------------------------
BODY_FONT = "Bahnschrift SemiBold"          # major latin used across the deck
BODY_COLOR = (0x80, 0x80, 0x80)             # template grey body text (#808080)
HEADER_COLOR = (0x3B, 0x88, 0x97)           # institutional teal/green (TEXT_2/dk2)
GREY_FILL = (0xD9, 0xD9, 0xD9)              # grey for the discarded verdict box

BODY_SIZE_PT = 12                            # PIM answer body
FIELD_SIZE_PT = 14                           # header fields keep template size
CHECK_MARK = "X"                             # how we tick a checkbox

# ---------------------------------------------------------------------------
# Scorecard - 20 criteria. key -> exact label text as it appears in the template.
# category is informational only (notes are grouped by physical column).
# ---------------------------------------------------------------------------
CRITERIA = [
    ("industry_growth",       "Industry Growth >10%",                 "industry"),
    ("fragmented_market",     "Fragmented Market",                    "industry"),
    ("decentralized",         "Decentralized",                        "industry"),
    ("low_capex",             "Low CapEx",                            "industry"),
    ("acyclical",             "Acyclical",                            "industry"),
    ("ebitda_margin",         "EBITDA margin > 15%",                  "financial"),
    ("profitable_l3y",        "Profitable (L3Y)",                     "financial"),
    ("rev_growth",            "Rev. Growth > 10%",                    "financial"),
    ("recurring_revenue",     "Recurring Revenue",                    "financial"),
    ("leverage",              "Leverage < 2x EBITDA",                 "financial"),
    ("low_customer_conc",     "Low Customer Concentration",           "business"),
    ("low_supplier_reliance", "Low Supplier Reliance",                "business"),
    ("competitive_advantage", "Competitive Advantage",                "business"),
    ("easy_to_operate",       "Easy to Operate",                      "business"),
    ("high_switching_cost",   "High Switching Cost",                  "business"),
    ("defensible",            "Defensible",                           "business"),
    ("mission_critical",      "Mission Critical",                     "business"),
    ("enterprise_value",      "Enterprise Value <100M (@5x EBITDA)",  "business"),
    ("clear_growth_path",     "Clear Growth Path",                    "business"),
    ("for_sale",              "Is the company for sale?",             "business"),
]

CRITERIA_KEYS = [c[0] for c in CRITERIA]

# Rubrica objetiva por critério: quando marcar Y (a condição de aprovação). N é o
# oposto; "?" SÓ quando os arquivos realmente não trazem base. Reduz drasticamente
# marcações erradas — o modelo decide por regra/limiar, não por impressão.
CRITERIA_RUBRIC = {
    "industry_growth":       "Y se o CAGR HISTÓRICO do SETOR no Brasil (dado externo, até 2025) for > 10% a.a. N se ≤ 10%.",
    "fragmented_market":     ("Y se o mercado relevante é pulverizado: nenhum player com mais de ~20% e os 5 maiores somando menos de ~40%; "
                              "sem dado de participação, muitos players pequenos e regionais (centenas ou milhares de empresas). "
                              "N se concentrado/oligopólio."),
    "decentralized":         "Y se a operação é distribuída e NÃO depende de uma única unidade nem de uma só pessoa para funcionar (rede, processos padronizados). N se centralizada/dependente do dono ou de um único site.",
    "low_capex":             "Y se CapEx é baixo (asset-light; CapEx ≲ 5% da receita ou ~0). N se intensivo em capital. Coerente com financial_metrics.capex_pct_revenue e com pass_flags.high_capex.",
    "acyclical":             ("Y se a demanda resiste a ciclos: a receita da empresa (ou o setor) caiu menos que o PIB nas crises de 2015-16 e "
                              "2020, ou a demanda é obrigatória por lei, essencial e recorrente. N se cíclica ou sensível ao PIB e ao investimento."),
    "ebitda_margin":         "Y se a margem EBITDA do ÚLTIMO ano ACTUAL for > 15%. N se ≤ 15%. Use o MESMO número de financial_metrics.ebitda_margin e coerente com pass_flags.ebitda_margin_below_15.",
    "profitable_l3y":        "Y se houve lucro (líquido ou EBITDA positivo) em CADA um dos últimos 3 anos reportados. N se prejuízo em algum. ? se histórico < 3 anos.",
    "rev_growth":            "Y se o crescimento de receita for > 10% a.a. (CAGR do período ACTUAL, ou último ano se só houver 2). N se ≤ 10%. Coerente com o número real e com pass_flags.growth_below_7 (que dispara < 7%).",
    "recurring_revenue":     "Y se a MAIORIA da receita é recorrente/contratada (≳ 60%). N se majoritariamente pontual/transacional.",
    "leverage":              "Y se Dívida Líquida / EBITDA < 2x (inclui caixa líquido). N se ≥ 2x. Coerente com financial_metrics.leverage.",
    "low_customer_conc":     "Y se o MAIOR cliente representa < ~25% da receita. N se algum cliente ≥ ~25% (concentração alta). Coerente com pass_flags.high_customer_concentration.",
    "low_supplier_reliance": "Y se não depende de fornecedor único/crítico (base pulverizada). N se dependência forte de um fornecedor ou de uma tecnologia de terceiro.",
    "competitive_advantage": "Y se há vantagem competitiva clara e sustentável (marca, rede, escala, tecnologia, regulação). N se compete só por preço, sem diferenciação.",
    "easy_to_operate":       "Y se um gestor generalista consegue operar sem expertise técnica rara (processos padronizados). N se exige conhecimento técnico/licença especializada difícil de substituir.",
    "high_switching_cost":   "Y se trocar de fornecedor é custoso/arriscado para o cliente (integração, compliance, dados, contratos). N se troca fácil/comoditizada.",
    "defensible":            ("Y se há pelo menos 2 barreiras de entrada reais e com prova (listadas em `barreiras`): regulação ou licença, "
                              "contratos longos, custo de troca, rede ou escala, know-how ou tecnologia, marca, capital ou ativos, exclusividade "
                              "ou concessão. N se nenhuma ou só 1 barreira fraca."),
    "mission_critical":      "Y se o produto/serviço é essencial à operação ou à conformidade do cliente (não discricionário). N se é 'nice to have'.",
    "enterprise_value":      "Y se o EV estimado (5x o EBITDA do último ano ACTUAL) for < R$100M. N se ≥ R$100M. Use financial_metrics.ev_5x_ebitda.",
    "clear_growth_path":     "Y se há avenidas de crescimento concretas e executáveis (cross-sell, novos produtos, geografia, M&A/roll-up). N se crescimento saturado/limitado.",
    "for_sale":              "Y se a empresa está formalmente em processo de venda (mandato de assessor, teaser/CIM distribuído). N se não está à venda.",
}


def normalize_label(text: str) -> str:
    """Normalize a label for robust matching (collapse whitespace, lowercase)."""
    t = (text or "").replace("\n", " ").replace("\xa0", " ")
    t = re.sub(r"\s+", " ", t).strip().lower()
    return t


# label(normalized) -> criterion key
LABEL_TO_KEY = {normalize_label(label): key for key, label, _ in CRITERIA}

# ---------------------------------------------------------------------------
# PIM slide map. 1-based slide number -> spec.
#   kind = "flat"        -> answer is a list[str] of bullets (key in `field`)
#          "structured"  -> answer is dict[subtopic -> list[str]]; `topics` lists
#                           the ordered subtopic headers (display, json_key)
#          "competition" -> special layout (dynamics / positioning / profiles)
#          "divider"     -> no content (slide 4)
# `remove_topics` = True removes the "Topics to explore" textbox + topics Group.
# ---------------------------------------------------------------------------
PIM_SLIDES = {
    4:  {"kind": "divider"},
    5:  {"kind": "flat", "field": "investment_thesis", "metrics": True},
    6:  {"kind": "flat", "field": "risks"},
    7:  {"kind": "flat", "field": "products_services"},
    8:  {"kind": "flat", "field": "business_model"},
    9:  {"kind": "structured", "field": "market", "remove_topics": True, "topics": [
            ("Market Definition", "market_definition"),
            ("Value Chain", "value_chain"),
            ("Industry Dynamics", "industry_dynamics"),
            ("Market Size", "market_size"),
            ("Market Drivers", "market_drivers"),
            ("Growth Potential", "growth_potential"),
            ("Regulatory Landscape", "regulatory_landscape"),
        ]},
    10: {"kind": "structured", "field": "customers", "remove_topics": True, "topics": [
            ("Customer Segmentation", "customer_segmentation"),
            ("Revenue Concentration", "revenue_concentration"),
            ("KYC", "kyc"),
            ("Churn", "churn"),
            ("Revenue Recurrence", "revenue_recurrence"),
            ("Key Account Profiles", "key_account_profiles"),
            ("Channel Assessment", "channel_assessment"),
        ]},
    11: {"kind": "competition", "field": "competition", "remove_topics": True},
    12: {"kind": "flat", "field": "operations"},
    13: {"kind": "flat", "field": "suppliers"},
    14: {"kind": "flat", "field": "team"},
    15: {"kind": "flat", "field": "regulatory"},
    16: {"kind": "flat", "field": "growth"},
    17: {"kind": "flat", "field": "exit"},
}

# Order of financial metric rows rendered in the metrics block (label, json_key).
FINANCIAL_METRICS = [
    ("Net Revenue CAGR (anos ACTUAL)", "net_revenue_cagr"),
    ("Gross Margin (último ACTUAL)", "gross_margin"),
    ("EBITDA Margin (último ACTUAL)", "ebitda_margin"),
    ("Net Income (último ACTUAL)", "net_income"),
    ("Net Debt", "net_debt"),
    ("Leverage (Net Debt / EBITDA)", "leverage"),
    ("Enterprise Value @5x EBITDA", "ev_5x_ebitda"),
    ("EV vs. bar Search Fund (<R$100M)", "ev_vs_bar"),
    ("CapEx (% receita)", "capex_pct_revenue"),
]


def relabel_ev_multiple(prs, m=None) -> None:
    """Os templates dizem "@5x EBITDA". Se a tese usa outro múltiplo (`m`, o da análise; sem ele, o da tese que vale
    agora), troca o rótulo DEPOIS de preencher (o preenchimento acha as linhas pelo texto original)."""
    from . import config
    try:
        m = float(m) if m else config.ev_multiple()
    except (TypeError, ValueError):
        m = config.ev_multiple()
    if abs(m - 5.0) < 1e-9:
        return
    mt = config.fmt_multiple(m)

    def walk(shapes):
        for sh in shapes:
            if getattr(sh, "shape_type", None) == 6:            # grupo
                yield from walk(sh.shapes)
            else:
                yield sh

    for slide in prs.slides:
        for sh in walk(slide.shapes):
            frames = [sh.text_frame] if getattr(sh, "has_text_frame", False) and sh.has_text_frame else []
            if getattr(sh, "has_table", False) and sh.has_table:
                frames += [c.text_frame for r in sh.table.rows for c in r.cells]
            for tf in frames:
                for p in tf.paragraphs:
                    for r in p.runs:
                        if "@5x" in r.text:
                            r.text = r.text.replace("@5x", "@" + mt)
