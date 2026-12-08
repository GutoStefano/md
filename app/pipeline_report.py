"""Relatório do pipeline para investidores (PDF, 1 clique).

Search funds prestam contas aos investidores periodicamente: quantas empresas foram triadas,
quantas viraram conversa, NDA, CIM e LOI, onde o funil vaza e quais teses estão mais avançadas.
Tudo aqui sai do registro do pipeline e dos relatórios do app: nada é inventado e não usa IA.
"""
from __future__ import annotations

import datetime as _dt
import html
import json
import re
from pathlib import Path

from . import config, pipeline

FUNNEL = [s for s, _ in pipeline.STAGES if s != "descartado"]
LABEL = dict(pipeline.STAGES)
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()


# ------------------------------------------------------------------ período
def period(key: str, start: str = "", end: str = "") -> tuple[_dt.datetime, _dt.datetime, str]:
    today = _dt.date.today()
    q = (today.month - 1) // 3
    if key == "trimestre_anterior":
        y, pq = (today.year, q - 1) if q else (today.year - 1, 3)
        d0 = _dt.date(y, pq * 3 + 1, 1)
        d1 = (_dt.date(y + (pq == 3), (pq * 3 + 3) % 12 + 1, 1) - _dt.timedelta(days=1))
        label = f"{pq + 1}º trimestre de {y}"
    elif key == "trimestre_atual":
        d0, d1 = _dt.date(today.year, q * 3 + 1, 1), today
        label = f"{q + 1}º trimestre de {today.year} (até {today:%d/%m})"
    elif key == "30d":
        d0, d1, label = today - _dt.timedelta(days=30), today, "Últimos 30 dias"
    elif key == "ano":
        d0, d1, label = _dt.date(today.year, 1, 1), today, f"{today.year} (até {today:%d/%m})"
    elif key == "custom":
        try:
            d0, d1 = _dt.date.fromisoformat(start), _dt.date.fromisoformat(end)
        except ValueError:
            raise ValueError("Informe as duas datas do período.")
        if d1 < d0:
            d0, d1 = d1, d0
        label = f"{d0:%d/%m/%Y} a {d1:%d/%m/%Y}"
    else:                                                    # desde o início
        d0, d1, label = _dt.date(2000, 1, 1), today, "Desde o início da busca"
    return (_dt.datetime.combine(d0, _dt.time.min), _dt.datetime.combine(d1, _dt.time.max), label)


# ------------------------------------------------------------------ helpers
def _t(s) -> _dt.datetime | None:
    if not s:
        return None
    return pipeline._parse_t(s) if isinstance(s, str) else s


def _in(t, a, b) -> bool:
    return t is not None and a <= t <= b


def _brl(v) -> str:
    if not v:
        return "—"
    a = abs(v)
    if a >= 1e9:
        s = f"R$ {v / 1e9:,.1f} bi"
    elif a >= 1e6:
        s = f"R$ {v / 1e6:,.1f} mi"
    else:
        s = f"R$ {v / 1e3:,.0f} mil"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(a, b) -> str:
    return f"{round(100 * a / b)}%" if b else "—"


def _days(d) -> str:
    d = float(d or 0)
    return "menos de 1 dia" if d < 1 else ("1 dia" if d < 2 else f"{int(d)} dias")


def _cell(s) -> str:
    if s is None or s == "":
        return "—"
    return str(s).replace("|", "/").replace("\n", " ").strip() or "—"


def _nw(s) -> str:
    """Texto que não quebra no meio (colunas curtas da tabela)."""
    return f'<span style="white-space:nowrap">{html.escape(str(s or "—"))}</span>'


def _words(s) -> str:
    """Quebra só entre palavras (a tabela do PDF quebra no meio da palavra por padrão)."""
    return f'<span style="overflow-wrap:normal;word-break:normal">{html.escape(str(s or "—"))}</span>'


def _short(s: str, n: int = 42) -> str:
    s = re.split(r"\s[(/]|\s[—-]\s", str(s or "").strip())[0].strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _alias(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return "Empresa " + s


def _theses(path: str) -> list[str]:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        kc = (d.get("slide2") or {}).get("key_considerations") or []
        return [str(x).strip() for x in kc if str(x).strip()][:3]
    except Exception:
        return []


def _table(head: list[str], rows: list[list]) -> str:
    """Tabela Markdown num bloco só (linhas em sequência, não separadas por parágrafo)."""
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def _kpis(pairs) -> str:
    """Cartões de indicador. O visual (cores, fonte, cantos) vem do templates/report.html e do modelo do fundo."""
    cells = "".join(f'<div class="r-kpi"><div class="r-kpi-v">{v}</div><div class="r-kpi-r">{html.escape(k)}</div></div>'
                    for k, v in pairs)
    return f'<div class="r-kpis" style="grid-template-columns:repeat({len(pairs)},1fr)">{cells}</div>'


def _bars(rows) -> str:
    """rows: (rótulo, valor, máximo, texto à direita)."""
    out = []
    for label, val, mx, right in rows:
        w = 0 if not mx else max(2, round(100 * val / mx))
        out.append(
            f'<div class="r-bar"><div class="r-bar-l">{html.escape(label)}</div>'
            f'<div class="r-bar-t"><div class="r-bar-f" style="width:{w}%"></div></div>'
            f'<div class="r-bar-n">{val}</div><div class="r-bar-d">{html.escape(right)}</div></div>')
    return '<div class="r-bars">' + "".join(out) + "</div>"


# ------------------------------------------------------------------ relatório
def build_markdown(key: str, start: str = "", end: str = "", fund: str = "", anon: bool = False) -> tuple[str, str]:
    a, b, label = period(key, start, end)
    all_deals = [d for d in pipeline.build() if not d["hidden"] and d.get("lado", "compra") == "compra"]   # relatório do funil de compra
    deals = [d for d in all_deals if (_t(d["first_seen"]) or b) <= b]          # existiam até o fim do período
    names = {}
    for i, d in enumerate(sorted(deals, key=lambda x: x["first_seen"])):
        names[d["id"]] = _alias(i) if anon else d["name"]
    nm = lambda d: names.get(d["id"], d["name"])  # noqa: E731
    since_start = key == "tudo"
    per = "Desde o início da busca" if since_start else f"Entre {a:%d/%m/%Y} e {b:%d/%m/%Y}"

    # 1) movimento no período
    reached = {s: [d for d in deals if _in(_t(d["reach"].get(s)), a, b)] for s in FUNNEL}
    disc_period = [d for d in deals if d["stage"] == "descartado" and _in(_t(d["discard"].get("t")), a, b)]
    active_now = [d for d in all_deals if d["stage"] in pipeline.ACTIVE_STAGES]
    stale = [d for d in active_now if d["stale"]]
    datas = "" if since_start or key == "custom" else f" ({a:%d/%m/%Y} a {b:%d/%m/%Y})"
    md = ["## 1. Resumo do período",
          f"> **{label}**{datas} · posição do pipeline em {_dt.date.today():%d/%m/%Y}",
          _kpis([("Empresas triadas", len(reached["triagem"])), ("Conversas iniciadas", len(reached["contato"])),
                 ("Teasers recebidos", len(reached["teaser"])), ("NDAs", len(reached["nda"])), ("CIMs recebidos", len(reached["cim"])), ("LOIs", len(reached["loi"])),
                 ("Descartadas", len(disc_period))])]
    frase = (f"{per}, a equipe triou **{len(reached['triagem'])}** empresa(s), iniciou conversa com "
             f"**{len(reached['contato'])}**, recebeu **{len(reached['teaser'])}** teaser(s), assinou **{len(reached['nda'])}** NDA(s), recebeu **{len(reached['cim'])}** "
             f"CIM(s) e enviou **{len(reached['loi'])}** LOI(s). Hoje há **{len(active_now)}** empresa(s) em andamento "
             f"(de Contato a LOI) e **{sum(1 for d in all_deals if d['stage'] == 'triagem')}** em triagem.")
    if stale:
        frase += f" {len(stale)} delas estão sem movimento há {pipeline.STALE_DAYS} dias ou mais."
    md.append(frase)

    # 2) funil acumulado
    cohort = {s: [d for d in deals if _t(d["reach"].get(s)) and _t(d["reach"][s]) <= b] for s in FUNNEL}
    total = len(cohort["triagem"])
    rows, prev = [], None
    for s in FUNNEL:
        n = len(cohort[s])
        right = "base do funil" if prev is None else f"{_pct(n, prev)} da etapa anterior"
        rows.append((LABEL[s], n, total, right))
        prev = n
    md += ["## 2. Funil acumulado",
           f"Todas as empresas que entraram no pipeline até {b:%d/%m/%Y} e até onde cada uma chegou. "
           "Quem pulou uma etapa (ex.: recebeu o CIM sem NDA formal) conta também nas anteriores.",
           _bars(rows)]

    # 3) pipeline em andamento
    order = {s: i for i, s in enumerate(FUNNEL)}
    andamento = sorted(active_now, key=lambda d: (-order[d["stage"]], -d["in_stage_days"]))
    md.append("## 3. Pipeline em andamento")
    if andamento:
        rows = []
        for d in andamento:
            nt = d.get("next_task") or {}
            nxt = (nt.get("text", "") + (f" (até {_dt.date.fromisoformat(nt['due']):%d/%m})" if nt.get("due") else "")) if nt else ""
            rows.append([_nw(LABEL[d["stage"]]), _words(nm(d)), _words(_short(d["setor"])), _nw(d["uf"] or "—"),
                         _words(d["origem_label"] or "—"), _nw(_days(d["in_stage_days"]) + (" ⚠" if d["stale"] else "")),
                         _words(nxt or "—")])
        md.append(_table(["Etapa", "Empresa", "Setor", "UF", "Origem", "Na etapa há", "Próximo passo"], rows))
        if stale:
            md.append(f"⚠ sem movimento há {pipeline.STALE_DAYS} dias ou mais.")
    else:
        md.append("Nenhuma empresa entre Contato e LOI no momento.")

    # 4) principais teses
    md.append("## 4. Principais teses")
    top = [d for d in andamento if d["stage"] in ("loi", "cim", "nda")][:6]
    if not top:
        md.append("Ainda não há empresas em NDA, CIM ou LOI.")
    for d in top:
        md.append(f"### {nm(d)} · {LABEL[d['stage']]}")
        meta = " · ".join(x for x in (_short(d["setor"], 80), "/".join(x for x in (d["cidade"], d["uf"]) if x), d["origem_label"]) if x)
        if meta:
            md.append(f"*{meta}*")
        f = d["fin"] or {}
        nums = []
        if f.get("receita"):
            nums.append(f"Receita {_brl(f['receita'])}")
        if f.get("ebitda"):
            nums.append(f"EBITDA {_brl(f['ebitda'])}" + (f" (margem {str(f['margem']).replace('.', ',')}%)" if f.get("margem") else ""))
        dec = d.get("decisao") or {}
        if dec.get("decisao") and not dec.get("auto"):          # só a decisão de uma pessoa; veredito antigo do app não entra
            nums.append("Decisão do comitê: " + ("Pass" if dec["decisao"].upper() == "PASS" else "Further explore"))
        elif "scorecard" in (d.get("kinds") or []):
            nums.append("Scorecard feito, decisão pendente")
        rk = {"critico": "risco alto", "atencao": "risco médio", "leve": "risco baixo", "limpo": "sem achados"}.get(d["risco"])
        if rk:
            nums.append(f"Raio-X jurídico: {rk}")
        if nums:
            md.append(" · ".join(nums))
        th = _theses(d["sc_json"]) if d.get("sc_json") else []
        if anon and th:                                     # tira o nome da empresa do texto da tese
            pats = [re.escape(d["name"])] + [re.escape(w) for w in d["name"].split()[:1] if len(w) >= 4]
            th = [re.sub("|".join(pats), names[d["id"]], t, flags=re.I) for t in th]
        md += [f"- {t}" for t in th]

    # 5) motivos de descarte
    md.append("## 5. Motivos de descarte")
    disc_all = [d for d in deals if d["stage"] == "descartado" and (_t(d["discard"].get("t")) or a) <= b]
    if not disc_all:
        md.append("Nenhuma empresa descartada até o fim do período.")
    else:
        cnt_all, cnt_per, cnt_from = {}, {}, {}
        for d in disc_all:
            lab = d["discard"].get("label") or "Motivo não informado"
            cnt_all[lab] = cnt_all.get(lab, 0) + 1
            if d in disc_period:
                cnt_per[lab] = cnt_per.get(lab, 0) + 1
            fr = LABEL.get(d["discard"].get("from") or "triagem", "Triagem")
            cnt_from[fr] = cnt_from.get(fr, 0) + 1
        mx = max(cnt_all.values())
        md.append(_bars([(k, v, mx, f"{_pct(v, len(disc_all))} · {cnt_per.get(k, 0)} no período")
                         for k, v in sorted(cnt_all.items(), key=lambda kv: -kv[1])]))
        md.append("Em que etapa as empresas saíram do funil: " +
                  " · ".join(f"**{k}** {v}" for k, v in sorted(cnt_from.items(), key=lambda kv: FUNNEL.index(
                      next(s for s, l in pipeline.STAGES if l == kv[0])))) + ".")

    # 6) origem
    md.append("## 6. Origem dos deals")
    by = {}
    for d in deals:
        k = d["origem_label"] or "Origem não informada"
        r = by.setdefault(k, [0, 0, 0])
        r[0] += 1
        r[1] += bool(d["reach"].get("nda"))
        r[2] += bool(d["reach"].get("loi"))
    md.append(_table(["Origem", "Empresas", "Chegaram a NDA ou além", "LOIs"],
                     [[k, v[0], f"{v[1]} ({_pct(v[1], v[0])})", v[2]] for k, v in sorted(by.items(), key=lambda kv: -kv[1][0])]))
    brokers = {}
    for d in deals:
        if d["broker"]:
            r = brokers.setdefault(d["broker"], [0, 0])
            r[0] += 1
            r[1] += bool(d["reach"].get("nda"))
    if brokers:
        md += ["### Brokers e quem indicou",
               _table(["Nome", "Empresas", "Chegaram a NDA ou além"],
                      [[k, v[0], v[1]] for k, v in sorted(brokers.items(), key=lambda kv: -kv[1][0])[:12]])]

    # 7) produção da equipe
    from . import home
    items = [i for i in home._collect() if _in(i["mtime"], a, b)]
    kinds = [("scorecard", "Scorecards + PIM"), ("raiox", "Raio-X Jurídico"), ("transacoes", "Transações comparáveis"),
             ("setor", "Estudos setoriais"), ("prospeccao", "Prospecções")]
    md.append("## 7. Produção da equipe no período")
    prod = [(lbl, sum(1 for i in items if i["kind"] == k)) for k, lbl in kinds]
    if not any(n for _, n in prod):
        md.append("Nenhum relatório gerado no período.")
    else:
        md.append(_table(["Relatório", "Quantidade"], [[l, n] for l, n in prod if n]))
        pessoas = {}
        for i in items:
            w = i.get("author") or i.get("host") or "Sem identificação"
            pessoas[w] = pessoas.get(w, 0) + 1
        if len(pessoas) > 1:
            md.append("Por pessoa: " + " · ".join(f"**{k}** {v}" for k, v in sorted(pessoas.items(), key=lambda kv: -kv[1])) + ".")

    md += ["---", "*Fonte: registro do pipeline e relatórios do MergeDesk. Números do período contam as empresas que "
                  "chegaram a cada etapa dentro das datas do relatório; o funil acumulado considera todo o histórico até a data final."
           + (" Os nomes das empresas foram substituídos por códigos." if anon else "") + "*"]
    return "\n\n".join(md), label


def generate(key: str, start: str = "", end: str = "", fund: str = "", anon: bool = False) -> dict:
    from .report import build_report
    md, label = build_markdown(key, start, end, fund, anon)
    title = (fund or "").strip() or "Pipeline de deals"
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = build_report(title, _dt.date.today().strftime("%d/%m/%Y"), md, "Relatorio_Pipeline", stamp,
                       eyebrow="Relatório do pipeline", subtitle=label, kind="pipeline",
                       extra_meta={"periodo": label, "anonimo": bool(anon)})
    out["label"] = label
    return out


# ------------------------------------------------------------------ relatório semanal ao cliente (sell-side)
_TIPO_ALIAS = {"estrategico": "Comprador estratégico", "consolidador": "Grupo consolidador", "fundo": "Fundo de PE",
               "outro": "Comprador"}


def _low1(s: str) -> str:
    """Minúscula só na 1ª letra, sem estragar sigla ("NDA assinado" fica, "Recebeu o CIM" vira "recebeu o CIM")."""
    return s if s[:2].isupper() else s[:1].lower() + s[1:]


def client_markdown(d: dict, days: int = 7, nomes: bool = False, proximos: bool = True, comentario: str = "",
                    now: _dt.datetime | None = None) -> tuple[str, str]:
    """Resumo do processo de venda para o dono da empresa: onde o processo está, o funil de compradores,
    o que aconteceu no período e os próximos passos. Sem notas internas e sem quem fez o quê na equipe.
    Sem `nomes`, os compradores aparecem por tipo (ex.: "Fundo de PE B"), como é praxe no sell-side."""
    from . import pipeline
    now = now or _dt.datetime.now()
    a = now - _dt.timedelta(days=days)
    label = f"{a.strftime('%d/%m')} a {now.strftime('%d/%m/%Y')}"
    st = dict(pipeline.SELL_STAGES)
    bst = dict(pipeline.BUYER_STATUS)
    buyers = d.get("buyers") or []
    alias, seen = {}, {}
    for b in sorted(buyers, key=lambda b: b.get("added") or ""):
        t = _TIPO_ALIAS.get(b.get("tipo"), "Comprador")
        seen[t] = seen.get(t, 0) + 1
        alias[b["id"]] = b["name"] if nomes and b.get("name") else f"{t} {chr(64 + seen[t]) if seen[t] <= 26 else seen[t]}"
    c = d.get("buyer_counts") or {}
    m = d.get("mandato") or {}
    inicio = _t(m.get("mandato_data")) or _t(d.get("first_seen"))
    dias = (now - inicio).days if inicio else None

    md = []
    if comentario.strip():
        md += ["## Mensagem do assessor", html.escape(comentario.strip()).replace("\n", "  \n")]
    md.append("## Onde o processo está")
    etapa = html.escape(st.get(d["stage"], d["stage"]))
    md.append(_kpis([("Etapa atual", f'<span style="font-size:13pt;line-height:1.2;display:block">{etapa}</span>'),
                     ("Compradores contatados", c.get("abordados", 0)),
                     ("NDAs assinados", c.get("nda", 0)),
                     ("Ofertas recebidas", c.get("ofertas", 0))]))
    linha = []
    if dias is not None:
        linha.append(f"Processo em andamento há **{_days(dias)}**.")
    if m.get("melhor_oferta"):
        linha.append(f"Melhor oferta até agora: **{_brl(m['melhor_oferta'])}**.")
    if linha:
        md.append(" ".join(linha))

    funil = [(bst["abordado"], c.get("abordados", 0)), (bst["nda"], c.get("nda", 0)),
             ("Receberam o CIM", sum(1 for b in buyers if b.get("status") in ("cim", "ioi", "bo"))),
             ("Ofertas indicativas", c.get("ofertas", 0)), ("Ofertas vinculantes", c.get("vinculantes", 0))]
    mx = max([n for _, n in funil] + [1])
    md += ["## Funil de compradores", _bars([(lbl, n, mx, "") for lbl, n in funil])]

    ev = []
    for s in d.get("stage_log") or []:
        t = _t(s.get("t"))
        if _in(t, a, now):
            ev.append((t, f"O processo avançou para **{html.escape(s['label'])}**."))
    for x in d.get("buyer_log") or []:
        t = _t(x.get("t"))
        if not _in(t, a, now) or x["bid"] not in alias:
            continue
        who = html.escape(alias[x["bid"]])
        if x["status"] in ("ioi", "bo") and x.get("valor"):
            ev.append((t, f"{who}: {_low1(bst[x['status']])} de **{_brl(int(x['valor']))}**."))
        elif x["status"] in ("desistiu", "descartado"):
            ev.append((t, f"{who} saiu do processo."))
        else:
            ev.append((t, f"{who}: {_low1(bst.get(x['status'], x['status']))}."))
    ev.sort(key=lambda e: e[0])
    md.append(f"## O que aconteceu ({html.escape(label)})")
    md.append("\n".join(f"- {t.strftime('%d/%m')} · {txt}" for t, txt in ev) if ev else
              "_Sem movimentações registradas no período. O processo segue nas conversas em andamento._")

    ativos = [b for b in buyers if b.get("status") not in ("lista", "desistiu", "descartado")]
    if ativos:
        rows = []
        for b in ativos:
            rows.append([_nw(alias[b["id"]]) if not nomes else _words(alias[b["id"]]), _nw(bst.get(b["status"], b["status"])),
                         _nw(_brl(int(b["valor"]))) if b.get("valor") and b["status"] in ("ioi", "bo") else "—"])
        md += ["## Compradores em conversa", _table(["Comprador", "Situação", "Oferta"], rows)]

    dc = d.get("doc_counts") or {}
    pend = [x for x in (d.get("docs") or []) if x.get("status") == "pendente"]
    if dc.get("total"):
        md.append("## Documentos do data room")
        md.append(f"**{dc.get('recebidos', 0)} de {dc['total']}** documentos recebidos."
                  + (" Para avançar com os compradores, ainda precisamos de:" if pend else " Lista completa, obrigado."))
        if pend:
            md.append("\n".join(f"- {html.escape(x['text'])} <span class=\"r-mut\">({html.escape(x.get('area') or '')})</span>"
                                for x in pend[:25]))

    if proximos:
        abertas = [t for t in (d.get("tasks") or []) if not t.get("done")]

        def _sem_nomes(txt: str) -> str:                   # tarefa é texto livre: troca o nome do comprador pelo apelido
            if nomes:
                return txt
            for b in sorted(buyers, key=lambda b: -len(b.get("name") or "")):
                nm = (b.get("name") or "").strip()
                base = re.sub(r"\s*\(.*?\)\s*$", "", nm).strip()       # "Pampa Capital (fictício)" -> "Pampa Capital"
                for x in {nm, base}:
                    if len(x) >= 3:
                        txt = re.sub(re.escape(x), alias[b["id"]], txt, flags=re.I)
            return txt
        if abertas:
            md.append("## Próximos passos")
            md.append("\n".join(f"- {html.escape(_sem_nomes(t['text']))}"
                                + (f" (até {_dt.date.fromisoformat(t['due']).strftime('%d/%m')})" if t.get("due") else "")
                                for t in abertas[:8]))
    md += ["---", "*Relatório confidencial, preparado pelo assessor para o acompanhamento do processo de venda."
                  + ("" if nomes else " Os compradores aparecem por tipo para preservar a confidencialidade do processo.") + "*"]
    return "\n\n".join(md), label


def generate_client(ref: str, days: int = 7, nomes: bool = False, proximos: bool = True, comentario: str = "") -> dict:
    from . import pipeline
    from .report import build_report
    d = pipeline.find(ref)
    if not d:
        raise ValueError("Mandato não encontrado.")
    if d.get("lado") != "venda":
        raise ValueError("O relatório ao cliente é dos mandatos de venda.")
    days = max(1, min(int(days or 7), 90))
    md, label = client_markdown(d, days, nomes, proximos, comentario)
    title = d.get("project") or d["name"]
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    from .util import sanitize_company
    out = build_report(title, _dt.date.today().strftime("%d/%m/%Y"), md, "Relatorio_Cliente_" + sanitize_company(title), stamp,
                       eyebrow="Relatório do processo de venda", subtitle=label, kind="pipeline",
                       extra_meta={"periodo": label, "cliente": True, "mandato": d["id"]},
                       preparado_por=config.load_config().get("boutique_nome", ""))
    out["label"] = label
    return out
