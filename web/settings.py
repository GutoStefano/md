"""Configuração da versão web, toda por variáveis de ambiente (segredos nunca ficam no código).

Produção (SFA_ENV=prod) exige: SFA_MASTER_KEY, WEB_GATEWAY_SECRET, SUPABASE_URL e SUPABASE_ANON_KEY.
Desenvolvimento (padrão): login com código mostrado no terminal e dados numa pasta local.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]                 # pasta do projeto (app/, static/, templates/)
ENV = os.environ.get("SFA_ENV", "dev")
DEV = ENV != "prod"

_local = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
DATA_ROOT = Path(os.environ.get("SFA_DATA_ROOT") or (Path(_local) / "BatisAnalyser" / "web_dev"))
ACCOUNTS_DIR = DATA_ROOT / "contas"                         # uma pasta por conta, só dela
DB_PATH = DATA_ROOT / "web.sqlite3"

LICENSE_SERVER = (os.environ.get("SFA_LICENSE_SERVER") or "https://api.mergedesk.com.br").rstrip("/")
WEB_GATEWAY_SECRET = os.environ.get("WEB_GATEWAY_SECRET", "")
PUBLIC_KEY_B64 = os.environ.get("SFA_PUBLIC_KEY", "")       # só para testes com um servidor de licenças local

SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "")
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET = os.environ.get("TURNSTILE_SECRET", "")

CLIENT_IP_HEADER = os.environ.get("SFA_CLIENT_IP_HEADER", "fly-client-ip").lower()
CHROMIUM = os.environ.get("SFA_CHROMIUM", "")               # produção: web/chromium-pdf.sh (sem JavaScript)
CHROMIUM_JS = os.environ.get("SFA_CHROMIUM_JS", "")         # produção: web/chromium-relatorio.sh (só o relatório da Análise)
SHARED_RFB_DIR = os.environ.get("SFA_SHARED_RFB_DIR", "")   # base de empresas da Receita, uma só para todos
SHARED_INVESTORS_DIR = os.environ.get("SFA_SHARED_INVESTORS_DIR", "")   # base de investidores da CVM, idem
PYTHON = os.environ.get("SFA_TENANT_PYTHON") or sys.executable

IDLE_MINUTES = int(os.environ.get("SFA_IDLE_MINUTES", "20"))   # processo parado há mais que isso, sem análise rodando, é fechado
MAX_RUNNING = int(os.environ.get("SFA_MAX_RUNNING", "40"))      # processos abertos ao mesmo tempo
MAX_UPLOAD_MB = int(os.environ.get("SFA_MAX_UPLOAD_MB", "200"))
UPLOAD_KEEP_HOURS = int(os.environ.get("SFA_UPLOAD_KEEP_HOURS", "24"))   # documentos enviados são apagados depois disso
UPLOAD_QUOTA_MB = int(os.environ.get("SFA_UPLOAD_QUOTA_MB", "2048"))     # documentos guardados por conta nessas 24 h
ZIP_MAX_MB = int(os.environ.get("SFA_ZIP_MAX_MB", "400"))                # Excel e PowerPoint, depois de descompactados
MAX_HEAVY = int(os.environ.get("SFA_MAX_HEAVY", "4"))                    # buscas e PDFs pesados ao mesmo tempo no servidor
SESSION_DAYS = int(os.environ.get("SFA_SESSION_DAYS", "14"))
COOKIE = "sfa_sessao"
SECURE_COOKIE = not DEV
RUN_AS_USERS = os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0   # cada conta roda com um usuário do sistema
UID_BASE = 20000


def _master() -> bytes:
    k = os.environ.get("SFA_MASTER_KEY", "")
    if k:
        return k.encode()
    if not DEV:
        raise RuntimeError("SFA_MASTER_KEY não configurada.")
    f = DATA_ROOT / ".chave_dev"                            # desenvolvimento: chave local, criada uma vez
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(32), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip().encode()


MASTER = _master()


def derive(purpose: str, user_id: str) -> str:
    return hmac.new(MASTER, f"{purpose}:{user_id}".encode(), hashlib.sha256).hexdigest()


def machine_for(user_id: str) -> str:
    """O "computador" da conta para o servidor de licenças: a licença fica ligada à conta, não a um PC."""
    return "web:" + derive("maquina", user_id)[:32]


def check() -> list[str]:
    """O que falta para rodar em produção."""
    miss = []
    if not DEV:
        for k, v in (("SFA_MASTER_KEY", os.environ.get("SFA_MASTER_KEY")), ("WEB_GATEWAY_SECRET", WEB_GATEWAY_SECRET),
                     ("SUPABASE_URL", SUPABASE_URL), ("SUPABASE_ANON_KEY", SUPABASE_ANON_KEY)):
            if not v:
                miss.append(k)
    return miss
