"""Lista de trabalho da Prospecção: as empresas que a pessoa escolheu nas aprovadas, com status, responsável, notas,
prazo de retorno e o histórico de contatos.

Reaproveita o que já funciona no Brokers:
- o que se registra vira evento "pr_*" no mesmo arquivo de eventos do pipeline: vai para a pasta e para a nuvem da
  equipe sem nada novo (versões antigas ignoram esses eventos);
- fila de recontato (vencido, próximos 7 dias, aguardando resposta, a contatar), meta da semana e aviso do Windows.
Nada aqui usa IA.

Status: a contatar → contatada → respondeu → reunião; "agora não" volta para a fila em 6 meses; descartada sai da fila.
Registrar um contato enviado muda "a contatar" para "contatada"; registrar uma resposta muda para "respondeu".
"""
from __future__ import annotations

import datetime as _dt
import re
import secrets

from . import config, pipeline

TYPES = {"pr_add", "pr_status", "pr_field", "pr_int", "pr_int_del", "pr_hide"}
STATUS = [("a_contatar", "A contatar"), ("contatada", "Contatada"), ("respondeu", "Respondeu"), ("reuniao", "Reunião"),
          ("agora_nao", "Agora não, voltar em 6 meses"), ("descartada", "Descartada")]
CANAIS = [("email", "E-mail"), ("ligacao", "Ligação"), ("whatsapp", "WhatsApp"), ("linkedin", "LinkedIn"), ("carta", "Carta"),
          ("visita", "Visita"), ("reuniao", "Reunião")]
PRAZO_SEM_RESPOSTA = 7          # contatada e sem resposta: retomar em 7 dias
PRAZO_RESPONDEU = 7
PRAZO_REUNIAO = 14
VOLTAR_DIAS = 180               # "agora não": volta em 6 meses
SEMANA = 7
METAS = [10, 20, 30, 50, 80, 100]
META_PADRAO = 20
FIELDS = {"owner", "notas", "retorno", "contato", "cargo", "telefone", "email", "site"}
_PID = re.compile(r"\d{14}")
_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")
_EMAIL = re.compile(r"[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']{2,}")
# o que vem da Prospecção junto com a empresa (só dados da empresa e do cadastro na Receita)
SNAP = (("nome", 120), ("razao", 160), ("uf", 2), ("cidade", 60), ("setor", 160), ("cnae", 7), ("telefone", 40), ("email", 120),
        ("site", 200), ("email_obs", 80), ("tel_obs", 80), ("sucessao", 160), ("controle", 200), ("motivos", 600),
        ("rx_txt", 60), ("rx_conf", 10), ("rx_como", 600), ("li_url", 200), ("li_size", 12), ("socios", 300), ("socio_pj", 2))


def _txt(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def _dia(v, campo="Data", futuro=False) -> str:
    v = str(v or "")
    if not _DIA.fullmatch(v):
        raise ValueError(f"{campo} inválida.")
    try:
        d = _dt.date.fromisoformat(v)
    except ValueError:
        raise ValueError(f"{campo} inválida.")
    if d.year < 2000 or d.year > 2100 or (not futuro and d > _dt.date.today() + _dt.timedelta(days=1)):
        raise ValueError(f"{campo} inválida." + ("" if futuro else " Use uma data até hoje."))
    return v


def _campo(field: str, value):
    if field == "notas":
        return str(value or "").strip()[:4000]
    v = _txt(value, 200)
    if field == "retorno":
        return _dia(v, "Data de retorno", futuro=True) if v else ""
    if field == "email":
        v = v.lower()[:120]
        if v and not _EMAIL.fullmatch(v):
            raise ValueError("E-mail inválido.")
        return v
    if field == "site":
        if v and not re.match(r"https?://", v, re.I):
            v = "https://" + v.lstrip("/")
        if v and not re.fullmatch(r"https?://[^\s<>\"']+\.[^\s<>\"']+", v, re.I):
            raise ValueError("Endereço inválido.")
        return v
    if field == "telefone":
        return v[:40]
    return v[:80]


def clean_event(ev: dict, out: dict) -> dict:
    """Valida um evento pr_* (chamado por pipeline.clean_event, que já preencheu id, t, by, m, type)."""
    t = out["type"]
    pid = re.sub(r"\D", "", str(ev.get("pid") or ""))
    if not _PID.fullmatch(pid):
        raise ValueError("Empresa inválida.")
    out["pid"] = pid
    out["ref"] = "pr:" + pid
    if t == "pr_add":
        for k, n in SNAP:
            if ev.get(k) not in (None, ""):
                out[k] = _txt(ev.get(k), n)
        if not out.get("nome") and not out.get("razao"):
            raise ValueError("Informe o nome da empresa.")
        try:
            out["nota"] = max(0, min(100, int(ev.get("nota") or 0)))
        except (TypeError, ValueError):
            out["nota"] = 0
        if ev.get("owner"):
            out["owner"] = _txt(ev.get("owner"), 80)
    elif t == "pr_status":
        st = str(ev.get("status") or "")
        if st not in dict(STATUS):
            raise ValueError("Status inválido.")
        out["status"] = st
        out["dia"] = _dia(ev.get("dia") or _dt.date.today().isoformat())
    elif t == "pr_field":
        f = str(ev.get("field") or "")
        if f not in FIELDS:
            raise ValueError("Campo inválido.")
        out["field"], out["value"] = f, _campo(f, ev.get("value"))
    elif t == "pr_int":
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
        if ev.get("resumo"):
            out["resumo"] = str(ev.get("resumo") or "").strip()[:1500]
    elif t == "pr_int_del":
        out["iid"] = _txt(ev.get("iid"), 24)
    elif t == "pr_hide":
        out["on"] = bool(ev.get("on", True))
    return out


def _events() -> list[dict]:
    return [e for e in pipeline.all_events() if e.get("type") in TYPES]


# ------------------------------------------------------------------ montagem
def build(today: _dt.date | None = None) -> list[dict]:
    today = today or _dt.date.today()
    its: dict[str, dict] = {}
    for e in _events():
        pid, t = e.get("pid"), e["type"]
        if t == "pr_add":
            it = its.get(pid)
            if it is None:
                its[pid] = it = {"pid": pid, "status": "a_contatar", "status_dia": str(e.get("t", ""))[:10], "owner": e.get("owner", ""),
                                 "notas": "", "retorno": "", "contato": "", "cargo": "", "ints": {}, "oculta": False,
                                 "adicionada": str(e.get("t", ""))[:10], "por": e.get("by", "")}
            else:
                it["oculta"] = False                       # voltou da Prospecção depois de tirada da lista
            for k, _n in SNAP:
                if e.get(k) and not it.get("_ed_" + k):     # o que a equipe editou não é sobrescrito
                    it[k] = e[k]
            it["nota"] = e.get("nota", it.get("nota", 0))
            continue
        it = its.get(pid)
        if not it:
            continue
        if t == "pr_status":
            it["status"], it["status_dia"] = e["status"], e.get("dia") or str(e.get("t", ""))[:10]
        elif t == "pr_field":
            it[e["field"]] = e["value"]
            it["_ed_" + e["field"]] = True
        elif t == "pr_int":
            it["ints"][e["iid"]] = {k: e.get(k) for k in ("iid", "dia", "canal", "dir", "resumo") if e.get(k)} | {"by": e.get("by", "")}
            if e.get("dir") == "out" and it["status"] == "a_contatar":
                it["status"], it["status_dia"] = "contatada", e["dia"]
            elif e.get("dir") == "in" and it["status"] in ("a_contatar", "contatada"):
                it["status"], it["status_dia"] = "respondeu", e["dia"]
        elif t == "pr_int_del":
            it["ints"].pop(e.get("iid"), None)
        elif t == "pr_hide":
            it["oculta"] = bool(e.get("on"))
    no_pipeline = _cnpjs_no_pipeline()
    try:                                             # faturamento pesquisado com IA (guardado no computador)
        from . import receita_ia
        ia = receita_ia.cache()
        for pid, it in its.items():
            est = receita_ia.estimativa(ia.get(pid)) if pid in ia else None
            if est:
                it.update(rx_txt=est["txt"], rx_conf=est["conf"], rx_como="; ".join(est["como"]), rx_ia=True)
    except Exception:
        pass
    try:                                             # contatos achados na web (canais da empresa e dono) — cache local
        from . import contatos_web
        ch, sc = contatos_web._ler("empresas.json"), contatos_web._ler("socios.json")
        from . import contatos_import
        tem_imp = bool(contatos_import.resumo().get("contatos"))
        for pid, it in its.items():
            c = ch.get(pid)
            if c and c.get("status") == "PUBLICLY_FOUND":
                it["canais"] = {k: c.get(k) for k in ("site", "emails", "telefones", "whatsapp", "linkedin")}
            s = sc.get(pid)
            soc = list((s or {}).get("socios") or [])
            if tem_imp:                              # contatos da planilha do usuário: um registro por pessoa
                dom = (c or {}).get("dominio") or contatos_web._norm_dom(re.sub(r"^[a-z]+://", "", str(it.get("site") or "").lower()).split("/")[0])
                soc = contatos_web.consolidar(soc, contatos_import.da_empresa(pid, dom))
            if soc:
                it["contatos_socio"] = soc
    except Exception:
        pass
    out = [_resumo(it, today, no_pipeline) for it in its.values()]
    ordem = {"vencido": 0, "semana": 1, "a_contatar": 2, "aguardando": 3, "em_dia": 4, "adiada": 5, "descartada": 6}
    out.sort(key=lambda x: (ordem[x["fila"]], x["proximo"] or "9999", -(x.get("nota") or 0), x["nome"].lower()))
    return out


def _cnpjs_no_pipeline() -> set:
    try:
        return {re.sub(r"\D", "", d.get("cnpj_fmt") or d.get("cnpj") or "") for d in pipeline.build()} - {""}
    except Exception:
        return set()


def _mais(iso: str, dias: int) -> str:
    return (_dt.date.fromisoformat(iso) + _dt.timedelta(days=dias)).isoformat() if iso else ""


def _resumo(it: dict, today: _dt.date, no_pipeline: set) -> dict:
    ints = sorted(it["ints"].values(), key=lambda i: i.get("dia", ""), reverse=True)
    ult_out = max((i["dia"] for i in ints if i.get("dir") == "out"), default="")
    ult_in = max((i["dia"] for i in ints if i.get("dir") == "in"), default="")
    ultima = max([i["dia"] for i in ints] + ([it["status_dia"]] if it["status"] != "a_contatar" else []), default="")
    st = it["status"]
    if st == "descartada":
        proximo = ""
    elif it.get("retorno"):
        proximo = it["retorno"]                                   # prazo de retorno que a pessoa escolheu
    elif st == "agora_nao":
        proximo = _mais(it["status_dia"], VOLTAR_DIAS)
    elif st == "contatada":
        proximo = _mais(ult_out or it["status_dia"], PRAZO_SEM_RESPOSTA)
    elif st == "respondeu":
        proximo = _mais(ultima, PRAZO_RESPONDEU)
    elif st == "reuniao":
        proximo = _mais(ultima, PRAZO_REUNIAO)
    else:
        proximo = ""
    aguardando = bool(ult_out and (not ult_in or ult_in < ult_out)) and st in ("contatada", "a_contatar")
    hoje = today.isoformat()
    if st == "descartada":
        fila = "descartada"
    elif proximo and proximo < hoje:
        fila = "vencido"
    elif proximo and proximo <= (today + _dt.timedelta(days=SEMANA)).isoformat():
        fila = "semana"
    elif st == "a_contatar":
        fila = "a_contatar"
    elif st == "agora_nao":
        fila = "adiada"
    elif aguardando:
        fila = "aguardando"
    else:
        fila = "em_dia"
    nome = it.get("nome") or it.get("razao") or it["pid"]
    setor = it.get("setor", "")
    if setor and setor == setor.upper():                          # nome da classe do IBGE vem em maiúsculas
        setor = setor[:1] + setor[1:].lower()
    it["setor"] = setor
    ult = ints[0] if ints else None
    return {
        "pid": it["pid"], "nome": nome, "razao": it.get("razao", ""), "uf": it.get("uf", ""), "cidade": it.get("cidade", ""),
        "setor": it.get("setor", ""), "cnae": it.get("cnae", ""), "nota": it.get("nota", 0), "motivos": it.get("motivos", ""),
        "sucessao": it.get("sucessao", ""), "controle": it.get("controle", ""),
        "rx_txt": it.get("rx_txt", ""), "rx_conf": it.get("rx_conf", ""), "rx_como": it.get("rx_como", ""), "rx_ia": bool(it.get("rx_ia")),
        "telefone": it.get("telefone", ""), "email": it.get("email", ""), "site": it.get("site", ""),
        "tel_obs": "" if it.get("_ed_telefone") else it.get("tel_obs", ""), "email_obs": "" if it.get("_ed_email") else it.get("email_obs", ""),
        "contato": it.get("contato", ""), "cargo": it.get("cargo", ""), "owner": it.get("owner", ""), "notas": it.get("notas", ""),
        "retorno": it.get("retorno", ""), "status": st, "status_label": dict(STATUS)[st], "status_dia": it["status_dia"],
        "oculta": it["oculta"], "adicionada": it["adicionada"], "por": it.get("por", ""),
        "historico": ints, "ultima": ultima, "proximo": proximo, "fila": fila, "aguardando": aguardando,
        "dias_proximo": (_dt.date.fromisoformat(proximo) - today).days if proximo else None,
        "ultimo": ({"dia": ult["dia"], "canal": ult.get("canal"), "canal_label": dict(CANAIS).get(ult.get("canal"), ""), "dir": ult.get("dir"),
                    "by": ult.get("by", "")} if ult else None),
        "no_pipeline": it["pid"] in no_pipeline,
        "canais": it.get("canais"), "contatos_socio": it.get("contatos_socio", []),
        "socios": it.get("socios", ""), "socio_pj": it.get("socio_pj", ""), "li_url": it.get("li_url", ""),
        "busca": pipeline.norm_name(" ".join([nome, it.get("razao", ""), it.get("cidade", ""), it.get("uf", ""), it.get("setor", ""),
                                              it.get("notas", ""), it.get("contato", "")])),
    }


def board(today: _dt.date | None = None) -> dict:
    its = build(today)
    vis = [i for i in its if not i["oculta"]]
    ativos = [i for i in vis if i["status"] != "descartada"]
    conta = {k: sum(1 for i in vis if i["fila"] == k) for k in ("vencido", "semana", "a_contatar", "aguardando", "em_dia", "adiada", "descartada")}
    conta["reuniao"] = sum(1 for i in ativos if i["status"] == "reuniao")
    conta["aguardando_total"] = sum(1 for i in ativos if i["aguardando"])
    conta["total"] = len(ativos)
    conta["ocultas"] = len(its) - len(vis)
    donos = sorted({i["owner"] for i in vis if i["owner"]}, key=str.lower)
    return {"itens": its, "conta": conta, "donos": donos, "me": pipeline.who(), "status": [{"id": k, "label": v} for k, v in STATUS],
            "canais": [{"id": k, "label": v} for k, v in CANAIS], "meta": meta_semana(its, today), "metas": METAS,
            "aviso_windows": aviso_ligado(), "prazos": {"sem_resposta": PRAZO_SEM_RESPOSTA, "voltar": VOLTAR_DIAS}}


def find(pid: str) -> dict | None:
    return next((i for i in build() if i["pid"] == pid), None)


def add_event(ev: dict) -> dict:
    e = pipeline.add_event(ev)
    return find(e["pid"]) or {}


def adicionar(rows: list[dict]) -> dict:
    """Leva empresas das aprovadas para a lista. Quem já está (e visível) não entra de novo; quem foi tirada volta."""
    atuais = {i["pid"]: i for i in build()}
    evs, ja = [], 0
    for r in (rows or [])[:1000]:
        pid = re.sub(r"\D", "", str(r.get("cnpj") or r.get("pid") or ""))
        if not _PID.fullmatch(pid):
            continue
        if pid in atuais and not atuais[pid]["oculta"]:
            ja += 1
            continue
        evs.append({"type": "pr_add", "pid": pid, "nome": r.get("nome_fantasia") or r.get("nome") or r.get("razao_social") or "",
                    "razao": r.get("razao_social") or r.get("razao") or "", "uf": r.get("uf"), "cidade": r.get("cidade") or r.get("municipio"),
                    "setor": r.get("setor"), "cnae": r.get("cnae"), "nota": r.get("nota"), "telefone": r.get("telefone"),
                    "email": r.get("email"), "site": r.get("site"), "email_obs": r.get("email_obs"), "tel_obs": r.get("tel_obs"),
                    "sucessao": r.get("sucessao"), "controle": r.get("controle"), "socios": r.get("socios"), "socio_pj": r.get("socio_pj"),
                    "rx_txt": r.get("rx_txt"), "rx_conf": r.get("rx_conf"),
                    "rx_como": "; ".join(r.get("rx_como") or []) if isinstance(r.get("rx_como"), list) else r.get("rx_como"),
                    "li_url": r.get("li_url"), "li_size": r.get("li_size"),
                    "motivos": "; ".join(r.get("motivos") or []) if isinstance(r.get("motivos"), list) else r.get("motivos")})
    if evs:
        pipeline.add_events(evs)
    return {"added": len(evs), "existing": ja}


# ------------------------------------------------------------------ meta da semana e aviso do Windows
def meta_alvo() -> int:
    try:
        v = int(config.load_config().get("prosp_meta_semana") or META_PADRAO)
    except (TypeError, ValueError):
        v = META_PADRAO
    return v if 1 <= v <= 1000 else META_PADRAO


def meta_semana(its: list[dict] | None = None, today: _dt.date | None = None) -> dict:
    """Empresas diferentes que a equipe contatou (enviou) nesta semana, de segunda a domingo, contra a meta."""
    today = today or _dt.date.today()
    ini = today - _dt.timedelta(days=today.weekday())
    fim = ini + _dt.timedelta(days=6)
    its = build(today) if its is None else its
    eu = pipeline.who()
    feitas, minhas = set(), set()
    for i in its:
        for h in i["historico"]:
            if h.get("dir") == "out" and ini.isoformat() <= h.get("dia", "") <= fim.isoformat():
                feitas.add(i["pid"])
                if h.get("by") == eu:
                    minhas.add(i["pid"])
    alvo = meta_alvo()
    return {"alvo": alvo, "feitas": len(feitas), "minhas": len(minhas), "faltam": max(0, alvo - len(feitas)),
            "inicio": ini.isoformat(), "fim": fim.isoformat(), "dias_restantes": (fim - today).days}


def aviso_ligado() -> bool:
    return config.load_config().get("prosp_aviso_windows", True) is not False


def aviso_hoje(today: _dt.date | None = None) -> str:
    """Texto do aviso do Windows ao abrir o app (no máximo um por dia, só para quem já tem lista). "" = não avisar."""
    today = today or _dt.date.today()
    cfg = config.load_config()
    if not aviso_ligado() or cfg.get("prosp_aviso_dia") == today.isoformat() or not _events():
        return ""
    its = [i for i in build(today) if not i["oculta"]]
    if not its:
        return ""
    retomar = sum(1 for i in its if i["fila"] == "vencido" or (i["fila"] == "semana" and i["dias_proximo"] == 0))
    m = meta_semana(its, today)
    partes = []
    if retomar:
        partes.append(f"{retomar} empresa{'s' if retomar > 1 else ''} da prospecção para retomar hoje")
    if m["faltam"]:
        partes.append(f"meta da semana: {m['feitas']} de {m['alvo']} contatadas")
    if not partes:
        return ""
    config.save_config({"prosp_aviso_dia": today.isoformat()})
    txt = " · ".join(partes)
    return txt[:1].upper() + txt[1:] + "."


# ------------------------------------------------------------------ Excel
def export_xlsx(out_path: str) -> dict:
    from . import planilha as P
    its = [i for i in build() if not i["oculta"]]
    cols = [("Empresa", 40), ("Razão social", 44), ("CNPJ", 20), ("UF", 6, "centro"), ("Atividade", 40), ("Nota", 8, "int"),
            ("Faturamento estimado", 22), ("Status", 24), ("Responsável", 18), ("Último contato", 14, "data"),
            ("Próximo retorno", 14, "data"), ("Contato", 26), ("Telefone", 18), ("Observação do telefone", 26), ("E-mail", 32),
            ("Observação do e-mail", 26), ("Site", 30), ("Sucessão", 32), ("Fundo ou grupo", 34), ("Notas", 60)]
    d = lambda iso: _dt.date.fromisoformat(iso) if iso else None  # noqa: E731
    dados = []
    for i in its:
        p = i["pid"]
        dados.append([i["nome"], i["razao"], f"{p[:2]}.{p[2:5]}.{p[5:8]}/{p[8:12]}-{p[12:]}", i["uf"], i["setor"], i["nota"],
                      (i["rx_txt"] + (f" (confiança {i['rx_conf']})" if i["rx_conf"] else "")) if i["rx_txt"] else "", i["status_label"],
                      i["owner"], d(i["ultima"]), d(i["proximo"]), " · ".join(x for x in (i["contato"], i["cargo"]) if x), i["telefone"],
                      i["tel_obs"], i["email"], i["email_obs"], i["site"], i["sucessao"], i["controle"], i["notas"]])
    wb = P.livro()
    P.tabela(P.aba(wb, "Lista de trabalho"), cols, dados, fixas=1)
    P.salvar(wb, out_path, marca=False)
    return {"linhas": len(its)}
