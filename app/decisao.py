"""Decisão humana sobre cada análise: PASS (descartar) ou FURTHER EXPLORE (seguir), com quem decidiu e quando.

Desde dez/2026 o app não decide o veredito (app/scoring.py só confere os deal-breakers da tese). A decisão vira um
evento do pipeline (`an_decisao`, ref = nome do arquivo da análise, sem extensão): vai para a equipe pela pasta ou
pela nuvem, como as mudanças de etapa, e vale a mais recente. Decisão vazia = voltar a "pendente".

Ao decidir, o JSON da análise neste computador ganha `verdict` e `_meta.decisao`, e o PDF é gerado de novo (sem IA)
com a decisão na seção III. Análises antigas (até a 1.9.35) têm o veredito automático no JSON: a tela mostra
"automático" até alguém decidir.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from . import config

DECISOES = ("PASS", "FURTHER EXPLORE")
_RX_REF = re.compile(r"^[\w .()\-–]{3,160}$")


def clean_event(ev: dict, base: dict) -> dict:
    ref = str(ev.get("ref") or "").strip()
    if not _RX_REF.match(ref):
        raise ValueError("Análise inválida.")
    d = str(ev.get("decisao") or "").upper().strip()
    if d and d not in DECISOES:
        raise ValueError("Escolha PASS ou FURTHER EXPLORE.")
    nota = " ".join(str(ev.get("nota") or "").split())[:300]
    return {**base, "ref": ref, "decisao": d, "nota": nota}


def mapa() -> dict:
    """{nome da análise: {"decisao", "por", "em", "nota"}}: a decisão mais recente de cada uma (de toda a equipe)."""
    from . import pipeline
    out = {}
    for e in pipeline.all_events():                    # já vem em ordem de data: a última vale
        if e.get("type") == "an_decisao" and e.get("ref"):
            out[e["ref"]] = {"decisao": e.get("decisao") or "", "por": e.get("by") or "", "em": e.get("t") or "",
                             "nota": e.get("nota") or ""}
    return out


def sobrepor(item: dict, ref: str, decisoes: dict, veredito_do_arquivo: str = "") -> dict:
    """Põe no item da tela a decisão humana (ou marca o veredito antigo como automático)."""
    d = decisoes.get(ref)
    if d is not None:
        item["verdict"] = d["decisao"]
        item["decisao"] = {**d, "auto": False}
    elif veredito_do_arquivo:
        item["verdict"] = veredito_do_arquivo
        item["decisao"] = {"decisao": veredito_do_arquivo, "auto": True}
    else:
        item["verdict"] = ""
        item["decisao"] = None
    return item


def _achar(ref: str) -> Path | None:
    for d in config.output_dirs():
        p = d / f"{ref}.json"
        if p.is_file():
            return p
    return None


def _regerar(jp: Path) -> None:
    try:
        from . import deck_pdf
        deck_pdf.gerar_de_json(jp)
    except Exception as e:  # noqa: BLE001 — o PDF aberto no leitor, por exemplo: a decisão já está gravada
        try:
            with (config.OUTPUTS_DIR / "_last_run.log").open("a", encoding="utf-8") as fh:
                fh.write(f"\n[decisão] PDF não refeito para {jp.name}: {e}\n")
        except Exception:  # noqa: BLE001
            pass


def decidir(ref: str, decisao: str, nota: str = "", regerar_pdf: bool = True) -> dict:
    """Registra a decisão (evento para a equipe), grava no JSON da análise e refaz o PDF em segundo plano."""
    from . import pipeline
    ref = Path(str(ref or "")).stem
    jp = _achar(ref)
    if jp is None:
        raise ValueError("Análise não encontrada neste computador nem na pasta da equipe.")
    a = json.loads(jp.read_text(encoding="utf-8"))
    if (a.get("_meta") or {}).get("kind", "scorecard") != "scorecard":
        raise ValueError("A decisão PASS / FURTHER EXPLORE vale só para a Análise (Scorecard + PIM).")
    ev = pipeline.add_event({"type": "an_decisao", "ref": ref, "decisao": decisao, "nota": nota})
    meta = a.setdefault("_meta", {})
    a["verdict"] = ev["decisao"]
    if ev["decisao"]:
        meta["decisao"] = {"decisao": ev["decisao"], "por": ev["by"], "em": ev["t"], "nota": ev["nota"]}
    else:
        meta.pop("decisao", None)
    config.ensure_dirs()
    local = config.OUTPUTS_DIR / jp.name                # a cópia deste computador (a do colega fica como está)
    local.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    if regerar_pdf:
        threading.Thread(target=_regerar, args=(local,), daemon=True, name="decisao-pdf").start()
    return {"ref": ref, "decisao": ev["decisao"], "por": ev["by"], "em": ev["t"], "nota": ev["nota"]}
