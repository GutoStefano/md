# -*- coding: utf-8 -*-
"""Publica a base de empresas da Prospecção no R2 (os apps dos clientes baixam de lá).

1) Gera a versão ENXUTA a partir da base completa (rfb_base_AAAAMM.parquet, saída do rfb_ingest.py):
   só empresas ATIVAS e Ltda/S.A. (as mesmas naturezas de screening.NAT_LTDA_SA), todas as colunas,
   ordenada por UF/CNAE e comprimida (zstd) — ~270 MB contra ~2,5 GB da completa.
2) Divide em partes de 95 MB, calcula o SHA-256 de cada uma e envia para o bucket.
3) Por último envia rfb/atual.json: só então os apps passam a ver a versão nova.

Uso:  python scripts/publicar_base_rfb.py [caminho\\rfb_base_AAAAMM.parquet]
      (sem caminho: usa a base mais recente da pasta compartilhada da equipe)
Requer o wrangler logado e o R2 habilitado com o bucket BUCKET abaixo."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import config, screening  # noqa: E402

BUCKET = "sf-analyser-dados"
PART = 95 * 1024 * 1024
WRANGLER = os.environ.get("WRANGLER") or str(Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "_toolchain" / "wr" / "node_modules" / ".bin" / "wrangler.cmd")
NODE_DIR = os.environ.get("NODE_DIR", r"C:\nodert\node-v22.14.0-win-x64")
ENV = {**os.environ, "PATH": NODE_DIR + os.pathsep + os.environ.get("PATH", "")}
BUILD = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "rfb_build"


def put(key: str, path: str, ctype: str = "application/octet-stream") -> None:
    subprocess.run([WRANGLER, "r2", "object", "put", f"{BUCKET}/{key}", "--file", path, "--content-type", ctype, "--remote"],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
                   cwd=str(ROOT / "server" / "license-worker"), env=ENV)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


if __name__ == "__main__":
    import duckdb
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = Path(args[0]) if args else config._find_rfb_base(config.default_shared_dir())
    if not src or not src.is_file():
        raise SystemExit("Base completa não encontrada. Passe o caminho do rfb_base_AAAAMM.parquet.")
    m = re.search(r"(\d{6})", src.name)
    ver = m.group(1) if m else __import__("datetime").date.today().strftime("%Y%m")
    BUILD.mkdir(parents=True, exist_ok=True)
    out = BUILD / f"rfb_base_{ver}_enxuta.parquet"
    nat = ",".join("'" + c + "'" for c in screening.NAT_LTDA_SA)
    print(f"1/3 gerando a base enxuta de {src.name} …")
    con = duckdb.connect()
    s = str(src).replace("'", "''")
    # arquivo de sócios do mesmo mês (scripts/rfb_socios_extra.py): entra na enxuta, para os clientes terem
    # tempo de casa, família, fundo e grupo dos sócios sem baixar outro arquivo
    # e o arquivo de receita (scripts/rfb_receita_extra.py): posição no setor, BNDES e CVM
    sel_c, joins = ["b.*"], []
    # sem o modelo treinado o faturamento estimado cai no cálculo reserva (muito pior; foi o que aconteceu com a base
    # 202611 até 05/12/2026). Só publica sem ele se pedirem com --sem-modelo.
    rxp = screening.receita_extra_path(src)
    if rxp and "--sem-modelo" not in sys.argv:
        cols_rx = {c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{str(rxp).replace(chr(39), chr(39) * 2)}')").fetchall()}
        if not {"rx_mu", "rx_sd"} <= cols_rx:
            raise SystemExit(f"{rxp.name} está sem o modelo treinado (rx_mu, rx_sd). Rode antes: python scripts/treinar_receita.py "
                             "(ou publique assim mesmo com --sem-modelo).")
    for i, (ex, nome, script) in enumerate(((screening.socios_extra_path(src), "sócios", "rfb_socios_extra.py"),
                                            (screening.receita_extra_path(src), "receita", "rfb_receita_extra.py"),
                                            (screening.setores_extra_path(src), "setores", "rfb_setores_extra.py"),
                                            (screening.risco_extra_path(src), "riscos", "rfb_risco_extra.py"))):
        if ex:
            e = str(ex).replace("'", "''")
            sel_c.append(f"x{i}.* EXCLUDE (cnpj_basico)")
            joins.append(f"LEFT JOIN read_parquet('{e}') x{i} ON x{i}.cnpj_basico = substr(b.cnpj, 1, 8)")
            print(f"   com o arquivo de {nome} {ex.name}")
        else:
            print(f"   aviso: sem o arquivo de {nome} deste mês (rode scripts/{script} antes)")
    sel = f"SELECT {', '.join(sel_c)} FROM read_parquet('{s}') b {' '.join(joins)}"
    con.execute(f"""COPY (SELECT * FROM ({sel}) WHERE situacao='02' AND nat_jur_cod IN ({nat})
                    ORDER BY uf, cnae_prin, cnpj)
                    TO '{out.as_posix()}' (FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 19, ROW_GROUP_SIZE 250000)""")
    rows = con.execute(f"SELECT count(*) FROM read_parquet('{out.as_posix()}')").fetchone()[0]
    size = out.stat().st_size
    print(f"   {rows:,} empresas · {size / 1e6:.1f} MB".replace(",", "."))
    print("2/3 enviando as partes …")
    parts = []
    with open(out, "rb") as f, tempfile.TemporaryDirectory() as td:
        i = 0
        while True:
            chunk = f.read(PART)
            if not chunk:
                break
            pth = Path(td) / f"part-{i}"
            pth.write_bytes(chunk)
            parts.append({"size": len(chunk), "sha256": hashlib.sha256(chunk).hexdigest()})
            put(f"rfb/{ver}/part-{i}", str(pth))
            print(f"   parte {i + 1} enviada ({len(chunk) / 1e6:.0f} MB)")
            i += 1
        meta = {"version": ver, "size": size, "sha256": sha(out), "rows": rows, "parts": parts,
                "label": f"Receita Federal {ver[4:]}/{ver[:4]}"}
        mp = Path(td) / "atual.json"
        mp.write_text(json.dumps(meta), encoding="utf-8")
        print("3/3 publicando a versão …")
        put("rfb/atual.json", str(mp), "application/json")
    print(f"ok: base {ver} publicada ({len(parts)} partes). Os apps oferecem o download/atualização na aba Prospecção.")
