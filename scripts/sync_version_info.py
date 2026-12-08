# -*- coding: utf-8 -*-
"""Copia app.__version__ para version_info.txt (versão mostrada em Propriedades do .exe). Chamado pelo build_exe.bat."""
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
ver = re.search(r'__version__\s*=\s*"([^"]+)"', (root / "app" / "__init__.py").read_text(encoding="utf-8")).group(1)
nums = (re.findall(r"\d+", ver) + ["0"] * 4)[:4]
p = root / "version_info.txt"
s = p.read_text(encoding="utf-8")
s = re.sub(r"filevers=\([^)]*\)", f"filevers=({', '.join(nums)})", s)
s = re.sub(r"prodvers=\([^)]*\)", f"prodvers=({', '.join(nums)})", s)
s = re.sub(r"StringStruct\('(FileVersion|ProductVersion)', '[^']*'\)", lambda m: f"StringStruct('{m.group(1)}', '{'.'.join(nums)}')", s)
p.write_text(s, encoding="utf-8")
print("version_info.txt ->", ".".join(nums))
