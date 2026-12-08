"""MergeDesk.exe (até a 1.9.41: BatisAnalyser.exe) - dual entry point.

- Double-clicked (no args)  -> DESKTOP APP: starts the local web server and opens
  it in a clean, chromeless window (Edge/Chrome "app mode"). The brain runs via
  the local Claude Code engine (the user's subscription) - no paid API.
- `MergeDesk.exe serve`  -> MCP connector over stdio (optional, for driving
  it from inside the Claude Desktop chat instead of the standalone app).
"""
from __future__ import annotations

import os
import shutil
import socket
import sys
import time
import threading
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# --------------------------------------------------------------------------- #
# desktop app mode
# --------------------------------------------------------------------------- #
def _free_port(preferred: int = 8765) -> int:
    # Insiste na porta preferida por alguns segundos: num restart de atualização a
    # porta antiga leva ~2-4s p/ liberar. Só então cai p/ uma porta aleatória.
    deadline = time.time() + 6
    while time.time() < deadline:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", preferred))
            s.close()
            return preferred
        except OSError:
            time.sleep(0.4)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
        s.close()
        return p
    except OSError:
        return preferred


def _wait_http(url: str, timeout: float = 90.0) -> bool:
    """Wait until the server actually answers an HTTP request (not just opens
    the socket) so the window never loads into a 'connection refused'."""
    import urllib.request
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def _find_browser() -> str | None:
    import shutil
    # 1) registro (App Paths) — acha o Edge/Chrome em qualquer lugar
    try:
        import winreg
        for exe in ("msedge.exe", "chrome.exe"):
            key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(root, key) as k:
                        val, _ = winreg.QueryValueEx(k, None)
                        if val and Path(val.strip('"')).exists():
                            return val.strip('"')
                except OSError:
                    continue
    except Exception:
        pass
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pfx = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    for p in (
        rf"{pf}\Microsoft\Edge\Application\msedge.exe",
        rf"{pfx}\Microsoft\Edge\Application\msedge.exe",
        rf"{pf}\Google\Chrome\Application\chrome.exe",
        rf"{pfx}\Google\Chrome\Application\chrome.exe",
        rf"{local}\Google\Chrome\Application\chrome.exe",
    ):
        if p and Path(p).exists():
            return p
    for exe in ("msedge", "chrome"):
        w = shutil.which(exe)
        if w:
            return w
    return None


def _open_window(url: str) -> None:
    """Open `url` as a chromeless app window; block until it is closed."""
    import subprocess
    import tempfile
    browser = _find_browser()
    if browser:
        # unique profile per launch -> Edge always spawns its OWN process that we
        # can wait on (a shared profile would be reused by an existing window and
        # return immediately, causing the app to exit).
        profile = os.path.join(tempfile.gettempdir(), "MergeDeskApp", str(os.getpid()))
        try:
            subprocess.run([browser, f"--app={url}", f"--user-data-dir={profile}",
                            "--no-first-run", "--no-default-browser-check",
                            "--window-size=1180,820"])
            return
        except Exception:
            pass
    # fallback: default browser, then idle so the server keeps running
    import webbrowser
    webbrowser.open(url)
    while True:
        time.sleep(3600)


def _ensure_shortcut(target: str) -> None:
    """Create/refresh a Desktop shortcut to `target` (icon from the exe itself)."""
    appdir = os.path.dirname(target)
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$w=New-Object -ComObject WScript.Shell;"
        "$l=$w.CreateShortcut((Join-Path $d 'MergeDesk.lnk'));"
        f"$l.TargetPath='{target}';"
        f"$l.WorkingDirectory='{appdir}';"
        f"$l.IconLocation='{target},0';"
        "$l.Description='MergeDesk';$l.Save()"
    )
    try:
        import subprocess
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-Command", ps],
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                       timeout=30)
    except Exception:
        pass


def ensure_installed() -> None:
    """No-op: a instalação agora é feita pelo MergeDesk_Setup (Inno Setup). O exe
    NÃO se auto-copia mais para %LOCALAPPDATA% — isso duplicava a instalação quando
    ele é instalado em Program Files pelo setup. (Os dados continuam em
    %LOCALAPPDATA%\\MergeDesk\\data, independente de onde o exe está.)"""
    return


def _apagar_pasta_temporaria_antiga() -> None:
    """Até a 1.9.41 a janela do app guardava o perfil do navegador em %TEMP%\\BatisAnalyserApp.
    Apaga essa pasta em segundo plano (o cliente não pode ver o nome antigo); sem pressa e sem erro."""
    import shutil
    import tempfile
    import threading
    velha = os.path.join(tempfile.gettempdir(), "BatisAnalyserApp")
    if os.path.isdir(velha):
        threading.Thread(target=shutil.rmtree, args=(velha,), kwargs={"ignore_errors": True},
                         daemon=True).start()


def run_gui() -> None:
    # windowed (no console) builds set std streams to None -> guard them
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

    ensure_installed()  # self-install + desktop shortcut on first run
    _apagar_pasta_temporaria_antiga()

    # auto-atualização pela pasta da equipe: puxa versão mais nova (e relança) ou
    # publica a minha se for a mais nova. Silencioso e defensivo.
    try:
        from app import updater, __version__ as _ver
        relaunch = updater.sync(_ver)
        if relaunch:
            import subprocess
            env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"   # abre como app independente (ver main.update_apply)
            subprocess.Popen([relaunch], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=env)
            os._exit(0)
    except Exception:
        pass

    from app import config
    config.ensure_dirs()

    import uvicorn
    from app.main import app as fastapi_app

    # aberto pela atualização: a versão anterior ainda está na tela "Reiniciando…". Só agora
    # (com tudo carregado) ela é dispensada, então a troca de janela é quase imediata.
    after = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--after-update=")), "")
    if after:
        from app import updater
        updater.take_over(after)
    try:                                   # 1.9.42: BatisAnalyser.exe vira MergeDesk.exe (e os atalhos acompanham)
        from app import updater
        updater.trocar_nome_do_exe()
    except Exception:
        pass
    port = _free_port()

    def _serve():
        uvicorn.run(fastapi_app, host="127.0.0.1", port=port,
                    log_level="warning", access_log=False)

    threading.Thread(target=_serve, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    _wait_http(url)  # only show the window once the server really answers

    if os.environ.get("BATIS_NO_WINDOW"):
        print(f"MergeDesk em {url} (sem janela; modo teste)")
        while True:
            time.sleep(3600)

    # Native window (no browser). Falls back to a clean app-window in Edge only
    # if the native webview is unavailable.
    try:
        import webview
        win = webview.create_window("MergeDesk", url, width=1240, height=860,
                                    min_size=(940, 660))

        def _on_closing():
            # Avisa se houver análise em andamento (o processo morre = job perdido).
            try:
                from app import jobs
                if jobs.has_running_jobs():
                    return win.create_confirmation_dialog(
                        "MergeDesk",
                        "Uma análise está em andamento e será perdida se você fechar "
                        "agora. Deseja fechar mesmo assim?")
            except Exception:
                pass
            return True
        try:
            win.events.closing += _on_closing
        except Exception:
            pass

        webview.start()
        return
    except Exception:
        _open_window(url)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        import asyncio
        from mcp_server import run_stdio
        asyncio.run(run_stdio())
    else:
        run_gui()


if __name__ == "__main__":
    main()
