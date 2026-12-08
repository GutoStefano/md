"""Precedent (comparable) transactions for valuation by past multiples.

Input: a target company's CNPJ (optionally its name and Revenue/EBITDA).
The local Claude engine identifies the company's exact sector/activity, then
researches real M&A transactions of comparable companies (Brazil first, then
abroad if BR data is scarce), returning a structured JSON. The app then does
ALL the arithmetic (multiples, medians, implied valuation) deterministically in
Python — the model only supplies sourced facts, never computed numbers — and
renders a branded MergeDesk report plus an in-app table.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import statistics
import unicodedata
import uuid
from pathlib import Path

from . import config, claude_cli, ai
from .report import build_report
from .util import sanitize_company, region_to_uf

TX_TIMEOUT = 1500  # 25 min — research-heavy (company ID + peers + deals)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def normalize_cnpj(raw: str) -> str:
    return re.sub(r"\D", "", raw or "")


def format_cnpj(digits: str) -> str:
    d = normalize_cnpj(digits)
    if len(d) != 14:
        return digits
    return f"{d[0:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:14]}"


def to_float(x) -> float | None:
    """Coerce a number that may arrive as int/float/str (with R$, dots, commas)."""
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().lower()
    # unidade = a 1ª sequência de letras logo APÓS o número (ignora prefixo R$/US$);
    # sem acento p/ casar "milhões/bilhões" (o \b antigo não disparava após "õ/ã").
    sd = "".join(c for c in unicodedata.normalize("NFD", s)
                 if unicodedata.category(c) != "Mn")
    um = re.search(r"\d[\d.,\s]*([a-z]+)", sd)
    unit = um.group(1) if um else ""
    mult = 1.0
    if unit.startswith(("bilh", "bi", "bn")) or unit == "b":
        mult = 1e9
    elif unit.startswith(("milh", "mi", "mm")) or unit == "m":
        mult = 1e6
    s = re.sub(r"[^\d.,-]", "", s)
    if not s:
        return None
    # trata o separador decimal e milhares (1.234,56 · 1,234.56 · 1.000.000 · 1,000,000)
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):        # último separador = decimal
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if s.count(",") > 1 else s.replace(",", ".")
    elif s.count(".") > 1:                       # só pontos, vários → milhares
        s = s.replace(".", "")
    try:
        return float(s) * mult
    except ValueError:
        return None


def fmt_brl(v: float | None) -> str:
    if v is None:
        return "n.d."
    a = abs(v)
    if a >= 1e9:
        return f"R$ {v/1e9:.1f} bi".replace(".", ",")
    if a >= 1e6:
        return f"R$ {v/1e6:.0f} mi"
    if a >= 1e3:
        return f"R$ {v/1e3:.0f} mil"
    return f"R$ {v:.0f}"


def fmt_mult(v: float | None) -> str:
    if v is None:
        return "n.d."
    return f"{v:.1f}x".replace(".", ",")


def fmt_pct(v: float | None) -> str:
    if v is None:
        return "n.d."
    return f"{v:.0f}%"


# --------------------------------------------------------------------------- #
# prompt
# --------------------------------------------------------------------------- #
def _tx_prompt(cnpj_fmt: str, name_hint: str, date: str, fontes: str = "") -> str:
    name_line = (f"- Nome informado pelo usuário (ajuda na identificação): {name_hint}\n"
                 if name_hint else "")
    example = json.dumps({
        "target": {
            "cnpj": cnpj_fmt,
            "razao_social": "Razão social encontrada (ou null se não achar)",
            "nome_fantasia": "Nome fantasia ou null",
            "atividade": "Descrição clara do que a empresa faz",
            "cnae": "Código + descrição do CNAE principal, se achar",
            "setor": "Setor/segmento de mercado",
            "regiao": "UF / cidade / região, se achar",
            "found": True,
        },
        "transactions": [{
            "date": "2023-08",
            "target_name": "Empresa adquirida",
            "activity": "O que a adquirida faz (deve ser semelhante à empresa-alvo)",
            "acquirer": "Comprador",
            "country": "Brasil",
            "region": "SP",
            "stake_pct": 100,
            "ev_brl": 350000000,
            "ev_original": "R$ 350 mi (ou 'US$ 70m' se a fonte for em outra moeda)",
            "revenue_brl": 200000000,
            "ebitda_brl": 40000000,
            "ev_revenue": None,
            "ev_ebitda": 8.0,
            "advisor_sell": "Assessor financeiro do vendedor citado na fonte (banco/boutique de M&A) ou null",
            "advisor_buy": "Assessor financeiro do comprador citado na fonte ou null",
            "source_url": "https://… (link real da fonte que comprova a transação)",
            "source_name": "Valor Econômico",
        }],
        "listed_peers": ["TICK3", "TICK4"],
        "damodaran_industry": "Nome exato do setor na lista do Damodaran",
        "notes": "Observações de metodologia e limitações (cobertura, moeda, datas).",
        "confidence": "baixa",
    }, ensure_ascii=False, indent=2)

    return f"""Você é um analista de M&A de um fundo de investimento montando uma \
análise de TRANSAÇÕES PRECEDENTES (comparable/precedent transactions) para \
valuation por múltiplos passados.

EMPRESA-ALVO
- CNPJ: {cnpj_fmt}
{name_line}- Data da análise: {date}

OBJETIVO
1) Identifique a EMPRESA-ALVO pelo CNPJ: razão social, nome fantasia, CNAE/atividade \
principal, setor e região (UF). Use WebSearch e WebFetch (sites de consulta de CNPJ, \
ex.: receitaws, casadosdados, cnpj.biz, ou a própria empresa). Se o nome do usuário \
estiver acima, use-o para confirmar.
2) Determine a ATIVIDADE EXATA da empresa (o que ela faz de fato, não só o código).
3) Encontre as MELHORES TRANSAÇÕES COMPARÁVEIS possíveis: fusões/aquisições de \
empresas com atividade SEMELHANTE à da empresa-alvo.

REGRAS DE BUSCA (três regiões, SEMPRE as três)
- Pesquise transações de empresas com atividade SEMELHANTE em três frentes, para comparar os múltiplos:
  1) BRASIL: de 6 a 12 transações.
  2) AMÉRICAS fora do Brasil (Estados Unidos, Canadá, México, Chile, Colômbia, Peru, Argentina…): de 4 a 8.
  3) EUROPA: de 4 a 8.
- Lá fora os valores e múltiplos são divulgados com mais frequência (comunicados de empresas listadas, \
documentos à SEC, Reuters, Bloomberg, Financial Times, PE Hub, Mergermarket, sites de RI): priorize as \
transações que têm EV, EV/EBITDA ou EV/Receita. Pesquise em inglês e no idioma local quando ajudar.
- 'country' = país da empresa ADQUIRIDA, em português (ex.: "Brasil", "Estados Unidos", "Reino Unido", "Alemanha").
- Use de 12 a 24 buscas, de forma iterativa.

REGRAS ANTI-INVENÇÃO (CRÍTICAS — isto vira valuation, dado falso é perigoso)
- Inclua APENAS transações REAIS que você encontrou nas buscas, cada uma com \
'source_url' (link real que comprova). SEM fonte = NÃO inclua.
- NUNCA invente nomes de empresas, valores ou múltiplos. Se um campo não for \
divulgado/encontrado, use null. É normal a maioria dos valores ser "não divulgado".
- NÃO calcule médias nem medianas; NÃO arredonde múltiplos a esmo. Só preencha \
'ev_revenue'/'ev_ebitda' se a PRÓPRIA FONTE informar o múltiplo. O app calcula o \
resto a partir de ev_brl, revenue_brl e ebitda_brl.
- Valores em REAIS (BRL). Se a fonte for em outra moeda, registre o original em \
'ev_original' (ex.: "US$ 120m", "€ 80m") e converta uma estimativa em 'ev_brl' pelo câmbio da data \
da transação (sinalize em 'notes'). Os múltiplos não dependem da moeda.
- 'confidence' = sua avaliação honesta da qualidade/cobertura dos dados (alta/média/baixa).

ASSESSORES (quem intermediou cada transação)
- Para cada transação, procure quem ASSESSOROU o vendedor ('advisor_sell') e o comprador ('advisor_buy'): bancos de investimento e boutiques de M&A. A imprensa costuma citar ("assessorada pela…", "o BTG assessorou…", "sell-side advisor", "financial advisor").
- Registre só o NOME DA EMPRESA assessora (nunca nomes ou contatos de pessoas) e só se a fonte citar; senão, null. Escritórios de advocacia não entram aqui.

{fontes}

FORMATO E EXECUÇÃO
- Se a seção de fontes oficiais acima não existir, deixe 'listed_peers' como [] e 'damodaran_industry' como null.
- Use a ferramenta Write UMA vez para salvar 'transacoes.json' contendo APENAS um \
JSON válido (nada de texto fora do JSON), exatamente neste formato:
{example}
- Depois de escrever 'transacoes.json', ENCERRE. Não responda em texto solto."""


# --------------------------------------------------------------------------- #
# arithmetic (done in Python, never trusted to the model)
# --------------------------------------------------------------------------- #
REGIONS = ("Brasil", "Américas", "Europa", "Outros")
_AMERICAS = """estados unidos eua usa united states america canada mexico chile colombia peru argentina uruguai
uruguay paraguai paraguay bolivia equador ecuador venezuela costa rica panama guatemala porto rico puerto rico
republica dominicana honduras el salvador nicaragua jamaica"""
_EUROPA = """reino unido uk united kingdom inglaterra england escocia irlanda ireland alemanha germany franca france
italia italy espanha spain portugal holanda paises baixos netherlands belgica belgium suica switzerland austria
suecia sweden noruega norway dinamarca denmark finlandia finland polonia poland republica tcheca czech grecia
greece luxemburgo luxembourg hungria hungary romenia romania croacia eslovenia eslovaquia estonia letonia lituania
islandia malta chipre bulgaria servia ucrania europa europe"""


def _region(country: str) -> str:
    import unicodedata as _u
    c = "".join(ch for ch in _u.normalize("NFD", country or "") if _u.category(ch) != "Mn").lower().strip()
    if not c or c in ("n.d.", "nd"):
        return "Outros"
    if c.startswith("brasil") or c.startswith("brazil"):
        return "Brasil"
    if any(re.search(r"\b" + re.escape(w) + r"\b", c) for w in _AMERICAS.split()) or "america" in c:
        return "Américas"
    if any(re.search(r"\b" + re.escape(w) + r"\b", c) for w in _EUROPA.split()):
        return "Europa"
    return "Outros"


_CUR = r"(?:US\$|R\$|C\$|A\$|HK\$|S\$|NZ\$|MX\$|£|€|¥|CHF|[A-Z]{3})"
_EV_ORIG = re.compile(_CUR + r"\s?[\d][\d.,]*\s*(?:bilh(?:ão|ões)|milh(?:ão|ões)|billion|million|bi|mi|mil|bn|mn|tn|m|b|k)?\b", re.I)


def _ev_orig_short(s) -> str:
    """Só o valor na moeda de origem ("£ 1,24 bi"), sem as notas que a IA às vezes põe junto
    ("(valor de equity; 1.925 p/ação)"): a nota quebrava a coluna EV do relatório em várias linhas."""
    s = " ".join(str(s or "").split())
    if not s:
        return ""
    m = _EV_ORIG.search(s)
    if m:
        return m.group(0).strip()
    s = re.split(r"[(;]", s)[0].strip()
    return s if len(s) <= 18 and s.lower() not in ("n.d.", "nd", "n/d", "-") else ""


def _enrich(tx: dict) -> dict:
    ev = to_float(tx.get("ev_brl"))
    rev = to_float(tx.get("revenue_brl"))
    eb = to_float(tx.get("ebitda_brl"))
    ev_rev = to_float(tx.get("ev_revenue"))
    ev_eb = to_float(tx.get("ev_ebitda"))
    # compute from absolutes when the source did not state the multiple
    if ev_rev is None and ev and rev and rev > 0:
        ev_rev = round(ev / rev, 2)
    if ev_eb is None and ev and eb and eb > 0:
        ev_eb = round(ev / eb, 1)
    return {
        "date": tx.get("date") or "n.d.",
        "target_name": tx.get("target_name") or "n.d.",
        "activity": tx.get("activity") or "",
        "acquirer": tx.get("acquirer") or "n.d.",
        "country": tx.get("country") or "n.d.",
        "region": tx.get("region") or "",
        "region_group": _region(tx.get("country") or ""),
        "stake_pct": to_float(tx.get("stake_pct")),
        "ev_brl": ev,
        "ev_original": _ev_orig_short(tx.get("ev_original")),
        "revenue_brl": rev,
        "ebitda_brl": eb,
        "ev_revenue": ev_rev,
        "ev_ebitda": ev_eb,
        "advisor_sell": (tx.get("advisor_sell") or "").strip(),
        "advisor_buy": (tx.get("advisor_buy") or "").strip(),
        "source_url": tx.get("source_url") or "",
        "source_name": tx.get("source_name") or "",
    }


def _advisors(txs: list[dict]) -> list[dict]:
    """Assessores que mais aparecem nas transações do setor (contato natural para quem usa o app)."""
    seen: dict[str, dict] = {}
    for t in txs:
        for side, lbl in (("advisor_sell", "vendedor"), ("advisor_buy", "comprador")):
            for name in re.split(r"\s*(?:;|/|,| e )\s*", t.get(side) or ""):
                name = name.strip(" .")
                if len(name) < 2 or name.lower() in ("n.d.", "nd", "null", "none"):
                    continue
                k = name.lower()
                a = seen.setdefault(k, {"name": name, "n": 0, "sides": set(), "deals": []})
                a["n"] += 1; a["sides"].add(lbl)
                a["deals"].append(t.get("target_name") or "n.d.")
    out = [{"name": a["name"], "n": a["n"], "sides": sorted(a["sides"]), "deals": a["deals"]} for a in seen.values()]
    return sorted(out, key=lambda a: (-a["n"], a["name"].lower()))


def _stats(vals: list[float]) -> dict | None:
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {"n": len(vals), "median": round(statistics.median(vals), 2),
            "mean": round(statistics.fmean(vals), 2),
            "min": round(min(vals), 2), "max": round(max(vals), 2)}


def _summarize(txs: list[dict], tgt_rev, tgt_eb) -> dict:
    s_rev = _stats([t["ev_revenue"] for t in txs])
    s_eb = _stats([t["ev_ebitda"] for t in txs])
    implied = {}
    if tgt_eb and s_eb:
        implied["ev_ebitda"] = {"metric": tgt_eb, "multiple": s_eb["median"],
                                "ev": round(s_eb["median"] * tgt_eb)}
    if tgt_rev and s_rev:
        implied["ev_revenue"] = {"metric": tgt_rev, "multiple": s_rev["median"],
                                 "ev": round(s_rev["median"] * tgt_rev)}
    by_region = {}
    for g in REGIONS:
        sub = [t for t in txs if t.get("region_group", _region(t.get("country", ""))) == g]
        if not sub:
            continue
        r_eb = _stats([t["ev_ebitda"] for t in sub])
        r_rev = _stats([t["ev_revenue"] for t in sub])
        by_region[g] = {"n_tx": len(sub), "ev_ebitda": r_eb, "ev_revenue": r_rev,
                        "implied_ev_ebitda": round(r_eb["median"] * tgt_eb) if tgt_eb and r_eb else None,
                        "implied_ev_revenue": round(r_rev["median"] * tgt_rev) if tgt_rev and r_rev else None}
    return {"ev_revenue": s_rev, "ev_ebitda": s_eb, "implied": implied, "by_region": by_region}


# --------------------------------------------------------------------------- #
# markdown report (deterministic, for the branded PDF)
# --------------------------------------------------------------------------- #
def _build_md(target: dict, txs: list[dict], summ: dict, date: str,
              tgt_rev, tgt_eb, confidence: str, notes: str, market: dict | None = None) -> str:
    L: list[str] = []
    razao = target.get("razao_social") or "Empresa não identificada"
    L.append(f"## 1. Empresa-alvo\n")
    L.append(f"- **Razão social:** {razao}")
    if target.get("nome_fantasia"):
        L.append(f"- **Nome fantasia:** {target['nome_fantasia']}")
    L.append(f"- **CNPJ:** {target.get('cnpj','')}")
    if target.get("atividade"):
        L.append(f"- **Atividade:** {target['atividade']}")
    if target.get("cnae"):
        L.append(f"- **CNAE:** {target['cnae']}")
    if target.get("setor"):
        L.append(f"- **Setor:** {target['setor']}")
    if target.get("regiao"):
        L.append(f"- **Região:** {target['regiao']}")
    L.append(f"- **Confiança dos dados:** {confidence or 'n.d.'}")
    L.append("")

    L.append("## 2. Transações comparáveis\n")
    if not txs:
        L.append("_Nenhuma transação comparável com fonte pública foi encontrada._\n")
    else:
        i = 0
        for g in REGIONS:
            sub = [t for t in txs if t.get("region_group") == g]
            if not sub:
                continue
            L.append(f"### {g} · {len(sub)} transaç{'ão' if len(sub) == 1 else 'ões'}\n")
            L.append("| # | Data | Empresa adquirida | Atividade | Adquirente | País | EV | EV/Rec | EV/EBITDA | Fonte |")
            L.append("|---|------|-------------------|-----------|------------|------|---:|------:|--------:|-------|")
            for t in sub:
                i += 1
                reg = t["country"] + (f" / {t['region']}" if t["region"] else "")
                src = (f"[{t['source_name'] or 'link'}]({t['source_url']})"
                       if t["source_url"] else "n.d.")
                ev = fmt_brl(t["ev_brl"]) + (f'<br><span class="sub">{t["ev_original"]}</span>' if t["ev_original"] and g != "Brasil" else "")
                L.append(
                    f"| {i} | <span class=\"nw\">{t['date']}</span> | {t['target_name']} | {t['activity'][:45]} | "
                    f"{t['acquirer']} | {reg} | {ev} | "
                    f"{fmt_mult(t['ev_revenue'])} | {fmt_mult(t['ev_ebitda'])} | {src} |")
            L.append("")

    L.append("## 3. Síntese de múltiplos\n")
    L.append("| Múltiplo | n | Mediana | Média | Mín | Máx |")
    L.append("|----------|--:|--------:|------:|----:|----:|")
    for key, lbl in (("ev_ebitda", "EV / EBITDA"), ("ev_revenue", "EV / Receita")):
        s = summ.get(key)
        if s:
            L.append(f"| {lbl} | {s['n']} | {fmt_mult(s['median'])} | {fmt_mult(s['mean'])} "
                     f"| {fmt_mult(s['min'])} | {fmt_mult(s['max'])} |")
        else:
            L.append(f"| {lbl} | 0 | n.d. | n.d. | n.d. | n.d. |")
    L.append("")

    byr = summ.get("by_region") or {}
    dm = (market or {}).get("damodaran")
    if byr or dm:
        L.append("### Comparação por região\n")
        L.append("| Região | Transações | Mediana EV/EBITDA (n) | Mediana EV/Receita (n) | EV implícito (EV/EBITDA) |")
        L.append("|--------|-----------:|----------------------:|-----------------------:|-------------------------:|")
        for g in REGIONS:
            r = byr.get(g)
            if not r:
                continue
            eb, rv = r.get("ev_ebitda"), r.get("ev_revenue")
            L.append(f"| {g} | {r['n_tx']} | {fmt_mult(eb['median']) + ' (' + str(eb['n']) + ')' if eb else 'n.d.'} | "
                     f"{fmt_mult(rv['median']) + ' (' + str(rv['n']) + ')' if rv else 'n.d.'} | "
                     f"{fmt_brl(r['implied_ev_ebitda']) if r.get('implied_ev_ebitda') else 'n.d.'} |")
        if dm:
            for k, lbl in (("em", "mercados emergentes"), ("us", "EUA"), ("eu", "Europa"), ("gl", "global")):
                e, v = dm.get("ev_ebitda_" + k), dm.get("ev_receita_" + k)
                if e is None and v is None:
                    continue
                L.append(f"| _Damodaran · {lbl}_ | | {fmt_mult(e)} | {fmt_mult(v)} | "
                         f"{fmt_brl(round(e * tgt_eb)) if e and tgt_eb else 'n.d.'} |")
        L.append("")
        if dm:
            L.append(f"_Linhas do Damodaran (NYU, {dm.get('data') or 'n.d.'}): médias de empresas listadas do setor "
                     f"\"{dm['name']}\", como referência; não são transações._\n")

    imp = summ.get("implied", {})
    if imp:
        L.append("## 4. Valuation implícito da empresa-alvo\n")
        L.append("Aplicando a **mediana** dos múltiplos das transações às métricas informadas:\n")
        L.append("| Base | Métrica do alvo | Mediana | EV implícito |")
        L.append("|------|----------------:|--------:|-------------:|")
        if "ev_ebitda" in imp:
            d = imp["ev_ebitda"]
            L.append(f"| EV/EBITDA | {fmt_brl(d['metric'])} | {fmt_mult(d['multiple'])} | "
                     f"**{fmt_brl(d['ev'])}** |")
        if "ev_revenue" in imp:
            d = imp["ev_revenue"]
            L.append(f"| EV/Receita | {fmt_brl(d['metric'])} | {fmt_mult(d['multiple'])} | "
                     f"**{fmt_brl(d['ev'])}** |")
        if "listadas_ev_ebitda" in imp:
            d = imp["listadas_ev_ebitda"]
            L.append(f"| EV/EBITDA das listadas* | {fmt_brl(d['metric'])} | {fmt_mult(d['multiple'])} | "
                     f"{fmt_brl(d['ev'])} |")
        L.append("")
        if "listadas_ev_ebitda" in imp:
            L.append("\\* Empresas de capital aberto costumam valer mais que fechadas: aplique o desconto de "
                     "liquidez e de porte que usar na sua tese.\n")
        sec = "5"
    else:
        L.append("> Informe a Receita e/ou o EBITDA da empresa-alvo para calcular o "
                 "EV implícito pela mediana dos múltiplos.\n")
        sec = "4"

    if market and market.get("rows"):
        L.append(f"## {sec}. Múltiplos de mercado\n")
        rows = market.get("rows") or []
        if rows:
            L.append(f"Empresas listadas comparáveis, com balanço anual da CVM e cotação da B3 de "
                     f"{market.get('cotacao') or 'n.d.'}:\n")
            L.append("| Empresa | Ticker | Ano | Receita | EBITDA | Valor de mercado | EV | EV/EBITDA | EV/Receita |")
            L.append("|---------|--------|----:|--------:|-------:|-----------------:|---:|----------:|-----------:|")
            for r in rows:
                L.append(f"| {r['nome']} | {'/'.join(r['tickers'][:2])} | {r.get('ano', '')} | {fmt_brl(r['receita'])} | "
                         f"{fmt_brl(r['ebitda'])} | {fmt_brl(r['mcap'])} | {fmt_brl(r['ev'])} | "
                         f"{fmt_mult(r.get('ev_ebitda'))} | {fmt_mult(r.get('ev_receita'))} |")
            for key, lbl in (("ev_ebitda", "EV/EBITDA"), ("ev_receita", "EV/Receita")):
                st = market.get(key)
                if st:
                    L.append(f"| **Mediana {lbl}** | | | | | | | "
                             f"{'**' + fmt_mult(st['median']) + '**' if key == 'ev_ebitda' else ''} | "
                             f"{'**' + fmt_mult(st['median']) + '**' if key == 'ev_receita' else ''} |")
            L.append("")
        sec = str(int(sec) + 1)

    advs = _advisors(txs)
    if advs:
        L.append(f"## {sec}. Assessores das transações\n")
        L.append("Bancos e boutiques de M&A citados nas fontes como assessores, do mais para o menos ativo no setor:\n")
        L.append("| Assessor | Transações | Lado | Empresas |")
        L.append("|----------|-----------:|------|----------|")
        for a in advs:
            L.append(f"| {a['name']} | {a['n']} | {', '.join(a['sides'])} | {'; '.join(a['deals'])[:90]} |")
        L.append("")
        sec = str(int(sec) + 1)

    L.append(f"## {sec}. Metodologia e limitações\n")
    if notes:
        L.append(notes + "\n")
    L.append(
        "Transações precedentes de empresas privadas no Brasil raramente têm valores "
        "divulgados; esta lista reúne apenas transações com fonte pública. Campos não "
        "divulgados aparecem como **n.d.**. Os múltiplos foram calculados pelo MergeDesk a "
        "partir dos valores divulgados (EV, receita, EBITDA) ou reproduzidos da fonte "
        "quando esta os informava. **Confirme cada dado na fonte antes de usar em "
        "decisão de investimento.**")
    return "\n".join(L)


# --------------------------------------------------------------------------- #
# main entry
# --------------------------------------------------------------------------- #
def run_transactions(cnpj: str, name_hint: str, revenue, ebitda, prog) -> dict:
    digits = normalize_cnpj(cnpj)
    if len(digits) != 14:
        raise RuntimeError("Informe um CNPJ válido (14 dígitos).")
    cnpj_fmt = format_cnpj(digits)
    tgt_rev = to_float(revenue)
    tgt_eb = to_float(ebitda)

    wd = config.UPLOADS_DIR / ("tx_" + uuid.uuid4().hex[:10])
    wd.mkdir(parents=True, exist_ok=True)
    date = _dt.datetime.now().strftime("%d/%m/%Y")

    prog.stage("Consultando a Receita Federal…", 2, 5)
    from . import pubdata
    rfb = pubdata.cnpj(digits)
    name = (name_hint or "").strip() or (rfb.get("razao_social") if rfb else "")

    sel = None
    try:
        from . import txbase
        b = txbase.load()
        if b:
            sel = txbase.select(b, (rfb or {}).get("cnae_cod") or "", (rfb or {}).get("cnae") or name, "")
    except Exception:
        sel = None

    prog.stage("Identificando a empresa e buscando transações…", 5, 8)
    prompt = _tx_prompt(cnpj_fmt, name, date, txbase.prompt_block(sel) if sel else "")
    if rfb:
        prompt = pubdata.rfb_brief(rfb) + "\n\n" + prompt
    file_text, last_result, searches = ai.engine_run(
        str(wd), prompt, "transacoes.json", prog, timeout=TX_TIMEOUT,
        write_label="Montando a tabela…", effort="medium")

    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    if not data:
        raise RuntimeError("Não consegui montar a tabela de transações. "
                           f"Detalhe: {(last_result or '')[:200] or 'sem saída'}")

    target = data.get("target", {}) or {}
    target.setdefault("cnpj", cnpj_fmt)
    txs = [_enrich(t) for t in (data.get("transactions") or [])]
    summ = _summarize(txs, tgt_rev, tgt_eb)
    market = None
    if sel:
        try:
            market = txbase.resolve(sel, data.get("listed_peers"), data.get("damodaran_industry"))
        except Exception:
            market = None
    if market and tgt_eb and market.get("ev_ebitda"):
        summ["implied"]["listadas_ev_ebitda"] = {"metric": tgt_eb, "multiple": market["ev_ebitda"]["median"],
                                                 "ev": round(market["ev_ebitda"]["median"] * tgt_eb)}
    confidence = data.get("confidence", "")
    notes = data.get("notes", "")

    prog.stage("Montando o relatório…", 95, 99)
    md = _build_md(target, txs, summ, date, tgt_rev, tgt_eb, confidence, notes, market)
    title = target.get("razao_social") or target.get("nome_fantasia") or cnpj_fmt
    base = sanitize_company(title)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = build_report(title, date, md, base, stamp,
                       eyebrow="Transações Comparáveis",
                       subtitle="Valuation por múltiplos precedentes · BRL",
                       kind="transacoes",
                       extra_meta={"uf": region_to_uf(target.get("regiao", "")),
                                   "setor_alvo": target.get("setor", ""),
                                   "receita_alvo": tgt_rev,
                                   "ebitda_alvo": tgt_eb,
                                   "cnpj": digits})                             # liga à pasta do deal

    out.update({
        "searches": searches,
        "n_transactions": len(txs),
        "target_name": title,
        "data": {"target": target, "transactions": txs, "summary": summ, "advisors": _advisors(txs), "market": market,
                 "confidence": confidence, "notes": notes,
                 "target_revenue": tgt_rev, "target_ebitda": tgt_eb},
    })
    return out
