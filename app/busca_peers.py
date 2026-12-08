"""Acha na base da Receita as empresas (peers) que a IA citou para um subsetor descrito em palavras.

Por que assim: o CNAE é largo demais (squad as a service e software médico dividem o 6201-5/01) e a base da Receita
não descreve o negócio. Quem sabe QUAIS empresas fazem exatamente a atividade é a IA (conhecimento + busca na web);
o trabalho pesado e de graça é localizar cada uma na base, sem confundir com homônimos:

  1. pelo CNPJ que a IA deu, só se o nome conferir (CNPJ inventado cai fora);
  2. pelo domínio do site da empresa no e-mail do cadastro (ex.: @fcamara.com.br);
  3. pelo nome (fantasia ou começo da razão social), conferindo CNAE e UF da sede para não pegar homônimo
     (ex.: "UDS Sistemas", no PR, não é a UDS de Goiânia).

Mais um reforço opcional: termos MUITO específicos do ramo no nome (ex.: "vending"), só dentro dos CNAEs do ramo e
sem as palavras que indicam outra atividade. Tudo numa única leitura da base (DuckDB + RE2). Sem rede e sem IA.
"""
from __future__ import annotations

import re
import unicodedata

# termos que casariam meio Brasil: nunca viram termo de busca no nome
GENERICOS = {
    "TECNOLOGIA", "TECH", "SOFTWARE", "SISTEMAS", "SISTEMA", "DIGITAL", "SOLUCOES", "SOLUCAO", "CONSULTORIA", "SERVICOS",
    "SERVICO", "GESTAO", "INFORMATICA", "COMERCIO", "BRASIL", "GRUPO", "HOLDING", "PARTICIPACOES", "LTDA", "EMPRESA",
    "NEGOCIOS", "INOVACAO", "DESENVOLVIMENTO", "TI", "IT", "DATA", "DADOS", "CLOUD", "LABS", "LAB", "APP", "WEB", "NET",
}
# sufixos e palavras que não identificam a empresa
_SUFIXOS = {"LTDA", "SA", "S", "A", "ME", "EPP", "EIRELI", "SS", "SOCIEDADE", "LIMITADA", "ANONIMA", "CIA", "E", "DE", "DO",
            "DA", "DOS", "DAS"}
# domínios que não são da empresa (e-mail pessoal, redes sociais)
_DOMINIOS_FORA = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "uol.com.br", "bol.com.br",
                  "terra.com.br", "icloud.com", "live.com", "globo.com", "ig.com.br", "msn.com", "hotmail.com.br",
                  "linkedin.com", "instagram.com", "facebook.com", "github.com", "medium.com", "youtube.com", "x.com",
                  "twitter.com", "wixsite.com", "google.com", "gov.br", "com.br", "com"}
_HOLDING = ("6462", "6463")
_ACENTOS = {"A": "AÁÀÂÃÄ", "E": "EÉÈÊË", "I": "IÍÌÎÏ", "O": "OÓÒÔÕÖ", "U": "UÚÙÛÜ", "C": "CÇ"}
NAT_LTDA_SA = ("2062", "2240", "2054", "2046", "2038")
ACEITA = 80            # pontuação mínima para dizer que achou a empresa citada
TALVEZ = 58            # abaixo de ACEITA: aparece como "talvez seja" para o usuário confirmar


def norm(s) -> str:
    """Maiúsculas, sem acento, pontuação vira espaço: 'F. Câmara & Cia' → 'F CAMARA CIA'."""
    t = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", t).split())


def compacto(s) -> str:
    return norm(s).replace(" ", "")


def _sem_sufixo(s) -> str:
    toks = norm(s).split()
    while toks and toks[-1] in _SUFIXOS:
        toks.pop()
    return "".join(toks)


def dominio(site) -> str:
    """'https://www.FCamara.com.br/sobre' → 'fcamara.com.br' ('' se não for um domínio próprio)."""
    s = str(site or "").strip().lower()
    s = re.sub(r"^[a-z]+://", "", s).split("/")[0].split("?")[0].split("@")[-1]
    s = re.sub(r"^www\d?\.", "", s).strip(".")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", s) or s in _DOMINIOS_FORA:
        return ""
    return s


def cnpj_basico(c) -> str:
    """Raiz de 8 dígitos de um CNPJ válido (14 dígitos com DV conferido) ou de uma raiz de 8 dígitos."""
    d = re.sub(r"\D", "", str(c or ""))
    if len(d) == 8:
        return d
    if len(d) != 14 or len(set(d)) == 1:
        return ""

    def dv(base, pesos):
        r = sum(int(a) * b for a, b in zip(base, pesos)) % 11
        return "0" if r < 2 else str(11 - r)
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    if dv(d[:12], p1) != d[12] or dv(d[:13], [6] + p1) != d[13]:
        return ""
    return d[:8]


def _classe(ch: str) -> str:
    return f"[{_ACENTOS[ch]}]" if ch in _ACENTOS else ch


def nome_regex(marca: str) -> str:
    """Padrão RE2 (vale no DuckDB e no Python) que acha a marca no nome em maiúsculas com acento:
    'MB Labs' casa 'MBLABS', 'MB LABS' e 'MB-LABS'; marca curta exige palavra inteira."""
    toks = norm(marca).split()
    while toks and toks[-1] in _SUFIXOS:
        toks.pop()
    if not toks:
        return ""
    corpo = "[^A-Z0-9]{0,3}".join("".join(_classe(ch) for ch in t) for t in toks)
    fim = "([^A-Z0-9]|$)" if len("".join(toks)) <= 4 else ""
    return f"(^|[^A-Z0-9]){corpo}{fim}"


def termo_regex(termo: str) -> str:
    """Termo do ramo no nome, como palavra inteira (plural vale): 'self service' casa SELF SERVICE, SELF-SERVICE e
    SELFSERVICE; 'squad' casa SQUAD e SQUADS, mas não SQUADRA."""
    toks = norm(termo).split()
    if not toks or "".join(toks) in GENERICOS or len("".join(toks)) < 4:
        return ""
    return "(^|[^A-Z0-9])" + "[^A-Z0-9]{0,2}".join("".join(_classe(ch) for ch in t) for t in toks) + "S?([^A-Z]|$)"


# seções da CNAE por divisão (2 primeiros dígitos): "vizinho" = mesma seção (ex.: 62 e 63 são ambas Informação e Comunicação)
_SECOES = [(1, 3, "A"), (5, 9, "B"), (10, 33, "C"), (35, 35, "D"), (36, 39, "E"), (41, 43, "F"), (45, 47, "G"), (49, 53, "H"),
           (55, 56, "I"), (58, 63, "J"), (64, 66, "K"), (68, 68, "L"), (69, 75, "M"), (77, 82, "N"), (84, 84, "O"), (85, 85, "P"),
           (86, 88, "Q"), (90, 93, "R"), (94, 96, "S"), (97, 97, "T"), (99, 99, "U")]


def _secao(cnae: str) -> str:
    try:
        d = int(str(cnae)[:2])
    except ValueError:
        return ""
    return next((s for a, b, s in _SECOES if a <= d <= b), "")


def compat_cnae(cnae_prin: str, cnae_sec: str, core: list[str]) -> int:
    """3 = CNAE principal é do ramo; 2 = principal na mesma seção da CNAE (vizinho); 1 = holding ou só um secundário do
    ramo; 0 = outro ramo. Sem CNAEs do ramo, tudo é vizinho (2)."""
    p = re.sub(r"\D", "", str(cnae_prin or ""))
    if not core:
        return 2
    if any(p.startswith(c) for c in core):
        return 3
    if p.startswith(_HOLDING):
        return 1
    if _secao(p) and _secao(p) in {_secao(c) for c in core}:
        return 2
    sec = "," + str(cnae_sec or "")
    return 1 if any(f",{c}" in sec for c in core) else 0


_AJ_NOME = {3: 8, 2: -6, 1: -8, 0: -20}
_AJ_SITE = {3: 5, 2: 0, 1: -10, 0: -20}


def pontua(emp: dict, row: dict, core: list[str]) -> tuple[int, str]:
    """Quanto a linha da base parece ser a empresa citada (0 = não é) e por qual via. Aceita de ACEITA para cima:
    razão social igual à que a IA deu, CNPJ com nome conferindo, domínio do site no e-mail do cadastro, ou nome
    (fantasia igual / razão começando pela marca) com CNAE do ramo ou vizinho."""
    raz, fan = str(row.get("razao_social") or ""), str(row.get("nome_fantasia") or "")
    craz, cfan = _sem_sufixo(raz), _sem_sufixo(fan)
    marca = _sem_sufixo(emp.get("nome"))
    raz_ia = _sem_sufixo(emp.get("razao_social"))
    compat = compat_cnae(row.get("cnae_prin"), row.get("cnae_sec"), core)
    uf_ia = str(emp.get("uf") or "").strip().upper()[:2]
    uf_ruim = len(uf_ia) == 2 and uf_ia != str(row.get("uf") or "").upper()
    nome_ok = len(marca) >= 3 and (marca in craz or marca in cfan)
    tok1 = (norm(emp.get("nome")).split() or [""])[0]
    parcial = len(tok1) >= 3 and (craz.startswith(tok1) or cfan.startswith(tok1))
    raz_ok = len(raz_ia) >= 6 and (raz_ia == craz or (len(raz_ia) >= 12 and craz.startswith(raz_ia)))

    best, via = 0, ""
    # 1) CNPJ dado pela IA: só vale se o nome conferir (senão é CNPJ errado ou inventado)
    if emp.get("_basico") and str(row.get("cnpj") or "")[:8] == emp["_basico"] and (nome_ok or raz_ok):
        best, via = 100, "cnpj"
    # 2) domínio do site da empresa no e-mail do cadastro
    dom = emp.get("_dominio")
    em = str(row.get("email") or "").lower()
    if dom and (em.endswith("@" + dom) or em.endswith("." + dom)):
        s = 92 + (5 if nome_ok else 2 if parcial else -8) + _AJ_SITE[compat] - (10 if uf_ruim else 0)
        if s > best:
            best, via = s, "site"
    # 3) nome. O CNAE pesa pouco (o nicho se espalha por vários CNAEs: Mercado Pago está como "cobrança"); pesam o
    #    quanto o nome é raro na base, o porte (a IA cita empresas conhecidas) e a UF da sede.
    s, chave = 0, marca
    if raz_ok:
        s = 95 + _AJ_NOME[compat]
    elif marca:
        igual = bool(cfan) and cfan == marca
        comeca = craz.startswith(marca) or (bool(cfan) and cfan.startswith(marca))
        if igual or comeca:
            s = (82 if igual else 78) + (6 if igual and craz.startswith(marca) else 0)
        elif (parcial and len(tok1) >= 6 and tok1 not in GENERICOS       # "Vendpago Telemetria" → VENDPAGO SOLUÇÕES…,
              and 0 < (emp.get("_n_nome") or {}).get(tok1, 99) <= 3):    # só se a 1ª palavra for rara (TICKET não é)
            s, chave = 70, tok1
        if s:
            aj = _AJ_NOME[compat]
            if compat == 0 and len(chave) >= 8:                          # nome longo e raro: o CNAE diz pouco
                aj = -12
            n = emp.get("_n_nome", {}).get(chave)                        # quantas empresas ativas começam por esse nome
            s += aj + (6 if len(chave) >= 8 else 3 if len(chave) >= 6 else -8 if len(chave) <= 4 else 0)
            s += 0 if n is None else 6 if n == 1 else 3 if n <= 3 else -6 if n > 8 else 0
            s += _tamanho(row)
    if s:
        s += (-12 if uf_ruim else 4 if len(uf_ia) == 2 else 0)
        if s > best:
            best, via = s, "nome"
    return max(best, 0), via


def _tamanho(row: dict) -> int:
    """A IA cita empresas conhecidas: porte "Demais" fora do Simples soma; micro ou do Simples tira."""
    if row.get("simples") or str(row.get("porte") or "") == "01":
        return -8
    b = 6 if str(row.get("porte") or "") == "05" else 0
    return b + (4 if float(row.get("capital_social") or 0) >= 1e7 else 0)


def _porte_bonus(row: dict) -> int:
    """Desempate entre homônimos: a empresa conhecida que a IA citou tende a ser a maior e a mais antiga."""
    b = 0
    if str(row.get("porte") or "") == "05" and not row.get("simples"):
        b += 6
    elif row.get("simples"):
        b -= 4
    if float(row.get("capital_social") or 0) >= 1e6:
        b += 4
    return b


def preparar(empresas) -> list[dict]:
    """Limpa a lista da IA: tira repetidas e sem nome; calcula raiz do CNPJ e domínio."""
    out, vistos = [], set()
    for e in empresas or []:
        if not isinstance(e, dict):
            continue
        nome = " ".join(str(e.get("nome") or "").split())[:80]
        chave = compacto(nome)
        if len(chave) < 2 or chave in vistos:
            continue
        vistos.add(chave)
        out.append({"nome": nome, "razao_social": " ".join(str(e.get("razao_social") or "").split())[:120],
                    "site": str(e.get("site") or "").strip()[:120], "uf": str(e.get("uf") or "").strip().upper()[:2],
                    "cnpj": re.sub(r"\D", "", str(e.get("cnpj") or ""))[:14], "exemplo": bool(e.get("exemplo")),
                    "_basico": cnpj_basico(e.get("cnpj")), "_dominio": dominio(e.get("site"))})
    return out[:80]


def _sql_str(s: str) -> str:
    return s.replace("'", "''")


def localizar(parquet_path, empresas: list[dict], core: list[str], termos: list[str] | None = None,
              excluir: list[str] | None = None, limite_termos: int = 150) -> dict:
    """Uma leitura da base: acha cada empresa citada e, opcionalmente, as que têm termo do ramo no nome.

    Devolve {"achadas": [{basico, cnpj, marca, via, pontos, exemplo}], "fora": [empresas não achadas],
             "por_termo": [{basico, cnpj, termo}]}."""
    import duckdb
    emps = [e for e in empresas if e.get("nome")]
    core = [re.sub(r"\D", "", c) for c in (core or []) if len(re.sub(r"\D", "", c)) >= 2]
    nomes_rx = [r for r in (nome_regex(e["nome"]) for e in emps) if r]
    nomes_rx += [r for r in (nome_regex(e["razao_social"]) for e in emps if e.get("razao_social")) if r]
    # 1ª palavra de nomes compostos ("Vendpago Telemetria" → VENDPAGO): só serve se for rara na base; palavras comuns
    # (MERCADO, TICKET) trariam milhares de empresas, então a própria consulta descarta as que aparecem mais de 3 vezes
    primeiras = sorted({t for t in ((norm(e["nome"]).split() or [""])[0] for e in emps if len(norm(e["nome"]).split()) > 1)
                        if len(t) >= 6 and t not in GENERICOS})
    tok_rx = "(^|[|] )(" + "|".join("".join(_classe(ch) for ch in t) for t in primeiras) + ")([^A-Z0-9]|$)" if primeiras else ""
    doms = sorted({e["_dominio"] for e in emps if e.get("_dominio")})
    basicos = sorted({e["_basico"] for e in emps if e.get("_basico")})
    termos_rx = [(t, r) for t, r in ((t, termo_regex(t)) for t in (termos or [])) if r][:10]
    excl_rx = [r for r in (termo_regex(t) for t in (excluir or [])) if r]

    nome_col = "upper(COALESCE(razao_social,'')) || ' | ' || upper(COALESCE(nome_fantasia,''))"
    ors = []
    if nomes_rx:
        ors.append(f"regexp_matches({nome_col}, '{_sql_str('|'.join(f'({r})' for r in nomes_rx))}')")
    if doms:
        alt = "|".join(re.escape(d) for d in doms)
        ors.append(f"regexp_matches(lower(COALESCE(email,'')), '{_sql_str('@([a-z0-9-]+[.])*(' + alt + ')$')}')")
    if basicos:
        ors.append("substr(cnpj, 1, 8) IN (" + ",".join(f"'{b}'" for b in basicos) + ")")
    if termos_rx and core:
        cn = " OR ".join(f"cnae_prin LIKE '{c}%'" for c in core)
        ors.append(f"(regexp_matches({nome_col}, '{_sql_str('|'.join(f'({r})' for _t, r in termos_rx))}') AND ({cn}))")
    vazio = {"achadas": [], "fora": [e for e in emps], "por_termo": []}
    if not ors and not tok_rx:
        return vazio
    safe = _sql_str(str(parquet_path))
    con = duckdb.connect()
    try:
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{safe}')").fetchall()}
        extra = ", ".join(c if c in cols else f"NULL AS {c}" for c in ("email", "porte", "simples", "data_inicio"))
        principal = " OR ".join(ors) or "FALSE"
        tok = f"regexp_extract({nome_col}, '{_sql_str(tok_rx)}', 2)" if tok_rx else "''"
        df = con.execute(f"""
            WITH m AS (
              SELECT cnpj, razao_social, nome_fantasia, cnae_prin, cnae_sec, nat_jur_cod, uf, capital_social, {extra},
                     ({principal}) AS f_principal, {tok} AS f_tok
              FROM read_parquet('{safe}')
              WHERE situacao = '02' AND matriz = 1 AND (({principal}){f" OR regexp_matches({nome_col}, '{_sql_str(tok_rx)}')" if tok_rx else ""}))
            SELECT * EXCLUDE (f_principal, f_tok) FROM m
            WHERE f_principal OR (f_tok <> '' AND f_tok IN (SELECT f_tok FROM m WHERE f_tok <> '' GROUP BY f_tok HAVING COUNT(*) <= 3))
            LIMIT 20000""").fetchdf()
    finally:
        con.close()
    rows = df.astype(object).where(df.notnull(), None).to_dict("records")

    # quantas empresas ativas começam por cada nome citado (nome raro = prova forte; nome comum = precisa de mais)
    nomes_base = [(_sem_sufixo(r.get("razao_social")), _sem_sufixo(r.get("nome_fantasia"))) for r in rows]
    for e in emps:
        marca = _sem_sufixo(e.get("nome"))
        tok1 = (norm(e.get("nome")).split() or [""])[0]
        e["_n_nome"] = {k: sum(1 for a, b in nomes_base if a.startswith(k) or (b and b.startswith(k)))
                        for k in {marca, tok1} if len(k) >= 3}

    # melhor linha para cada empresa citada (uma empresa da base só serve a uma citação: a de mais pontos)
    candidatos, talvez = [], {}
    for i, e in enumerate(emps):
        for row in rows:
            p, via = pontua(e, row, core)
            if TALVEZ <= p < ACEITA and p > talvez.get(i, (0,))[0]:
                talvez[i] = (p, row)
            if p >= ACEITA:
                # ordem: a evidência mais forte; a operacional antes da holding do mesmo grupo; entre homônimos ou
                # empresas do mesmo grupo, a maior e, depois, a mais antiga
                holding = 10 if str(row.get("cnae_prin") or "").startswith(_HOLDING) else 0
                desde = str(row.get("data_inicio") or "9999")[:10]
                candidatos.append((p - holding, _porte_bonus(row), desde, -float(row.get("capital_social") or 0), i, row, via, p))
    candidatos.sort(key=lambda c: (-c[0], -c[1], c[2], c[3]))
    usadas_emp, usadas_cnpj, achadas = set(), set(), []
    for _k, _b, _d, _cap, i, row, via, p in candidatos:
        b = str(row["cnpj"])[:8]
        if i in usadas_emp or b in usadas_cnpj:
            continue
        usadas_emp.add(i)
        usadas_cnpj.add(b)
        achadas.append({"basico": b, "cnpj": str(row["cnpj"]), "marca": emps[i]["nome"], "via": via, "pontos": p,
                        "exemplo": emps[i].get("exemplo", False), "razao_social": row.get("razao_social") or "",
                        "uf": row.get("uf") or ""})
    fora = []
    for i, e in enumerate(emps):
        if i in usadas_emp:
            continue
        f = {"nome": e["nome"], "site": e.get("_dominio") or "", "uf": e.get("uf") or "", "exemplo": e.get("exemplo", False)}
        t = talvez.get(i)
        if t and str(t[1]["cnpj"])[:8] not in usadas_cnpj:
            row = t[1]
            f["talvez"] = {"basico": str(row["cnpj"])[:8], "cnpj": str(row["cnpj"]), "razao_social": row.get("razao_social") or "",
                           "nome_fantasia": row.get("nome_fantasia") or "", "uf": row.get("uf") or "", "cnae": row.get("cnae_prin") or ""}
        fora.append(f)

    # reforço pelo termo do ramo no nome (só Ltda/S.A. com CNAE principal do ramo, sem palavra de outra atividade)
    por_termo = []
    if termos_rx and core:
        vistos = set(usadas_cnpj)
        for row in sorted(rows, key=lambda r: -float(r.get("capital_social") or 0)):
            b = str(row["cnpj"])[:8]
            if b in vistos or str(row.get("nat_jur_cod") or "") not in NAT_LTDA_SA:
                continue
            nome = f"{str(row.get('razao_social') or '').upper()} | {str(row.get('nome_fantasia') or '').upper()}"
            if compat_cnae(row.get("cnae_prin"), row.get("cnae_sec"), core) < 3:     # só com o CNAE principal do ramo
                continue
            if any(re.search(r, nome) for r in excl_rx):
                continue
            termo = next((t for t, r in termos_rx if re.search(r, nome)), "")
            if not termo:
                continue
            vistos.add(b)
            por_termo.append({"basico": b, "cnpj": str(row["cnpj"]), "termo": termo})
            if len(por_termo) >= limite_termos:
                break
    return {"achadas": achadas, "fora": fora, "por_termo": por_termo}


def exemplo_por_cnpj(parquet_path, cnpj: str) -> dict | None:
    """A empresa exemplo, quando o usuário digitou o CNPJ (ou a raiz): dados para orientar a IA."""
    b = cnpj_basico(cnpj)
    if not b:
        return None
    import duckdb
    safe = _sql_str(str(parquet_path))
    con = duckdb.connect()
    try:
        r = con.execute(
            f"SELECT cnpj, razao_social, nome_fantasia, cnae_prin, uf FROM read_parquet('{safe}') "
            f"WHERE substr(cnpj, 1, 8) = '{b}' ORDER BY (situacao = '02') DESC, matriz ASC LIMIT 1").fetchone()
    finally:
        con.close()
    if not r:
        return None
    return {"cnpj": r[0], "razao_social": r[1] or "", "nome_fantasia": r[2] or "", "cnae_prin": r[3] or "", "uf": r[4] or ""}
