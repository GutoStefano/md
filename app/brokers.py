"""Brokers: banco de boutiques de M&A que mandam deals, com o histórico de contatos e o follow-up a cada 90 dias.

- A lista padrão (assets/brokers_base.json, gerada por scripts/gerar_brokers_base.py a partir da planilha da MergeDesk)
  vem com o app e vale para todos; cada cliente acrescenta as suas boutiques e contatos.
- O que o cliente registra (contatos, conversas, edições) vira evento "bk_*" no mesmo arquivo de eventos do pipeline:
  vai para a pasta da equipe e para a nuvem criptografada sem nada novo. Versões antigas ignoram esses eventos.
- Teasers e deals recebidos de cada boutique vêm do pipeline (origem "Broker / assessor" e o nome da boutique) e do que
  o cliente marca no contato. Nada aqui usa IA.
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import os
import re
import secrets
from pathlib import Path

from . import config, pipeline

# SFA_BROKERS_BASE: outra lista padrão (testes e demonstração); sem ela, a que vem com o app
BASE_PATH = Path(os.environ["SFA_BROKERS_BASE"]) if os.environ.get("SFA_BROKERS_BASE") else config.ASSETS_DIR / "brokers_base.json"
TYPES = pipeline.BK_TYPES
CANAIS = [("email", "E-mail"), ("whatsapp", "WhatsApp"), ("ligacao", "Ligação"), ("linkedin", "LinkedIn"),
          ("reuniao", "Reunião"), ("evento", "Evento")]
TIPOS_INT = [("contato", "Contato"), ("teaser", "Teaser recebido"), ("deal", "Deal recebido")]
TIPOS = [("boutique", "Boutique de M&A"), ("banco", "Banco de investimento"), ("assessor", "Assessor independente"),
         ("advocacia", "Escritório de advocacia"), ("consultoria", "Consultoria / contábil"), ("outro", "Outro")]
TIPO_SEM = "Broker / assessor"                                 # rótulo de quem não tem tipo informado
# tipo escrito à mão nas planilhas (ex.: "Broker", "Assessoria") -> o tipo do app
_TIPO_TXT = {"broker": "boutique", "brokers": "boutique", "boutique": "boutique", "m a": "boutique", "banco": "banco",
             "banco de investimento": "banco", "assessor": "assessor", "assessoria": "assessor", "advocacia": "advocacia",
             "escritorio de advocacia": "advocacia", "advogados": "advocacia", "juridico": "advocacia",
             "consultoria": "consultoria", "contabil": "consultoria", "auditoria": "consultoria"}
STATUS = [("ativa", "Ativa"), ("pausada", "Pausada")]          # pausada: fica na lista, sem lembrete de follow-up
PRAZOS = [30, 45, 60, 90, 120, 180]
PRAZO_PADRAO = 90
SEMANA = 7
FIELDS = {"nome", "site", "cidade", "uf", "foco", "ticket", "tipo", "linkedin", "email", "telefone", "notas",
          "owner", "status", "prazo"}
_UFS = {"AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ",
        "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}
_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")
_EMAIL = re.compile(r"[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']{2,}")
_base_cache: dict = {"mtime": None, "data": None}


# ------------------------------------------------------------------ lista padrão
def base() -> dict:
    """Lista padrão de boutiques (vem com o app): {"versao", "brokers", "alias", "removidas"}.
    alias: id antigo de um duplicado juntado -> id que ficou. removidas: as que saíram da lista (só voltam para quem
    já tinha registrado algo nelas, para o histórico não sumir)."""
    vazio = {"versao": "", "brokers": [], "alias": {}, "removidas": {}}
    try:
        mt = BASE_PATH.stat().st_mtime
    except OSError:
        return vazio
    if _base_cache["mtime"] != mt:
        try:
            d = json.loads(BASE_PATH.read_text(encoding="utf-8"))
            lst = [b for b in (d.get("brokers") or []) if isinstance(b, dict) and b.get("id") and b.get("nome")]
            alias = {x: b["id"] for b in lst for x in (b.get("ids_antigos") or []) if isinstance(x, str)}
            rem = {r["id"]: r for r in (d.get("removidas") or []) if isinstance(r, dict) and r.get("id") and r.get("nome")}
            _base_cache.update(mtime=mt, data={"versao": str(d.get("versao") or ""), "brokers": lst, "alias": alias, "removidas": rem})
        except Exception:
            _base_cache.update(mtime=mt, data=vazio)
    return _base_cache["data"]


def slug(s: str) -> str:
    t = pipeline.norm_name(s).replace("/", " ")
    return re.sub(r"\s+", "-", t).strip("-")[:56]


# ------------------------------------------------------------------ eventos
def prazo_padrao() -> int:
    try:
        v = int(config.load_config().get("broker_followup_dias") or PRAZO_PADRAO)
    except (TypeError, ValueError):
        v = PRAZO_PADRAO
    return v if 7 <= v <= 365 else PRAZO_PADRAO


def _txt(ev: dict, k: str, n: int) -> str:
    return " ".join(str(ev.get(k) or "").split())[:n]


def _dia(v, campo="Data") -> str:
    v = str(v or "")
    if not _DIA.fullmatch(v):
        raise ValueError(f"{campo} inválida.")
    try:
        d = _dt.date.fromisoformat(v)
    except ValueError:
        raise ValueError(f"{campo} inválida.")
    if d > _dt.date.today() + _dt.timedelta(days=1) or d.year < 2000:
        raise ValueError(f"{campo} inválida: use uma data até hoje.")
    return v


def _campo(field: str, value):
    """Valida o valor de um campo da boutique (o mesmo para criar e para editar)."""
    if field == "foco":
        itens = value if isinstance(value, list) else re.split(r"[;,|/]", str(value or ""))
        return [x for x in (" ".join(str(i).split())[:40] for i in itens) if x][:8]
    v = " ".join(str(value or "").split())
    if field == "uf":
        v = v.upper()[:2]
        if v and v not in _UFS:
            raise ValueError("UF inválida.")
        return v
    if field == "tipo":
        if v in dict(TIPOS) or v == "":
            return v
        return _TIPO_TXT.get(pipeline.norm_name(v), "outro")
    if field == "status":
        if v not in dict(STATUS):
            raise ValueError("Situação inválida.")
        return v
    if field == "prazo":
        if v == "":
            return ""
        try:
            n = int(v)
        except ValueError:
            raise ValueError("Prazo inválido.")
        if not 7 <= n <= 365:
            raise ValueError("O prazo do follow-up vai de 7 a 365 dias.")
        return str(n)
    if field == "email":
        v = v.lower()[:120]
        if v and not _EMAIL.fullmatch(v):
            raise ValueError("E-mail inválido.")
        return v
    if field in ("site", "linkedin"):
        v = v[:200]
        if v and not re.match(r"https?://", v, re.I):
            v = "https://" + v.lstrip("/")
        if v and not re.fullmatch(r"https?://[^\s<>\"']+\.[^\s<>\"']+", v, re.I):
            raise ValueError("Endereço inválido.")
        return v
    if field == "notas":
        return str(value or "").strip()[:4000]
    if field == "nome":
        if len(v) < 2:
            raise ValueError("Informe o nome da boutique.")
        return v[:120]
    return v[:120]


def clean_event(ev: dict, out: dict) -> dict:
    """Valida um evento bk_* (chamado por pipeline.clean_event, que já preencheu id, t, by, m, type)."""
    t = out["type"]
    bid = str(ev.get("bid") or "")
    if not _ID.fullmatch(bid):
        raise ValueError("Boutique inválida.")
    out["ref"] = "bk:" + bid
    out["bid"] = bid
    if t == "bk_add":
        out["nome"] = _campo("nome", ev.get("nome"))
        for f in ("site", "cidade", "uf", "foco", "ticket", "tipo", "linkedin", "email", "telefone", "notas"):
            if ev.get(f) not in (None, "", []):
                out[f] = _campo(f, ev.get(f))
    elif t == "bk_field":
        f = str(ev.get("field") or "")
        if f not in FIELDS:
            raise ValueError("Campo inválido.")
        out["field"], out["value"] = f, _campo(f, ev.get("value"))
    elif t == "bk_contact":
        cid = str(ev.get("cid") or "") or secrets.token_hex(6)
        if not re.fullmatch(r"[a-z0-9]{6,24}", cid):
            raise ValueError("Contato inválido.")
        out["cid"] = cid
        out["nome"] = _txt(ev, "nome", 100)
        if not out["nome"]:
            raise ValueError("Informe o nome do contato.")
        for f, n in (("cargo", 80), ("telefone", 40)):
            if ev.get(f):
                out[f] = _txt(ev, f, n)
        for f in ("email", "linkedin"):
            if ev.get(f):
                out[f] = _campo(f, ev.get(f))
    elif t == "bk_contact_del":
        out["cid"] = _txt(ev, "cid", 24)
    elif t == "bk_int":
        out["iid"] = secrets.token_hex(6)
        out["dia"] = _dia(ev.get("dia") or _dt.date.today().isoformat())
        canal = str(ev.get("canal") or "email")
        if canal not in dict(CANAIS):
            raise ValueError("Canal inválido.")
        out["canal"] = canal
        d = str(ev.get("dir") or "out")
        if d not in ("out", "in"):
            raise ValueError("Direção inválida.")
        out["dir"] = d
        tipo = str(ev.get("tipo") or "contato")
        if tipo not in dict(TIPOS_INT):
            raise ValueError("Tipo inválido.")
        out["tipo"] = tipo
        if ev.get("resumo"):
            out["resumo"] = str(ev.get("resumo") or "").strip()[:1500]
        if ev.get("cid"):
            out["cid"] = _txt(ev, "cid", 24)
        if ev.get("empresa"):
            out["empresa"] = _txt(ev, "empresa", 120)
        if ev.get("deal_ref") and pipeline._valid_ref(str(ev.get("deal_ref"))):
            out["deal_ref"] = str(ev["deal_ref"])
    elif t == "bk_int_del":
        out["iid"] = _txt(ev, "iid", 24)
    elif t == "bk_reply":
        out["iid"] = _txt(ev, "iid", 24)
        out["dia"] = _dia(ev.get("dia") or _dt.date.today().isoformat())
    elif t in ("bk_hide", "bk_del"):                       # ocultar (fica em "Ver ocultas") e excluir (some da lista)
        out["on"] = bool(ev.get("on", True))
    return out


def _events() -> list[dict]:
    return [e for e in pipeline.all_events() if str(e.get("type", "")).startswith("bk_")]


# ------------------------------------------------------------------ montagem
def _novo(b: dict, origem: str) -> dict:
    return {"id": b["id"], "origem": origem, "nome": b.get("nome", ""), "site": b.get("site", ""), "cidade": b.get("cidade", ""),
            "uf": b.get("uf", ""), "foco": list(b.get("foco") or []), "ticket": b.get("ticket", ""), "tipo": b.get("tipo") or "",
            "linkedin": b.get("linkedin", ""), "email": b.get("email", ""), "telefone": b.get("telefone", ""), "notas": b.get("notas", ""),
            "owner": "", "status": "ativa", "prazo": "",
            "contatos": {c["cid"]: dict(c) for c in (b.get("contatos") or []) if isinstance(c, dict) and c.get("cid") and c.get("nome")},
            "ints": {}, "oculta": False, "excluida": False, "editado": False, "criado": b.get("criado", ""), "aliases": list(b.get("aliases") or [])}


def _deals_por_broker() -> dict[str, list[dict]]:
    """Deals do pipeline que vieram de cada broker (pelo nome normalizado da boutique no campo "broker")."""
    out: dict[str, list[dict]] = {}
    try:
        deals = pipeline.build()
    except Exception:
        return out
    for d in deals:
        if d.get("lado") == "venda" or not d.get("broker"):
            continue
        k = pipeline.norm_name(d["broker"])
        if k:
            out.setdefault(k, []).append(d)
    return out


def build(today: _dt.date | None = None, com_deals: bool = True, incluir_excluidas: bool = False) -> list[dict]:
    """Todas as boutiques (lista padrão + as do cliente), com contatos, histórico, follow-up e o fluxo de deals.
    As excluídas pelo usuário ficam de fora (incluir_excluidas: para achar uma pelo nome e trazê-la de volta)."""
    today = today or _dt.date.today()
    padrao = prazo_padrao()
    bks: dict[str, dict] = {}
    bs = base()
    for b in bs["brokers"]:
        bks[b["id"]] = _novo(b, "padrao")
    for e in _events():
        bid, t = e.get("bid"), e["type"]
        bid = bs["alias"].get(bid, bid)                      # duplicado juntado na lista padrão: vai para a que ficou
        if bid not in bks and bid in bs["removidas"]:        # saiu da lista, mas esta equipe já tinha registrado algo nela
            bks[bid] = _novo(bs["removidas"][bid], "padrao")
        if t == "bk_add":
            if bid in bks:                                   # dois PCs criaram a mesma: junta
                continue
            bks[bid] = _novo({**e, "id": bid, "criado": e.get("t", "")}, "propria")
            continue
        b = bks.get(bid)
        if not b:
            continue
        if t == "bk_field":
            b[e["field"]] = e["value"]
            b["editado"] = True
        elif t == "bk_contact":
            b["contatos"][e["cid"]] = {k: e[k] for k in ("cid", "nome", "cargo", "email", "telefone", "linkedin") if e.get(k)}
        elif t == "bk_contact_del":
            b["contatos"].pop(e.get("cid"), None)
        elif t == "bk_int":
            b["ints"][e["iid"]] = {k: e.get(k) for k in ("iid", "dia", "canal", "dir", "tipo", "resumo", "cid", "empresa", "deal_ref")
                                   if e.get(k)} | {"by": e.get("by", ""), "t": e.get("t", "")}
        elif t == "bk_int_del":
            b["ints"].pop(e.get("iid"), None)
        elif t == "bk_reply":
            i = b["ints"].get(e.get("iid"))
            if i:
                i["respondida"] = e.get("dia")
        elif t == "bk_hide":
            b["oculta"] = bool(e.get("on"))
        elif t == "bk_del":
            b["excluida"] = bool(e.get("on"))
    por_nome = _deals_por_broker() if com_deals else {}
    out = []
    for b in bks.values():
        if b["excluida"] and not incluir_excluidas:
            continue
        out.append(_resumo(b, today, padrao, por_nome))
    ordem = {"vencido": 0, "semana": 1, "aguardando": 2, "em_dia": 3, "pausada": 4, "nunca": 5}
    out.sort(key=lambda x: (ordem[x["fila"]], x["proximo"] or "9999", x["nome"].lower()))
    return out


def _resumo(b: dict, today: _dt.date, padrao: int, por_nome: dict) -> dict:
    ints = sorted(b["ints"].values(), key=lambda i: (i.get("dia", ""), i.get("t", "")), reverse=True)
    # quem respondeu: um "recebi" responde os "enviei" anteriores; e o que foi marcado como respondido
    ultimo_in = max((i["dia"] for i in ints if i.get("dir") == "in"), default="")
    for i in ints:
        if i.get("dir") == "out" and not i.get("respondida") and ultimo_in and ultimo_in >= i["dia"]:
            i["respondida"] = ultimo_in
    datas = [i["dia"] for i in ints] + [i["respondida"] for i in ints if i.get("respondida")]
    ultima = max(datas, default="")
    prazo = int(b["prazo"]) if str(b.get("prazo") or "").isdigit() else padrao
    proximo = (_dt.date.fromisoformat(ultima) + _dt.timedelta(days=prazo)).isoformat() if ultima else ""
    pend = [i for i in ints if i.get("dir") == "out" and not i.get("respondida")]
    aguardando = (today - _dt.date.fromisoformat(pend[-1]["dia"])).days if pend else None   # desde o 1º sem resposta
    if b["status"] == "pausada":
        fila = "pausada"
    elif not ultima:
        fila = "nunca"
    elif proximo < today.isoformat():
        fila = "vencido"
    elif proximo <= (today + _dt.timedelta(days=SEMANA)).isoformat():
        fila = "semana"
    elif pend:
        fila = "aguardando"
    else:
        fila = "em_dia"
    # fluxo: deals do pipeline com este broker + teasers/deals marcados nos contatos (sem contar duas vezes o mesmo deal)
    nomes = {pipeline.norm_name(b["nome"])} | {pipeline.norm_name(x) for x in (b.get("aliases") or [])}
    deals, vistos = [], set()
    for k in nomes:
        for d in por_nome.get(k, []):
            if d["id"] not in vistos:
                vistos.add(d["id"])
                deals.append({"id": d["id"], "name": d["name"], "stage": d["stage"], "stage_label": d.get("stage_label", d["stage"]),
                              "avancou": any(d.get("reach", {}).get(s) for s in ("nda", "cim", "loi"))})
    ids_deals = {x["id"] for x in deals}                 # teaser marcado que virou deal do pipeline não conta duas vezes
    teasers = len(deals) + sum(1 for i in ints if i.get("tipo") in ("teaser", "deal") and i.get("deal_ref") not in ids_deals)
    contatos = sorted(b["contatos"].values(), key=lambda c: c.get("nome", "").lower())
    ult = ints[0] if ints else None
    return {
        "id": b["id"], "origem": b["origem"], "nome": b["nome"], "site": b["site"], "cidade": b["cidade"], "uf": b["uf"],
        "foco": b["foco"], "ticket": b["ticket"], "tipo": b["tipo"], "tipo_label": dict(TIPOS).get(b["tipo"], TIPO_SEM),
        "linkedin": b["linkedin"], "email": b["email"], "telefone": b["telefone"], "notas": b["notas"], "owner": b["owner"],
        "status": b["status"], "prazo": prazo, "prazo_proprio": bool(str(b.get("prazo") or "").isdigit()), "oculta": b["oculta"], "excluida": b["excluida"],
        "contatos": contatos, "historico": ints, "ultima": ultima, "proximo": proximo, "fila": fila,
        "dias_proximo": (_dt.date.fromisoformat(proximo) - today).days if proximo else None,
        "aguardando_dias": aguardando, "n_enviados": sum(1 for i in ints if i.get("dir") == "out"),
        "n_recebidos": sum(1 for i in ints if i.get("dir") == "in"),
        "ultimo": ({"dia": ult["dia"], "canal": ult.get("canal"), "canal_label": dict(CANAIS).get(ult.get("canal"), ""), "dir": ult.get("dir"),
                    "by": ult.get("by", "")} if ult else None),
        "deals": deals, "teasers": teasers, "n_deals": len(deals), "n_avancou": sum(1 for d in deals if d["avancou"]),
        "aliases": b.get("aliases") or [],
        "busca": pipeline.norm_name(" ".join([b["nome"], b["cidade"], b["uf"], b["notas"]] + (b.get("aliases") or []) +
                                             [c.get("nome", "") for c in contatos])),
    }


def board() -> dict:
    """Tudo o que a tela precisa: boutiques, fila e listas para os filtros."""
    bks = build()
    vis = [b for b in bks if not b["oculta"]]
    conta = {k: sum(1 for b in vis if b["fila"] == k) for k in ("vencido", "semana", "aguardando", "nunca", "em_dia", "pausada")}
    conta["aguardando_total"] = sum(1 for b in vis if b["aguardando_dias"] is not None and b["status"] != "pausada")
    conta["com_deals"] = sum(1 for b in vis if b["n_deals"] or b["teasers"])
    conta["ocultas"] = len(bks) - len(vis)
    ufs = sorted({b["uf"] for b in vis if b["uf"]})
    donos = sorted({b["owner"] for b in vis if b["owner"]}, key=str.lower)
    return {"brokers": bks, "conta": conta, "ufs": ufs, "donos": donos, "me": pipeline.who(),
            "prazo_padrao": prazo_padrao(), "prazos": PRAZOS, "canais": [{"id": k, "label": v} for k, v in CANAIS],
            "tipos": [{"id": k, "label": v} for k, v in TIPOS], "tipos_int": [{"id": k, "label": v} for k, v in TIPOS_INT],
            "base_versao": base()["versao"], "n_padrao": len(base()["brokers"]),
            "meta": meta_semana(bks), "metas": METAS, "aviso_windows": aviso_ligado()}


def fila_contagem() -> dict | None:
    """Para o painel inicial: quantas boutiques estão para recontatar (sem montar o fluxo de deals)."""
    if not _events():
        n = len(base()["brokers"])
        return {"novo": True, "n_padrao": n} if n else None
    bks = [b for b in build(com_deals=False) if not b["oculta"] and b["status"] != "pausada"]
    return {"novo": False, "vencido": sum(1 for b in bks if b["fila"] == "vencido"),
            "semana": sum(1 for b in bks if b["fila"] == "semana"),
            "aguardando": sum(1 for b in bks if b["aguardando_dias"] is not None), "meta": meta_semana(bks)}


# ------------------------------------------------------------------ meta da semana e aviso do Windows
METAS = [5, 10, 15, 20, 30, 50]
META_PADRAO = 10


def meta_alvo() -> int:
    try:
        v = int(config.load_config().get("broker_meta_semana") or META_PADRAO)
    except (TypeError, ValueError):
        v = META_PADRAO
    return v if 1 <= v <= 500 else META_PADRAO


def meta_semana(bks: list[dict] | None = None, today: _dt.date | None = None) -> dict:
    """Boutiques diferentes que a equipe contatou ("Enviei") nesta semana, de segunda a domingo, contra a meta."""
    today = today or _dt.date.today()
    ini = today - _dt.timedelta(days=today.weekday())
    fim = ini + _dt.timedelta(days=6)
    bks = build(today, com_deals=False) if bks is None else bks
    eu = pipeline.who()
    feitas, minhas = set(), set()
    for b in bks:
        for i in b["historico"]:
            if i.get("dir") == "out" and ini.isoformat() <= i.get("dia", "") <= fim.isoformat():
                feitas.add(b["id"])
                if i.get("by") == eu:
                    minhas.add(b["id"])
    alvo = meta_alvo()
    return {"alvo": alvo, "feitas": len(feitas), "minhas": len(minhas), "faltam": max(0, alvo - len(feitas)),
            "inicio": ini.isoformat(), "fim": fim.isoformat(), "dias_restantes": (fim - today).days}


def aviso_ligado() -> bool:
    return config.load_config().get("broker_aviso_windows", True) is not False


def aviso_hoje(today: _dt.date | None = None) -> str:
    """Texto do aviso do Windows ao abrir o app (no máximo um por dia, só para quem já usa os Brokers). "" = não avisar."""
    today = today or _dt.date.today()
    cfg = config.load_config()
    if not aviso_ligado() or cfg.get("broker_aviso_dia") == today.isoformat() or not _events():
        return ""
    bks = [b for b in build(today, com_deals=False) if not b["oculta"] and b["status"] != "pausada"]
    venc = sum(1 for b in bks if b["fila"] == "vencido")
    hoje_ = sum(1 for b in bks if b["fila"] == "semana" and b["dias_proximo"] == 0)
    m = meta_semana(bks, today)
    partes = []
    if venc + hoje_:
        n = venc + hoje_
        partes.append(f"{n} boutique{'s' if n > 1 else ''} para recontatar hoje")
    if m["faltam"]:
        partes.append(f"meta da semana: {m['feitas']} de {m['alvo']} contatadas")
    if not partes:
        return ""
    config.save_config({"broker_aviso_dia": today.isoformat()})
    txt = " · ".join(partes)
    return txt[:1].upper() + txt[1:] + "."


def nomes() -> list[str]:
    """Só os nomes (lista padrão + cadastradas, sem as ocultas e com o nome editado), sem montar o fluxo de deals."""
    nome = {b["id"]: b["nome"] for b in base()["brokers"]}
    oculta: set[str] = set()
    excluida: set[str] = set()
    for e in _events():
        bid = e.get("bid")
        if e["type"] == "bk_add":
            nome.setdefault(bid, e.get("nome", ""))
        elif e["type"] == "bk_field" and e.get("field") == "nome" and bid in nome:
            nome[bid] = e.get("value") or nome[bid]
        elif e["type"] == "bk_hide":
            (oculta.add if e.get("on") else oculta.discard)(bid)
        elif e["type"] == "bk_del":
            (excluida.add if e.get("on") else excluida.discard)(bid)
    return sorted({n for b, n in nome.items() if n and b not in oculta and b not in excluida}, key=str.lower)


def find(bid: str) -> dict | None:
    return next((b for b in build() if b["id"] == bid), None)


def add_event(ev: dict) -> dict:
    """Grava um evento de broker e devolve a boutique atualizada."""
    e = pipeline.add_event(ev)
    if e["type"] == "bk_del" and e.get("on"):                 # excluída: a tela tira da lista
        return {"id": e["bid"], "excluida": True}
    return find(e["bid"]) or {}


def new_broker(dados: dict) -> dict:
    nome = _campo("nome", dados.get("nome"))
    alvo = pipeline.norm_name(nome)
    existe = next((b for b in build(incluir_excluidas=True)
                   if alvo in {pipeline.norm_name(n) for n in [b["nome"], *b["aliases"]]}), None)
    if existe:                                               # já está na lista (padrão ou de alguém da equipe)
        if existe["excluida"]:                               # tinha sido excluída: volta, com o histórico
            pipeline.add_event({"type": "bk_del", "bid": existe["id"], "on": False})
        if existe["oculta"]:
            pipeline.add_event({"type": "bk_hide", "bid": existe["id"], "on": False})
        return find(existe["id"]) or existe
    bid = (slug(nome) or "boutique")[:40] + "-" + secrets.token_hex(3)
    pipeline.add_event({**{k: v for k, v in dados.items() if k in FIELDS}, "type": "bk_add", "bid": bid, "nome": nome})
    return find(bid) or {}


def registrar(bid: str, dados: dict, criar_deal: bool = False) -> dict:
    """Registra um contato. Se foi um teaser/deal recebido e o cliente pediu, cria o deal no pipeline (etapa Teaser)."""
    b = find(bid)
    if not b:
        raise ValueError("Boutique não encontrada.")
    ev = {k: dados.get(k) for k in ("dia", "canal", "dir", "tipo", "resumo", "cid", "empresa")}
    if criar_deal and ev.get("tipo") in ("teaser", "deal"):
        empresa = " ".join(str(ev.get("empresa") or "").split())[:120]
        if not empresa:
            raise ValueError("Informe o nome da empresa do teaser para criar o deal.")
        d = pipeline.new_deal(empresa, "", "teaser", {"lado": "compra"})
        sets = [("origem", "broker"), ("broker", b["nome"])]
        evs = [{"type": "field", "ref": d["id"], "field": f, "value": v} for f, v in sets if not d.get(f)]
        if evs:                                              # a empresa já estava no pipeline com outro broker: fica o dela
            pipeline.add_events(evs)
        ev["deal_ref"] = d["id"]
    pipeline.add_event({**ev, "type": "bk_int", "bid": bid})
    return find(bid) or {}


# ------------------------------------------------------------------ importar planilha (do cliente ou da MergeDesk)
_CAB = {
    "nome": ["nome", "boutique", "empresa", "broker", "razao social", "nome da boutique", "nome da casa", "nome fantasia", "assessor",
             "firma", "company", "name", "account name", "account", "lista brokers"],
    "site": ["site", "website", "url", "pagina", "web"],
    "cidade": ["cidade", "municipio", "city"],
    "uf": ["uf", "estado", "state"],
    "foco": ["foco", "setores", "setor", "segmento", "segmentos", "especialidade", "atuacao", "area de atuacao", "focus", "sector"],
    "ticket": ["ticket", "porte", "tamanho", "faixa", "tamanho do deal", "valor", "deal size"],
    "tipo": ["tipo", "categoria", "type"],
    "linkedin": ["linkedin", "linkedin da empresa"],
    "email": ["email", "e mail", "email geral", "contato email", "email de contato"],
    "telefone": ["telefone", "fone", "tel", "celular", "whatsapp", "phone"],
    "notas": ["notas", "observacoes", "observacao", "obs", "comentarios", "notes", "descricao"],
    "contato": ["contato", "pessoa", "nome do contato", "responsavel", "socio", "contact"],
    "cargo": ["cargo", "funcao", "title", "posicao"],
}


def _chave_cab(h: str) -> str:
    n = pipeline.norm_name(h).replace("/", " ")
    for campo, nomes in _CAB.items():
        if n in nomes:
            return campo
    for campo, nomes in _CAB.items():
        if any(n.startswith(x) for x in nomes if len(x) > 3):
            return campo
    return ""


def ler_planilha(conteudo: bytes, nome_arquivo: str = "") -> list[dict]:
    """Lê CSV (ou XLSX) com cabeçalhos livres e devolve uma linha por boutique. Junta linhas repetidas da mesma boutique."""
    linhas: list[list[str]] = []
    if nome_arquivo.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
        for row in wb.worksheets[0].iter_rows(values_only=True):
            linhas.append(["" if v is None else str(v) for v in row])
    else:
        txt = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                txt = conteudo.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        txt = txt or ""
        primeira = next((l for l in txt.splitlines() if l.strip()), "")
        if not any(d in primeira for d in ",;\t|"):
            # uma coluna só (ex.: "Name" e um nome por linha): cada linha é um nome, mesmo com vírgula no meio
            linhas = [[l.strip().strip('"')] for l in txt.splitlines()]
        else:
            try:
                delim = csv.Sniffer().sniff(txt[:4000], delimiters=",;\t|").delimiter
            except csv.Error:
                delim = ";" if primeira.count(";") >= primeira.count(",") else ","
            linhas = [r for r in csv.reader(io.StringIO(txt), delimiter=delim)]
    linhas = [r for r in linhas if any(str(c).strip() for c in r)]
    if not linhas:
        return []
    cab = [_chave_cab(h) for h in linhas[0]]
    if "nome" not in cab:
        raise ValueError("Não achei a coluna com o nome da boutique (ex.: \"Nome\", \"Boutique\" ou \"Empresa\").")
    por_nome: dict[str, dict] = {}
    for r in linhas[1:]:
        d: dict = {}
        for i, campo in enumerate(cab):
            if campo and i < len(r) and str(r[i]).strip():
                d.setdefault(campo, str(r[i]).strip())
        nome = " ".join(str(d.get("nome") or "").split())
        if len(nome) < 2:
            continue
        k = pipeline.norm_name(nome)
        b = por_nome.setdefault(k, {"nome": nome[:120], "contatos": []})
        for campo in ("site", "cidade", "uf", "ticket", "tipo", "linkedin", "email", "telefone", "notas"):   # setor não entra (12/11)
            if d.get(campo) and not b.get(campo):
                try:
                    b[campo] = _campo(campo, d[campo])
                except ValueError:
                    pass
        if d.get("contato"):
            c = {"nome": " ".join(d["contato"].split())[:100]}
            if d.get("cargo"):
                c["cargo"] = " ".join(d["cargo"].split())[:80]
            b["contatos"].append(c)
    return list(por_nome.values())


def importar(conteudo: bytes, nome_arquivo: str = "") -> dict:
    """Importa a planilha do cliente: boutiques novas entram; as que já existem (mesmo nome) ficam como estão."""
    linhas = ler_planilha(conteudo, nome_arquivo)
    if not linhas:
        raise ValueError("A planilha está vazia.")
    if len(linhas) > 3000:
        raise ValueError("A planilha tem mais de 3.000 boutiques. Divida em partes menores.")
    existentes = {pipeline.norm_name(n): b for b in build(incluir_excluidas=True) for n in [b["nome"], *b["aliases"]]}
    evs, novas, repetidas = [], 0, 0
    for l in linhas:
        k = pipeline.norm_name(l["nome"])
        if k in existentes:
            b = existentes[k]
            if b.get("excluida"):                            # excluída antes: a planilha traz de volta, com o histórico
                evs.append({"type": "bk_del", "bid": b["id"], "on": False})
                b["excluida"] = False
                novas += 1
            else:
                repetidas += 1
            continue
        bid = (slug(l["nome"]) or "boutique")[:40] + "-" + secrets.token_hex(3)
        evs.append({**{f: l[f] for f in FIELDS if f in l}, "type": "bk_add", "bid": bid, "nome": l["nome"]})
        for c in l.get("contatos") or []:
            evs.append({"type": "bk_contact", "bid": bid, **c})
        existentes[k] = {"id": bid}
        novas += 1
    if evs:
        pipeline.add_events(evs)
    return {"novas": novas, "repetidas": repetidas, "total": len(linhas)}
