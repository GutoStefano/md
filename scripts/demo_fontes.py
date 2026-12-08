"""Marca as fontes nas análises FICTÍCIAS da demo e do site. Fontes e links também são fictícios (exemplo.org).

Só serve para os dados de demonstração: análises reais recebem as fontes da própria IA.
"""
from __future__ import annotations

import re

FONTES = [
    {"id": "F1", "nome": "Associação do Setor (fictícia)", "titulo": "Panorama do mercado brasileiro 2024 (exemplo)",
     "url": "https://exemplo.org/panorama-2024", "ano": "2024"},
    {"id": "F2", "nome": "Instituto de Pesquisa (fictício)", "titulo": "Indicadores de serviços 2023 (exemplo)",
     "url": "https://exemplo.org/indicadores-2023", "ano": "2023"},
    {"id": "F3", "nome": "Agência Reguladora (fictícia)", "titulo": "Norma técnica do setor (exemplo)",
     "url": "https://exemplo.org/norma-tecnica", "ano": "2024"},
    {"id": "F4", "nome": "Revista do Setor (fictícia)", "titulo": "Transações de 2025 (exemplo)",
     "url": "https://exemplo.org/transacoes-2025", "ano": "2025"},
]
_RX = re.compile(r"\s*\[[^\[\]\n]{1,80}\]")
_METRICAS = {"ev_5x_ebitda": "[Análise]", "ev_vs_bar": "[Análise]", "leverage": "[Planilha, aba DRE] [Análise]",
             "net_revenue_cagr": "[Planilha, aba DRE] [Análise]", "capex_pct_revenue": "[Planilha, aba Capex]"}
# as páginas seguem o CIM de exemplo, que tem 4: 2 negócio, 3 clientes e operação, 4 números
_PIM = {"risks": "[Análise]", "products_services": "[CIM, p. 2]", "business_model": "[CIM, p. 2]",
        "operations": "[CIM, p. 3]", "suppliers": "[CIM, p. 3]", "team": "[CIM, p. 3]", "regulatory": "[F3]",
        "growth": "[Análise]", "exit": "[F4] [Análise]"}
_TOPICOS = {"market_definition": "[F1]", "value_chain": "[F1]", "industry_dynamics": "[F2]", "market_size": "[F1] [Análise]",
            "market_drivers": "[F2]", "growth_potential": "[F2]", "regulatory_landscape": "[F3]",
            "customer_segmentation": "[CIM, p. 3]", "revenue_concentration": "[Planilha, aba Clientes]", "kyc": "[CIM, p. 3]",
            "churn": "[CIM, p. 3]", "revenue_recurrence": "[Planilha, aba DRE]", "key_account_profiles": "[CIM, p. 3]",
            "channel_assessment": "[CIM, p. 3]"}

# justificativa de cada critério do Scorecard (página "Scorecard Rationale"); limites próprios (cl_) já vêm com a fonte
_CRITERIOS = {"industry_growth": "[F1]", "fragmented_market": "[F1] [Análise]", "decentralized": "[CIM, p. 3]",
              "low_capex": "[Planilha, aba Capex]", "acyclical": "[F2]", "ebitda_margin": "[Planilha, aba DRE]",
              "profitable_l3y": "[Planilha, aba DRE]", "rev_growth": "[Planilha, aba DRE]", "recurring_revenue": "[CIM, p. 3]",
              "leverage": "[Planilha, aba DRE]", "low_customer_conc": "[Planilha, aba Clientes]",
              "low_supplier_reliance": "[CIM, p. 3]", "competitive_advantage": "[CIM, p. 2] [Análise]",
              "easy_to_operate": "[CIM, p. 3]", "high_switching_cost": "[CIM, p. 3] [Análise]",
              "defensible": "[F3] [Análise]", "mission_critical": "[CIM, p. 2]", "enterprise_value": "[Análise]",
              "clear_growth_path": "[CIM, p. 4] [Análise]", "for_sale": "[CIM, p. 1]"}


def _tag(txt, fonte: str) -> str:
    return f"{_RX.sub('', str(txt)).strip()} {fonte}"


def marcar(a: dict) -> dict:
    """Devolve a análise fictícia com a fonte em cada item e `fontes_web` pronto para o fontes.aplicar()."""
    a["fontes_web"] = [dict(f) for f in FONTES]
    meta = a.setdefault("_meta", {})
    meta["web_resultados"] = [{"url": f["url"], "titulo": f["titulo"], "data": f["ano"]} for f in FONTES]
    meta["src_files"] = ["CIM_Projeto_Bremmen_EXEMPLO.pdf", "Modelo_Financeiro_Bremmen_EXEMPLO.xlsx"]
    a["business_description"] = _tag(a.get("business_description", ""), "[CIM, p. 2]")
    for k, v in (a.get("scorecard") or {}).items():
        if k in _CRITERIOS and isinstance(v, dict) and str(v.get("justification") or "").strip():
            v["justification"] = _tag(v["justification"].replace(" (associações setoriais)", ""), _CRITERIOS[k])
    fm = a.get("financial_metrics") or {}
    for k, v in fm.items():
        fm[k] = _tag(v, _METRICAS.get(k, "[Planilha, aba DRE]"))
    s2, s3, pim = a.get("slide2") or {}, a.get("slide3") or {}, a.get("pim") or {}
    s2["key_considerations"] = [_tag(t, "[CIM, p. 3] [Análise]") for t in s2.get("key_considerations") or []]
    s3["bullets"] = [_tag(t, "[Análise]") for t in s3.get("bullets") or []]
    a["red_team"] = [_tag(t, "[Análise]") for t in a.get("red_team") or []]   # entra nos bullets do veredito ao rodar a regra
    tese = pim.get("investment_thesis") or []
    pim["investment_thesis"] = [_tag(t, "[CIM, p. 4] [Análise]" if i % 2 else "[CIM, p. 4]") for i, t in enumerate(tese)]
    for k, f in _PIM.items():
        pim[k] = [_tag(t, f) for t in pim.get(k) or []]
    for campo in ("market", "customers"):
        bloco = pim.get(campo) or {}
        for k, lst in bloco.items():
            bloco[k] = [_tag(t, _TOPICOS.get(k, "[CIM, p. 3]")) for t in lst or []]
    comp = pim.get("competition") or {}
    comp["dynamics"] = [_tag(t, "[F4]") for t in comp.get("dynamics") or []]
    comp["positioning"] = [_tag(t, "[Análise]") for t in comp.get("positioning") or []]
    for p in comp.get("profiles") or []:
        p["points"] = [_tag(t, "[F4]") for t in p.get("points") or []]
    return a
