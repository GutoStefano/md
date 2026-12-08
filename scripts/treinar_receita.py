"""Treina o ponto de partida da curva de faturamento (app/receita.py) e as "empresas gêmeas".

Grava no arquivo de receita (rfb_receita_AAAAMM.parquet), por empresa:
- rx_mu, rx_sd: centro e desvio (log10 do faturamento do último ano fechado) de um modelo aditivo treinado nas empresas
  com faturamento conhecido: porte do cliente no BNDES (faixa pela receita do grupo, trazida para hoje pela inflação e
  pelo crescimento) e receita exata da CVM. Sinais: setor (divisão, grupo, classe e subclasse do CNAE), UF, regime e
  porte, capital social, idade, filiais (e em quantas UFs e cidades), natureza jurídica, sócios (número, sócio empresa,
  60+, grupo, fundo, família), CNAEs secundários, tipo de e-mail e telefone (próprio, provedor, do contador), tamanho da
  cidade, produtos ativos na ANVISA, inspeção federal (SIF) e habilitação para exportar, usinas na ANEEL (MW),
  aumento de capital e mudança de porte em 12 e 24 meses, tamanho da dívida ativa (PGFN) e, com --estab, o endereço (galpão, sala, loja, andar, rodovia…) e quantas empresas dividem o mesmo endereço.
  A curva de quem tem a verdade sai de um modelo que NÃO viu essa empresa (validação cruzada em 5 partes), para a
  verdade não contar duas vezes quando o app junta o BNDES como prova.
- rx_g_n, rx_g_nivel, rx_g_p10/_p50/_p90: as empresas gêmeas (mesma classe CNAE, regime e faixa de capital, idade e
  unidades; com poucas, sobe para recortes maiores) com faturamento conhecido, e os percentis delas (log10).

O BNDES atende empresas mais organizadas que a média: o treino pondera cada recorte (setor × regime e porte) pela
participação dele na base inteira. Os números de acerto saem no fim (verossimilhança e cobertura fora da amostra).

Uso: python scripts/treinar_receita.py [--base rfb_base_AAAAMM.parquet] [--receita rfb_receita_AAAAMM.parquet]
       [--estab pasta com Estabelecimentos0..9.zip] [--iter 400]
Sem numpy além do que o app já tem (sem scipy/sklearn).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app import receita  # noqa: E402

NAT = ("2062", "2240", "2054", "2046", "2038")
HOLDING = ("6462", "6463", "6470")
FOLDS = 5
LAMBDA = 4.0            # regularização (L2) dos pesos
HBINS = np.arange(3.5, 10.5001, 0.25)          # histogramas das gêmeas (log10)
MIN_GEMEAS = 25
UFS_BASE = ("SP", "RJ", "MG", "ES", "PR", "SC", "RS")
EST_COLS = ["cnpj_basico", "cnpj_ordem", "cnpj_dv", "matriz", "nome_fantasia", "situacao", "data_sit", "motivo_sit",
            "cidade_ext", "pais", "data_inicio", "cnae_prin", "cnae_sec", "tipo_logr", "logradouro", "numero", "compl",
            "bairro", "cep", "uf", "municipio", "ddd1", "tel1", "ddd2", "tel2", "ddd_fax", "fax", "email", "sit_especial",
            "data_sit_especial"]
COMPL = [("galpao", "GALPAO|BARRACAO|ARMAZEM|DEPOSITO|PAVILHAO|GALP"), ("rodovia", r"\bKM\b|RODOVIA|\bROD\b"),
         ("rural", "FAZENDA|SITIO|CHACARA|ZONA RURAL|GLEBA"), ("andar", r"ANDAR|PAVIMENTO|\bPAV\b|\d+ ?O? ?AND"),
         ("sala", r"\bSALA\b|\bSL\b|\bCONJ|\bCJ\b|ESCRITORIO|\bESC\b"), ("loja", r"\bLOJA\b|\bLJ\b|\bBOX\b|QUIOSQUE|SHOPPING"),
         ("lote", r"\bLOTE\b|\bQUADRA\b|\bLT\b|\bQD\b"), ("casa", r"\bAPTO\b|\bAPARTAMENTO\b|\bAP\b|\bCASA\b|FUNDOS"),
         ("bloco", r"\bBLOCO\b|\bTORRE\b|\bBL\b")]


def q(p) -> str:
    return str(p).replace("\\", "/").replace("'", "''")


# ------------------------------------------------------------------ endereço (opcional, dos zips da Receita)
def enderecos(zips: Path, trab: Path, con) -> str | None:
    """Matriz ativa de cada empresa: tipo de complemento, tipo de logradouro e quantas empresas dividem o endereço."""
    arqs = sorted(zips.glob("Estabelecimentos*.zip"))
    if not arqs:
        return None
    partes = []
    ufs = ",".join(f"'{u}'" for u in UFS_BASE)
    cols = "{" + ", ".join(f"'{c}': 'VARCHAR'" for c in EST_COLS) + "}"
    for z in arqs:
        out = trab / (z.stem + ".parquet")
        partes.append(out)
        if out.exists():
            continue
        with zipfile.ZipFile(z) as zf:
            nome = zf.namelist()[0]
            csv = trab / (z.stem + ".csv")
            with zf.open(nome) as f, open(csv, "wb") as o:
                shutil.copyfileobj(f, o, 1 << 20)
        norm = "regexp_replace(strip_accents(upper(COALESCE({c}, ''))), '[^A-Z0-9 ]', ' ', 'g')"
        con.execute(f"""COPY (SELECT cnpj_basico AS b, matriz, {norm.format(c='compl')} AS compl, upper(COALESCE(tipo_logr, '')) AS logr,
                regexp_replace(COALESCE(cep, ''), '\\D', '', 'g') || '|' || upper(trim(COALESCE(numero, ''))) || '|' ||
                  regexp_replace({norm.format(c='compl')}, ' +', '', 'g') AS chave,
                (length(regexp_replace(COALESCE(cep, ''), '\\D', '', 'g')) = 8 AND upper(trim(COALESCE(numero, ''))) NOT IN ('', 'SN', 'S/N', 'S N', '0')) AS chave_ok
            FROM read_csv('{q(csv)}', delim=';', quote='"', header=false, columns={cols}, encoding='cp1252', ignore_errors=true)
            WHERE situacao = '02' AND uf IN ({ufs})) TO '{q(out)}' (FORMAT PARQUET)""")
        csv.unlink(missing_ok=True)
        print(f"  endereço: {z.name}", flush=True)
    lista = "[" + ", ".join(f"'{q(p)}'" for p in partes) + "]"
    tipo = "CASE " + " ".join(f"WHEN regexp_matches(compl, '{rx}') THEN '{nome}'" for nome, rx in COMPL) + \
        " WHEN trim(compl) = '' THEN 'vazio' ELSE 'outro' END"
    con.execute(f"""CREATE TABLE ende AS
        WITH e AS (SELECT * FROM read_parquet({lista})),
             n AS (SELECT chave, COUNT(DISTINCT b) AS n FROM e WHERE chave_ok GROUP BY chave)
        SELECT e.b, any_value({tipo}) AS compl_tipo,
               any_value(CASE WHEN logr IN ('RODOVIA', 'ESTRADA', 'AVENIDA', 'RUA', 'ALAMEDA', 'TRAVESSA', 'PRACA') THEN logr ELSE 'OUTRO' END) AS logr,
               max(COALESCE(n.n, 0)) AS n_end
        FROM e LEFT JOIN n ON n.chave = e.chave WHERE e.matriz = '1' GROUP BY e.b""")
    return "ende"


# ------------------------------------------------------------------ sinais e verdades
def montar_tabelas(con, base: Path, rx: Path, sx: Path | None, tem_end: bool, alvo: int, st: Path | None = None,
                   rk: Path | None = None) -> None:
    b = q(base)
    nat = ",".join(f"'{c}'" for c in NAT)
    prov = ",".join(f"'{p}'" for p in sorted(__import__("app.screening", fromlist=["PROVEDORES"]).PROVEDORES))
    t0 = time.time()
    con.execute(f"""CREATE TABLE agg AS SELECT substr(cnpj, 1, 8) AS b, COUNT(DISTINCT uf) AS n_uf, COUNT(DISTINCT municipio) AS n_mun
        FROM read_parquet('{b}') WHERE situacao = '02' GROUP BY 1""")
    con.execute(f"""CREATE TABLE mailn AS SELECT lower(trim(email)) AS k, COUNT(DISTINCT substr(cnpj, 1, 8)) AS n
        FROM read_parquet('{b}') WHERE email IS NOT NULL AND email <> '' GROUP BY 1""")
    con.execute(f"""CREATE TABLE teln AS SELECT regexp_replace(telefone, '\\D', '', 'g') AS k, COUNT(DISTINCT substr(cnpj, 1, 8)) AS n
        FROM read_parquet('{b}') WHERE telefone IS NOT NULL AND telefone <> '' GROUP BY 1""")
    con.execute(f"""CREATE TABLE munn AS SELECT municipio, COUNT(*) AS n FROM read_parquet('{b}')
        WHERE matriz = 1 AND situacao = '02' GROUP BY 1""")
    print(f"  contagens auxiliares ({time.time() - t0:.0f}s)", flush=True)
    sxj = f"LEFT JOIN read_parquet('{q(sx)}') s ON s.cnpj_basico = substr(e.cnpj, 1, 8)" if sx else ""
    sxc = ("COALESCE(s.sx_grupo_n, 0) AS grupo_n, (s.sx_fundo IS NOT NULL AND s.sx_fundo <> '') AS fundo, "
           "COALESCE(s.sx_familia, 0) AS familia, COALESCE(s.sx_unico, 0) AS unico") if sx else \
        "0 AS grupo_n, false AS fundo, 0 AS familia, 0 AS unico"
    endj = "LEFT JOIN ende en ON en.b = substr(e.cnpj, 1, 8)" if tem_end else ""
    rxcols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{q(rx)}')").fetchall()}
    hj = f"LEFT JOIN read_parquet('{q(rx)}') hx ON hx.cnpj_basico = substr(e.cnpj, 1, 8)"
    hc = ("hx.rx_cap_12m AS cap12, hx.rx_cap_24m AS cap24, hx.rx_porte_12m AS porte12, hx.rx_porte_24m AS porte24"
          if "rx_cap_12m" in rxcols else "NULL::DOUBLE AS cap12, NULL::DOUBLE AS cap24, NULL AS porte12, NULL AS porte24")
    stj = f"LEFT JOIN read_parquet('{q(st)}') st ON st.cnpj_basico = substr(e.cnpj, 1, 8)" if st else ""
    stcols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{q(st)}')").fetchall()} if st else set()
    stc = ("COALESCE(st.av_cosm, 0) + COALESCE(st.av_med, 0) + COALESCE(st.av_saude, 0) + COALESCE(st.av_san, 0) + COALESCE(st.av_alim, 0) AS av, "
           "COALESCE(st.sif_n, 0) AS sif_n, COALESCE(st.sif_area, '') AS sif_area, COALESCE(st.sif_paises, 0) AS sif_paises, "
           "COALESCE(st.ee_mw, 0) AS ee_mw, COALESCE(st.ee_regime, '') AS ee_regime") if "av_cosm" in stcols else \
        "0 AS av, 0 AS sif_n, '' AS sif_area, 0 AS sif_paises, 0.0 AS ee_mw, '' AS ee_regime"
    stc += (", COALESCE(st.li_size, 'sem') AS li_size, COALESCE(st.li_via, '') AS li_via" if "li_size" in stcols
            else ", 'sem' AS li_size, '' AS li_via")
    rkj = f"LEFT JOIN read_parquet('{q(rk)}') rk ON rk.cnpj_basico = substr(e.cnpj, 1, 8)" if rk else ""
    rkc = "COALESCE(rk.rk_pgfn_total, 0) AS pgfn, COALESCE(rk.rk_ibama_autos, 0) AS ibama" if rk else "0.0 AS pgfn, 0 AS ibama"
    endc = "COALESCE(en.compl_tipo, 'sem') AS compl_tipo, COALESCE(en.logr, 'sem') AS logr, COALESCE(en.n_end, 0) AS n_end" if tem_end else \
        "'sem' AS compl_tipo, 'sem' AS logr, 0 AS n_end"
    con.execute(f"""CREATE TABLE raw AS SELECT substr(e.cnpj, 1, 8) AS b, COALESCE(e.cnae_prin, '0000000') AS cnae, COALESCE(e.uf, '') AS uf, e.nat_jur_cod AS nat,
            CASE WHEN COALESCE(e.mei, 0) = 1 THEN 'M' WHEN COALESCE(e.simples, 0) = 1 THEN 'S' ELSE 'N' END AS reg,
            COALESCE(e.porte, '00') AS porte, greatest(COALESCE(e.capital_social, 0), 0) AS cap,
            COALESCE(greatest(date_diff('year', e.data_inicio, DATE '{alvo}-12-31'), 0), 0) AS idade,
            greatest(COALESCE(e.n_filiais, 1), 1) AS fil, COALESCE(a.n_uf, 1) AS n_uf, COALESCE(a.n_mun, 1) AS n_mun,
            COALESCE(e.n_socios, 0) AS soc, COALESCE(e.socio_pj, 0) AS pj, COALESCE(e.socio_60mais, 0) AS s60,
            CASE WHEN COALESCE(e.cnae_sec, '') = '' THEN 0 ELSE length(e.cnae_sec) - length(replace(e.cnae_sec, ',', '')) + 1 END AS n_sec,
            CASE WHEN COALESCE(e.email, '') = '' THEN 'nenhum'
                 WHEN COALESCE(mn.n, 0) >= 30 THEN 'contador'
                 WHEN regexp_matches(lower(split_part(e.email, '@', 2)), 'contab|contador|escritorio|fiscal|tributar') THEN 'contador'
                 WHEN lower(split_part(e.email, '@', 2)) IN ({prov}) THEN 'provedor' ELSE 'proprio' END AS mail,
            CASE WHEN COALESCE(e.telefone, '') = '' THEN 'nenhum' WHEN COALESCE(tn.n, 0) >= 30 THEN 'compartilhado'
                 WHEN regexp_matches(regexp_replace(e.telefone, '\\D', '', 'g'), '^[0-9]{{2}}[6-9]') THEN 'celular' ELSE 'fixo' END AS tel,
            COALESCE(m.n, 0) AS mun_n, {sxc}, {endc}, {hc}, {stc}, {rkc}
        FROM read_parquet('{b}') e
        LEFT JOIN agg a ON a.b = substr(e.cnpj, 1, 8)
        LEFT JOIN mailn mn ON mn.k = lower(trim(e.email))
        LEFT JOIN teln tn ON tn.k = regexp_replace(e.telefone, '\\D', '', 'g')
        LEFT JOIN munn m ON m.municipio = e.municipio
        {sxj} {endj} {hj} {stj} {rkj}
        WHERE e.matriz = 1 AND e.situacao = '02' AND e.nat_jur_cod IN ({nat})""")
    print(f"  empresas: {con.execute('SELECT COUNT(*) FROM raw').fetchone()[0]:,} ({time.time() - t0:.0f}s)", flush=True)

    def faixa(v, cortes, pre):
        partes = " ".join(f"WHEN {v} <= {c} THEN '{pre}{i}'" for i, c in enumerate(cortes))
        return f"CASE {partes} ELSE '{pre}{len(cortes)}' END"
    cap25 = "CASE WHEN cap <= 0 THEN 'k0' ELSE 'k' || CAST(floor(log10(greatest(cap, 1)) * 4) AS INTEGER) END"
    cap50 = "CASE WHEN cap <= 0 THEN 'K0' ELSE 'K' || CAST(floor(log10(greatest(cap, 1)) * 2) AS INTEGER) END"
    cap1 = "CASE WHEN cap <= 0 THEN '0' ELSE CAST(least(floor(log10(greatest(cap, 1))), 8) AS INTEGER)::VARCHAR END"
    idade = faixa("idade", [1, 3, 5, 8, 12, 16, 20, 25, 30, 40], "a")
    ageg = faixa("idade", [4, 10, 20], "A")
    fil = faixa("fil", [1, 2, 3, 5, 10, 20, 50, 100], "f")
    filg = faixa("fil", [1, 3, 10], "F")
    con.execute(f"""CREATE TABLE feat AS SELECT b,
            'd' || substr(cnae, 1, 2) AS f_div, 'g' || substr(cnae, 1, 3) AS f_grp, 'c' || substr(cnae, 1, 5) AS f_cls, 's' || cnae AS f_sub,
            'u' || uf AS f_uf, 'r' || reg || porte AS f_reg, {cap25} AS f_cap, {cap50} || reg AS f_capreg,
            {idade} AS f_age, {idade} || reg AS f_agereg, {fil} AS f_fil, {fil} || reg AS f_filreg,
            'nu' || least(n_uf, 4) AS f_nuf, {faixa('n_mun', [1, 2, 5, 10, 30], 'nm')} AS f_nmun, 'n' || nat AS f_nat,
            {faixa('soc', [0, 1, 2, 3, 5, 10], 'so')} AS f_soc, 'pj' || pj AS f_pj, 's60' || s60 AS f_s60,
            {faixa('grupo_n', [0, 1, 3, 10], 'gr')} AS f_grupo, 'fu' || CAST(fundo AS INTEGER) AS f_fundo, 'fa' || familia AS f_fam,
            'un' || unico AS f_unico, {faixa('n_sec', [0, 2, 5, 10, 20], 'sc')} AS f_sec, 'm' || mail AS f_mail, 't' || tel AS f_tel,
            'e' || compl_tipo AS f_compl, 'l' || logr AS f_logr, {faixa('n_end', [0, 1, 3, 10, 50], 'ne')} AS f_nend,
            {faixa('mun_n', [500, 2000, 10000, 50000, 200000], 'mu')} AS f_mun,
            'd' || substr(cnae, 1, 2) || reg AS f_divreg, 'd' || substr(cnae, 1, 2) || '_' || {cap1} AS f_divcap,
            'd' || substr(cnae, 1, 2) || {filg} AS f_divfil, 'd' || substr(cnae, 1, 2) || {ageg} AS f_divage,
            'u' || uf || reg AS f_ufreg, 'e' || compl_tipo || substr(cnae, 1, 1) AS f_compldiv,
            -- sinais de tamanho por registro e de crescimento
            {faixa('av', [0, 5, 20, 100, 500], 'av')} AS f_av, 'd' || substr(cnae, 1, 2) || {faixa('av', [0, 20], 'A')} AS f_avdiv,
            CASE WHEN sif_n = 0 THEN 'sf0' ELSE 'sf' || least(sif_n, 3) || sif_area END AS f_sif,
            {faixa('sif_paises', [0, 3, 10], 'sx')} AS f_sifexp,
            CASE WHEN ee_mw <= 0 THEN 'ee0' ELSE {faixa('ee_mw', [1, 5, 30, 100, 500], 'ee')} || substr(ee_regime, 1, 3) END AS f_ee,
            CASE WHEN cap12 IS NULL THEN 'c12s' WHEN cap12 <= 0 OR cap <= 0 THEN 'c12z'
                 WHEN cap < cap12 * 0.99 THEN 'c12-' WHEN cap <= cap12 * 1.01 THEN 'c12=' WHEN cap <= cap12 * 1.5 THEN 'c12+'
                 WHEN cap <= cap12 * 4 THEN 'c12++' ELSE 'c12+++' END AS f_cap12,
            CASE WHEN cap24 IS NULL THEN 'c24s' WHEN cap24 <= 0 OR cap <= 0 THEN 'c24z'
                 WHEN cap < cap24 * 0.99 THEN 'c24-' WHEN cap <= cap24 * 1.01 THEN 'c24=' WHEN cap <= cap24 * 1.5 THEN 'c24+'
                 WHEN cap <= cap24 * 4 THEN 'c24++' ELSE 'c24+++' END AS f_cap24,
            'ph' || COALESCE(porte24, 's') || '>' || porte AS f_portehist,
            {faixa('pgfn', [0, 10000, 100000, 1000000, 10000000], 'pg')} AS f_pgfn, {faixa('ibama', [0, 2], 'ib')} AS f_ibama,
            'li' || li_size AS f_li, 'li' || li_size || substr(li_via, 1, 3) AS f_livia, 'd' || substr(cnae, 1, 2) || 'li' || li_size AS f_lidiv,
            'li' || li_size || reg AS f_lireg,
            -- recortes das gêmeas
            substr(cnae, 1, 5) || reg || {cap50} || {ageg} || {filg} AS k1, substr(cnae, 1, 5) || reg || {cap50} AS k2,
            substr(cnae, 1, 3) || reg || {cap50} AS k3, substr(cnae, 1, 2) || reg || {cap50} AS k4,
            -- desvio
            'r' || reg || porte AS v_reg, 'd' || substr(cnae, 1, 2) AS v_div,
            'vl' || li_size AS v_li, 'vs' || CASE WHEN av > 0 OR sif_n > 0 OR ee_mw > 0 THEN 1 ELSE 0 END AS v_reg2,
            CAST(b AS BIGINT) % {FOLDS} AS fold, substr(cnae, 1, 4) IN ({",".join(f"'{h}'" for h in HOLDING)}) AS holding
        FROM raw""")
    print(f"  sinais prontos ({time.time() - t0:.0f}s)", flush=True)

    # verdades: BNDES (faixa da época trazida para o ano-alvo) e CVM (exata)
    import pandas as pd
    labs = []
    rxc = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{q(rx)}')").fetchall()}
    cbsel = "x.rx_cb_receita, x.rx_cb_ano" if "rx_cb_receita" in rxc else "NULL::DOUBLE AS rx_cb_receita, NULL::INTEGER AS rx_cb_ano"
    cbwhere = "OR x.rx_cb_receita IS NOT NULL" if "rx_cb_receita" in rxc else ""
    for _, row in con.execute(f"""SELECT x.cnpj_basico, x.rx_bndes_porte, x.rx_bndes_ano, x.rx_bndes16_porte, x.rx_bndes16_ano,
                x.rx_cvm_receita, x.rx_cvm_ano, {cbsel} FROM read_parquet('{q(rx)}') x
            WHERE x.rx_bndes_porte IS NOT NULL OR x.rx_bndes16_porte IS NOT NULL OR x.rx_cvm_receita IS NOT NULL {cbwhere}""").fetchdf().iterrows():
        bb = row["cnpj_basico"]
        cvm = row["rx_cvm_receita"]
        if pd.isna(cvm) and not pd.isna(row.get("rx_cb_receita")) and row.get("rx_cb_receita") > 0:
            cvm, row["rx_cvm_ano"] = row["rx_cb_receita"], row["rx_cb_ano"]      # DRE publicada: verdade exata como a CVM
        if not pd.isna(cvm) and cvm > 0:
            ano_c = row["rx_cvm_ano"]
            g, sd = receita.fator_tempo(int(ano_c) if not pd.isna(ano_c) and ano_c else alvo, alvo)
            v = math.log10(cvm) + g
            labs.append((bb, v, v, 1, max(sd, 0.03)))
            continue
        vistos = set()
        for pre in ("rx_bndes", "rx_bndes16"):
            p, a = row[pre + "_porte"], row[pre + "_ano"]
            if pd.isna(p) or pd.isna(a) or (p, int(a)) in vistos:
                continue
            vistos.add((p, int(a)))
            fb = receita.faixa_bndes(p, int(a))
            if not fb:
                continue
            g, sd = receita.fator_tempo(int(a) - 1, alvo)
            lo = math.log10(fb[0]) + g if fb[0] else -30.0
            hi = math.log10(fb[1]) + g if fb[1] else 30.0
            labs.append((bb, lo, hi, 0, max(sd, 0.02)))
    con.register("labs_df", pd.DataFrame(labs, columns=["b", "lo", "hi", "exato", "sdx"]))
    con.execute("CREATE TABLE lab AS SELECT l.* FROM labs_df l JOIN feat f ON f.b = l.b WHERE NOT f.holding")
    n = con.execute("SELECT COUNT(*), COUNT(DISTINCT b), SUM(exato) FROM lab").fetchone()
    print(f"  verdades: {n[0]:,} ({n[1]:,} empresas; {n[2]:,} exatas da CVM)", flush=True)


FCOLS = ["f_div", "f_grp", "f_cls", "f_sub", "f_uf", "f_reg", "f_cap", "f_capreg", "f_age", "f_agereg", "f_fil", "f_filreg",
         "f_nuf", "f_nmun", "f_nat", "f_soc", "f_pj", "f_s60", "f_grupo", "f_fundo", "f_fam", "f_unico", "f_sec", "f_mail",
         "f_tel", "f_compl", "f_logr", "f_nend", "f_mun", "f_divreg", "f_divcap", "f_divfil", "f_divage", "f_ufreg", "f_compldiv",
         "f_av", "f_avdiv", "f_sif", "f_sifexp", "f_ee", "f_cap12", "f_cap24", "f_portehist", "f_pgfn", "f_ibama",
         "f_li", "f_livia", "f_lidiv", "f_lireg"]
VCOLS = ["v_reg", "v_div", "v_li", "v_reg2"]          # o desvio também muda com o que se sabe da empresa


def codificar(df, vocab: dict[str, int], cols) -> np.ndarray:
    """Cada sinal vira o número do peso; sinal que o treino não viu vira 0 (peso zero)."""
    out = np.zeros((len(df), len(cols)), np.int32)
    for j, c in enumerate(cols):
        out[:, j] = df[c].map(vocab).fillna(0).astype(np.int32).to_numpy()
    return out


# ------------------------------------------------------------------ o modelo
def _phi(z):
    return receita._phi(z)


def _dens(z):
    return np.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


def treinar(X, Xv, lo, hi, ex, sdx, w, nf, nv, iters=400, lr=0.05, log=False):
    """Modelo aditivo com faixas (verossimilhança de faixa censurada, normal em log10). Adam, lote inteiro."""
    N = len(lo)
    mid = np.where(ex == 1, lo, np.where(hi > 20, lo + 0.5, np.where(lo < -20, hi - 1.0, (lo + hi) / 2)))
    b0, s0 = float(np.average(mid, weights=w)), math.log(0.45)
    W, V = np.zeros(nf), np.zeros(nv)
    th = np.zeros(nf + nv + 2)
    th[-2], th[-1] = b0, s0
    m1, m2 = np.zeros_like(th), np.zeros_like(th)
    wn = w / w.sum()
    for it in range(1, iters + 1):
        W, V = th[:nf], th[nf:nf + nv]
        W[0] = 0.0
        V[0] = 0.0
        mu = th[-2] + W[X].sum(1)
        ls = th[-1] + V[Xv].sum(1)
        sig = np.exp(ls)
        se = np.sqrt(sig * sig + sdx * sdx)
        za = np.clip((lo - mu) / se, -30, 30)
        zb = np.clip((hi - mu) / se, -30, 30)
        pa, pb = _phi(za), _phi(zb)
        Pr = np.maximum(pb - pa, 1e-12)
        da, db = _dens(za), _dens(zb)
        g_mu = np.where(ex == 1, -za / se, (db - da) / (se * Pr))
        g_se = np.where(ex == 1, (1 - za * za) / se, (db * zb - da * za) / (se * Pr))
        nll = np.where(ex == 1, 0.5 * za * za + np.log(se) + 0.9189, -np.log(Pr))
        g_ls = g_se * sig * sig / se
        gmu_w, gls_w = g_mu * wn, g_ls * wn
        gW = np.bincount(X.ravel(), weights=np.repeat(gmu_w, X.shape[1]), minlength=nf) + 2 * LAMBDA / N * W
        gV = np.bincount(Xv.ravel(), weights=np.repeat(gls_w, Xv.shape[1]), minlength=nv) + 8 * LAMBDA / N * V
        g = np.concatenate([gW, gV, [gmu_w.sum(), gls_w.sum()]])
        m1 = 0.9 * m1 + 0.1 * g
        m2 = 0.999 * m2 + 0.001 * g * g
        a = lr * (0.3 + 0.7 * (1 - it / iters))
        th -= a * (m1 / (1 - 0.9 ** it)) / (np.sqrt(m2 / (1 - 0.999 ** it)) + 1e-8)
        if log and (it % 100 == 0 or it == 1):
            print(f"    iteração {it}: perda {float((nll * wn).sum()):.4f}", flush=True)
    return th


def prever(th, X, Xv, nf, nv):
    W, V = th[:nf].copy(), th[nf:nf + nv].copy()
    W[0] = V[0] = 0.0
    return th[-2] + W[X].sum(1), np.exp(th[-1] + V[Xv].sum(1))


def nll_faixa(mu, sd, lo, hi, ex, sdx):
    se = np.sqrt(sd * sd + sdx * sdx)
    za, zb = np.clip((lo - mu) / se, -30, 30), np.clip((hi - mu) / se, -30, 30)
    return np.where(ex == 1, 0.5 * za * za + np.log(se) + 0.9189, -np.log(np.maximum(_phi(zb) - _phi(za), 1e-12)))


# ------------------------------------------------------------------ empresas gêmeas
def hist_faixa(lo, hi) -> np.ndarray:
    """Massa de cada verdade nos degraus HBINS (uniforme em log dentro da faixa)."""
    lo = np.where(lo < -20, hi - 1.5, lo)
    hi = np.where(hi > 20, lo + 1.0, hi)
    lo, hi = np.clip(lo, HBINS[0], HBINS[-1] - 0.01), np.clip(hi, HBINS[0] + 0.01, HBINS[-1])
    hi = np.maximum(hi, lo + 0.05)
    a, b = HBINS[:-1][None, :], HBINS[1:][None, :]
    sobre = np.clip(np.minimum(b, hi[:, None]) - np.maximum(a, lo[:, None]), 0, None)
    return sobre / (hi - lo)[:, None]


def quantis_hist(h: np.ndarray, qs=(0.1, 0.5, 0.9)) -> np.ndarray:
    c = np.cumsum(h, axis=1)
    c = c / np.maximum(c[:, -1:], 1e-12)
    out = np.empty((h.shape[0], len(qs)))
    for j, qq in enumerate(qs):
        k = np.clip((c < qq).sum(1), 0, h.shape[1] - 1)
        c0 = np.where(k > 0, np.take_along_axis(c, np.maximum(k - 1, 0)[:, None], 1)[:, 0], 0.0)
        c1 = np.take_along_axis(c, k[:, None], 1)[:, 0]
        out[:, j] = HBINS[k] + np.clip((qq - c0) / np.maximum(c1 - c0, 1e-12), 0, 1) * 0.25
    return out


# ------------------------------------------------------------------ principal
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="")
    ap.add_argument("--receita", default="")
    ap.add_argument("--estab", default="", help="pasta com Estabelecimentos0..9.zip (para os sinais de endereço)")
    ap.add_argument("--iter", type=int, default=150)            # converge por volta da iteração 100
    ap.add_argument("--saida", default="", help="padrão: reescreve o próprio arquivo de receita")
    ap.add_argument("--setores", default="", help="arquivo rfb_setores (ANVISA, SIF, ANEEL); padrão: ao lado da base")
    ap.add_argument("--risco", default="", help="arquivo rfb_risco (PGFN, IBAMA); padrão: ao lado da base")
    a = ap.parse_args()
    import duckdb
    import pandas as pd
    from app import config, screening
    base = Path(a.base) if a.base else config.screening_base_path()
    rx = Path(a.receita) if a.receita else screening.receita_extra_path(base)
    sx = screening.socios_extra_path(base)
    if not rx or not Path(rx).is_file():
        raise SystemExit("arquivo de receita não encontrado (rode scripts/rfb_receita_extra.py)")
    alvo = receita.ano_alvo()
    trab = Path(tempfile.gettempdir()) / "treinar_receita"
    trab.mkdir(exist_ok=True)
    tmpdb = trab / f"t_{os.getpid()}.duckdb"
    con = duckdb.connect(str(tmpdb))
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='7GB'")
    con.execute(f"PRAGMA temp_directory='{q(trab / 'duck_tmp')}'")
    t0 = time.time()
    try:
        estab = Path(a.estab) if a.estab else Path(tempfile.gettempdir()) / "rfb_extra_fontes" / "zips"
        tem_end = bool(enderecos(estab, trab, con)) if estab.is_dir() else False
        print(f"Base {base.name} · ano-alvo {alvo} · endereço: {'sim' if tem_end else 'não'}", flush=True)
        st = Path(a.setores) if a.setores else screening.setores_extra_path(base)
        rk = Path(a.risco) if a.risco else screening.risco_extra_path(base)
        print(f"  setores: {st.name if st and st.is_file() else 'não'} · riscos: {rk.name if rk and rk.is_file() else 'não'}", flush=True)
        montar_tabelas(con, base, Path(rx), sx if sx and Path(sx).is_file() else None, tem_end, alvo,
                       st if st and st.is_file() else None, rk if rk and rk.is_file() else None)

        L = con.execute(f"SELECT l.lo, l.hi, l.exato, l.sdx, f.* FROM lab l JOIN feat f ON f.b = l.b").fetchdf()
        # vocabulário: só sinais que aparecem nas verdades (o resto pesa zero)
        vocab, vv = {}, {}
        for c in FCOLS:
            for v, n in L[c].value_counts().items():
                if n >= 3:
                    vocab.setdefault(v, len(vocab) + 1)
        for c in VCOLS:
            for v, n in L[c].value_counts().items():
                if n >= 30:
                    vv.setdefault(v, len(vv) + 1)
        nf, nv = len(vocab) + 1, len(vv) + 1
        X, Xv = codificar(L, vocab, FCOLS), codificar(L, vv, VCOLS)
        lo, hi, ex, sdx = (L[c].to_numpy(float) for c in ("lo", "hi", "exato", "sdx"))
        fold = L["fold"].to_numpy(int)
        # peso de cada verdade: participação do recorte (divisão × regime e porte) na base / na amostra do BNDES
        pop = con.execute("SELECT f_divreg || f_reg AS k, COUNT(*) AS n FROM feat GROUP BY 1").fetchdf().set_index("k")["n"]
        k = (L["f_divreg"] + L["f_reg"])
        amo = k.value_counts()
        w = (k.map(pop).fillna(1).to_numpy(float) / pop.sum()) / (k.map(amo).to_numpy(float) / len(k))
        w = np.clip(w / np.median(w), 0.2, 5.0)
        print(f"  {nf:,} sinais, {len(lo):,} verdades ({time.time() - t0:.0f}s)", flush=True)

        thetas, oof_mu, oof_sd = [], np.zeros(len(lo)), np.zeros(len(lo))
        for f in range(FOLDS):
            tr = fold != f
            th = treinar(X[tr], Xv[tr], lo[tr], hi[tr], ex[tr], sdx[tr], w[tr], nf, nv, iters=a.iter, log=(f == 0))
            thetas.append(th)
            m_, s_ = prever(th, X[~tr], Xv[~tr], nf, nv)
            oof_mu[~tr], oof_sd[~tr] = m_, s_
            print(f"  parte {f + 1}/{FOLDS} ({time.time() - t0:.0f}s)", flush=True)
        nll = nll_faixa(oof_mu, oof_sd, lo, hi, ex, sdx)
        mid = np.where(hi > 20, lo + 0.5, np.where(lo < -20, hi - 1, (lo + hi) / 2))
        base_nll = nll_faixa(np.full(len(lo), np.average(mid, weights=w)), np.full(len(lo), 1.0), lo, hi, ex, sdx)
        dentro = np.where(ex == 1, np.abs(lo - oof_mu) <= 1.2816 * np.sqrt(oof_sd ** 2 + sdx ** 2), (oof_mu >= lo) & (oof_mu <= hi))
        rel = {"verdades": int(len(lo)), "perda_fora_da_amostra": round(float(nll.mean()), 4),
               "perda_sem_modelo": round(float(base_nll.mean()), 4),
               "centro_dentro_da_faixa_do_bndes_%": round(float(dentro[ex == 0].mean() * 100), 1),
               "cvm_dentro_da_faixa_de_80%_%": round(float(dentro[ex == 1].mean() * 100), 1) if (ex == 1).any() else None,
               "desvio_mediano": round(float(np.median(oof_sd)), 3)}
        print("  acerto: " + json.dumps(rel, ensure_ascii=False), flush=True)

        # gêmeas: histograma das verdades por recorte (sem a parte da própria empresa)
        H = hist_faixa(lo, hi)
        lab_b = L["b"].to_numpy()
        gem = {}
        for nivel, kc in enumerate(("k1", "k2", "k3", "k4"), 1):
            keys = L[kc].to_numpy()
            uk, inv = np.unique(keys, return_inverse=True)
            tot = np.zeros((len(uk), H.shape[1]))
            np.add.at(tot, inv, H)
            cnt = np.bincount(inv, minlength=len(uk)).astype(float)
            pf = np.zeros((len(uk), FOLDS, H.shape[1]))
            np.add.at(pf, (inv, fold), H)
            cf = np.zeros((len(uk), FOLDS))
            np.add.at(cf, (inv, fold), 1)
            gem[kc] = (uk, tot, cnt, pf, cf)
        # uma verdade por empresa no rótulo "tem verdade" (para a parte da validação cruzada)
        fold_lab = dict(zip(lab_b, fold))

        # prever todas as empresas, em lotes
        out_parts = []
        total = con.execute("SELECT COUNT(*) FROM feat").fetchone()[0]
        cur = con.execute("SELECT * FROM feat")
        lab_set = set(lab_b.tolist())
        mu_oof_map = {}
        for bb, m_, s_ in zip(lab_b, oof_mu, oof_sd):
            mu_oof_map.setdefault(bb, (m_, s_))
        feito = 0
        while True:
            df = cur.fetch_df_chunk(20)
            if df is None or not len(df):
                break
            Xa, Xva = codificar(df, vocab, FCOLS), codificar(df, vv, VCOLS)
            mus, sds = np.zeros(len(df)), np.zeros(len(df))
            for th in thetas:
                m_, s_ = prever(th, Xa, Xva, nf, nv)
                mus += m_ / FOLDS
                sds += s_ / FOLDS
            bs = df["b"].to_numpy()
            tem = np.array([x in lab_set for x in bs])
            if tem.any():
                for i in np.nonzero(tem)[0]:
                    mus[i], sds[i] = mu_oof_map[bs[i]]
            fl = np.array([fold_lab.get(x, -1) for x in bs])
            gn, gniv, gq = np.zeros(len(df), int), np.zeros(len(df), int), np.full((len(df), 3), np.nan)
            falta = np.ones(len(df), bool)
            for nivel, kc in enumerate(("k1", "k2", "k3", "k4"), 1):
                uk, tot, cnt, pf, cf = gem[kc]
                pos = np.searchsorted(uk, df[kc].to_numpy())
                pos = np.clip(pos, 0, len(uk) - 1)
                achou = uk[pos] == df[kc].to_numpy()
                h = np.where(achou[:, None], tot[pos], 0.0)
                n = np.where(achou, cnt[pos], 0.0)
                tf = (fl >= 0) & achou
                if tf.any():
                    h[tf] -= pf[pos[tf], fl[tf]]
                    n[tf] -= cf[pos[tf], fl[tf]]
                usar = falta & (n >= MIN_GEMEAS)
                if usar.any():
                    gq[usar] = quantis_hist(h[usar])
                    gn[usar], gniv[usar] = n[usar].astype(int), nivel
                    falta &= ~usar
            out_parts.append(pd.DataFrame({"cnpj_basico": bs, "rx_mu": mus.astype(np.float32), "rx_sd": sds.astype(np.float32),
                                           "rx_g_n": gn.astype(np.int32), "rx_g_nivel": gniv.astype(np.int8),
                                           "rx_g_p10": gq[:, 0].astype(np.float32), "rx_g_p50": gq[:, 1].astype(np.float32),
                                           "rx_g_p90": gq[:, 2].astype(np.float32)}))
            feito += len(df)
            if feito % 1_000_000 < len(df):
                print(f"  previstas {feito:,}/{total:,} ({time.time() - t0:.0f}s)", flush=True)
        pred = pd.concat(out_parts, ignore_index=True)
        con.register("pred_df", pred)
        saida = Path(a.saida) if a.saida else Path(rx)
        cols_rx = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{q(rx)}')").fetchall()]
        velhas = [c for c in cols_rx if c in ("rx_mu", "rx_sd", "rx_g_n", "rx_g_nivel", "rx_g_p10", "rx_g_p50", "rx_g_p90")]
        exc = f" EXCLUDE ({', '.join(velhas)})" if velhas else ""
        tmp_out = trab / "rfb_receita_novo.parquet"
        con.execute(f"""COPY (SELECT x.*{exc}, p.* EXCLUDE (cnpj_basico) FROM read_parquet('{q(rx)}') x
            LEFT JOIN pred_df p ON p.cnpj_basico = x.cnpj_basico) TO '{q(tmp_out)}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        con.close()
        con = None
        shutil.copyfile(tmp_out, str(saida) + ".tmp")
        os.replace(str(saida) + ".tmp", saida)
        tmp_out.unlink(missing_ok=True)
        rel["gemeas_com_25_ou_mais_%"] = round(float((pred["rx_g_n"] > 0).mean() * 100), 1)
        rel["segundos"] = round(time.time() - t0)
        (trab / "ultimo_treino.json").write_text(json.dumps(rel, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"ok: {saida} ({saida.stat().st_size / 1e6:.0f} MB) · " + json.dumps(rel, ensure_ascii=False), flush=True)
    finally:
        if con is not None:
            con.close()
        for x in trab.glob(tmpdb.name + "*"):
            x.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
