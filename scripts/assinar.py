# -*- coding: utf-8 -*-
"""Assina executáveis com o certificado de assinatura de código da empresa (Certum Standard Code Signing, SimplySign).

A chave fica na nuvem da Certum: o SimplySign Desktop precisa estar CONECTADO neste computador (código do app do celular)
na hora de assinar. Cada arquivo leva carimbo de data/hora (RFC 3161), então a assinatura continua válida depois que o
certificado vencer.

Uso:  python scripts/assinar.py <arquivo.exe> [outro.exe ...]
      python scripts/assinar.py --verificar <arquivo.exe>
Certificado: 67.715.244 ANTONIO AUGUSTO RIGONI STEFANO · válido até 23/10/2027 (renovar antes!).
"""
import os
import subprocess
import sys
import time
from pathlib import Path

THUMBPRINT = os.environ.get("SFA_CERT_SHA1", "97C82441B66B0245CC81B32332B1F6639064623F")
SIGNTOOL = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "_toolchain" / "signtool" / "bin" / "10.0.26100.0" / "x64" / "signtool.exe"
TIMESTAMP = ["http://time.certum.pl", "http://timestamp.digicert.com"]
DESC, URL = "MergeDesk", "https://mergedesk.com.br"


def _run(args):
    return subprocess.run([str(SIGNTOOL), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


def cert_ok() -> bool:
    """O certificado (com a chave do SimplySign) está disponível no Windows?"""
    ps = ("$c = Get-ChildItem Cert:\\CurrentUser\\My | Where-Object { $_.Thumbprint -eq '%s' }; "
          "if ($c -and $c.HasPrivateKey) { 'ok' } else { 'nao' }") % THUMBPRINT
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    return r.stdout.strip() == "ok"


def sign(path: Path) -> None:
    last = ""
    for ts in TIMESTAMP:                                   # tenta o carimbo da Certum; se cair, outro servidor RFC 3161
        for _ in range(2):
            r = _run(["sign", "/sha1", THUMBPRINT, "/fd", "sha256", "/tr", ts, "/td", "sha256",
                      "/d", DESC, "/du", URL, str(path)])
            if r.returncode == 0:
                verify(path)
                print(f"  assinado: {path.name} (carimbo {ts})")
                return
            last = r.stdout + r.stderr
            time.sleep(3)
    raise SystemExit(f"Não consegui assinar {path.name}.\n{last[-1500:]}\n"
                     "Confira se o SimplySign Desktop está CONECTADO (código do app do celular) e tente de novo.")


def verify(path: Path) -> None:
    r = _run(["verify", "/pa", "/q", str(path)])
    if r.returncode != 0:
        raise SystemExit(f"A assinatura de {path.name} não confere:\n{(r.stdout + r.stderr)[-1500:]}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    if args[0] == "--verificar":
        for a in args[1:]:
            verify(Path(a)); print(f"  ok: {Path(a).name}")
        sys.exit(0)
    if not SIGNTOOL.exists():
        raise SystemExit(f"signtool não encontrado em {SIGNTOOL}")
    if not cert_ok():
        raise SystemExit("O certificado não está disponível no Windows. Abra o SimplySign Desktop, conecte com o código "
                         "do app do celular e rode de novo.")
    for a in args:
        sign(Path(a))
