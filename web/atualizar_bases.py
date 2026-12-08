"""Atualiza as bases públicas que TODAS as contas da web usam (empresas da Receita e investidores da CVM).

Roda no servidor (fly ssh console -C "python web/atualizar_bases.py"), uma vez por mês. Usa a licença de serviço
em SFA_SERVICE_KEY (crie no painel uma licença "Interno" só para isso). As contas leem a base nova na hora.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SHARED = Path(os.environ.get("SFA_DATA_ROOT", "/data")) / "compartilhado"
os.environ["BATIS_DATA_DIR"] = str(SHARED)

from app import config, investors, license as lic, rfb_download  # noqa: E402

key = os.environ.get("SFA_SERVICE_KEY", "").strip()
if not key:
    sys.exit("Falta SFA_SERVICE_KEY (licença de serviço).")
config.save_config({"license_key": key})
lic.machine_id = lambda: "web:servico-bases"
lic.machine_name = lambda: "Servidor web (bases)"
print("licença:", lic.activate(key).get("ok"))


def wait(fn, label):
    while True:
        s = fn()
        st = s.get("job") or s
        if not (st.get("running") or st.get("state") == "running"):
            print(label, "pronto:", {k: st.get(k) for k in ("error", "phase", "state", "msg") if st.get(k)})
            return
        time.sleep(5)


r = rfb_download.start()
print("empresas:", r)
if r.get("ok"):
    wait(rfb_download.status, "empresas")
r = investors.start()
print("investidores:", r)
if r.get("ok", True):
    wait(investors.status, "investidores")
