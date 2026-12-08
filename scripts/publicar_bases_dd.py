# -*- coding: utf-8 -*-
"""Bases de due diligence do Raio-X (PGFN, IBAMA e MTE) → R2, consultadas por CNPJ pelo servidor.

- PGFN: dívida ativa da União (não previdenciária, previdenciária e FGTS), por trimestre (~1,4 GB).
- IBAMA: autos de infração ambiental e áreas embargadas.
- MTE: cadastro de empregadores flagrados com trabalho análogo ao de escravo ("lista suja", PDF).

Cada base vira linhas "RAIZ8<TAB>json", ordenadas pela raiz do CNPJ (8 dígitos), em partes de até 90 MB,
mais um índice {prefixo4: [parte, início, tamanho]}: o servidor lê só o pedaço do prefixo pedido (leitura
parcial do R2) e acha a empresa. SÓ pessoa jurídica: CPFs e nomes de pessoas ficam de fora.

Uso:  python scripts/publicar_bases_dd.py pgfn|ibama|mte|todas [--sem-enviar | --so-enviar]
Requer o wrangler logado (o mesmo de publicar_base_rfb.py)."""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "sf-analyser-dados"
PART = 90 * 1024 * 1024
SRC = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser" / "dd_src"
WRANGLER = os.environ.get("WRANGLER") or str(Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "_toolchain" / "wr" / "node_modules" / ".bin" / "wrangler.cmd")
NODE_DIR = os.environ.get("NODE_DIR", r"C:\nodert\node-v22.14.0-win-x64")
ENV = {**os.environ, "PATH": NODE_DIR + os.pathsep + os.environ.get("PATH", "")}
UA = {"User-Agent": "Mozilla/5.0 (MergeDesk; +https://mergedesk.com.br)"}

PGFN = "https://dadosabertos.pgfn.gov.br"
IBAMA_AUTOS = "https://stibamadadosabertosprd.blob.core.windows.net/dados-abertos/dados/SIFISC/auto_infracao/auto_infracao/auto_infracao_csv.zip"
IBAMA_EMBARGOS = "https://stibamadadosabertosprd.blob.core.windows.net/dados-abertos/dados/TERMOS_DE_EMBARGO/TERMO_EMBARGO/termo_de_embargo.csv"
MTE_PDF = "https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/inspecao-do-trabalho/areas-de-atuacao/cadastro_de_empregadores.pdf"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def fetch(url: str, dest: Path, max_age_days: float = 20) -> Path:
    if dest.exists() and dest.stat().st_size > 0 and time.time() - dest.stat().st_mtime < max_age_days * 86400:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    log("baixando", url)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(tmp, "wb") as fh:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            fh.write(b)
    tmp.replace(dest)
    return dest


# ------------------------------------------------------------------ PGFN (dívida ativa da União)
def pgfn_latest() -> str:
    with urllib.request.urlopen(urllib.request.Request(PGFN + "/", headers=UA), timeout=60) as r:
        html = r.read().decode("utf-8", "replace")
    return sorted(set(re.findall(r"(\d{4}_trimestre_0[1-4])/", html)))[-1]


def build_pgfn() -> tuple[str, list[tuple[str, dict]]]:
    import duckdb
    ref = pgfn_latest()
    files = {"np": "Dados_abertos_Nao_Previdenciario.zip", "pv": "Dados_abertos_Previdenciario.zip", "fg": "Dados_abertos_FGTS.zip"}
    con = duckdb.connect()
    con.execute("""CREATE TABLE d (raiz VARCHAR, cnpj VARCHAR, orig VARCHAR, princ BOOLEAN, sit VARCHAR,
                    ajuiz BOOLEAN, dt DATE, v DOUBLE)""")
    with tempfile.TemporaryDirectory(dir=str(SRC)) as td:
        for orig, name in files.items():
            z = fetch(f"{PGFN}/{ref}/{name}", SRC / f"pgfn_{name}")
            with zipfile.ZipFile(z) as zf:
                for member in zf.namelist():
                    if not member.lower().endswith(".csv"):
                        continue
                    out = Path(td) / "parte.csv"
                    with zf.open(member) as src, open(out, "wb") as dst:
                        while True:
                            b = src.read(1 << 22)
                            if not b:
                                break
                            dst.write(b)
                    log("PGFN", orig, member)
                    con.execute(f"""
                        INSERT INTO d
                        SELECT substr(regexp_replace(CPF_CNPJ, '[^0-9]', '', 'g'), 1, 8),
                               regexp_replace(CPF_CNPJ, '[^0-9]', '', 'g'), '{orig}',
                               lower(TIPO_DEVEDOR) LIKE 'princ%',
                               CASE WHEN lower(TIPO_SITUACAO_INSCRICAO) LIKE '%cobran%' THEN 'cb'
                                    WHEN lower(TIPO_SITUACAO_INSCRICAO) LIKE '%garant%' THEN 'ga'
                                    WHEN lower(TIPO_SITUACAO_INSCRICAO) LIKE '%suspen%' OR lower(TIPO_SITUACAO_INSCRICAO) LIKE '%judic%' THEN 'su'
                                    WHEN lower(TIPO_SITUACAO_INSCRICAO) LIKE '%negoci%' OR lower(TIPO_SITUACAO_INSCRICAO) LIKE '%parcel%'
                                      OR lower(TIPO_SITUACAO_INSCRICAO) LIKE '%benef%' THEN 'ng'
                                    ELSE 'ou' END,
                               upper(INDICADOR_AJUIZADO) = 'SIM',
                               try_strptime(DATA_INSCRICAO, '%d/%m/%Y')::DATE,
                               try_cast(replace(VALOR_CONSOLIDADO, ',', '.') AS DOUBLE)
                        FROM read_csv('{out.as_posix()}', delim=';', header=true, encoding='latin-1', all_varchar=true,
                                      ignore_errors=true, quote='"')
                        WHERE lower(TIPO_PESSOA) LIKE '%jur%' AND length(regexp_replace(CPF_CNPJ, '[^0-9]', '', 'g')) = 14
                    """)
                    out.unlink()
    log("PGFN agregando…")
    rows = con.execute("""
        SELECT raiz, count(*) n, round(sum(coalesce(v,0)), 2) v, count(DISTINCT cnpj) es,
               sum(CASE WHEN orig='np' THEN 1 ELSE 0 END), round(sum(CASE WHEN orig='np' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN orig='pv' THEN 1 ELSE 0 END), round(sum(CASE WHEN orig='pv' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN orig='fg' THEN 1 ELSE 0 END), round(sum(CASE WHEN orig='fg' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN sit='cb' THEN 1 ELSE 0 END), round(sum(CASE WHEN sit='cb' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN sit='ng' THEN 1 ELSE 0 END), round(sum(CASE WHEN sit='ng' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN sit='ga' THEN 1 ELSE 0 END), round(sum(CASE WHEN sit='ga' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN sit='su' THEN 1 ELSE 0 END), round(sum(CASE WHEN sit='su' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN sit='ou' THEN 1 ELSE 0 END), round(sum(CASE WHEN sit='ou' THEN coalesce(v,0) ELSE 0 END), 2),
               sum(CASE WHEN ajuiz THEN 1 ELSE 0 END),
               min(CASE WHEN dt BETWEEN DATE '1960-01-01' AND current_date THEN dt END),   -- a fonte tem datas como 1000-01-01
               sum(CASE WHEN princ THEN 0 ELSE 1 END)
        FROM d GROUP BY raiz ORDER BY raiz
    """).fetchall()
    out = []
    for r in rows:
        (raiz, n, v, es, npn, npv, pvn, pvv, fgn, fgv, cbn, cbv, ngn, ngv, gan, gav, sun, suv, oun, ouv, aj, de, co) = r
        rec = {"n": n, "v": v, "es": es, "aj": int(aj or 0), "co": int(co or 0), "de": de.isoformat() if de else None,
               "o": {k: [int(a), b] for k, a, b in (("np", npn, npv), ("pv", pvn, pvv), ("fg", fgn, fgv)) if a},
               "s": {k: [int(a), b] for k, a, b in (("cb", cbn, cbv), ("ng", ngn, ngv), ("ga", gan, gav), ("su", sun, suv), ("ou", oun, ouv)) if a}}
        out.append((raiz, rec))
    return ref.replace("_trimestre_0", "T"), out


# ------------------------------------------------------------------ IBAMA (autos de infração e embargos)
def _csv_rows(fh):
    csv.field_size_limit(1 << 30)                      # o IBAMA traz polígonos (WKT) enormes em algumas colunas
    txt = io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace", newline="")
    yield from csv.DictReader(txt, delimiter=";")


def _date(s):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    if not m:
        m2 = re.match(r"(\d{2})/(\d{2})/(\d{4})", str(s or ""))
        if not m2:
            return None
        y, mo, d = int(m2.group(3)), int(m2.group(2)), int(m2.group(1))
    else:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not 1980 <= y <= _dt.date.today().year:          # a base traz datas digitadas erradas (ex.: 2925)
        return None
    return f"{y:04d}-{mo:02d}-{d:02d}"


def _num(s) -> float:
    try:
        return float(str(s).replace(".", "").replace(",", ".")) if "," in str(s) else float(s or 0)
    except ValueError:
        return 0.0


# a base de autos do IBAMA já vem com os acentos estragados (U+FFFD): conserta os termos comuns
_FIX = (("��es", "ções"), ("��o", "ção"), ("T�cnico", "Técnico"), ("N�o", "Não"), ("M�vel", "Móvel"),
        ("�gua", "água"), ("Ind�stria", "Indústria"), ("Res�duo", "Resíduo"), ("Pol�tica", "Política"))


def _fixtxt(t: str) -> str:
    for a, b in _FIX:
        t = t.replace(a, b)
    return t.replace("�", "")


def _ibge_municipios() -> dict:
    """Código IBGE → nome do município (com acento), para consertar os nomes do IBAMA."""
    try:
        url = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado"
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
            raw = r.read()
        if raw[:2] == bytes([0x1F, 0x8B]):                 # o IBGE responde em gzip mesmo sem pedir
            import gzip
            raw = gzip.decompress(raw)
        return {str(m["municipio-id"]): m["municipio-nome"] for m in json.loads(raw.decode("utf-8"))}
    except Exception:
        return {}


def build_ibama() -> tuple[str, list[tuple[str, dict]]]:
    agg: dict[str, dict] = {}
    mun = _ibge_municipios()
    za = fetch(IBAMA_AUTOS, SRC / "ibama_auto_infracao_csv.zip", 10)
    with zipfile.ZipFile(za) as zf:
        for member in zf.namelist():
            if not member.lower().endswith(".csv"):
                continue
            log("IBAMA autos", member)
            with zf.open(member) as fh:
                for r in _csv_rows(fh):
                    doc = digits(r.get("CPF_CNPJ_INFRATOR"))
                    if len(doc) != 14 or str(r.get("SIT_CANCELADO") or "").upper() == "S":
                        continue
                    a = agg.setdefault(doc[:8], {"an": 0, "av": 0.0, "ad": None, "al": [], "en": 0, "ea": 0.0, "ed": None, "uf": set()})
                    a["an"] += 1
                    v = _num(r.get("VAL_AUTO_INFRACAO"))
                    a["av"] += v
                    d = _date(r.get("DAT_HORA_AUTO_INFRACAO") or r.get("DT_FATO_INFRACIONAL"))
                    if d and (not a["ad"] or d > a["ad"]):
                        a["ad"] = d
                    if r.get("UF"):
                        a["uf"].add(r["UF"])
                    nome = mun.get(str(r.get("COD_MUNICIPIO") or "").strip()) or _fixtxt((r.get("MUNICIPIO") or "").title())
                    a["al"].append((d or "", round(v, 2), _fixtxt(r.get("TIPO_INFRACAO") or r.get("DES_INFRACAO") or "")[:90].strip(),
                                    f"{nome}/{r.get('UF') or ''}".strip("/")))
    ze = fetch(IBAMA_EMBARGOS, SRC / "ibama_termo_de_embargo.csv", 10)
    log("IBAMA embargos")
    with open(ze, "rb") as fh:
        for r in _csv_rows(fh):
            doc = digits(r.get("CPF_CNPJ_EMBARGADO"))
            if len(doc) != 14 or str(r.get("SIT_CANCELADO") or "").upper() == "S":
                continue
            if str(r.get("SIT_DESEMBARGO") or "").upper() in ("S", "SIM") or (r.get("DAT_DESEMBARGO") or "").strip():
                continue                                        # já desembargada
            a = agg.setdefault(doc[:8], {"an": 0, "av": 0.0, "ad": None, "al": [], "en": 0, "ea": 0.0, "ed": None, "uf": set()})
            a["en"] += 1
            a["ea"] += _num(r.get("QTD_AREA_EMBARGADA"))
            d = _date(r.get("DAT_EMBARGO"))
            if d and (not a["ed"] or d > a["ed"]):
                a["ed"] = d
            if r.get("UF"):
                a["uf"].add(r["UF"])
    out = []
    for raiz in sorted(agg):
        a = agg[raiz]
        rec = {"an": a["an"], "av": round(a["av"], 2), "ad": a["ad"], "en": a["en"], "ea": round(a["ea"], 2), "ed": a["ed"],
               "uf": sorted(a["uf"])[:8],
               "ul": [{"d": d, "v": v, "t": t, "m": m} for d, v, t, m in sorted(a["al"], reverse=True)[:3]]}
        out.append((raiz, rec))
    return _dt.date.today().strftime("%Y%m%d"), out


# ------------------------------------------------------------------ MTE (cadastro de empregadores, "lista suja")
def build_mte() -> tuple[str, list[tuple[str, dict]]]:
    from pypdf import PdfReader
    pdf = fetch(MTE_PDF, SRC / "mte_cadastro_empregadores.pdf", 7)
    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(pdf)).pages)
    upd = re.search(r"Atualiza\S*\s+peri\S*\s+de\s+(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})", text)
    meses = {m: i for i, m in enumerate(["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
                                          "setembro", "outubro", "novembro", "dezembro"], 1)}
    ref = (f"{upd.group(3)}{meses.get(upd.group(2).lower(), 0):02d}{int(upd.group(1)):02d}" if upd else _dt.date.today().strftime("%Y%m%d"))
    flat = re.sub(r"\s+", " ", text)
    # cada CNPJ formatado + o que vem depois: nº de trabalhadores, CNAE, decisão e inclusão no cadastro
    rx = re.compile(r"(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})(.{0,260}?)\s(\d{1,4})\s(\d{4}-\d/\d{2})\s(\d{2}/\d{2}/\d{4})(?:\s(\d{2}/\d{2}/\d{4}))?")
    agg: dict[str, list] = {}
    for m in rx.finditer(flat):
        cnpj = digits(m.group(1))
        dec = m.group(5)
        inc = m.group(6) or ""
        before = flat[max(0, m.start() - 140):m.start()]
        ano = re.findall(r"\b(20\d{2}|19\d{2})\s[A-Z]{2}\s", before)
        agg.setdefault(cnpj[:8], []).append({"cnpj": cnpj, "tr": int(m.group(3)), "cnae": m.group(4), "dec": dec, "inc": inc,
                                             "ano": int(ano[-1]) if ano else None})
    out = [(raiz, {"it": its}) for raiz, its in sorted(agg.items())]
    return ref, out


# ------------------------------------------------------------------ arquivo + índice → R2
def write_store(base: str, ver: str, recs: list[tuple[str, dict]], outdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    index: dict[str, list] = {}
    parts, cur, cur_size, part_no = [], None, 0, -1
    for raiz, rec in recs:
        line = (raiz + "\t" + json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        p4 = raiz[:4]
        if cur is None or (cur_size + len(line) > PART and p4 not in index):
            if cur:
                cur.close()
            part_no += 1
            path = outdir / f"part-{part_no}.txt"
            cur, cur_size = open(path, "wb"), 0
            parts.append(path)
        if p4 not in index:
            index[p4] = [part_no, cur_size, 0]
        index[p4][2] += len(line)
        cur.write(line)
        cur_size += len(line)
    if cur:
        cur.close()
    (outdir / "index.json").write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
    meta = {"base": base, "ver": ver, "built_at": _dt.datetime.now().isoformat(timespec="seconds"), "n": len(recs),
            "parts": len(parts), "bytes": sum(p.stat().st_size for p in parts)}
    (outdir / "atual.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def r2_put(key: str, path: Path, ctype: str = "application/octet-stream") -> None:
    subprocess.run([WRANGLER, "r2", "object", "put", f"{BUCKET}/{key}", "--file", str(path), "--content-type", ctype, "--remote"],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
                   cwd=str(ROOT / "server" / "license-worker"), env=ENV)


def publish(base: str, ver: str, outdir: Path, meta: dict) -> None:
    for i in range(meta["parts"]):
        log(f"enviando {base} parte {i + 1}/{meta['parts']}")
        r2_put(f"dd/{base}/{ver}/part-{i}.txt", outdir / f"part-{i}.txt", "text/plain; charset=utf-8")
    r2_put(f"dd/{base}/{ver}/index.json", outdir / "index.json", "application/json")
    r2_put(f"dd/{base}/atual.json", outdir / "atual.json", "application/json")   # por último: só então a versão nova vale


BUILDERS = {"pgfn": build_pgfn, "ibama": build_ibama, "mte": build_mte}


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    send = "--sem-enviar" not in sys.argv
    which = list(BUILDERS) if not args or args[0] == "todas" else args
    for base in which:
        if "--so-enviar" in sys.argv:                   # envia a última versão já processada, sem reprocessar
            outdir = max((d for d in (SRC / "saida" / base).iterdir() if (d / "atual.json").exists()), key=lambda d: d.name)
            meta = json.loads((outdir / "atual.json").read_text(encoding="utf-8"))
            publish(base, meta["ver"], outdir, meta)
            log(f"{base} {meta['ver']}: publicado ({meta['n']:,} empresas)")
            continue
        t0 = time.time()
        ver, recs = BUILDERS[base]()
        outdir = SRC / "saida" / base / ver
        meta = write_store(base, ver, recs, outdir)
        log(f"{base} {ver}: {meta['n']:,} empresas, {meta['bytes'] / 1e6:.1f} MB em {meta['parts']} parte(s), {time.time() - t0:.0f} s")
        if send:
            publish(base, ver, outdir, meta)
            log(f"{base}: publicado")


if __name__ == "__main__":
    main()
