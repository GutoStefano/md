"""MergeDesk MCP connector for the Claude Desktop app.

Bridges the Claude app (covered by your Claude Pro plan - no paid API) to the
MergeDesk software. In a chat you attach the broker's CIM/teaser, run the
"analise_scorecard" prompt, and Claude (using its own reasoning + web search)
calls the `gerar_scorecard_pim` tool, which builds the MergeDesk report and saves
the PDF locally.

Launched by Claude Desktop via stdio: python.exe mcp_server.py
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from app import config, deck_pdf, fontes
from app.util import sanitize_company as _sanitize
from app.prompts import build_schema, get_mcp_prompt

server = Server("mergedesk")


# --------------------------------------------------------------------------- #
# Prompt: the saved MergeDesk analyst instructions (so it is never pasted again).
# --------------------------------------------------------------------------- #
@server.list_prompts()
async def list_prompts():
    return [types.Prompt(
        name="analise_scorecard",
        description="Analista do MergeDesk: analisa o CIM anexado, "
                    "pesquisa o mercado BR e gera o Scorecard + PIM (PDF).",
        arguments=[],
    )]


@server.get_prompt()
async def get_prompt(name: str, arguments: dict | None = None):
    return types.GetPromptResult(
        description="Análise de Search Fund - MergeDesk",
        messages=[types.PromptMessage(
            role="user",
            content=types.TextContent(type="text", text=get_mcp_prompt()),
        )],
    )


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
@server.list_tools()
async def list_tools():
    return [
        types.Tool(
            name="gerar_scorecard_pim",
            description=("Gera o relatório em PDF do MergeDesk (Scorecard + PIM) a partir "
                         "da análise estruturada e salva o arquivo localmente. Chame ao "
                         "final da análise do CIM."),
            inputSchema=build_schema(),
        ),
        types.Tool(
            name="listar_analises",
            description="Lista os últimos relatórios de análise gerados pelo MergeDesk.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict | None):
    if name == "gerar_scorecard_pim":
        return _gerar(arguments or {})
    if name == "listar_analises":
        return _listar()
    return [types.TextContent(type="text", text=f"Ferramenta desconhecida: {name}")]


def _gerar(analysis: dict):
    config.ensure_dirs()
    cfg = config.load_config()
    analysis = dict(analysis)
    analysis["analyst"] = os.environ.get("BATIS_ANALYST", config.analyst_initials())
    analysis["date"] = _dt.datetime.now().strftime("%d/%m/%Y")

    company = _sanitize(analysis.get("company_name", "Empresa"))
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_pdf = config.OUTPUTS_DIR / f"{company}_{stamp}.pdf"
    out_json = config.OUTPUTS_DIR / f"{company}_{stamp}.json"

    meta = analysis.setdefault("_meta", {})
    meta["kind"] = "scorecard"
    meta.setdefault("ev_multiple", config.ev_multiple())
    from app.scoring import apply_verdict_rule
    apply_verdict_rule(analysis)        # confere os deal-breakers da tese; a decisão Pass / Further explore é de uma pessoa
    # aqui a busca roda no app do Claude: o servidor não vê os resultados, então os links ficam sem confirmação
    fontes.aplicar(analysis, capturou=False)
    out_json.write_text(json.dumps(analysis, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    res = deck_pdf.fill(analysis, out_pdf)
    if not os.environ.get("BATIS_NO_OPEN"):
        try:
            os.startfile(str(config.OUTPUTS_DIR))   # reveal the folder for the user
        except Exception:
            pass

    msg = (f"✅ Relatório gerado com sucesso.\n\n"
           f"Empresa: {analysis.get('company_name', company)}\n"
           f"Decisão: pendente. Leia o relatório e registre no MergeDesk: Pass ou Further explore.\n"
           f"Arquivo: {config.OUTPUTS_DIR / res['output']}\n\n"
           f"A pasta de saídas foi aberta. Abra o arquivo para revisar.")
    return [types.TextContent(type="text", text=msg)]


def _listar():
    config.ensure_dirs()
    files = sorted(list(config.OUTPUTS_DIR.glob("*.pdf")) + list(config.OUTPUTS_DIR.glob("*.pptx")),
                   key=lambda p: p.stat().st_mtime, reverse=True)[:20]
    if not files:
        return [types.TextContent(type="text", text="Nenhuma análise gerada ainda.")]
    lines = [f"- {p.name}" for p in files]
    return [types.TextContent(type="text",
                              text="Últimas análises:\n" + "\n".join(lines))]


async def run_stdio():
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(run_stdio())
