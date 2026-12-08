"""Agrega os relatórios gerados (sidecars JSON) nos números do dashboard (aba Início).

Lê TODOS os `<base>_<stamp>.json` de `config.output_dirs()` (este PC + equipe),
faz dedupe por nome (prefere a cópia local, como o histórico) e calcula KPIs,
séries temporais, distribuição por UF, veredito, atividade recente e orçamento de
API. Tudo a partir do que o app já grava — nada inventado; campos ausentes viram
0/None e a UI mostra "—".
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import socket
from pathlib import Path

from . import config
from . import geocode
from .peers import to_float
from .util import region_to_uf as _region_to_uf

_UF_SIGLAS = {"AC","AL","AP","AM","BA","CE","DF","ES","GO","MA","MT","MS","MG","PA",
              "PB","PR","PE","PI","RJ","RN","RS","RO","RR","SC","SP","SE","TO"}


def _money(tok: str):
    """Converte 'R$ 5,45M' / '27,3 mi' / 'R$ 100 mil' → float (assume milhões
    quando não há unidade — escala típica dos alvos)."""
    if not tok:
        return None
    m = re.search(r"([\d][\d.,]*)\s*(bilh\w*|bi|milh\w*|mm|mi|mil|m|k)?", str(tok), re.I)
    if not m:
        return None
    v = to_float(m.group(1))
    if v is None:
        return None
    u = (m.group(2) or "").lower()
    if u.startswith(("bi", "bilh")):
        v *= 1e9
    elif u.startswith(("mil", "k")) and not u.startswith("milh"):
        v *= 1e3
    elif u.startswith(("mm", "mi", "milh", "m")) or u == "":
        v *= 1e6
    return v


def _financials(data: dict, m: float | None = None) -> dict:
    """Extrai receita, EBITDA, margem, EV e lucro líquido do bloco financial_metrics do
    Scorecard (campos são texto livre do CIM). O EV sai no múltiplo `m` (o de hoje da tese da
    análise: tese.multiplo_da_analise), mesmo que a análise tenha sido feita com outro."""
    m = m or config.ev_multiple()
    used = float(((data.get("_meta") or {}).get("ev_multiple")) or 5.0)   # múltiplo da época da análise
    fm = data.get("financial_metrics") or {}
    txt_m = str(fm.get("ebitda_margin") or "")
    txt_gm = str(fm.get("gross_margin") or "")
    ev = _first_money(str(fm.get("ev_5x_ebitda") or ""))
    ni = _first_money(str(fm.get("net_income") or ""))
    eb = _labeled(txt_m, "EBITDA")
    if eb is None and ev:
        eb = ev / used
    rev = _labeled(txt_m + " " + txt_gm, "receita")
    mm = re.search(r"(\d+[.,]?\d*)\s*%", txt_m)
    margem = round(float(mm.group(1).replace(",", ".")), 1) if mm else None
    if rev is None and eb and margem:
        rev = eb / (margem / 100.0)
    if eb:
        ev = eb * m
    return {
        "receita": rev, "ebitda": eb, "margem": margem,
        "ev": round(ev) if ev else None,
        "net_income": round(ni) if ni else None,
    }


def _first_money(s: str):
    m = re.search(r"R\$\s*[\d][\d.,]*\s*(?:bilh\w*|bi|milh\w*|mm|mi|mil|m|k)?", s, re.I)
    return _money(m.group(0)) if m else None


def _labeled(s: str, label: str):
    """Acha 'R$ X (unidade) <label>' (ex.: 'R$5,45M EBITDA')."""
    m = re.search(r"R\$\s*([\d][\d.,]*)\s*(bilh\w*|bi|milh\w*|mm|mi|mil|m|k)?\s*" + label, s, re.I)
    return _money(m.group(0).replace(label, "").replace(label.lower(), "")) if m else None


def _hq(data: dict) -> tuple[str, str]:
    """UF (e cidade) da SEDE. Usa o campo estruturado hq_uf/hq_city quando a
    análise o traz (accurate); senão, best-effort do texto ('Cidade/UF' etc.)."""
    uf = (data.get("hq_uf") or "").strip().upper()
    if uf in _UF_SIGLAS:
        return uf, (data.get("hq_city") or "").strip()
    blob = json.dumps(data, ensure_ascii=False)
    # 1) Cidade/UF ou Cidade-UF (padrão mais confiável)
    for m in re.finditer(r"([A-ZÀ-Ú][A-Za-zÀ-ú\.\s]{2,26}?)\s*[/\-]\s*([A-Z]{2})\b", blob):
        if m.group(2) in _UF_SIGLAS:
            return m.group(2), re.sub(r"\s+", " ", m.group(1)).strip()
    # 2) perto de 'sede/matriz/localizada'
    for m in re.finditer(r"(?:sede|matriz|localizad[ao]|situad[ao]|basead[ao])[^.\"]{0,40}?\b([A-Z]{2})\b", blob, re.I):
        if m.group(1) in _UF_SIGLAS:
            return m.group(1), ""
    return "", ""

# múltiplo EV/EBITDA do KPI "EV médio dos alvos", dos snapshots e do pipeline: o de hoje da tese de cada análise
# (Config › Tese do fundo; tese.multiplo_da_analise)

# nomes que o modelo escreve quando NÃO sabe a empresa real → usar o codinome do projeto
_PLACEHOLDER_NAME = (
    "não revelad", "nao revelad", "not revealed", "não informad", "nao informad",
    "não divulgad", "nao divulgad", "insuficiente", "confidencial", "não consta",
    "nao consta", "não identificad", "nao identificad", "companhia do projeto",
    "empresa do projeto", "empresa-alvo", "empresa alvo", "target company",
    "não disponível", "nao disponivel", "a definir", "n/d", "n.d.",
)


def _display_name(raw: str, project: str) -> str:
    """Nome de exibição: se for um placeholder ('...não revelada no teaser'), usa
    'Projeto <codinome>'."""
    n = (raw or "").strip()
    low = n.lower()
    if (not n) or any(m in low for m in _PLACEHOLDER_NAME):
        p = (project or "").strip()
        if not p:
            return n
        return p if p.lower().startswith("projeto") else f"Projeto {p}"   # evita "Projeto Projeto X"
    return n

# normaliza o kind do sidecar p/ as famílias do app
_KIND_ALIAS = {"enrich": "prospeccao", "receita": "prospeccao", "nicho": "prospeccao", "contato": "prospeccao"}
# nomes curtos das etapas de venda (o cartão "Mandatos por etapa" do Início é estreito)
_SELL_CURTO = {"mandato": "Mandato", "abordagem": "Abordagem", "ofertas": "Ofertas", "dd": "Diligência",
               "vinculante": "Vinculante", "closing": "Closing"}
_ANALYSIS_KINDS = {"scorecard", "diagnostico", "transacoes", "raiox", "setor", "pedeals", "prospeccao"}


def _norm_kind(k: str, name: str = "") -> str:
    k = (k or "").strip()
    if not k:  # sem sidecar/kind: classifica pelo nome do arquivo
        low = name.lower()
        if low.startswith("prospeccao") or low.startswith("enriquecido"):
            return "prospeccao"
        if low.startswith("pe_deals"):
            return "pedeals"
        if low.startswith("compradores"):
            return "compradores"
        if low.startswith("qa_"):
            return "qa"
        return "scorecard" if name.lower().endswith(".pptx") else ""
    return _KIND_ALIAS.get(k, k)


def _collect() -> list[dict]:
    """Lista deduplicada de itens {kind, mtime(datetime), verdict, company, host,
    mine, uf, ebitda_alvo, cost_usd, file}."""
    from . import team_cloud
    config.ensure_dirs()
    from . import tese as _tese
    try:
        mapa_mult = _tese.mapa_multiplos()                   # múltiplo de hoje de cada tese (cada análise usa o da sua)
    except Exception:  # noqa: BLE001
        mapa_mult = {"ids": {}, "nomes": {}, "ativa": config.ev_multiple()}
    my_host = (socket.gethostname() or "").strip().lower()
    local = config.OUTPUTS_DIR.resolve()

    rows = []  # (mtime, is_local, path)
    for d in config.output_dirs():
        is_local = (d.resolve() == local)
        for p in list(d.glob("*.pptx")) + list(d.glob("*.pdf")) + list(d.glob("*.xlsx")) + list(d.glob("*.html")):
            if p.name.startswith("~"):
                continue
            if p.suffix.lower() in (".pptx", ".html") and p.with_suffix(".pdf").exists():
                continue                                  # o PDF da mesma análise substitui o PowerPoint antigo e o HTML de reserva
            try:
                rows.append((p.stat().st_mtime, is_local, p))
            except OSError:
                continue
    rows.sort(key=lambda t: (t[0], t[1]), reverse=True)
    from . import decisao as _dec
    try:
        decisoes = _dec.mapa()                               # decisão humana (PASS / FURTHER EXPLORE) de toda a equipe
    except Exception:  # noqa: BLE001
        decisoes = {}

    items, seen = [], set()
    for mtime, is_local, p in rows:
        if p.name in seen:
            continue
        seen.add(p.name)
        data, meta = {}, {}
        jp = p.with_suffix(".json")
        if jp.exists():
            try:
                data = json.loads(jp.read_text(encoding="utf-8"))
                meta = data.get("_meta", {}) or {}
            except Exception:
                data, meta = {}, {}
        kind = _norm_kind(meta.get("kind", ""), p.name)
        if not kind or kind == "pipeline":                   # relatório do pipeline não é análise
            continue
        host = (meta.get("host") or "").strip()
        # finanças + localização por tipo
        rec = eb = ev5 = marg = ni = None
        hq_uf, hq_city = "", ""
        mult = _tese.multiplo_da_analise(meta, mapa_mult)
        if kind == "scorecard" and data:
            f = _financials(data, mult)
            rec, eb, ev5, marg, ni = f["receita"], f["ebitda"], f["ev"], f["margem"], f.get("net_income")
            if not meta.get("uf"):
                hq_uf, hq_city = _hq(data)
        elif kind == "transacoes":
            eb = to_float(meta.get("ebitda_alvo")); rec = to_float(meta.get("receita_alvo"))
            ni = None
            if eb:
                ev5 = round(mult * eb)
                if rec:
                    marg = round(100 * eb / rec, 1)
        uf = (meta.get("uf") or hq_uf or "").strip().upper()
        proj = (meta.get("project") or "").strip()
        items.append({
            "kind": kind,
            "mtime": _dt.datetime.fromtimestamp(mtime),
            "verdict": (data.get("verdict") or "").strip().upper(),
            "company": _display_name(data.get("company_name") or meta.get("sector") or "", proj),
            "project": proj,
            "cnpj": re.sub(r"\D", "", str(meta.get("cnpj") or "")),
            "risco": (meta.get("veredito_risco") or "").strip(),
            "host": host,
            "author": team_cloud.author(meta.get("author") or "", host),
            "analyst": (meta.get("analyst") or "").strip(),
            "mine": (host.lower() == my_host) if host else is_local,
            "uf": uf if uf in _UF_SIGLAS else "",
            "cidade": hq_city,
            "setor": (meta.get("setor_alvo") or meta.get("sector") or "").strip(),
            "receita": rec, "ebitda": eb, "ev5x": ev5, "ev_mult": mult, "margem": marg, "net_income": ni,
            "ebitda_alvo": meta.get("ebitda_alvo"),
            "cost_usd": meta.get("cost_usd"), "duration_s": meta.get("duration_s"), "cnae": meta.get("cnae") or "",
            "file": p.name,
            "json_path": str(jp) if jp.exists() else "",
        })
        if kind == "scorecard":                              # a decisão humana vale; o veredito antigo do arquivo é "automático"
            auto = "" if (meta.get("decisao") or {}).get("decisao") else items[-1]["verdict"]
            _dec.sobrepor(items[-1], p.stem, decisoes, auto)
            if (meta.get("decisao") or {}).get("decisao") and p.stem not in decisoes:
                items[-1]["verdict"] = meta["decisao"]["decisao"]
                items[-1]["decisao"] = {**meta["decisao"], "auto": False}
    return items


def _period_start(now: _dt.datetime, period: str) -> _dt.datetime:
    days = {"semana": 7, "mes": 30, "ano": 365}.get(period, 30)
    return now - _dt.timedelta(days=days)


def _timeseries(items: list[dict], now: _dt.datetime, period: str) -> dict:
    """Série 'deals analisados no tempo' com granularidade conforme o período."""
    if period == "semana":
        buckets = [(now.date() - _dt.timedelta(days=i)) for i in range(13, -1, -1)]
        labels = [d.strftime("%d/%m") for d in buckets]
        idx = {d: n for n, d in enumerate(buckets)}
        vals = [0] * len(buckets)
        for it in items:
            d = it["mtime"].date()
            if d in idx:
                vals[idx[d]] += 1
        return {"labels": labels, "values": vals, "gran": "dia"}
    if period == "ano":
        months = []
        y, m = now.year, now.month
        for _ in range(12):
            months.append((y, m))
            m -= 1
            if m == 0:
                m = 12; y -= 1
        months.reverse()
        labels = [f"{('jan fev mar abr mai jun jul ago set out nov dez'.split())[mm-1]}" for _, mm in months]
        idx = {ym: n for n, ym in enumerate(months)}
        vals = [0] * len(months)
        for it in items:
            ym = (it["mtime"].year, it["mtime"].month)
            if ym in idx:
                vals[idx[ym]] += 1
        return {"labels": labels, "values": vals, "gran": "mes"}
    # padrão: mês → últimas 12 semanas
    starts = [(now.date() - _dt.timedelta(days=now.weekday() + 7 * i)) for i in range(11, -1, -1)]
    labels = [s.strftime("%d/%m") for s in starts]
    vals = [0] * len(starts)
    for it in items:
        d = it["mtime"].date()
        for n, s in enumerate(starts):
            if s <= d < s + _dt.timedelta(days=7):
                vals[n] += 1
                break
    return {"labels": labels, "values": vals, "gran": "semana"}


def build(period: str = "mes") -> dict:
    period = period if period in ("semana", "mes", "ano") else "mes"
    items = _collect()
    now = _dt.datetime.now()
    p0 = _period_start(now, period)
    in_period = [it for it in items if it["mtime"] >= p0]
    month0 = now - _dt.timedelta(days=30)

    # KPI 1 — análises no período
    analises_periodo = len([it for it in in_period if it["kind"] in _ANALYSIS_KINDS])

    # KPI 2 — taxa de aprovação: 'aprovado' = FURTHER EXPLORE (avança no funil),
    # NÃO PASS (que = passar/rejeitar). No período; fallback all-time.
    def _aprov(pool):
        sc = [it for it in pool if it["kind"] == "scorecard" and it["verdict"] in ("PASS", "FURTHER EXPLORE")]
        nap = len([it for it in sc if it["verdict"] == "FURTHER EXPLORE"])
        return nap, len(sc)
    nap, ntot = _aprov(in_period)
    if ntot == 0:
        nap, ntot = _aprov(items)
    taxa = round(100 * nap / ntot) if ntot else 0

    # período ANTERIOR (mesma janela) → variação (▲/▼) nos KPIs
    window = now - p0
    prev0 = p0 - window
    prev_period = [it for it in items if prev0 <= it["mtime"] < p0]
    analises_prev = len([it for it in prev_period if it["kind"] in _ANALYSIS_KINDS])
    nap_p, ntot_p = _aprov(prev_period)
    taxa_prev = round(100 * nap_p / ntot_p) if ntot_p else None
    analises_delta = analises_periodo - analises_prev
    taxa_delta = (taxa - taxa_prev) if taxa_prev is not None else None

    # KPI 3 — EV médio dos alvos: média de EBITDA × múltiplo da tese de cada análise (all-time, com EBITDA)
    def _ev(it):
        return round(float(it.get("ev_mult") or 5.0) * float(it["ebitda"]))
    com_eb = [it for it in items if isinstance(it.get("ebitda"), (int, float)) and it["ebitda"] > 0]
    ebs = [float(it["ebitda"]) for it in com_eb]
    ev_medio = round(sum(_ev(it) for it in com_eb) / len(com_eb)) if com_eb else None
    mults = sorted({float(it.get("ev_mult") or 5.0) for it in com_eb})
    um_mult = mults[0] if len(mults) == 1 else (None if mults else config.ev_multiple())

    # KPI 4 — custo MÉDIO por análise (mês): total gasto ÷ nº de análises com custo
    custos_mes = [float(it["cost_usd"]) for it in items
                  if it["mtime"] >= month0 and isinstance(it["cost_usd"], (int, float))]
    gasto_mes = round(sum(custos_mes), 2)
    custo_medio_analise = round(gasto_mes / len(custos_mes), 2) if custos_mes else None

    # extras p/ os tooltips dos KPIs
    def _nm(it):
        return (it.get("company") or "—").strip()
    por_tipo: dict[str, int] = {}
    for it in in_period:
        if it["kind"] in _ANALYSIS_KINDS:
            por_tipo[it["kind"]] = por_tipo.get(it["kind"], 0) + 1
    empresas_periodo = len({_nm(it) for it in in_period if it["kind"] in _ANALYSIS_KINDS})
    ultima = next((it for it in items if it["kind"] in _ANALYSIS_KINDS), None)
    ult_aprov = next((it for it in items if it["kind"] == "scorecard" and it["verdict"] == "FURTHER EXPLORE"), None)
    eb_sorted = sorted(ebs)
    ev_extra = None
    if com_eb:
        top = max(com_eb, key=_ev)
        low = min(com_eb, key=_ev)
        ev_sorted = sorted(_ev(it) for it in com_eb)
        ev_extra = {
            "max": _ev(top), "max_nome": _nm(top),
            "min": _ev(low), "min_nome": _nm(low),
            "mediana": ev_sorted[len(ev_sorted) // 2], "ebitda_medio": round(sum(eb_sorted) / len(eb_sorted)),
        }
    com_custo = [it for it in items if it["mtime"] >= month0 and isinstance(it["cost_usd"], (int, float))]
    custo_extra = None
    if com_custo:
        cmax = max(com_custo, key=lambda it: it["cost_usd"])
        cmin = min(com_custo, key=lambda it: it["cost_usd"])
        custo_extra = {
            "gasto": gasto_mes, "max": round(float(cmax["cost_usd"]), 2), "max_nome": _nm(cmax),
            "min": round(float(cmin["cost_usd"]), 2), "min_nome": _nm(cmin),
        }
    extras = {
        "por_tipo": por_tipo, "empresas": empresas_periodo,
        "ultima": {"nome": _nm(ultima), "quando": ultima["mtime"].strftime("%d/%m %H:%M")} if ultima else None,
        "ult_aprov": {"nome": _nm(ult_aprov), "quando": ult_aprov["mtime"].strftime("%d/%m")} if ult_aprov else None,
        "ev": ev_extra, "custo": custo_extra,
    }

    # veredito (all-time, scorecards)
    ver_pass = len([it for it in items if it["kind"] == "scorecard" and it["verdict"] == "PASS"])
    ver_expl = len([it for it in items if it["kind"] == "scorecard" and it["verdict"] == "FURTHER EXPLORE"])

    # mapa por UF (all-time — transações + raio-x têm UF)
    mapa: dict[str, int] = {}
    for it in items:
        if it["uf"]:
            mapa[it["uf"]] = mapa.get(it["uf"], 0) + 1
    mapa_total = sum(mapa.values())

    # pinos geográficos (cidade real via Nominatim, se já geocodificada) — um por
    # empresa analisada que tem cidade+UF. As coords vêm do cache local (zero rede
    # aqui); o front dispara /api/geocode/warm p/ preencher o que falta.
    pins = []
    geo_pend = 0
    for it in items:
        city, uf = (it.get("cidade") or "").strip(), it["uf"]
        if not uf or not city:
            continue
        ll = geocode.cached(city, uf)
        if ll is None:
            geo_pend += 1
        pins.append({
            "company": it["company"] or "—", "city": city, "uf": uf,
            "verdict": it["verdict"], "kind": it["kind"], "file": it["file"],
            "lat": ll[0] if ll else None, "lon": ll[1] if ll else None,
            "recente": it["mtime"] >= now - _dt.timedelta(days=7),      # pulso no mapa: análises dos últimos 7 dias
        })

    # atividade recente
    atividade = []
    for it in items[:30]:
        atividade.append({
            "company": it["company"] or "—",
            "kind": it["kind"],
            "when": it["mtime"].strftime("%d/%m %H:%M"),
            "cost_usd": it["cost_usd"] if isinstance(it["cost_usd"], (int, float)) else None,
            "file": it["file"],
            "mine": it["mine"],
            "host": it["host"],
            "author": it["author"],
            "uf": it["uf"],
            "verdict": it["verdict"],
        })

    # gasto de API (custo medido nas análises em modo API) — mês e semana.
    # Não há API pública p/ o saldo pré-pago, então mostramos só o que foi gasto.
    week0 = now - _dt.timedelta(days=7)
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    custos_semana = [float(it["cost_usd"]) for it in items
                     if it["mtime"] >= week0 and isinstance(it["cost_usd"], (int, float))]
    custos_hoje = [float(it["cost_usd"]) for it in items
                   if it["mtime"] >= today0 and isinstance(it["cost_usd"], (int, float))]
    gasto = {"mes": gasto_mes, "semana": round(sum(custos_semana), 2),
             "hoje": round(sum(custos_hoje), 2),
             "com_custo_mes": len(custos_mes), "com_custo_semana": len(custos_semana),
             "com_custo_hoje": len(custos_hoje)}

    # por analista (nome de quem fez; senão o computador) — todas as análises
    por_analista: dict[str, int] = {}
    for it in items:
        who = it["author"] or it["host"] or it["analyst"] or "—"
        por_analista[who] = por_analista.get(who, 0) + 1

    # Investment Snapshots (carrossel) — empresas REAIS já analisadas (Scorecard +
    # Transações) com EBITDA e/ou EV extraídos. Até 15.
    snaps = []
    for it in items:
        eb, ev = it.get("ebitda"), it.get("ev5x")
        has = (isinstance(eb, (int, float)) and eb > 0) or (isinstance(ev, (int, float)) and ev > 0)
        name = (it.get("company") or "").strip()   # já vem limpo (_display_name em _collect)
        if not has or not name:
            continue
        snaps.append({
            "projeto": name, "uf": it.get("uf") or "",
            "receita": it.get("receita"), "ebitda": eb, "margem": it.get("margem"),
            "ev": ev if ev else (round(float(it.get("ev_mult") or 5.0) * eb) if eb else None),
            "net_income": it.get("net_income"),
            "verdict": it.get("verdict") or "",
        })
        if len(snaps) >= 15:
            break

    # sell-side: os indicadores dos mandatos (vêm do pipeline, não dos relatórios)
    mandatos = None
    if config.lado() != "compra":
        try:
            from . import pipeline
            ds = [d for d in pipeline.build() if d.get("lado") == "venda" and not d["hidden"]]
            at = [d for d in ds if d["stage"] in pipeline.SELL_ACTIVE]
            soma = lambda k: sum((d.get("buyer_counts") or {}).get(k, 0) for d in at)
            mandatos = {"ativos": len(at), "pitch": sum(1 for d in ds if d["stage"] == "pitch"),
                        "vendidas": sum(1 for d in ds if d["stage"] == "vendida"),
                        "abordados": soma("abordados"), "nda": soma("nda"), "ofertas": soma("ofertas"),
                        "fee": sum((d.get("mandato") or {}).get("fee_estimado") or 0 for d in at),
                        "por_etapa": [{"stage": s, "label": _SELL_CURTO.get(s, lb), "n": sum(1 for d in ds if d["stage"] == s)}
                                      for s, lb in pipeline.SELL_STAGES if s not in ("encerrado",)],
                        "ponderado": pipeline.fees([{"id": d["id"], "name": d["name"], "lado": "venda", "stage": d["stage"],
                                                     "fee": (d.get("mandato") or {}).get("fee_estimado"),
                                                     "retainer": (d.get("mandato") or {}).get("retainer"),
                                                     "previsao_closing": (d.get("mandato") or {}).get("previsao_closing")}
                                                    for d in ds])["ponderado"]}
        except Exception:
            mandatos = None

    brokers_fila = None                                      # buy-side: boutiques para recontatar (módulo Brokers)
    if config.lado() != "venda":
        try:
            from . import brokers as _bk
            brokers_fila = _bk.fila_contagem()
        except Exception:
            brokers_fila = None

    return {
        "period": period,
        "lado": config.lado(), "mandatos": mandatos, "brokers": brokers_fila,
        "kpis": {
            "analises_periodo": analises_periodo, "analises_delta": analises_delta,
            "taxa_aprovacao": {"pct": taxa, "aprov": nap, "total": ntot, "delta": taxa_delta},
            "ev_medio_brl": ev_medio, "ev_medio_n": len(ebs),
            "custo_medio_analise_usd": custo_medio_analise, "custo_medio_n": len(custos_mes),
            "extras": extras,
            "total_hist": len(items),
        },
        "veredito": {"pass": ver_pass, "explore": ver_expl},
        "timeseries": _timeseries(items, now, period),
        "mapa": mapa, "mapa_total": mapa_total,
        "pins": pins, "geo_pending": geo_pend,
        "atividade": atividade,
        "gasto": gasto,
        "por_analista": por_analista,
        "snapshots": snaps,
        # um só múltiplo entre os alvos: "6x"; teses com múltiplos diferentes: vazio (a tela diz "múltiplo de cada tese")
        "ev_multiple": um_mult, "ev_mult_txt": config.fmt_multiple(um_mult) if um_mult else "",
        "gerado_em": now.strftime("%d/%m/%Y %H:%M"),
    }
