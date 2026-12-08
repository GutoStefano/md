"""Contorno dos municípios de um estado, para o zoom do mapa da aba Início (dez/2026).

Fonte: API de malhas do IBGE (grátis, sem chave) + nomes da API de localidades do IBGE. Só o estado clicado é pedido,
e a resposta fica guardada em <dados>/geo/malha_<UF>.json: o mesmo estado nunca é baixado de novo. Sem internet, o
zoom não abre e o mapa do Brasil continua como está. Nada aqui levanta exceção para quem chama.
"""
from __future__ import annotations

import json
import threading

from . import config
from .pubdata import _http_json

UF_COD = {"RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22, "CE": 23, "RN": 24,
          "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32, "RJ": 33, "SP": 35, "PR": 41, "SC": 42,
          "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53}
_MALHA = ("https://servicodados.ibge.gov.br/api/v3/malhas/estados/{cod}"
          "?formato=application/vnd.geo+json&qualidade=minima&intrarregiao=municipio")
_NOMES = "https://servicodados.ibge.gov.br/api/v1/localidades/estados/{uf}/municipios"
_lock = threading.Lock()


def _dir():
    return config.DATA_DIR / "geo"


def _aneis(geom: dict) -> list:
    """Polygon / MultiPolygon -> lista de anéis [[lon, lat], ...] com 4 casas (cerca de 10 m)."""
    t, c = (geom or {}).get("type"), (geom or {}).get("coordinates") or []
    poligonos = [c] if t == "Polygon" else c if t == "MultiPolygon" else []
    return [[[round(x, 4), round(y, 4)] for x, y in anel] for p in poligonos for anel in p if len(anel) >= 3]


def montar(malha: dict, nomes: list) -> dict:
    """Junta a malha (codarea) com os nomes (id) num formato curto para a tela."""
    nome = {str(m.get("id")): m.get("nome") or "" for m in (nomes or []) if isinstance(m, dict)}
    mun = []
    for f in (malha or {}).get("features") or []:
        cod = str(((f or {}).get("properties") or {}).get("codarea") or "")
        aneis = _aneis((f or {}).get("geometry"))
        if cod and aneis:
            mun.append({"id": cod, "nome": nome.get(cod, ""), "g": aneis})
    return {"mun": mun}


def municipios(uf: str) -> dict | None:
    uf = (uf or "").strip().upper()
    if uf not in UF_COD:
        return None
    arq = _dir() / f"malha_{uf}.json"
    with _lock:
        try:
            if arq.exists():
                return json.loads(arq.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001  (arquivo estragado: baixa de novo)
            pass
        malha = _http_json(_MALHA.format(cod=UF_COD[uf]), timeout=30)
        if not malha:
            return None
        nomes = _http_json(_NOMES.format(uf=uf), timeout=30) or []
        out = {"uf": uf, **montar(malha, nomes)}
        if not out["mun"]:
            return None
        try:
            _dir().mkdir(parents=True, exist_ok=True)
            arq.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        return out
