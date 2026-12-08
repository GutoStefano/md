"""Gera a base da Prospecção com o BRASIL INTEIRO (27 UFs) e os 4 arquivos que vão junto (sócios, faturamento,
setores e riscos), numa pasta à parte; confere e só então copia para a pasta da equipe. Até o fim, o app segue com a
base de antes. Feito para rodar de madrugada pelo Agendador de Tarefas (pode levar de 6 a 10 horas).

Uso:  python scripts/gerar_base_brasil.py [--mes AAAA-MM] [--pasta C:\\Users\\gutos\\MergeDesk_base] [--sem-copiar]

- Retoma de onde parou: se cair no meio, rode de novo (cada etapa pronta é pulada; o download continua).
- Registro de tudo em <pasta>\\registro.txt; resumo final em <pasta>\\resultado.json.
- Mantém o computador acordado enquanto roda (o Windows não entra em suspensão).
- Não publica para os clientes: isso continua sendo o publicar_base_rfb.py, depois de conferir.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
PY = sys.executable
PASTA_PADRAO = Path.home() / "MergeDesk_base"
EXTRAS = ("rfb_socios", "rfb_receita", "rfb_setores", "rfb_risco")
UFS = {"AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
       "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}
_LOG = None


def log(msg: str) -> None:
    linha = f"[{_dt.datetime.now():%d/%m %H:%M:%S}] {msg}"
    print(linha, flush=True)
    if _LOG:
        with open(_LOG, "a", encoding="utf-8") as f:
            f.write(linha + "\n")


def manter_acordado(ligar: bool = True) -> None:
    """Pede ao Windows para não suspender enquanto a base é gerada (ES_CONTINUOUS | ES_SYSTEM_REQUIRED)."""
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if ligar else 0))
    except Exception:
        pass


def etapa(nome: str, args: list[str], pronta: Path | None = None) -> None:
    if pronta is not None and pronta.is_file() and pronta.stat().st_size > 1_000_000:
        log(f"{nome}: já feita ({pronta.name}), pulando.")
        return
    log(f"{nome}: começando.")
    t0 = time.time()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    with open(_LOG, "a", encoding="utf-8") as f:
        r = subprocess.run([PY, *args], cwd=str(ROOT), stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
    if r.returncode != 0:
        raise SystemExit(f"{nome}: falhou (código {r.returncode}). Veja o registro acima; rode o script de novo para continuar.")
    log(f"{nome}: pronta em {round((time.time() - t0) / 60)} min.")


def conferir(base: Path) -> dict:
    """A base nova tem os 27 estados, mais empresas que a de antes, e os 4 arquivos que vão junto."""
    import duckdb
    q = str(base).replace("'", "''")
    con = duckdb.connect()
    try:
        por_uf = dict(con.execute(f"SELECT uf, COUNT(*) FROM read_parquet('{q}') WHERE matriz = 1 AND situacao = '02' "
                                  f"GROUP BY 1").fetchall())
        total = con.execute(f"SELECT COUNT(*) FROM read_parquet('{q}')").fetchone()[0]
    finally:
        con.close()
    faltam = sorted(UFS - set(por_uf))
    if faltam:
        raise SystemExit(f"Conferência: faltam estados na base nova: {', '.join(faltam)}. Nada foi copiado.")
    m6 = base.stem.split("_")[-1]
    extras = {}
    for x in EXTRAS:
        p = base.parent / f"{x}_{m6}.parquet"
        if not p.is_file() or p.stat().st_size < 1_000_000:
            raise SystemExit(f"Conferência: falta o arquivo {p.name}. Nada foi copiado.")
        extras[p.name] = round(p.stat().st_size / 1e6)
    sse = sum(por_uf.get(u, 0) for u in ("SP", "RJ", "MG", "ES", "PR", "SC", "RS"))
    ativas = sum(por_uf.values())
    return {"linhas": total, "matrizes_ativas": ativas, "sul_sudeste": sse, "outros_estados": ativas - sse,
            "ufs": len(por_uf), "base_mb": round(base.stat().st_size / 1e6), "extras_mb": extras}


def copiar_para_equipe(base: Path) -> list[str]:
    """Copia base + extras para a pasta da equipe (nome temporário e depois o definitivo: o app nunca vê pela metade).
    Os arquivos do mês anterior ficam lá; o app passa a usar o mais novo sozinho."""
    from app import config
    destino = config.default_shared_dir()
    m6 = base.stem.split("_")[-1]
    feitos = []
    for nome in [f"{x}_{m6}.parquet" for x in EXTRAS] + [base.name]:   # base por último: os extras chegam antes
        src, dst = base.parent / nome, destino / nome
        tmp = destino / (nome + ".copiando")
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        feitos.append(str(dst))
        log(f"copiado para a pasta da equipe: {nome}")
    return feitos


def main() -> None:
    global _LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--mes", default="", help="mês da Receita (AAAA-MM); sem ele, o mais recente publicado")
    ap.add_argument("--pasta", default=str(PASTA_PADRAO))
    ap.add_argument("--sem-copiar", action="store_true", help="não copia para a pasta da equipe no fim")
    a = ap.parse_args()
    pasta = Path(a.pasta)
    trabalho, saida = pasta / "trabalho", pasta / "saida"
    saida.mkdir(parents=True, exist_ok=True)
    _LOG = pasta / "registro.txt"
    resultado = pasta / "resultado.json"
    manter_acordado(True)
    inicio = time.time()
    log("=" * 60)
    log("Base do Brasil inteiro: começando.")
    try:
        mes = a.mes
        if not mes:
            prontas = sorted(saida.glob("rfb_base_*.parquet"))
            if prontas:                                       # retomando: segue com o mês que já começou
                m6 = prontas[-1].stem.split("_")[-1]
                mes = f"{m6[:4]}-{m6[4:]}"
            else:
                import rfb_ingest
                prefixo = rfb_ingest.resolve_source(None)
                mes = prefixo.rstrip("/").split("/")[-1]
        m6 = mes.replace("-", "")
        log(f"Mês da Receita: {mes}. Pasta de trabalho: {pasta}")
        base = saida / f"rfb_base_{m6}.parquet"
        zips = trabalho / "zips"
        etapa("1/5 base (todos os estados)", ["scripts/rfb_ingest.py", "--ufs", "ALL", "--month", mes, "--out", str(base),
                                              "--workdir", str(trabalho), "--keep"], base)
        etapa("2/5 sócios", ["scripts/rfb_socios_extra.py", "--base", str(base), "--zips", str(zips)],
              saida / f"rfb_socios_{m6}.parquet")
        simples = zips / "Simples.zip"
        etapa("3/5 faturamento estimado", ["scripts/rfb_receita_extra.py", "--base", str(base)]
              + (["--simples", str(simples)] if simples.is_file() else []), saida / f"rfb_receita_{m6}.parquet")
        etapa("4/5 registros dos setores", ["scripts/rfb_setores_extra.py", "--base", str(base)], saida / f"rfb_setores_{m6}.parquet")
        etapa("5/5 riscos", ["scripts/rfb_risco_extra.py", "--base", str(base)], saida / f"rfb_risco_{m6}.parquet")
        log("Conferindo a base nova…")
        conf = conferir(base)
        log(f"Conferência ok: {conf}")
        copiados = [] if a.sem_copiar else copiar_para_equipe(base)
        shutil.rmtree(trabalho, ignore_errors=True)           # libera os GB de arquivos temporários
        log("Temporários apagados.")
        horas = round((time.time() - inicio) / 3600, 1)
        resultado.write_text(json.dumps({"ok": True, "mes": mes, "horas": horas, "conferencia": conf, "copiados": copiados,
                                         "fim": _dt.datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        log(f"Pronto em {horas} h. A base nova já está na pasta da equipe; falta publicar para os clientes.")
    except BaseException as e:                                # noqa: BLE001  (inclusive SystemExit das etapas)
        msg = str(e) or e.__class__.__name__
        log(f"PAROU: {msg}")
        resultado.write_text(json.dumps({"ok": False, "erro": msg, "fim": _dt.datetime.now().isoformat(timespec="seconds")},
                                        ensure_ascii=False, indent=2), encoding="utf-8")
        raise
    finally:
        manter_acordado(False)


if __name__ == "__main__":
    main()
