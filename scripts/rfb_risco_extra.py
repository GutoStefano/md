"""Gera o arquivo complementar de riscos da Prospecção: rfb_risco_AAAAMM.parquet, ao lado da base da Receita.

Por empresa (raiz de 8 dígitos do CNPJ), só pessoa jurídica:
- rk_pgfn_*: dívida ativa com a União (PGFN): total, em cobrança (sem parcelamento, garantia nem suspensão), negociada,
  inscrições ajuizadas, data da mais antiga e o trimestre da base;
- rk_ibama_*: autos de infração ambiental (quantidade, valor, data do último) e áreas embargadas ainda ativas;
- rk_mte: está no cadastro de empregadores do MTE (trabalho análogo ao de escravo, "lista suja");
- rk_situacao: recuperação judicial, falência ou liquidação, pela situação especial da Receita (quando a base traz) ou
  pelo nome empresarial: a lei manda acrescentar "em recuperação judicial" (Lei 11.101, art. 69) e "em liquidação"
  (Código Civil, art. 1.103) ao nome, e a massa falida aparece como tal.

Lê as bases já processadas do Raio-X (scripts/publicar_bases_dd.py, em %LOCALAPPDATA%/BatisAnalyser/dd_src/saida):
PGFN é trimestral, IBAMA diária e MTE semestral. Rode o publicar_bases_dd.py com --sem-enviar para atualizar só aqui.

Uso: python scripts/rfb_risco_extra.py [--base rfb_base_AAAAMM.parquet] [--saida arquivo]
"""
from __future__ import annotations

import argparse
import datetime as _dt

import os
import re
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

SAIDA_DD = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser" / "dd_src" / "saida"
RX_SITUACAO = r"RECUPERACAO JUDICIAL|RECUPERACAO EXTRAJUDICIAL|MASSA FALIDA|\bFALID[OA]\b|EM LIQUIDACAO|\bLIQUIDANTE\b|EM INTERVENCAO"


def ultima(base: str) -> Path | None:
    pasta = SAIDA_DD / base
    if not pasta.is_dir():
        return None
    vers = sorted((d for d in pasta.iterdir() if (d / "atual.json").exists() and list(d.glob("part-*.txt"))), key=lambda d: d.name)
    return vers[-1] if vers else None


def _partes(d: Path) -> str:
    return "[" + ", ".join("'" + str(p).replace("\\", "/").replace("'", "''") + "'" for p in sorted(d.glob("part-*.txt"))) + "]"


def _ler(con, nome: str, d: Path) -> None:
    con.execute(f"""CREATE TABLE {nome} AS SELECT column0 AS b, column1 AS j
        FROM read_csv({_partes(d)}, delim='\\t', header=false, quote='', escape='', columns={{'column0': 'VARCHAR', 'column1': 'VARCHAR'}},
                      max_line_size=50000000)""")


def montar(base: Path, saida: Path) -> dict:
    import duckdb
    trab = Path(tempfile.mkdtemp(prefix="rfb_risco_"))
    con = duckdb.connect(str(trab / "t.duckdb"))
    con.execute("PRAGMA threads=4")
    t0 = time.time()
    try:
        b = str(base).replace("'", "''")
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{b}')").fetchall()}
        sit = "upper(COALESCE(sit_especial, ''))" if "sit_especial" in cols else "''"
        nome = "regexp_replace(strip_accents(upper(COALESCE(razao_social, ''))), '[^A-Z ]', ' ', 'g')"
        con.execute(f"""CREATE TABLE emp AS SELECT substr(cnpj, 1, 8) AS b,
                CASE WHEN regexp_matches({sit}, 'RECUPERA') OR regexp_matches({nome}, 'RECUPERACAO (JUDICIAL|EXTRAJUDICIAL)') THEN 'recuperação judicial'
                     WHEN regexp_matches({sit}, 'FALIDO|FALENCIA') OR regexp_matches({nome}, 'MASSA FALIDA|\\bFALID[OA]\\b') THEN 'falência'
                     WHEN regexp_matches({sit}, 'LIQUIDA|INTERVEN') OR regexp_matches({nome}, 'EM LIQUIDACAO|\\bLIQUIDANTE\\b|EM INTERVENCAO') THEN 'liquidação'
                END AS situacao
            FROM read_parquet('{b}') WHERE matriz = 1 AND situacao = '02'""")
        refs = {}
        d = ultima("pgfn")
        if d:
            _ler(con, "pgfn_raw", d)
            refs["pgfn"] = d.name
            con.execute("""CREATE TABLE pgfn AS SELECT b,
                    TRY_CAST(json_extract(j, '$.v') AS DOUBLE) AS total,
                    COALESCE(TRY_CAST(json_extract(j, '$.s.cb[1]') AS DOUBLE), 0) AS cobranca,
                    COALESCE(TRY_CAST(json_extract(j, '$.s.ng[1]') AS DOUBLE), 0) AS negociada,
                    COALESCE(TRY_CAST(json_extract(j, '$.aj') AS INTEGER), 0) AS ajuizadas,
                    TRY_CAST(json_extract_string(j, '$.de') AS DATE) AS desde
                FROM pgfn_raw""")
        else:
            con.execute("CREATE TABLE pgfn (b VARCHAR, total DOUBLE, cobranca DOUBLE, negociada DOUBLE, ajuizadas INTEGER, desde DATE)")
        d = ultima("ibama")
        if d:
            _ler(con, "ibama_raw", d)
            refs["ibama"] = d.name
            con.execute("""CREATE TABLE ibama AS SELECT b,
                    COALESCE(TRY_CAST(json_extract(j, '$.an') AS INTEGER), 0) AS autos, COALESCE(TRY_CAST(json_extract(j, '$.av') AS DOUBLE), 0) AS valor,
                    TRY_CAST(json_extract_string(j, '$.ad') AS DATE) AS ultimo, COALESCE(TRY_CAST(json_extract(j, '$.en') AS INTEGER), 0) AS embargos
                FROM ibama_raw""")
        else:
            con.execute("CREATE TABLE ibama (b VARCHAR, autos INTEGER, valor DOUBLE, ultimo DATE, embargos INTEGER)")
        d = ultima("mte")
        if d:
            _ler(con, "mte_raw", d)
            refs["mte"] = d.name
            con.execute("CREATE TABLE mte AS SELECT DISTINCT b FROM mte_raw")
        else:
            con.execute("CREATE TABLE mte (b VARCHAR)")
        print("  bases: " + ", ".join(f"{k} {v}" for k, v in refs.items()) + f" ({time.time() - t0:.0f}s)", flush=True)
        tmp_out = str(saida) + ".tmp"
        r = lambda k: refs.get(k, "").replace("'", "")  # noqa: E731
        con.execute(f"""COPY (
            SELECT emp.b AS cnpj_basico, emp.situacao AS rk_situacao,
                   p.total AS rk_pgfn_total, p.cobranca AS rk_pgfn_cobranca, p.negociada AS rk_pgfn_negociada,
                   CAST(p.ajuizadas AS SMALLINT) AS rk_pgfn_ajuizadas, p.desde AS rk_pgfn_desde,
                   CASE WHEN p.b IS NOT NULL THEN '{r('pgfn')}' END AS rk_pgfn_ref,
                   CAST(i.autos AS SMALLINT) AS rk_ibama_autos, i.valor AS rk_ibama_valor, i.ultimo AS rk_ibama_ultimo,
                   CAST(i.embargos AS SMALLINT) AS rk_ibama_embargos, CASE WHEN i.b IS NOT NULL THEN '{r('ibama')}' END AS rk_ibama_ref,
                   CAST(CASE WHEN m.b IS NOT NULL THEN 1 END AS TINYINT) AS rk_mte
            FROM emp LEFT JOIN pgfn p ON p.b = emp.b LEFT JOIN ibama i ON i.b = emp.b LEFT JOIN mte m ON m.b = emp.b
            WHERE emp.situacao IS NOT NULL OR p.b IS NOT NULL OR i.b IS NOT NULL OR m.b IS NOT NULL
        ) TO '{tmp_out.replace(chr(39), chr(39) * 2)}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        os.replace(tmp_out, saida)
        s = str(saida).replace("'", "''")
        q = con.execute(f"""SELECT COUNT(*), COUNT(rk_situacao), COUNT(rk_pgfn_total), COUNT(*) FILTER (WHERE rk_pgfn_cobranca >= 1e6),
                COUNT(rk_ibama_autos), COUNT(*) FILTER (WHERE rk_ibama_embargos > 0), COUNT(rk_mte) FROM read_parquet('{s}')""").fetchone()
        info = dict(zip(["empresas", "recuperacao_falencia_liquidacao", "com_divida_ativa", "cobranca_1mi_ou_mais", "com_auto_ibama",
                         "com_embargo", "lista_suja"], q))
        info["segundos"] = round(time.time() - t0)
        print("  " + ", ".join(f"{k}: {v:,}" for k, v in info.items()), flush=True)
        return info
    finally:
        con.close()
        for x in trab.glob("*"):
            x.unlink(missing_ok=True)
        trab.rmdir()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="")
    ap.add_argument("--saida", default="")
    a = ap.parse_args()
    if a.base:
        base = Path(a.base)
    else:
        from app import config
        base = config.screening_base_path()
    if not base.is_file():
        raise SystemExit(f"base não encontrada: {base}")
    m = re.search(r"(\d{6})", base.stem)
    saida = Path(a.saida) if a.saida else base.parent / f"rfb_risco_{m.group(1) if m else _dt.date.today().strftime('%Y%m')}.parquet"
    print(f"Base: {base.name} · saída: {saida}", flush=True)
    montar(base, saida)
    print(f"ok: {saida} ({saida.stat().st_size / 1e6:.1f} MB)", flush=True)



if __name__ == "__main__":
    main()
