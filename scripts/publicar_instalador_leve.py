# -*- coding: utf-8 -*-
"""Publica o INSTALADOR LEVE (dist/MergeDesk_Instalador.exe) no servidor: passa a ser o que
https://api.mergedesk.com.br/instalador entrega (o site baixa daí). O instalador completo continua em /instalador/completo.

Só rode quando o instalador leve mudar (installer/MergeDesk_Instalador.iss). Publicar o mesmo arquivo de novo não faz mal,
mas trocar o arquivo zera a reputação que ele acumulou no SmartScreen e no Chrome.
Uso:  python scripts/publicar_instalador_leve.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publicar_versao import ROOT, defender_ok, publish  # noqa: E402

if __name__ == "__main__":
    f = ROOT / "dist" / "MergeDesk_Instalador.exe"
    if not f.exists():
        raise SystemExit(f"Falta {f}. Rode scripts\\build_instalador_leve.bat antes.")
    defender_ok(f)
    m = publish("leve", f)
    print(f"ok {f.name}: {m['size'] / 1e6:.1f} MB · sha256 {m['sha256'][:16]}…")
