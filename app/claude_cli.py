"""Drive the local Claude Code engine (claude.exe) headlessly.

Auth uses the engine's own login (`claude auth login`, browser OAuth) - the user
never copies a token. Status is checked with `claude auth status` (no model call,
so it is cheap to poll). Analysis runs with `claude -p` (streaming).
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import config
from .prompts import build_schema, get_mcp_prompt

ANALYSIS_FILENAME = "analysis.json"
ALLOWED_TOOLS = ["Read", "Glob", "Grep", "WebSearch", "WebFetch", "Write"]
ANALYSIS_TIMEOUT_S = 900          # hard cap (15 min) — for fast Opus, use API mode


# --------------------------------------------------------------------------- #
# locate the engine
# --------------------------------------------------------------------------- #
def _version_key(path: str):
    m = re.search(r"claude-code[\\/](\d+)\.(\d+)\.(\d+)", path)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def _is_desktop_app(path: str) -> bool:
    """O app Claude Desktop (Electron, em WindowsApps\\Claude_*\\app) também se chama claude.exe,
    mas NÃO é o motor de linha de comando: rodá-lo abre o aplicativo e falha com erros de cache."""
    p = str(path).replace("/", "\\").lower()
    return "\\windowsapps\\claude_" in p and "claude-code" not in p


def is_managed_path(path: str) -> bool:
    """Caminho de uma versão que o Claude Desktop instala e atualiza sozinho
    (...\\Claude\\claude-code\\<versão>\\...). Esse caminho nunca é fixado: a cada atualização
    surge uma pasta nova, então a detecção automática escolhe sempre a versão mais nova."""
    p = str(path or "").replace("/", "\\").lower()
    return "\\claude\\claude-code\\" in p


def find_engine(ignore_override: bool = False) -> str | None:
    override = "" if ignore_override else (config.load_config().get("engine_path") or "").strip()
    # só um caminho PERSONALIZADO (fora das pastas do Claude Desktop) tem prioridade
    if (override and not is_managed_path(override) and Path(override).exists()
            and not _is_desktop_app(override)):
        return override
    patterns = []
    appdata = os.environ.get("APPDATA")
    local = os.environ.get("LOCALAPPDATA")
    roots = []
    if appdata:
        roots.append(Path(appdata) / "Claude" / "claude-code")
    if local:
        roots.append(Path(local) / "Packages" / "Claude_*" / "LocalCache" / "Roaming" / "Claude" / "claude-code")
    for root in roots:
        patterns.append(str(root / "*" / "claude.exe"))             # versões antigas: claude-code\<versão>\claude.exe
        patterns.append(str(root / "*" / "*" / "claude.exe"))       # versões novas:   claude-code\<versão>\<hash>\claude.exe
    found: list[str] = []
    for pat in patterns:
        found.extend(glob.glob(pat))
    w = shutil.which("claude")
    if w and not _is_desktop_app(w):
        found.append(w)
    found = [f for f in found if not _is_desktop_app(f)]
    if not found:
        return None
    found.sort(key=_version_key, reverse=True)
    return found[0]


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


# --------------------------------------------------------------------------- #
# shell detection — Claude Code on Windows needs Git Bash or PowerShell 7.
# We hunt for one anywhere (incl. a copy we may bundle/provision next to the app)
# and point the engine at it via CLAUDE_CODE_GIT_BASH_PATH, so a partner who has
# Git installed (even off-PATH) just works.
# --------------------------------------------------------------------------- #
def find_bash() -> str | None:
    p = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if p and Path(p).exists():
        return p
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pfx = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    cands = [
        # a shell we provision alongside the app (see config.DATA_DIR / 'shell')
        str(config.DATA_DIR / "shell" / "bin" / "bash.exe"),
        rf"{pf}\Git\bin\bash.exe", rf"{pf}\Git\usr\bin\bash.exe",
        rf"{pfx}\Git\bin\bash.exe",
        rf"{local}\Programs\Git\bin\bash.exe",
    ]
    for c in cands:
        if c and Path(c).exists():
            return c
    return shutil.which("bash")


def find_pwsh() -> str | None:
    w = shutil.which("pwsh")
    if w:
        return w
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    c = Path(pf) / "PowerShell" / "7" / "pwsh.exe"
    return str(c) if c.exists() else None


def shell_path() -> str | None:
    """Path to a shell Claude Code accepts (bash preferred, else pwsh)."""
    return find_bash() or find_pwsh()


def ensure_shell() -> str:
    """Provision a portable Git Bash into DATA_DIR/shell so partners need to
    install nothing besides MergeDesk. Returns the bash.exe path; raises on
    failure. No-op (returns existing) if a shell is already present."""
    existing = find_bash()
    if existing:
        return existing
    import tempfile
    import urllib.request

    dest = config.DATA_DIR / "shell"
    dest.mkdir(parents=True, exist_ok=True)
    hdr = {"User-Agent": "MergeDesk"}

    # latest PortableGit 64-bit self-extracting archive (official Git for Windows)
    api = "https://api.github.com/repos/git-for-windows/git/releases/latest"
    rel = json.loads(urllib.request.urlopen(
        urllib.request.Request(api, headers=hdr), timeout=30).read().decode("utf-8"))
    url = next((a["browser_download_url"] for a in rel.get("assets", [])
               if a.get("name", "").startswith("PortableGit-")
               and a.get("name", "").endswith("-64-bit.7z.exe")), None)
    if not url:
        raise RuntimeError("pacote do Git portátil não encontrado.")

    sfx = Path(tempfile.gettempdir()) / "MergeDeskPortableGit.7z.exe"
    with urllib.request.urlopen(urllib.request.Request(url, headers=hdr),
                                timeout=180) as r, open(sfx, "wb") as f:
        shutil.copyfileobj(r, f)

    # self-extract silently (7-Zip SFX flags)
    subprocess.run([str(sfx), f"-o{dest}", "-y"], timeout=420,
                   creationflags=_no_window())
    try:
        sfx.unlink()
    except Exception:
        pass
    bash = dest / "bin" / "bash.exe"
    if not bash.exists():
        raise RuntimeError("a extração do shell não produziu o bash.exe.")
    return str(bash)


def _run_env() -> dict:
    """Env for engine calls: rely on the engine's own OAuth login (auth login).
    Strip any stray API key / bad token so they can't hijack auth."""
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    env["CLAUDE_CODE_ENTRYPOINT"] = "mergedesk"
    # make the engine find a shell even if it is installed off-PATH
    bash = find_bash()
    if bash and not env.get("CLAUDE_CODE_GIT_BASH_PATH"):
        env["CLAUDE_CODE_GIT_BASH_PATH"] = bash
    return env


# --------------------------------------------------------------------------- #
# auth (cheap - no model call)
# --------------------------------------------------------------------------- #
def probe(engine: str | None = None) -> dict:
    engine = engine or find_engine()
    if not engine:
        return {"found": False, "logged_in": False, "engine": None,
                "detail": "Claude Code não encontrado (instale/abra o app do Claude Desktop)."}
    try:
        proc = subprocess.run([engine, "auth", "status"], input="",
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=_run_env(), timeout=30,
                              creationflags=_no_window())
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        logged = False
        try:
            logged = bool(json.loads(proc.stdout.strip()).get("loggedIn"))
        except Exception:
            m = re.search(r'logged\s*in"?\s*[:=]?\s*(true|yes)', out, re.I)
            logged = bool(m) and "not logged" not in out.lower()
        m = re.search(r"claude-code[\\/]([\d.]+)", engine)
        has_shell = bool(shell_path())
        if not has_shell:
            detail = ("Falta um shell (Git Bash ou PowerShell 7) que o Claude Code exige "
                      "no Windows. Clique em Conectar para instalar automaticamente.")
        else:
            detail = "" if logged else "Não conectado. Clique em Conectar minha conta."
        return {"found": True, "logged_in": logged, "engine": engine,
                "version": m.group(1) if m else "", "shell": has_shell,
                "detail": detail}
    except subprocess.TimeoutExpired:
        return {"found": True, "logged_in": False, "engine": engine,
                "detail": "Tempo esgotado ao verificar o motor."}
    except Exception as e:  # noqa: BLE001
        return {"found": True, "logged_in": False, "engine": engine,
                "detail": f"Falha ao verificar: {e}"}


def login_command(engine: str | None = None) -> list[str]:
    """Command to sign in (browser OAuth, no token to copy)."""
    engine = engine or find_engine()
    return [engine, "auth", "login"] if engine else []


# --------------------------------------------------------------------------- #
# in-app login (no cmd window): we drive `auth login`, capture the auth URL,
# and feed the pasted code back over stdin from a normal field in the app UI.
# --------------------------------------------------------------------------- #
_login: dict = {"proc": None, "buf": [], "url": None}


def login_start() -> dict:
    """Start the OAuth login and return the auth URL. The engine opens the
    browser itself; the user then pastes the code via login_submit()."""
    engine = find_engine()
    if not engine:
        raise RuntimeError("Claude Code não encontrado. Instale/abra o app do Claude Desktop.")
    # make sure the Windows shell the engine needs exists (downloads once if missing)
    if not shell_path():
        ensure_shell()
    login_cancel()  # drop any half-finished attempt

    proc = subprocess.Popen(
        [engine, "auth", "login", "--claudeai"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", env=_run_env(),
        bufsize=1, creationflags=_no_window())
    _login.update({"proc": proc, "buf": [], "url": None})

    def reader():
        for ln in proc.stdout:
            _login["buf"].append(ln)
            if not _login["url"]:
                m = re.search(r"https://\S+/oauth/authorize\S+", ln)
                if m:
                    _login["url"] = m.group(0)
    threading.Thread(target=reader, daemon=True).start()

    for _ in range(75):  # wait up to ~15s for the URL to appear
        if _login["url"] or proc.poll() is not None:
            break
        time.sleep(0.2)
    if not _login["url"]:
        tail = "".join(_login["buf"])[-300:]
        login_cancel()
        raise RuntimeError("Não consegui iniciar o login do Claude. " + tail)
    return {"url": _login["url"]}


def login_open() -> bool:
    """Open the captured auth URL in the default browser (fallback button)."""
    url = _login.get("url")
    if not url:
        return False
    try:
        os.startfile(url)  # noqa: S606 (our own generated OAuth URL)
        return True
    except Exception:  # noqa: BLE001
        return False


def login_submit(code: str) -> dict:
    """Feed the pasted code to the waiting `auth login` process and confirm."""
    proc = _login.get("proc")
    if not proc or proc.poll() is not None:
        raise RuntimeError("A sessão de login expirou. Clique em Conectar de novo.")
    code = (code or "").strip()
    if not code:
        raise RuntimeError("Cole o código que apareceu no navegador.")
    try:
        proc.stdin.write(code + "\n")
        proc.stdin.flush()
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Falha ao enviar o código: {e}")
    try:
        proc.wait(timeout=45)
    except Exception:  # noqa: BLE001
        pass
    if probe().get("logged_in"):
        login_cancel()
        return {"ok": True}
    tail = "".join(_login["buf"])[-300:]
    raise RuntimeError("O código não foi aceito. Confira se copiou o código inteiro "
                       "e tente novamente. " + tail)


def login_cancel() -> None:
    proc = _login.get("proc")
    if proc and proc.poll() is None:
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
    _login["proc"] = None


# --------------------------------------------------------------------------- #
# analysis
# --------------------------------------------------------------------------- #
def _last_json(text: str) -> dict | None:
    for line in reversed([l for l in text.splitlines() if l.strip()]):
        s = line.strip()
        if s.startswith("{"):
            try:
                return json.loads(s)
            except Exception:
                continue
    m = re.findall(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m[-1])
        except Exception:
            return None
    return None


def _build_prompt(file_names: list[str]) -> str:
    schema = json.dumps(build_schema(), ensure_ascii=False)
    files = "\n".join(f"  - {n}" for n in file_names)
    rules = get_mcp_prompt()
    return (
        f"{rules}\n\n"
        "====================== EXECUÇÃO (modo automático, EFICIENTE) ======================\n"
        f"Os arquivos da empresa-alvo estão NESTA pasta de trabalho:\n{files}\n"
        "REGRAS DE EFICIÊNCIA (CRÍTICAS — seja rápido como uma resposta de chat):\n"
        "- NÃO use subagentes. Trabalhe você mesmo, direto.\n"
        "- NÃO escreva raciocínio longo nem rascunhos. Vá direto à resposta.\n"
        "- WebSearch: NO MÁXIMO 1 busca rápida, e SOMENTE se faltar contexto de mercado. "
        "Se o CIM e seu conhecimento já bastam, faça 0 buscas.\n"
        "- O Scorecard é sobre a EMPRESA (vem do CIM); dados de mercado são complemento.\n"
        "- Seja DENSO e CURTO: cada justificativa em 1 a 2 frases; cada bloco do PIM com "
        "no máximo 3-4 bullets curtos. Densidade > volume.\n"
        "- ESCREVA O ARQUIVO UMA ÚNICA VEZ, já completo, e ENCERRE imediatamente. NÃO releia "
        "o arquivo, NÃO reescreva, NÃO verifique. Uma passada só.\n\n"
        "Passos:\n"
        "1) Leia o arquivo de dados com Read (uma única vez).\n"
        "2) No máximo 1 busca rápida de mercado (ou nenhuma).\n"
        f"3) Use Write UMA vez para salvar '{ANALYSIS_FILENAME}' contendo APENAS um JSON "
        f"válido conforme este JSON Schema (sem texto fora do JSON):\n{schema}\n"
        f"Depois de escrever '{ANALYSIS_FILENAME}', ENCERRE. Não responda em texto solto."
    )


# Métricas da última execução do motor (custo/tokens/duração), lidas pelos
# callers p/ gravar no sidecar — alimenta o dashboard (aba Início).
LAST_RUN: dict = {}


class CanceledError(RuntimeError):
    """Raised inside a job thread when the user cancels the run."""


# Cancelamento: cada job roda em sua própria thread e chama _engine_run, que
# registra seu subprocesso aqui pela thread. cancel_thread() mata o subprocesso.
_PROC_BY_THREAD: dict[int, "subprocess.Popen"] = {}
_CANCELED_THREADS: set[int] = set()
_PROC_LOCK = threading.Lock()


def cancel_thread(ident: int) -> bool:
    """Sinaliza cancelamento p/ a thread e mata seu subprocesso, se houver."""
    with _PROC_LOCK:
        _CANCELED_THREADS.add(ident)
        p = _PROC_BY_THREAD.get(ident)
    if p is not None and p.poll() is None:
        try:
            p.kill()
        except Exception:
            pass
    return True


def _thread_canceled(ident: int) -> bool:
    with _PROC_LOCK:
        return ident in _CANCELED_THREADS


def _clear_thread(ident: int) -> None:
    with _PROC_LOCK:
        _CANCELED_THREADS.discard(ident)
        _PROC_BY_THREAD.pop(ident, None)


def is_canceled() -> bool:
    """True se a thread atual foi cancelada (checagem cooperativa p/ o modo API)."""
    return _thread_canceled(threading.get_ident())


def _locate_output(workdir: str, out_filename: str, start_ts: float) -> Path | None:
    """Find the file the engine was asked to Write. Newer Claude Code builds may
    drop it in their OWN scratchpad (``%TEMP%\\claude\\...\\scratchpad\\``) or a
    subfolder instead of the workdir. Returns the newest match created by THIS run
    (mtime >= start), preferring the workdir copy. Pure/testable (no subprocess)."""
    direct = Path(workdir) / out_filename
    if direct.exists():
        return direct
    import tempfile
    cands = list(Path(workdir).rglob(out_filename))
    scratch = Path(tempfile.gettempdir()) / "claude"
    if scratch.exists():
        try:
            cands += list(scratch.rglob(out_filename))
        except Exception:  # noqa: BLE001
            pass
    cands = [p for p in cands if p.is_file() and p.stat().st_mtime >= start_ts - 5]
    if cands:
        return max(cands, key=lambda p: p.stat().st_mtime)
    return None


class _TransientAuthError(RuntimeError):
    """Token OAuth do motor sendo renovado por outro processo do Claude (ex.: o app
    Claude aberto ao mesmo tempo). Passa sozinho em segundos — vale tentar de novo."""


_TRANSIENT_AUTH = ("failed to refresh oauth token", "is refreshing it", "exited mid-refresh")


def _engine_run(workdir: str, prompt: str, out_filename: str, prog, **kw):
    """Roda o motor e, se o login estiver sendo renovado por outro processo do Claude,
    espera e tenta de novo (até 3 vezes) antes de mostrar erro."""
    waits = (15, 30, 45)
    for attempt in range(len(waits) + 1):
        try:
            return _engine_run_once(workdir, prompt, out_filename, prog, **kw)
        except _TransientAuthError:
            if attempt == len(waits):
                raise RuntimeError("O login do Claude está sendo renovado por outro programa do Claude "
                                   "aberto neste computador. Feche os outros apps/janelas do Claude ou "
                                   "aguarde 1 minuto e clique em Tentar de novo.")
            w = waits[attempt]
            for left in range(w, 0, -1):
                if is_canceled():
                    raise CanceledError("Análise cancelada.")
                prog.stage("Renovando o login do Claude…", 4, 10,
                           f"tentando de novo em {left}s (tentativa {attempt + 2} de {len(waits) + 1})")
                time.sleep(1)


def _engine_run_once(workdir: str, prompt: str, out_filename: str, prog, *,
                     timeout: int = ANALYSIS_TIMEOUT_S, write_label: str = "Escrevendo…",
                     effort: str = "low"):
    """Run the headless engine on `prompt`; the model should Write `out_filename`
    into `workdir`. Returns (file_text_or_None, last_result, searches). Raises on
    timeout / not-logged-in / rate-limit / engine error.

    Speed levers (this is what makes it fast, close to the chat):
    - --effort low: little/no extended thinking (the old 80k-token sink).
    - --disallowedTools Task: NO subagents (they were fanning out 10+ searches).
    """
    engine = find_engine()
    if not engine:
        raise RuntimeError("Claude Code não encontrado nesta máquina.")

    cmd = [engine, "-p", prompt,
           "--output-format", "stream-json", "--verbose",
           "--permission-mode", "bypassPermissions",
           "--effort", effort,
           "--allowedTools", *ALLOWED_TOOLS,
           "--disallowedTools", "Task",
           "--add-dir", workdir]

    log_path = config.OUTPUTS_DIR / "_last_run.log"
    config.ensure_dirs()
    log = open(log_path, "w", encoding="utf-8", errors="replace")

    proc = subprocess.Popen(
        cmd, cwd=workdir, env=_run_env(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8", errors="replace", bufsize=1, creationflags=_no_window())

    ident = threading.get_ident()
    with _PROC_LOCK:
        _PROC_BY_THREAD[ident] = proc

    stderr_lines: list[str] = []
    threading.Thread(target=lambda: [stderr_lines.append(l) for l in proc.stderr],
                     daemon=True).start()

    state = {"killed": False, "canceled": False, "start": time.time()}
    def _watchdog():
        while proc.poll() is None:
            el = time.time() - state["start"]
            if _thread_canceled(ident):
                state["canceled"] = True
                proc.kill()
                return
            if el > timeout:
                state["killed"] = True
                proc.kill()
                return
            prog.note(f"em andamento… {int(el)}s")
            time.sleep(2)
    threading.Thread(target=_watchdog, daemon=True).start()

    prog.stage("Iniciando o motor do Claude…", 4, 10)
    last_result, is_error, searches = "", False, 0
    cost_usd, in_tok, out_tok, dur_ms = None, None, None, None
    for line in proc.stdout:
        log.write(line)
        log.flush()
        s = line.strip()
        if not s:
            continue
        try:
            evt = json.loads(s)
        except Exception:
            continue
        if evt.get("type") == "assistant":
            for b in evt.get("message", {}).get("content", []):
                if b.get("type") == "tool_use":
                    n = b.get("name", "")
                    if n in ("WebSearch", "WebFetch"):
                        searches += 1
                        q = (b.get("input", {}) or {}).get("query", "")
                        pct = min(24 + searches * 6, 70)
                        prog.stage("Pesquisando o mercado…", pct, min(pct + 5, 74),
                                   (q or "")[:80])
                    elif n == "Read":
                        prog.stage("Lendo os arquivos…", 12, 22)
                    elif n == "Write":
                        prog.stage(write_label, 90, 95)
                elif b.get("type") == "text" and b.get("text", "").strip():
                    prog.stage("Compondo o conteúdo…", 74, 88, b["text"][:80])
        elif evt.get("type") == "result":
            last_result = evt.get("result", "") or ""
            is_error = bool(evt.get("is_error"))
            if evt.get("total_cost_usd") is not None:
                cost_usd = evt.get("total_cost_usd")
            u = evt.get("usage") or {}
            in_tok = u.get("input_tokens", in_tok)
            out_tok = u.get("output_tokens", out_tok)
            dur_ms = evt.get("duration_ms", dur_ms)

    try:
        proc.wait(timeout=30)
    except Exception:
        proc.kill()
    log.close()
    _clear_thread(ident)
    stderr = "".join(stderr_lines)
    low = (last_result + stderr).lower()

    if state["canceled"] or _thread_canceled(ident):
        raise CanceledError("Análise cancelada.")

    LAST_RUN.clear()
    LAST_RUN.update({
        "cost_usd": cost_usd,
        "input_tokens": in_tok, "output_tokens": out_tok,
        "tokens": ((in_tok or 0) + (out_tok or 0)) or None,
        "duration_s": round((dur_ms / 1000) if dur_ms else (time.time() - state["start"])),
        "searches": searches,
    })

    if state["killed"]:
        raise RuntimeError(f"O processo passou de {timeout // 60} min e foi interrompido. "
                           "Tente de novo (ou um escopo menor).")
    if any(t in low for t in _TRANSIENT_AUTH):
        raise _TransientAuthError(last_result[:240] or stderr[:240])
    if "not logged in" in low or ("login" in low and is_error):
        raise RuntimeError("O Claude não está conectado. Vá em Configurações → Conectar.")
    if is_error and any(w in low for w in ("limit", "rate", "usage", "quota", "exceed")):
        raise RuntimeError("Limite de uso do seu plano Claude (Pro) atingido — a janela "
                           "de 5h se esgotou. Aguarde a renovação para rodar de novo.")
    if is_error or "api error" in low:
        raise RuntimeError(f"O Claude retornou um erro: {last_result[:240] or stderr[:240]}")

    # Engines novos (Claude Code recente) podem gravar no PRÓPRIO scratchpad
    # (%TEMP%\claude\...\scratchpad\<arquivo>) em vez do workdir — _locate_output cobre.
    out_file = _locate_output(workdir, out_filename, state["start"])
    file_text = (out_file.read_text(encoding="utf-8", errors="replace")
                 if out_file and out_file.exists() else None)
    return file_text, last_result, searches


def run_analysis(workdir: str, file_names: list[str], prog) -> dict:
    # Pre-extract everything to one small text file so the engine reads that
    # (fast, few tokens) instead of rendering large PDFs via the Read tool.
    prog.stage("Preparando os arquivos…", 6, 11)
    prompt_files = file_names
    scanned = False
    try:
        from .extract import extract_text
        paths = [os.path.join(workdir, n) for n in file_names]
        text = extract_text(paths)
        (Path(workdir) / "dados_empresa.txt").write_text(
            text, encoding="utf-8", errors="replace")
        prompt_files = ["dados_empresa.txt"]
        # PDF/imagem ESCANEADO: a extração vem pobre. Inclui os ORIGINAIS p/ o motor
        # ler por VISÃO (o Claude lê PDF/imagem nativamente — pega até tabelas).
        visual = [n for n in file_names
                  if n.lower().endswith((".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"))]
        if visual and len(re.sub(r"\s+", "", text or "")) < max(700, 350 * len(file_names)):
            scanned = True
            prompt_files = ["dados_empresa.txt"] + visual
    except Exception:
        pass  # fall back to letting the engine read the raw files

    prompt = _build_prompt(prompt_files)
    if scanned:
        prompt = ("ATENÇÃO: o texto extraído está escasso — os arquivos são provavelmente "
                  "ESCANEADOS (imagem). LEIA OS ARQUIVOS ORIGINAIS (PDF/imagens) desta pasta "
                  "com o Read (visão) para extrair TODOS os dados, inclusive tabelas "
                  "financeiras, antes de preencher a análise.\n\n") + prompt
    file_text, last_result, searches = _engine_run(
        workdir, prompt, ANALYSIS_FILENAME, prog,
        timeout=900, write_label="Escrevendo a análise…")

    try:
        analysis = json.loads(file_text) if file_text else _last_json(last_result)
    except Exception:
        analysis = _last_json(file_text or "") or _last_json(last_result)
    if not analysis:
        raise RuntimeError("A análise não gerou o JSON esperado. "
                           f"Detalhe: {(last_result or '')[:240] or 'sem saída'}")
    m = analysis.setdefault("_meta", {})
    m["web_searches"] = searches
    m["cost_usd"] = LAST_RUN.get("cost_usd")
    m["tokens"] = LAST_RUN.get("tokens")
    m["duration_s"] = LAST_RUN.get("duration_s")
    return analysis
