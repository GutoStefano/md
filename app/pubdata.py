"""Enriquecimento com dados públicos GRATUITOS (sem chave de API):

- CNPJ (Receita Federal) via BrasilAPI, com fallback ReceitaWS — razão social,
  CNAE, porte, situação, capital, sócios (QSA).
- Macro (Banco Central / SGS) — Selic meta, IPCA 12m, câmbio USD/BRL.

Regras: nunca levanta exceção pro chamador (retorna None/{}), faz cache em disco
e usa só a biblioteca padrão (urllib) — o app roda sem `requests`.
"""
from __future__ import annotations

import json
import re
import ssl
import time
import urllib.request

from . import config

_UA = {"User-Agent": "MergeDesk/1.0 (+desktop)"}
_CACHE = config.DATA_DIR / "pubcache"


def _http_json(url: str, timeout: int = 15):
    req = urllib.request.Request(url, headers=_UA)
    for ctx in (ssl.create_default_context(), _insecure_ctx()):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                if r.status and r.status >= 400:
                    return None
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception:
            continue
    return None


def _insecure_ctx():
    # o Python embeddable pode não trazer o bundle de certificados
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _cache_get(key: str, max_age_s: int):
    p = _CACHE / (key + ".json")
    try:
        if p.exists() and (time.time() - p.stat().st_mtime) < max_age_s:
            return json.loads(p.read_text("utf-8"))
    except Exception:
        pass
    return None


def _cache_put(key: str, data) -> None:
    try:
        _CACHE.mkdir(parents=True, exist_ok=True)
        (_CACHE / (key + ".json")).write_text(
            json.dumps(data, ensure_ascii=False), "utf-8")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# CNPJ / Receita Federal
# --------------------------------------------------------------------------- #
def cnpj(raw: str):
    d = re.sub(r"\D", "", raw or "")
    if len(d) != 14:
        return None
    cached = _cache_get("cnpj_" + d, 7 * 86400)
    if cached is not None:
        return cached or None
    out = _norm_brasilapi(_http_json(f"https://brasilapi.com.br/api/cnpj/v1/{d}"))
    if out is None:
        out = _norm_receitaws(_http_json(f"https://receitaws.com.br/v1/cnpj/{d}"))
    if out:
        _cache_put("cnpj_" + d, out)
    return out


def _regime(simples, mei, natureza):
    if mei is True:
        return "MEI"
    if simples is True:
        return "Simples Nacional"
    if simples is False:
        return "Lucro Presumido/Real"
    return natureza or None


def _norm_brasilapi(j):
    if not isinstance(j, dict) or not j.get("razao_social"):
        return None
    socios = [{"nome": s.get("nome_socio"), "qual": s.get("qualificacao_socio"),
               "desde": s.get("data_entrada_sociedade")}
              for s in (j.get("qsa") or [])]
    return {
        "cnpj": j.get("cnpj"), "razao_social": j.get("razao_social"),
        "nome_fantasia": j.get("nome_fantasia"),
        "cnae": j.get("cnae_fiscal_descricao"), "cnae_cod": j.get("cnae_fiscal"),
        "porte": j.get("porte"), "situacao": j.get("descricao_situacao_cadastral"),
        "abertura": j.get("data_inicio_atividade"),
        "capital_social": j.get("capital_social"),
        "municipio": j.get("municipio"), "uf": j.get("uf"),
        "natureza": j.get("natureza_juridica"),
        "simples": j.get("opcao_pelo_simples"), "mei": j.get("opcao_pelo_mei"),
        "regime": _regime(j.get("opcao_pelo_simples"), j.get("opcao_pelo_mei"),
                          j.get("natureza_juridica")),
        "socios": socios, "fonte": "Receita Federal · BrasilAPI",
    }


def _norm_receitaws(j):
    if not isinstance(j, dict) or j.get("status") == "ERROR" or not j.get("nome"):
        return None
    socios = [{"nome": s.get("nome"), "qual": s.get("qual"), "desde": None}
              for s in (j.get("qsa") or [])]
    atv = (j.get("atividade_principal") or [{}])
    return {
        "cnpj": j.get("cnpj"), "razao_social": j.get("nome"),
        "nome_fantasia": j.get("fantasia"),
        "cnae": atv[0].get("text") if atv else None, "cnae_cod": None,
        "porte": j.get("porte"), "situacao": j.get("situacao"),
        "abertura": j.get("abertura"), "capital_social": j.get("capital_social"),
        "municipio": j.get("municipio"), "uf": j.get("uf"),
        "socios": socios, "fonte": "Receita Federal · ReceitaWS",
    }


def rfb_brief(d: dict) -> str:
    """Bloco de texto factual (RFB) p/ injetar no prompt do motor."""
    if not d:
        return ""
    L = ["DADOS CADASTRAIS OFICIAIS (Receita Federal) — use como base factual e "
         "NÃO os contradiga:",
         f"- Razão social: {d.get('razao_social') or '—'}"]
    if d.get("nome_fantasia"):
        L.append(f"- Nome fantasia: {d['nome_fantasia']}")
    if d.get("cnae"):
        L.append(f"- Atividade (CNAE): {d['cnae']}")
    loc = " / ".join(x for x in (d.get("municipio"), d.get("uf")) if x)
    if loc:
        L.append(f"- Sede: {loc}")
    meta = " · ".join(x for x in (d.get("porte"), d.get("situacao"),
                                  (f"abertura {d.get('abertura')}" if d.get("abertura") else "")) if x)
    if meta:
        L.append(f"- Porte/situação: {meta}")
    if d.get("regime"):
        L.append(f"- Regime tributário: {d['regime']} (considere o impacto em margem e valuation)")
    socios = d.get("socios") or []
    if socios:
        nomes = "; ".join(f"{s.get('nome')} ({s.get('qual')})" for s in socios[:8] if s.get("nome"))
        L.append(f"- Quadro societário (QSA): {nomes}")
    return "\n".join(L)


# --------------------------------------------------------------------------- #
# Macro (Banco Central / SGS)
# --------------------------------------------------------------------------- #
_SGS = {"selic": 432, "ipca_12m": 13522, "usd_brl": 1}


def macro() -> dict:
    cached = _cache_get("macro", 6 * 3600)
    if cached is not None:
        return cached
    out = {}
    for key, code in _SGS.items():
        j = _http_json(
            f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados/ultimos/1?formato=json")
        try:
            out[key] = float(str(j[0]["valor"]).replace(",", "."))
            out[key + "_data"] = j[0]["data"]
        except Exception:
            out[key] = None
    if any(out.get(k) is not None for k in _SGS):
        _cache_put("macro", out)
    return out
