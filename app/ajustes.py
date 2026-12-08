"""Ajustes do comitê no Scorecard: quem lê o relatório pode trocar a marcação da IA (Y, N ou ?) com uma nota.

Como a decisão (app/decisao.py), cada ajuste é um evento do pipeline (`an_ajuste`, ref = nome do arquivo da análise,
sem extensão) que vai para a equipe pela pasta ou pela nuvem; vale o mais recente de cada critério, e resposta vazia
desfaz o ajuste (volta a resposta da IA). Ao ajustar, o JSON da análise neste computador guarda a resposta da IA em
`answer_ia`, o registro em `_meta.ajustes` ({critério: {de, para, por, em, nota}}), os deal-breakers são recontados
(app/scoring.recontar) e o PDF é gerado de novo, sem IA, com "Ajustado pelo comitê" na página das justificativas.

`estado()` monta o que a janela "Revisar o Scorecard" mostra: as 20 respostas (e os limites próprios do fundo), com a
justificativa, a certeza, o que falta, o que mudaria a resposta, os dados do setor e a regra de cada critério.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from . import config

RESPOSTAS = ("Y", "N", "?")
_RX_REF = re.compile(r"^[\w .()\-–]{3,160}$")
_RX_CRIT = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
MAX_POR_VEZ = 40


def clean_event(ev: dict, base: dict) -> dict:
    ref = str(ev.get("ref") or "").strip()
    if not _RX_REF.match(ref):
        raise ValueError("Análise inválida.")
    crit = str(ev.get("criterio") or "").strip()
    if not _RX_CRIT.match(crit):
        raise ValueError("Critério inválido.")
    r = str(ev.get("resposta") or "").upper().strip()
    if r and r not in RESPOSTAS:
        raise ValueError("Use Y, N ou ?.")
    nota = " ".join(str(ev.get("nota") or "").split())[:300]
    return {**base, "ref": ref, "criterio": crit, "resposta": r, "nota": nota}


def mapa() -> dict:
    """{análise: {critério: {"resposta", "por", "em", "nota"}}}: o ajuste mais recente de cada critério, da equipe toda.
    Resposta vazia = desfeito (fica no mapa para a sobreposição saber que deve voltar à resposta da IA)."""
    from . import pipeline
    out: dict = {}
    for e in pipeline.all_events():                    # já vem em ordem de data: o último vale
        if e.get("type") == "an_ajuste" and e.get("ref") and e.get("criterio"):
            out.setdefault(e["ref"], {})[e["criterio"]] = {
                "resposta": e.get("resposta") or "", "por": e.get("by") or "", "em": e.get("t") or "", "nota": e.get("nota") or ""}
    return out


def _d(v) -> dict:
    return v if isinstance(v, dict) else {}


def resposta_ia(d: dict) -> str:
    """A marcação que a IA (ou o app, nos limites próprios) deu, mesmo depois de um ajuste."""
    v = str(d.get("answer_ia") or d.get("answer") or "?").upper().strip()
    return v if v in RESPOSTAS else "?"


def aplicar(a: dict, ajustes: dict | None) -> bool:
    """Põe na análise os ajustes da equipe ({critério: {resposta, por, em, nota}}). Devolve True se algo mudou."""
    if not ajustes:
        return False
    from . import scoring
    sc = _d(a.get("scorecard"))
    meta = a.setdefault("_meta", {})
    antes = json.dumps([meta.get("ajustes"), {k: _d(v).get("answer") for k, v in sc.items()}], sort_keys=True)
    reg = dict(_d(meta.get("ajustes")))
    for crit, aj in ajustes.items():
        d = sc.get(crit)
        if not isinstance(d, dict):
            continue                                   # critério que esta análise não tem (ex.: limite criado depois)
        ia = resposta_ia(d)
        para = str(_d(aj).get("resposta") or "").upper().strip()
        if para in RESPOSTAS and para != ia:
            d["answer_ia"] = ia
            d["answer"] = para
            reg[crit] = {"de": ia, "para": para, "por": aj.get("por") or "", "em": aj.get("em") or "", "nota": aj.get("nota") or ""}
        else:                                          # desfeito, ou a pessoa voltou à resposta da IA
            if "answer_ia" in d:
                d["answer"] = d.pop("answer_ia")
            reg.pop(crit, None)
    if reg:
        meta["ajustes"] = reg
    else:
        meta.pop("ajustes", None)
    if reg or "pass_flags_ia" in meta:
        scoring.recontar(a)
    depois = json.dumps([meta.get("ajustes"), {k: _d(v).get("answer") for k, v in sc.items()}], sort_keys=True)
    return antes != depois


def sobrepor(a: dict, ref: str) -> dict:
    """A análise com o que a equipe registrou (ajustes e decisão), para gerar o PDF ou mostrar na tela."""
    from . import decisao
    try:
        aplicar(a, mapa().get(ref))
    except Exception:  # noqa: BLE001 — sem a pasta da equipe ou evento estranho: fica o que está no arquivo
        pass
    try:
        d = decisao.mapa().get(ref)
    except Exception:  # noqa: BLE001
        d = None
    if d is not None:
        meta = a.setdefault("_meta", {})
        a["verdict"] = d["decisao"]
        if d["decisao"]:
            meta["decisao"] = {"decisao": d["decisao"], "por": d["por"], "em": d["em"], "nota": d["nota"]}
        else:
            meta.pop("decisao", None)
    return a


def _achar(ref: str) -> Path | None:
    for d in config.output_dirs():
        p = d / f"{ref}.json"
        if p.is_file():
            return p
    return None


def _carregar(ref: str) -> tuple[str, Path, dict]:
    ref = Path(str(ref or "")).stem
    jp = _achar(ref)
    if jp is None:
        raise ValueError("Análise não encontrada neste computador nem na pasta da equipe.")
    a = json.loads(jp.read_text(encoding="utf-8"))
    if _d(a.get("_meta")).get("kind", "scorecard") != "scorecard":
        raise ValueError("A revisão do Scorecard vale só para a Análise (Scorecard + PIM).")
    return ref, jp, a


def _criterios_validos(a: dict) -> set:
    from .pptx_filler import _tese_of
    from .template_map import CRITERIA_KEYS
    return set(CRITERIA_KEYS) | {c["id"] for c in (_tese_of(a).get("custom_limits") or [])}


def ajustar(ref: str, itens: list, regerar_pdf: bool = True) -> dict:
    """Registra os ajustes (eventos para a equipe), grava no JSON da análise e refaz o PDF em segundo plano.
    itens: [{"criterio", "resposta" (Y, N, ? ou "" = voltar à resposta da IA), "nota"}]."""
    from . import pipeline
    ref, jp, a = _carregar(ref)
    validos = _criterios_validos(a)
    sc = _d(a.get("scorecard"))
    evs = []
    for it in (itens or [])[:MAX_POR_VEZ]:
        it = _d(it)
        crit = str(it.get("criterio") or "").strip()
        if crit not in validos or not isinstance(sc.get(crit), dict):
            raise ValueError("Critério desconhecido nesta análise.")
        r = str(it.get("resposta") or "").upper().strip()
        if r and r not in RESPOSTAS:
            raise ValueError("Use Y, N ou ?.")
        if r == resposta_ia(sc[crit]):
            r = ""                                     # igual à IA: não é ajuste
        evs.append({"type": "an_ajuste", "ref": ref, "criterio": crit, "resposta": r, "nota": it.get("nota") or ""})
    if not evs:
        raise ValueError("Nenhuma mudança para salvar.")
    pipeline.add_events(evs)
    sobrepor(a, ref)
    config.ensure_dirs()
    local = config.OUTPUTS_DIR / jp.name                # a cópia deste computador (a do colega fica como está)
    local.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    if regerar_pdf:
        threading.Thread(target=_regerar, args=(local,), daemon=True, name="ajustes-pdf").start()
    meta = _d(a.get("_meta"))
    return {"ref": ref, "ajustes": meta.get("ajustes") or {}, "deal_breakers": meta.get("pass_flags_hit") or []}


def _regerar(jp: Path) -> None:
    try:
        from . import deck_pdf
        deck_pdf.gerar_de_json(jp)
    except Exception as e:  # noqa: BLE001 — o PDF aberto no leitor, por exemplo: o ajuste já está gravado
        try:
            with (config.OUTPUTS_DIR / "_last_run.log").open("a", encoding="utf-8") as fh:
                fh.write(f"\n[ajustes] PDF não refeito para {jp.name}: {e}\n")
        except Exception:  # noqa: BLE001
            pass


def estado(ref: str) -> dict:
    """O que a janela de revisão mostra: cada critério com a resposta da IA, a atual, a justificativa e a regra."""
    from . import deck_pdf, evidencias, tese
    from .pptx_filler import _tese_of
    from .template_map import CRITERIA_RUBRIC
    ref, _jp, a = _carregar(ref)
    sobrepor(a, ref)
    meta = _d(a.get("_meta"))
    sc = _d(a.get("scorecard"))
    t = _tese_of(a)
    rot = deck_pdf._rotulos(a)
    rub = tese.rubric(CRITERIA_RUBRIC, t)
    ev = _d(meta.get("evidencias"))
    reg = _d(meta.get("ajustes"))
    itens = []

    def item(grupo, k, rotulo, regra, d, extra=None):
        cert = str(d.get("certeza") or "").lower().strip().replace("é", "e")
        dado = _d(ev.get(k)).get("texto") or ""
        aviso = evidencias.confere(k, resposta_ia(d), ev[k]) if dado else ""
        itens.append({"criterio": k, "grupo": grupo, "rotulo": rotulo, "regra": regra,
                      "resposta": str(d.get("answer") or "?").upper().strip(), "ia": resposta_ia(d),
                      "certeza": cert if cert in deck_pdf.CERTEZA else "",
                      "justificativa": deck_pdf._t(d.get("justification")), "falta": deck_pdf._t(d.get("falta")),
                      "mudaria": deck_pdf._t(d.get("mudaria")), "dado": dado, "confira": aviso or "",
                      "ajuste": reg.get(k), **(extra or {})})

    for grupo, lista in deck_pdf.COLUNAS:
        for k, r in lista:
            item(grupo, k, rot(r), deck_pdf._regra_limpa(tese.regua_ou_regra(k, rub, t)), _d(sc.get(k)),
                 {"regua_fundo": bool((t.get("reguas") or {}).get(k))})
    for c in t.get("custom_limits") or []:
        d = sc.get(c["id"])
        if isinstance(d, dict):
            v = tese.valor_medido(d.get("valor"), c)
            item("Fund Criteria", c["id"], tese.rotulo_proprio(c), f"Limite do fundo: {tese.rotulo_proprio(c)}.", d,
                 {"valor": tese.fmt_medido(c, v)})
    dec = _d(meta.get("decisao"))
    on = tese.active_flags(t)
    return {"ref": ref, "empresa": a.get("company_name") or "", "projeto": meta.get("project") or "",
            "decisao": ({"decisao": dec.get("decisao"), "por": dec.get("por") or "", "em": dec.get("em") or "",
                         "nota": dec.get("nota") or "", "auto": False} if dec.get("decisao") else
                        ({"decisao": str(a.get("verdict") or "").upper(), "auto": True} if a.get("verdict") else None)),
            "deal_breakers": [tese.flag_label(k, t) for k in (meta.get("pass_flags_hit") or [])],
            "n_deal_breakers": len(on), "alerta": t["flags_to_pass"], "itens": itens}
