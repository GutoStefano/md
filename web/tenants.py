"""Um processo do app por conta, cada um com a sua pasta de dados.

O processo só escuta em 127.0.0.1 e só responde a quem manda o segredo daquela conta (cabeçalho x-sfa-tenant).
No Linux, rodando como root, cada conta usa um usuário do sistema próprio e a pasta dela fica fechada (0700),
então um processo não consegue ler os arquivos de outra conta.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx

from . import settings, store

log = logging.getLogger("sfa.web")


# No Linux, o processo da conta recebe só isto do ambiente do servidor: nenhum segredo chega nele, mesmo um criado no futuro.
_VARS_DA_CONTA = {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "XDG_RUNTIME_DIR"}
_SEGREDOS = ("SFA_", "SUPABASE", "TURNSTILE", "WEB_GATEWAY", "BACKUP_", "RCLONE_", "AWS_", "RESEND")


def env_da_conta(origem: dict, posix: bool = os.name == "posix") -> dict:
    """No Windows (só desenvolvimento) o navegador do PDF precisa de muitas variáveis do sistema, então só tira os segredos."""
    if posix:
        return {k: v for k, v in origem.items() if k in _VARS_DA_CONTA}
    return {k: v for k, v in origem.items() if not k.upper().startswith(_SEGREDOS)}


def account_dir(user: dict) -> Path:
    return settings.ACCOUNTS_DIR / user["id"]


def _uid(user: dict) -> int:
    return settings.UID_BASE + int(user["n"])


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Tenant:
    def __init__(self, user: dict):
        self.user = user
        self.port = 0
        self.secret = secrets.token_urlsafe(24)
        self.proc: subprocess.Popen | None = None
        self.last = time.time()
        self.lock = asyncio.Lock()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def alive(self) -> bool:
        return bool(self.proc) and self.proc.poll() is None


class Manager:
    def __init__(self):
        self.tenants: dict[str, Tenant] = {}
        self._mx = threading.Lock()

    def _prepare(self, user: dict) -> Path:
        d = account_dir(user)
        (d / "dados").mkdir(parents=True, exist_ok=True)
        if settings.RUN_AS_USERS:
            uid = _uid(user)
            for p in (d, d / "dados", *(d / "dados").rglob("*")):
                try:
                    os.chown(p, uid, uid)
                except OSError:
                    pass
            os.chmod(d, 0o700)
            os.chmod(settings.ACCOUNTS_DIR, 0o711)          # uma conta não lista as outras
            os.chmod(settings.DATA_ROOT, 0o711)
        return d

    def _spawn(self, t: Tenant) -> None:
        d = self._prepare(t.user)
        t.port = _free_port()
        env = env_da_conta(dict(os.environ))
        env.update({
            "BATIS_DATA_DIR": str(d / "dados"),
            "SFA_TENANT_PORT": str(t.port),
            "SFA_TENANT_SECRET": t.secret,
            "SFA_WEB_MACHINE": settings.machine_for(t.user["id"]),
            "SFA_TENANT_KEY": settings.derive("cofre", t.user["id"]),
            "SFA_LICENSE_SERVER": settings.LICENSE_SERVER,
            "SFA_PUBLIC_KEY": settings.PUBLIC_KEY_B64,
            "SFA_CHROMIUM": settings.CHROMIUM,
            "SFA_CHROMIUM_JS": settings.CHROMIUM_JS,
            "SFA_SHARED_RFB_DIR": settings.SHARED_RFB_DIR,
            "SFA_SHARED_INVESTORS_DIR": settings.SHARED_INVESTORS_DIR,
            "SFA_UPLOAD_QUOTA_MB": str(settings.UPLOAD_QUOTA_MB),
            "SFA_ZIP_MAX_MB": str(settings.ZIP_MAX_MB),
            "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8",
        })
        if settings.RUN_AS_USERS:
            env["HOME"] = str(d)
        logf = open(d / "processo.log", "ab")
        kw = {}
        if settings.RUN_AS_USERS:
            kw.update(user=_uid(t.user), group=_uid(t.user), extra_groups=[])
        elif os.name == "nt":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        t.proc = subprocess.Popen([settings.PYTHON, str(settings.ROOT / "web" / "tenant_main.py")], cwd=str(settings.ROOT), env=env,
                                  stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
        logf.close()

    async def get(self, user: dict) -> Tenant:
        with self._mx:
            t = self.tenants.get(user["id"])
            if not t:
                t = self.tenants[user["id"]] = Tenant(user)
        async with t.lock:
            t.last = time.time()
            if t.alive():
                return t
            await self._make_room()
            await asyncio.to_thread(self._spawn, t)
            deadline = time.time() + 90
            async with httpx.AsyncClient(timeout=3) as c:
                while time.time() < deadline:
                    if not t.alive():
                        break
                    try:
                        r = await c.get(t.base + "/_tenant/health", headers={"x-sfa-tenant": t.secret})
                        if r.status_code == 200:
                            return t
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.4)
            self._stop(t)
            raise RuntimeError("O ambiente da conta não iniciou.")

    async def busy(self, t: Tenant) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3) as c:
                r = await c.get(t.base + "/_tenant/busy", headers={"x-sfa-tenant": t.secret})
            return bool(r.json().get("busy"))
        except Exception:  # noqa: BLE001
            return False

    def _stop(self, t: Tenant) -> None:
        if t.proc and t.proc.poll() is None:
            t.proc.terminate()
            try:
                t.proc.wait(10)
            except subprocess.TimeoutExpired:
                t.proc.kill()
        t.proc = None

    async def _make_room(self) -> None:
        running = sorted((x for x in self.tenants.values() if x.alive()), key=lambda x: x.last)
        while len(running) >= settings.MAX_RUNNING:
            victim = next((x for x in running if not await self.busy(x)), None)
            if not victim:
                raise RuntimeError("O servidor está cheio agora. Tente de novo em alguns minutos.")
            self._stop(victim)
            running.remove(victim)

    async def reap(self) -> None:
        """Fecha os processos parados (os dados ficam no disco; abre de novo no próximo acesso)."""
        limit = time.time() - settings.IDLE_MINUTES * 60
        for t in list(self.tenants.values()):
            if t.alive() and t.last < limit and not await self.busy(t):
                self._stop(t)

    async def apagar_pedidas(self) -> None:
        """Pedidos de exclusão gravados por web/apagar_conta.py: fecha o processo da conta e só então apaga os dados."""
        pedidos = settings.DATA_ROOT / "exclusoes"
        if not pedidos.is_dir():
            return
        for f in list(pedidos.iterdir()):
            user = store.user(f.name)
            if user:
                t = self.tenants.pop(user["id"], None)
                if t:
                    async with t.lock:
                        self._stop(t)
                store.delete_user(user["id"])
                for _ in range(10):
                    delete_account_data(user)
                    if not account_dir(user).exists():
                        break
                    await asyncio.sleep(1)
                if account_dir(user).exists():
                    log.warning("exclusão incompleta: %s", user["id"])
                    continue
            f.unlink(missing_ok=True)

    def stop_all(self) -> None:
        for t in self.tenants.values():
            self._stop(t)


def sweep_uploads() -> int:
    """Apaga os documentos enviados (CIM, planilhas) depois de UPLOAD_KEEP_HOURS. Os relatórios ficam."""
    limit, n = time.time() - settings.UPLOAD_KEEP_HOURS * 3600, 0
    if not settings.ACCOUNTS_DIR.exists():
        return 0
    for acc in settings.ACCOUNTS_DIR.iterdir():
        up = acc / "dados" / "uploads"
        if not up.is_dir():
            continue
        for item in up.iterdir():
            try:
                if item.stat().st_mtime < limit:
                    shutil.rmtree(item) if item.is_dir() else item.unlink()
                    n += 1
            except OSError:
                pass
    return n


def delete_account_data(user: dict) -> None:
    shutil.rmtree(account_dir(user), ignore_errors=True)


__all__ = ["Manager", "Tenant", "sweep_uploads", "account_dir", "delete_account_data", "store"]
