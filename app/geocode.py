"""Geocoding grátis via Nominatim (OpenStreetMap) — cidade/UF -> lat/long.

Sem chave. Respeita a política de uso do Nominatim:
  - User-Agent identificando a aplicação (obrigatório);
  - no máximo 1 requisição por segundo (throttle);
  - cache local em disco para NUNCA repetir a mesma busca.

Nada aqui levanta exceção pro chamador: offline / erro -> devolve None e a UI
simplesmente não mostra o pino daquela empresa.
"""
from __future__ import annotations

import json
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request

from . import config

# limpa ruído comum do texto extraído ("Matriz em Amparo" -> "Amparo")
_CITY_NOISE = re.compile(
    r"^(matriz|sede|unidade|planta|filial|f[áa]brica|escrit[óo]rio|cidade|munic[íi]pio)"
    r"\b[\s:,\-]*(em|no|na|de|do|da)?\s*", re.I)


def _clean_city(city: str) -> str:
    c = re.sub(r"\(.*?\)", "", (city or "")).strip()      # tira parênteses
    c = _CITY_NOISE.sub("", c).strip(" .,-")
    return c

_ENDPOINT = "https://nominatim.openstreetmap.org/search"
_UA = "MergeDesk/1.0 (deal-flow desktop app; contato via app)"
_CACHE_PATH = config.DATA_DIR / "geocode_cache.json"

_lock = threading.Lock()
_last_call = [0.0]          # timestamp da última chamada à rede (throttle 1/s)
_cache: dict | None = None


def _load_cache() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            _cache = {}
    return _cache


def _save_cache() -> None:
    try:
        config.ensure_dirs()
        _CACHE_PATH.write_text(json.dumps(_cache, ensure_ascii=False, indent=0),
                               encoding="utf-8")
    except Exception:
        pass


def _key(city: str, uf: str) -> str:
    return f"{_clean_city(city).lower()}|{(uf or '').strip().upper()}"


def _ctx(insecure=False):
    c = ssl.create_default_context()
    if insecure:
        c.check_hostname = False
        c.verify_mode = ssl.CERT_NONE
    return c


def _query_nominatim(city: str, uf: str):
    """Uma chamada à rede, com throttle de 1 req/s. Devolve (lat, lon) ou None."""
    q = ", ".join([p for p in (_clean_city(city), uf, "Brasil") if p])
    params = urllib.parse.urlencode({
        "q": q, "format": "jsonv2", "limit": 1,
        "countrycodes": "br", "accept-language": "pt-BR"})
    url = f"{_ENDPOINT}?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": _UA,
                                               "Accept": "application/json"})
    # respeita 1 req/s global
    wait = 1.05 - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    _last_call[0] = time.time()
    for insecure in (False, True):
        try:
            with urllib.request.urlopen(req, timeout=12, context=_ctx(insecure)) as r:
                arr = json.loads(r.read().decode("utf-8", "replace"))
            if arr:
                return round(float(arr[0]["lat"]), 5), round(float(arr[0]["lon"]), 5)
            return None
        except Exception:
            continue
    return None


def cached(city: str, uf: str):
    """Coordenada já em cache, sem tocar na rede. (lat, lon) | None."""
    v = _load_cache().get(_key(city, uf))
    return tuple(v) if isinstance(v, list) and len(v) == 2 else None


def geocode(city: str, uf: str, allow_network: bool = True):
    """(lat, lon) da cidade/UF. Usa cache; só bate na rede se allow_network.
    Grava resultado (inclusive 'não encontrado' = None) pra não repetir."""
    if not (uf or "").strip():
        return None
    k = _key(city, uf)
    c = _load_cache()
    if k in c:
        v = c[k]
        return tuple(v) if isinstance(v, list) and len(v) == 2 else None
    if not allow_network:
        return None
    with _lock:
        if k in c:                        # outra thread pode ter resolvido
            v = c[k]
            return tuple(v) if isinstance(v, list) and len(v) == 2 else None
        res = _query_nominatim(city, uf)
        c[k] = list(res) if res else None
        _save_cache()
    return res


def warm(pairs, cap: int = 40) -> dict:
    """Geocodifica (throttled) as cidades ainda não cacheadas. Devolve um resumo.
    `pairs` = iterável de (city, uf). `cap` limita quantas buscas de rede por chamada
    (o resto fica pra próxima passada), respeitando o Nominatim."""
    done = 0
    hits = 0
    seen = set()
    for city, uf in pairs:
        k = _key(city, uf)
        if k in seen:
            continue
        seen.add(k)
        if cached(city, uf) is not None or k in _load_cache():
            continue
        if done >= cap:
            break
        r = geocode(city, uf, allow_network=True)
        done += 1
        if r:
            hits += 1
    return {"queried": done, "found": hits, "cache_size": len(_load_cache())}


def coords_for(items) -> dict:
    """Mapa {"city|UF": [lat,lon]} só com o que JÁ está em cache (zero rede).
    Usado pra montar os pinos do mapa sem travar o dashboard."""
    out = {}
    for city, uf in items:
        r = cached(city, uf)
        if r:
            # chaveado pela cidade CRUA (a que o front tem em pins), não a limpa
            out[f"{(city or '').strip().lower()}|{(uf or '').strip().upper()}"] = [r[0], r[1]]
    return out
