r"""Ingestão dos Dados Abertos CNPJ (Receita Federal) -> parquet enxuto p/ o screening.

RODA NO PC (Brasil). O host da RFB bloqueia acesso de fora do país, então baixe/gere a base
na máquina de vocês; o parquet sai na pasta da equipe (OneDrive) e os 3 PCs leem via sync.

Uso:
  python scripts/rfb_ingest.py                      # mês mais recente, Sul+Sudeste, parquet na pasta da equipe
  python scripts/rfb_ingest.py --ufs SP,RJ,MG       # geografia custom (ou --ufs ALL p/ Brasil todo)
  python scripts/rfb_ingest.py --out C:\caminho\rfb_base.parquet
  python scripts/rfb_ingest.py --month 2026-05      # força um mês
  python scripts/rfb_ingest.py --keep               # não apaga os CSVs baixados (debug)

Precisa de: duckdb, pyarrow (já no runtime). ~5GB de download + dezenas de GB de CSV temporário.
NUNCA inventa dado: só carrega o que a RFB publica.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Desde jan/2026 a RFB serve os arquivos por um compartilhamento WebDAV (Nextcloud).
# Token público do compartilhamento (pode mudar; se mudar, o diagnóstico mostra o erro):
RFB_TOKEN = "YggdBLfdninEJX9"
BASES = [
    f"https://arquivos.receitafederal.gov.br/public.php/dav/files/{RFB_TOKEN}/",
    # fallbacks do layout antigo (caso a Receita reverta):
    "https://arquivos.receitafederal.gov.br/dados/cnpj/dados_abertos_cnpj/",
    "https://dadosabertos.rfb.gov.br/CNPJ/dados_abertos_cnpj/",
]
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36", "Accept": "*/*"}
SUL_SUDESTE = ["SP", "RJ", "MG", "ES", "PR", "SC", "RS"]

# grupos de arquivos -> zips (cada zip tem 1 membro CSV, sem extensão .csv)
GROUPS = {
    "estab": [f"Estabelecimentos{i}.zip" for i in range(10)],
    "emp":   [f"Empresas{i}.zip" for i in range(10)],
    "simples": ["Simples.zip"],
    "socios": [f"Socios{i}.zip" for i in range(10)],
    "natju": ["Naturezas.zip"],
    "munic": ["Municipios.zip"],
}

# nomes das colunas (layout RFB — arquivos sem cabeçalho, ';' , aspas, latin-1)
EST_COLS = ["cnpj_basico", "cnpj_ordem", "cnpj_dv", "matriz", "nome_fantasia", "situacao",
            "data_sit", "motivo_sit", "cidade_ext", "pais", "data_inicio", "cnae_prin",
            "cnae_sec", "tipo_logr", "logradouro", "numero", "compl", "bairro", "cep", "uf",
            "municipio", "ddd1", "tel1", "ddd2", "tel2", "ddd_fax", "fax", "email",
            "sit_especial", "data_sit_especial"]
EMP_COLS = ["cnpj_basico", "razao_social", "nat_jur_cod", "qual_resp", "capital_social",
            "porte", "ente_fed"]
SIMP_COLS = ["cnpj_basico", "opc_simples", "dt_opc_s", "dt_exc_s", "opc_mei", "dt_opc_m", "dt_exc_m"]
SOC_COLS = ["cnpj_basico", "id_socio", "nome_socio", "doc_socio", "qual_socio", "dt_entrada",
            "pais", "repr_legal", "nome_repr", "qual_repr", "faixa_etaria"]
LK_COLS = ["cod", "descr"]


def _urlopen(url, method="GET"):
    return urllib.request.urlopen(urllib.request.Request(url, headers=HDR, method=method), timeout=60)


def _probe(url: str, timeout: int = 25):
    """Existe o arquivo? GET simples lendo só 1 byte (o WebDAV da RFB rejeita HEAD/Range).
    Retorna (existe?, status_ou_erro) para diagnóstico."""
    try:
        req = urllib.request.Request(url, headers=HDR)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(1)
            return True, r.status
    except urllib.error.HTTPError as e:
        return False, e.code
    except Exception as e:
        return False, type(e).__name__


def resolve_source(forced: str | None) -> str:
    """Acha um endereço da RFB que responde e retorna o prefixo da pasta do mês.
    Tenta vários hosts e meses; imprime diagnóstico se nada funcionar."""
    import datetime as dt
    if forced:
        months = [forced]
    else:
        months, d = [], dt.date.today().replace(day=1)
        for _ in range(8):
            months.append(d.strftime("%Y-%m"))
            d = (d - dt.timedelta(days=1)).replace(day=1)
    tried = []
    for base in BASES:
        for m in months:
            url = base + m + "/Empresas0.zip"
            ok, info = _probe(url)
            if ok:
                return base + m + "/"
            tried.append((info, url))
    print("\n--- Diagnóstico (nenhum endereço respondeu) ---")
    for info, url in tried[:16]:
        print(f"  [{info}] {url}")
    print("-----------------------------------------------")
    raise SystemExit("Não consegui achar os arquivos da RFB. Tire um print desta janela (com o "
                     "diagnóstico acima) e mande — o código ao lado de cada link diz o motivo.")


def _valid_zip(path: Path) -> bool:
    try:
        return path.exists() and path.stat().st_size > 0 and zipfile.is_zipfile(path)
    except Exception:
        return False


def download(url: str, dest: Path):
    """Baixa um zip grande de forma robusta: RETOMA de onde parou (.part + Range),
    tenta várias vezes na rede, confere o tamanho total e só renomeia quando completo."""
    if _valid_zip(dest):
        print(f"  já existe (ok): {dest.name}")
        return
    tmp = dest.with_suffix(".part")
    t0 = time.time()
    for attempt in range(1, 8):
        try:
            existing = tmp.stat().st_size if tmp.exists() else 0
            headers = dict(HDR)
            if existing:
                headers["Range"] = f"bytes={existing}-"        # retoma
            with urllib.request.urlopen(
                    urllib.request.Request(url, headers=headers), timeout=90) as r:
                # só retoma se o servidor CONFIRMAR 206 + Content-Range começando no offset
                # certo; caso contrário recomeça do zero (senão duplica o conteúdo).
                crange = (r.headers.get("Content-Range") or "").replace(" ", "")
                resume = bool(existing) and r.status == 206 and (f"bytes{existing}-" in crange)
                got = existing if resume else 0
                cl = int(r.headers.get("Content-Length") or 0)
                total = (got + cl) if cl else 0
                with open(tmp, "ab" if resume else "wb") as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        if total:
                            print(f"\r  {dest.name}: {got/1e6:.0f}/{total/1e6:.0f} MB",
                                  end="", flush=True)
            if total and tmp.stat().st_size < total:
                raise RuntimeError(f"incompleto {tmp.stat().st_size}/{total}")
            break                                             # baixou inteiro
        except Exception as e:  # noqa: BLE001
            print(f"\n  [rede {attempt}/7] {dest.name}: {str(e)[:70]}")
            if attempt == 7:
                raise RuntimeError(f"download de {dest.name} falhou após 7 tentativas: {e}")
            time.sleep(6)
    for i in range(8):                                        # WinError 32 (antivírus/OneDrive)
        try:
            tmp.replace(dest)
            break
        except PermissionError:
            if i == 7:
                raise
            time.sleep(3)
    print(f"\r  {dest.name}: {dest.stat().st_size/1e6:.0f} MB  ({time.time()-t0:.0f}s)")
    if not _valid_zip(dest):
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"{dest.name} corrompido após download")


def extract(zip_path: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as z:
            for member in z.namelist():
                target = out_dir / (zip_path.stem + "_" + Path(member).name)
                if target.exists() and target.stat().st_size > 0:
                    continue
                with z.open(member) as src, open(target, "wb") as dst:
                    while True:
                        b = src.read(1 << 20)
                        if not b:
                            break
                        dst.write(b)
    except zipfile.BadZipFile:
        zip_path.unlink(missing_ok=True)      # apaga o corrompido p/ rebaixar
        raise RuntimeError(f"{zip_path.name} corrompido")


def _rd(con, glob_path: str, cols: list[str]) -> str:
    names = ", ".join(f"'{c}'" for c in cols)
    g = glob_path.replace("\\", "/").replace("'", "''")
    return (f"read_csv('{g}', header=false, delim=';', quote='\"', escape='\"', "
            f"encoding='cp1252', all_varchar=true, ignore_errors=true, names=[{names}])")


def build_parquet(csv_root: Path, ufs: list[str], out_path: Path):
    import duckdb
    import shutil
    local_pq = csv_root / "_rfb_base.parquet"   # grava LOCAL (OneDrive trava gravação direta do DuckDB)
    # banco em disco (não in-memory) → o DuckDB derrama estados grandes com folga.
    # Retomável: cada tabela pronta fica no banco; ao rodar de novo, só faz o que falta.
    dbfile = csv_root / "_rfb_build.duckdb"
    # assinatura: recorte + tamanho dos CSVs (outro mês ou outro recorte → banco novo)
    recorte = ",".join(ufs) + "|" + str(sum(f.stat().st_size for f in (csv_root / "estab").glob("*")))
    con = duckdb.connect(str(dbfile))
    tabelas = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    antigo = con.execute("SELECT ufs FROM _meta").fetchone()[0] if "_meta" in tabelas else None
    if tabelas and antigo != recorte:            # banco de outro recorte (ou sem registro) → começa do zero
        con.close()
        dbfile.unlink(missing_ok=True)
        Path(str(dbfile) + ".wal").unlink(missing_ok=True)
        con = duckdb.connect(str(dbfile))
        tabelas = set()
    if "_meta" not in tabelas:
        con.execute("CREATE TABLE _meta AS SELECT ? AS ufs", [recorte])
    con.execute(f"PRAGMA temp_directory='{str(csv_root / '_duck_tmp').replace(chr(92),'/')}'")
    # cabe numa máquina de ~16GB: 1 thread (menos hash tables simultâneas) + derrame p/ disco
    con.execute("SET preserve_insertion_order=false")
    con.execute("SET memory_limit='10GB'")
    con.execute("SET threads=1")
    est = _rd(con, str(csv_root / "estab" / "*"), EST_COLS)
    emp = _rd(con, str(csv_root / "emp" / "*"), EMP_COLS)
    simp = _rd(con, str(csv_root / "simples" / "*"), SIMP_COLS)
    soc = _rd(con, str(csv_root / "socios" / "*"), SOC_COLS)
    natju = _rd(con, str(csv_root / "natju" / "*"), LK_COLS)
    uf_filter = "" if ufs == ["ALL"] else "WHERE e.uf IN (" + ",".join(f"'{u}'" for u in ufs) + ")"

    def criar(nome: str, sql: str) -> None:      # CREATE TABLE é atômico: ou fica inteira, ou não fica
        if nome in tabelas:
            print(f"  {nome}: já pronta, reaproveitando")
            return
        t0 = time.time()
        con.execute(sql)
        tabelas.add(nome)
        print(f"  {nome}: pronta ({time.time()-t0:.0f}s)")

    print("Gerando a base em etapas (materializa em disco; pode levar minutos)…")
    # 1) estabelecimentos do recorte geográfico → tabela em disco
    criar("est", f"""
      CREATE TABLE est AS
        SELECT cnpj_basico, cnpj_ordem, cnpj_dv,
               TRY_CAST(matriz AS INT) AS matriz, nome_fantasia, situacao,
               TRY_CAST(strptime(data_inicio,'%Y%m%d') AS DATE) AS data_inicio,
               cnae_prin, cnae_sec, uf, municipio,
               trim(COALESCE(ddd1,'')) AS ddd1, trim(COALESCE(tel1,'')) AS tel1,
               trim(COALESCE(email,'')) AS email,
               nullif(trim(COALESCE(sit_especial,'')), '') AS sit_especial
        FROM {est} e {uf_filter};
    """)
    # 2) universo de cnpj_basico do recorte → pré-filtra as demais bases
    criar("keys", "CREATE TABLE keys AS SELECT DISTINCT cnpj_basico FROM est;")
    criar("estcnt", "CREATE TABLE estcnt AS SELECT cnpj_basico, COUNT(*) AS n_filiais FROM est GROUP BY cnpj_basico;")
    criar("emp", f"""
      CREATE TABLE emp AS
        SELECT cnpj_basico, razao_social, nat_jur_cod,
               TRY_CAST(replace(capital_social,',','.') AS DOUBLE) AS capital_social, porte
        FROM {emp}
        WHERE cnpj_basico IN (SELECT cnpj_basico FROM keys);
    """)
    criar("simp", f"""
      CREATE TABLE simp AS
        SELECT cnpj_basico,
               CASE WHEN upper(opc_simples)='S' THEN 1 ELSE 0 END AS simples,
               CASE WHEN upper(opc_mei)='S' THEN 1 ELSE 0 END AS mei
        FROM {simp}
        WHERE cnpj_basico IN (SELECT cnpj_basico FROM keys);
    """)
    criar("soc", f"""
      CREATE TABLE soc AS
        SELECT cnpj_basico, COUNT(*) AS n_socios,
               MAX(CASE WHEN TRY_CAST(faixa_etaria AS INT) >= 7 THEN 1 ELSE 0 END) AS socio_60mais,
               MAX(CASE WHEN id_socio='1' THEN 1 ELSE 0 END) AS socio_pj,
               substr(string_agg(nome_socio, '; '), 1, 220) AS socios
        FROM {soc}
        WHERE cnpj_basico IN (SELECT cnpj_basico FROM keys)
        GROUP BY cnpj_basico;
    """)
    criar("natju", f"CREATE TABLE natju AS SELECT cod, descr FROM {natju};")

    # 3) join final em fatias pelo fim do CNPJ básico: cada fatia cabe na memória,
    #    sem derramar dezenas de GB no disco (o Brasil inteiro de uma vez estourou o disco)
    partes = csv_root / "_partes"
    partes.mkdir(exist_ok=True)
    n_fatias = 1 if ufs != ["ALL"] else 20
    if n_fatias > 1:
        con.execute("SET threads=4")
    fatia = "COALESCE(TRY_CAST(substr({c}, 7, 2) AS INT), 0) % " + str(n_fatias) + " = {i}"
    for i in range(n_fatias):
        destino = partes / f"parte_{i:02d}.parquet"
        if destino.exists() and destino.stat().st_size > 0:
            continue                                   # fatia já gravada numa rodada anterior
        filtro = "" if n_fatias == 1 else "WHERE " + fatia.format(c="e.cnpj_basico", i=i)
        sub = (lambda t: t) if n_fatias == 1 else (
            lambda t: f"(SELECT * FROM {t} WHERE {fatia.format(c='cnpj_basico', i=i)})")
        tmp = destino.with_suffix(".tmp")
        t0 = time.time()
        con.execute(f"""
          COPY (
            SELECT
              e.cnpj_basico || e.cnpj_ordem || e.cnpj_dv AS cnpj,
              emp.razao_social, e.nome_fantasia,
              emp.nat_jur_cod, natju.descr AS nat_jur_desc,
              e.situacao, e.data_inicio, e.matriz, e.uf, e.municipio,
              e.cnae_prin, e.cnae_sec, emp.porte, emp.capital_social,
              COALESCE(simp.simples,0) AS simples, COALESCE(simp.mei,0) AS mei,
              COALESCE(soc.n_socios,0) AS n_socios, COALESCE(soc.socio_60mais,0) AS socio_60mais,
              COALESCE(soc.socio_pj,0) AS socio_pj, COALESCE(soc.socios,'') AS socios,
              COALESCE(estcnt.n_filiais,0) AS n_filiais,
              CASE WHEN e.ddd1<>'' OR e.tel1<>'' THEN nullif(trim(e.ddd1 || ' ' || e.tel1),'') END AS telefone,
              nullif(e.email,'') AS email,
              e.sit_especial
            FROM est e
            LEFT JOIN {sub('emp')}    emp    ON emp.cnpj_basico    = e.cnpj_basico
            LEFT JOIN {sub('simp')}   simp   ON simp.cnpj_basico   = e.cnpj_basico
            LEFT JOIN {sub('soc')}    soc    ON soc.cnpj_basico    = e.cnpj_basico
            LEFT JOIN {sub('estcnt')} estcnt ON estcnt.cnpj_basico = e.cnpj_basico
            LEFT JOIN natju  ON natju.cod          = emp.nat_jur_cod
            {filtro}
          ) TO '{str(tmp).replace(chr(92),'/')}' (FORMAT parquet, COMPRESSION zstd);
        """)
        tmp.replace(destino)
        print(f"  fatia {i+1}/{n_fatias} pronta ({time.time()-t0:.0f}s)")
    # junta as fatias num arquivo só (leitura em fluxo, pouca memória)
    glob_partes = str(partes / "parte_*.parquet").replace(chr(92), '/')
    con.execute(f"COPY (SELECT * FROM read_parquet('{glob_partes}')) "
                f"TO '{str(local_pq).replace(chr(92),'/')}' (FORMAT parquet, COMPRESSION zstd);")
    n = con.execute(f"SELECT COUNT(*) FROM read_parquet('{str(local_pq).replace(chr(92),'/')}')").fetchone()[0]
    n_est = con.execute("SELECT COUNT(*) FROM est").fetchone()[0]
    con.close()
    if n < n_est:
        raise RuntimeError(f"a base saiu com {n:,} linhas, mas há {n_est:,} estabelecimentos; rode de novo")
    if n > n_est:
        print(f"  aviso: {n - n_est:,} linhas a mais que estabelecimentos (CNPJ repetido na RFB)")
    shutil.rmtree(partes, ignore_errors=True)

    # copia a base pronta pro destino final (OneDrive), removendo travado/parcial antes
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for i in range(6):
        try:
            if out_path.exists():
                out_path.unlink()
            break
        except Exception:
            time.sleep(3)
    print(f"Copiando a base para: {out_path}")
    shutil.copy2(local_pq, out_path)
    local_pq.unlink(missing_ok=True)
    dbfile.unlink(missing_ok=True)                    # base pronta: o banco de montagem não serve mais
    print(f"Pronto: {out_path}  ({n:,} empresas · {out_path.stat().st_size/1e6:.0f} MB)")


def default_out() -> Path:
    try:
        from app import config
        return config.default_shared_dir() / "rfb_base.parquet"
    except Exception:
        return Path.cwd() / "rfb_base.parquet"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ufs", default=",".join(SUL_SUDESTE),
                    help="UFs separadas por vírgula, ou ALL para o Brasil todo")
    ap.add_argument("--out", default=None)
    ap.add_argument("--month", default=None)
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    ufs = ["ALL"] if args.ufs.strip().upper() == "ALL" else [u.strip().upper() for u in args.ufs.split(",")]
    out_path = Path(args.out) if args.out else default_out()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = Path(args.workdir) if args.workdir else Path(os.environ.get("TEMP", ".")) / "rfb_ingest"
    dl, csv_root = work / "zips", work / "csv"
    dl.mkdir(parents=True, exist_ok=True)

    def extracted(group, fn):        # o CSV desse arquivo já foi extraído?
        return any((csv_root / group).glob(Path(fn).stem + "_*"))

    # se tudo já está extraído (ou o zip no disco), nem toca a rede — só monta a base
    need_net = any(not extracted(g, fn) and not _valid_zip(dl / fn)
                   for g, files in GROUPS.items() for fn in files)
    prefix = ""
    if need_net:
        print("Procurando os arquivos da RFB (pode levar alguns segundos)…")
        prefix = resolve_source(args.month)
        print(f"Fonte RFB: {prefix}")
    else:
        print("Arquivos já baixados/extraídos — pulando o download, montando a base.")
    print(f"UFs: {ufs}  ·  saída: {out_path}")
    for group, files in GROUPS.items():
        print(f"[{group}]")
        for fn in files:
            if extracted(group, fn):
                continue
            zp = dl / fn
            url = prefix + fn
            if not _valid_zip(zp):        # só usa a rede se o zip não estiver no disco
                ok, _info = _probe(url)
                if not ok:
                    print(f"  (pulando {fn}: não existe neste mês)")
                    continue
            for attempt in (1, 2, 3):
                try:
                    download(url, zp)
                    extract(zp, csv_root / group)
                    break
                except Exception as e:  # noqa: BLE001
                    print(f"\n  [tentativa {attempt}/3] problema com {fn}: {e}")
                    zp.unlink(missing_ok=True)
                    if attempt == 3:
                        raise SystemExit(f"Falhou em {fn} após 3 tentativas. Rode de novo mais tarde.")
                    time.sleep(3)

    build_parquet(csv_root, ufs, out_path)

    if not args.keep:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
        print("Temporários removidos.")


if __name__ == "__main__":
    main()
