"""End-to-end test of the MCP server exactly as Claude Desktop drives it:
spawn the server over stdio, list prompts/tools, call gerar_scorecard_pim."""
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from app.template_map import CRITERIA_KEYS

mock = {
    "company_name": "TS Shara",
    "verdict": "FURTHER EXPLORE",
    "scorecard": {k: {"answer": ["Y", "N", "?"][i % 3], "justification": "x"}
                  for i, k in enumerate(CRITERIA_KEYS)},
    "notes": {"industry": "Mercado fragmentado [Fonte externa].",
              "financial": "EBITDA 30,3% (2025).", "business": "Dependência do dono."},
    "financial_metrics": {"net_revenue_cagr": "12%", "gross_margin": "45%",
                          "ebitda_margin": "30,3%", "net_income": "R$18M",
                          "net_debt": "R$-5M", "leverage": "n/a",
                          "ev_5x_ebitda": "R$150M", "ev_vs_bar": "ACIMA",
                          "capex_pct_revenue": "4%"},
    "slide2": {"key_considerations": ["Margem em queda."], "questions": ["Concentração?"]},
    "slide3": {"verdict_line": "Veredito: FURTHER EXPLORE.", "bullets": ["Validar recorrência."]},
    "pim": {
        "investment_thesis": ["Líder de nicho [CIM]."], "risks": ["Dependência do dono."],
        "products_services": ["Nobreaks."], "business_model": ["B2B."],
        "market": {k: ["x"] for k in ["market_definition", "value_chain", "industry_dynamics",
                                      "market_size", "market_drivers", "growth_potential",
                                      "regulatory_landscape"]},
        "customers": {k: ["x"] for k in ["customer_segmentation", "revenue_concentration",
                                         "kyc", "churn", "revenue_recurrence",
                                         "key_account_profiles", "channel_assessment"]},
        "competition": {"dynamics": ["x"], "positioning": ["x"],
                        "profiles": [{"name": "APC", "points": ["Líder"]}]},
        "operations": ["Fábrica SP."], "suppliers": ["Ásia."], "team": ["200 func."],
        "regulatory": ["Inmetro."], "growth": ["Linha industrial."], "exit": ["Estratégico."],
    },
}


async def main():
    # Optional: pass a path to BatisAnalyser.exe to test the frozen connector.
    if len(sys.argv) > 1:
        command, args = sys.argv[1], ["serve"]
    else:
        command, args = sys.executable, ["mcp_server.py"]
    params = StdioServerParameters(
        command=command, args=args, cwd=ROOT,
        env={**os.environ, "BATIS_NO_OPEN": "1"})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("tools:", [t.name for t in tools.tools])
            prompts = await session.list_prompts()
            print("prompts:", [p.name for p in prompts.prompts])
            gp = await session.get_prompt("analise_scorecard")
            print("prompt chars:", len(gp.messages[0].content.text))
            res = await session.call_tool("gerar_scorecard_pim", mock)
            print("---- tool result ----")
            print(res.content[0].text.encode("ascii", "replace").decode())


if __name__ == "__main__":
    asyncio.run(main())
