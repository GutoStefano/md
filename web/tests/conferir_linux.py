"""Conferência do pacote da web para Linux, feita no Windows. Rode com o Python do app:  python web/tests/conferir_linux.py

NÃO substitui rodar num servidor Linux: confere só o que dá para saber sem ele.
- todo pacote fixado em web/requirements.txt existe para Python 3.12 em Linux ARM (Hetzner CAX) e x86;
- toda biblioteca que o código usa está em requirements.txt;
- nada específico do Windows roda ao carregar os módulos que a web usa;
- as rotas do app que só funcionam no Windows estão fechadas na web;
- nomes de arquivo citados no código batem com o disco, com maiúsculas e minúsculas (o Linux diferencia);
- os pacotes do sistema e as imagens do Docker existem para ARM.
Só lê informação pública (PyPI, Debian, Docker Hub). Não baixa nem instala nada.
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
UA = {"User-Agent": "mergedesk-conferencia-linux"}
falhas: list[str] = []
BIB_DA_DIST = {"PIL": "pillow", "pptx": "python-pptx", "starlette": "fastapi"}     # nome no import -> pacote em requirements.txt
SO_DO_WINDOWS = {"msvcrt", "winreg", "winsound", "_winapi"}


def conferir(nome: str, ok, info: str = "") -> None:
    print(("ok  " if ok else "FALHOU ") + nome + (f"  [{info}]" if info else ""), flush=True)
    if not ok:
        falhas.append(nome)


def baixar_json(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.loads(r.read())


def requisitos() -> dict[str, str]:
    out = {}
    for ln in (RAIZ / "web" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s#]+)", ln)
        if m:
            out[m.group(1).lower()] = m.group(2)
    return out


def serve_em(arquivos: list[str], maquina: str) -> list[str]:
    bons = []
    for f in arquivos:
        if not f.endswith(".whl"):
            continue
        nome = f[:-4]
        if nome.endswith("none-any"):
            bons.append(f)
            continue
        if maquina in nome and ("manylinux" in nome or "musllinux" not in nome and "linux" in nome):
            m = re.search(r"-(cp\d+|py3|py2\.py3)-(abi3|none|cp\d+)-", nome)
            if m and (m.group(1) == "cp312" or m.group(1).startswith("py3") or (m.group(2) == "abi3" and int(m.group(1)[2:]) <= 312)):
                bons.append(f)
    return bons


def pacotes() -> None:
    for pkg, ver in requisitos().items():
        try:
            d = baixar_json(f"https://pypi.org/pypi/{pkg}/{ver}/json")
        except urllib.error.HTTPError as e:
            conferir(f"pacote {pkg}=={ver} existe", False, f"PyPI respondeu {e.code}")
            continue
        arqs = [u["filename"] for u in d.get("urls", [])]
        para_arm, para_x86 = serve_em(arqs, "aarch64"), serve_em(arqs, "x86_64")
        conferir(f"pacote {pkg}=={ver} tem versão pronta para Linux ARM e x86", para_arm and para_x86, "" if para_arm and para_x86 else f"arm={len(para_arm)} x86={len(para_x86)}")


def modulos_python(*pastas: str) -> list[Path]:
    arqs = []
    for p in pastas:
        arqs += [f for f in (RAIZ / p).rglob("*.py") if "tests" not in f.parts and "__pycache__" not in f.parts]
    return arqs


def imports() -> None:
    std = set(sys.stdlib_module_names)
    req = requisitos()
    falta = {}
    for f in modulos_python("app", "web"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            nomes = []
            if isinstance(n, ast.Import):
                nomes = [a.name.split(".")[0] for a in n.names]
            elif isinstance(n, ast.ImportFrom) and not n.level and n.module:
                nomes = [n.module.split(".")[0]]
            for m in nomes:
                if m in std or m in ("app", "web"):
                    continue
                if BIB_DA_DIST.get(m, m).lower() not in req:
                    falta.setdefault(m, set()).add(f.name)
    conferir("toda biblioteca usada está em requirements.txt", not falta, str({k: sorted(v) for k, v in falta.items()}))


def _nivel_de_modulo(t: ast.Module):
    """O que roda ao carregar o arquivo: tudo fora de funções."""
    pilha = list(t.body)
    while pilha:
        n = pilha.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield n
        pilha.extend(ast.iter_child_nodes(n))


def windows_ao_carregar() -> None:
    ruins = []
    for f in modulos_python("app", "web"):
        t = ast.parse(f.read_text(encoding="utf-8"))
        for n in _nivel_de_modulo(t):
            if isinstance(n, ast.Import) and any(a.name.split(".")[0] in SO_DO_WINDOWS for a in n.names):
                ruins.append(f"{f.name}:{n.lineno} import")
            elif isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in SO_DO_WINDOWS:
                ruins.append(f"{f.name}:{n.lineno} import")
            elif isinstance(n, ast.Attribute) and n.attr in ("windll", "startfile", "WinDLL"):
                ruins.append(f"{f.name}:{n.lineno} {n.attr}")
    conferir("nada do Windows roda ao carregar os módulos", not ruins, str(ruins))


def rotas_so_windows() -> None:
    """Toda rota do app que chama algo só do Windows precisa estar na lista de rotas fechadas de tenant_main.py."""
    src = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
    t = ast.parse(src)
    fechadas = set(re.findall(r'"(/[^"]+)"', re.search(r"_BLOCK = \{(.*?)\}\n", (RAIZ / "web" / "tenant_main.py").read_text(encoding="utf-8"), re.S).group(1)))
    abertas = []
    for n in t.body:
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        rotas = [d.args[0].value for d in n.decorator_list if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ("get", "post") and d.args]
        corpo = ast.get_source_segment(src, n) or ""
        if rotas and re.search(r"os\.startfile|\"powershell\"|\"explorer\"|claude_cli\.(login|find_engine)", corpo):
            abertas += [r for r in rotas if r not in fechadas]
    conferir("rotas que só funcionam no Windows estão fechadas na web", not abertas, str(abertas))


def _existe_exato(rel: str) -> bool:
    atual = RAIZ
    for parte in rel.split("/"):
        if parte in ("", "."):
            continue
        if not atual.is_dir() or parte not in os.listdir(atual):
            return False
        atual = atual / parte
    return True


def nomes_de_arquivo() -> None:
    ruins = set()
    alvos = list((RAIZ / "app").glob("*.py")) + list((RAIZ / "templates").glob("*.html")) + list((RAIZ / "static").glob("*.js")) + list((RAIZ / "static").glob("*.css")) \
        + list((RAIZ / "web" / "static").glob("*")) + [RAIZ / "web" / "gateway.py"]
    rx = re.compile(r"""(?:^|["'(=\s])/?((?:static|assets|templates|web/static)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{2,5})(?=["'?)\s#])""")
    for f in alvos:
        if not f.is_file():
            continue
        for m in rx.finditer(f.read_text(encoding="utf-8", errors="replace")):
            rel = m.group(1)
            real = rel[len("web/static/"):] if False else rel
            if not _existe_exato(real) and not _existe_exato(real.replace("static/", "web/static/", 1)):
                ruins.add(f"{f.name}: {rel}")
    for f in (RAIZ / "app").glob("*.py"):
        for m in re.finditer(r"""(?:ASSETS_DIR|RESOURCE_DIR)\s*/\s*"([^"]+)"(?:\s*/\s*"([^"]+)")?(?:\s*/\s*"([^"]+)")?""", f.read_text(encoding="utf-8")):
            partes = [p for p in m.groups() if p]
            base = "assets/" if "ASSETS_DIR" in m.group(0) else ""
            rel = base + "/".join(partes)
            if not _existe_exato(rel) and "tesseract" not in rel and "*" not in rel and "icon" not in rel:
                ruins.add(f"{f.name}: {rel}")
    conferir("nomes de arquivo citados batem com o disco, com maiúsculas e minúsculas", not ruins, str(sorted(ruins))[:400])


def imagem() -> None:
    """O .dockerignore decide o que entra na imagem: confere o que precisa entrar e o que nunca pode."""
    regras = [x.strip() for x in (RAIZ / ".dockerignore").read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    for pasta in ("app/", "static/", "templates/", "assets/", "web/"):
        conferir(f".dockerignore deixa entrar {pasta}", "!" + pasta in regras)
    conferir(".dockerignore começa fechando tudo", regras[0] == "*")
    conferir(".dockerignore barra segredos e testes", "**/*.env" in regras and "web/tests/" in regras and "web/vps/" in regras)
    conferir("a política do Chromium é JSON válido e fecha arquivos locais", "file://*" in json.loads((RAIZ / "web" / "chromium-politica.json").read_text(encoding="utf-8"))["URLBlocklist"])
    docker = (RAIZ / "web" / "Dockerfile").read_text(encoding="utf-8")
    conferir("a imagem traz o rclone do backup", "rclone" in docker)
    conferir("a imagem para se houver segredo dentro", "-name '*.env'" in docker)


def scripts() -> None:
    docker = (RAIZ / "web" / "Dockerfile").read_text(encoding="utf-8")
    for sh in (RAIZ / "web").rglob("*.sh"):
        if "\r\n" in sh.read_text(encoding="utf-8") and sh.name not in docker:
            conferir(f"{sh.name} fica sem quebra de linha do Windows na imagem", False)
    conferir("os scripts da web não dependem de quebra de linha do Windows", True)
    for arq in re.findall(r"^COPY (\S+) \S+", docker, re.M):
        conferir(f"o Dockerfile copia {arq}, que existe", (RAIZ / arq).exists())


def sistema() -> None:
    docker = (RAIZ / "web" / "Dockerfile").read_text(encoding="utf-8")
    trecho = re.search(r"--no-install-recommends\s*\\?\s*(.*?)\\?\s*&&", docker, re.S).group(1)
    for pkg in trecho.split():
        if pkg == "\\":
            continue
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://packages.debian.org/trixie/arm64/{pkg}", headers=UA), timeout=30) as r:
                html = r.read().decode("utf-8", "replace")
            ok = f"Package: {pkg} " in html and "No such package" not in html
        except urllib.error.HTTPError as e:
            ok = False
            html = str(e.code)
        conferir(f"pacote do sistema {pkg} existe para ARM (Debian trixie)", ok, "" if ok else html[:80])
    for repo, tag in (("library/python", "3.12-slim"), ("library/caddy", "2")):
        d = baixar_json(f"https://hub.docker.com/v2/repositories/{repo}/tags/{tag}")
        arqs = {i.get("architecture") for i in d.get("images", [])}
        conferir(f"imagem {repo.split('/')[1]}:{tag} existe para ARM", "arm64" in arqs, str(sorted(a for a in arqs if a)))


def main() -> int:
    pacotes()
    imports()
    windows_ao_carregar()
    rotas_so_windows()
    nomes_de_arquivo()
    imagem()
    scripts()
    sistema()
    print("\nRESULTADO:", "tudo certo (isso não substitui rodar num Linux de verdade)" if not falhas else f"{len(falhas)} falhas")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
