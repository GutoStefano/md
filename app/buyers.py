"""Lista de compradores: para quem vender uma empresa (sell-side de boutiques de M&A, saída de PE e search fund).

Tudo determinístico e com o MOTIVO de cada sugestão, sobre bases públicas que o app já tem:
- Base da Receita Federal (a mesma da Prospecção, parquet local): estabelecimentos ativos Ltda/S.A.
  com CNAE principal e secundários, UF, porte, capital social e o quadro de sócios.
- Base da CVM (a mesma da Prospecção de investidores): fundos de PE (FIPs) e as gestoras.

Três visões:
1. Estratégicos: empresas PARECIDAS de verdade com a empresa à venda. A semelhança (0-100%) compara o perfil
   de atividades inteiro (CNAE principal e secundários), com peso por raridade e especificidade de cada CNAE
   (os genéricos, como "intermediação de negócios", quase não contam), as atividades que costumam andar junto
   na base da Receita (complementares) e o ramo indicado no nome. O candidato só entra pela atividade
   PRINCIPAL dele (mesma, irmã, vizinha) ou por exercer a da empresa como secundária sendo do mesmo setor.
   Nota de 0 a 100: semelhança pesa até 75; porte, escala, presença na UF e grupo completam.
2. Grupos consolidadores: sócios pessoa jurídica (holdings, grupos, fundos) que JÁ controlam duas ou
   mais empresas do setor: quem compra em série.
3. Fundos de PE: gestoras com fundos de PE no setor (pelo nome e tipo do fundo, base da CVM) e, mais
   forte, fundos que aparecem como sócios de empresas do setor na Receita (direto ou via holding).

Só empresas: nomes de sócios pessoa física nunca saem daqui (LGPD). Faturamento não existe nas bases
públicas: porte e capital social são só indicações de tamanho, e isso fica dito na tela e no Excel.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import socket
import unicodedata

from . import config

NAT_LTDA_SA = ("2062", "2240", "2054", "2046", "2038")
UFS_BASE = ["SP", "RJ", "MG", "ES", "PR", "SC", "RS"]

ENCAIXES = [
    ("mesma", "Mesma atividade", "Mesma atividade principal, com perfil de atividades parecido"),
    ("classe", "Atividade irmã", "Mesma classe CNAE, outra subclasse, com perfil parecido"),
    ("secundaria", "Já faz como secundária", "Exerce a atividade da empresa entre as suas, com perfil parecido"),
    ("complementar", "Atividade complementar", "Atua em atividade que costuma andar junto com a da empresa à venda"),
]
ENCAIXE_LABEL = {k: lbl for k, lbl, _ in ENCAIXES}

# sócio pessoa jurídica (o QSA da Receita traz o nome do sócio; PJ = razão social)
_PJ_RX = re.compile(r"\bLTDA\b|S\.\s?A\b|\bS/A\b|SOCIEDADE ANONIMA|\bEIRELI\b|PARTICIPA|HOLDING|INVESTIM|\bFUNDO\b|"
                    r"\bFIP\b|EMPREENDIMENTO|\bGESTAO\b|\bCAPITAL\b|\bGRUPO\b|\bGROUP\b|\bCOMERCIO\b|\bSERVICOS\b|"
                    r"\bINDUSTRIA\b|ADMINISTRA|\bCORP|\bINC\b|\bLLC\b|\bLIMITED\b|\bGMBH\b|\bB\.?V\.?$|\bSPE\b")
_FUND_RX = re.compile(r"FUNDO DE INVESTIMENTO|\bFIP\b|\bFIAGRO\b|EM PARTICIPACOES MULTIESTRAT")
_HOLD_RX = re.compile(r"PARTICIPA|HOLDING|INVESTIM|\bCAPITAL\b|\bGESTAO\b|ADMINISTRA")
# administradoras fiduciárias e veículos estruturados (aparecem como gestoras de muitos FIPs, mas não compram empresas)
_ADMIN_RX = re.compile(r"SERVICOS DE ADMINISTRACAO|ADMINISTRADORA DE RECURSOS|FIDUCI|\bTRUST\b|\bDTVM\b|DISTRIBUIDORA DE TITULOS|"
                       r"SERVICER|APEX GROUP|\bTMF\b|CORRETORA")
_BAD_RX = re.compile(r"RECUPERACAO JUDICIAL|\bFALID|MASSA FALIDA|EM LIQUIDACAO|\bLIQUIDANTE")

# setor de PE (base da CVM) a partir da divisão CNAE (2 dígitos)
_DIV_SECTOR = {}
for _r, _s in (((1, 3), ["agro"]), ((5, 5), ["mineracao"]), ((6, 6), ["energia"]), ((7, 9), ["mineracao"]),
               ((10, 11), ["agro", "consumo", "industria"]), ((12, 12), ["consumo"]), ((13, 33), ["industria"]),
               ((35, 35), ["energia"]), ((36, 39), ["infra"]), ((41, 43), ["imob", "infra"]), ((45, 47), ["consumo"]),
               ((49, 53), ["logistica"]), ((55, 56), ["consumo"]), ((58, 63), ["tech"]), ((64, 66), ["financeiro"]),
               ((68, 68), ["imob"]), ((85, 85), ["educacao"]), ((86, 88), ["saude"]), ((90, 96), ["consumo"])):
    for _d in range(_r[0], _r[1] + 1):
        _DIV_SECTOR[f"{_d:02d}"] = _s

_SUB: dict = {}


# ---------------------------------------------------------------------------- utilidades
def _digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s or "").upper())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def _key(s) -> str:
    """Chave para casar nomes de empresa/fundo entre bases (sem pontuação)."""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", _norm(s))).strip()


def fmt_cnae(c) -> str:
    d = _digits(c)
    return f"{d[:4]}-{d[4]}/{d[5:]}" if len(d) == 7 else d


def fmt_cnpj(d) -> str:
    d = _digits(d)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else d


def cnae_desc(c) -> str:
    if not _SUB:
        try:
            _SUB.update(json.loads((config.ASSETS_DIR / "cnae_subclasses.json").read_text(encoding="utf-8")).get("sub") or {})
        except Exception:
            _SUB["_"] = ""
    return _SUB.get(_digits(c), "")


_MUN: dict = {}


def mun_name(code) -> str:
    """Código de município da Receita (4 dígitos) → nome com a grafia do IBGE."""
    if not _MUN:
        try:
            _MUN.update(json.loads((config.ASSETS_DIR / "rfb_municipios.json").read_text(encoding="utf-8")).get("m") or {})
        except Exception:
            _MUN["_"] = ""
    c = str(code or "").strip()
    return _MUN.get(c.zfill(4), c) if c.isdigit() else c


def _is_pj(name: str) -> bool:
    return bool(_PJ_RX.search(_norm(name)))


def _pj_partners(socios) -> list[str]:
    return [n.strip() for n in str(socios or "").split(";") if n.strip() and _is_pj(n)]


def _years(d) -> int | None:
    if not d:
        return None
    try:
        return max(0, (_dt.date.today() - (d if isinstance(d, _dt.date) else _dt.date.fromisoformat(str(d)[:10]))).days // 365)
    except Exception:
        return None


def _mi(v) -> str:
    v = float(v or 0)
    if v >= 1e9:
        return f"R$ {v / 1e9:.1f} bi".replace(".", ",")
    if v >= 1e6:
        return f"R$ {v / 1e6:.1f} mi".replace(".", ",")
    if v >= 1e3:
        return f"R$ {v / 1e3:.0f} mil"
    return f"R$ {v:.0f}"


def _uf_list(ufs) -> str:
    ufs = list(ufs or [])
    if len(ufs) <= 1:
        return "".join(ufs)
    return ", ".join(ufs[:-1]) + " e " + ufs[-1]


def _con():
    import duckdb
    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    return con


def base_path():
    p = config.screening_base_path()
    return p if p and p.exists() else None


def _src(base) -> str:
    nat = ",".join(f"'{n}'" for n in NAT_LTDA_SA)
    return (f"(SELECT substr(cnpj, 1, 8) AS raiz, * FROM read_parquet('{str(base).replace(chr(39), '')}') "
            f"WHERE situacao = '02' AND nat_jur_cod IN ({nat}))")


# ---------------------------------------------------------------------------- empresa à venda
def target(cnpj: str) -> dict:
    """Perfil da empresa à venda: da base local (todos os estabelecimentos) ou, fora dela, da Receita online."""
    d = _digits(cnpj)
    if len(d) != 14:
        raise ValueError("Informe um CNPJ válido (14 dígitos).")
    base = base_path()
    rows = []
    if base:
        con = _con()
        cur = con.execute(f"SELECT cnpj, razao_social, nome_fantasia, matriz, uf, municipio, cnae_prin, cnae_sec, porte, "
                          f"capital_social, data_inicio, simples, mei, socios, n_filiais FROM {_src(base)} WHERE raiz = ?", [d[:8]])
        cols = [c[0] for c in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    if rows:
        m = next((r for r in rows if r["cnpj"] == d), None) or next((r for r in rows if r["matriz"] == 1), rows[0])
        sec = [c for c in str(m.get("cnae_sec") or "").split(",") if len(c) == 7]
        return {"cnpj": d, "cnpj_fmt": fmt_cnpj(d), "raiz": d[:8], "razao": m["razao_social"], "fantasia": m.get("nome_fantasia") or "",
                "cnae": m["cnae_prin"], "cnae_fmt": fmt_cnae(m["cnae_prin"]), "cnae_desc": cnae_desc(m["cnae_prin"]),
                "sec": [{"c": c, "fmt": fmt_cnae(c), "desc": cnae_desc(c)} for c in sec],
                "uf": m["uf"], "municipio": mun_name(m.get("municipio")), "porte": m.get("porte") or "",
                "capital": float(m.get("capital_social") or 0), "idade": _years(m.get("data_inicio")),
                "simples": bool(m.get("simples")), "n_estab": max(len(rows), int(m.get("n_filiais") or 0)),
                "ufs": sorted({r["uf"] for r in rows if r.get("uf")}), "grupos": _pj_partners(m.get("socios")),
                "fonte": "base"}
    from . import pubdata
    p = pubdata.cnpj(d)
    if not p:
        raise ValueError("Não encontrei esse CNPJ na base de empresas nem na Receita agora. Confira o número ou escolha o setor.")
    cn = str(p.get("cnae_cod") or "").zfill(7) if p.get("cnae_cod") else ""
    porte = {"DEMAIS": "05", "EMPRESA DE PEQUENO PORTE": "03", "MICRO EMPRESA": "01"}.get(_norm(p.get("porte")), "")
    return {"cnpj": d, "cnpj_fmt": fmt_cnpj(d), "raiz": d[:8], "razao": p.get("razao_social") or "", "fantasia": p.get("nome_fantasia") or "",
            "cnae": cn, "cnae_fmt": fmt_cnae(cn), "cnae_desc": cnae_desc(cn) or (p.get("cnae") or ""), "sec": [],
            "uf": p.get("uf") or "", "municipio": p.get("municipio") or "", "porte": porte,
            "capital": float(p.get("capital_social") or 0), "idade": _years(p.get("abertura")),
            "simples": bool(p.get("simples")), "n_estab": 1, "ufs": [p.get("uf")] if p.get("uf") else [],
            "grupos": [s["nome"] for s in (p.get("socios") or []) if s.get("nome") and _is_pj(s["nome"])],
            "fonte": "receita"}


# ---------------------------------------------------------------------------- busca
# ---------------------------------------------------------------------------- similaridade de atividades
# Cada CNAE pesa pela RARIDADE (quantas empresas têm) e pela ESPECIFICIDADE (em quantos setores ele aparece
# como secundário). CNAEs "de tudo" (intermediação de negócios, consultoria em gestão, apoio administrativo,
# limpeza, transporte) pesam pouco e não trazem candidatos sozinhos: uma academia que declara "intermediação"
# como secundária não vira compradora de uma empresa de intermediação em saúde.
_STATS: dict = {}
GENERIC_G = 0.6               # acima disso o CNAE é genérico demais para trazer candidatos pelo secundário
MIN_SIM = 0.25                # similaridade mínima para aparecer como comprador estratégico
_NAME_STOP = set("""LTDA ME EPP EIRELI SA S A DE DA DO DAS DOS E EM NA NO NAS NOS PARA COM POR AO A O
    COMERCIO SERVICOS SERVICO BRASIL BRASILEIRA BRASILEIRO NACIONAL GRUPO HOLDING PARTICIPACOES EMPRESA EMPRESAS CIA
    COMPANHIA SOLUCOES SOLUCAO NEGOCIOS ADMINISTRACAO GESTAO ASSESSORIA CONSULTORIA TECNOLOGIA TECH INDUSTRIA
    INDUSTRIAL GERAL GERAIS UNIPESSOAL LIMITADA SOCIEDADE ANONIMA INTERNACIONAL GLOBAL CENTRO REPRESENTACOES
    IMPORTACAO EXPORTACAO DISTRIBUIDORA DISTRIBUICAO PRESTACAO ATIVIDADES SISTEMAS""".split())


def _cnae_stats(base) -> tuple[int, dict]:
    """{cnae: (empresas que têm o CNAE, nº efetivo de setores em que aparece como secundário)} — em memória por base."""
    from pathlib import Path
    import math
    key = str(base)
    try:
        mt = Path(base).stat().st_mtime
    except Exception:
        mt = 0
    hit = _STATS.get(key)
    if hit and hit[0] == mt:
        return hit[1], hit[2]
    con = _con()
    rows = con.execute(f"""
      WITH m AS (SELECT cnae_prin, cnae_sec FROM {_src(base)} WHERE matriz = 1),
      x AS (SELECT cnae_prin AS c, substr(cnae_prin, 1, 2) AS dv, 1 AS p FROM m
            UNION ALL SELECT unnest(string_split(cnae_sec, ',')) AS c, substr(cnae_prin, 1, 2) AS dv, 0 AS p FROM m
            WHERE coalesce(cnae_sec, '') <> '')
      SELECT c, dv, p, count(*) FROM x WHERE length(c) = 7 GROUP BY c, dv, p""").fetchall()
    n = con.execute(f"SELECT count(*) FROM {_src(base)} WHERE matriz = 1").fetchone()[0] or 1
    df: dict = {}
    sec_dv: dict = {}
    for c, dv, p, k in rows:
        df[c] = df.get(c, 0) + k
        if not p:
            sec_dv.setdefault(c, {})[dv] = sec_dv.get(c, {}).get(dv, 0) + k
    stats = {}
    for c, tot in df.items():
        d = sec_dv.get(c) or {}
        t = sum(d.values())
        eff = math.exp(-sum(v / t * math.log(v / t) for v in d.values())) if t >= 50 else 1.0
        stats[c] = (tot, eff)
    _STATS[key] = (mt, n, stats)
    return n, stats


def _gen(stats: dict, c: str) -> float:
    """0 = específico do setor · 1 = genérico (aparece como secundário em ~20+ setores)."""
    eff = (stats.get(c) or (0, 1.0))[1]
    return max(0.0, min(1.0, (eff - 6.0) / 16.0))


def _w(n: int, stats: dict, c: str) -> float:
    import math
    df = (stats.get(c) or (0, 1.0))[0]
    return math.log((n + 1) / (df + 1)) * (1.0 - 0.85 * _gen(stats, c))


def _vec(n, stats, prin: list[str], sec: list[str], extra: dict | None = None) -> dict:
    v: dict = {}
    for c in prin:
        v[c] = max(v.get(c, 0.0), 2.0 * _w(n, stats, c))
    for c in sec[:60]:
        v[c] = max(v.get(c, 0.0), 1.0 * _w(n, stats, c))
    for c, f in (extra or {}).items():
        v[c] = max(v.get(c, 0.0), f * _w(n, stats, c))
    return {c: x for c, x in v.items() if x > 0}


def _cos(a: dict, b: dict) -> float:
    import math
    if not a or not b:
        return 0.0
    dot = sum(x * b.get(c, 0.0) for c, x in a.items())
    if dot <= 0:
        return 0.0
    return dot / (math.sqrt(sum(x * x for x in a.values())) * math.sqrt(sum(x * x for x in b.values())))


def _credit_main(core: list[str], prin: set, sec: set) -> float:
    """Quanto o candidato cobre a ATIVIDADE PRINCIPAL da empresa (0-1)."""
    best = 0.0
    for c in core:
        if c in prin:
            best = max(best, 1.0)
        elif c in sec:
            best = max(best, 0.6)
        elif any(x[:5] == c[:5] for x in prin):
            best = max(best, 0.7)
        elif any(x[:5] == c[:5] for x in sec):
            best = max(best, 0.4)
        elif any(x[:3] == c[:3] for x in prin):
            best = max(best, 0.35)
    return best


def _credit_sec(sw: dict, allc: set) -> float:
    """Quanto o candidato cobre as atividades SECUNDÁRIAS informativas da empresa (0-1). sw = {cnae: peso}."""
    tot = sum(sw.values())
    if not tot:
        return 0.0
    cls = {x[:5] for x in allc}
    got = sum(w if s in allc else 0.5 * w if s[:5] in cls else 0.0 for s, w in sw.items())
    return got / tot


def _stems(*names) -> set:
    toks = set()
    for nm in names:
        for t in re.findall(r"[A-Z]{4,}", _norm(nm)):
            if t not in _NAME_STOP:
                toks.add(t[:6])
    return toks


def _related(base, seeds: list[str], n: int, stats: dict, exclude: set) -> dict:
    """Atividades que andam junto com as da empresa (co-ocorrência na base inteira): {cnae: quantas vezes mais comum}."""
    seeds = [s for s in seeds if s]
    if not seeds:
        return {}
    q = ",".join(f"'{s}'" for s in seeds)
    rx = "(^|,)(" + "|".join(seeds) + ")(,|$)"
    like = " OR ".join(f"cnae_sec LIKE '%{s}%'" for s in seeds)
    con = _con()
    rows = con.execute(f"""
      WITH m AS (SELECT cnae_prin, cnae_sec FROM {_src(base)} WHERE matriz = 1
                 AND (cnae_prin IN ({q}) OR (({like}) AND regexp_matches(coalesce(cnae_sec, ''), '{rx}')))),
      x AS (SELECT cnae_prin AS c FROM m UNION ALL
            SELECT unnest(string_split(cnae_sec, ',')) AS c FROM m WHERE coalesce(cnae_sec, '') <> '')
      SELECT (SELECT count(*) FROM m) AS np, c, count(*) FROM x WHERE length(c) = 7 GROUP BY c""").fetchall()
    if not rows:
        return {}
    np_ = rows[0][0] or 1
    out = {}
    for _np, c, k in rows:
        if c in exclude or _gen(stats, c) >= GENERIC_G:
            continue
        df = (stats.get(c) or (1, 1.0))[0] or 1
        lift = (k / np_) / (df / n)
        if lift >= 3 and k >= max(8, 0.01 * np_):
            out[c] = (lift, k)
    import math
    top = sorted(out.items(), key=lambda kv: -(min(kv[1][0], 50) * math.log(kv[1][1])))[:20]
    return {c: lk[0] for c, lk in top}


def _strategic_raw(base, prin_pool: list[str], sec_pool: list[str], only_big: bool = False) -> list[dict]:
    """Etapa 1: só a MATRIZ de cada candidato (barato). Presença (filiais e UFs) vem depois, só de quem passou.
    only_big: empresas pequenas só interessam pelos sócios pessoa jurídica (grupos e fundos)."""
    con = _con()
    q = lambda xs: ",".join(f"'{x}'" for x in xs) or "''"  # noqa: E731
    sec_cond = "FALSE"
    if sec_pool:
        rx = "(^|,)(" + "|".join(sec_pool) + ")(,|$)"
        like = "(" + " OR ".join(f"cnae_sec LIKE '%{c}%'" for c in sec_pool) + ")"   # pré-filtro barato antes da regex
        sec_cond = f"({like} AND regexp_matches(coalesce(cnae_sec, ''), '{rx}'))"
    cur = con.execute(f"""
      SELECT raiz, cnpj, razao_social AS razao, nome_fantasia AS fantasia, cnae_prin AS cnae, cnae_sec AS sec, uf, municipio,
             porte, capital_social AS capital, data_inicio AS inicio, simples, mei, socio_pj, socios, telefone, n_filiais
      FROM {_src(base)} WHERE matriz = 1 AND (cnae_prin IN ({q(prin_pool)}) OR {sec_cond})
      {"AND ((porte = '05' AND coalesce(simples, 0) = 0 AND coalesce(mei, 0) = 0) OR socio_pj = 1)" if only_big else ""}""")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _presence(base, raizes: list[str]) -> dict:
    """Etapa 2: estabelecimentos e UFs de cada candidato que passou na semelhança."""
    if not raizes:
        return {}
    con = _con()
    con.execute("CREATE TEMP TABLE rz (raiz VARCHAR)")
    con.executemany("INSERT INTO rz VALUES (?)", [[x] for x in raizes])
    cur = con.execute(f"""SELECT b.raiz, count(*), list(DISTINCT b.uf) FROM {_src(base)} b SEMI JOIN rz ON b.raiz = rz.raiz GROUP BY b.raiz""")
    return {r[0]: (r[1], [u for u in (r[2] or []) if u]) for r in cur.fetchall()}


def _name_cnaes(stems: set, n: int, stats: dict) -> list[str]:
    """Palavras do nome da empresa (ex.: SAUDE, HOSPIT) → CNAEs cuja descrição oficial fala disso.
    Ajuda quando a atividade principal declarada é genérica ("intermediação", "consultoria")."""
    if not stems:
        return []
    cnae_desc("0000000")                              # carrega a tabela de descrições
    hits = []
    for c, d in _SUB.items():
        if len(c) != 7 or _gen(stats, c) >= GENERIC_G or (stats.get(c) or (0, 0))[0] < 30:
            continue
        words = {w[:6] for w in re.findall(r"[A-Z]{4,}", _norm(d))}
        if words & stems:
            hits.append(c)
    return sorted(hits, key=lambda c: -_w(n, stats, c))[:8]


def _lookup_by_name(base, names: list[str]) -> dict:
    """Razão social → dados da empresa (para achar a holding/grupo na base)."""
    if not names:
        return {}
    con = _con()
    con.execute("CREATE TEMP TABLE nm (nome VARCHAR)")
    con.executemany("INSERT INTO nm VALUES (?)", [[n] for n in names])
    cur = con.execute(f"""SELECT b.razao_social, any_value(b.cnpj), any_value(b.uf), max(b.capital_social), any_value(b.socios),
                                 any_value(b.cnae_prin)
                          FROM {_src(base)} b JOIN nm ON b.razao_social = nm.nome WHERE b.matriz = 1 GROUP BY b.razao_social""")
    return {r[0]: {"cnpj": r[1], "uf": r[2], "capital": float(r[3] or 0), "socios": r[4] or "", "cnae": r[5]} for r in cur.fetchall()}


def _score(r: dict, tgt: dict | None) -> tuple[int, list[str]]:
    """Nota 0-100: similaridade de atividades pesa mais (até 60); tamanho, escala, região e grupo completam."""
    why = []
    sim, fit = r["sim"], r["fit"]
    p_sim = round(75 * min(1.0, sim / 0.6) ** 1.6 * {"mesma": 1.0, "classe": 0.92, "secundaria": 0.88, "complementar": 0.75}[fit])
    shared = r.get("shared") or []
    if fit == "mesma":
        why.append(f"Mesma atividade principal ({fmt_cnae(r['cnae'])}) e perfil {round(100 * sim)}% parecido")
    elif fit == "classe":
        why.append(f"Atividade irmã ({cnae_desc(r['cnae']) or fmt_cnae(r['cnae'])}), perfil {round(100 * sim)}% parecido")
    elif fit == "secundaria":
        why.append(f"Já exerce a atividade da empresa como secundária; perfil {round(100 * sim)}% parecido")
    else:
        lift = r.get("lift")
        why.append(f"Atividade complementar: {cnae_desc(r['cnae']) or fmt_cnae(r['cnae'])}"
                   + (f" (anda junto com a da empresa à venda {lift:.0f}x mais que a média)".replace(".", ",") if lift else ""))
    if shared:
        why.append("Em comum: " + "; ".join(cnae_desc(c) or fmt_cnae(c) for c in shared[:3]))
    if r.get("name_hit"):
        why.append("Nome indica o mesmo ramo (" + ", ".join(sorted(r["name_hit"]))[:60].title() + ")")
    # capacidade de compra (capital social e porte são só indicação de tamanho)
    cap, tcap = r["capital"], (tgt or {}).get("capital") or 0
    if tcap > 0 and cap > 0:
        x = cap / tcap
        p_cap = 8 if x >= 10 else 6 if x >= 3 else 4 if x >= 1 else 1
        if x >= 1.5:
            why.append(f"Capital social de {_mi(cap)}, {x:.0f}x o da empresa à venda".replace(".", ","))
    else:
        p_cap = 8 if cap >= 50e6 else 6 if cap >= 10e6 else 4 if cap >= 1e6 else 1
        if cap >= 2e6:
            why.append(f"Capital social de {_mi(cap)}")
    n, nufs = r["n_estab"], len(r["ufs"])
    p_esc = max(7 if n >= 20 else 5 if n >= 5 else 3 if n >= 2 else 0, 7 if nufs >= 5 else 5 if nufs >= 3 else 3 if nufs >= 2 else 0)
    if n >= 2:
        why.append(f"{n} estabelecimentos" + (f" em {nufs} UFs ({_uf_list(sorted(r['ufs']))})" if nufs >= 2 else f" em {r['uf']}"))
    p_geo = 0
    tuf = (tgt or {}).get("uf")
    if tuf:
        if tuf in r["ufs"]:
            p_geo = 6
            why.append(f"Já opera em {tuf}, onde está a empresa: sinergia local")
        else:
            p_geo = 2
            why.append(f"Não está em {tuf}: a compra seria expansão geográfica")
    p_grp = 4 if r["grupos"] else 0
    if r["grupos"]:
        why.append(f"Tem grupo ou holding por trás: {r['grupos'][0].title()}" + (f" (+{len(r['grupos']) - 1})" if len(r["grupos"]) > 1 else ""))
    return min(100, p_sim + p_cap + p_esc + p_geo + p_grp), why


def search(params: dict) -> dict:
    base = base_path()
    if not base:
        raise FileNotFoundError("A base de empresas ainda não foi baixada. Clique em \"Baixar base\" no topo desta aba.")
    tgt = None
    if _digits(params.get("cnpj")):
        tgt = target(params["cnpj"])
    core = sorted({_digits(c) for c in (params.get("cnaes") or []) if len(_digits(c)) == 7})
    if not core and tgt and tgt.get("cnae"):
        core = [tgt["cnae"]]
    if not core:
        raise ValueError("Informe o CNPJ da empresa à venda ou escolha ao menos um CNAE.")
    comp = sorted({_digits(c) for c in (params.get("comp") or []) if len(_digits(c)) == 7} - set(core))
    tsec = sorted({s["c"] for s in (tgt or {}).get("sec") or []} - set(core))
    enc = set(params.get("encaixes") or ["mesma", "classe", "secundaria", "complementar"])
    ufs = set(params.get("ufs") or [])
    only_big = params.get("only_big", True)
    bigger = params.get("bigger", True) and tgt is not None
    excl_group = params.get("excl_group", True)
    min_estab = int(params.get("min_estab") or 0)
    min_cap = float(params.get("min_capital") or 0)
    q = _norm(params.get("q") or "")

    n, stats = _cnae_stats(base)
    # perfil da empresa à venda: atividade principal (peso 2), secundárias e as marcadas pelo usuário (peso 1)
    T = _vec(n, stats, core, tsec + comp, {c: 2.0 for c in comp})       # as marcadas pelo usuário pesam o dobro
    seeds = sorted(T, key=lambda c: -T[c])[:3]                       # as atividades que mais caracterizam a empresa
    related = _related(base, seeds, n, stats, set(core) | set(tsec) | set(comp))
    T_full = _vec(n, stats, core, tsec + comp, {c: 0.6 * min(1.0, lift / 8.0) for c, lift in related.items()})
    classes = sorted({c[:5] for c in core})
    sibs = sorted({c for c in stats if c[:5] in classes and c not in core})
    # o candidato entra pela ATIVIDADE PRINCIPAL dele (mesma, irmã, secundária informativa da empresa ou atividade que
    # anda junto) ou por exercer a atividade principal da empresa como secundária. Ter só secundárias em comum não basta.
    informative_core = [c for c in core if _gen(stats, c) < GENERIC_G]
    prin_pool = sorted(set(core) | set(sibs) | {c for c in tsec + comp if _gen(stats, c) < GENERIC_G} | set(related))
    sec_pool = sorted(set(informative_core))
    t_stems = _stems((tgt or {}).get("razao"), (tgt or {}).get("fantasia")) if tgt else set()
    import math
    gen_core = any(_gen(stats, c) >= GENERIC_G for c in core)
    name_cn = []
    if gen_core or len([c for c in tsec + comp if _gen(stats, c) < GENERIC_G]) < 2:
        name_cn = [c for c in _name_cnaes(t_stems, n, stats) if c not in core]
        tsec = tsec + [c for c in name_cn if c not in tsec]
    sec_t = [c for c in tsec + comp if _gen(stats, c) < GENERIC_G]       # secundárias que dizem algo sobre o negócio
    sec_t_set = set(sec_t)
    sw = {c: _w(n, stats, c) * (2.0 if c in comp else 1.5 if c in name_cn else 1.0) for c in sec_t}   # marcadas e o ramo do nome pesam mais
    sw = {c: w for c, w in sw.items() if w > 0}
    w_ref = max(sw.values(), default=1.0)
    g_core = max((_gen(stats, c) for c in core), default=0.0)
    wp = 0.65 * (1.0 - 0.85 * g_core)                                     # principal genérica pesa pouco
    ws = 0.35 if sec_t else 0.0

    raw = _strategic_raw(base, prin_pool, sec_pool, only_big)
    tgt_groups = {_norm(g) for g in (tgt or {}).get("grupos") or []}
    rows, sector_rows, n_bad, n_far = [], [], 0, 0
    core_set = set(core)
    core_divs = {c[:2] for c in core if _gen(stats, c) < GENERIC_G}
    passed = []
    for r in raw:                                      # etapa 1: semelhança (só dados da matriz), do mais barato ao mais caro
        if tgt and r["raiz"] == tgt["raiz"]:
            continue
        sec = [c for c in str(r.pop("sec") or "").split(",") if len(c) == 7]
        cn = r["cnae"]
        if cn in core_set:
            fit = "mesma"
        elif cn[:5] in classes:
            fit = "classe"
        elif informative_core and set(informative_core) & set(sec) and (cn[:2] in core_divs or cn in sec_t_set or cn in related):
            fit = "secundaria"                         # faz como secundária E o negócio principal é do mesmo setor ou vizinho
        elif cn in sec_t_set or cn in related:
            fit = "complementar"
        else:
            n_far += 1                                 # só secundárias em comum: não é comprador natural
            continue
        allc = {cn} | set(sec)
        cov_p = _credit_main(core, {cn}, set(sec))
        cov_s = _credit_sec(sw, allc) if sw else 0.0
        sim_main = (wp * cov_p + ws * cov_s) / (wp + ws)
        rel = 0.0
        if cn in sec_t_set:
            rel = 0.8 * min(1.0, sw.get(cn, 0.0) / w_ref)   # principal dele é uma secundária da empresa (as do ramo pesam mais)
        elif cn in related:
            rel = min(1.0, math.log(related[cn]) / math.log(30))
        sim_rel = 0.55 * rel + 0.45 * cov_s if rel else 0.0
        need = MIN_SIM + (0.10 if fit == "complementar" else 0.0)
        if max(sim_main, sim_rel) + 0.12 < need:     # nem com o bônus do nome chegaria lá
            n_far += 1
            continue
        nm = _norm(r["razao"])
        if _BAD_RX.search(nm):
            n_bad += 1
            continue
        stems = _stems(r["razao"], r.get("fantasia")) & t_stems if t_stems else set()
        if fit == "mesma" and gen_core and cov_s < 0.3 and not stems:
            n_far += 1                                 # principal genérica: sem o resto do perfil nem o ramo no nome, não conta
            continue
        if fit == "complementar" and cov_s < 0.2 and not stems and rel < 0.6:
            n_far += 1                                 # complementar precisa de mais evidência que só a atividade vizinha
            continue
        focus = _cos(T_full, _vec(n, stats, [cn], sec))   # conglomerado difuso perde até 25%
        sim = max(sim_main, sim_rel) * (0.75 + 0.25 * focus)
        if stems:
            sim = min(1.0, sim + 0.06 * min(2, len(stems)))
        if sim < need:
            n_far += 1
            continue
        r["sim"], r["fit"], r["name_hit"] = sim, fit, stems
        r["lift"] = related.get(cn)
        r["shared"] = sorted((c for c in allc if c in T and _gen(stats, c) < GENERIC_G), key=lambda c: -T[c])
        r["capital"] = float(r["capital"] or 0)
        r["grupos"] = _pj_partners(r.pop("socios"))
        r["mesmo_grupo"] = bool(tgt_groups and tgt_groups & {_norm(g) for g in r["grupos"]})
        # filtros que não dependem de filiais/UFs: aplicados antes da etapa cara (quem é do setor segue para os grupos)
        r["_elig"] = (fit in enc and not (excl_group and r["mesmo_grupo"])
                      and not (only_big and (r["porte"] != "05" or r["simples"] or r["mei"]))
                      and r["capital"] >= min_cap
                      and not (q and q not in nm and q not in _norm(r.get("fantasia"))))
        if r["_elig"] or fit in ("mesma", "classe", "secundaria"):
            passed.append(r)
    # setor muito grande (ex.: software): para os grupos consolidadores bastam as empresas mais parecidas
    only_sector = sorted((r for r in passed if not r["_elig"]), key=lambda r: -r["sim"])
    passed = [r for r in passed if r["_elig"]] + only_sector[:6000]
    pres = _presence(base, [r["raiz"] for r in passed])   # etapa 2: filiais e UFs só de quem passou
    for r in passed:
        nm = _norm(r["razao"])
        n_e, uf_l = pres.get(r["raiz"], (1, [r["uf"]]))
        fit = r["fit"]
        r["ufs"] = sorted(set(u for u in uf_l if u))
        r["n_estab"] = max(int(n_e or 1), int(r.get("n_filiais") or 0))
        r["n_mesma"] = 1 if fit == "mesma" else 0
        r["cnae_match"] = r["cnae"] if r["cnae"] in core_set else core[0]
        if fit in ("mesma", "classe", "secundaria"):
            sector_rows.append(r)                      # grupos consolidadores e fundos olham o setor (já filtrado pela semelhança)
        if not r.pop("_elig"):
            continue
        if bigger and not (r["capital"] >= (tgt["capital"] or 0) or r["n_estab"] > (tgt["n_estab"] or 1)):
            continue
        if ufs and not (ufs & set(r["ufs"])):
            continue
        if r["n_estab"] < min_estab:
            continue
        r["score"], r["motivos"] = _score(r, tgt)
        rows.append(r)
    rows.sort(key=lambda r: (-r["score"], -r["sim"], -r["n_estab"], -r["capital"]))

    gcand = _group_candidates(sector_rows)
    holds = sorted({g for r in sector_rows for g in r["grupos"] if _HOLD_RX.search(_norm(g)) and not _FUND_RX.search(_norm(g))})
    info = _lookup_by_name(base, sorted({orig for orig, _ in gcand.values()} | set(holds[:6000])))
    groups = _groups(gcand, info, tgt_groups, ufs)
    funds = _funds(sector_rows, core, info)
    out_rows = [{"cnpj": r["cnpj"], "cnpj_fmt": fmt_cnpj(r["cnpj"]), "razao": r["razao"], "fantasia": r.get("fantasia") or "",
                 "cnae": fmt_cnae(r["cnae"]), "cnae_desc": cnae_desc(r["cnae"]), "fit": r["fit"],
                 "fit_label": ENCAIXE_LABEL[r["fit"]], "similar": round(100 * r["sim"]), "uf": r["uf"],
                 "municipio": mun_name(r.get("municipio")), "ufs": r["ufs"], "n_estab": r["n_estab"], "capital": r["capital"],
                 "porte": r["porte"], "idade": _years(r.get("inicio")), "grupos": [g.title() for g in r["grupos"]],
                 "telefone": r.get("telefone") or "", "score": r["score"],
                 "tier": "A" if r["score"] >= 60 else "B" if r["score"] >= 45 else "C", "motivos": r["motivos"]} for r in rows]
    by_fit = {}
    for r in out_rows:
        by_fit[r["fit"]] = by_fit.get(r["fit"], 0) + 1
    return {"target": tgt, "core": [{"c": c, "fmt": fmt_cnae(c), "desc": cnae_desc(c), "generico": _gen(stats, c) >= GENERIC_G} for c in core],
            "comp": [{"c": c, "fmt": fmt_cnae(c), "desc": cnae_desc(c)} for c in comp],
            "related": [{"c": c, "fmt": fmt_cnae(c), "desc": cnae_desc(c), "lift": round(l, 1)} for c, l in related.items()],
            "strategic": out_rows, "n_strategic": len(out_rows), "by_fit": by_fit, "n_far": n_far,
            "groups": groups, "funds": funds["rows"], "funds_base": funds["base"],
            "n_sector": len({r["raiz"] for r in sector_rows}), "n_bad": n_bad, "base": base.name,
            "ufs_base": UFS_BASE}


# ---------------------------------------------------------------------------- grupos consolidadores
def _group_candidates(sector_rows: list[dict]) -> dict:
    """Sócio PJ (nome normalizado) → (nome como está na Receita, empresas do setor), só quem tem 2 ou mais."""
    by: dict[str, tuple[str, list[dict]]] = {}
    for r in sector_rows:
        for g in r["grupos"]:
            by.setdefault(_norm(g), (g, []))[1].append(r)
    return {k: v for k, v in by.items() if len({x["raiz"] for x in v[1]}) >= 2 and not _BAD_RX.search(k)}


def _groups(cand: dict, info: dict, tgt_groups: set, ufs: set) -> list[dict]:
    out = []
    for k, (orig, emps) in cand.items():
        seen, uniq = set(), []
        for e in emps:
            if e["raiz"] not in seen:
                seen.add(e["raiz"])
                uniq.append(e)
        all_ufs = sorted({u for e in uniq for u in e["ufs"]})
        if ufs and not (ufs & set(all_ufs)):
            continue
        n_est = sum(e["n_estab"] for e in uniq)
        kind = "fundo" if _FUND_RX.search(k) else "holding" if _HOLD_RX.search(k) else "operacional"
        own = info.get(orig) or {}
        score = min(100, 25 + 10 * min(len(uniq), 6) + (10 if n_est >= 50 else 6 if n_est >= 10 else 3 if n_est >= 4 else 0)
                    + (5 if len(all_ufs) >= 3 else 3 if len(all_ufs) >= 2 else 0))
        why = [f"Já controla {len(uniq)} empresas do setor, com {n_est} estabelecimentos"]
        if len(all_ufs) >= 2:
            why.append(f"Presente em {_uf_list(all_ufs)}")
        if kind == "fundo":
            why.append("É um fundo de investimento: comprador financeiro com plataforma no setor")
        elif kind == "holding":
            why.append("Holding de participações: perfil de quem compra e junta empresas")
        out.append({"nome": k.title(), "tipo": kind, "cnpj": own.get("cnpj") or "", "cnpj_fmt": fmt_cnpj(own.get("cnpj") or ""),
                    "uf": own.get("uf") or "", "n_emp": len(uniq), "n_estab": n_est, "ufs": all_ufs,
                    "do_alvo": k in tgt_groups, "score": score, "motivos": why,
                    "empresas": [{"razao": e["razao"], "cnpj_fmt": fmt_cnpj(e["cnpj"]), "uf": e["uf"], "n_estab": e["n_estab"],
                                  "fit": ENCAIXE_LABEL[e["fit"]], "capital": e["capital"]}
                                 for e in sorted(uniq, key=lambda e: -e["n_estab"])]})
    out.sort(key=lambda g: (g["do_alvo"], -g["score"], -g["n_estab"]))
    return out


# ---------------------------------------------------------------------------- fundos de PE
def sectors_for(core: list[str]) -> list[str]:
    out = []
    for c in core:
        for s in _DIV_SECTOR.get(c[:2], []):
            if s not in out:
                out.append(s)
    return out


def _funds(sector_rows: list[dict], core: list[str], info: dict) -> dict:
    from . import investors
    try:
        d = investors._load()
    except FileNotFoundError:
        d = None
    if not d:
        return {"rows": [], "base": None}
    fips = d.get("fips") or {}
    fip_by_key = {}
    for c, f in fips.items():
        fip_by_key.setdefault(_key(f["nome"]), c)

    def find_fip(name: str):
        k = _key(name)
        if k in fip_by_key:
            return fip_by_key[k]
        if len(k) >= 40:                               # a Receita corta nomes longos: casa pelo começo
            for kk, c in fip_by_key.items():
                if kk.startswith(k) or k.startswith(kk):
                    return c
        return None

    # 1) fundos sócios de empresas do setor (direto ou via holding)
    hits: dict[str, list[dict]] = {}
    holds = {}
    for r in sector_rows:
        for g in r["grupos"]:
            if _FUND_RX.search(_norm(g)):
                c = find_fip(g)
                if c:
                    hits.setdefault(c, []).append({"empresa": r["razao"], "uf": r["uf"], "via": ""})
            elif _HOLD_RX.search(_norm(g)):
                holds.setdefault(g, []).append(r)
    if holds:
        for h, emps in holds.items():
            for g in _pj_partners((info.get(h) or {}).get("socios")):
                if _FUND_RX.search(_norm(g)):
                    c = find_fip(g)
                    if c:
                        for r in emps:
                            hits.setdefault(c, []).append({"empresa": r["razao"], "uf": r["uf"], "via": h.title()})

    # 2) gestoras com fundos de PE no setor (pelo nome/tipo do fundo)
    secs = set(sectors_for(core))
    year = _dt.date.today().year
    gps: dict[str, dict] = {}
    for c, f in fips.items():
        if not f.get("gp_cnpj") or f.get("gp_pf") or "agrocred" in (f.get("est") or []):
            continue
        g = gps.setdefault(f["gp_cnpj"], {"id": f["gp_cnpj"], "nome": f["gp"], "fips": [], "sec": [], "inv": []})
        if f.get("ativo"):
            g["fips"].append(c)
            if secs & set(f.get("set") or []):
                g["sec"].append(c)
        if c in hits:
            g["inv"].extend({**h, "fip": f["nome"]} for h in hits[c])
    n_lps = {g["id"]: len(g.get("lps") or []) for g in d.get("gps") or []}
    rows = []
    for g in gps.values():
        act = [fips[c] for c in g["fips"]]
        cot = sum(f.get("n_cot") or 0 for f in act)
        lps = n_lps.get(g["id"], 0)
        # gestora de verdade capta de vários investidores; administradora/veículo estruturado tem 2 ou 3 cotistas por fundo
        real = not _ADMIN_RX.search(_norm(g["nome"])) and (lps >= 10 or (act and cot / len(act) >= 8))
        estr0 = {e for f in act for e in (f.get("est") or [])}
        ult0 = max((f.get("ano") or 0 for f in act), default=0)
        # generalista: growth/buyout com fundo recente (entra em todo setor, com nota menor)
        comprom0 = sum((f.get("comprom") or f.get("pl") or 0) for f in act)
        n_growth = sum(1 for f in act if "growth" in (f.get("est") or []) and "infra" not in (f.get("est") or [])
                       and "infra" not in (f.get("set") or []))
        g["geral"] = (real and n_growth >= max(2, len(act) / 2) and ult0 >= year - 4 and lps >= 5 and comprom0 >= 300e6)
        if not g["inv"] and not real:
            continue
        if not g["sec"] and not g["inv"] and not g["geral"]:
            continue
        act = [fips[c] for c in g["fips"]]
        sec = [fips[c] for c in g["sec"]]
        estr = sorted({e for f in act for e in (f.get("est") or [])})
        ult = max((f.get("ano") or 0 for f in act), default=0) or None
        comprom_sec = sum((f.get("comprom") or f.get("pl") or 0) for f in sec)
        only_vc = estr and set(estr) <= {"venture"}
        score = 0
        why = []
        if g["inv"]:
            emp = sorted({i["empresa"].title() for i in g["inv"]})
            score += 45
            why.append(f"Já tem investida no setor: {emp[0]}" + (f" (+{len(emp) - 1})" if len(emp) > 1 else ""))
        if sec:
            score += min(30, 12 + 6 * len(sec))
            why.append(f"{len(sec)} fundo(s) de PE com tese no setor" + (f", {_mi(comprom_sec)} comprometidos" if comprom_sec else ""))
        elif not g["inv"]:
            tot = sum((f.get("comprom") or f.get("pl") or 0) for f in act)
            score += 10 + (5 if tot >= 5e9 else 0)
            why.append(f"Gestora generalista (growth / buyout), {_mi(tot)} comprometidos em {len(act)} fundos")
        if ult and ult >= year - 3:
            score += 15
            why.append(f"Lançou fundo em {ult}: deve ter capital para investir")
        if len(act) >= 3:
            score += 5
        if lps >= 15:
            score += 5
            why.append(f"{lps} investidores institucionais nos fundos dela")
        if only_vc:
            score -= 15
            why.append("Foco em venture: costuma comprar participações menores, em empresas jovens")
        rows.append({"id": g["id"], "nome": g["nome"], "cnpj_fmt": fmt_cnpj(g["id"]), "n_fips": len(act), "n_sec": len(sec),
                     "comprom_sec": round(comprom_sec), "ultimo": ult, "estrat": [investors.STRAT_LABEL.get(e, e) for e in estr],
                     "setores": [investors.SECTOR_LABEL.get(s, s) for s in sorted({s for f in sec for s in f.get("set") or []} & secs)],
                     "investidas": g["inv"][:12], "fundos_setor": [f["nome"] for f in sec][:8],
                     "comprom": round(sum((f.get("comprom") or f.get("pl") or 0) for f in act)), "n_lps": lps,
                     "tipo": "investida" if g["inv"] else "tese" if sec else "generalista",
                     "score": max(0, min(100, score)), "motivos": why})
    rows.sort(key=lambda r: (-r["score"], -r["comprom_sec"], -r["comprom"]))
    gen = [r for r in rows if r["tipo"] == "generalista"]
    if len(gen) > 40:                                  # generalistas: só as 40 maiores, para não virar ruído
        keep = {id(r) for r in sorted(gen, key=lambda r: -r["comprom"])[:40]}
        rows = [r for r in rows if r["tipo"] != "generalista" or id(r) in keep]
    return {"rows": rows, "base": {"ref_month": d.get("ref_month"), "sectors": [investors.SECTOR_LABEL.get(s, s) for s in secs]}}


# ---------------------------------------------------------------------------- Excel
def export_xlsx(params: dict, out_path: str) -> dict:
    from . import planilha as P
    res = search(params)
    tgt = res["target"]
    wb = P.livro()
    pares = []
    if tgt:
        pares += [("Empresa à venda", f"{tgt['razao']} ({tgt['cnpj_fmt']})"),
                  ("Atividade", f"{tgt['cnae_fmt']} {tgt['cnae_desc']}"),
                  ("Sede", f"{tgt['municipio']}/{tgt['uf']}"),
                  ("Estabelecimentos", f"{tgt['n_estab']} em {_uf_list(tgt['ufs'])}"),
                  ("Capital social", _mi(tgt["capital"]))]
    pares += [("CNAEs do negócio", "; ".join(f"{c['fmt']} {c['desc']}" for c in res["core"])),
              ("Atividades com mais peso", "; ".join(f"{c['fmt']} {c['desc']}" for c in res["comp"]) or "—"),
              ("Atividades que andam junto", "; ".join(f"{c['fmt']} {c['desc']}" for c in res.get("related") or []) or "—"),
              ("Como a semelhança é medida", "Perfil de atividades (CNAE principal e secundários, com peso menor para CNAEs genéricos), "
                                             "atividades que costumam andar junto na base da Receita e o ramo indicado no nome. "
                                             "Tamanho, presença e grupo completam a nota.")]
    contagem = [("Compradores estratégicos", str(res["n_strategic"])), ("Grupos consolidadores", str(len(res["groups"]))),
                ("Fundos de PE", str(len(res["funds"])))]
    titulo = tgt["razao"] if tgt else "Setor: " + (res["core"][0]["desc"] if res["core"] else "—")
    P.pagina(P.aba(wb, "Resumo"), "Lista de compradores", titulo,
             "Gerado em " + _dt.datetime.now().strftime("%d/%m/%Y %H:%M"),
             [("h", "A empresa e o setor"), *[("kv", a, b) for a, b in pares], ("h", "Quantos compradores"),
              *[("kv", a, b) for a, b in contagem]])

    P.tabela(P.aba(wb, "Estratégicos"),
             [("Nota", 8, "int"), ("Faixa", 8, "centro"), ("Parecido (%)", 11, "int"), ("Empresa", 44), ("CNPJ", 20), ("Encaixe", 22),
              ("Atividade principal", 40), ("Sede", 22), ("UFs com estabelecimentos", 22), ("Estabelecimentos", 14, "int"),
              ("Capital social (R$)", 18, "dinheiro"), ("Idade (anos)", 11, "int"), ("Grupo / holding", 36), ("Telefone cadastral", 18),
              ("Por que é comprador", 90)],
             [[r["score"], r["tier"], r["similar"], r["razao"], r["cnpj_fmt"], r["fit_label"], f"{r['cnae']} {r['cnae_desc']}",
               f"{r['municipio']}/{r['uf']}", ", ".join(r["ufs"]), r["n_estab"], round(r["capital"]), r["idade"],
               "; ".join(r["grupos"]), r["telefone"], " · ".join(r["motivos"])] for r in res["strategic"][:3000]],
             quebra=(15,), fixas=4)
    P.tabela(P.aba(wb, "Grupos consolidadores"),
             [("Nota", 8, "int"), ("Grupo", 46), ("Tipo", 16), ("CNPJ do grupo", 20), ("Empresas do setor", 12, "int"),
              ("Estabelecimentos", 14, "int"), ("UFs", 22), ("Por que é comprador", 80), ("Empresas que já controla", 90)],
             [[g["score"], g["nome"], {"fundo": "Fundo", "holding": "Holding", "operacional": "Empresa"}[g["tipo"]] + (" (da empresa à venda)" if g["do_alvo"] else ""),
               g["cnpj_fmt"], g["n_emp"], g["n_estab"], ", ".join(g["ufs"]), " · ".join(g["motivos"]),
               "; ".join(f"{e['razao']} ({e['uf']})" for e in g["empresas"][:30])] for g in res["groups"]],
             quebra=(8, 9), fixas=2)
    P.tabela(P.aba(wb, "Fundos de PE"),
             [("Nota", 8, "int"), ("Gestora", 44), ("CNPJ", 20), ("Fundos de PE ativos", 12, "int"), ("Fundos com tese no setor", 12, "int"),
              ("Comprometido no setor (R$)", 18, "dinheiro"), ("Último fundo", 10, "ano"), ("Estratégias", 34),
              ("Investidas no setor (Receita)", 60), ("Por que é comprador", 80)],
             [[f["score"], f["nome"], f["cnpj_fmt"], f["n_fips"], f["n_sec"], f["comprom_sec"], f["ultimo"], ", ".join(f["estrat"]),
               "; ".join(f"{i['empresa']}" + (f" (via {i['via']})" if i["via"] else "") for i in f["investidas"]), " · ".join(f["motivos"])]
              for f in res["funds"]],
             quebra=(9, 10), fixas=2)
    notes = [
        "Fontes: base pública da Receita Federal (CNPJ: atividade, estabelecimentos, porte, capital social e sócios pessoa jurídica) "
        "e dados abertos da CVM (fundos de PE e gestoras).",
        "Cobertura da base de empresas: " + ", ".join(UFS_BASE) + ". Só empresas ativas Ltda e S.A.",
        "Semelhança (0-100%, estratégicos): compara o perfil de atividades inteiro (CNAE principal e secundários). Cada CNAE pesa pela "
        "raridade e pela especificidade: os genéricos, que aparecem em empresas de muitos setores (ex.: intermediação de negócios, "
        "consultoria em gestão, apoio administrativo), quase não contam. Também entram as atividades que costumam andar junto com as da "
        "empresa na base da Receita (complementares) e o ramo indicado no nome. Quem só tem atividades secundárias em comum fica de fora.",
        "Nota de 0 a 100 (estratégicos): semelhança (até 75, com peso menor para atividade complementar), capital social em relação à "
        "empresa à venda (até 8), escala em estabelecimentos e UFs (até 7), presença na UF da empresa (até 6) e grupo/holding por trás (4).",
        "Grupos consolidadores: sócios pessoa jurídica que aparecem em duas ou mais empresas do setor na Receita.",
        "Fundos de PE: gestoras com fundos cujo nome/tipo indica o setor (CVM) e fundos que são sócios de empresas do setor, "
        "direto ou por meio de uma holding (Receita).",
        "Faturamento não existe nas bases públicas: porte e capital social são só indicações de tamanho. Confirme antes de contatar.",
        "Empresas em recuperação judicial, falidas ou em liquidação ficam de fora. Nomes de sócios pessoa física não aparecem.",
    ]
    P.pagina(P.aba(wb, "Método e fontes"), "Lista de compradores", "Método e fontes", "",
             [("p", t) for t in notes], larguras=(130,))
    P.salvar(wb, out_path)
    return {"n": res["n_strategic"], "groups": len(res["groups"]), "funds": len(res["funds"]), "target": tgt}


def write_sidecar(out_path, tgt: dict | None, core: list) -> None:
    """Sidecar para o Histórico e para a pasta do deal no Pipeline (liga pelo CNPJ)."""
    from pathlib import Path
    p = Path(out_path)
    sector = (core[0]["desc"] if core else "")
    meta = {"kind": "compradores", "sector": sector, "setor_alvo": sector, "host": socket.gethostname(),
            "author": config.user_name(), "analyst": config.analyst_initials()}
    if tgt:
        meta.update({"cnpj": tgt["cnpj"], "uf": tgt["uf"]})
    p.with_suffix(".json").write_text(json.dumps({"company_name": (tgt or {}).get("razao") or f"Setor: {sector}", "verdict": "",
                                                  "_meta": meta}, ensure_ascii=False, indent=2), encoding="utf-8")
