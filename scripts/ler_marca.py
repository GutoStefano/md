# -*- coding: utf-8 -*-
"""Lê a marca d'água invisível de relatórios gerados pelo MergeDesk (PPTX, XLSX, PDF, HTML).

Uso:  python scripts/ler_marca.py <arquivo ou pasta> [...]

Cada arquivo gerado pelo app leva um identificador SFA1-<chave>-<computador>-<AAMMDDhhmm>.
Para saber de qual cliente veio: cole o identificador na busca do painel admin
(https://api.mergedesk.com.br/admin). O painel compara com o hash de cada chave de licença.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import marca  # noqa: E402

EXTS = {".pptx", ".xlsx", ".docx", ".pdf", ".html", ".htm"}


def main(args):
    if not args:
        print(__doc__)
        return 1
    files = []
    for a in args:
        p = Path(a)
        files += sorted(x for x in p.rglob("*") if x.suffix.lower() in EXTS) if p.is_dir() else [p]
    for f in files:
        m = marca.read(f)
        if m:
            _, k, pc, quando = m.split("-")
            print(f"{f.name}\n  marca: {m}\n  licença (hash): {k} · computador: {pc} · gerado em {quando[4:6]}/{quando[2:4]}/20{quando[:2]} {quando[6:8]}:{quando[8:]}")
        else:
            print(f"{f.name}\n  sem marca do MergeDesk (arquivo de versão antiga, editado ou de outra origem)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
