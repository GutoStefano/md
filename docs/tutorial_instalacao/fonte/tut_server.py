# -*- coding: utf-8 -*-
"""Servidor do app (código-fonte) só para capturar telas do tutorial.
Pasta de dados, LOCALAPPDATA, OneDrive e TEMP vão para a pasta de rascunho (definidos por quem chama).
Licença, cota, nuvem e atualização simuladas, com dados fictícios. Estado trocado por GET /__tut/state?s=lock|ok."""
import datetime as _dt
import os
import socket
import sys
import threading
import time
from pathlib import Path

assert os.environ.get("BATIS_DATA_DIR"), "defina BATIS_DATA_DIR"
ROOT = Path(r"C:\Users\gutos\OneDrive\Desktop\BatisAnalyser")
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from app import license as lic, ai, updater  # noqa: E402

KEY = "SFA-7K2M-Q9XD-4PLC-T8RW"
BASE = {"enforced": True, "machine": "NOTEBOOK-ANALISTA", "sales_url": "https://mergedesk.com.br/assinar",
        "sales_email": "contato@mergedesk.com.br", "email": "", "msg": ""}
LOCK = dict(BASE, key_masked="", key="", customer="", plan="", paid_until="", phase="", trial=False, ok=False,
            code="sem_licenca", contact="")
OK = dict(BASE, key_masked="SFA-7K2M-****-****-****", key=KEY, customer="Fundo Exemplo", plan="Fundo / Equipe",
          paid_until="2027-01-10", phase="em_dia", trial=False, ok=True, code="em_dia", contact="Analista")
STATE = {"s": os.environ.get("TUT_STATE", "lock")}
cur = lambda: dict(OK if STATE["s"] == "ok" else LOCK)  # noqa: E731

lic.status = lambda *a, **k: cur()
lic.blocked_message = lambda *a, **k: None
lic.refresh = lambda *a, **k: None
lic.start_background = lambda *a, **k: None


def _activate(key, *a, **k):
    STATE["s"] = "ok"
    return {"ok": True, "status": cur()}


lic.activate = _activate
lic.team_keys = lambda *a, **k: {"key": KEY, "keys": [
    {"n": 1, "key": KEY, "this": True, "in_use": True},
    {"n": 2, "key": "SFA-3HW8-ZP6N-R2KE-9VQA", "this": False, "in_use": False},
    {"n": 3, "key": "SFA-M5TC-8JRB-Y4DF-6NLU", "this": False, "in_use": False}]}
ai.quota = lambda *a, **k: {"used": 0, "limit": 115, "base": 115, "extra": 0, "override": False,
                            "period": _dt.date.today().strftime("%Y-%m"), "tier": "equipe", "today": 0, "daily": 30,
                            "weights": {"analise": 1}}
ai.check = lambda *a, **k: None
updater.check = lambda v, *a, **k: {"available": False, "current": v, "latest": v, "frozen": True, "channel": "servidor"}
try:
    from app import team_cloud
    for _n in ("start", "start_background", "sync", "pull", "enqueue", "sync_soon"):
        if hasattr(team_cloud, _n):
            setattr(team_cloud, _n, lambda *a, **k: None)
    team_cloud.status = lambda *a, **k: {
        "state": "pronto", "mode": "nuvem", "team": "Fundo Exemplo", "last_sync": "agora", "queue": 0, "my_fp": "4F2A-91C3",
        "devices": [{"id": "d1", "person": "Analista 1", "name": "NOTEBOOK-ANALISTA", "status": "active", "me": True},
                    {"id": "d2", "person": "Analista 2", "name": "NOTEBOOK-02", "status": "pending", "fp": "7C1D-2B9E", "pub": "x"}]}
except Exception:
    pass

from app.main import app as fastapi_app  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402


@fastapi_app.middleware("http")
async def _tut(request, call_next):
    if request.url.path == "/__tut/state":
        STATE["s"] = request.query_params.get("s", "lock")
        return JSONResponse({"s": STATE["s"]})
    return await call_next(request)


def main():
    import uvicorn
    port = int(os.environ.get("TUT_PORT") or 0)
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    print(f"http://127.0.0.1:{port}", flush=True)
    uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
