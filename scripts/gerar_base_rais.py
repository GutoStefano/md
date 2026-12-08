"""Gera assets/rais_base.json.gz a partir dos microdados públicos da RAIS (Ministério do Trabalho, PDET).

Os microdados públicos NÃO têm CNPJ nem nomes: a base serve para medir o setor (atividade CNAE x UF),
nunca para marcar empresas. O app usa a base no Estudo setorial e na Prospecção (app/rais.py).

O que sai, por subclasse CNAE x UF x natureza jurídica (Ltda/S.A., outras empresas, sem fins lucrativos,
público, outros) x Simples (sim/não):
  - estabelecimentos com pelo menos 1 empregado em 31/12, por faixa de tamanho (9 faixas, de "1 a 4" a "1.000 ou mais");
  - empregos (vínculos ativos em 31/12) e, entre eles, os empregos em estabelecimentos com 250 ou mais empregados
    (mede se o setor é pulverizado ou concentrado em unidades grandes; usado no Explorador de nichos);
  - salário médio de dezembro (dos arquivos de vínculos), por subclasse x UF x natureza;
  - estabelecimentos e empregos do ano anterior (para a variação), por subclasse x UF x natureza.

Fontes (baixe uma vez por ano, quando sai a RAIS nova, em geral em maio):
  ftp://ftp.mtps.gov.br/pdet/microdados/RAIS/<ano>/RAIS_ESTAB_PUB.7z      (estabelecimentos)
  ftp://ftp.mtps.gov.br/pdet/microdados/RAIS/<ano>/RAIS_VINC_PUB_*.7z     (vínculos, só o ano atual)
  ftp://ftp.mtps.gov.br/pdet/microdados/RAIS/Layouts/estabelecimento/RAIS_estabelecimento_layout2018e2019.xls
Ficam em %LOCALAPPDATA%/BatisAnalyser/dd_src/rais/<ano>/. O .7z é lido em fluxo pelo tar.exe do Windows
(libarchive), sem descompactar no disco.

Uso: python scripts/gerar_base_rais.py [--ano 2025] [--anterior 2024] [--sem-salario | --reusar-salario] [--saida caminho]
  --reusar-salario: copia o salário médio da base atual (evita ler de novo os 3,8 GB de vínculos).
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import gzip
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SRC = Path(os.environ.get("LOCALAPPDATA", "")) / "BatisAnalyser" / "dd_src" / "rais"
TAR = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
SAIDA = RAIZ / "assets" / "rais_base.json.gz"

UF = {11: "RO", 12: "AC", 13: "AM", 14: "RR", 15: "PA", 16: "AP", 17: "TO", 21: "MA", 22: "PI", 23: "CE",
      24: "RN", 25: "PB", 26: "PE", 27: "AL", 28: "SE", 29: "BA", 31: "MG", 32: "ES", 33: "RJ", 35: "SP",
      41: "PR", 42: "SC", 43: "RS", 50: "MS", 51: "MT", 52: "GO", 53: "DF"}
LTDA_SA = {"2062", "2240", "2054", "2046", "2038"}          # o mesmo critério da Prospecção (app/screening.py)
FAIXAS = ["1 a 4", "5 a 9", "10 a 19", "20 a 49", "50 a 99", "100 a 249", "250 a 499", "500 a 999", "1.000 ou mais"]


def grupo_nj(cod: str) -> str:
    """S = Ltda/S.A. · E = outras empresas privadas · N = sem fins lucrativos · P = setor público · X = outros."""
    c = (cod or "").strip()
    if c in LTDA_SA:
        return "S"
    return {"2": "E", "3": "N", "1": "P"}.get(c[:1], "X")


def linhas_7z(arq: Path):
    """Lê o(s) arquivo(s) de texto de dentro do .7z em fluxo, como linhas já separadas em campos."""
    if not TAR.exists():
        raise SystemExit(f"tar.exe do Windows não encontrado em {TAR}")
    p = subprocess.Popen([str(TAR), "-xOf", str(arq)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    txt = io.TextIOWrapper(p.stdout, encoding="latin-1", newline="")
    primeira = txt.readline()
    sep = ";" if primeira.count(";") > primeira.count(",") else ","
    cab = next(csv.reader([primeira], delimiter=sep))
    yield [c.strip() for c in cab]
    for row in csv.reader(txt, delimiter=sep):
        if row and row[0][:1].isalpha():                 # cabeçalho repetido (vários arquivos no mesmo .7z)
            continue
        yield row
    p.wait()


def coluna(cab: list[str], *trechos: str) -> int:
    baixo = [c.lower() for c in cab]
    for t in trechos:
        for i, c in enumerate(baixo):
            if t in c:
                return i
    raise SystemExit(f"coluna não encontrada: {trechos} em {cab}")


def ler_estab(ano: int) -> tuple[dict, dict]:
    """(por chave sub|uf -> {(nj, simples): [9 faixas..., empregos, empregos em estabelecimentos 250+]}, log)."""
    arq = SRC / str(ano) / "RAIS_ESTAB_PUB.7z"
    if not arq.exists():
        raise SystemExit(f"falta {arq}")
    it = linhas_7z(arq)
    cab = next(it)
    i_sub = coluna(cab, "cnae 2.0 subclasse")
    i_tam = coluna(cab, "tamanho estabelecimento")
    i_tipo = coluna(cab, "tipo estab")
    i_uf = coluna(cab, "uf - c")
    i_nj = coluna(cab, "natureza jur")
    i_simp = coluna(cab, "simples")
    i_emp = coluna(cab, "qtd vínculos ativos", "qtd vinculos ativos")
    d: dict = {}
    n = usados = 0
    t0 = time.time()
    for r in it:
        n += 1
        try:
            if r[i_tipo].strip() != "1":                   # só CNPJ (fora CEI/CAEPF de pessoa física)
                continue
            tam = int(r[i_tam])
            if tam < 2 or tam > 10:                        # sem empregado em 31/12, ou ignorado
                continue
            uf = UF.get(int(r[i_uf]))
            sub = r[i_sub].strip().zfill(7)
            if not uf or not sub.isdigit():
                continue
            emp = int(r[i_emp] or 0)
        except (ValueError, IndexError):
            continue
        k = f"{sub}|{uf}"
        g = (grupo_nj(r[i_nj]), 1 if r[i_simp].strip() == "1" else 0)
        v = d.setdefault(k, {}).get(g)
        if v is None:
            v = d[k][g] = [0] * 11
        v[tam - 2] += 1
        v[9] += emp
        if tam >= 8:                                       # 250 a 499, 500 a 999 e 1.000 ou mais
            v[10] += emp
        usados += 1
        if n % 2_000_000 == 0:
            print(f"  {ano}: {n:,} linhas ({time.time() - t0:.0f}s)", flush=True)
    print(f"  {ano}: {n:,} estabelecimentos lidos, {usados:,} com empregado ({time.time() - t0:.0f}s)", flush=True)
    return d, {"linhas": n, "com_empregado": usados}


def ler_salarios(ano: int) -> dict:
    """sub|uf -> {nj: [soma da remuneração de dezembro em R$, nº de vínculos]} (vínculos ativos em 31/12, valor > 0)."""
    arqs = sorted((SRC / str(ano)).glob("RAIS_VINC_PUB_*.7z"))
    if not arqs:
        raise SystemExit(f"faltam os arquivos de vínculos em {SRC / str(ano)}")
    w: dict = {}
    for arq in arqs:
        t0 = time.time()
        it = linhas_7z(arq)
        cab = next(it)
        i_sub = coluna(cab, "cnae 2.0 subclasse")
        i_mun = coluna(cab, "município - c", "municipio - c", "município", "municipio")
        i_nj = coluna(cab, "natureza jur")
        i_atv = coluna(cab, "vínculo ativo 31/12", "vinculo ativo 31/12")
        i_rem = coluna(cab, "vl rem dezembro nom", "vl remun dezembro nom")   # não a "Faixa Rem Dez (SM)"
        i_tipo = coluna(cab, "tipo estab")
        n = usados = 0
        for r in it:
            n += 1
            try:
                if r[i_atv].strip() != "1" or r[i_tipo].strip() not in ("1", "01"):
                    continue
                s = r[i_rem].strip()                      # "3009.56" (2025) ou "3.009,56" (anos antigos)
                rem = float((s.replace(".", "").replace(",", ".") if "," in s else s) or 0)
                if rem <= 0:
                    continue
                uf = UF.get(int(r[i_mun].strip()[:2]))
                sub = r[i_sub].strip().zfill(7)
                if not uf or not sub.isdigit():
                    continue
            except (ValueError, IndexError):
                continue
            k = f"{sub}|{uf}"
            g = grupo_nj(r[i_nj])
            v = w.setdefault(k, {}).get(g)
            if v is None:
                v = w[k][g] = [0.0, 0]
            v[0] += rem
            v[1] += 1
            usados += 1
            if n % 5_000_000 == 0:
                print(f"  {arq.stem}: {n:,} vínculos ({time.time() - t0:.0f}s)", flush=True)
        print(f"  {arq.stem}: {n:,} vínculos, {usados:,} ativos com salário ({time.time() - t0:.0f}s)", flush=True)
    return w


def nomes_subclasses(ano: int) -> dict:
    """Nomes oficiais das subclasses, da aba 'subclasse 2.0' do layout do PDET."""
    lay = next(iter(sorted((SRC / str(ano)).glob("layout_estab*.xls"))), None)
    if not lay:
        return {}
    sys.path.insert(0, str(Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "_toolchain" / "xlrdlib"))
    import xlrd
    out = {}
    for sh in xlrd.open_workbook(str(lay)).sheets():
        if "subclasse" not in sh.name.lower():
            continue
        for r in range(sh.nrows):
            for c in sh.row(r):
                m = re.match(r"^\s*(\d{7})\s*:\s*(.+?)\s*$", str(c.value))
                if m:
                    out[m.group(1)] = m.group(2)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ano", type=int, default=2025)
    ap.add_argument("--anterior", type=int, default=0, help="ano anterior para a variação (padrão: ano - 1)")
    ap.add_argument("--sem-salario", action="store_true")
    ap.add_argument("--reusar-salario", action="store_true", help="copia o salário médio da base atual")
    ap.add_argument("--saida", default=str(SAIDA))
    a = ap.parse_args()
    ant = a.anterior or a.ano - 1

    print(f"RAIS {a.ano}: estabelecimentos", flush=True)
    est, log = ler_estab(a.ano)
    ant_d = {}
    if (SRC / str(ant) / "RAIS_ESTAB_PUB.7z").exists():
        print(f"RAIS {ant}: estabelecimentos (variação)", flush=True)
        d_ant, _ = ler_estab(ant)
        for k, gs in d_ant.items():
            por_nj: dict = {}
            for (nj, _s), v in gs.items():
                x = por_nj.setdefault(nj, [0, 0])
                x[0] += sum(v[:9])
                x[1] += v[9]
            ant_d[k] = [[nj, x[0], x[1]] for nj, x in sorted(por_nj.items())]
    sal = {}
    w_atual = None
    if a.reusar_salario:
        with gzip.open(SAIDA, "rb") as f:                # a base que vem com o app
            atual = json.loads(f.read().decode("utf-8"))
        if atual.get("ano") != a.ano:
            raise SystemExit(f"a base atual é de {atual.get('ano')}, não dá para reusar o salário de {a.ano}")
        w_atual = atual.get("w") or {}
        print(f"RAIS {a.ano}: salário médio reaproveitado da base atual ({len(w_atual):,} pares)", flush=True)
    elif not a.sem_salario:
        print(f"RAIS {a.ano}: vínculos (salário médio)", flush=True)
        sal = ler_salarios(a.ano)

    base = {
        "v": 2, "ano": a.ano, "gerado": _dt.date.today().isoformat(),
        "fonte": f"RAIS {a.ano}, Ministério do Trabalho e Emprego (microdados públicos do PDET, sem CNPJ)",
        "faixas": FAIXAS,
        "nj": {"S": "Ltda e S.A.", "E": "outras empresas privadas", "N": "entidades sem fins lucrativos",
               "P": "setor público", "X": "outros"},
        "sub": nomes_subclasses(a.ano),
        # e: sub|uf -> [[nj, simples, 9 faixas..., empregos, empregos em estabelecimentos com 250+]]
        "e": {k: [[nj, s, *v] for (nj, s), v in sorted(gs.items())] for k, gs in sorted(est.items())},
        # w: sub|uf -> [[nj, salário médio de dezembro em R$, nº de vínculos com salário]]
        "w": w_atual if w_atual is not None else {
            k: [[nj, round(v[0] / v[1], 2), v[1]] for nj, v in sorted(gs.items()) if v[1]] for k, gs in sorted(sal.items())},
        # a: ano anterior, sub|uf -> [[nj, estabelecimentos com empregado, empregos]]
        "ant": {"ano": ant, "e": ant_d} if ant_d else None,
        "log": log,
    }
    out = Path(a.saida)
    out.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(base, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.open(out, "wb", compresslevel=9) as f:
        f.write(data)
    print(f"ok: {out} ({out.stat().st_size / 1e6:.1f} MB; {len(base['e']):,} pares subclasse x UF; "
          f"{len(base['sub'])} subclasses com nome; salários em {len(base['w']):,} pares)", flush=True)


if __name__ == "__main__":
    main()
