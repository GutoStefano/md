"""Tese do fundo (Config › Tese do fundo): os limites, a régua dos critérios e os deal-breakers que TODA análise usa.

Um único lugar decide os números do Scorecard: a rubrica que a IA segue (prompts), os deal-breakers conferidos
(scoring; desde dez/2026 o app não decide PASS / FURTHER EXPLORE, a decisão é humana: app/decisao.py), os rótulos
("EBITDA margin > 15%") e o teto de EV. Os padrões são os de search fund. A régua do fundo (`reguas`, dez/2026) troca a
regra padrão dos critérios de julgamento (ex.: o que este fundo chama de mercado fragmentado).

Cada análise guarda a tese usada em `_meta.tese` (o relatório continua coerente mesmo se a tese
mudar depois).

Várias teses (25/11/2026): o fundo pode guardar teses com nome (ex.: "Tese de SaaS", "Tese de Indústria"). A ativa
fica em config["tese"], como sempre (todo o app continua lendo current()); a lista fica em config["teses"]. Uma análise
pode rodar com outra tese sem mudar a ativa: o job fixa a tese da thread com usando().

Múltiplo por tese (dez/2026): cada tese tem o seu múltiplo EV/EBITDA (`ev_multiple`; SaaS 6x, indústria 5x). Antes era
um só para o fundo (config["ev_multiple"]); as teses salvas antes herdam esse valor. A análise guarda o id da tese em
`_meta.tese_id`, e o painel Início e o pipeline recalculam o EV com o múltiplo de hoje da tese de cada análise.
"""
from __future__ import annotations

import copy
import math
import re
import secrets
import threading
from contextlib import contextmanager

MAX_TESES = 12
_RX_ID_TESE = re.compile(r"^t_[a-z0-9]{2,16}$")
_TL = threading.local()                     # tese fixada para a tarefa que roda nesta thread (ver usando)

# critérios de julgamento (sem número da tese): o fundo pode escrever a própria régua, que vale no lugar da padrão
REGUA_CRITERIOS = ["fragmented_market", "decentralized", "acyclical", "defensible", "mission_critical",
                   "low_supplier_reliance", "competitive_advantage", "easy_to_operate", "high_switching_cost",
                   "clear_growth_path"]
MAX_REGUA = 300

# critérios que o próprio usuário cria, além dos 20 fixos: números com limite (CAC, LTV/CAC, payback...) ou perguntas de
# sim ou não respondidas pela IA ("É defensável?", "O fundador fica na transição?")
MAX_PROPRIOS = 10
MAX_NOME_PROPRIO = 60
MAX_COMO_PROPRIO = 300
_RX_ID_PROPRIO = re.compile(r"^cl_[a-z0-9]{1,12}$")

# deal-breakers: chave em pass_flags -> (rótulo, critério do Scorecard que vira N quando a flag é True)
FLAGS = {
    "high_customer_concentration": "low_customer_conc",
    "ebitda_margin_below_15": "ebitda_margin",
    "market_not_fragmented": "fragmented_market",
    "high_capex": "low_capex",
    "growth_below_7": None,
    "out_of_size": None,           # fora da faixa de porte da tese (opcional)
    "excluded_sector": None,       # setor que o fundo não investe (opcional)
    "out_of_region": None,         # fora das UFs de interesse (opcional)
}
CORE_FLAGS = ["high_customer_concentration", "ebitda_margin_below_15", "market_not_fragmented",
              "high_capex", "growth_below_7"]
EXTRA_FLAGS = ["out_of_size", "excluded_sector", "out_of_region"]

UFS = ["AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR",
       "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"]

DEFAULT = {
    "nome": "",                    # nome dado pelo fundo (ex.: "Tese de SaaS"); vazio = a tese principal
    "perfil": "search_fund",
    "ev_multiple": 5.0,            # múltiplo EV/EBITDA desta tese (SaaS 6x, indústria 5x...): EV = EBITDA x múltiplo
    # limites dos critérios do Scorecard
    "ev_max_mm": 100.0,            # Enterprise Value < R$ X mi
    "margin_min": 15.0,            # EBITDA margin > X%
    "rev_growth_min": 10.0,        # Rev. Growth > X%
    "industry_growth_min": 10.0,   # Industry Growth > X%
    "leverage_max": 2.0,           # Dívida líquida / EBITDA < X
    "customer_conc_max": 25.0,     # maior cliente < X% da receita
    "capex_max": 5.0,              # CapEx < X% da receita
    "recurring_min": 60.0,         # receita recorrente > X%
    "profitable_years": 3,         # lucro em cada um dos últimos N anos
    "custom_limits": [],           # limites próprios: {id, nome, op (max|min), valor, unidade, como}
    "reguas": {},                  # régua do fundo nos critérios de julgamento: {critério: texto} (vazio = regra padrão)
    # deal-breakers
    "growth_floor": 7.0,           # crescimento da empresa < X% a.a. é deal-breaker
    "flags_on": {k: True for k in CORE_FLAGS} | {k: False for k in EXTRA_FLAGS},
    "flags_to_pass": 2,            # alerta no relatório a partir de N deal-breakers acionados (não decide nada)
    # faixa de porte (0 = sem limite), setores e região
    "revenue_min_mm": 0.0, "revenue_max_mm": 0.0,
    "ebitda_min_mm": 0.0, "ebitda_max_mm": 0.0,
    "sectors_excluded": "",
    "sectors_preferred": "",
    "ufs": [],                     # vazio = Brasil todo
    "notes": "",                   # tese em texto livre (vai para a IA como contexto)
    "prospeccao": {},              # filtros da Prospecção salvos nesta tese (vazio: estados e faturamento do foco)
}

PERFIS = {
    "search_fund": {"nome": "Search fund", "v": {}},
    "private_equity": {"nome": "Private equity", "v": {
        "ev_max_mm": 500.0, "margin_min": 12.0, "rev_growth_min": 8.0, "industry_growth_min": 6.0, "leverage_max": 3.0,
        "customer_conc_max": 20.0, "capex_max": 10.0, "recurring_min": 40.0, "growth_floor": 5.0, "flags_to_pass": 2,
        "revenue_min_mm": 50.0, "ebitda_min_mm": 10.0}},
    "growth": {"nome": "Growth / family office", "v": {
        "ev_max_mm": 300.0, "margin_min": 8.0, "rev_growth_min": 20.0, "industry_growth_min": 10.0, "leverage_max": 2.5,
        "customer_conc_max": 25.0, "capex_max": 8.0, "recurring_min": 50.0, "growth_floor": 15.0, "flags_to_pass": 2,
        "flags_on": {"high_customer_concentration": True, "ebitda_margin_below_15": False, "market_not_fragmented": False,
                     "high_capex": True, "growth_below_7": True}}},
    "custom": {"nome": "Personalizado", "v": {}},
}

# limites aceitos em cada campo numérico: (mín, máx)
LIMITS = {
    "ev_multiple": (1, 30),
    "ev_max_mm": (1, 100000), "margin_min": (-50, 90), "rev_growth_min": (-50, 300), "industry_growth_min": (-50, 300),
    "leverage_max": (0, 20), "customer_conc_max": (1, 100), "capex_max": (0, 100), "recurring_min": (0, 100),
    "profitable_years": (1, 5), "growth_floor": (-50, 300), "flags_to_pass": (1, 8 + MAX_PROPRIOS),
    "revenue_min_mm": (0, 1000000), "revenue_max_mm": (0, 1000000), "ebitda_min_mm": (0, 100000), "ebitda_max_mm": (0, 100000),
}


def preset(perfil: str) -> dict:
    t = copy.deepcopy(DEFAULT)
    p = PERFIS.get(perfil) or PERFIS["search_fund"]
    for k, v in copy.deepcopy(p["v"]).items():
        if k == "flags_on":
            t["flags_on"].update(v)
        else:
            t[k] = v
    t["perfil"] = perfil if perfil in PERFIS else "search_fund"
    return t


def _numero(v) -> float:
    """"15%", "2,5x", "R$ 1.500" -> número. Levanta TypeError ou ValueError se não for um número."""
    if isinstance(v, bool):
        raise TypeError("booleano não é número")
    if isinstance(v, str):
        s = v.replace("%", "").replace("x", "").replace("X", "").replace("US$", "").replace("R$", "").strip()
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):    # "1.500" = mil e quinhentos
            s = s.replace(".", "")
        x = float(s)
    else:
        x = float(v)
    if not math.isfinite(x):
        raise ValueError("número inválido")
    return x


def _num(v, k):
    try:
        x = _numero(v)
    except (TypeError, ValueError):
        raise ValueError(f"Valor inválido em {k}.")
    lo, hi = LIMITS[k]
    if not lo <= x <= hi:
        raise ValueError(f"{LABELS.get(k, k)}: use um valor entre {lo:g} e {hi:g}.")
    return int(round(x)) if k in ("profitable_years", "flags_to_pass") else round(x, 2)


LABELS = {
    "ev_multiple": "Múltiplo de EV/EBITDA",
    "ev_max_mm": "Teto de Enterprise Value", "margin_min": "Margem EBITDA mínima", "rev_growth_min": "Crescimento de receita",
    "industry_growth_min": "Crescimento do setor", "leverage_max": "Alavancagem máxima", "customer_conc_max": "Concentração do maior cliente",
    "capex_max": "CapEx máximo", "recurring_min": "Receita recorrente mínima", "profitable_years": "Anos de lucro",
    "growth_floor": "Crescimento mínimo (deal-breaker)", "flags_to_pass": "Deal-breakers para PASS",
    "revenue_min_mm": "Receita mínima", "revenue_max_mm": "Receita máxima", "ebitda_min_mm": "EBITDA mínimo", "ebitda_max_mm": "EBITDA máximo",
}


def _texto_curto(v, n: int) -> str:
    s = "".join(ch for ch in str("" if v is None else v) if ch.isprintable() or ch.isspace())
    return " ".join(s.split())[:n].strip()


# Limites próprios: o tipo diz como o número é lido (e o que a IA deve devolver); o período diz de quando é o dado.
TIPOS_PROPRIOS = {"pct": "Percentual (%)", "moeda": "Valor em dinheiro", "multiplo": "Múltiplo (x)", "numero": "Quantidade",
                  "prazo": "Prazo (tempo)", "simnao": "Pergunta de sim ou não"}
UNIDADES_MOEDA = {"R$": "R$", "R$ mil": "R$ mil", "R$ mi": "R$ milhões", "R$ bi": "R$ bilhões",
                  "US$": "US$", "US$ mil": "US$ mil", "US$ mi": "US$ milhões"}
UNIDADES_PRAZO = ("dias", "meses", "anos")
PERIODOS = {"": "o dado mais recente do material", "ultimo_ano": "último ano fiscal", "ltm": "últimos 12 meses (LTM)",
            "media_3a": "média dos últimos 3 anos", "proximo_ano": "projeção do próximo ano", "atual": "posição atual (hoje)"}
_PERIODO_CURTO = {"ultimo_ano": "último ano", "ltm": "LTM", "media_3a": "média 3 anos", "proximo_ano": "próximo ano", "atual": "hoje"}
# Critérios prontos (Config › Tese do fundo › Adicionar critério): os mais usados em análise de empresas, para o
# usuário partir deles e ajustar. Os números são referências comuns de mercado, não regra (a tela diz isso).
# valor None = o usuário digita (CAC, ticket e receita por funcionário dependem demais do negócio).
CRITERIOS_PRONTOS = [
    ("Perguntas de sim ou não", [
        {"nome": "O fundador fica na transição?", "tipo": "simnao", "valor": True,
         "como": "o fundador ou o principal executivo aceita ficar pelo menos 12 meses depois da venda para passar a operação"},
        {"nome": "A operação depende do dono?", "tipo": "simnao", "valor": False,
         "como": "clientes, vendas ou decisões técnicas passam pelo dono; sem ele, a empresa para"},
        {"nome": "Tem segunda linha de gestão?", "tipo": "simnao", "valor": True,
         "como": "há gerentes que tocam vendas, operação e financeiro sem depender do dono"},
        {"nome": "Tem auditoria externa?", "tipo": "simnao", "valor": True,
         "como": "balanço auditado por empresa independente nos dois últimos anos"},
        {"nome": "A contabilidade é confiável?", "tipo": "simnao", "valor": True,
         "como": "DRE e balanço mensais e conciliados, sem caixa paralelo; os números do material batem com os contábeis"},
        {"nome": "Tem passivos relevantes?", "tipo": "simnao", "valor": False,
         "como": "processos trabalhistas, fiscais ou ambientais, ou dívidas fora do balanço, citados no material ou em fonte pública"},
        {"nome": "Tem contratos de longo prazo?", "tipo": "simnao", "valor": True,
         "como": "a maior parte da receita vem de contratos com prazo de 12 meses ou mais"},
        {"nome": "Dá para fazer buy and build?", "tipo": "simnao", "valor": True,
         "como": "há empresas menores do mesmo nicho para comprar e somar a esta, que vira a plataforma"},
        {"nome": "Depende de regra ou subsídio do governo?", "tipo": "simnao", "valor": False,
         "como": "a receita depende de uma regra, licença, benefício fiscal ou contrato público que pode mudar"},
        {"nome": "Tem risco ESG relevante?", "tipo": "simnao", "valor": False,
         "como": "risco ambiental, trabalhista ou de governança que afasta investidores, bancos ou grandes clientes"},
    ]),
    ("SaaS e recorrência", [
        {"nome": "CAC", "tipo": "moeda", "op": "max", "valor": None, "unidade": "R$ mil", "periodo": "ultimo_ano",
         "como": "despesas de vendas e marketing do ano ÷ clientes novos no ano"},
        {"nome": "LTV/CAC", "tipo": "multiplo", "op": "min", "valor": 3, "periodo": "ultimo_ano",
         "como": "margem bruta anual por cliente × tempo médio de vida do cliente (anos) ÷ CAC"},
        {"nome": "Payback do CAC", "tipo": "prazo", "op": "max", "valor": 12, "unidade": "meses", "periodo": "ultimo_ano",
         "como": "meses de margem bruta de um cliente novo para pagar o CAC"},
        {"nome": "Churn de receita", "tipo": "pct", "op": "max", "valor": 10, "periodo": "ltm",
         "como": "receita recorrente perdida com cancelamentos e reduções em 12 meses ÷ receita recorrente do início do período"},
        {"nome": "Retenção líquida (NRR)", "tipo": "pct", "op": "min", "valor": 100, "periodo": "ltm",
         "como": "receita recorrente hoje dos clientes de 12 meses atrás ÷ receita recorrente deles naquela data"},
        {"nome": "Regra dos 40", "tipo": "pct", "op": "min", "valor": 40, "periodo": "ultimo_ano",
         "como": "crescimento da receita no ano (%) + margem EBITDA (%)"},
        {"nome": "Crescimento do ARR", "tipo": "pct", "op": "min", "valor": 20, "periodo": "ltm",
         "como": "receita recorrente anualizada (ARR) de hoje ÷ ARR de 12 meses atrás − 1"},
    ]),
    ("Rentabilidade e caixa", [
        {"nome": "Margem bruta", "tipo": "pct", "op": "min", "valor": 40, "periodo": "ultimo_ano",
         "como": "lucro bruto ÷ receita líquida"},
        {"nome": "Conversão de caixa", "tipo": "pct", "op": "min", "valor": 70, "periodo": "ultimo_ano",
         "como": "(EBITDA − CapEx − aumento do capital de giro) ÷ EBITDA"},
        {"nome": "ROIC", "tipo": "pct", "op": "min", "valor": 15, "periodo": "ultimo_ano",
         "como": "EBIT × (1 − 34%) ÷ (patrimônio líquido + dívida líquida)"},
        {"nome": "Crescimento do EBITDA", "tipo": "pct", "op": "min", "valor": 10, "periodo": "media_3a",
         "como": "crescimento médio anual do EBITDA nos últimos 3 anos (CAGR)"},
        {"nome": "Receita por funcionário", "tipo": "moeda", "op": "min", "valor": None, "unidade": "R$ mil", "periodo": "ultimo_ano",
         "como": "receita líquida do ano ÷ número médio de funcionários"},
    ]),
    ("Balanço e capital de giro", [
        {"nome": "Capital de giro", "tipo": "pct", "op": "max", "valor": 20, "periodo": "ultimo_ano",
         "como": "(contas a receber + estoques − fornecedores) ÷ receita líquida"},
        {"nome": "Prazo médio de recebimento", "tipo": "prazo", "op": "max", "valor": 60, "unidade": "dias", "periodo": "ultimo_ano",
         "como": "contas a receber ÷ receita líquida × 365"},
        {"nome": "Cobertura de juros", "tipo": "multiplo", "op": "min", "valor": 3, "periodo": "ultimo_ano",
         "como": "EBITDA ÷ despesas financeiras líquidas"},
        {"nome": "Liquidez corrente", "tipo": "multiplo", "op": "min", "valor": 1.2, "periodo": "atual",
         "como": "ativo circulante ÷ passivo circulante"},
        {"nome": "Inadimplência", "tipo": "pct", "op": "max", "valor": 3, "periodo": "ltm",
         "como": "valores vencidos há mais de 90 dias ÷ total faturado no período"},
    ]),
    ("Varejo e serviços", [
        {"nome": "Crescimento mesmas lojas", "tipo": "pct", "op": "min", "valor": 5, "periodo": "ultimo_ano",
         "como": "crescimento da receita só das unidades abertas há mais de 12 meses (same-store sales)"},
        {"nome": "Payback de nova unidade", "tipo": "prazo", "op": "max", "valor": 36, "unidade": "meses",
         "como": "meses para o caixa gerado por uma unidade nova pagar o investimento nela"},
        {"nome": "Ticket médio", "tipo": "moeda", "op": "min", "valor": None, "unidade": "R$", "periodo": "ultimo_ano",
         "como": "receita do período ÷ número de vendas ou atendimentos"},
        {"nome": "Rotatividade de funcionários", "tipo": "pct", "op": "max", "valor": 30, "periodo": "ultimo_ano",
         "como": "desligamentos no ano ÷ média de funcionários no ano"},
    ]),
]


def criterios_prontos() -> list[dict]:
    """A biblioteca para a tela, com todos os campos do formulário preenchidos."""
    saida = []
    for grupo, itens in CRITERIOS_PRONTOS:
        lst = []
        for it in itens:
            tipo = it["tipo"]
            un = {"pct": "%", "multiplo": "x", "simnao": ""}.get(tipo, it.get("unidade", ""))
            lst.append({"nome": it["nome"], "tipo": tipo, "op": "igual" if tipo == "simnao" else it.get("op", "max"),
                        "valor": it.get("valor"), "unidade": un, "periodo": it.get("periodo", ""), "como": it.get("como", "")})
        saida.append({"grupo": grupo, "itens": lst})
    return saida


_SIM = {"sim", "s", "yes", "y", "true", "1"}
_NAO = {"não", "nao", "n", "no", "false", "0"}


def tipo_proprio(c: dict) -> str:
    """O tipo salvo ou, nos limites criados antes dos tipos, o que a unidade indica."""
    if c.get("tipo") in TIPOS_PROPRIOS:
        return c["tipo"]
    u = str(c.get("unidade") or "").strip().lower()
    if u.startswith("%"):
        return "pct"
    if u == "x" or u.startswith("x "):
        return "multiplo"
    if u.startswith(("r$", "us$", "€")):
        return "moeda"
    if u in ("dia", "dias", "mês", "mes", "meses", "ano", "anos"):
        return "prazo"
    return "numero"


def _sim_nao(v) -> float | None:
    """Sim = 1, não = 0; qualquer outra coisa é None."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)) and v in (0, 1):
        return float(v)
    s = str("" if v is None else v).strip().casefold()
    return 1.0 if s in _SIM else 0.0 if s in _NAO else None


def _proprios(raw) -> list[dict]:
    """Valida os limites criados pelo usuário. Cada um ganha um id fixo, que vira a chave em `scorecard` e em `flags_on`."""
    if not isinstance(raw, list):
        return []
    if len(raw) > MAX_PROPRIOS:
        raise ValueError(f"Use no máximo {MAX_PROPRIOS} critérios próprios por tese.")
    saida, ids, nomes = [], set(), set()
    for r in raw:
        if not isinstance(r, dict):
            continue
        nome = _texto_curto(r.get("nome"), MAX_NOME_PROPRIO)
        if not nome:
            raise ValueError("Dê um nome ao critério (no sim ou não, a pergunta).")
        if nome.casefold() in nomes:
            raise ValueError(f"Já existe um critério chamado {nome}.")
        tipo = tipo_proprio(r)
        c = {"id": "", "nome": nome, "tipo": tipo}
        if tipo == "simnao":
            sim = _sim_nao(r.get("valor"))
            if sim is None:
                raise ValueError(f"{nome}: escolha se o critério passa com a resposta sim ou não.")
            c.update(op="igual", valor=sim, unidade="")
        else:
            op = r.get("op") if r.get("op") in ("max", "min", "entre") else "max"
            valores = []
            for campo, qual in (("valor", "o valor do limite"), ("valor2", "o segundo valor da faixa"))[:2 if op == "entre" else 1]:
                try:
                    x = _numero(r.get(campo))
                except (TypeError, ValueError):
                    raise ValueError(f"{nome}: informe {qual} em número.")
                if abs(x) > 1e12:
                    raise ValueError(f"{nome}: o valor do limite é grande demais.")
                valores.append(round(x, 4))
            if op == "entre" and valores[1] <= valores[0]:
                raise ValueError(f"{nome}: na faixa, o segundo valor precisa ser maior que o primeiro.")
            un = _texto_curto(r.get("unidade"), 14)
            if tipo == "pct":
                un = "%"
            elif tipo == "multiplo":
                un = "x"
            elif tipo == "prazo" and un not in UNIDADES_PRAZO:
                un = un or "meses"
            elif tipo == "moeda" and not un:
                un = "R$"
            c.update(op=op, valor=valores[0], **({"valor2": valores[1]} if op == "entre" else {}), unidade=un)
        c["periodo"] = r.get("periodo") if r.get("periodo") in PERIODOS and tipo != "simnao" else ""   # pergunta não tem período
        c["como"] = _texto_curto(r.get("como"), MAX_COMO_PROPRIO)
        cid = str(r.get("id") or "")
        if not _RX_ID_PROPRIO.match(cid) or cid in ids:
            cid = "cl_" + secrets.token_hex(4)
        c["id"] = cid
        ids.add(cid)
        nomes.add(nome.casefold())
        saida.append(c)
    return saida


def _reguas(raw) -> dict:
    """Só os critérios de julgamento, com texto (vazio = a regra padrão)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k in REGUA_CRITERIOS:
        txt = _texto_curto(raw.get(k), MAX_REGUA)
        if txt:
            out[k] = txt
    return out


def clean(raw: dict | None) -> dict:
    """Valida e completa uma tese (vinda da tela ou do config). Levanta ValueError com mensagem em português."""
    raw = raw if isinstance(raw, dict) else {}
    t = copy.deepcopy(DEFAULT)
    t["nome"] = " ".join(str(raw.get("nome") or "").split())[:40]
    if raw.get("perfil") in PERFIS:
        t["perfil"] = raw["perfil"]
    for k in LIMITS:
        if raw.get(k) not in (None, ""):
            t[k] = _num(raw[k], k)
    fo = raw.get("flags_on")
    if isinstance(fo, dict):
        for k in FLAGS:
            if k in fo:
                t["flags_on"][k] = bool(fo[k])
    t["custom_limits"] = _proprios(raw.get("custom_limits"))
    t["reguas"] = _reguas(raw.get("reguas"))
    for c in t["custom_limits"]:                  # limite próprio só derruba o deal se o usuário ligar
        t["flags_on"][c["id"]] = bool(fo.get(c["id"])) if isinstance(fo, dict) else False
    t["prospeccao"] = _prospeccao(raw.get("prospeccao"))
    for k in ("sectors_excluded", "sectors_preferred", "notes"):
        if raw.get(k) is not None:
            t[k] = " ".join(str(raw[k]).split())[:600 if k == "notes" else 300]
    ufs = raw.get("ufs")
    if isinstance(ufs, str):
        ufs = re.findall(r"[A-Za-z]{2}", ufs)
    if isinstance(ufs, list):
        t["ufs"] = sorted({str(u).upper() for u in ufs if str(u).upper() in UFS})
    for a, b, nome in (("revenue_min_mm", "revenue_max_mm", "receita"), ("ebitda_min_mm", "ebitda_max_mm", "EBITDA")):
        if t[a] and t[b] and t[a] > t[b]:
            raise ValueError(f"Faixa de {nome}: o mínimo é maior que o máximo.")
    # os critérios opcionais só valem se tiverem conteúdo
    if not has_size(t):
        t["flags_on"]["out_of_size"] = False
    if not t["sectors_excluded"]:
        t["flags_on"]["excluded_sector"] = False
    if not t["ufs"]:
        t["flags_on"]["out_of_region"] = False
    on = active_flags(t)
    if not on:
        raise ValueError("Deixe pelo menos um deal-breaker ligado.")
    t["flags_to_pass"] = max(1, min(int(t["flags_to_pass"]), len(on)))
    return t


def _multiplo_legado(cfg: dict) -> float:
    """Até dez/2026 o múltiplo EV/EBITDA era um só para o fundo (config["ev_multiple"]): as teses salvas antes
    herdam esse valor (dentro de 1x a 30x; inválido = 5x)."""
    try:
        m = _numero(cfg.get("ev_multiple") or 5)
    except (TypeError, ValueError):
        m = 5.0
    return round(min(30.0, max(1.0, m)), 2)


def _com_multiplo(raw, cfg: dict):
    """Tese sem o campo do múltiplo (salva antes de dez/2026): recebe o múltiplo que o fundo usava."""
    if not isinstance(raw, dict):
        raw = {}
    if raw.get("ev_multiple") in (None, ""):
        raw = {**raw, "ev_multiple": _multiplo_legado(cfg)}
    return raw


def current() -> dict:
    """A tese que vale agora: a fixada para a tarefa desta thread (análise com outra tese) ou a ativa."""
    fixa = getattr(_TL, "t", None)
    if fixa is not None:
        return copy.deepcopy(fixa)
    from . import config
    cfg = config.load_config()
    try:
        return clean(_com_multiplo(cfg.get("tese"), cfg))
    except ValueError:
        return copy.deepcopy(DEFAULT)


def current_id() -> str:
    """Id da tese que vale agora: a fixada nesta thread (pode ser "" quando quem fixou não deu o id) ou a ativa."""
    if getattr(_TL, "t", None) is not None:
        return getattr(_TL, "tid", "") or ""
    return _carregar()["ativa"]


@contextmanager
def usando(t: dict | None, tid: str = ""):
    """Fixa a tese de uma tarefa (a análise lê current() em várias etapas): trocar a tese ativa no meio não a afeta."""
    antes, antes_id = getattr(_TL, "t", None), getattr(_TL, "tid", "")
    try:
        _TL.t = clean(t) if isinstance(t, dict) else None
    except ValueError:
        _TL.t = None
    _TL.tid = str(tid or "") if _TL.t is not None else ""
    try:
        yield
    finally:
        _TL.t, _TL.tid = antes, antes_id


def multiplo(t: dict | None = None) -> float:
    """Múltiplo EV/EBITDA da tese (sem tese: a que vale agora)."""
    t = t if isinstance(t, dict) else current()
    try:
        return float(t.get("ev_multiple") or 5.0)
    except (TypeError, ValueError):
        return 5.0


def mapa_multiplos() -> dict:
    """Os múltiplos de hoje de cada tese, para recalcular o EV das análises (painel Início e pipeline)."""
    L = _carregar()
    ids = {e["id"]: e["tese"]["ev_multiple"] for e in L["teses"]}
    nomes: dict = {}
    for e in L["teses"]:
        nomes.setdefault(nome_de(e["tese"]).casefold(), e["tese"]["ev_multiple"])
    return {"ids": ids, "nomes": nomes, "ativa": ids[L["ativa"]]}


def multiplo_da_analise(meta: dict | None, mapa: dict | None = None) -> float:
    """O múltiplo de HOJE da tese que a análise usou: mudar o múltiplo de uma tese recalcula o EV das análises dela.
    Acha a tese pelo id (análises desde dez/2026) ou pelo nome (as anteriores). Tese excluída, renomeada ou de um
    colega com outras teses: o múltiplo usado na época. Sem nada disso: o da tese em uso."""
    mapa = mapa or mapa_multiplos()
    meta = meta if isinstance(meta, dict) else {}
    tid = str(meta.get("tese_id") or "")
    if tid in mapa["ids"]:
        return mapa["ids"][tid]
    t = meta.get("tese")
    if not tid and isinstance(t, dict):
        n = nome_de(t).casefold()
        if n in mapa["nomes"]:
            return mapa["nomes"][n]
    try:
        m = float(str(meta.get("ev_multiple")).replace(",", "."))
        if 1 <= m <= 30:
            return m
    except (TypeError, ValueError):
        pass
    return mapa["ativa"]


# ------------------------------------------------------------------ várias teses
def nome_de(t: dict) -> str:
    return (t or {}).get("nome") or "Tese principal"


def _carregar() -> dict:
    """{"teses": [{"id", "tese"}], "ativa": id}. Quem só tinha uma tese ganha a lista com ela (sem gravar nada)."""
    from . import config
    cfg = config.load_config()
    lst, vistos = [], set()
    for e in cfg.get("teses") or []:
        tid = str((e or {}).get("id") or "") if isinstance(e, dict) else ""
        if not _RX_ID_TESE.match(tid) or tid in vistos:
            continue
        try:
            lst.append({"id": tid, "tese": clean(_com_multiplo(e.get("tese"), cfg))})
            vistos.add(tid)
        except ValueError:
            continue
    if not lst:
        try:
            t = clean(_com_multiplo(cfg.get("tese"), cfg))
        except ValueError:
            t = copy.deepcopy(DEFAULT)
        lst = [{"id": "t_principal", "tese": t}]
    ativa = cfg.get("tese_ativa")
    if not any(e["id"] == ativa for e in lst):
        ativa = lst[0]["id"]
    return {"teses": lst[:MAX_TESES], "ativa": ativa}


def _gravar(L: dict) -> None:
    from . import config
    at = next(e for e in L["teses"] if e["id"] == L["ativa"])
    config.save_config({"teses": L["teses"], "tese_ativa": L["ativa"], "tese": at["tese"]})


def lista() -> dict:
    """Para a tela: {"ativa": id, "teses": [{id, nome, resumo, perfil}]}."""
    L = _carregar()
    return {"ativa": L["ativa"], "teses": [{"id": e["id"], "nome": nome_de(e["tese"]), "resumo": summary(e["tese"]),
                                            "perfil": e["tese"]["perfil"]} for e in L["teses"]]}


def get(tid: str | None) -> dict | None:
    """A tese com esse id (ou a ativa, sem id)."""
    L = _carregar()
    tid = tid or L["ativa"]
    e = next((x for x in L["teses"] if x["id"] == tid), None)
    return copy.deepcopy(e["tese"]) if e else None


def _nome_limpo(nome) -> str:
    n = " ".join(str(nome or "").split())[:40]
    if not n:
        raise ValueError("Dê um nome para a tese (ex.: Tese de SaaS).")
    return n


def save(raw: dict, tid: str | None = None) -> dict:
    """Salva a tese que está aberta na tela (sem id: a ativa). Se for a ativa, passa a valer nas próximas análises."""
    L = _carregar()
    tid = tid or L["ativa"]
    e = next((x for x in L["teses"] if x["id"] == tid), None)
    if e is None:
        raise ValueError("Essa tese não existe mais. Abra a tela de novo.")
    raw = raw if isinstance(raw, dict) else {}
    if raw.get("ev_multiple") in (None, ""):                # quem não manda o múltiplo (ou o deixa vazio) mantém o da tese
        raw = {**raw, "ev_multiple": e["tese"].get("ev_multiple", DEFAULT["ev_multiple"])}
    t = clean(raw)
    if "nome" not in raw:                                   # a tela de limites não manda o nome: mantém
        t["nome"] = e["tese"].get("nome", "")
    e["tese"] = t
    _gravar(L)
    return t


def nova(nome, copiar_de: str | None = None) -> str:
    """Cria uma tese com nome, começando como cópia de outra (ou do perfil search fund). Devolve o id."""
    L = _carregar()
    if len(L["teses"]) >= MAX_TESES:
        raise ValueError(f"Dá para guardar até {MAX_TESES} teses. Exclua uma para criar outra.")
    base = next((x["tese"] for x in L["teses"] if x["id"] == copiar_de), None)
    t = copy.deepcopy(base) if base else preset("search_fund")
    t["nome"] = _nome_limpo(nome)
    tid = "t_" + secrets.token_hex(4)
    L["teses"].append({"id": tid, "tese": clean(t)})
    _gravar(L)
    return tid


def renomear(tid: str, nome) -> None:
    L = _carregar()
    e = next((x for x in L["teses"] if x["id"] == tid), None)
    if e is None:
        raise ValueError("Essa tese não existe mais.")
    e["tese"]["nome"] = _nome_limpo(nome)
    _gravar(L)


def ativar(tid: str) -> None:
    """A tese que vale nas próximas análises e na nota da Prospecção."""
    L = _carregar()
    if not any(x["id"] == tid for x in L["teses"]):
        raise ValueError("Essa tese não existe mais.")
    L["ativa"] = tid
    _gravar(L)


def excluir(tid: str) -> None:
    L = _carregar()
    if len(L["teses"]) <= 1:
        raise ValueError("Fica pelo menos uma tese.")
    if not any(x["id"] == tid for x in L["teses"]):
        raise ValueError("Essa tese não existe mais.")
    L["teses"] = [x for x in L["teses"] if x["id"] != tid]
    if L["ativa"] == tid:
        L["ativa"] = L["teses"][0]["id"]
    _gravar(L)


def is_default(t: dict | None = None) -> bool:
    t = t or current()
    d = copy.deepcopy(DEFAULT)
    # o múltiplo é do tipo de deal (SaaS 6x, indústria 5x), não um limite: "restaurar o padrão" o mantém
    return all(t.get(k) == d[k] for k in d if k not in ("perfil", "nome", "prospeccao", "ev_multiple"))


# ------------------------------------------------------------------ filtros da Prospecção por tese
def _prospeccao(raw) -> dict:
    """Filtros da Prospecção guardados na tese, só os que a tela de filtros conhece e com o tipo certo."""
    if not isinstance(raw, dict):
        return {}
    try:
        from .screening import filter_schema
        sch = {f["id"]: f for f in filter_schema()}
    except Exception:
        return {}
    out = {}
    for k, v in raw.items():
        f = sch.get(k)
        if not f:
            continue
        kind = f.get("kind")
        if kind == "bool":
            out[k] = bool(v)
        elif kind == "int":
            try:
                out[k] = max(0, min(int(float(str(v).replace(",", "."))), 10 ** 9))
            except (TypeError, ValueError):
                continue
        elif kind == "multi" and isinstance(v, list):
            ok = set(f.get("options") or [])
            out[k] = [x for x in (str(i).strip().upper() for i in v) if x in ok][:40]
        elif kind == "list" and isinstance(v, list):
            out[k] = [str(i).strip()[:40] for i in v if str(i).strip()][:300]
    return out


def filtros_prospeccao(t: dict | None) -> dict:
    """O que a Prospecção preenche ao escolher a tese: os filtros salvos nela ou, sem eles, os estados e a faixa de
    faturamento do foco do fundo."""
    t = t or current()
    if t.get("prospeccao"):
        return copy.deepcopy(t["prospeccao"])
    d = {}
    if t.get("ufs"):
        d["ufs"] = list(t["ufs"])
    if t.get("revenue_min_mm"):
        d["rec_min_mm"] = int(t["revenue_min_mm"])
    if t.get("revenue_max_mm"):
        d["rec_max_mm"] = int(t["revenue_max_mm"])
    return d


def salvar_prospeccao(tid: str | None, filtros: dict) -> dict:
    """Guarda os filtros da Prospecção na tese (sem id: na em uso)."""
    L = _carregar()
    tid = tid or L["ativa"]
    e = next((x for x in L["teses"] if x["id"] == tid), None)
    if e is None:
        raise ValueError("Essa tese não existe mais.")
    e["tese"]["prospeccao"] = _prospeccao(filtros)
    _gravar(L)
    return e["tese"]["prospeccao"]


def active_flags(t: dict | None = None) -> list[str]:
    t = t or current()
    return ([k for k in FLAGS if t["flags_on"].get(k)]
            + [c["id"] for c in t.get("custom_limits") or [] if t["flags_on"].get(c["id"])])


def has_size(t: dict) -> bool:
    return any(t.get(k) for k in ("revenue_min_mm", "revenue_max_mm", "ebitda_min_mm", "ebitda_max_mm"))


# --------------------------------------------------------------------------- formatação
def pct(v) -> str:
    return f"{float(v):g}".replace(".", ",") + "%"


def mult(v) -> str:
    return f"{float(v):g}".replace(".", ",") + "x"


def mi(v) -> str:
    v = float(v)
    return ("R$ " + f"{v / 1000:g}".replace(".", ",") + " bi") if v >= 1000 else ("R$ " + f"{v:g}".replace(".", ",") + " mi")


def ev_short(v) -> str:
    """Rótulo do template: '100M' / '1,5B'."""
    v = float(v)
    return (f"{v / 1000:g}".replace(".", ",") + "B") if v >= 1000 else (f"{v:g}".replace(".", ",") + "M")


def num_br(v) -> str:
    """1500 -> '1.500'; 2.5 -> '2,5'. Sem notação científica, porque aqui cabe qualquer grandeza."""
    s = f"{float(v):,.4f}".rstrip("0").rstrip(".")
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")


def fmt_limite(v, unidade: str = "") -> str:
    """Número com a unidade do usuário: 'R$ 500', 'R$ 2 mi', '90%', '3x', '12 meses'."""
    n, u = num_br(v), (unidade or "").strip()
    if not u:
        return n
    if u[0] == "%" or u.lower() == "x":
        return n + u.lower()
    for moeda in ("R$", "US$", "€"):
        if u.startswith(moeda):
            resto = u[len(moeda):].strip()
            return f"{moeda} {n}" + (f" {resto}" if resto else "")
    return f"{n} {u}"


def _periodo_curto(c: dict) -> str:
    p = _PERIODO_CURTO.get(c.get("periodo") or "")
    return f" ({p})" if p else ""


def rotulo_proprio(c: dict) -> str:
    """Rótulo do critério no relatório: 'CAC ≤ R$ 500', 'Churn entre 2% e 8% (LTM)', 'Auditoria externa: sim'.
    Pergunta com "?": passa com sim = só a pergunta ('É defensável?'); passa com não = 'Depende do dono? Não'."""
    if tipo_proprio(c) == "simnao":
        if c["nome"].endswith("?"):
            return c["nome"] if c["valor"] else f"{c['nome']} Não"
        return f"{c['nome']}: {'sim' if c['valor'] else 'não'}"
    u = c.get("unidade") or ""
    if c["op"] == "entre":
        base = f"{c['nome']} entre {fmt_limite(c['valor'], u)} e {fmt_limite(c['valor2'], u)}"
    else:
        base = f"{c['nome']} {'≥' if c['op'] == 'min' else '≤'} {fmt_limite(c['valor'], u)}"
    return base + _periodo_curto(c)


def fmt_medido(c: dict, v) -> str:
    """O número achado, como aparece no relatório: 'R$ 480 mil', '9%', 'Sim'."""
    if v is None:
        return "—"
    if tipo_proprio(c) == "simnao":
        return "Sim" if v else "Não"
    return fmt_limite(v, c.get("unidade") or "")


def rotulos_proprios(t: dict | None = None) -> dict:
    t = t or current()
    return {c["id"]: rotulo_proprio(c) for c in t.get("custom_limits") or []}


def valor_medido(v, c: dict | None = None) -> float | None:
    """O número que a IA achou para o limite (no sim/não, 1 ou 0). Qualquer coisa que não seja clara vira None: fica "?",
    nunca um chute."""
    if c is not None and tipo_proprio(c) == "simnao":
        return _sim_nao(v)
    try:
        return round(_numero(v), 4)
    except (TypeError, ValueError):
        return None


def avaliar_proprio(c: dict, valor: float | None) -> str:
    """Y, N ou ?: decidido aqui, comparando o número com o limite, e não pela opinião do modelo."""
    if valor is None:
        return "?"
    if tipo_proprio(c) == "simnao":
        return "Y" if valor == c["valor"] else "N"
    if c["op"] == "entre":
        return "Y" if c["valor"] <= valor <= c["valor2"] else "N"
    return ("Y" if valor >= c["valor"] else "N") if c["op"] == "min" else ("Y" if valor <= c["valor"] else "N")


def size_text(t: dict) -> str:
    parts = []
    for a, b, nome in (("revenue_min_mm", "revenue_max_mm", "receita"), ("ebitda_min_mm", "ebitda_max_mm", "EBITDA")):
        lo, hi = t.get(a) or 0, t.get(b) or 0
        if lo and hi:
            parts.append(f"{nome} entre {mi(lo)} e {mi(hi)}")
        elif lo:
            parts.append(f"{nome} de pelo menos {mi(lo)}")
        elif hi:
            parts.append(f"{nome} de até {mi(hi)}")
    return " e ".join(parts)


def flag_label(k: str, t: dict | None = None) -> str:
    t = t or current()
    for c in t.get("custom_limits") or []:
        if c["id"] == k:                          # o que derruba o deal: o contrário do limite
            if tipo_proprio(c) == "simnao":
                if c["nome"].endswith("?"):
                    return f"{c['nome']} {'Não' if c['valor'] else 'Sim'}"
                return f"{c['nome']}: {'não' if c['valor'] else 'sim'}"
            u = c.get("unidade") or ""
            if c["op"] == "entre":
                return f"{c['nome']} fora de {fmt_limite(c['valor'], u)} a {fmt_limite(c['valor2'], u)}" + _periodo_curto(c)
            return f"{c['nome']} {'abaixo' if c['op'] == 'min' else 'acima'} de {fmt_limite(c['valor'], u)}" + _periodo_curto(c)
    return {
        "high_customer_concentration": f"alta concentração de clientes (maior cliente ≥ {pct(t['customer_conc_max'])})",
        "ebitda_margin_below_15": f"margem EBITDA < {pct(t['margin_min'])}",
        "market_not_fragmented": "mercado não fragmentado",
        "high_capex": f"alto CAPEX (> {pct(t['capex_max'])} da receita)",
        "growth_below_7": f"crescimento < {pct(t['growth_floor'])} a.a.",
        "out_of_size": f"fora do porte da tese ({size_text(t)})",
        "excluded_sector": "setor que o fundo não investe",
        "out_of_region": "fora da região de interesse (" + ", ".join(t["ufs"]) + ")",
    }[k]


def flag_labels(t: dict | None = None) -> dict:
    """Todos os deal-breakers que a tela lista: os fixos e, depois, os limites próprios."""
    t = t or current()
    return {k: flag_label(k, t) for k in [*FLAGS, *(c["id"] for c in t.get("custom_limits") or [])]}


def flag_desc(k: str, t: dict) -> str:
    """Descrição da flag no schema da IA (true = o ponto negativo é verdadeiro)."""
    return {
        "high_customer_concentration": f"Alta concentração de clientes: o MAIOR cliente representa ≥ {pct(t['customer_conc_max'])} da receita, ou poucos clientes concentram a maior parte.",
        "ebitda_margin_below_15": f"Margem EBITDA < {pct(t['margin_min'])} no último ano ACTUAL.",
        "market_not_fragmented": ("Mercado NÃO fragmentado pela régua do fundo (o contrário de: "
                                  + (t.get("reguas") or {})["fragmented_market"] + ")."
                                  if (t.get("reguas") or {}).get("fragmented_market") else
                                  "Mercado NÃO fragmentado (concentrado, poucos players dominam, difícil roll-up)."),
        "high_capex": f"Alto CAPEX / intensivo em capital: CapEx > {pct(t['capex_max'])} da receita, ou ativos pesados.",
        "growth_below_7": f"Crescimento da EMPRESA < {pct(t['growth_floor'])} a.a. (CAGR recente da receita).",
        "out_of_size": f"A empresa está FORA da faixa de porte da tese: {size_text(t)} (use o último ano ACTUAL). Sem o dado no CIM, false.",
        "excluded_sector": f"A empresa atua num setor que o fundo NÃO investe: {t['sectors_excluded']}.",
        "out_of_region": f"A sede/operação principal está FORA destas UFs de interesse: {', '.join(t['ufs'])}.",
    }[k]


# --------------------------------------------------------------------------- rubrica, prompt e rótulos
def rubric(base: dict, t: dict | None = None) -> dict:
    """A rubrica dos 20 critérios com os limites da tese (base = template_map.CRITERIA_RUBRIC)."""
    t = t or current()
    r = dict(base)
    r["industry_growth"] = (f"Y se o CAGR HISTÓRICO do SETOR no Brasil (dado externo, até 2025) for > {pct(t['industry_growth_min'])} a.a. "
                            f"N se ≤ {pct(t['industry_growth_min'])}.")
    r["low_capex"] = (f"Y se CapEx é baixo (asset-light; CapEx ≤ {pct(t['capex_max'])} da receita ou ~0). N se intensivo em capital. "
                      "Coerente com financial_metrics.capex_pct_revenue e com pass_flags.high_capex.")
    r["ebitda_margin"] = (f"Y se a margem EBITDA do ÚLTIMO ano ACTUAL for > {pct(t['margin_min'])}. N se ≤ {pct(t['margin_min'])}. "
                          "Use o MESMO número de financial_metrics.ebitda_margin e coerente com pass_flags.ebitda_margin_below_15.")
    n = int(t["profitable_years"])
    r["profitable_l3y"] = (f"Y se houve lucro (líquido ou EBITDA positivo) em CADA um dos últimos {n} ano(s) reportado(s). "
                           f"N se prejuízo em algum. ? se histórico < {n} ano(s).")
    r["rev_growth"] = (f"Y se o crescimento de receita for > {pct(t['rev_growth_min'])} a.a. (CAGR do período ACTUAL, ou último ano se só houver 2). "
                       f"N se ≤ {pct(t['rev_growth_min'])}. Coerente com o número real e com pass_flags.growth_below_7 (que dispara < {pct(t['growth_floor'])}).")
    r["recurring_revenue"] = (f"Y se a MAIORIA da receita é recorrente/contratada (≥ {pct(t['recurring_min'])}). "
                              "N se majoritariamente pontual/transacional.")
    r["leverage"] = (f"Y se Dívida Líquida / EBITDA < {mult(t['leverage_max'])} (inclui caixa líquido). N se ≥ {mult(t['leverage_max'])}. "
                     "Coerente com financial_metrics.leverage.")
    r["low_customer_conc"] = (f"Y se o MAIOR cliente representa < {pct(t['customer_conc_max'])} da receita. "
                              f"N se algum cliente ≥ {pct(t['customer_conc_max'])} (concentração alta). Coerente com pass_flags.high_customer_concentration.")
    r["enterprise_value"] = (f"Y se o EV estimado (5x o EBITDA do último ano ACTUAL) for < {mi(t['ev_max_mm'])}. "
                             f"N se ≥ {mi(t['ev_max_mm'])}. Use financial_metrics.ev_5x_ebitda.")
    for k, txt in (t.get("reguas") or {}).items():
        if k in r:                                # a régua do fundo vale no lugar da regra padrão
            r[k] = f"RÉGUA DO FUNDO (vale no lugar da regra padrão; Y quando a empresa atende): {txt}"
    return r


# o que cada critério de julgamento quer dizer, em português (a tela da régua em Config › Tese)
REGUA_PT = {"fragmented_market": "mercado pulverizado, sem dono", "decentralized": "não depende de uma pessoa ou de uma unidade",
            "acyclical": "aguenta crises e ciclos da economia", "defensible": "barreiras de entrada",
            "mission_critical": "essencial para o cliente", "low_supplier_reliance": "pouca dependência de fornecedor",
            "competitive_advantage": "vantagem competitiva", "easy_to_operate": "fácil de operar sem um especialista raro",
            "high_switching_cost": "trocar de fornecedor custa caro para o cliente",
            "clear_growth_path": "caminhos de crescimento concretos"}


def reguas_padrao() -> list[dict]:
    """Os 10 critérios que aceitam régua, com o rótulo do relatório e a regra padrão já limpa (para mostrar na tela)."""
    from .template_map import CRITERIA, CRITERIA_RUBRIC
    from .deck_pdf import _regra_limpa
    rot = {k: r for k, r, _ in CRITERIA}
    return [{"k": k, "rotulo": rot.get(k, k), "pt": REGUA_PT.get(k, ""), "padrao": _regra_limpa(CRITERIA_RUBRIC.get(k, ""))}
            for k in REGUA_CRITERIOS]


def regua_ou_regra(k: str, rub: dict, t: dict | None = None) -> str:
    """O texto da regra para o leitor (Metodologia, janela de revisão): a régua do fundo, se houver, ou a padrão."""
    t = t or current()
    return (t.get("reguas") or {}).get(k) or rub.get(k, "")


def prompt_rules(t: dict | None = None) -> str:
    """Bloco do prompt com os deal-breakers (alerta, sem veredito) e o contexto da tese."""
    t = t or current()
    on = active_flags(t)
    n = t["flags_to_pass"]
    fixos = [k for k in on if k in FLAGS]
    proprios = [k for k in on if k not in FLAGS]
    lista = (f"em `pass_flags`: " + "; ".join(flag_label(k, t) for k in fixos) + ". ") if fixos else "abaixo. "
    if proprios:                                  # o sistema calcula estes a partir do `valor`: não existe campo em pass_flags
        lista += ("Também conta(m) como deal-breaker, calculado(s) pelo sistema a partir do `valor` informado em `scorecard`: "
                  + "; ".join(flag_label(k, t) for k in proprios) + ". ")
    lines = [f"DEAL-BREAKERS DA TESE DO FUNDO: a tese define {len(on)} deal-breaker(s) " + lista +
             "Preencha TODAS as flags de `pass_flags` com HONESTIDADE e base numérica — não amenize. "
             "Você NÃO decide o veredito: a decisão PASS ou FURTHER EXPLORE é do comitê do fundo, tomada por uma pessoa "
             f"depois de ler o relatório (a tese marca alerta a partir de {n} deal-breaker(s) acionado(s)). "
             "Em `slide3.bullets`, dê os pontos que mais pesam para essa decisão — a favor e contra, com números — sem "
             "recomendar PASS nem FURTHER EXPLORE e sem escrever veredito. A argumentação deve ser consistente com os "
             "deal-breakers e com o `red_team`. No texto do relatório, deal-breaker verdadeiro é \"acionado\" (nunca "
             "\"ligado\"), e não mencione o sistema nem como o cálculo é feito."]
    ctx = []
    if has_size(t):
        ctx.append(f"Porte-alvo: {size_text(t)}.")
    if t["sectors_preferred"]:
        ctx.append(f"Setores preferidos: {t['sectors_preferred']}.")
    if t["sectors_excluded"]:
        ctx.append(f"Setores que o fundo NÃO investe: {t['sectors_excluded']}.")
    if t["ufs"]:
        ctx.append("Região de interesse (UF da sede/operação): " + ", ".join(t["ufs"]) + ".")
    if t["notes"]:
        ctx.append(f"Tese em texto do fundo: {t['notes']}")
    if ctx:
        lines.append("TESE DO FUNDO (contexto obrigatório): " + " ".join(ctx) + " Diga no slide 3 e no red team, com "
                     "números, onde a empresa se encaixa ou não nessa tese.")
    return "\n\n".join(lines)


def prompt_proprios(t: dict | None = None) -> str:
    """Bloco do prompt com os limites próprios. Vazio quando o usuário não criou nenhum."""
    t = t or current()
    lim = t.get("custom_limits") or []
    if not lim:
        return ""
    linhas = []
    for c in lim:
        if tipo_proprio(c) == "simnao":
            como = f" O que conta como SIM para este fundo: {c['como']}" if c["como"] else ""
            linhas.append(f"  - {c['id']} (pergunta \"{c['nome']}\"; passa com {'sim' if c['valor'] else 'não'}): "
                          f"{_como_ler(c)}.{como}")
            continue
        como = f" Como este fundo mede: {c['como']}" if c["como"] else ""
        periodo = f" Período: {PERIODOS.get(c.get('periodo') or '', PERIODOS[''])}."
        linhas.append(f"  - {c['id']} (\"{rotulo_proprio(c)}\"): {_como_ler(c)}.{periodo}{como}")
    return ("\n\nCRITÉRIOS PRÓPRIOS DO FUNDO (criados pelo usuário, além dos 20 critérios; cada um é um campo em `scorecard`):\n"
            + "\n".join(linhas) +
            "\nPara cada um, preencha `valor` e `justification` (nas perguntas de sim ou não, também `certeza`). O sistema"
            " compara `valor` com o limite (ou com a resposta que passa) e marca Y, N ou ?: não decida a resposta.\n"
            "- `valor`: só o número, na MESMA unidade e escala do limite (se o limite está em R$ mi, 2,5 significa R$ 2,5"
            " milhões; percentual em pontos: 9% = 9). No sim ou não, true ou false. Pode calcular a partir do material,"
            " explicando o cálculo.\n"
            "- Use o período pedido. Se o material só tiver outro período, use o mais próximo e diga qual na `justification`.\n"
            "- Critério sobre a empresa usa dado da empresa: NUNCA use média do setor nem estimativa como se fosse dela.\n"
            "- O material não traz base: `valor` = null, `justification` diz o que falta, e inclua em `slide2.questions` uma"
            " pergunta pedindo esse dado.\n"
            "- `justification`: até 200 caracteres com o ano, de onde veio o número ou o cálculo, terminando com a fonte entre"
            " colchetes: [CIM, p. 12], [Planilha, aba DRE], [F1] ou [Análise].")


def _como_ler(c: dict) -> str:
    """Como a IA deve devolver `valor` para este limite."""
    tipo, un = tipo_proprio(c), c.get("unidade") or ""
    return {
        "pct": "percentual; `valor` em pontos percentuais (9% = 9, não 0,09)",
        "moeda": f"dinheiro; `valor` em {un} (converta para essa escala e moeda)",
        "multiplo": "múltiplo; `valor` em vezes (6,5x = 6.5)",
        "prazo": f"prazo; `valor` em {un} (converta: 2 anos = 24 meses)",
        "simnao": ("pergunta de sim ou não; `valor` = true (sim) ou false (não), pela evidência do material. Pode ser"
                   " julgamento, como nos critérios de julgamento: diga na `justification` a evidência que sustenta a"
                   " resposta e marque `certeza` (alta = fato do material; media = inferência; baixa = julgamento sem dado)"),
    }.get(tipo, f"quantidade; `valor` em {un or 'unidades'}")


def schema_proprios(t: dict | None = None) -> dict:
    """Um campo em `scorecard` para cada limite próprio. A IA devolve o número; a resposta sai de avaliar_proprio."""
    t = t or current()
    return {c["id"]: {
        "type": "object",
        "description": f"Limite próprio do fundo: {rotulo_proprio(c)}.",
        "properties": _props_proprio(c),
        "required": ["valor", "justification", "certeza"] if tipo_proprio(c) == "simnao" else ["valor", "justification"],
    } for c in t.get("custom_limits") or []}


def _props_proprio(c: dict) -> dict:
    if tipo_proprio(c) == "simnao":
        return {
            "valor": {"type": ["boolean", "null"],
                      "description": f"Resposta à pergunta \"{c['nome']}\": true se sim, false se não. null se o material não"
                                     " permite responder."},
            "justification": {"type": "string",
                              "description": "Até 200 caracteres: a evidência que sustenta a resposta, terminando com a fonte entre"
                                             " colchetes."},
            "certeza": {"type": "string", "enum": ["alta", "media", "baixa"],
                        "description": "alta = fato do material ou fonte oficial; media = inferência; baixa = julgamento sem dado."},
        }
    return {
        "valor": {"type": ["number", "null"], "description": f"Número medido: {_como_ler(c)}. null se o material não traz base."},
        "justification": {"type": "string", "description": "Até 200 caracteres: ano e origem do número, terminando com a fonte entre colchetes."},
    }


def apply_prompt(p: str, t: dict | None = None) -> str:
    """Troca no prompt base os números fixos de search fund pelos da tese."""
    t = t or current()
    p = p.replace("EBITDA margin \\\n26,6% > 15% ⇒ Y", f"EBITDA margin 26,6% > {pct(t['margin_min'])} ⇒ Y")
    p = p.replace("26,6% > 15% ⇒ Y", f"26,6% > {pct(t['margin_min'])} ⇒ Y")
    p = p.replace("(Y sse margem>15%) ⇔ pass_flags.ebitda_margin_below_15 (=margem<15%)",
                  f"(Y sse margem>{pct(t['margin_min'])}) ⇔ pass_flags.ebitda_margin_below_15 (=margem<{pct(t['margin_min'])})")
    p = p.replace("teto típico de search fund (<R$100M)", f"teto da tese do fundo (< {mi(t['ev_max_mm'])})")
    return p


def schema_flags(t: dict | None = None) -> dict:
    """`pass_flags` do schema da IA com as descrições da tese (inclui as flags opcionais ligadas)."""
    t = t or current()
    keys = CORE_FLAGS + [k for k in EXTRA_FLAGS if t["flags_on"].get(k)]
    props = {k: {"type": "boolean", "description": flag_desc(k, t)} for k in keys}
    props["rationale"] = {"type": "string", "description": "<=400 chars. Justifique CADA flag com o número/evidência que a sustenta."}
    return {"type": "object",
            "description": ("Avalie com HONESTIDADE cada deal-breaker, com base em NÚMEROS do CIM. true = o ponto negativo É "
                            "verdadeiro. Os deal-breakers são fatos para o comitê do fundo: a decisão PASS ou FURTHER "
                            "EXPLORE é de uma pessoa, não sua."),
            "properties": props, "required": keys + ["rationale"]}


def label_map(t: dict | None = None) -> dict:
    """Rótulo do template -> rótulo com os números da tese (só o que mudou)."""
    t = t or current()
    # o template chama a linha de "bar Search Fund": vira sempre o teto da tese (o app não é só para search fund)
    out = {"EV vs. bar Search Fund (<R$100M)": f"EV vs. teto da tese (< {mi(t['ev_max_mm'])})"}
    if t["industry_growth_min"] != 10:
        out["Industry Growth >10%"] = f"Industry Growth >{pct(t['industry_growth_min'])}"
    if t["margin_min"] != 15:
        out["EBITDA margin > 15%"] = f"EBITDA margin > {pct(t['margin_min'])}"
    if t["rev_growth_min"] != 10:
        out["Rev. Growth > 10%"] = f"Rev. Growth > {pct(t['rev_growth_min'])}"
    if t["leverage_max"] != 2:
        out["Leverage < 2x EBITDA"] = f"Leverage < {mult(t['leverage_max'])} EBITDA"
    if t["profitable_years"] != 3:
        out["Profitable (L3Y)"] = f"Profitable (L{int(t['profitable_years'])}Y)"
    if t["ev_max_mm"] != 100:
        out["Enterprise Value <100M"] = f"Enterprise Value <{ev_short(t['ev_max_mm'])}"
    return out


def relabel(prs, t: dict | None = None) -> None:
    """Depois de preencher o PowerPoint (que acha as linhas pelo texto original), troca os rótulos
    pelos números da tese. Funciona mesmo quando o texto está quebrado em vários pedaços (runs)."""
    m = label_map(t)
    if not m:
        return

    def walk(shapes):
        for sh in shapes:
            if getattr(sh, "shape_type", None) == 6:            # grupo
                yield from walk(sh.shapes)
            else:
                yield sh

    for slide in prs.slides:
        for sh in walk(slide.shapes):
            frames = [sh.text_frame] if getattr(sh, "has_text_frame", False) and sh.has_text_frame else []
            if getattr(sh, "has_table", False) and sh.has_table:
                frames += [c.text_frame for r in sh.table.rows for c in r.cells]
            for tf in frames:
                for p in tf.paragraphs:
                    runs = list(p.runs)
                    if not runs:
                        continue
                    full = "".join(r.text for r in runs)
                    new = full
                    for a, b in m.items():
                        new = new.replace(a, b)
                    if new != full:
                        runs[0].text = new
                        for r in runs[1:]:
                            r.text = ""


def summary(t: dict | None = None) -> str:
    """Uma linha para a tela de resultado e o slide 3: 'Tese: Private equity · EV < R$ 500 mi · …'."""
    t = t or current()
    nome = PERFIS.get(t["perfil"], {}).get("nome", "Personalizado")
    bits = [f"EV ({mult(t.get('ev_multiple') or 5)} EBITDA) < {mi(t['ev_max_mm'])}", f"margem > {pct(t['margin_min'])}", f"crescimento ≥ {pct(t['growth_floor'])}",
            f"{len(active_flags(t))} deal-breakers (alerta com {t['flags_to_pass']}+)"]
    n = len(t.get("custom_limits") or [])
    if n:
        bits.append("1 critério próprio" if n == 1 else f"{n} critérios próprios")
    n = len(t.get("reguas") or {})
    if n:
        bits.append("1 régua própria" if n == 1 else f"{n} réguas próprias")
    if t.get("nome"):
        return f"{t['nome']} ({nome}) · " + " · ".join(bits)
    return f"Tese: {nome} · " + " · ".join(bits)
