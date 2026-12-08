"""Deal-breakers da tese no Scorecard (fatos), sem veredito automático.

Desde dez/2026 a decisão PASS / FURTHER EXPLORE é humana (app/decisao.py: registrada no app, por quem e quando, e
compartilhada com a equipe pelo pipeline). Aqui só se confere, com os números do material, quais deal-breakers da
tese do fundo foram acionados, e os checkboxes do scorecard ficam coerentes com eles. O N da tese (`flags_to_pass`)
virou o limite de alerta: a partir dele o slide 3 destaca o número de deal-breakers, mas não decide nada.
"""
from __future__ import annotations

from . import tese as _tese

PASS_FLAGS = list(_tese.FLAGS)

# flag -> critério do scorecard que deve ficar FALSE quando a flag é True
_FLAG_TO_CRIT = {k: c for k, c in _tese.FLAGS.items() if c}

THRESHOLD = _tese.DEFAULT["flags_to_pass"]


def _as_dict(v):
    return v if isinstance(v, dict) else {}


def _as_list(v):
    return v if isinstance(v, list) else ([] if v in (None, False, True, "") else [v])


def deal_breakers(flags, t: dict | None = None) -> list[str]:
    """Deal-breakers da tese acionados (só os ligados na tese). Tolera `flags` fora do formato."""
    t = t or _tese.current()
    flags = _as_dict(flags)
    return [k for k in _tese.active_flags(t) if flags.get(k) is True]


def compute_verdict(flags, t: dict | None = None) -> tuple[str, list[str]]:
    """Compatibilidade (testes e conectores antigos): o veredito não é mais calculado; volta "" e os acionados."""
    return "", deal_breakers(flags, t)


def _avaliar_proprios(sc: dict, flags: dict, t: dict) -> None:
    """Limites criados pelo usuário: a IA traz o número, e aqui se compara com o limite (o que ela marcar não conta).
    `criterio` leva só o nome: o Q&A lê o scorecard e vai para o vendedor, que não pode ver o limite do fundo."""
    for c in t.get("custom_limits") or []:
        d = _as_dict(sc.get(c["id"]))
        valor = _tese.valor_medido(d.get("valor"), c)
        resposta = _tese.avaliar_proprio(c, valor)
        txt = " ".join(str(d.get("justification") or "").split())[:500]
        if resposta == "?":                       # sem número não há fonte a cobrar: a lacuna fica dita no texto
            txt = "Não informado no material" + (f": {txt}" if txt else ".")
        sc[c["id"]] = {"answer": resposta, "valor": valor, "criterio": c["nome"], "justification": txt,
                       **({"certeza": d["certeza"]} if d.get("certeza") else {})}
        flags[c["id"]] = resposta == "N"          # sem o dado ("?") não derruba o deal


PREFIXO = "Deal-breakers da tese acionados"


def _linha_deal_breakers(hit: list, t: dict, ajustado: bool = False, havia: bool = False) -> str:
    """O ponto do slide 3 com os deal-breakers acionados (fatos, sem decidir). `ajustado`: um ajuste do comitê
    mudou algum deles; `havia`: antes do ajuste havia deal-breaker acionado (para dizer que agora não há nenhum)."""
    if not hit:
        return f"{PREFIXO}: nenhum, depois dos ajustes do comitê. [Análise]" if ajustado and havia else ""
    on = _tese.active_flags(t)
    n = t["flags_to_pass"]
    gatilho = "; ".join(_tese.flag_label(k, t) for k in hit)
    alerta = f" Atenção: acima do limite de alerta da tese ({n})." if len(hit) >= n else ""
    obs = " Considera os ajustes do comitê." if ajustado else ""
    return f"{PREFIXO} ({len(hit)}/{len(on)}): {gatilho}.{alerta}{obs} [Análise]"


def _tese_da(meta: dict) -> dict:
    try:
        return _tese.clean(meta["tese"]) if isinstance(meta.get("tese"), dict) else _tese.current()
    except ValueError:
        return _tese.current()


def recontar(analysis: dict) -> dict:
    """Depois de um ajuste do comitê no Scorecard (app/ajustes.py): os deal-breakers ligados a critérios seguem a
    resposta ajustada e o ponto do slide 3 é refeito. Os outros (crescimento, porte, setor, região) ficam como a
    análise conferiu. As flags da análise ficam guardadas em `_meta.pass_flags_ia`, para desfazer."""
    meta = _as_dict(analysis.get("_meta")); analysis["_meta"] = meta
    sc = _as_dict(analysis.get("scorecard"))
    s3 = _as_dict(analysis.get("slide3")); analysis["slide3"] = s3
    t = _tese_da(meta)
    ajustes = _as_dict(meta.get("ajustes"))
    if "pass_flags_ia" not in meta:
        meta["pass_flags_ia"] = dict(_as_dict(analysis.get("pass_flags")))
        meta["pass_flags_hit_ia"] = list(_as_list(meta.get("pass_flags_hit")))
    flags = dict(_as_dict(meta["pass_flags_ia"]))
    mexeu = False
    for flag, crit in _FLAG_TO_CRIT.items():
        if crit in ajustes and isinstance(sc.get(crit), dict):
            flags[flag] = str(sc[crit].get("answer") or "").upper() == "N"
            mexeu = mexeu or bool(t["flags_on"].get(flag))
    for c in t.get("custom_limits") or []:        # limites próprios: a resposta (do app ou do comitê) é a flag
        flags[c["id"]] = str(_as_dict(sc.get(c["id"])).get("answer") or "").upper() == "N"
        mexeu = mexeu or (c["id"] in ajustes and bool(t["flags_on"].get(c["id"])))
    hit = deal_breakers(flags, t)
    meta["pass_flag_count"] = len(hit)
    meta["pass_flags_hit"] = hit
    bullets = [b for b in _as_list(s3.get("bullets")) if not str(b).startswith(PREFIXO)]
    linha = _linha_deal_breakers(hit, t, ajustado=mexeu, havia=bool(meta.get("pass_flags_hit_ia")))
    s3["bullets"] = ([linha] if linha else []) + bullets
    if ajustes:
        analysis["pass_flags"] = {k: v for k, v in flags.items() if k in _tese.FLAGS or k == "rationale"}
    else:                                         # tudo desfeito: volta ao que a análise conferiu
        analysis["pass_flags"] = dict(_as_dict(meta.pop("pass_flags_ia", {})))
        meta.pop("pass_flags_hit_ia", None)
    return analysis


def apply_verdict_rule(analysis: dict, t: dict | None = None) -> dict:
    """Confere os deal-breakers e deixa scorecard e slide 3 coerentes. NÃO decide o veredito: `verdict` fica vazio
    até alguém decidir no app. Blindado contra campos com tipo inesperado vindos do modelo."""
    if not isinstance(analysis, dict):
        return analysis
    meta = _as_dict(analysis.get("_meta")); analysis["_meta"] = meta
    if t is None:                                 # a tese que valeu na análise (ou a atual)
        try:
            t = _tese.clean(meta["tese"]) if isinstance(meta.get("tese"), dict) else _tese.current()
        except ValueError:
            t = _tese.current()
    s3 = _as_dict(analysis.get("slide3")); analysis["slide3"] = s3
    sc = _as_dict(analysis.get("scorecard")); analysis["scorecard"] = sc

    flags = dict(_as_dict(analysis.get("pass_flags")))
    _avaliar_proprios(sc, flags, t)
    hit = deal_breakers(flags, t)
    analysis["verdict"] = ""                      # decisão humana (app/decisao.py)
    s3.pop("verdict_line", None)

    # alinha os checkboxes do scorecard com os deal-breakers (evita contradição), sem perder certeza e o que falta
    for flag, crit in _FLAG_TO_CRIT.items():
        if isinstance(flags.get(flag), bool):
            prev = sc.get(crit) if isinstance(sc.get(crit), dict) else {}
            why = str(prev.get("justification") or flags.get("rationale") or "").strip()
            sc[crit] = {**prev, "answer": "N" if flags[flag] else "Y", "justification": why}

    meta["pass_flag_count"] = len(hit)
    meta["pass_flags_hit"] = hit
    meta["tese"] = t
    meta["tese_resumo"] = _tese.summary(t)

    # linha de transparência no topo dos pontos do slide 3: os fatos, sem decidir
    linha = _linha_deal_breakers(hit, t)
    if linha:
        s3["bullets"] = [linha] + _as_list(s3.get("bullets"))

    # red-team ao fim dos pontos do slide 3
    rt = _as_list(analysis.get("red_team"))
    if rt:
        s3["bullets"] = _as_list(s3.get("bullets")) + [f"Red-team — {b}" for b in rt]

    return analysis
