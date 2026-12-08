"""Busca na web incluída no plano (fontes iniciais do Estudo Setorial), COM FONTE.

A busca passa pelo servidor do MergeDesk (/v1/ai/search), dentro da sessão de IA da tarefa: a
chave do provedor de busca fica só no servidor, o cliente não configura nada e o servidor limita
quantas buscas cada estudo pode fazer.

Regras: nunca levanta exceção pro chamador (retorna []), usa só urllib (o app roda sem `requests`)
e é NO-OP fora de uma sessão de IA ou sem internet.
"""
from __future__ import annotations

import json
import urllib.request

_UA = "MergeDesk/1.0 (+desktop)"


def _session():
    try:
        from . import ai
        return getattr(ai._TL, "s", None)
    except Exception:
        return None


def available() -> str | None:
    """"sfa" quando há sessão de IA nesta tarefa (a busca vem com o plano); senão None."""
    return "sfa" if _session() is not None else None


def search(query: str, n: int = 5) -> list[dict]:
    """Busca pelo servidor do MergeDesk. [] fora de sessão, sem internet ou sem resultados."""
    s = _session()
    q = (query or "").strip()
    if s is None or not q:
        return []
    try:
        from . import ai
        req = urllib.request.Request(
            ai.gateway_url() + "/search", method="POST",
            data=json.dumps({"q": q, "n": max(1, min(int(n), 10))}).encode("utf-8"),
            headers={"content-type": "application/json", "x-api-key": s.token, "User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode("utf-8", "replace") or "{}")
    except Exception:
        return []
    return [r for r in (d.get("results") or []) if r.get("url") and r.get("title")]


def search_brief(query: str, n: int = 5, header: str = "") -> str:
    """Bloco de texto (com fontes) p/ injetar no prompt do motor."""
    res = search(query, n)
    if not res:
        return ""
    lines = [header or f"RESULTADOS DE BUSCA WEB para “{query}” (use como base, cite a fonte):"]
    for r in res:
        sn = (r.get("snippet") or "").strip().replace("\n", " ")
        lines.append(f"- {r['title']} — {r['url']}" + (f"\n  {sn[:220]}" if sn else ""))
    return "\n".join(lines)
