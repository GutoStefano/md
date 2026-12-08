# -*- coding: utf-8 -*-
"""Instala no PyInstaller do runtime o lançador (bootloader) compilado por nós (scripts/bootloader-<versão>).

O lançador que vem no pip é idêntico em milhares de programas (inclusive malware), então antivírus
costumam acusar falso positivo. Compilamos o nosso a partir do código-fonte oficial do PyInstaller
(MinGW-w64 da WinLibs; ver o README da pasta). Só troca se a versão do PyInstaller for a mesma do
lançador guardado: com outra versão, o build para e pede para recompilar."""
import hashlib
import shutil
import sys
from pathlib import Path

import PyInstaller

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "scripts" / f"bootloader-{PyInstaller.__version__}"
DST = Path(PyInstaller.__file__).parent / "bootloader" / "Windows-64bit-intel"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


if not SRC.is_dir():
    sys.exit(f"ERRO: não há lançador compilado para o PyInstaller {PyInstaller.__version__} em {SRC}. "
             "Recompile (scripts/bootloader-*/README.txt) antes de gerar o app.")
for name in ("run.exe", "runw.exe"):
    s, d = SRC / name, DST / name
    if not d.exists() or sha(s) != sha(d):
        shutil.copy2(s, d)
        print(f"lançador próprio instalado: {name}")
print(f"ok: lançador próprio do PyInstaller {PyInstaller.__version__}")
