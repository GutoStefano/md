"""Gera o arquivo complementar de sócios da Prospecção: rfb_socios_AAAAMM.parquet, ao lado da base da Receita.

A base da Prospecção (rfb_base_AAAAMM.parquet) guarda só um resumo dos sócios (nomes, sócio 60+, sócio PJ). Este
script relê os arquivos de Sócios da Receita DO MESMO MÊS da base e calcula, por empresa (raiz de 8 dígitos do CNPJ):

- sucessão: há quantos anos o sócio mais antigo com 60+ está na empresa, se ele entrou na fundação (até 1 ano
  depois da abertura), se é o administrador; sócios da mesma família (mesmo sobrenome; sobrenome muito comum só
  conta com os dois últimos iguais); sócio único;
- controle: CNPJ (raiz) dos sócios que são empresas e dos sócios deles (segundo nível, para achar fundo via
  holding); fundo de PE ou gestora entre eles, pela base da CVM do app (FIPs e gestoras) e pelo nome; o sócio
  empresa que controla mais empresas do mesmo setor (classe CNAE): grupo consolidador.

Saem só sinais e nomes de EMPRESAS (sócios PJ, fundos). Nenhum nome ou documento de pessoa física sai daqui (LGPD).

Uso (no PC que tem a base; a Receita libera os arquivos de cada mês por vários meses):
  python scripts/rfb_socios_extra.py [--base caminho/rfb_base_202607.parquet] [--zips pasta_com_Socios0..9.zip]
Sem --zips, baixa os 10 arquivos de Sócios do mês da base (cerca de 700 MB) para uma pasta temporária.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import gzip
import json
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

RFB_TOKEN = "YggdBLfdninEJX9"            # o mesmo de scripts/rfb_ingest.py
URL = "https://arquivos.receitafederal.gov.br/public.php/dav/files/{t}/{m}/Socios{i}.zip"
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
SOC_COLS = ["cnpj_basico", "id_socio", "nome_socio", "doc_socio", "qual_socio", "dt_entrada",
            "pais", "repr_legal", "nome_repr", "qual_repr", "faixa_etaria"]
NAT_LTDA_SA = ("2062", "2240", "2054", "2046", "2038")
ADMIN = ("49", "05", "16", "10", "65", "54")      # sócio-administrador, administrador, presidente, diretor, titular, fundador
PARTICULAS = ("DE", "DA", "DO", "DAS", "DOS", "E", "D", "DI", "DU", "DEL", "VAN", "VON",
              "JUNIOR", "JR", "FILHO", "FILHA", "NETO", "NETA", "SOBRINHO", "SOBRINHA", "SEGUNDO", "TERCEIRO", "II", "III", "IV")
# sobrenomes muito comuns no Brasil: dois sócios "Silva" não são necessariamente parentes
COMUNS = ("SILVA", "SANTOS", "OLIVEIRA", "SOUZA", "SOUSA", "RODRIGUES", "FERREIRA", "ALVES", "PEREIRA", "LIMA", "GOMES", "COSTA",
          "RIBEIRO", "MARTINS", "CARVALHO", "ALMEIDA", "LOPES", "SOARES", "FERNANDES", "VIEIRA", "BARBOSA", "ROCHA", "DIAS",
          "NASCIMENTO", "ANDRADE", "MOREIRA", "NUNES", "MARQUES", "MACHADO", "MENDES", "FREITAS", "CARDOSO", "RAMOS", "GONCALVES",
          "SANTANA", "TEIXEIRA", "ARAUJO", "MELO", "CASTRO", "PINTO", "CAMPOS", "CORREIA", "CORREA", "MOURA", "CAVALCANTI",
          "BATISTA", "MIRANDA", "REIS", "MONTEIRO", "MOTA", "XAVIER", "JESUS", "CRUZ", "BORGES", "FARIAS", "AZEVEDO")
FUNDO_RX = r"FUNDO DE INVESTIMENTO|\bFIP\b|\bFIAGRO\b|EM PARTICIPACOES MULTIESTRAT"


def _lista(v) -> str:
    return ",".join(f"'{x}'" for x in v)


def baixar(mes: str, pasta: Path) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    for i in range(10):
        dest = pasta / f"Socios{i}.zip"
        if dest.exists() and zipfile.is_zipfile(dest):
            continue
        url = URL.format(t=RFB_TOKEN, m=mes, i=i)
        for tent in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=120) as r, \
                        open(str(dest) + ".part", "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                os.replace(str(dest) + ".part", dest)
                if zipfile.is_zipfile(dest):
                    break
            except Exception as e:  # noqa: BLE001
                print(f"  {dest.name}: tentativa {tent + 1} falhou ({e})", flush=True)
                time.sleep(5)
        else:
            raise SystemExit(f"Não consegui baixar {url}")
        print(f"  {dest.name}: {dest.stat().st_size / 1e6:.0f} MB", flush=True)


def extrair(zips: Path, csv: Path) -> None:
    csv.mkdir(parents=True, exist_ok=True)
    for z in sorted(zips.glob("Socios*.zip")):
        with zipfile.ZipFile(z) as zf:
            for m in zf.namelist():
                alvo = csv / f"{z.stem}_{Path(m).name}"
                if not alvo.exists():
                    with zf.open(m) as src, open(alvo, "wb") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)


def fundos_cvm() -> list[tuple[str, str, str]]:
    """(raiz do CNPJ, nome, tipo) dos FIPs/Fiagros e das gestoras de PE da base da CVM do app, se existir."""
    try:
        from app import investors
        p = investors.BASE
    except Exception:
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        p = local / "MergeDesk" / "data" / "investidores" / "base.json.gz"
        if not p.is_file():                                     # pasta de dados até a 1.9.41
            p = local / "BatisAnalyser" / "data" / "investidores" / "base.json.gz"
    if not Path(p).is_file():
        print("aviso: base da CVM não encontrada; fundos só pelo nome do sócio", flush=True)
        return []
    d = json.loads(gzip.open(p).read())
    out = []
    for cnpj, f in (d.get("fips") or {}).items():
        out.append((re.sub(r"\D", "", cnpj)[:8], f.get("nome") or "", "fundo"))
    for g in d.get("gps") or []:
        out.append((re.sub(r"\D", "", g.get("id") or "")[:8], g.get("nome") or "", "gestora"))
    return [x for x in out if len(x[0]) == 8]


def montar(base: Path, csv: Path, saida: Path, ref: _dt.date) -> dict:
    import duckdb
    tmpdb = Path(tempfile.gettempdir()) / f"rfb_socios_{os.getpid()}.duckdb"
    tmpdb.unlink(missing_ok=True)
    con = duckdb.connect(str(tmpdb))
    con.execute("PRAGMA threads=2")
    con.execute("PRAGMA memory_limit='6GB'")
    con.execute("PRAGMA preserve_insertion_order=false")
    try:
        g = str(csv / "*").replace("\\", "/")
        nomes = ", ".join(f"'{c}'" for c in SOC_COLS)
        rd = (f"read_csv('{g}', header=false, delim=';', quote='\"', escape='\"', encoding='cp1252', all_varchar=true, "
              f"ignore_errors=true, names=[{nomes}])")
        b = str(base).replace("'", "''")
        t0 = time.time()
        # empresas da Prospecção: matrizes Ltda/S.A. (qualquer situação: a base filtra depois)
        con.execute(f"""CREATE TABLE emp AS SELECT substr(cnpj, 1, 8) AS b, any_value(data_inicio) AS inicio, any_value(cnae_prin) AS cnae
                        FROM read_parquet('{b}') WHERE matriz = 1 AND nat_jur_cod IN ({_lista(NAT_LTDA_SA)}) GROUP BY 1""")
        print(f"  empresas: {con.execute('SELECT COUNT(*) FROM emp').fetchone()[0]:,} ({time.time() - t0:.0f}s)", flush=True)
        con.execute(f"""CREATE TABLE soc AS
            SELECT s.cnpj_basico AS b, s.id_socio AS tipo, strip_accents(upper(trim(s.nome_socio))) AS nome,
                   regexp_replace(s.doc_socio, '\\D', '', 'g') AS doc, trim(s.qual_socio) AS q,
                   TRY_STRPTIME(s.dt_entrada, '%Y%m%d')::DATE AS dt, TRY_CAST(s.faixa_etaria AS INT) AS fx
            FROM {rd} s WHERE s.cnpj_basico IN (SELECT b FROM emp)""")
        print(f"  sócios das empresas: {con.execute('SELECT COUNT(*) FROM soc').fetchone()[0]:,} ({time.time() - t0:.0f}s)", flush=True)

        ref_s = ref.isoformat()
        con.execute(f"""CREATE TABLE agg AS
            SELECT soc.b,
                   COUNT(*) AS n_all,
                   COUNT(*) FILTER (WHERE tipo = '2') AS n_pf,
                   MIN(dt) FILTER (WHERE tipo = '2') AS desde,
                   MAX(CASE WHEN tipo = '2' AND fx >= 7 AND q IN ({_lista(ADMIN)}) THEN 1 ELSE 0 END) AS adm60,
                   MAX(CASE WHEN tipo = '2' AND fx >= 7 AND dt IS NOT NULL THEN date_diff('year', dt, DATE '{ref_s}') END) AS s60_anos,
                   MAX(CASE WHEN tipo = '2' AND fx >= 7 AND dt IS NOT NULL AND emp.inicio IS NOT NULL
                            AND dt <= emp.inicio + INTERVAL 365 DAY THEN 1 ELSE 0 END) AS fund60
            FROM soc JOIN emp ON emp.b = soc.b GROUP BY soc.b""")

        # família: mesmo sobrenome (o último, sem partículas); sobrenome comum só conta com os dois últimos iguais
        con.execute(f"""CREATE TABLE nm AS
            SELECT b, list_filter(string_split(regexp_replace(nome, '[^A-Z ]', '', 'g'), ' '),
                                  x -> x <> '' AND x NOT IN ({_lista(PARTICULAS)})) AS w
            FROM soc WHERE tipo = '2'""")
        con.execute(f"""CREATE TABLE fam AS
            WITH x AS (SELECT b, w[-1] AS s1, CASE WHEN len(w) >= 3 THEN w[-2] END AS s2 FROM nm WHERE len(w) >= 2),
                 raro AS (SELECT b, s1, COUNT(*) AS n FROM x WHERE s1 NOT IN ({_lista(COMUNS)}) GROUP BY 1, 2),
                 comum AS (SELECT b, s1, s2, COUNT(*) AS n FROM x WHERE s1 IN ({_lista(COMUNS)}) AND s2 IS NOT NULL
                           AND s2 NOT IN ({_lista(COMUNS)}) GROUP BY 1, 2, 3)
            SELECT b, MAX(n) AS familia FROM (SELECT b, n FROM raro UNION ALL SELECT b, n FROM comum) WHERE n >= 2 GROUP BY b""")

        # sócios que são empresas, e os sócios-empresa deles (segundo nível)
        con.execute("""CREATE TABLE pj AS SELECT DISTINCT b, substr(doc, 1, 8) AS r, nome FROM soc
                       WHERE tipo = '1' AND length(doc) >= 8""")
        con.execute(f"""CREATE TABLE pj2 AS
            SELECT DISTINCT s.cnpj_basico AS r, substr(regexp_replace(s.doc_socio, '\\D', '', 'g'), 1, 8) AS r2,
                   strip_accents(upper(trim(s.nome_socio))) AS nome2
            FROM {rd} s WHERE s.id_socio = '1' AND s.cnpj_basico IN (SELECT DISTINCT r FROM pj)
              AND length(regexp_replace(s.doc_socio, '\\D', '', 'g')) >= 8""")
        print(f"  sócios-empresa: {con.execute('SELECT COUNT(*) FROM pj').fetchone()[0]:,} diretos, "
              f"{con.execute('SELECT COUNT(*) FROM pj2').fetchone()[0]:,} no segundo nível ({time.time() - t0:.0f}s)", flush=True)

        # fundos e gestoras: pela CVM (CNPJ) e pelo nome
        cvm = fundos_cvm()
        con.execute("CREATE TABLE cvm (r VARCHAR, nome VARCHAR, tipo VARCHAR)")
        if cvm:
            con.executemany("INSERT INTO cvm VALUES (?, ?, ?)", cvm)
        con.execute(f"""CREATE TABLE fundo AS
            WITH d AS (SELECT pj.b, COALESCE(c.nome, pj.nome) AS nome, 1 AS nivel FROM pj LEFT JOIN cvm c ON c.r = pj.r
                       WHERE c.r IS NOT NULL OR regexp_matches(pj.nome, '{FUNDO_RX}')),
                 i AS (SELECT pj.b, COALESCE(c.nome, pj2.nome2) AS nome, 2 AS nivel FROM pj JOIN pj2 ON pj2.r = pj.r
                       LEFT JOIN cvm c ON c.r = pj2.r2 WHERE c.r IS NOT NULL OR regexp_matches(pj2.nome2, '{FUNDO_RX}'))
            SELECT b, arg_min(nome, nivel) AS nome, MIN(nivel) AS nivel FROM (SELECT * FROM d UNION ALL SELECT * FROM i) GROUP BY b""")

        # grupo do setor: o sócio-empresa com mais empresas na mesma classe CNAE
        con.execute("""CREATE TABLE rc AS SELECT pj.r, substr(emp.cnae, 1, 5) AS cl, COUNT(DISTINCT pj.b) AS n
                       FROM pj JOIN emp ON emp.b = pj.b GROUP BY 1, 2""")
        con.execute("""CREATE TABLE grp AS SELECT pj.b, MAX(rc.n) AS n, arg_max(pj.nome, rc.n) AS nome
                       FROM pj JOIN emp ON emp.b = pj.b JOIN rc ON rc.r = pj.r AND rc.cl = substr(emp.cnae, 1, 5) GROUP BY pj.b""")

        con.execute("""CREATE TABLE pja AS SELECT b, string_agg(DISTINCT r, ',') AS r,
                       substr(string_agg(DISTINCT nome, '; '), 1, 200) AS nomes FROM pj GROUP BY b""")
        s = str(saida).replace("'", "''")
        tmp_out = str(saida) + ".tmp"
        con.execute(f"""COPY (
            SELECT a.b AS cnpj_basico,
                   CAST(a.n_pf AS SMALLINT) AS sx_n_pf,
                   CAST(CASE WHEN a.n_all = 1 AND a.n_pf = 1 THEN 1 ELSE 0 END AS TINYINT) AS sx_unico,
                   a.desde AS sx_desde,
                   CAST(a.adm60 AS TINYINT) AS sx_adm60,
                   CAST(a.s60_anos AS SMALLINT) AS sx_60_anos,
                   CAST(a.fund60 AS TINYINT) AS sx_fundador60,
                   CAST(COALESCE(f.familia, 0) AS SMALLINT) AS sx_familia,
                   pa.r AS sx_pj, pa.nomes AS sx_pj_nomes,
                   fu.nome AS sx_fundo, CAST(fu.nivel AS TINYINT) AS sx_fundo_nivel,
                   CAST(CASE WHEN g.n >= 2 THEN g.n END AS SMALLINT) AS sx_grupo_n,
                   CASE WHEN g.n >= 2 THEN g.nome END AS sx_grupo_nome
            FROM agg a LEFT JOIN fam f ON f.b = a.b LEFT JOIN fundo fu ON fu.b = a.b LEFT JOIN grp g ON g.b = a.b
                 LEFT JOIN pja pa ON pa.b = a.b
        ) TO '{tmp_out.replace("'", "''")}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        os.replace(tmp_out, saida)
        r = con.execute(f"""SELECT COUNT(*), SUM(sx_fundador60), SUM(CASE WHEN sx_familia >= 2 THEN 1 ELSE 0 END), SUM(sx_unico),
                                   COUNT(sx_fundo), COUNT(sx_grupo_n) FROM read_parquet('{s}')""").fetchone()
        info = {"empresas": r[0], "fundador_60": r[1], "familiares": r[2], "socio_unico": r[3], "com_fundo": r[4], "em_grupo": r[5],
                "cvm": len(cvm), "segundos": round(time.time() - t0)}
        print("  " + ", ".join(f"{k}: {v:,}" if isinstance(v, int) else f"{k}: {v}" for k, v in info.items()), flush=True)
        return info
    finally:
        con.close()
        tmpdb.unlink(missing_ok=True)
        for x in tmpdb.parent.glob(tmpdb.name + ".*"):
            x.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="")
    ap.add_argument("--zips", default="", help="pasta com Socios0..9.zip do mesmo mês da base")
    ap.add_argument("--saida", default="", help="outro caminho para o arquivo (padrão: ao lado da base)")
    a = ap.parse_args()
    if a.base:
        base = Path(a.base)
    else:
        from app import config
        base = config.screening_base_path()
    if not base.is_file():
        raise SystemExit(f"base não encontrada: {base}")
    m = re.search(r"(\d{4})(\d{2})", base.stem)
    if not m:
        raise SystemExit("o nome da base precisa ter o mês (rfb_base_AAAAMM.parquet)")
    mes = f"{m.group(1)}-{m.group(2)}"
    ref = (_dt.date(int(m.group(1)), int(m.group(2)), 1) + _dt.timedelta(days=32)).replace(day=1) - _dt.timedelta(days=1)
    saida = Path(a.saida) if a.saida else base.parent / f"rfb_socios_{m.group(1)}{m.group(2)}.parquet"
    trab = Path(tempfile.gettempdir()) / f"rfb_socios_{m.group(1)}{m.group(2)}"
    zips = Path(a.zips) if a.zips else trab
    print(f"Base: {base.name} · mês {mes} · saída: {saida}", flush=True)
    if not a.zips:
        print("Baixando os arquivos de Sócios da Receita…", flush=True)
        baixar(mes, zips)
    csv = trab / "csv"
    print("Extraindo…", flush=True)
    extrair(zips, csv)
    print("Calculando sucessão e controle…", flush=True)
    montar(base, csv, saida, ref)
    shutil.rmtree(csv, ignore_errors=True)
    print(f"ok: {saida} ({saida.stat().st_size / 1e6:.0f} MB)", flush=True)


if __name__ == "__main__":
    main()
