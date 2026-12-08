"""Análise de empresa (Scorecard + PIM): uma chamada controlada à IA do MergeDesk.

Roda pela sessão de IA da tarefa (app/ai.py): o servidor escolhe o modelo e limita tokens e buscas.
- uma chamada (com busca na web limitada) e, se preciso, uma segunda pedindo a entrega;
- os documentos ficam no cache da conversa: cada busca relê o CIM a uma fração do preço;
- se o modelo principal recusar o material (filtro de segurança), refaz no modelo reserva.

Devolve o dicionário da análise, pronto para o deck_pdf.
"""
from __future__ import annotations

from . import ai, fontes
from .extract import build_content_blocks
from .prompts import get_system_prompt, build_schema


class AnalysisError(Exception):
    pass


_CACHE = {"type": "ephemeral"}   # cache de 5 min: a análise relê o mesmo CIM a cada busca web


def _tools(web_max: int, tool_name: str = "submit_analysis", tool_desc: str = "", schema: dict | None = None) -> list[dict]:
    return [
        {"type": "web_search_20250305", "name": "web_search",
         "max_uses": web_max,
         "user_location": {"type": "approximate", "country": "BR"}},
        {"name": tool_name,
         "description": tool_desc or ("Entrega a análise (Scorecard + PIM) que vira o relatório em PDF."),
         "input_schema": schema or build_schema()},
    ]


def _system(text: str | None = None) -> list[dict]:
    """Instruções fixas com marca de cache (tools + system ficam no cache juntos)."""
    return [{"type": "text", "text": text or get_system_prompt(), "cache_control": _CACHE}]


def _find_tool(message, name):
    for b in message.content:
        if getattr(b, "type", None) == "tool_use" and b.name == name:
            return b
    return None


def _tokens(responses) -> tuple[int, int]:
    tin = tout = 0
    for m in responses:
        u = getattr(m, "usage", None)
        if u is None:
            continue
        tin += (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) \
            + (getattr(u, "cache_read_input_tokens", 0) or 0)
        tout += getattr(u, "output_tokens", 0) or 0
    return tin, tout


def _web_unavailable(e: Exception) -> bool:
    """400 por causa da ferramenta de busca (e não da conta): dá para seguir só com os arquivos."""
    low = (getattr(e, "detail", "") + " " + str(e)).lower()
    return getattr(e, "code", "") == "400" and ("web_search" in low or "tool" in low)


def analyze(file_paths: list[str], prog) -> dict:
    texto = ("Analise o(s) arquivo(s) acima como analista de Search Fund. "
             "Pesquise o mercado brasileiro com web_search (NO MÁXIMO {web_max} buscas, seja "
             "objetivo) e depois chame submit_analysis UMA vez com a análise completa. "
             "Seja conciso e eficiente; não repita raciocínio longo.")
    try:                                       # casos de PE parecidos (Base de Investidas PE) para o bullet "Precedentes" da tese
        from . import pe_base
        prec = pe_base.bloco_para_analise(file_paths)
    except Exception:  # noqa: BLE001
        prec = ""
    if prec:
        texto += "\n\n" + prec.replace("{", "(").replace("}", ")")
    analysis = run_structured(file_paths, prog, user_text=texto)
    # recupera campos que vieram como string JSON (mesmo truncados) -> nunca em branco
    try:
        from .pim_filler import _normalize
        _normalize(analysis)
    except Exception:
        pass
    return analysis


def run_structured(file_paths: list[str], prog, *, user_text: str, system_text: str | None = None,
                   tool_name: str = "submit_analysis", tool_desc: str = "", schema: dict | None = None) -> dict:
    """Lê os arquivos, pesquisa na web (limitado) e devolve o que a IA entregou na ferramenta `tool_name`.
    Serve à Análise (Scorecard + PIM) e ao Diagnóstico de venda: muda só o prompt, a ferramenta e o formato."""
    s = ai.current()
    web_max = s.web_max

    prog.stage("Lendo os arquivos…", 8, 14)
    content = build_content_blocks(file_paths)
    if content and isinstance(content[-1], dict):
        content[-1]["cache_control"] = _CACHE         # documentos no cache: as buscas web releem a fração do preço
    content.append({"type": "text", "text": user_text.replace("{web_max}", str(web_max))})

    tools = _tools(web_max, tool_name, tool_desc, schema)
    system = _system(system_text)
    messages = [{"role": "user", "content": content}]
    searches = {"n": 0}
    web_off = False

    def _first_pass(model):
        nonlocal tools, web_off
        try:
            return ai.stream(s, system=system, tools=tools, messages=messages, prog=prog,
                             searches=searches, model=model)
        except ai.AIError as e:
            if not _web_unavailable(e):
                raise
            prog.note("Pesquisa web indisponível; seguindo só com os arquivos…")
            tools = [t for t in tools if t.get("name") == tool_name]
            web_off = True
            return ai.stream(s, system=system, tools=tools, messages=messages, prog=prog,
                             searches=searches, model=model)

    prog.stage("Analisando…", 16, 28)
    model = ai.MODEL
    final = _first_pass(model)
    responses = [final]
    if getattr(final, "stop_reason", None) == "refusal":
        # filtro de segurança do modelo principal recusou (ex.: falso positivo em material de
        # biotecnologia): refaz a análise inteira no modelo reserva
        prog.note("Refazendo a análise…")
        model, searches["n"] = ai.MODEL_FALLBACK, 0
        final = _first_pass(model)
        responses.append(final)
    if getattr(final, "stop_reason", None) == "refusal":
        raise AnalysisError("A IA recusou analisar este material. Tente de novo ou fale com o suporte.")

    block = _find_tool(final, tool_name)
    if block is None:
        prog.stage("Consolidando…", 82, 88)
        # o pedido vai no texto, com o MESMO system e tools (mudar qualquer um invalida o
        # raciocínio anterior da conversa); forçar a ferramenta não é aceito pelos modelos novos
        messages.append({"role": "assistant", "content": final.content})
        messages.append({"role": "user", "content":
                         f"Agora chame {tool_name} com a resposta completa."})
        again = ai.stream(s, system=system, tools=tools, messages=messages, prog=prog,
                          searches=searches, model=model)
        responses.append(again)
        block = _find_tool(again, tool_name)
        if block is None:
            raise AnalysisError("A IA não retornou a análise estruturada. Tente de novo.")

    analysis = dict(block.input)
    meta = analysis.setdefault("_meta", {})
    meta["web_searches"] = searches["n"]
    meta["web_resultados"] = fontes.coletar_busca(responses)   # endereços que a busca devolveu: confere os links citados
    meta["engine"] = "IA do MergeDesk"
    if model != ai.MODEL:
        meta["fallback"] = True
    if web_off:
        meta["web_search_off"] = True
    tin, tout = _tokens(responses)
    meta.update({"input_tokens": tin, "output_tokens": tout, "tokens": tin + tout})
    if getattr(responses[-1], "stop_reason", None) == "max_tokens":
        meta["truncated"] = True
        prog.note("Atenção: a resposta atingiu o limite de tamanho; recuperei o máximo possível.")
    prog.stage("Análise recebida.", 88, 92, f"{searches['n']} buscas")
    return analysis
