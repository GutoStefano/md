# -*- coding: utf-8 -*-
"""Build PROTEGIDO do MergeDesk.exe (até a 1.9.41 se chamava BatisAnalyser.exe).

O código-fonte do projeto nunca é alterado: tudo acontece numa cópia em %LOCALAPPDATA%\\BatisAnalyser\\_build_src.
  1. copia app/, assets/, templates/, static/, batis_exe.py, mcp_server.py e version_info.txt;
  2. compila cada módulo de app/ (e o mcp_server) para código de máquina com o Nuitka (--module) e apaga os .py
     da cópia. O resultado de cada módulo fica em cache (pelo hash do arquivo): só recompila o que mudou;
  3. gera _sfa_deps.py com todos os imports dos módulos compilados (o PyInstaller não enxerga dentro de .pyd);
  4. ofusca os .js de static/ (javascript-obfuscator, opções conservadoras: nomes globais e textos preservados);
  5. empacota com o PyInstaller + bootloader próprio, com os mesmos parâmetros do build antigo.

Uso:  %LOCALAPPDATA%\\BatisAnalyser\\runtime\\python\\python.exe scripts\\build_protegido.py [--sem-nuitka] [--sem-js]
Ferramentas (já instaladas em %LOCALAPPDATA%\\BatisAnalyser\\_toolchain):
  py3127\\tools\\python.exe (Python 3.12.7 completo, com headers) + nuitka 2.7.16; compilador baixado pelo Nuitka em C:\\nkc;
  jsobf\\node_modules (javascript-obfuscator 4.1.1); Node portátil em C:\\nodert.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser"
SRC = LOCAL / "_build_src"
B = LOCAL / "_build"
TOOL = LOCAL / "_toolchain"
PYEXE = LOCAL / "runtime" / "python" / "python.exe"                 # Python do app (o que empacota)
PYBUILD = TOOL / "py3127" / "tools" / "python.exe"                  # mesmo 3.12.7, completo: compila com o Nuitka
PYD_CACHE = TOOL / "pyd_cache"
NODE_DIR = Path(os.environ.get("NODE_DIR", r"C:\nodert\node-v22.14.0-win-x64"))
OBF = TOOL / "jsobf" / "node_modules" / "javascript-obfuscator" / "bin" / "javascript-obfuscator"
NUITKA_VERSION = "2.7.16"
NO_COMPILE = {"__init__.py"}                                        # versão do app (lida pelo instalador)
JS_SKIP = set()                                                     # arquivos .js que não devem ser ofuscados

PYINSTALLER_ARGS = [
    "--onefile", "--noconsole", "--name", "MergeDesk", "--noconfirm", "--clean",
    "--icon", "{S}/assets/batis_icon.ico", "--version-file", "{S}/version_info.txt",
    "--distpath", "{B}/dist", "--workpath", "{B}/work", "--specpath", "{B}",
    "--add-data", "{S}/assets/PIM_Template.pptx;assets", "--add-data", "{S}/assets/Scorecard_Template.pptx;assets",
    "--add-data", "{S}/assets/ibge_receita_po.json;assets", "--add-data", "{S}/assets/cnae_classes.json;assets",
    "--add-data", "{S}/assets/cnae_subclasses.json;assets", "--add-data", "{S}/assets/rfb_municipios.json;assets",
    "--add-data", "{S}/assets/fonts;assets/fonts", "--add-data", "{S}/assets/brokers_base.json;assets",
    "--add-data", "{S}/assets/rais_base.json.gz;assets",
    "--add-data", "{S}/templates;templates", "--add-data", "{S}/static;static",
    "--hidden-import", "mcp_server", "--hidden-import", "mcp.server.stdio", "--hidden-import", "mcp.types",
    "--collect-submodules", "uvicorn", "--collect-data", "pptx",
    "--collect-all", "duckdb", "--collect-all", "pyarrow", "--collect-all", "pandas", "--collect-all", "rapidfuzz",
    "--hidden-import", "openpyxl", "--collect-submodules", "openpyxl",
    "--hidden-import", "cryptography.hazmat.primitives.asymmetric.ed25519", "--collect-submodules", "cryptography",
    "--collect-all", "webview", "--collect-all", "pythonnet", "--collect-all", "clr_loader",
    "--hidden-import", "bottle", "--hidden-import", "proxy_tools", "--hidden-import", "clr",
    "--hidden-import", "webview.platforms.edgechromium", "--hidden-import", "anthropic", "--hidden-import", "pytesseract",
    "--hidden-import", "pypdf", "--hidden-import", "_sfa_deps",
    "--exclude-module", "typer", "--exclude-module", "tkinter",
]
# o JS ofuscado: nomes globais e chaves de objetos preservados (os arquivos conversam entre si por eles)
OBF_OPTS = ["--compact", "true", "--identifier-names-generator", "hexadecimal", "--rename-globals", "false",
            "--string-array", "true", "--string-array-threshold", "0.6", "--string-array-encoding", "none",
            "--control-flow-flattening", "false", "--dead-code-injection", "false", "--self-defending", "false",
            "--transform-object-keys", "false", "--unicode-escape-sequence", "false", "--split-strings", "false",
            "--numbers-to-expressions", "false", "--simplify", "true", "--debug-protection", "false",
            "--disable-console-output", "false", "--target", "browser", "--source-map", "false"]


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def run(cmd, cwd=None, env=None):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"falhou: {' '.join(map(str, cmd[:4]))}…\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r


# ------------------------------------------------------------------ 1. cópia
def stage():
    if SRC.exists():
        shutil.rmtree(SRC)
    SRC.mkdir(parents=True)
    ign = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyd", "*.bak", "*.tmp")
    for d in ("app", "assets", "templates", "static"):
        shutil.copytree(ROOT / d, SRC / d, ignore=ign)
    for f in ("batis_exe.py", "mcp_server.py", "version_info.txt"):
        shutil.copy2(ROOT / f, SRC / f)
    log(f"cópia pronta em {SRC}")


# ------------------------------------------------------------------ 2. Nuitka
def _targets():
    t = [p for p in sorted((SRC / "app").glob("*.py")) if p.name not in NO_COMPILE]
    t.append(SRC / "mcp_server.py")
    return t


def _compile_one(py: Path) -> str:
    rel = py.relative_to(SRC).as_posix()
    digest = hashlib.sha256(py.read_bytes() + NUITKA_VERSION.encode() + rel.encode()).hexdigest()[:20]
    cached = PYD_CACHE / f"{rel.replace('/', '__')[:-3]}-{digest}.pyd"
    dst_dir = py.parent
    tag = ".cp312-win_amd64.pyd"
    if not cached.exists():
        out = LOCAL / "_nuitka_out" / py.stem
        if out.exists():
            shutil.rmtree(out)
        env = {**os.environ, "NUITKA_CACHE_DIR": r"C:\nkc"}
        run([PYBUILD, "-m", "nuitka", "--module", rel, f"--output-dir={out}", "--mingw64", "--remove-output",
             "--no-pyi-file", "--assume-yes-for-downloads", "--quiet"], cwd=SRC, env=env)
        built = next(out.glob(f"{py.stem}*.pyd"))
        PYD_CACHE.mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, cached)
        shutil.rmtree(out, ignore_errors=True)
        status = "compilado"
    else:
        status = "cache"
    shutil.copy2(cached, dst_dir / f"{py.stem}{tag}")
    return f"{rel}: {status}"


def compile_all(jobs=3):
    targets = _targets()
    log(f"compilando {len(targets)} módulos com o Nuitka (só os que mudaram; o resto vem do cache)…")
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        for msg in ex.map(_compile_one, targets):
            log("  " + msg)
    for py in targets:                                     # na cópia, só sobra o .pyd
        py.unlink()
    left = sorted(p.name for p in (SRC / "app").glob("*.py"))
    log(f"módulos .py que ficaram na cópia: {left}")


# ------------------------------------------------------------------ 3. dependências (PyInstaller não lê .pyd)
def write_deps():
    lines, seen = [], set()
    files = [p for p in sorted((ROOT / "app").glob("*.py"))] + [ROOT / "mcp_server.py"]
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8-sig"))
        pkg = "app" if f.parent.name == "app" else ""
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name == "app" or a.name.startswith("app.") or a.name == "mcp_server":
                        continue                       # módulos nossos já entram como hidden-import (sem expor nomes internos)
                    s = f"import {a.name}"
                    if s not in seen:
                        seen.add(s); lines.append(s)
            elif isinstance(n, ast.ImportFrom):
                mod = n.module or ""
                if n.level:
                    mod = pkg + ("." + mod if mod else "") if pkg else mod
                if not mod or mod == "__future__" or mod == "app" or mod.startswith("app.") or mod == "mcp_server":
                    continue
                for a in n.names:
                    if a.name == "*":
                        continue
                    s = f"from {mod} import {a.name}"
                    if s not in seen:
                        seen.add(s); lines.append(s)
    body = "\n".join("    try:\n        " + l + "\n    except Exception:\n        pass" for l in lines)
    (SRC / "_sfa_deps.py").write_text('"""Gerado pelo build: só serve para o PyInstaller achar as dependências dos módulos compilados."""\n\n\n'
                                      "def _deps():  # nunca é chamada\n" + body + "\n", encoding="utf-8")
    hidden = sorted({f"app.{p.stem}" for p in (ROOT / "app").glob("*.py") if p.name != "__init__.py"})
    log(f"_sfa_deps.py: {len(lines)} imports; {len(hidden)} módulos do app como hidden-import")
    return hidden


# ------------------------------------------------------------------ 4. JS
def obfuscate_js():
    env = {**os.environ, "PATH": str(NODE_DIR) + os.pathsep + os.environ.get("PATH", "")}
    node = NODE_DIR / "node.exe"
    for js in sorted((SRC / "static").glob("*.js")):
        if js.name in JS_SKIP:
            continue
        out = js.with_suffix(".obf.js")
        run([node, OBF, js, "--output", out, *OBF_OPTS], env=env)
        chk = subprocess.run([str(node), "--check", str(out)], capture_output=True, text=True)
        if chk.returncode != 0:
            raise RuntimeError(f"JS ofuscado inválido: {js.name}\n{chk.stderr}")
        before, after = js.stat().st_size, out.stat().st_size
        os.replace(out, js)
        log(f"  {js.name}: ofuscado ({before // 1024} KB -> {after // 1024} KB)")


# ------------------------------------------------------------------ 5. PyInstaller
def pyinstaller(hidden):
    run([PYEXE, ROOT / "scripts" / "sync_version_info.py"], cwd=ROOT)
    shutil.copy2(ROOT / "version_info.txt", SRC / "version_info.txt")
    run([PYEXE, ROOT / "scripts" / "usar_bootloader.py"], cwd=ROOT)
    args = [a.replace("{S}", str(SRC)).replace("{B}", str(B)) for a in PYINSTALLER_ARGS]
    for h in hidden:
        args += ["--hidden-import", h]
    log("empacotando com o PyInstaller…")
    run([PYEXE, "-m", "PyInstaller", *args, "batis_exe.py"], cwd=SRC)
    (ROOT / "dist").mkdir(exist_ok=True)
    shutil.copy2(B / "dist" / "MergeDesk.exe", ROOT / "dist" / "MergeDesk.exe")
    if "--sem-assinar" not in sys.argv and os.environ.get("SFA_SEM_ASSINAR") != "1":
        log("assinando com o certificado da empresa (SimplySign precisa estar conectado)…")
        sys.path.insert(0, str(ROOT / "scripts"))
        import assinar
        if not assinar.cert_ok():
            raise SystemExit("Certificado indisponível: conecte o SimplySign Desktop (código do app do celular) e rode o build de novo.")
        assinar.sign(ROOT / "dist" / "MergeDesk.exe")
    log(f"pronto: {ROOT / 'dist' / 'MergeDesk.exe'} ({(ROOT / 'dist' / 'MergeDesk.exe').stat().st_size / 1e6:.1f} MB)")


def main():
    t0 = time.time()
    stage()
    if "--sem-nuitka" not in sys.argv:
        compile_all()
    hidden = write_deps()
    if "--sem-js" not in sys.argv:
        log("ofuscando o JavaScript…")
        obfuscate_js()
    pyinstaller(hidden)
    log(f"build protegido concluído em {(time.time() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()
