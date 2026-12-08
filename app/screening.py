"""Prospecção / screening de empresas sobre a base RFB (Dados Abertos CNPJ).

Motor determinístico: DuckDB filtra o parquet enxuto (gerado por scripts/rfb_ingest.py).
Cada filtro é uma camada nomeada do funil (auditável / reordenável). Classifica cada
empresa em Aprovadas / Avaliar / Excluídas e escreve um .xlsx com essas abas (só as colunas
que ajudam a decidir, com nomes em português) + Como ler + Funil + SQL.

REGRA DE OURO: nada é inventado. O que NÃO existe na base (faturamento, nº de funcionários,
M&A, litígios) não vira número — quem passa nos filtros determinísticos fica com faturamento
"a confirmar" (enriquecimento web depois, empresa-a-empresa, com fonte).

Esquema esperado do parquet (1 linha por ESTABELECIMENTO):
  cnpj, razao_social, nome_fantasia, nat_jur_cod, nat_jur_desc, situacao ('02'=ativa),
  data_inicio (DATE), matriz (1=matriz/2=filial), uf, municipio, cnae_prin, cnae_sec (csv),
  porte ('01'ME/'03'EPP/'05'Demais), capital_social (DOUBLE), simples (0/1), mei (0/1),
  n_socios (INT), socio_60mais (0/1), socio_pj (0/1), socios (str), n_filiais (INT),
  telefone (str), email (str)
"""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

# Naturezas jurídicas aceitas (Ltda + S.A.). Códigos IBGE/RFB — AUDITÁVEIS: o parquet traz a
# descrição (nat_jur_desc) em cada linha, então dá pra conferir/ajustar esta lista.
NAT_LTDA_SA = ["2062", "2240", "2054", "2046", "2038"]
#  2062 Soc. Empresária Ltda · 2240 Soc. Simples Ltda · 2054 S.A. Aberta
#  2046 S.A. Fechada · 2038 Comandita por Ações

# Sinal heurístico de RECORRÊNCIA de receita (só rotula o modelo; nunca afirma faturamento).
_RECORRENCIA_RX = re.compile(
    r"assinatur|manuten|monitora|loca[cç]|aluguel|gest[aã]o|software|saas|limpeza|"
    r"seguran[cç]|vigil|plano|mensal|contrato|servi[cç]o", re.I)


def filter_schema() -> list[dict]:
    """Metadados dos filtros — a UI usa isto pra montar os blocos (setor, onde, perfil)."""
    return [
        {"id": "cnae_in", "label": "CNAEs principais", "kind": "list", "default": [],
         "hint": "Códigos de 7 dígitos separados por vírgula (ex.: 4520-0/01, 8121400). Vazio = todos os setores."},
        {"id": "cnae_sec_out", "label": "Excluir CNAE secundário", "kind": "list", "default": [],
         "hint": "Corta quem tem uma atividade secundária que descaracteriza o alvo."},
        {"id": "ufs", "label": "UFs (geografia)", "kind": "multi",
         "options": ["AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
                     "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
                     "SP", "SE", "TO"],
         "default": ["SP", "RJ", "MG", "ES", "PR", "SC", "RS"], "hint": "Sul + Sudeste por padrão."},
        {"id": "only_ltda_sa", "label": "Só Ltda e S.A.", "kind": "bool", "default": True,
         "hint": "Exclui empresário individual e EIRELI."},
        {"id": "only_ativa", "label": "Só empresas ativas", "kind": "bool", "default": True,
         "hint": "Descarta baixadas, inaptas e suspensas."},
        {"id": "only_matriz", "label": "Só matrizes", "kind": "bool", "default": True,
         "hint": "Ignora filiais: cada empresa aparece uma vez."},
        {"id": "exclude_simples_mei", "label": "Excluir Simples e MEI", "kind": "bool", "default": True,
         "hint": "Quem está no Simples fatura menos de R$ 4,8 mi."},
        {"id": "porte_demais", "label": "Só porte \"Demais\"", "kind": "bool", "default": True,
         "hint": "Acima do teto do Simples. Sinal fraco: não garante faturamento acima de R$ 20 mi."},
        {"id": "socio_sucessao", "label": "Ângulo de sucessão", "kind": "bool", "default": False, "grupo": "socios",
         "hint": "Só empresas com algum sócio de 60 anos ou mais."},
        {"id": "fundador_60", "label": "Sócio com 60+ há 25 anos ou mais", "kind": "bool", "default": False, "grupo": "socios",
         "requer": "socios", "hint": "Fundador ou sócio antigo perto da sucessão (data de entrada na sociedade)."},
        {"id": "familiar", "label": "Empresa familiar", "kind": "bool", "default": False, "grupo": "socios", "requer": "socios",
         "hint": "Dois ou mais sócios da mesma família (mesmo sobrenome)."},
        {"id": "socio_unico", "label": "Sócio único", "kind": "bool", "default": False, "grupo": "socios", "requer": "socios",
         "hint": "Uma pessoa decide sozinha a venda."},
        {"id": "sem_fundo", "label": "Excluir quem já tem fundo", "kind": "bool", "default": False, "grupo": "socios",
         "hint": "Fundo de PE ou gestora entre os sócios, direto ou por holding (base da CVM)."},
        {"id": "sem_grupo", "label": "Excluir quem é de grupo do setor", "kind": "bool", "default": False, "grupo": "socios",
         "requer": "socios", "hint": "O sócio-empresa já controla outras empresas da mesma atividade."},
        {"id": "exclude_socio_pj", "label": "Excluir qualquer sócio empresa", "kind": "bool", "default": False, "grupo": "socios",
         "hint": "Mais rígido: tira também holdings familiares."},
        {"id": "sem_recuperacao", "label": "Excluir recuperação judicial, falência e liquidação", "kind": "bool", "default": True,
         "grupo": "risco", "hint": "Pela situação na Receita e pelo nome empresarial (a lei manda acrescentar \"em recuperação judicial\")."},
        {"id": "sem_divida_alta", "label": "Excluir dívida ativa alta com a União", "kind": "bool", "default": False, "grupo": "risco",
         "requer": "risco", "hint": "PGFN: R$ 1 mi ou mais em cobrança (sem parcelamento, garantia ou suspensão), ou mais de 10% do "
                                    "faturamento central estimado."},
        {"id": "sem_embargo", "label": "Excluir área embargada pelo IBAMA", "kind": "bool", "default": False, "grupo": "risco",
         "requer": "risco", "hint": "Embargo ambiental ainda ativo (base do IBAMA)."},
        {"id": "sem_lista_suja", "label": "Excluir lista de trabalho escravo do MTE", "kind": "bool", "default": True, "grupo": "risco",
         "requer": "risco", "hint": "Cadastro de empregadores do Ministério do Trabalho."},
        {"id": "min_idade", "label": "Idade mínima", "kind": "int", "default": 10, "unit": "anos"},
        {"id": "rec_min_mm", "label": "Faturamento estimado mínimo", "kind": "int", "default": 0, "unit": "R$ mi",
         "hint": "Pela curva de probabilidade do faturamento. 0 = sem limite."},
        {"id": "rec_max_mm", "label": "Faturamento estimado máximo", "kind": "int", "default": 0, "unit": "R$ mi",
         "hint": "0 = sem limite."},
        {"id": "rec_chance_min", "label": "Chance mínima de estar na faixa", "kind": "int", "default": 20, "unit": "%",
         "hint": "Tira quem tem chance menor que isso de faturar entre o mínimo e o máximo. Quem não tem estimativa fica."},
        {"id": "min_capital", "label": "Capital social mínimo", "kind": "int", "default": 0, "unit": "R$"},
        {"id": "razao_out", "label": "Excluir palavras da razão social", "kind": "list", "default": [],
         "hint": "Corta ruído, ex.: sorveteria, padaria, condomínio."},
    ]


def _norm_cnae(c) -> str:
    """Normaliza um CNAE: aceita '0161-0/01', '0161001', '0161-0/01 ' etc. → '0161001'
    (só os dígitos). A base guarda o CNAE com 7 dígitos, sem pontuação."""
    return re.sub(r"\D", "", str(c or ""))


def _cnae_prin_cond(codes: list[str]) -> str:
    """Subclasse (7 dígitos) casa exato; código mais curto (classe de 5, grupo de 3, divisão de 2) casa pelo começo."""
    exatos = [c for c in codes if len(c) >= 7]
    prefixos = [c for c in codes if 2 <= len(c) < 7]
    conds = []
    if exatos:
        conds.append("cnae_prin IN (" + ",".join(f"'{c[:7]}'" for c in exatos) + ")")
    conds += [f"cnae_prin LIKE '{c}%'" for c in prefixos]
    return " OR ".join(conds) if conds else "TRUE"


def _cnae_sec_cond(codes: list[str]) -> str:
    """TRUE quando algum CNAE secundário bate (lista separada por vírgula na base; prefixo vale para classe/grupo)."""
    return " OR ".join(f"(',' || COALESCE(cnae_sec, '')) LIKE '%,{c[:7]}%'" for c in codes)


_FUNDO_RX = r"FUNDO DE INVESTIMENTO|\bFIP\b|\bFIAGRO\b|EM PARTICIPACOES MULTIESTRAT"


def _peers_basicos(filters: dict) -> list[str]:
    """Raízes de CNPJ (8 dígitos) da busca de peers, só dígitos (vão direto no SQL). CNPJ completo vira a raiz."""
    p = filters.get("peers") or {}
    if not isinstance(p, dict):
        return []
    return sorted({d[:8] for d in (re.sub(r"\D", "", str(x)) for x in (p.get("cnpjs") or [])) if len(d) in (8, 14)})[:2000]


def _active_layers(filters: dict, cols: set | None = None) -> list[tuple[str, str, str]]:
    """(nome, rótulo, condição SQL que precisa ser TRUE p/ passar) — na ordem do funil. Com `cols` (as colunas da base),
    os filtros do arquivo de sócios só entram quando ele existe."""
    L = []
    tem_sx = cols is None or "sx_unico" in cols
    # Peers de um setor descrito em palavras: a IA listou as empresas e app/busca_peers.py achou cada uma na base.
    pb = _peers_basicos(filters)
    if pb:
        L.append(("peers", "não está entre as empresas do setor", "substr(cnpj, 1, 8) IN (" + ",".join(f"'{b}'" for b in pb) + ")"))
    cnae_in = [x for x in (_norm_cnae(c) for c in (filters.get("cnae_in") or [])) if len(x) >= 2]
    cnae_sec_out = [x for x in (_norm_cnae(c) for c in (filters.get("cnae_sec_out") or [])) if len(x) >= 2]
    ufs = filters.get("ufs") or []
    min_idade = int(filters.get("min_idade") or 0)
    min_capital = float(filters.get("min_capital") or 0)
    if cnae_in:
        L.append(("cnae", "CNAE principal fora da lista", f"({_cnae_prin_cond(cnae_in)})"))
    if filters.get("only_ltda_sa"):
        lst = ",".join(f"'{c}'" for c in NAT_LTDA_SA)
        L.append(("natureza", "natureza jurídica não é Ltda/S.A.", f"nat_jur_cod IN ({lst})"))
    if filters.get("only_ativa"):
        L.append(("ativa", "situação cadastral não ativa", "situacao = '02'"))
    if filters.get("only_matriz"):
        L.append(("matriz", "é filial (não matriz)", "matriz = 1"))
    if ufs:
        lst = ",".join(f"'{u}'" for u in ufs)
        L.append(("uf", "UF fora da geografia", f"uf IN ({lst})"))
    if filters.get("exclude_simples_mei"):
        L.append(("simples", "optante do Simples/MEI", "COALESCE(simples,0)=0 AND COALESCE(mei,0)=0"))
    if min_idade > 0:
        corte = (_dt.date.today() - _dt.timedelta(days=365 * min_idade)).isoformat()
        L.append(("idade", f"menos de {min_idade} anos", f"data_inicio <= DATE '{corte}'"))
    if filters.get("porte_demais"):
        L.append(("porte", "porte abaixo de 'Demais'", "porte = '05'"))
    if min_capital > 0:
        L.append(("capital", f"capital social < {min_capital:.0f}", f"COALESCE(capital_social,0) >= {min_capital}"))
    if filters.get("exclude_socio_pj"):
        L.append(("socio_pj", "tem sócio pessoa jurídica (grupo/fundo)", "COALESCE(socio_pj,0) = 0"))
    razao_out = filters.get("razao_out") or []
    if razao_out:
        conds = " OR ".join(f"razao_social ILIKE '%{k.replace(chr(39), chr(39)+chr(39))}%'" for k in razao_out)
        L.append(("razao", "razão social com palavra excluída", f"NOT ({conds})"))
    if cnae_sec_out:
        L.append(("cnae_sec", "tem CNAE secundário problemático", f"NOT ({_cnae_sec_cond(cnae_sec_out)})"))
    if filters.get("socio_sucessao"):
        L.append(("sucessao", "sem sócio 60+", "COALESCE(socio_60mais,0)=1"))
    if filters.get("fundador_60") and tem_sx:
        L.append(("fundador_60", "sem sócio 60+ há 25 anos", "COALESCE(sx_60_anos,0) >= 25"))
    if filters.get("familiar") and tem_sx:
        L.append(("familiar", "não é empresa familiar", "COALESCE(sx_familia,0) >= 2"))
    if filters.get("socio_unico") and tem_sx:
        L.append(("socio_unico", "mais de um sócio", "COALESCE(sx_unico,0) = 1"))
    if filters.get("sem_fundo"):
        if tem_sx:
            L.append(("sem_fundo", "já tem fundo entre os sócios", "sx_fundo IS NULL"))
        else:                                       # sem o arquivo de sócios: pelo nome do sócio
            L.append(("sem_fundo", "já tem fundo entre os sócios",
                      f"NOT regexp_matches(upper(COALESCE(socios,'')), '{_FUNDO_RX}')"))
    if filters.get("sem_grupo") and tem_sx:
        L.append(("sem_grupo", "é de grupo do setor", "COALESCE(sx_grupo_n,0) < 2"))
    tem_rk = cols is None or "rk_pgfn_total" in cols
    if filters.get("sem_recuperacao"):
        if tem_rk:
            L.append(("recuperacao", "em recuperação judicial, falência ou liquidação", "rk_situacao IS NULL"))
        else:                                       # sem o arquivo de riscos: pelo nome empresarial
            L.append(("recuperacao", "em recuperação judicial, falência ou liquidação",
                      f"NOT regexp_matches(strip_accents(upper(COALESCE(razao_social,''))), '{RX_SITUACAO}')"))
    if filters.get("sem_divida_alta") and tem_rk:
        L.append(("divida", "dívida ativa de R$ 1 mi ou mais em cobrança (PGFN)", f"COALESCE(rk_pgfn_cobranca,0) < {DIVIDA_ALTA:.0f}"))
    if filters.get("sem_embargo") and tem_rk:
        L.append(("embargo", "área embargada pelo IBAMA", "COALESCE(rk_ibama_embargos,0) = 0"))
    if filters.get("sem_lista_suja") and tem_rk:
        L.append(("lista_suja", "na lista de trabalho escravo do MTE", "rk_mte IS NULL"))
    return L


# riscos (arquivo rfb_risco_AAAAMM.parquet)
RX_SITUACAO = r"RECUPERACAO JUDICIAL|RECUPERACAO EXTRAJUDICIAL|MASSA FALIDA|EM LIQUIDACAO"
DIVIDA_ALTA = 1e6            # R$ em cobrança na PGFN
DIVIDA_RELATIVA = 0.10       # ou mais de 10% do faturamento central estimado (com pelo menos R$ 200 mil em cobrança)


def risco_info(r: dict) -> tuple[list[tuple[float, str]], str]:
    """Pontos da nota e o resumo dos riscos de uma empresa (só dados da empresa)."""
    pts, partes = [], []
    sit = _txt(r.get("rk_situacao"))
    if not sit and re.search(RX_SITUACAO, _norm_txt(r.get("razao_social") or "").upper()):
        sit = "recuperação judicial, falência ou liquidação"
    if sit:
        pts.append((-40, f"em {sit}"))
        partes.append(sit[:1].upper() + sit[1:])
    if _num(r.get("rk_mte")):
        pts.append((-40, "na lista de trabalho escravo do MTE"))
        partes.append("Lista suja do MTE")
    cob, tot = _num(r.get("rk_pgfn_cobranca")) or 0, _num(r.get("rk_pgfn_total")) or 0
    if tot > 0:
        from .receita import brl
        p50 = _num(r.get("rx_p50"))
        rel = cob / p50 if p50 else 0
        mr = re.match(r"(\d{4})T(\d)", _txt(r.get("rk_pgfn_ref")))
        ref = f"{mr.group(2)}º tri/{mr.group(1)}" if mr else ""
        txt = f"dívida ativa com a União: {brl(cob)} em cobrança de {brl(tot)} no total (PGFN{f' {ref}' if ref else ''})"
        if cob >= DIVIDA_ALTA or (cob >= 200e3 and rel >= DIVIDA_RELATIVA):
            pts.append((-15, txt))
            partes.append(f"Dívida ativa: {brl(cob)} em cobrança")
        elif cob >= 50e3:
            pts.append((-5, txt))
    emb, autos = int(_num(r.get("rk_ibama_embargos")) or 0), int(_num(r.get("rk_ibama_autos")) or 0)
    if emb:
        pts.append((-10, f"{emb} área{'s' if emb > 1 else ''} embargada{'s' if emb > 1 else ''} pelo IBAMA"))
        partes.append("Embargo do IBAMA")
    if autos:
        ult = str(r.get("rk_ibama_ultimo") or "")[:4]
        recente = ult.isdigit() and int(ult) >= _dt.date.today().year - 5
        if recente:
            pts.append((-4, f"{autos} auto{'s' if autos > 1 else ''} de infração ambiental (o último em {ult})"))
            partes.append("Autos do IBAMA")
    return pts, "; ".join(partes)


def filtrar_divida(df, filters: dict):
    """Dívida ativa relativa ao porte: tira quem tem mais de 10% do faturamento central em cobrança na PGFN."""
    if not filters.get("sem_divida_alta") or not len(df) or "rk_pgfn_cobranca" not in df.columns or "rx_p50" not in df.columns:
        return df, None
    manter = []
    for cob, p50 in zip(df["rk_pgfn_cobranca"], df["rx_p50"]):
        c, m = _num(cob) or 0, _num(p50)
        manter.append(not (c >= 200e3 and m and c / m >= DIVIDA_RELATIVA))
    fora = len(manter) - sum(manter)
    return (df[manter].copy(), fora) if fora else (df, None)


def _extra_path(parquet_path, nome: str) -> Path | None:
    p = Path(str(parquet_path))
    m = re.search(r"(\d{6})", p.stem)
    if not m:
        return None
    x = p.parent / f"{nome}_{m.group(1)}.parquet"
    try:
        return x if x.is_file() and x.stat().st_size > 1000 else None
    except OSError:
        return None


def socios_extra_path(parquet_path) -> Path | None:
    """Arquivo complementar de sócios do MESMO mês da base (scripts/rfb_socios_extra.py), ao lado dela."""
    return _extra_path(parquet_path, "rfb_socios")


def setores_extra_path(parquet_path) -> Path | None:
    """Arquivo complementar de setores (scripts/rfb_setores_extra.py): CNES, Censo Escolar e ANTT."""
    return _extra_path(parquet_path, "rfb_setores")


def receita_extra_path(parquet_path) -> Path | None:
    """Arquivo complementar de receita (scripts/rfb_receita_extra.py): posição no setor, BNDES e CVM."""
    return _extra_path(parquet_path, "rfb_receita")


def risco_extra_path(parquet_path) -> Path | None:
    """Arquivo complementar de riscos (scripts/rfb_risco_extra.py): PGFN, IBAMA, MTE e recuperação judicial."""
    return _extra_path(parquet_path, "rfb_risco")


FILTROS_SOCIOS = ("fundador_60", "familiar", "socio_unico", "sem_fundo", "sem_grupo")


def _criar_base(con, parquet_path, com_socios: bool = True) -> set:
    """View `base`: a base da Receita, mais as colunas do arquivo de sócios quando ele existe (e com_socios). Devolve as
    colunas. A contagem da busca de CNAE só junta os sócios quando algum filtro deles está ligado (fica mais rápida)."""
    safe = str(parquet_path).replace("'", "''")
    cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{safe}')").fetchall()}
    extras = []
    if com_socios:                                   # base enxuta nova já traz as colunas: não junta de novo
        if "sx_unico" not in cols:
            extras.append(socios_extra_path(parquet_path))
        if "rx_pct" not in cols:
            extras.append(receita_extra_path(parquet_path))
        if "ed_matriculas" not in cols:
            extras.append(setores_extra_path(parquet_path))
        if "rk_pgfn_total" not in cols:
            extras.append(risco_extra_path(parquet_path))
    extras = [x for x in extras if x]
    sel, joins = ["b.*"], []
    for i, ex in enumerate(extras):
        e = str(ex).replace("'", "''")
        sel.append(f"x{i}.* EXCLUDE (cnpj_basico)")
        joins.append(f"LEFT JOIN read_parquet('{e}') x{i} ON x{i}.cnpj_basico = substr(b.cnpj, 1, 8)")
        cols |= {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{e}')").fetchall()}
    con.execute(f"CREATE VIEW base AS SELECT {', '.join(sel)} FROM read_parquet('{safe}') b {' '.join(joins)}")
    return cols


def build_sql_ctes(filters: dict, src: str = "base") -> str:
    """SQL em CTEs nomeadas (uma por camada) — auditável/reordenável. Vai na aba SQL."""
    layers = _active_layers(filters)
    ctes = [f"base AS (SELECT * FROM {src})"]
    step = "base"
    for name, _lbl, cond in layers:
        ctes.append(f"f_{name} AS (SELECT * FROM {step} WHERE {cond})")
        step = f"f_{name}"
    header = ("-- Prospecção MergeDesk · filtros determinísticos sobre a base RFB.\n"
              "-- Cada CTE = uma camada do funil; comente/reordene para auditar.\n"
              "-- 'Avaliar' = passou aqui mas depende de dado fora da base (faturamento/funcionários).\n\n")
    return header + "WITH\n  " + ",\n  ".join(ctes) + f"\nSELECT * FROM {step};\n"


LIMITE_CALCULO = 10_000      # acima disso, nota/faturamento/contatos (a parte lenta, em Python) só para as de maior pré-nota


def _pre_nota_sql(cols: set, t: dict) -> str:
    """A nota de encaixe em SQL, sem o que só o Python sabe (faturamento estimado, setores da tese e riscos): serve só para
    escolher QUAIS empresas ganham a nota completa quando a busca traz dezenas de milhares (ex.: Brasil inteiro sem CNAE).
    O que fica de fora soma no máximo +18 pontos, então as melhores pela nota completa estão entre as melhores daqui."""
    w_tam, w_suc = _PESOS_PERFIL.get(t.get("perfil") or "", (1.0, 1.0))
    rev_max = _num(t.get("revenue_max_mm")) or 0
    c = lambda n: n in cols                                   # noqa: E731
    tam = []
    if not (rev_max and rev_max <= 4.8) and c("simples") and c("mei"):
        tam.append("CASE WHEN COALESCE(simples,0)=0 AND COALESCE(mei,0)=0 THEN 15 ELSE 0 END")
    if c("capital_social"):
        tam.append("CASE WHEN capital_social>=2e6 THEN 15 WHEN capital_social>=5e5 THEN 10 WHEN capital_social>=1e5 THEN 5 ELSE 0 END")
    if c("n_filiais"):
        tam.append("CASE WHEN n_filiais>=6 THEN 10 WHEN n_filiais>=3 THEN 7 WHEN n_filiais=2 THEN 4 ELSE 0 END")
    if c("porte"):
        tam.append("CASE WHEN porte='05' THEN 5 ELSE 0 END")
    partes = [f"({w_tam} * ({' + '.join(tam)}))"] if tam else []
    if c("data_inicio"):
        partes.append("CASE WHEN date_diff('year', data_inicio, current_date)>=25 THEN 12 WHEN date_diff('year', data_inicio, current_date)>=15 "
                      "THEN 9 WHEN date_diff('year', data_inicio, current_date)>=10 THEN 6 WHEN date_diff('year', data_inicio, current_date)>=5 "
                      "THEN 3 ELSE 0 END")
    if c("sx_unico"):
        suc = ("(CASE WHEN sx_60_anos>=25 AND COALESCE(sx_fundador60,0)=1 THEN 25 WHEN sx_60_anos>=25 THEN 20 "
               "WHEN sx_60_anos IS NOT NULL OR COALESCE(socio_60mais,0)=1 THEN 12 ELSE 0 END"
               " + CASE WHEN COALESCE(sx_familia,0)>=2 THEN 6 ELSE 0 END + CASE WHEN COALESCE(sx_unico,0)=1 THEN 5 ELSE 0 END"
               " + CASE WHEN COALESCE(sx_adm60,0)=1 THEN 3 ELSE 0 END)")
        partes.append(f"({w_suc} * LEAST({TETO_SUCESSAO}, {suc}))")
        partes.append("CASE WHEN COALESCE(trim(sx_fundo),'')<>'' THEN -40 WHEN COALESCE(sx_grupo_n,0)>=2 THEN -20 "
                      "WHEN COALESCE(socio_pj,0)=1 THEN -8 ELSE 0 END")
    elif c("socio_60mais"):
        partes.append(f"({w_suc} * CASE WHEN COALESCE(socio_60mais,0)=1 THEN 12 ELSE 0 END)")
        if c("socio_pj"):
            partes.append("CASE WHEN COALESCE(socio_pj,0)=1 THEN -8 ELSE 0 END")
    ufs = [u for u in (t.get("ufs") or []) if re.fullmatch(r"[A-Z]{2}", str(u))]
    if ufs and c("uf"):
        partes.append("CASE WHEN uf IN (" + ",".join(f"'{u}'" for u in ufs) + ") THEN 4 ELSE 0 END")
    return "(" + " + ".join(partes or ["0"]) + ")"


def classify_model(razao: str) -> str:
    return "recorrência provável" if _RECORRENCIA_RX.search(razao or "") else "verificar modelo"


def run_screening(parquet_path: str, filters: dict, out_xlsx: str) -> dict:
    """Roda o funil no DuckDB e escreve o .xlsx. Retorna resumo (contagens)."""
    import duckdb
    con = duckdb.connect()
    cols = _criar_base(con, parquet_path)

    layers = _active_layers(filters, cols)
    # fail_at = ordinal (1..N) da 1ª camada que reprova; 0 = passou em tudo.
    case = " ".join(f"WHEN NOT ({cond}) THEN {i}" for i, (_n, _l, cond) in enumerate(layers, 1))
    fail_expr = f"CASE {case} ELSE 0 END" if layers else "0"
    # 'scored' é uma VIEW: as contagens rodam em SQL sem trazer as linhas pra memória
    # (a base pode ter dezenas de milhões de linhas — puxar tudo pro pandas estoura a RAM).
    con.execute(f"CREATE TEMP VIEW scored AS SELECT *, {fail_expr} AS fail_at FROM base")

    # Total + funil + nº de aprovados num ÚNICO scan (um COUNT FILTER por camada)
    parts = ["COUNT(*) AS total", "COUNT(*) FILTER (WHERE fail_at=0) AS npass"]
    parts += [f"COUNT(*) FILTER (WHERE fail_at=0 OR fail_at>{k}) AS c{k}"
              for k in range(1, len(layers) + 1)]
    agg = con.execute(f"SELECT {', '.join(parts)} FROM scored").fetchone()
    total, n_pass = int(agg[0]), int(agg[1])
    n_excl = total - n_pass
    funnel = [{"camada": "base (total)", "restaram": total, "cairam": 0}]
    prev = total
    for k, (name, lbl, _c) in enumerate(layers, 1):
        restaram = int(agg[1 + k])          # agg[2] é a 1ª camada
        funnel.append({"camada": f"{k}. {name} — {lbl}", "restaram": restaram, "cairam": prev - restaram})
        prev = restaram

    # Só os aprovados vão pro xlsx (com teto — o Excel não passa de ~1M/aba). As Excluídas NÃO
    # entram no arquivo (a contagem exata n_excl já sai no Funil e no retorno).
    PASS_CAP = 500_000
    corte = None
    if n_pass > LIMITE_CALCULO and not _peers_basicos(filters):
        # Busca muito ampla (ex.: Brasil inteiro sem CNAE): nota, faturamento e contatos são calculados em Python, empresa por
        # empresa, e a planilha com centenas de milhares de linhas levava mais de 10 minutos. Ficam as de maior pré-nota.
        pre = _pre_nota_sql(cols, _tese())
        ok = con.execute(f"SELECT * FROM scored WHERE fail_at=0 ORDER BY {pre} DESC, cnpj LIMIT {LIMITE_CALCULO}").fetchdf()
        corte = {"achadas": n_pass, "calculadas": int(len(ok))}
        funnel.append({"camada": f"{len(layers) + 1}. limite da busca ampla — ficaram as {LIMITE_CALCULO:,} com mais sinais de encaixe "
                                 "(porte, capital, filiais, idade, sucessão)".replace(",", "."),
                       "restaram": int(len(ok)), "cairam": n_pass - int(len(ok))})
    else:
        ok = con.execute(f"SELECT * FROM scored WHERE fail_at=0 LIMIT {PASS_CAP}").fetchdf()
    con.close()

    if "municipio" in ok.columns:                     # a base traz o código de município da Receita: vira o nome
        from .buyers import mun_name
        ok["municipio"] = [mun_name(m) for m in ok["municipio"]]
    ok["modelo"] = [classify_model(r) for r in ok.get("razao_social", [])]
    aplicar_gov(ok)
    aplicar_receita(ok, filters)
    regra = aplicar_regra_setor(ok, filters, parquet_path)
    ok, fora = filtrar_receita(ok, filters)
    if fora is not None:                              # filtro pela faixa de faturamento estimado (depois do SQL)
        n_pass -= fora
        n_excl += fora
        funnel.append({"camada": f"{len(funnel)}. faturamento — chance baixa de estar na faixa escolhida",
                       "restaram": int(len(ok)) if corte else n_pass, "cairam": fora})
    ok, fora_d = filtrar_divida(ok, filters)
    if fora_d is not None:
        n_pass -= fora_d
        n_excl += fora_d
        funnel.append({"camada": f"{len(funnel)}. dívida — mais de 10% do faturamento central em cobrança na PGFN",
                       "restaram": int(len(ok)) if corte else n_pass, "cairam": fora_d})
    aplicar_nota(ok)
    aplicar_contatos(ok, contatos_comuns(parquet_path) if len(ok) else None)
    peers = filters.get("peers") if _peers_basicos(filters) else None
    if peers is not None:                             # busca de peers: todas as achadas, na ordem exemplo > IA > nome
        orig, marca = peers.get("origem") or {}, peers.get("marca") or {}
        raiz = ok["cnpj"].astype(str).str[:8] if "cnpj" in ok.columns else []
        ok["peer_origem"] = [str(orig.get(r) or "ia") for r in raiz]
        ok["peer_marca"] = [str(marca.get(r) or "") for r in raiz]
        ok["peer_txt"] = [{"exemplo": "Sua empresa exemplo", "nome": f"Termo do ramo no nome ({m})" if m else "Termo do ramo no nome"}
                          .get(o, f"Citada pela IA ({m})" if m else "Citada pela IA") for o, m in zip(ok["peer_origem"], ok["peer_marca"])]
        ok["_ordem"] = ok["peer_origem"].map({"exemplo": 0, "ia": 1, "nome": 2}).fillna(1)
        ok = ok.sort_values(["_ordem", "nota"], ascending=[True, False], kind="stable").drop(columns=["_ordem"])
    forte = (ok.get("porte", "") == "05") & (
        (ok["modelo"] == "recorrência provável") | (ok.get("socio_60mais", 0) == 1))
    aprovadas = ok[forte].sort_values("nota", ascending=False, kind="stable").copy()
    avaliar = ok[~forte].sort_values("nota", ascending=False, kind="stable").copy()
    drop = ["fail_at"]
    versao = re.search(r"(\d{4})(\d{2})", Path(str(parquet_path)).stem)
    setor = rais_do_recorte(filters)
    _write_xlsx(out_xlsx,
                aprovadas.drop(columns=drop, errors="ignore"),
                avaliar.drop(columns=drop, errors="ignore"),
                funnel, build_sql_ctes(filters),
                base_mes=f"{versao.group(2)}/{versao.group(1)}" if versao else "", rais=setor,
                fora=(peers or {}).get("fora") if peers is not None else None,
                aviso=(f"Busca ampla: os filtros deixaram {corte['achadas']:,} empresas. Para a busca ficar rápida, esta planilha traz as "
                       f"{corte['calculadas']:,} com mais sinais de encaixe (porte, capital, filiais, idade e sucessão), já com a nota completa. "
                       "Escolha um ou mais CNAEs ou estados para ver todas.").replace(",", ".") if corte else "")

    # shortlist p/ enriquecimento (com contato/decisor da RFB; teto p/ orçamento do Pro)
    short = aprovadas.head(30)
    have = [c for c in ("cnpj", "razao_social", "uf", "socios", "telefone", "email")
            if c in short.columns]
    if have:
        # NaN (telefone/email vazio) -> None, senão vira 'NaN' inválido no JSON
        sub = short[have]
        aprovadas_rows = sub.astype(object).where(sub.notnull(), None).to_dict("records")
    else:
        aprovadas_rows = []

    return {"total": total, "aprovadas": int(len(aprovadas)), "avaliar": int(len(avaliar)),
            "excluidas": n_excl, "passaram": n_pass, "truncado": bool(corte) or n_pass > PASS_CAP, "corte": corte,
            "funnel": funnel, "output": out_xlsx, "aprovadas_rows": aprovadas_rows,
            "pipeline_rows": _pipeline_rows(ok if peers is not None else aprovadas, 400 if peers is not None else 300),
            "rais": setor, "peers": peers is not None, "regra": regra,
            "socios_extra": "sx_unico" in cols, "receita_extra": "rx_pct" in cols, "tese": tese_resumo()}


_CONTAGENS: dict = {}


def contar_por_cnae(parquet_path: str, filters: dict) -> dict:
    """Quantas empresas cada CNAE principal tem no recorte atual: todos os filtros, menos a própria lista de CNAEs.
    Alimenta os números da busca de CNAE por palavra. Leva menos de 1 s na base completa (só lê as colunas usadas);
    fica guardado por base e filtros, porque a pessoa digita várias buscas seguidas com os mesmos filtros."""
    import json as _json
    p = Path(str(parquet_path))
    st = p.stat()
    resto = {k: v for k, v in (filters or {}).items() if k != "cnae_in"}
    chave = (str(p), st.st_size, st.st_mtime, _json.dumps(resto, sort_keys=True, ensure_ascii=False))
    if chave in _CONTAGENS:
        return _CONTAGENS[chave]
    import duckdb
    con = duckdb.connect()
    try:
        cols = _criar_base(con, p, com_socios=any(resto.get(k) for k in FILTROS_SOCIOS))
        if not any(resto.get(k) for k in FILTROS_SOCIOS):
            cols = cols | {"sx_unico"}               # nenhum filtro de sócios ligado: nada a cortar por eles
        conds = [cond for _n, _l, cond in _active_layers(resto, cols)]
        where = " AND ".join(f"({c})" for c in conds) or "TRUE"
        rows = con.execute(f"SELECT cnae_prin, COUNT(*) FROM base WHERE {where} GROUP BY 1").fetchall()
    finally:
        con.close()
    out = {str(c): int(n) for c, n in rows if c}
    if len(_CONTAGENS) > 16:
        _CONTAGENS.clear()
    _CONTAGENS[chave] = out
    return out


def rais_do_recorte(filters: dict) -> dict | None:
    """Tamanho do setor na RAIS com o mesmo recorte dos filtros: CNAEs, UFs, Ltda/S.A. e Simples.
    A base enxuta da Prospecção já é só Ltda/S.A. (o filtro nem aparece), então só abre para as outras
    empresas privadas quando a pessoa desliga "Só Ltda e S.A." de propósito."""
    try:
        from . import rais
        nj = ("S", "E") if filters.get("only_ltda_sa") is False else ("S",)
        simples = 0 if filters.get("exclude_simples_mei") else None
        cnaes = filters.get("cnae_in") or []
        if not cnaes and _peers_basicos(filters):          # busca por setor em palavras: o setor são os CNAEs que a IA indicou
            p = filters.get("peers") or {}
            cnaes = [c for c in (p.get("cnaes") or []) if isinstance(c, str)]
            if not cnaes:
                return None                                # sem CNAE, a RAIS mostraria o Brasil inteiro, não o setor
        r = rais.resumo(cnaes, filters.get("ufs") or [], nj, simples)
        if r:
            try:                                           # o setor é fragmentado? (RAIS + redes da Receita)
                from . import nichos
                r["fragmentacao"] = nichos.fragmentacao(r, cnaes, filters.get("ufs") or [])
            except Exception:
                r["fragmentacao"] = None
        return r
    except Exception:
        return None


# ------------------------------------------------------------------ detector de contador
# O cadastro da Receita muitas vezes traz o e-mail e o telefone do escritório de contabilidade. Se o mesmo e-mail ou
# telefone aparece em LIMITE_CONTADOR empresas ou mais, é do contador. E-mail com domínio próprio (não é provedor nem
# escritório) mostra o site da empresa. Conta uma vez por base, em segundo plano, e guarda em <dados>/contatos.
LIMITE_CONTADOR = 30
PROVEDORES = {
    "gmail.com", "gmail.com.br", "googlemail.com", "hotmail.com", "hotmail.com.br", "outlook.com", "outlook.com.br", "live.com",
    "live.com.br", "msn.com", "yahoo.com", "yahoo.com.br", "ymail.com", "rocketmail.com", "icloud.com", "me.com", "mac.com",
    "uol.com.br", "bol.com.br", "terra.com.br", "ig.com.br", "superig.com.br", "globo.com", "globomail.com", "oi.com.br",
    "zipmail.com.br", "r7.com", "aol.com", "protonmail.com", "proton.me", "gmx.com", "yandex.com", "netsite.com.br",
    "brturbo.com.br", "veloxmail.com.br", "uai.com.br", "itelefonica.com.br", "click21.com.br", "pop.com.br", "ibest.com.br",
    "sercomtel.com.br", "vivo.com.br", "terra.com", "email.com", "mail.com"}
ESCRITORIOS = {"contabilizei.com.br", "maismei.com.br", "agilize.com.br", "conube.com.br", "contabilivre.com.br", "contjet.com.br"}
_ESCRITORIO_RX = re.compile(r"contab|contador|contadores|escritorio|assessoriacont|fiscal|tributar", re.I)
_CC: dict = {"chave": "", "dados": None, "rodando": None}


def _cc_arquivo(chave: str) -> Path:
    import hashlib
    from . import config
    return config.DATA_DIR / "contatos" / f"comuns_{hashlib.sha1(chave.encode('utf-8')).hexdigest()[:16]}.json"


def _cc_calcular(p: Path) -> dict:
    import duckdb
    con = duckdb.connect()
    try:
        safe = str(p).replace("'", "''")
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{safe}')").fetchall()}
        if "email" not in cols and "telefone" not in cols:
            return {"emails": {}, "fones": {}, "dominios": {}}
        filtro = "WHERE matriz = 1" if "matriz" in cols else ""     # uma linha por empresa
        e_col = "lower(trim(email))" if "email" in cols else "''"
        f_col = "regexp_replace(COALESCE(telefone, ''), '\\D', '', 'g')" if "telefone" in cols else "''"
        con.execute(f"CREATE TEMP TABLE c AS SELECT {e_col} AS e, {f_col} AS f FROM read_parquet('{safe}') {filtro}")
        L = LIMITE_CONTADOR
        emails = con.execute(f"SELECT e, COUNT(*) FROM c WHERE e LIKE '%@%' GROUP BY 1 HAVING COUNT(*) >= {L}").fetchall()
        fones = con.execute(f"SELECT f, COUNT(*) FROM c WHERE length(f) >= 8 GROUP BY 1 HAVING COUNT(*) >= {L}").fetchall()
        doms = con.execute(f"SELECT split_part(e, '@', 2), COUNT(*) FROM c WHERE e LIKE '%@%' GROUP BY 1 HAVING COUNT(*) >= {L}").fetchall()
    finally:
        con.close()
    return {"emails": {a: int(n) for a, n in emails if a}, "fones": {a: int(n) for a, n in fones if a},
            "dominios": {a: int(n) for a, n in doms if a}}


def contatos_comuns(parquet_path, esperar: bool = True) -> dict | None:
    """E-mails, telefones e domínios que aparecem em LIMITE_CONTADOR empresas ou mais nesta base. Na primeira vez conta
    (cerca de 45 s na base completa, poucos segundos na enxuta) e guarda; com esperar=False só dispara em segundo plano."""
    import json as _json
    import threading
    p = Path(str(parquet_path))
    try:
        st = p.stat()
    except OSError:
        return None
    chave = f"{p.name}|{st.st_size}|{int(st.st_mtime)}|{LIMITE_CONTADOR}"
    if _CC["chave"] == chave and _CC["dados"] is not None:
        return _CC["dados"]
    arq = _cc_arquivo(chave)
    if arq.is_file():
        try:
            d = _json.loads(arq.read_text(encoding="utf-8"))
            _CC.update(chave=chave, dados=d)
            return d
        except Exception:
            pass

    def rodar():
        d = _cc_calcular(p)
        try:
            arq.parent.mkdir(parents=True, exist_ok=True)
            tmp = arq.with_suffix(".tmp")
            tmp.write_text(_json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            tmp.replace(arq)
            for velho in arq.parent.glob("comuns_*.json"):
                if velho != arq:
                    velho.unlink(missing_ok=True)
        except Exception:
            pass
        _CC.update(chave=chave, dados=d)

    t = _CC.get("rodando")
    if t is None or not t.is_alive() or _CC.get("rodando_chave") != chave:
        t = threading.Thread(target=rodar, daemon=True, name="contatos-comuns")
        _CC.update(rodando=t, rodando_chave=chave)
        t.start()
    if not esperar:
        return None
    t.join()
    return _CC["dados"] if _CC["chave"] == chave else None


def contato_info(email, telefone, cc: dict | None) -> dict:
    """Classifica o contato do cadastro: do contador, pessoal, da própria empresa (com o site) ou genérico."""
    cc = cc or {}
    out = {"site": "", "email_obs": "", "tel_obs": ""}
    f = re.sub(r"\D", "", _txt(telefone))
    if len(f) >= 8:
        fim = f[-8:]
        if len(set(fim)) <= 1 or fim in ("12345678", "87654321"):
            out["tel_obs"] = "telefone genérico"
        elif cc.get("fones", {}).get(f):
            out["tel_obs"] = f"do contador (em {cc['fones'][f]:,} empresas)".replace(",", ".")
    e = _txt(email).lower()
    if "@" in e:
        dom = e.rsplit("@", 1)[1]
        n_e, n_d = cc.get("emails", {}).get(e), cc.get("dominios", {}).get(dom)
        if n_e:
            out["email_obs"] = f"do contador (em {n_e:,} empresas)".replace(",", ".")
        elif dom in ESCRITORIOS or _ESCRITORIO_RX.search(dom):
            out["email_obs"] = "de escritório de contabilidade"
        elif dom in PROVEDORES:
            out["email_obs"] = "pessoal: pode ser do dono"
        elif n_d:
            out["email_obs"] = f"de provedor ou grupo (domínio em {n_d:,} empresas)".replace(",", ".")
        else:
            out["email_obs"] = "da própria empresa"
            out["site"] = "https://" + dom
    return out


def aplicar_contatos(df, cc: dict | None) -> None:
    """Acrescenta site, email_obs e tel_obs (detector de contador)."""
    res = [contato_info(r.get("email"), r.get("telefone"), cc) for r in df.to_dict("records")]
    for k in ("site", "email_obs", "tel_obs"):
        df[k] = [x[k] for x in res]


# ------------------------------------------------------------------ nota de encaixe (0 a 100)
# Sinais públicos de tamanho, maturidade, sucessão e controle, ajustados pela Tese do fundo (Configuração).
# É uma ESTIMATIVA: a Receita não tem faturamento nem funcionários. Cada ponto sai com o motivo.
_PESOS_PERFIL = {"search_fund": (1.0, 1.0), "private_equity": (1.25, 0.6), "growth": (1.15, 0.7)}   # (tamanho, sucessão)
TETO_SUCESSAO = 35


def _tese() -> dict:
    try:
        from . import tese
        return tese.current()
    except Exception:
        return {}


def tese_resumo() -> dict:
    """O que da Tese do fundo entra na nota (para a tela dizer de onde vem)."""
    t = _tese()
    try:
        from . import tese as _t
        nome = t.get("nome") or (_t.PERFIS.get(t.get("perfil") or "") or {}).get("nome", "")
    except Exception:
        nome = ""
    lo, hi = _num(t.get("revenue_min_mm")) or 0, _num(t.get("revenue_max_mm")) or 0
    fx = (f"faturamento de R$ {lo:g} a {hi:g} mi" if lo and hi else f"faturamento acima de R$ {lo:g} mi" if lo
          else f"faturamento até R$ {hi:g} mi" if hi else "")
    return {"perfil": nome, "faixa": fx.replace(".", ","), "ufs": t.get("ufs") or [],
            "excluidos": bool((t.get("sectors_excluded") or "").strip()), "preferidos": bool((t.get("sectors_preferred") or "").strip())}


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _txt(v) -> str:
    """Texto limpo; None, NaN do pandas e espaços viram ""."""
    if v is None or (isinstance(v, float) and v != v):
        return ""
    s = str(v).strip()
    return "" if s.lower() in ("nan", "none", "<na>") else s


_SIGLAS_EMPRESA = {"SA": "S.A.", "S.A.": "S.A.", "S/A": "S/A", "LTDA": "Ltda", "FIP": "FIP", "FIAGRO": "Fiagro", "ME": "ME",
                   "EPP": "EPP", "EIRELI": "EIRELI", "DE": "de", "DA": "da", "DO": "do", "DOS": "dos", "DAS": "das", "E": "e", "EM": "em"}


def _nome_empresa(v) -> str:
    """'CEDIM PARTICIPACOES SA' -> 'Cedim Participacoes S.A.' (siglas societárias do jeito certo)."""
    out = []
    for i, w in enumerate(_txt(v).split()):
        k = w.upper()
        out.append(_SIGLAS_EMPRESA[k] if k in _SIGLAS_EMPRESA and (i > 0 or k in ("FIP",)) else w[:1].upper() + w[1:].lower())
    return " ".join(out)


def _int0(v) -> int:
    f = _num(v)
    return int(f) if f is not None else 0


def _brl_curto(v: float) -> str:
    if v >= 1e6:
        return "R$ " + f"{v / 1e6:.1f}".replace(".", ",") + " mi"
    return "R$ " + f"{round(v / 1e3):,}".replace(",", ".") + " mil"


def _norm_txt(s) -> str:
    import unicodedata
    return " ".join(unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower().split())


def _frases(txt) -> list[str]:
    return [n for n in (_norm_txt(x) for x in re.split(r"[,;\n]+", str(txt or ""))) if len(n) >= 3]


def _anos_desde(ini, hoje) -> int | None:
    if hasattr(ini, "date") and not isinstance(ini, _dt.date):
        try:
            ini = ini.date()
        except Exception:
            return None
    if isinstance(ini, _dt.datetime):
        ini = ini.date()
    if not isinstance(ini, _dt.date):
        return None
    return hoje.year - ini.year - ((hoje.month, hoje.day) < (ini.month, ini.day))


def nota_linha(r: dict, t: dict, hoje: _dt.date) -> tuple[int, str, str, str]:
    """(nota 0-100, motivos, texto de sucessão, texto de fundo/grupo) de uma empresa."""
    w_tam, w_suc = _PESOS_PERFIL.get(t.get("perfil") or "", (1.0, 1.0))
    pts: list[tuple[float, str]] = []
    # tamanho (a Receita não tem faturamento: só indicações)
    rev_max = _num(t.get("revenue_max_mm")) or 0
    if not (rev_max and rev_max <= 4.8) and _int0(r.get("simples")) == 0 and _int0(r.get("mei")) == 0:
        pts.append((15 * w_tam, "fora do Simples: fatura acima de R$ 4,8 mi ou não pode optar"))
    cap = _num(r.get("capital_social")) or 0
    if cap >= 2e6:
        pts.append((15 * w_tam, f"capital social de {_brl_curto(cap)}"))
    elif cap >= 5e5:
        pts.append((10 * w_tam, f"capital social de {_brl_curto(cap)}"))
    elif cap >= 1e5:
        pts.append((5 * w_tam, f"capital social de {_brl_curto(cap)}"))
    un = max(1, _int0(r.get("n_filiais")))
    if un >= 6:
        pts.append((10 * w_tam, f"{un - 1} filiais"))
    elif un >= 3:
        pts.append((7 * w_tam, f"{un - 1} filiais"))
    elif un == 2:
        pts.append((4 * w_tam, "1 filial"))
    if str(r.get("porte") or "").strip() == "05":
        pts.append((5 * w_tam, "porte Demais (acima do teto do Simples)"))
    anos = _anos_desde(r.get("data_inicio"), hoje)
    if anos is not None:
        for lim, v in ((25, 12), (15, 9), (10, 6), (5, 3)):
            if anos >= lim:
                pts.append((v, f"{anos} anos de empresa"))
                break

    # sucessão
    suc: list[tuple[float, str]] = []
    chips: list[str] = []
    tem_sx = "sx_unico" in r
    s60 = _num(r.get("sx_60_anos"))
    if tem_sx:
        if s60 is not None and s60 >= 25 and _int0(r.get("sx_fundador60")):
            suc.append((25, f"fundador com 60+ ainda sócio, há {int(s60)} anos"))
            chips.append(f"Fundador 60+ há {int(s60)} anos")
        elif s60 is not None and s60 >= 25:
            suc.append((20, f"sócio com 60+ há {int(s60)} anos"))
            chips.append(f"Sócio 60+ há {int(s60)} anos")
        elif s60 is not None or _int0(r.get("socio_60mais")):
            suc.append((12, "sócio com 60 anos ou mais" + (f", há {int(s60)} anos" if s60 is not None else "")))
            chips.append("Sócio 60+" + (f" há {int(s60)} anos" if s60 is not None else ""))
        fam = _int0(r.get("sx_familia"))
        if fam >= 2:
            suc.append((6, f"empresa familiar: {fam} sócios com o mesmo sobrenome"))
            chips.append(f"Família ({fam} sócios)")
        if _int0(r.get("sx_unico")):
            suc.append((5, "sócio único: uma pessoa decide a venda"))
            chips.append("Sócio único")
        if _int0(r.get("sx_adm60")):
            suc.append((3, "quem administra tem 60+"))
            chips.append("Administra com 60+")
    elif _int0(r.get("socio_60mais")):
        suc.append((12, "sócio com 60 anos ou mais"))
        chips.append("Sócio 60+")
    bruto = sum(v for v, _ in suc)
    fator = (min(1.0, TETO_SUCESSAO / bruto) if bruto else 1.0) * w_suc
    pts += [(v * fator, txt) for v, txt in suc]

    # controle: fundo, grupo do setor, sócio empresa
    ctrl = ""
    fundo = _txt(r.get("sx_fundo")) if tem_sx else ""        # vazio do pandas chega como NaN: não é nome
    gn = _int0(r.get("sx_grupo_n"))
    nomes_pj = _txt(r.get("sx_pj_nomes"))
    if fundo:
        via = " (por holding)" if _int0(r.get("sx_fundo_nivel")) == 2 else ""
        pts.append((-40, f"já tem fundo entre os sócios{via}: {_nome_empresa(fundo)}"))
        ctrl = f"Fundo{via}: {_nome_empresa(fundo)}"
    elif not tem_sx and _int0(r.get("socio_pj")) and re.search(_FUNDO_RX, _txt(r.get("socios")).upper()):
        pts.append((-40, "sócio parece ser fundo de investimento (pelo nome)"))
        ctrl = "Fundo (pelo nome do sócio)"
    elif gn >= 2:
        g = _nome_empresa(r.get("sx_grupo_nome"))
        pts.append((-20, f"de um grupo com {gn} empresas da mesma atividade: {g}"))
        ctrl = f"Grupo do setor: {g} ({gn} empresas)"
    elif _int0(r.get("socio_pj")):
        pts.append((-8, "tem sócio que é empresa (holding ou grupo)"))
        ctrl = "Sócio é empresa" + (f": {'; '.join(_nome_empresa(n) for n in nomes_pj.split('; '))}" if nomes_pj else "")

    # Tese do fundo: faturamento estimado, UFs e setores
    t_lo, t_hi = (_num(t.get("revenue_min_mm")) or 0) * 1e6, (_num(t.get("revenue_max_mm")) or 0) * 1e6
    if (t_lo or t_hi) and ("rx_min" in r or "rx_max" in r):
        from . import receita
        ch = receita.chance({"q": _lista(r.get("rx_q")), "min": _num(r.get("rx_min")), "max": _num(r.get("rx_max"))}, t_lo, t_hi)
        if ch is not None:                            # de +8 (certeza de estar na faixa) a -15 (certeza de estar fora)
            pts.append((23 * ch - 15, f"{round(ch * 100)}% de chance de o faturamento ({_txt(r.get('rx_txt'))}) estar na faixa da tese"))
    ufs = t.get("ufs") or []
    if ufs and str(r.get("uf") or "") in ufs:
        pts.append((4, "UF da tese"))
    cn = str(r.get("cnae_prin") or "")
    if (t.get("sectors_excluded") or t.get("sectors_preferred")) and cn:
        from .buyers import cnae_desc
        desc = _norm_txt(cnae_desc(cn))
        for ph in _frases(t.get("sectors_excluded")):
            if ph in desc:
                pts.append((-30, f"setor que a tese exclui ({ph})"))
                break
        for ph in _frases(t.get("sectors_preferred")):
            if ph in desc:
                pts.append((6, f"setor preferido da tese ({ph})"))
                break

    pts += risco_info(r)[0]
    nota = max(0, min(100, round(sum(v for v, _ in pts))))
    motivos = "; ".join(f"{'+' if v >= 0 else '-'}{abs(round(v))} {txt}"
                        for v, txt in sorted(pts, key=lambda x: -abs(x[0])) if round(v))
    return nota, motivos, " · ".join(chips), ctrl


def aplicar_nota(df) -> None:
    """Acrescenta nota, motivos, sucessão, fundo/grupo e as vendas ao governo já consultadas (cache, sem rede)."""
    t, hoje = _tese(), _dt.date.today()
    res = [nota_linha(r, t, hoje) for r in df.to_dict("records")]
    df["nota"] = [x[0] for x in res]
    df["nota_motivos"] = [x[1] for x in res]
    df["risco"] = [risco_info(r)[1] for r in df.to_dict("records")]
    df["sucessao"] = [x[2] for x in res]
    df["controle"] = [x[3] for x in res]
    if "gov" not in df.columns:
        aplicar_gov(df)


def aplicar_gov(df) -> None:
    """Vendas ao governo já consultadas no PNCP (cache, sem rede)."""
    gov = [None] * len(df)
    try:
        from . import pncp
        cnpjs = ["".join(ch for ch in str(c or "") if ch.isdigit()) for c in (df["cnpj"] if "cnpj" in df.columns else [])]
        cache = pncp.do_cache(cnpjs)
        gov = [(cache.get(c) or {}).get("valor") for c in cnpjs] or gov
    except Exception:
        pass
    df["gov"] = gov


def _lista(v):
    """rx_q chega como lista, tupla ou array (pandas/numpy); vazio vira None."""
    if v is None or isinstance(v, (str, float, int)):
        return None
    try:
        out = [float(x) for x in v]
    except TypeError:
        return None
    return out or None


def faixa_receita(filters: dict | None) -> tuple[float, float]:
    """Faixa de faturamento (R$) para a chance: a do filtro; sem ela, a da Tese."""
    f = filters or {}
    lo, hi = (_num(f.get("rec_min_mm")) or 0) * 1e6, (_num(f.get("rec_max_mm")) or 0) * 1e6
    if lo or hi:
        return lo, hi
    t = _tese()
    return (_num(t.get("revenue_min_mm")) or 0) * 1e6, (_num(t.get("revenue_max_mm")) or 0) * 1e6


def aplicar_receita(df, filters: dict | None = None) -> None:
    """Curva de faturamento estimado (app/receita.py): rx_min e rx_max (faixa de 80%), rx_p50 (centro), rx_q (percentis),
    rx_conf, rx_txt, rx_como e rx_chance (chance, em %, de estar na faixa do filtro ou da Tese)."""
    from . import receita, receita_ia
    ia = receita_ia.cache()                          # o que já foi pesquisado com IA vale mais
    rows = df.to_dict("records")
    res: list = [None] * len(rows)
    resto = []
    for i, r in enumerate(rows):
        c = "".join(ch for ch in str(r.get("cnpj") or "") if ch.isdigit())
        est = receita_ia.estimativa(ia.get(c)) if c in ia else None
        if est:
            est.setdefault("q", receita.q_de_faixa(est.get("min"), est.get("max")))
            est.setdefault("p50", receita.peso_log(est.get("min"), est.get("max")))
            res[i] = est
        else:
            resto.append(i)
    if resto:
        for i, e in zip(resto, receita.estimar_lote([rows[i] for i in resto], [_num(rows[i].get("gov")) for i in resto])):
            res[i] = e
    lo, hi = faixa_receita(filters)
    df["rx_ia"] = [bool(x.get("ia")) for x in res]
    df["rx_min"] = [x["min"] for x in res]
    df["rx_max"] = [x["max"] for x in res]
    df["rx_p50"] = [x.get("p50") for x in res]
    df["rx_q"] = [x.get("q") for x in res]
    df["rx_conf"] = [x["conf"] for x in res]
    df["rx_txt"] = [x["txt"] for x in res]
    df["rx_como"] = ["; ".join(x["como"]) for x in res]
    ch = [receita.chance(x, lo, hi) if (lo or hi) else None for x in res]
    df["rx_chance"] = [None if c is None else round(c * 100) for c in ch]


def aplicar_regra_setor(df, filters: dict, parquet_path) -> dict | None:
    """Busca por setor: faturamento pela regra do setor (IA + balanços reais) e EBITDA pela margem (app/regra_setor.py)."""
    pf = filters.get("peers") if _peers_basicos(filters) else None
    if pf is None or not len(df):
        return None
    from . import regra_setor
    rg0 = regra_setor.validar(pf.get("regra"))
    medida = (rg0 or {}).get("medida") or "funcionario"
    try:
        anc = regra_setor.ancoras_cnae(parquet_path, [str(c) for c in (pf.get("cnaes") or [])][:20], medida)
    except Exception:                                 # sem os arquivos extras da base: segue só com a lista e a pesquisa
        anc = []
    rg = regra_setor.calibrar(rg0, df.to_dict("records"), anc, medida)
    regra_setor.aplicar(df, rg, faixa_receita(filters))
    return regra_setor.resumo(rg)


def filtrar_receita(df, filters: dict):
    """Tira quem tem chance menor que rec_chance_min (%, padrão 20) de faturar entre o mínimo e o máximo (R$ mi).
    Quem não tem estimativa fica."""
    lo = (_num(filters.get("rec_min_mm")) or 0) * 1e6
    hi = (_num(filters.get("rec_max_mm")) or 0) * 1e6
    if not lo and not hi or not len(df):
        return df, None
    from . import receita
    corte = _num(filters.get("rec_chance_min"))
    corte = 20.0 if corte is None else corte
    qs = df["rx_q"] if "rx_q" in df.columns else [None] * len(df)
    manter = []
    for q, a, b in zip(qs, df["rx_min"], df["rx_max"]):
        c = receita.chance({"q": _lista(q), "min": _num(a), "max": _num(b)}, lo, hi)
        manter.append(c is None or c * 100 >= corte)
    fora = len(manter) - sum(manter)
    return df[manter].copy(), fora


def _pipeline_rows(df, limit: int = 300) -> list[dict]:
    """Aprovadas para o botão "Adicionar ao pipeline": só dados da empresa (CNPJ, nome, UF, setor)."""
    try:
        from .ibge import _load
        classes = {c["id"]: c["d"] for c in (_load("cnae_classes.json").get("classes") or [])}
    except Exception:
        classes = {}
    out = []
    hoje = _dt.date.today()
    for r in df.head(limit).to_dict("records"):
        cnpj = "".join(ch for ch in str(r.get("cnpj") or "") if ch.isdigit())
        if len(cnpj) != 14:
            continue
        fant = r.get("nome_fantasia")
        fant = fant.strip() if isinstance(fant, str) else ""
        cnae = "".join(ch for ch in str(r.get("cnae_prin") or "") if ch.isdigit())
        setor = classes.get(cnae[:5], "").lower()             # a lista do IBGE vem em maiúsculas
        gov = _num(r.get("gov"))
        ini = r.get("data_inicio")                           # para os filtros da lista: anos de empresa, porte e filiais
        try:
            ini = ini.date() if hasattr(ini, "date") else ini
            if not (isinstance(ini, _dt.date) and ini.year == ini.year):   # NaT (data vazia) também é "date", com ano NaN
                ini = None
            anos = (hoje.year - ini.year - ((hoje.month, hoje.day) < (ini.month, ini.day))) if ini else None
        except Exception:
            ini, anos = None, None
        out.append({"cnpj": cnpj, "razao_social": str(r.get("razao_social") or "").strip(), "nome_fantasia": fant,
                    "anos": anos, "desde": ini.year if isinstance(ini, _dt.date) else None,
                    "capital": _num(r.get("capital_social")), "porte": _PORTE.get(str(r.get("porte") or "").strip(), ""),
                    "filiais": _int0(r.get("n_filiais")),
                    "uf": str(r.get("uf") or "").strip(), "cnae": cnae, "setor": setor[:1].upper() + setor[1:],
                    "nota": _int0(r.get("nota")), "motivos": [m for m in str(r.get("nota_motivos") or "").split("; ") if m],
                    "sucessao": _txt(r.get("sucessao")), "controle": _txt(r.get("controle")), "gov": gov,
                    "cidade": _txt(r.get("municipio")), "telefone": _txt(r.get("telefone")), "email": _txt(r.get("email")).lower(),
                    "site": _txt(r.get("site")), "email_obs": _txt(r.get("email_obs")), "tel_obs": _txt(r.get("tel_obs")),
                    "rx_txt": _txt(r.get("rx_txt")), "rx_conf": _txt(r.get("rx_conf")), "rx_min": _num(r.get("rx_min")),
                    "rx_max": _num(r.get("rx_max")), "rx_como": [c for c in _txt(r.get("rx_como")).split("; ") if c],
                    "rx_ia": bool(r.get("rx_ia")), "rx_p50": _num(r.get("rx_p50")), "rx_chance": _num(r.get("rx_chance")),
                    "risco": _txt(r.get("risco")), "li_url": _txt(r.get("li_url")), "li_size": _txt(r.get("li_size")),
                    "socios": _txt(r.get("socios")), "socio_pj": _int0(r.get("socio_pj")),
                    "origem": _txt(r.get("peer_origem")), "marca": _txt(r.get("peer_marca")), "eb_txt": _txt(r.get("eb_txt"))})
    return out


# Colunas da planilha, na ordem de leitura: (coluna da base, título, largura máxima, tipo).
# Ficam de fora: situação e matriz (os filtros já garantem), os códigos de natureza jurídica, os CNAEs
# secundários (uma lista longa de códigos), MEI (fica de fora pelos filtros) e o antigo "motivo".
_COLUNAS = [
    ("nota", "Nota de encaixe (estimativa)", 12, "int"), ("cnpj", "CNPJ", 20, "txt"), ("razao_social", "Razão social", 46, "txt"), ("nome_fantasia", "Nome fantasia", 30, "txt"),
    ("municipio", "Cidade", 24, "txt"), ("uf", "UF", 8, "centro"), ("atividade", "Atividade principal", 60, "txt"),
    ("data_inicio", "Fundada em", 13, "data"), ("anos", "Anos de empresa", 11, "int"), ("porte", "Porte", 16, "txt"),
    ("capital_social", "Capital social (R$)", 18, "dinheiro"), ("simples", "Simples Nacional", 11, "simnao"),
    ("n_socios", "Sócios", 9, "int"), ("socio_60mais", "Sócio com 60+", 11, "simnao"), ("socio_pj", "Sócio é empresa", 11, "simnao"),
    ("n_filiais", "Filiais", 9, "int"), ("recorrencia", "Recorrência provável", 13, "simnao"),
    ("rx_txt", "Faturamento provável (50% de chance)", 22, "txt"), ("rx_min", "Faturamento provável: de (R$)", 18, "dinheiro"),
    ("rx_max", "Faturamento provável: até (R$)", 18, "dinheiro"), ("rx_p50", "Faturamento central estimado (R$)", 18, "dinheiro"),
    ("rx_chance", "Chance de estar na faixa (%)", 12, "int"), ("rx_conf", "Confiança da estimativa", 12, "txt"),
    ("sucessao", "Sucessão", 36, "txt"), ("controle", "Fundo ou grupo", 40, "txt"), ("risco", "Riscos", 40, "txt"),
    ("gov", "Vendas ao governo em 12 meses (R$, PNCP)", 18, "dinheiro"),
    ("telefone", "Telefone", 18, "txt"), ("tel_obs", "Telefone é de quem", 24, "txt"), ("email", "E-mail", 34, "txt"),
    ("email_obs", "E-mail é de quem", 28, "txt"), ("site", "Site (pelo e-mail)", 30, "txt"), ("socios", "Nomes dos sócios", 60, "txt"),
    ("nota_motivos", "Por que essa nota", 90, "txt"), ("rx_como", "Como estimamos o faturamento", 90, "txt"),
]
_COL_PEER = ("peer_txt", "Como entrou na lista", 32, "txt")
_COL_EBITDA = [("eb_min", "EBITDA provável: de (R$)", 18, "dinheiro"), ("eb_max", "EBITDA provável: até (R$)", 18, "dinheiro")]


def _colunas(df) -> list[tuple]:
    """As colunas da planilha; a busca por setor ganha a origem de cada empresa e o EBITDA estimado."""
    cols = list(_COLUNAS)
    if "eb_min" in df.columns:
        i = next(k for k, c in enumerate(cols) if c[0] == "rx_conf") + 1
        cols[i:i] = _COL_EBITDA
    if "peer_txt" in df.columns:
        i = next(k for k, c in enumerate(cols) if c[0] == "nome_fantasia") + 1
        cols.insert(i, _COL_PEER)
    return cols


_PORTE = {"01": "Micro", "03": "Pequena (EPP)", "05": "Média ou grande", "00": "Não informado"}


def _sim_nao(v) -> str:
    try:
        return "Sim" if int(v) == 1 else "Não"
    except (TypeError, ValueError):
        return "Não"


def _vazio(v) -> bool:
    return v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip())


def _linhas_planilha(df, cols: list | None = None) -> list[list]:
    """Cada empresa como a planilha mostra: CNPJ formatado, atividade com nome, datas e números de verdade."""
    from .buyers import cnae_desc, fmt_cnae, fmt_cnpj
    hoje = _dt.date.today()
    out = []
    for r in df.to_dict("records"):
        cnae = r.get("cnae_prin")
        ativ = (fmt_cnae(cnae) + (" · " + cnae_desc(cnae) if cnae_desc(cnae) else "")) if not _vazio(cnae) else ""
        ini = r.get("data_inicio")
        if hasattr(ini, "date") and not isinstance(ini, _dt.date):
            ini = ini.date()                                 # Timestamp do pandas
        if isinstance(ini, _dt.datetime):
            ini = ini.date()
        if not isinstance(ini, _dt.date):
            ini = None
        anos = (hoje.year - ini.year - ((hoje.month, hoje.day) < (ini.month, ini.day))) if ini else None
        cap = r.get("capital_social")
        vals = {"cnpj": fmt_cnpj(r.get("cnpj")), "atividade": ativ, "data_inicio": ini, "anos": anos,
                "porte": _PORTE.get(str(r.get("porte") or "").strip(), ""), "capital_social": None if _vazio(cap) else float(cap),
                "recorrencia": 1 if r.get("modelo") == "recorrência provável" else 0,
                "gov": _num(r.get("gov")), "rx_min": _num(r.get("rx_min")), "rx_max": _num(r.get("rx_max")),
                "rx_p50": _num(r.get("rx_p50")), "rx_chance": _num(r.get("rx_chance")),
                "eb_min": _num(r.get("eb_min")), "eb_max": _num(r.get("eb_max"))}
        linha = []
        for col, _t, _w, tipo in (cols or _COLUNAS):
            v = vals[col] if col in vals else r.get(col)
            if tipo == "simnao":
                v = _sim_nao(v)
            elif tipo == "int":
                v = None if _vazio(v) else int(v)
            elif tipo == "txt":
                v = "" if _vazio(v) else " ".join(str(v).split())
            linha.append(v)
        out.append(linha)
    return out


def _aba_fora(wb, fora: list) -> None:
    """Busca por setor: as empresas que a IA citou e não foram achadas na base, para pesquisar depois."""
    from urllib.parse import quote_plus
    from . import planilha as P
    ws = P.aba(wb, "Citadas fora da base", P.CLARO)
    dados, links = [], []
    for f in fora[:200]:
        if not isinstance(f, dict):
            continue
        t = f.get("talvez") or {}
        nome = " ".join(str(f.get("nome") or "").split())[:80]
        site = re.sub(r"[^a-z0-9.\-]", "", str(f.get("site") or "").lower())[:80]
        cnpj = re.sub(r"\D", "", str(t.get("cnpj") or ""))[:14]
        dados.append([nome, str(f.get("uf") or "")[:2], site, " ".join(str(t.get("razao_social") or "").split())[:120],
                      (f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}" if len(cnpj) == 14 else ""), "Pesquisar no Google"])
        links.append((site, "https://www.google.com/search?q=" + quote_plus(f"{nome} CNPJ")))
    P.tabela(ws, [("Empresa (como a IA citou)", 34), ("UF citada", 10, "centro"), ("Site", 28), ("Talvez seja (na Receita)", 46),
                  ("CNPJ do talvez", 22), ("Pesquisar", 22)], dados)
    for k, (site, busca) in enumerate(links, start=2):
        if site:
            P.link(ws.cell(k, 3), "https://" + site)
        P.link(ws.cell(k, 6), busca)


def _write_xlsx(path, aprov_df, aval_df, funnel, sql_text, base_mes: str = "", rais: dict | None = None,
                fora: list | None = None, aviso: str = ""):
    from . import planilha as P
    wb = P.livro()

    def aba_empresas(titulo, df, cor):
        ws = P.aba(wb, titulo, cor)
        cols = _colunas(df)
        linhas = _linhas_planilha(df, cols)
        # largura: o maior texto das primeiras linhas, com folga, e um teto por coluna
        amostra, larg = linhas[:3000], []
        for i, (_c, t, teto, tipo) in enumerate(cols):
            maior = max([len(str(l[i])) for l in amostra if l[i] not in (None, "")] or [0])
            if tipo == "dinheiro":
                maior = max([len(f"{l[i]:,.0f}") for l in amostra if isinstance(l[i], float)] or [0])
            if tipo == "txt":
                maior = round(maior * 1.12)                  # razão social vem em maiúsculas, mais largas que a média
            larg.append(min(max(maior + 4, min(len(t), 14) + 4, 9), teto))
        P.tabela(ws, [(t, w, tipo) for (_c, t, _teto, tipo), w in zip(cols, larg)], linhas, fixas=3, cab_altura=34,
                 vazio="Nenhuma empresa nesta aba.")         # nota, CNPJ e razão social ficam parados ao rolar para o lado

    aba_empresas("Aprovadas", aprov_df, P.VERDE)
    aba_empresas("Avaliar", aval_df, P.AMBAR)
    if fora:
        _aba_fora(wb, fora)
    if rais:
        _aba_rais(wb, rais)

    blocos = [
        *([("p", aviso)] if aviso else []),
        ("h", "As abas"),
        ("kv", "Aprovadas", "Empresas de porte médio ou grande com receita recorrente provável (pelo nome) ou sócio com 60 anos "
                            "ou mais. São os candidatos mais fortes."),
        ("kv", "Avaliar", "Passaram em todos os filtros, mas sem esses sinais. Vale confirmar faturamento e número de "
                          "funcionários antes de abordar."),
        *([("kv", "Setor (RAIS)", "Quantos estabelecimentos do setor existem em cada faixa de funcionários, empregos e salário "
                                  "médio, pela RAIS do Ministério do Trabalho, com os mesmos CNAEs e UFs dos filtros. A RAIS "
                                  "pública não tem CNPJ: mede o setor, não diz quem é quem.")] if rais else []),
        ("kv", "Funil", "Quantas empresas saíram em cada filtro, na ordem em que foram aplicados."),
        ("kv", "SQL", "Os mesmos filtros em linguagem de banco de dados, para conferir ou refazer."),
        ("h", "As colunas"),
        ("kv", "Faturamento estimado", "Faixa, não número exato. Junta as regras do Simples e do MEI, o tamanho típico do setor "
                                       "(RAIS e IBGE) conforme o capital social, as filiais e a idade da empresa, o tamanho no registro "
                                       "do setor quando existe (matrículas no Censo Escolar, profissionais e leitos no CNES, "
                                       "transportadora pequena na ANTT), o porte no BNDES (receita do grupo na data do contrato), a "
                                       "receita entregue à CVM e as vendas ao governo já consultadas. A coluna Como estimamos mostra "
                                       "cada pista. Confiança alta: número da CVM. Média: confirmada por BNDES recente ou PNCP. "
                                       "Baixa: só o modelo do setor."),
        ("kv", "Nota de encaixe", "De 0 a 100: estimativa com sinais públicos, ajustada pela Tese do fundo da Configuração. Soma "
                                  "pontos de tamanho (fora do Simples, capital social, filiais, porte), maturidade (anos de "
                                  "empresa) e sucessão (sócio com 60+, tempo de casa, empresa familiar, sócio único) e tira pontos "
                                  "de quem já tem fundo ou é de grupo do setor. A coluna Por que essa nota mostra cada ponto. "
                                  "Não é faturamento."),
        ("kv", "Sucessão", "Pela data de entrada e a faixa de idade dos sócios na Receita."),
        ("kv", "Fundo ou grupo", "Sócios que são fundos de PE ou gestoras (base da CVM), direto ou por holding, e sócios-empresa "
                                 "que já controlam outras empresas da mesma atividade."),
        ("kv", "Vendas ao governo", "Valor homologado no PNCP nos últimos 12 meses, quando você consultou pela tela (Lei 14.133; "
                                    "só o CNPJ da matriz). Em branco = não consultado."),
        ("kv", "Telefone e e-mail", "O cadastro da Receita muitas vezes traz o contato do escritório de contabilidade. Quando o "
                                    "mesmo e-mail ou telefone aparece em 30 empresas ou mais, a planilha marca como do contador. "
                                    "E-mail com o domínio da própria empresa vira o site dela; e-mail de Gmail, Hotmail e afins é "
                                    "pessoal e pode ser do dono."),
        ("h", "Importante"),
        ("p", "Faturamento e funcionários não existem na base pública do CNPJ: a planilha nunca inventa esses números."),
    ]
    fonte = f"Fonte: base pública do CNPJ{', versão de ' + base_mes if base_mes else ''}."
    P.pagina(P.aba(wb, "Como ler"), "Prospecção", "Como ler esta planilha", fonte, blocos)

    P.tabela(P.aba(wb, "Funil"), [("Etapa do filtro", 64), ("Empresas que ficaram", 22, "int"), ("Saíram nesta etapa", 22, "int")],
             [[f["camada"], f["restaram"], f["cairam"]] for f in funnel], filtro=False)

    wq = P.aba(wb, "SQL")
    for i, line in enumerate(sql_text.splitlines() or [""], 1):
        wq.cell(i, 1, line).font = P.fonte(10, nome=P.FONTE_CODIGO)
    wq.column_dimensions["A"].width = 110
    P.salvar(wb, path)


def _aba_rais(wb, r: dict) -> None:
    """Aba "Setor (RAIS)": o universo do setor no mesmo recorte dos filtros (estabelecimentos, não empresas)."""
    from . import planilha as P
    from . import rais as _rais
    ws = P.aba(wb, "Setor (RAIS)", P.CINZA)
    rc = r.get("recorte") or {}
    cn = rc.get("cnaes") or []
    ativ = (f"Atividades: {', '.join(cn[:12]) + (' e outras' if len(cn) > 12 else '') if cn else 'todos os setores'}. "
            f"Recorte: {_rais.descricao_recorte(r)}.")
    linha = P.pagina(ws, "Prospecção", f"Tamanho do setor na RAIS {r.get('ano')}", "", [("p", ativ), ("p", _rais.NOTA)],
                     larguras=(58, 20, 20, 20))

    def tabela(titulo, cols, dados) -> int:
        nonlocal linha
        ws.cell(linha + 1, 2, titulo.upper()).font = P.fonte(9, P.COR, True)
        ws.row_dimensions[linha + 1].height = 22
        cab = linha + 2
        linha = P.tabela(ws, [(t, None, k) for t, k in cols], dados, linha=cab, col=2, filtro=False, congelar=False,
                         cab_altura=24) + 1
        return cab

    a = r.get("anterior") or {}
    ind = [["Estabelecimentos com empregado", r["estabelecimentos"]],
           ["Empregos em 31/12", r["empregos"]],
           ["Empregos por estabelecimento (média)", r["empregos_por_estab"]],
           ["Estabelecimentos de 20 a 99 empregados", r["de_20_a_99"]],
           ["Estabelecimentos com 100 ou mais empregados", r["de_100_ou_mais"]]]
    if r.get("salario_medio"):
        ind.append(["Remuneração média de dezembro (R$)", r["salario_medio"]])
    if a:
        ind.append([f"Variação de estabelecimentos contra {a['ano']} (%)", a.get("var_estab_pct")])
        ind.append([f"Variação de empregos contra {a['ano']} (%)", a.get("var_emp_pct")])
    cab = tabela("Indicadores", [("Indicador", "txt"), ("Valor", "num1")], ind)
    for k in range(len(ind)):                                  # inteiro sem casa; R$ com duas
        c = ws.cell(cab + 1 + k, 3)
        c.number_format = "#,##0.00" if "R$" in ind[k][0] else "#,##0" if isinstance(c.value, int) else "#,##0.0"
    tabela("Estabelecimentos por faixa de empregados", [("Faixa de empregados", "txt"), ("Estabelecimentos", "int"), ("% do total", "fracao")],
           [[f["faixa"], f["estabelecimentos"], f["pct"] / 100] for f in r["faixas"]])
    f = r.get("fragmentacao") or {}
    if f.get("sinal"):                                         # o setor é fragmentado? (mesma régua do Explorador de nichos)
        red = f.get("redes") or {}
        fr = [["Resultado", f["sinal"].capitalize()], ["Leitura", f.get("texto", "")]]
        if f.get("conc_emp") is not None:
            fr.append([f"Empregos em unidades com 250+ (concentrado a partir de {f['lim_emp']:.0f}%)", f["conc_emp"] / 100])
        if red:
            fr.append([f"Unidades nas 10 maiores redes, CR10 (concentrado a partir de {f['lim_redes']:.0f}%)", red["pct_top10"] / 100])
            fr.append(["Unidades ativas Ltda e S.A. na Receita (mesmas atividades e UFs)", red["unidades"]])
            for m in red.get("maiores") or []:
                fr.append([f"Rede: {m.get('nome') or m['basico']}", m["unidades"]])
        if f.get("metade_unidades_pct") is not None:
            fr.append(["Parte das unidades (as maiores) que soma metade dos empregos", f["metade_unidades_pct"] / 100])
        fr.append(["Empresas-alvo (unidades com 20 a 249 empregados)", f.get("alvos", 0)])
        cab = tabela("O setor é fragmentado?", [("Indicador", "txt"), ("Valor", "txt")], fr)
        for k, linha_f in enumerate(fr):
            c = ws.cell(cab + 1 + k, 3)
            if isinstance(linha_f[1], float):
                c.number_format = "0.0%"
            elif isinstance(linha_f[1], int):
                c.number_format = "#,##0"
        tabela("Unidades x empregos por porte", [("Empregados por unidade", "txt"), ("% das unidades", "fracao"), ("% dos empregos", "fracao")],
               [[g["grupo"], g["pct_unidades"] / 100, g["pct_empregos"] / 100] for g in f.get("grupos") or []])
    tabela("Por UF", [("UF", "txt"), ("Estabelecimentos", "int"), ("Empregos", "int"), ("Remuneração média de dezembro (R$)", "num2")],
           [[u["uf"], u["estabelecimentos"], u["empregos"], u.get("salario_medio")] for u in r["por_uf"]])
    if len(r.get("por_atividade") or []) > 1:
        tabela("Por atividade (CNAE)", [("Atividade", "txt"), ("Estabelecimentos", "int"), ("Empregos", "int")],
               [[f"{x['cnae']} {x['atividade']}".strip(), x["estabelecimentos"], x["empregos"]] for x in r["por_atividade"][:200]])
    ws.cell(linha + 1, 2, f"Fonte: {r.get('fonte')}. Remuneração em R$ nominais de dezembro, vínculos ativos em 31/12.").font = \
        P.fonte(9.5, P.CINZA)
