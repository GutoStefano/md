"""Auto-atualização do .exe pela pasta da equipe (sem servidor, sem script manual).

No launch, `sync()`:
  (1) PULL — se a pasta da equipe tem uma versão MAIS NOVA, copia por cima do exe
      local e devolve o caminho pra relançar (o startup relança e sai).
  (2) PUSH — se a MINHA versão é mais nova que a da equipe, publico a mim mesmo lá.
Assim o 1º PC que recebe o exe novo espalha pros outros sozinho no próximo launch.

Tudo defensivo: qualquer falha é engolida (nunca "brica" o app). O exe em uso não
pode ser sobrescrito, mas o Windows PERMITE renomeá-lo — então troca = renomeia o
atual p/ .old e põe o novo no lugar.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

# Endereço do servidor de atualização (Cloudflare Worker). Não é segredo: sem uma
# chave de licença válida ele não entrega nada. Preenchido após o deploy do Worker.
DEFAULT_UPDATE_URL = ""

APP_SUBDIR = "_app"                 # <team_dir>\_app\
EXE_NAME = "MergeDesk.exe"
_EXE_VELHO = "BatisAnalyser.exe"   # nome até a 1.9.41 (o cliente não pode ver); ver trocar_nome_do_exe()
_PREFIXOS = ("mergedesk", "batisanalyser")   # processos do app, com o nome novo ou o antigo
VER_NAME = "version.txt"

# Progresso da atualização em andamento (lido pela tela "Atualizando o MergeDesk").
# stage: idle → download → verify → install → ready | error
_PROG: dict = {"stage": "idle", "got": 0, "total": 0, "version": "", "error": "", "relaunch": ""}
_PROG_LOCK = threading.Lock()
_HANDOFF_TOKEN = ""


def _set(**kw) -> None:
    with _PROG_LOCK:
        _PROG.update(kw)


def progress() -> dict:
    with _PROG_LOCK:
        return {k: v for k, v in _PROG.items() if k != "relaunch"}


def _ver_tuple(s: str) -> tuple:
    nums = re.findall(r"\d+", s or "")
    return tuple(int(n) for n in nums[:4]) or (0,)


def _team_app_dir() -> Path | None:
    try:
        from . import config
        td = (config.load_config().get("team_dir") or "").strip()
        if not td:
            return None
        d = Path(td) / APP_SUBDIR
        return d
    except Exception:
        return None


def _read_team_version(app_dir: Path) -> str:
    try:
        f = app_dir / VER_NAME
        if f.exists():
            return f.read_text(encoding="utf-8", errors="replace").lstrip("﻿").strip()
    except Exception:
        pass
    return ""


def _server_cfg() -> tuple[str, str]:
    try:
        from . import config
        cfg = config.load_config()
        from .license import LICENSE_SERVER
        base = (cfg.get("update_url") or DEFAULT_UPDATE_URL or LICENSE_SERVER or "").strip().rstrip("/")
        return base, (cfg.get("license_key") or "").strip()
    except Exception:
        return "", ""


def _server_get(path: str, base: str, key: str, timeout: float = 8.0):
    req = urllib.request.Request(base + path, headers={
        "X-License-Key": key, "User-Agent": "MergeDesk-Updater"})
    return urllib.request.urlopen(req, timeout=timeout)


def _server_latest(base: str, key: str) -> dict:
    with _server_get("/latest", base, key) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def check(current_version: str) -> dict:
    """Só CHECA (não aplica): há versão mais nova? Canal 1: servidor com chave de
    licença. Canal 2 (reserva): pasta da equipe. Devolve {available, current, latest}."""
    frozen = getattr(sys, "frozen", False)
    base, key = _server_cfg()
    if base and key:
        try:
            j = _server_latest(base, key)
            latest = str(j.get("version") or "")
            return {"available": bool(frozen and latest and _ver_tuple(latest) > _ver_tuple(current_version)),
                    "current": current_version, "latest": latest or current_version,
                    "frozen": frozen, "channel": "servidor", "notes": j.get("notes") or ""}
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and not _team_app_dir():
                return {"available": False, "current": current_version, "latest": current_version,
                        "frozen": frozen, "reason": "licença inválida ou revogada", "channel": "servidor"}
        except Exception:
            pass                                    # sem internet etc. -> tenta a pasta da equipe
    elif base and not key and not _team_app_dir():
        return {"available": False, "current": current_version, "latest": current_version,
                "frozen": frozen, "reason": "sem licença", "channel": "servidor"}
    app_dir = _team_app_dir()
    if not app_dir:
        return {"available": False, "current": current_version,
                "latest": current_version, "reason": "sem pasta da equipe"}
    latest = _read_team_version(app_dir)
    team_exe = app_dir / EXE_NAME
    exe_ok = team_exe.exists() and team_exe.stat().st_size > 1_000_000
    available = bool(frozen and latest and exe_ok
                     and _ver_tuple(latest) > _ver_tuple(current_version))
    return {"available": available, "current": current_version,
            "latest": latest or current_version, "frozen": frozen}


def apply(current_version: str) -> dict:
    """APLICA a atualização (quando o usuário clica): troca o exe local pelo da
    equipe. Retorna {ok, relaunch, version} ou {ok:False, error}."""
    if not getattr(sys, "frozen", False):
        return {"ok": False, "error": "A atualização só funciona no app instalado (.exe)."}
    try:
        exe = Path(sys.executable).resolve()
    except Exception:
        return {"ok": False, "error": "Não consegui localizar o executável em uso."}
    base, key = _server_cfg()
    if base and key:
        res = _apply_from_server(current_version, exe, base, key)
        if res.get("ok") or not _team_app_dir():
            return res
    app_dir = _team_app_dir()
    if not app_dir:
        return {"ok": False, "error": "Pasta da equipe não configurada (Config)."}
    _cleanup(exe)
    team_exe = app_dir / EXE_NAME
    latest = _read_team_version(app_dir)
    if not team_exe.exists():
        return {"ok": False, "error": "Executável não encontrado na pasta da equipe."}
    try:
        size = team_exe.stat().st_size
        if size < 1_000_000:                       # exe válido tem ~100MB; guarda-corpo
            return {"ok": False, "error": "O arquivo da equipe parece incompleto "
                    "(OneDrive ainda sincronizando). Tente de novo em instantes."}
        _set(stage="download", got=0, total=size, version=latest or "")
        staged = exe.with_name("MergeDesk.update.exe")
        shutil.copy2(team_exe, staged)
        if staged.stat().st_size != size:          # cópia incompleta
            staged.unlink(missing_ok=True)
            return {"ok": False, "error": "Cópia incompleta — tente de novo em instantes."}
        _set(stage="install", got=size)
        old = exe.with_name("MergeDesk.old.exe")
        old.unlink(missing_ok=True)
        os.replace(exe, old)                        # renomeia o exe EM USO (permitido no Windows)
        os.replace(staged, exe)                     # põe o novo no lugar
        return {"ok": True, "relaunch": str(exe), "version": latest or ""}
    except Exception as e:  # noqa: BLE001
        try:                                        # restaura se o destino sumiu
            if not exe.exists():
                old = exe.with_name("MergeDesk.old.exe")
                if old.exists():
                    os.replace(old, exe)
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "error": f"Falha ao aplicar a atualização: {e}"}


def _apply_from_server(current: str, exe: Path, base: str, key: str) -> dict:
    """Baixa o exe novo do servidor (com a chave), confere tamanho/SHA-256 e troca."""
    _cleanup(exe)
    staged = exe.with_name("MergeDesk.update.exe")
    try:
        j = _server_latest(base, key)
        latest = str(j.get("version") or "")
        if not latest or _ver_tuple(latest) <= _ver_tuple(current):
            return {"ok": False, "error": "Você já está na versão mais recente."}
        want_size = int(j.get("size") or 0)
        want_sha = (j.get("sha256") or "").lower()
        _set(stage="download", got=0, total=want_size, version=latest)
        h = hashlib.sha256()
        got = 0
        with _server_get("/download", base, key, timeout=60) as r, open(staged, "wb") as f:
            if not want_size:
                want_size = int(r.headers.get("Content-Length") or 0)
                _set(total=want_size)
            while True:
                chunk = r.read(1 << 19)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                _set(got=got)
        if got < 1_000_000 or (want_size and got != want_size):
            staged.unlink(missing_ok=True)
            return {"ok": False, "error": "Download incompleto — tente de novo."}
        _set(stage="verify")
        if want_sha and h.hexdigest() != want_sha:
            staged.unlink(missing_ok=True)
            return {"ok": False, "error": "O arquivo baixado não confere com o publicado (SHA-256)."}
        with open(staged, "rb") as f:
            head = f.read(2)
        if head != b"MZ":
            staged.unlink(missing_ok=True)
            return {"ok": False, "error": "O arquivo baixado não é um executável válido."}
        _set(stage="install")
        old = exe.with_name("MergeDesk.old.exe")
        old.unlink(missing_ok=True)
        os.replace(exe, old)
        os.replace(staged, exe)
        return {"ok": True, "relaunch": str(exe), "version": latest}
    except urllib.error.HTTPError as e:
        staged.unlink(missing_ok=True)
        if e.code in (401, 403):
            return {"ok": False, "error": "Licença inválida ou revogada."}
        return {"ok": False, "error": f"Servidor de atualização respondeu {e.code}."}
    except Exception as e:  # noqa: BLE001
        staged.unlink(missing_ok=True)
        try:
            if not exe.exists():
                old = exe.with_name("MergeDesk.old.exe")
                if old.exists():
                    os.replace(old, exe)
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "error": f"Falha ao baixar a atualização: {e}"}


def _push(current: str, exe: Path, app_dir: Path) -> None:
    """Se a MINHA versão é mais nova (ou não há nada publicado), publico-me na equipe."""
    try:
        team_ver = _read_team_version(app_dir)
        team_exe = app_dir / EXE_NAME
        need = (not team_exe.exists()) or (_ver_tuple(current) > _ver_tuple(team_ver))
        if not need:
            return
        app_dir.mkdir(parents=True, exist_ok=True)
        tmp = app_dir / "MergeDesk.partial.exe"
        shutil.copy2(exe, tmp)                       # copia p/ temp e renomeia (evita meio-arquivo)
        os.replace(tmp, team_exe)
        (app_dir / VER_NAME).write_text(current, encoding="utf-8")
        (app_dir / _EXE_VELHO).unlink(missing_ok=True)   # a cópia com o nome antigo sai da pasta da equipe
    except Exception:
        pass


def _cleanup(exe: Path) -> None:
    """Apaga as sobras da troca: o exe velho e o baixado pela metade, com o nome novo e com o antigo."""
    for nome in ("MergeDesk.old.exe", "MergeDesk.update.exe", "MergeDesk.copia.exe", "BatisAnalyser.old.exe", "BatisAnalyser.update.exe"):
        try:
            exe.with_name(nome).unlink(missing_ok=True)
        except Exception:
            pass


def start_apply(current_version: str) -> dict:
    """Começa a atualização em segundo plano; a tela acompanha por progress()."""
    with _PROG_LOCK:
        if _PROG["stage"] in ("download", "verify", "install"):
            return {"ok": True, "running": True}
        if _PROG["stage"] == "ready":
            return {"ok": True, "ready": True}
        _PROG.update(stage="download", got=0, total=0, version="", error="", relaunch="")

    def _run():
        try:
            res = apply(current_version)
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "error": f"Falha ao atualizar: {e}"}
        if res.get("ok"):
            _set(stage="ready", relaunch=res.get("relaunch") or "", version=res.get("version") or _PROG["version"])
        else:
            _set(stage="error", error=res.get("error") or "Falha ao atualizar.")

    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True}


def _image_name(pid: int) -> str:
    """Caminho do executável de um processo (Windows), ou '' se não der para ler."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(len(buf))
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return buf.value
        finally:
            k32.CloseHandle(h)
    except Exception:
        pass
    return ""


def relaunch(port: int) -> dict:
    """Abre a versão nova (já instalada no lugar do exe) SEM janela de console.

    Este processo continua vivo mostrando "Reiniciando…" até a versão nova chamar
    /api/update/handoff; aí ele fecha, libera a porta e a nova assume. A nova recebe
    a porta, um token de uso único e os PIDs deste app (o processo Python e o
    bootloader do PyInstaller) para esperar/encerrar só eles."""
    global _HANDOFF_TOKEN
    with _PROG_LOCK:
        exe = _PROG.get("relaunch") or ""
        ready = _PROG["stage"] == "ready"
    if not ready or not exe or not Path(exe).exists():
        return {"ok": False, "error": "A atualização ainda não foi instalada."}
    _HANDOFF_TOKEN = secrets.token_urlsafe(18)
    pids = [os.getpid()]
    ppid = os.getppid()
    if ppid and Path(_image_name(ppid)).name.lower().startswith(_PREFIXOS):
        pids.append(ppid)                                   # bootloader do onefile
    arg = f"--after-update={int(port)}:{_HANDOFF_TOKEN}:{','.join(map(str, pids))}"
    # app INDEPENDENTE: sem as variáveis _PYI_* deste processo (senão o PyInstaller acha que é
    # "filho" dele e aborta com "Security validation failure ... parent process").
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    base = 0x00000008 | 0x00000200                          # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    err = None
    for flags in (base | 0x01000000, base):                 # tenta sair do job do pai (BREAKAWAY)
        try:
            subprocess.Popen([exe, arg], creationflags=flags, env=env, cwd=str(Path(exe).parent),
                             close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True}
        except OSError as e:
            err = e
    return {"ok": False, "error": f"Não consegui abrir a versão nova: {err}"}


def handoff_ok(token: str) -> bool:
    return bool(_HANDOFF_TOKEN) and hmac.compare_digest(str(token or ""), _HANDOFF_TOKEN)


def take_over(arg: str) -> None:
    """Roda na versão NOVA, logo ao abrir: pede para a antiga fechar (ela está mostrando
    "Reiniciando…"), espera os processos dela saírem, encerra se travarem e apaga o exe velho."""
    try:
        port, token, pids = arg.split(":", 2)
        req = urllib.request.Request(f"http://127.0.0.1:{int(port)}/api/update/handoff",
                                     data=json.dumps({"token": token}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=4).read()
        except Exception:
            pass
        _wait_or_kill([int(p) for p in pids.split(",") if p.strip().isdigit()], 10.0)
    except Exception:
        pass
    try:
        exe = Path(sys.executable).resolve()
        for _ in range(10):                                  # o exe velho solta o arquivo em instantes
            _cleanup(exe)
            if not any(exe.with_name(n).exists() for n in ("MergeDesk.old.exe", "BatisAnalyser.old.exe")):
                break
            import time
            time.sleep(0.5)
    except Exception:
        pass


def _wait_or_kill(pids: list[int], timeout: float) -> None:
    import ctypes
    import time
    k32 = ctypes.windll.kernel32
    end = time.time() + timeout
    me = os.getpid()
    for pid in pids:
        if pid == me:
            continue
        h = k32.OpenProcess(0x00100000 | 0x0001, False, pid)   # SYNCHRONIZE | PROCESS_TERMINATE
        if not h:
            continue                                            # já saiu
        try:
            left = max(0, int((end - time.time()) * 1000))
            if (k32.WaitForSingleObject(h, left) != 0           # 0 = WAIT_OBJECT_0 (saiu)
                    and Path(_image_name(pid)).name.lower().startswith(_PREFIXOS)):
                k32.TerminateProcess(h, 0)
                k32.WaitForSingleObject(h, 3000)
        finally:
            k32.CloseHandle(h)


def sync(current_version: str) -> str | None:
    """Chamada no startup (só faz algo em build congelado + pasta da equipe setada).
    NÃO puxa sozinho — quem puxa é o usuário pelo botão (check/apply). Aqui só
    limpo restos e PUBLICO a minha versão se ela for a mais nova (push automático)."""
    if not getattr(sys, "frozen", False):
        return None
    app_dir = _team_app_dir()
    if not app_dir:
        return None
    try:
        exe = Path(sys.executable).resolve()
    except Exception:
        return None
    _cleanup(exe)
    _push(current_version, exe, app_dir)   # se eu for a mais nova, espalho pra equipe
    return None


# --------------------------------------------------------------------------- #
# Troca do nome do programa (1.9.42): BatisAnalyser.exe -> MergeDesk.exe
# --------------------------------------------------------------------------- #
# Os caminhos vão por variável de ambiente (nada de montar texto de comando com eles).
_PS_ATALHOS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$velho = $env:MD_EXE_VELHO; $novo = $env:MD_EXE_NOVO
$w = New-Object -ComObject WScript.Shell
$soTopo = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('CommonDesktopDirectory'))
$comSub = @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('CommonPrograms'),
            (Join-Path $env:APPDATA 'Microsoft\Internet Explorer\Quick Launch'))
if ($env:MD_PASTAS_ATALHOS) { $soTopo = @(); $comSub = @($env:MD_PASTAS_ATALHOS -split ';') }   # só nos testes
$lista = @()
foreach ($p in $soTopo) { if ($p -and (Test-Path $p)) { $lista += Get-ChildItem -Path $p -Filter *.lnk -File } }
foreach ($p in $comSub) { if ($p -and (Test-Path $p)) { $lista += Get-ChildItem -Path $p -Filter *.lnk -File -Recurse } }
$n = 0
foreach ($f in $lista) {
  try {
    $s = $w.CreateShortcut($f.FullName)
    if ($s.TargetPath -and ($s.TargetPath -ieq $velho)) {
      $s.TargetPath = $novo
      if ($s.IconLocation -like ($velho + '*')) { $s.IconLocation = $novo + ',0' }
      $s.Save(); $n++
    }
  } catch {}
}
Write-Output $n
"""


def _consertar_atalhos(velho: Path, novo: Path) -> int:
    """Atalhos da Área de Trabalho, do menu Iniciar e da barra de tarefas que abriam o exe antigo passam a abrir o novo.
    Devolve quantos foram trocados (-1 se o PowerShell falhou)."""
    ps = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    env = {**os.environ, "MD_EXE_VELHO": str(velho), "MD_EXE_NOVO": str(novo)}
    try:
        r = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_ATALHOS],
                           env=env, capture_output=True, text=True, timeout=120,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        linhas = (r.stdout or "").strip().splitlines()
        return int(linhas[-1]) if linhas and linhas[-1].strip().isdigit() else -1
    except Exception:  # noqa: BLE001
        return -1


_CHAVE_DESINSTALAR = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{7C3F9A2E-5D14-4B8A-9E6F-2A1B3C4D5E6F}_is1"


def _consertar_registro(velho: Path, novo: Path) -> bool:
    """Ícone do MergeDesk em "Aplicativos instalados" (gravado pelo instalador com o caminho do exe antigo)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CHAVE_DESINSTALAR, 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            val, tipo = winreg.QueryValueEx(k, "DisplayIcon")
            if isinstance(val, str) and val.strip('"').lower().startswith(str(velho).lower()):
                winreg.SetValueEx(k, "DisplayIcon", 0, tipo, str(novo))
                return True
    except OSError:
        pass
    return False


def _copiar_para_nome_novo(exe: Path, novo: Path) -> bool:
    """Cria (ou atualiza) o MergeDesk.exe como cópia do exe em uso. Não rebaixa a versão: se o MergeDesk.exe já
    existe e não é mais antigo que o exe em uso, fica como está. Devolve True se o MergeDesk.exe está pronto."""
    copia = novo.with_name("MergeDesk.copia.exe")
    try:
        if novo.exists() and novo.stat().st_mtime >= exe.stat().st_mtime - 2:
            return True
        shutil.copy2(exe, copia)                     # copy2 mantém a data: é ela que diz qual é o mais novo
        os.replace(copia, novo)
        return True
    except OSError:
        try:
            copia.unlink(missing_ok=True)
        except OSError:
            pass
        return False                                 # MergeDesk.exe em uso ou disco cheio: tenta na próxima abertura


def trocar_nome_do_exe(dados: Path | None = None) -> str:
    """Até a 1.9.41 o programa se chamava BatisAnalyser.exe, nome que o cliente não pode ver.

    A versão nova chega pela atualização automática ainda com o nome antigo (quem baixa é o app antigo). O exe em uso
    NÃO pode ser renomeado: o PyInstaller relê o próprio arquivo durante a execução e encerra o programa se ele mudar
    de nome ("appears to have been moved or deleted"), o que foi visto no teste da 1.9.42. Por isso, quando roda com o
    nome antigo, o programa se copia para MergeDesk.exe em segundo plano e, uma vez só, troca os atalhos e o ícone em
    "Aplicativos instalados" para o nome novo. Na abertura seguinte, já pelo MergeDesk.exe, o BatisAnalyser.exe que
    sobrou é apagado. Quem instala pelo setup novo já recebe o MergeDesk.exe; nesse caso só sobra o conserto dos atalhos
    fixados à mão na barra de tarefas.

    Devolve o que fez ("copiando", "ja_novo", "nada"), para os testes."""
    if not getattr(sys, "frozen", False):
        return "nada"
    try:
        exe = Path(sys.executable).resolve()
    except Exception:  # noqa: BLE001
        return "nada"
    velho, novo = exe.with_name(_EXE_VELHO), exe.with_name(EXE_NAME)
    if dados is None:
        from . import config
        dados = config.DATA_DIR
    marca = Path(dados) / "nome_exe_mergedesk.ok"

    def _consertar() -> None:
        n = _consertar_atalhos(velho, novo)
        _consertar_registro(velho, novo)
        if n >= 0:
            try:
                marca.parent.mkdir(parents=True, exist_ok=True)
                marca.write_text(f"{n} atalho(s) trocado(s)\n", encoding="utf-8")
            except OSError:
                pass

    if exe.name.lower() == _EXE_VELHO.lower():
        def _trabalho() -> None:
            if _copiar_para_nome_novo(exe, novo) and not marca.exists():
                _consertar()
        feito = "copiando"
    elif exe.name.lower() == EXE_NAME.lower():
        try:
            velho.unlink(missing_ok=True)            # sobra do nome antigo ao lado (se não estiver em uso)
        except OSError:
            pass
        if marca.exists():
            return "ja_novo"
        _trabalho, feito = _consertar, "ja_novo"
    else:
        return "nada"                                # exe com outro nome (cópia de teste): não mexe
    threading.Thread(target=_trabalho, daemon=True).start()
    return feito
