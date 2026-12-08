"""Smoke test: fill the template with a mock analysis and verify the output."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pptx_filler import fill
from app.template_map import CRITERIA_KEYS
from pptx import Presentation

mock = {
    "company_name": "TS Shara",
    "analyst": "PA",
    "date": "16/06/2026",
    "verdict": "FURTHER EXPLORE",
    "scorecard": {k: {"answer": ["Y", "N", "?"][i % 3],
                      "justification": f"Justificativa do critério {k}."}
                  for i, k in enumerate(CRITERIA_KEYS)},
    "notes": {
        "industry": "Mercado de nobreaks fragmentado, crescimento ~8% a.a. [Fonte externa]; cíclico com data centers.",
        "financial": "EBITDA margin 30,3% (2025) vs 32,6% (2023). Rev CAGR 12%. Sem alavancagem reportada.",
        "business": "Forte dependência do dono-fundador; concentração de clientes não informada no CIM.",
    },
    "financial_metrics": {
        "net_revenue_cagr": "12,0% (2022-2025)",
        "gross_margin": "45,0% (2025)",
        "ebitda_margin": "30,3% (2025)",
        "net_income": "R$ 18,0M (2025)",
        "net_debt": "R$ -5,0M (caixa líquido)",
        "leverage": "n/a (caixa líquido)",
        "ev_5x_ebitda": "R$ 150,0M",
        "ev_vs_bar": "ACIMA do bar de Search Fund (<R$100M)",
        "capex_pct_revenue": "4,0%",
    },
    "slide2": {
        "key_considerations": [
            "Margem EBITDA alta (30,3%) mas em queda de 2,3pp em 2 anos.",
            "EV implícito @5x (R$150M) acima do teto de search fund.",
            "Dependência do fundador é risco de transição.",
        ],
        "questions": [
            "Qual a composição da queda de margem 2023->2025?",
            "Qual a concentração dos top 10 clientes?",
            "Existe contrato de recorrência/manutenção?",
            "Qual o papel operacional do fundador hoje?",
        ],
    },
    "slide3": {
        "verdict_line": "Veredito: FURTHER EXPLORE.",
        "bullets": [
            "Negócio rentável e com marca, mas valuation implícito acima do bar.",
            "Necessário validar concentração de clientes e recorrência.",
            "Risco de dependência do dono exige plano de transição.",
        ],
    },
    "pim": {
        "investment_thesis": ["Líder de nicho em nobreaks no Brasil [CIM].",
                              "Setor puxado por data centers e energia instável."],
        "risks": ["Dependência do fundador.", "Concorrência de importados chineses."],
        "products_services": ["Nobreaks senoidais.", "Estabilizadores."],
        "business_model": ["Venda B2B via distribuidores.", "Pós-venda de baterias."],
        "market": {
            "market_definition": ["Mercado brasileiro de nobreaks/UPS."],
            "value_chain": ["Fabricante -> distribuidor -> revenda -> cliente final."],
            "industry_dynamics": ["Fragmentado, players regionais."],
            "market_size": ["~R$2bi [Fonte externa]."],
            "market_drivers": ["Crescimento de data centers."],
            "growth_potential": ["Expansão para linha industrial."],
            "regulatory_landscape": ["Certificação Inmetro."],
        },
        "customers": {
            "customer_segmentation": ["Corporativo, varejo, governo."],
            "revenue_concentration": ["Não informado no CIM."],
            "kyc": ["Clientes recorrentes de TI."],
            "churn": ["Não informado no CIM."],
            "revenue_recurrence": ["Baixa recorrência aparente."],
            "key_account_profiles": ["Não informado no CIM."],
            "channel_assessment": ["Distribuição via canais."],
        },
        "competition": {
            "dynamics": ["Concorrência com APC/Schneider e importados."],
            "positioning": ["TS Shara posicionada em custo-benefício."],
            "profiles": [
                {"name": "APC by Schneider", "points": ["Líder global", "Premium"]},
                {"name": "SMS", "points": ["Player nacional", "Foco varejo"]},
            ],
        },
        "operations": ["Fábrica em São Paulo.", "Produção verticalizada."],
        "suppliers": ["Importação de componentes da Ásia.", "Dependência de baterias."],
        "team": ["~200 funcionários.", "Estrutura familiar."],
        "regulatory": ["Inmetro.", "Normas ABNT."],
        "growth": ["Crescer linha industrial.", "M&A de regionais."],
        "exit": ["Venda estratégica para multinacional.", "Múltiplos de 6-8x EBITDA [Fonte externa]."],
    },
}

out = "data/outputs/_smoketest.pptx"
os.makedirs("data/outputs", exist_ok=True)
fill("assets/Scorecard_Template.pptx", mock, out)
print("Generated:", out)

# ---- verify ----
prs = Presentation(out)
s1 = prs.slides[0]
marks = [s for s in s1.shapes if s.name.startswith("Rectangle ") and s.has_text_frame
         and s.text_frame.text.strip() == "X"]
print(f"Checkboxes marked on slide1: {len(marks)} (expected 20)")
# verdict visible box
for s in s1.shapes:
    if s.has_text_frame and s.text_frame.text.strip() in ("PASS", "FURTHER EXPLORE"):
        from pptx.util import Emu
        print(f"  verdict box {s.text_frame.text.strip()!r} at x={round(Emu(s.left).inches,2)}")
# slide counts
print("Total slides:", len(prs.slides))
for i in (4, 8, 10):  # slide5, slide9, slide11 content present?
    txt = "\n".join(sh.text_frame.text for sh in prs.slides[i].shapes if sh.has_text_frame)
    print(f"  slide{i+1} chars of text: {len(txt)}")
