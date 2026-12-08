"""Gera o arquivo complementar de receita da Prospecção: rfb_receita_AAAAMM.parquet, ao lado da base da Receita.

Por empresa (raiz de 8 dígitos do CNPJ, matrizes Ltda e S.A. ativas):
- rx_pct, rx_peer_n, rx_escopo: posição (0 a 1) entre as empresas do mesmo CNAE, UF e regime (Simples ou não) por
  um sinal de tamanho da Receita: ln(1 + capital social) + 2·ln(unidades) + ln(1 + idade). Foi o sinal que melhor
  separou os portes do BNDES (AUC 0,75 entre média e pequena, 0,85 entre grande e média). Com menos de 30 empresas
  na UF, compara com o Brasil inteiro (rx_escopo = "br").
- rx_bndes_porte/_ano: o último contrato com o BNDES; rx_bndes16_porte/_ano: o último de 2010 a 2016, quando a
  régua de porte era mais fina (média = R$ 16 a 90 mi). As operações automáticas trazem o CNPJ mascarado
  (**.*02.067/0001-**): casamos pelos 5 dígitos visíveis da raiz + o número do estabelecimento + o nome do cliente,
  e só quando a combinação aponta para uma única empresa.
- rx_cvm_receita/_ano: receita (conta 3.01 da DRE, consolidada quando houver) do último ano entregue à CVM.
- rx_cap_12m, rx_cap_24m, rx_porte_12m, rx_porte_24m: capital social e porte da mesma empresa 12 e 24 meses antes
  (arquivos Empresas da Receita daqueles meses, cerca de 900 MB cada; ficam em %TEMP%/rfb_hist/AAAA-MM). Aumento de
  capital e passagem de porte (EPP para Demais) são sinais de crescimento para o modelo de faturamento.
- rx_simp_opc, rx_simp_exc, rx_mei_exc: mês (AAAAMM) de entrada e de saída do Simples e de saída do MEI, do arquivo
  Simples.zip da Receita (a base só guarda o "sim/não"). Quem saiu do Simples com porte Demais estourou o teto da época.

Uso: python scripts/rfb_receita_extra.py [--base rfb_base_AAAAMM.parquet] [--bndes pasta] [--cvm pasta] [--simples Simples.zip]
     python scripts/rfb_receita_extra.py --so-cb   (só a coleta nova da Central de Balanços, sem baixar nada)
       [--saida arquivo]
Depois, rode scripts/treinar_receita.py (modelo treinado e empresas gêmeas: acrescenta rx_mu, rx_sd e rx_g_*).
Sem --bndes/--cvm, baixa as fontes (BNDES: cerca de 1,2 GB; CVM: cerca de 26 MB) para uma pasta temporária.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import io
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

BNDES = {
    "naoauto.csv": "https://dadosabertos.bndes.gov.br/dataset/10e21ad1-568e-45e5-a8af-43f2c05ef1a2/resource/6f56b78c-510f-44b6-8274-78a5b7e931f4/download/operacoes-financiamento-operacoes-nao-automaticas.csv",
    "auto.csv": "https://dadosabertos.bndes.gov.br/dataset/10e21ad1-568e-45e5-a8af-43f2c05ef1a2/resource/612faa0b-b6be-4b2c-9317-da5dc2c0b901/download/operacoes-financiamento-operacoes-indiretas-automaticas.csv",
}
CVM = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_{ano}.zip"
UA = {"User-Agent": "MergeDesk/1.0 (+https://mergedesk.com.br)"}
NAT_LTDA_SA = ("2062", "2240", "2054", "2046", "2038")
MIN_PEERS = 30
NORM = "regexp_replace(strip_accents(upper(COALESCE({c}, ''))), '[^A-Z0-9]', '', 'g')"


def baixar(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 1000:
        return
    tmp = Path(str(dest) + ".part")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    os.replace(tmp, dest)
    print(f"  {dest.name}: {dest.stat().st_size / 1e6:.0f} MB", flush=True)


def receitas_cvm(pasta: Path) -> dict[str, tuple[float, int]]:
    """raiz do CNPJ -> (receita em R$, ano) do último ano entregue (DFP), consolidada quando houver."""
    out: dict[str, tuple[float, int, str]] = {}
    ano_atual = _dt.date.today().year
    for ano in (ano_atual - 1, ano_atual - 2):
        z = pasta / f"dfp_{ano}.zip"
        try:
            baixar(CVM.format(ano=ano), z)
            zf = zipfile.ZipFile(z)
        except Exception as e:  # noqa: BLE001
            print(f"  CVM {ano}: {e}", flush=True)
            continue
        for nome in zf.namelist():
            if "DRE" not in nome:
                continue
            tipo = "con" if "_con_" in nome else "ind"
            with zf.open(nome) as f:
                for r in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";"):
                    if r.get("CD_CONTA") != "3.01" or not str(r.get("ORDEM_EXERC", "")).startswith("Ú"):
                        continue
                    try:
                        v = float(r["VL_CONTA"]) * (1000 if r.get("ESCALA_MOEDA") == "MIL" else 1)
                    except (TypeError, ValueError):
                        continue
                    b = re.sub(r"\D", "", r.get("CNPJ_CIA", ""))[:8]
                    a = int(str(r.get("DT_FIM_EXERC", ""))[:4] or ano)
                    atual = out.get(b)
                    if v > 0 and (atual is None or a > atual[1] or (a == atual[1] and tipo == "con" and atual[2] != "con")):
                        out[b] = (v, a, tipo)
    return {b: (v, a) for b, (v, a, _t) in out.items()}


def simples_csv(zip_path: Path, pasta: Path) -> Path | None:
    """Extrai o CSV do Simples.zip da Receita (um membro só, sem extensão)."""
    if not zip_path or not Path(zip_path).is_file():
        return None
    pasta.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        nome = zf.namelist()[0]
        dest = pasta / "simples.csv"
        if not dest.exists() or dest.stat().st_size != zf.getinfo(nome).file_size:
            with zf.open(nome) as f, open(dest, "wb") as out:
                shutil.copyfileobj(f, out, 1 << 20)
    return dest


def historico(con, pasta_mes: Path, trab: Path, nome: str) -> bool:
    """Capital social e porte de um mês anterior (Empresas0..9.zip da Receita) → tabela `nome` (b, cap, porte)."""
    zips = sorted(pasta_mes.glob("Empresas*.zip")) if pasta_mes.is_dir() else []
    if len(zips) < 10:
        return False
    csvs = []
    for z in zips:
        with zipfile.ZipFile(z) as zf:
            membro = zf.namelist()[0]
            dest = trab / f"{nome}_{z.stem}.csv"
            with zf.open(membro) as f, open(dest, "wb") as out:
                shutil.copyfileobj(f, out, 1 << 20)
            csvs.append(dest)
    lista = "[" + ", ".join("'" + str(c).replace("\\", "/").replace("'", "''") + "'" for c in csvs) + "]"
    con.execute(f"""CREATE TABLE {nome} AS SELECT column0 AS b, any_value(TRY_CAST(replace(column4, ',', '.') AS DOUBLE)) AS cap,
            any_value(column5) AS porte
        FROM read_csv({lista}, delim=';', quote='"', header=false, all_varchar=true, encoding='cp1252', ignore_errors=true)
        WHERE column0 IN (SELECT b FROM pos) GROUP BY column0""")
    for c in csvs:
        c.unlink(missing_ok=True)
    return True


def montar(base: Path, bndes_dir: Path, cvm_dir: Path, saida: Path, simples: Path | None = None, hist: Path | None = None) -> dict:
    import duckdb
    tmpdb = Path(tempfile.gettempdir()) / f"rfb_receita_{os.getpid()}.duckdb"
    tmpdb.unlink(missing_ok=True)
    con = duckdb.connect(str(tmpdb))
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='7GB'")
    con.execute("PRAGMA preserve_insertion_order=false")
    t0 = time.time()
    try:
        b = str(base).replace("'", "''")
        nat = ",".join(f"'{c}'" for c in NAT_LTDA_SA)
        ref = re.search(r"(\d{4})(\d{2})", base.stem)
        ref_d = (_dt.date(int(ref.group(1)), int(ref.group(2)), 1) if ref else _dt.date.today()).isoformat()
        con.execute(f"""CREATE TABLE emp AS
            SELECT substr(cnpj, 1, 8) AS b, cnae_prin AS cnae, uf,
                   CASE WHEN COALESCE(simples, 0) = 1 OR COALESCE(mei, 0) = 1 THEN 1 ELSE 0 END AS regime,
                   ln(1 + greatest(COALESCE(capital_social, 0), 0)) + 2 * ln(greatest(COALESCE(n_filiais, 1), 1))
                     + ln(1 + greatest(date_diff('year', data_inicio, DATE '{ref_d}'), 0)) AS s
            FROM read_parquet('{b}') WHERE matriz = 1 AND situacao = '02' AND nat_jur_cod IN ({nat})""")
        con.execute("""CREATE TABLE pos AS SELECT b,
              COUNT(*) OVER wu AS n_uf, percent_rank() OVER (wu ORDER BY s) AS p_uf,
              COUNT(*) OVER wb AS n_br, percent_rank() OVER (wb ORDER BY s) AS p_br
            FROM emp WINDOW wu AS (PARTITION BY cnae, uf, regime), wb AS (PARTITION BY cnae, regime)""")
        print(f"  posição no setor: {con.execute('SELECT COUNT(*) FROM pos').fetchone()[0]:,} empresas ({time.time() - t0:.0f}s)", flush=True)

        rd = "read_csv('{f}', delim=';', quote='\"', header=true, all_varchar=true, encoding='cp1252', ignore_errors=true)"
        na, au = (str(bndes_dir / n).replace("\\", "/") for n in ("naoauto.csv", "auto.csv"))
        con.execute(f"""CREATE TABLE bn AS
            SELECT substr(regexp_replace(cnpj, '\\D', '', 'g'), 1, 8) AS b, TRY_CAST(data_da_contratacao AS DATE) AS d,
                   upper(porte_do_cliente) AS p
            FROM {rd.format(f=na)} WHERE length(regexp_replace(cnpj, '\\D', '', 'g')) = 14 AND natureza_do_cliente ILIKE 'PRIVADA%'""")
        con.execute(f"""CREATE TABLE ba AS
            SELECT regexp_replace(cpf_cnpj, '\\D', '', 'g') AS k9, {NORM.format(c='cliente')} AS nome,
                   TRY_CAST(data_da_contratacao AS DATE) AS d, upper(porte_do_cliente) AS p
            FROM {rd.format(f=au)} WHERE natureza_do_cliente = 'PRIVADA' AND length(regexp_replace(cpf_cnpj, '\\D', '', 'g')) = 9""")
        con.execute(f"""CREATE TABLE chave AS
            SELECT substr(cnpj, 4, 5) || substr(cnpj, 9, 4) AS k9, {NORM.format(c='razao_social')} AS nome,
                   any_value(substr(cnpj, 1, 8)) AS b, COUNT(DISTINCT substr(cnpj, 1, 8)) AS n
            FROM read_parquet('{b}') WHERE (substr(cnpj, 4, 5) || substr(cnpj, 9, 4)) IN (SELECT DISTINCT k9 FROM ba) GROUP BY 1, 2""")
        con.execute("INSERT INTO bn SELECT c.b, ba.d, ba.p FROM ba JOIN chave c ON c.k9 = ba.k9 AND c.nome = ba.nome WHERE c.n = 1")
        con.execute("""CREATE TABLE bx AS SELECT b,
              arg_max(p, d) AS p, year(max(d)) AS a,
              arg_max(p, d) FILTER (WHERE d BETWEEN DATE '2010-01-01' AND DATE '2016-12-31') AS p16,
              year(max(d) FILTER (WHERE d BETWEEN DATE '2010-01-01' AND DATE '2016-12-31')) AS a16
            FROM bn WHERE d IS NOT NULL AND p IN ('MICRO', 'PEQUENA', 'MÉDIA', 'GRANDE') GROUP BY b""")
        print(f"  BNDES: {con.execute('SELECT COUNT(*) FROM bx').fetchone()[0]:,} empresas com porte ({time.time() - t0:.0f}s)", flush=True)

        cvm = receitas_cvm(cvm_dir)
        con.execute("CREATE TABLE cvm (b VARCHAR, v DOUBLE, a INTEGER)")
        if cvm:
            con.executemany("INSERT INTO cvm VALUES (?, ?, ?)", [(k, v, a) for k, (v, a) in cvm.items()])
        print(f"  CVM: {len(cvm):,} empresas com receita ({time.time() - t0:.0f}s)", flush=True)

        con.execute("CREATE TABLE sp (b VARCHAR, opc INTEGER, exc INTEGER, mexc INTEGER)")
        if simples:
            f = str(simples).replace("\\", "/")
            mes = "CASE WHEN {c} ~ '^(19|20)[0-9]{{6}}$' AND {c} > '19000000' THEN CAST(substr({c}, 1, 6) AS INTEGER) END"
            con.execute(f"""INSERT INTO sp SELECT column0, {mes.format(c='column2')}, {mes.format(c='column3')}, {mes.format(c='column6')}
                FROM read_csv('{f}', delim=';', quote='"', header=false, all_varchar=true, encoding='cp1252', ignore_errors=true)
                WHERE column0 IN (SELECT b FROM pos)""")
        print(f"  Simples (datas): {con.execute('SELECT COUNT(*) FROM sp').fetchone()[0]:,} empresas ({time.time() - t0:.0f}s)", flush=True)

        cbf = _cb_path()
        if cbf.exists():                              # receita das DREs da Central de Balanços (coletar_central_balancos.py)
            con.execute(f"CREATE TABLE cb AS SELECT * FROM read_parquet('{str(cbf).replace(chr(92), '/')}')")
        else:
            con.execute("CREATE TABLE cb (cnpj_basico VARCHAR, cb_receita DOUBLE, cb_ano INTEGER)")
        print(f"  Central de Balanços: {con.execute('SELECT COUNT(*) FROM cb').fetchone()[0]:,} empresas com receita", flush=True)
        ref_m = re.search(r"(\d{4})(\d{2})", base.stem)
        tem_h = {}
        for k, anos in (("h12", 1), ("h24", 2)):
            mes = f"{int(ref_m.group(1)) - anos}-{ref_m.group(2)}" if ref_m else ""
            ok = bool(hist and mes) and historico(con, Path(hist) / mes, Path(tempfile.gettempdir()), k)
            if not ok:
                con.execute(f"CREATE TABLE {k} (b VARCHAR, cap DOUBLE, porte VARCHAR)")
            tem_h[k] = mes if ok else ""
        print(f"  histórico de capital: {', '.join(v or 'sem' for v in tem_h.values())} ({time.time() - t0:.0f}s)", flush=True)

        tmp_out = str(saida) + ".tmp"
        con.execute(f"""COPY (
            SELECT pos.b AS cnpj_basico,
                   CAST(CASE WHEN pos.n_uf >= {MIN_PEERS} THEN pos.p_uf ELSE pos.p_br END AS FLOAT) AS rx_pct,
                   CAST(CASE WHEN pos.n_uf >= {MIN_PEERS} THEN pos.n_uf ELSE pos.n_br END AS INTEGER) AS rx_peer_n,
                   CASE WHEN pos.n_uf >= {MIN_PEERS} THEN 'uf' ELSE 'br' END AS rx_escopo,
                   bx.p AS rx_bndes_porte, CAST(bx.a AS SMALLINT) AS rx_bndes_ano,
                   bx.p16 AS rx_bndes16_porte, CAST(bx.a16 AS SMALLINT) AS rx_bndes16_ano,
                   cvm.v AS rx_cvm_receita, CAST(cvm.a AS SMALLINT) AS rx_cvm_ano,
                   cb.cb_receita AS rx_cb_receita, CAST(cb.cb_ano AS SMALLINT) AS rx_cb_ano,
                   sp.opc AS rx_simp_opc, sp.exc AS rx_simp_exc, sp.mexc AS rx_mei_exc,
                   h12.cap AS rx_cap_12m, h24.cap AS rx_cap_24m, h12.porte AS rx_porte_12m, h24.porte AS rx_porte_24m
            FROM pos LEFT JOIN bx ON bx.b = pos.b LEFT JOIN cvm ON cvm.b = pos.b LEFT JOIN sp ON sp.b = pos.b
                 LEFT JOIN h12 ON h12.b = pos.b LEFT JOIN h24 ON h24.b = pos.b LEFT JOIN cb ON cb.cnpj_basico = pos.b
        ) TO '{tmp_out.replace(chr(39), chr(39) * 2)}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        os.replace(tmp_out, saida)
        s = str(saida).replace("'", "''")
        r = con.execute(f"""SELECT COUNT(*), COUNT(rx_bndes_porte), COUNT(rx_bndes16_porte), COUNT(rx_cvm_receita), COUNT(rx_simp_exc)
            FROM read_parquet('{s}')""").fetchone()
        info = {"empresas": r[0], "com_bndes": r[1], "com_bndes_2010_16": r[2], "com_cvm": r[3], "saiu_do_simples": r[4],
                "segundos": round(time.time() - t0)}
        print("  " + ", ".join(f"{k}: {v:,}" for k, v in info.items()), flush=True)
        return info
    finally:
        con.close()
        tmpdb.unlink(missing_ok=True)
        for x in tmpdb.parent.glob(tmpdb.name + ".*"):
            x.unlink(missing_ok=True)


def _cb_path() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser" / "dd_src" / "cb" / "cb_receita.parquet"


def atualizar_cb(saida: Path, cbf: Path | None = None) -> int:
    """Troca SÓ as colunas da Central de Balanços (rx_cb_receita, rx_cb_ano) num rfb_receita_AAAAMM.parquet já gerado.
    Não baixa nada: serve para a coleta mensal (coletar_central_balancos.py) sem refazer BNDES, CVM e Simples."""
    import duckdb
    cbf = Path(cbf) if cbf else _cb_path()
    if not cbf.is_file():
        raise SystemExit(f"sem a coleta da Central de Balanços: {cbf}")
    s = str(saida).replace("'", "''")
    c = str(cbf).replace("\\", "/").replace("'", "''")
    tmp = str(saida) + ".tmp"
    con = duckdb.connect()
    try:
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{s}')").fetchall()
                if r[0] not in ("rx_cb_receita", "rx_cb_ano")]
        con.execute(f"""COPY (
            SELECT {", ".join("r." + x for x in cols)}, cb.cb_receita AS rx_cb_receita, CAST(cb.cb_ano AS SMALLINT) AS rx_cb_ano
            FROM read_parquet('{s}') r LEFT JOIN read_parquet('{c}') cb ON cb.cnpj_basico = r.cnpj_basico
        ) TO '{tmp.replace(chr(39), chr(39) * 2)}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        n = con.execute(f"SELECT COUNT(rx_cb_receita) FROM read_parquet('{tmp.replace(chr(39), chr(39) * 2)}')").fetchone()[0]
    finally:
        con.close()
    os.replace(tmp, saida)
    print(f"  Central de Balanços: {n:,} empresas com receita em {Path(saida).name}", flush=True)
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="")
    ap.add_argument("--bndes", default="", help="pasta com auto.csv e naoauto.csv do BNDES")
    ap.add_argument("--cvm", default="", help="pasta para os arquivos da CVM (DFP)")
    ap.add_argument("--simples", default="", help="Simples.zip da Receita, do mesmo mês da base")
    ap.add_argument("--historico", default="", help="pasta com AAAA-MM/Empresas0..9.zip de 12 e 24 meses antes (padrão %%TEMP%%/rfb_hist)")
    ap.add_argument("--saida", default="")
    ap.add_argument("--so-cb", action="store_true", help="só atualiza a receita da Central de Balanços no arquivo existente")
    a = ap.parse_args()
    if a.base:
        base = Path(a.base)
    else:
        from app import config
        base = config.screening_base_path()
    if not base.is_file():
        raise SystemExit(f"base não encontrada: {base}")
    m = re.search(r"(\d{6})", base.stem)
    saida = Path(a.saida) if a.saida else base.parent / f"rfb_receita_{m.group(1) if m else _dt.date.today().strftime('%Y%m')}.parquet"
    if a.so_cb:
        if not saida.is_file():
            raise SystemExit(f"arquivo de receita não encontrado (rode sem --so-cb primeiro): {saida}")
        atualizar_cb(saida)
        return
    trab = Path(tempfile.gettempdir()) / "rfb_receita_fontes"
    bndes_dir = Path(a.bndes) if a.bndes else trab / "bndes"
    cvm_dir = Path(a.cvm) if a.cvm else trab / "cvm"
    bndes_dir.mkdir(parents=True, exist_ok=True)
    cvm_dir.mkdir(parents=True, exist_ok=True)
    print(f"Base: {base.name} · saída: {saida}", flush=True)
    if not a.bndes:
        print("Baixando as operações do BNDES (cerca de 1,2 GB)…", flush=True)
        for nome, url in BNDES.items():
            baixar(url, bndes_dir / nome)
    sz = Path(a.simples) if a.simples else Path(tempfile.gettempdir()) / "rfb_extra_fontes" / "zips" / "Simples.zip"
    if not sz.is_file() and m:
        try:                                         # baixa o Simples.zip do mesmo mês da base (cerca de 300 MB)
            from scripts import rfb_ingest
            sz.parent.mkdir(parents=True, exist_ok=True)
            rfb_ingest.download(rfb_ingest.resolve_source(f"{m.group(1)[:4]}-{m.group(1)[4:]}") + "Simples.zip", sz)
        except BaseException as e:  # noqa: BLE001 — sem o arquivo, só as datas ficam de fora
            print(f"  Simples.zip: {e}", flush=True)
    csv_s = simples_csv(sz, trab) if sz.is_file() else None
    if not csv_s:
        print("  (sem Simples.zip: as datas de saída do Simples ficam de fora)", flush=True)
    hist = Path(a.historico) if a.historico else Path(tempfile.gettempdir()) / "rfb_hist"
    if m:
        for anos in (1, 2):
            mes = f"{int(m.group(1)[:4]) - anos}-{m.group(1)[4:]}"
            if len(list((hist / mes).glob("Empresas*.zip"))) < 10:
                try:                                 # cerca de 900 MB por mês
                    from scripts import rfb_ingest
                    (hist / mes).mkdir(parents=True, exist_ok=True)
                    fonte = rfb_ingest.resolve_source(mes)
                    for i in range(10):
                        rfb_ingest.download(fonte + f"Empresas{i}.zip", hist / mes / f"Empresas{i}.zip")
                except BaseException as e:  # noqa: BLE001 — sem o histórico, só esses sinais ficam de fora
                    print(f"  histórico {mes}: {e}", flush=True)
    print("Calculando…", flush=True)
    montar(base, bndes_dir, cvm_dir, saida, csv_s, hist)
    print(f"ok: {saida} ({saida.stat().st_size / 1e6:.0f} MB)", flush=True)


if __name__ == "__main__":
    main()
