"""Dados do MergeDesk para os critérios do Scorecard que costumam ser opinião (página "Por que cada marcação").

- Fragmented Market: a RAIS (Ministério do Trabalho) do setor da empresa: quantos estabelecimentos existem e como
  se dividem por porte, no estado da sede e no Brasil (app/rais.py, base que vem com o app).
- Acyclical: como o setor se saiu nas crises de 2015-16 e de 2020, pelas séries de volume do IBGE
  (assets/ciclos_ibge.json, gerado por scripts/gerar_base_ciclos.py), comparado com o PIB.

A IA informa a CNAE da empresa (`cnae_principal`, com a UF da sede em `hq_uf`); o app busca os números. Eles aparecem ao lado da resposta da
IA como "indício", com a fonte; quando apontam para o lado contrário, a página pede para conferir. O app não troca
a resposta: o mercado relevante da empresa pode ser mais estreito que a CNAE.
"""
from __future__ import annotations

import json
import re

from . import config

_CICLOS: dict = {}


def _ciclos() -> dict:
    if not _CICLOS:
        try:
            _CICLOS.update(json.loads((config.ASSETS_DIR / "ciclos_ibge.json").read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return _CICLOS


def _cnae(v) -> str:
    """'4120-4/00' ou '4120400' -> '4120400' (7 dígitos), senão ''."""
    d = re.sub(r"\D", "", str(v or ""))
    return d if len(d) == 7 else ""


def _fmt_cnae(d: str) -> str:
    return f"{d[:4]}-{d[4]}/{d[5:]}" if len(d) == 7 else d


def _int(v) -> str:
    return f"{int(round(v)):,}".replace(",", ".")


def _pct(v) -> str:
    return f"{v:.1f}".replace(".", ",") + "%"


def fragmentacao(cnae: str, uf: str = "") -> dict | None:
    """Estabelecimentos do setor por porte (RAIS), na UF da sede (se houver dado) e no Brasil."""
    from . import rais
    d = _cnae(cnae)
    if not d or not rais.disponivel():
        return None
    uf = str(uf or "").upper()[:2]
    r = rais.resumo([d], [uf]) if uf else None
    if not r or not r.get("estabelecimentos"):
        r, uf = rais.resumo([d], None), ""
    if not r or not r.get("estabelecimentos"):
        return None
    faixas = r.get("faixas") or []
    pequenos = sum(f["pct"] for f in faixas if f.get("faixa") in ("1 a 4", "5 a 9", "10 a 19", "20 a 49"))
    est, grandes = int(r["estabelecimentos"]), int(r.get("de_100_ou_mais") or 0)
    if est >= 300 and pequenos >= 85:
        sinal = "pulverizado"
    elif est < 60 or (grandes / est) >= 0.15:
        sinal = "concentrado"
    else:
        sinal = "intermediário"
    onde = f"em {uf}" if uf else "no Brasil"
    texto = (f"RAIS {r.get('ano')}, CNAE {_fmt_cnae(d)} {onde}: {_int(est)} estabelecimentos; {_pct(pequenos)} com menos de "
             f"50 empregados; {_int(grandes)} com 100 ou mais.")
    return {"sinal": sinal, "texto": texto, "fonte": r.get("fonte") or "RAIS", "estabelecimentos": est,
            "pct_menos_50": round(pequenos, 1), "de_100_ou_mais": grandes, "uf": uf, "cnae": _fmt_cnae(d)}


def ciclos(cnae: str) -> dict | None:
    """Queda do setor nas crises de 2015-16 e 2020 (volume, IBGE), ao lado da queda do PIB."""
    d = _cnae(cnae)
    base = _ciclos()
    if not d or not base:
        return None
    div = d[:2]
    s = (base.get("industria_por_divisao") or {}).get(div)
    if not s:
        s = (base.get("setores") or {}).get((base.get("divisao_para_setor") or {}).get(div, ""))
    pib = (base.get("setores") or {}).get("pib")
    if not s or not pib or s.get("crise_2015_16") is None or s.get("crise_2020") is None:
        return None
    a, b, pa, pb = s["crise_2015_16"], s["crise_2020"], pib["crise_2015_16"], pib["crise_2020"]
    if a >= pa and b >= pb:
        sinal = "resistente"
    elif a < pa and b < pb:
        sinal = "cíclico"
    else:
        sinal = "misto"
    sv = lambda v: ("+" if v > 0 else "") + _pct(v)                         # noqa: E731
    texto = (f"IBGE, {s['nome']}: {sv(a)} em 2015-16 (PIB {sv(pa)}) e {sv(b)} em 2020 (PIB {sv(pb)}), em volume.")
    return {"sinal": sinal, "texto": texto, "fonte": s.get("fonte") or "IBGE", "setor": s["nome"],
            "crise_2015_16": a, "crise_2020": b, "pib_2015_16": pa, "pib_2020": pb}


def aplicar(analysis: dict) -> dict:
    """Busca os dados do setor da empresa e guarda em _meta.evidencias (o PDF usa o que foi guardado)."""
    cnae, uf = analysis.get("cnae_principal"), analysis.get("hq_uf")
    ev = {}
    try:
        f = fragmentacao(cnae, uf)
        if f:
            ev["fragmented_market"] = f
    except Exception:  # noqa: BLE001 — dado extra: nunca derruba a análise
        pass
    try:
        c = ciclos(cnae)
        if c:
            ev["acyclical"] = c
    except Exception:  # noqa: BLE001
        pass
    if ev:
        analysis.setdefault("_meta", {})["evidencias"] = ev
    return ev


def confere(criterio: str, resposta: str, ev: dict | None) -> str:
    """Aviso quando o dado do MergeDesk aponta para o lado contrário da resposta da IA ("" se não há conflito)."""
    if not ev or resposta not in ("Y", "N"):
        return ""
    s = ev.get("sinal")
    if criterio == "fragmented_market":
        if resposta == "N" and s == "pulverizado":
            return "Confira: a RAIS mostra um setor pulverizado; vale checar se o mercado relevante da empresa é mais estreito."
        if resposta == "Y" and s == "concentrado":
            return "Confira: a RAIS mostra poucos estabelecimentos ou muitos de grande porte no setor."
    if criterio == "acyclical":
        if resposta == "Y" and s == "cíclico":
            return "Confira: o setor caiu mais que o PIB nas duas crises; a resposta precisa de prova da própria empresa."
        if resposta == "N" and s == "resistente":
            return "Confira: o setor caiu menos que o PIB nas duas crises."
    return ""
