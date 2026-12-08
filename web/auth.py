"""Login por código enviado ao e-mail, sem senha.

Produção: Supabase Auth (ele envia o código e confere). Desenvolvimento: o código aparece no terminal.
Os dois devolvem só o e-mail confirmado; a sessão é do próprio servidor da web (store.py).
"""
from __future__ import annotations

import hmac
import logging
import re
import secrets
import time

import httpx

from . import settings

log = logging.getLogger("sfa.web")


class AuthError(Exception):
    pass


class DevAuth:
    """Só para desenvolvimento: guarda o código na memória e mostra no terminal."""

    def __init__(self):
        self.codes: dict[str, tuple[str, float, int]] = {}

    async def send(self, email: str) -> None:
        code = f"{secrets.randbelow(1000000):06d}"
        self.codes[email] = (code, time.time() + 900, 0)
        log.warning("[dev] código de login de %s: %s", email, code)

    async def verify(self, email: str, code: str) -> str:
        c = self.codes.get(email)
        if not c or c[1] < time.time():
            raise AuthError("Este código expirou. Peça um novo.")
        if not hmac.compare_digest(c[0], code):
            tries = c[2] + 1
            if tries >= 5:
                self.codes.pop(email, None)
                raise AuthError("Muitas tentativas erradas. Peça um novo código.")
            self.codes[email] = (c[0], c[1], tries)
            raise AuthError("Código incorreto.")
        self.codes.pop(email, None)
        return email

    def last_code(self, email: str) -> str:
        return (self.codes.get(email) or ("",))[0]


class SupabaseAuth:
    """Supabase Auth: /auth/v1/otp envia o código e /auth/v1/verify confere. Os DOIS modelos de e-mail (Confirm sign up, usado
    no primeiro acesso, e Magic link or OTP) precisam mostrar {{ .Token }}."""

    def __init__(self, url: str, anon_key: str):
        self.url, self.key = url, anon_key

    def _h(self) -> dict:
        # só no apikey: as chaves novas (sb_publishable_...) não são JWT e não devem ir em Authorization
        return {"apikey": self.key, "content-type": "application/json"}

    async def send(self, email: str) -> None:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(f"{self.url}/auth/v1/otp", headers=self._h(), json={"email": email, "create_user": True})
        if r.status_code == 429:
            log.warning("supabase otp 429: %s", r.text[:200])
            # intervalo entre códigos do mesmo e-mail: o Supabase diz quantos segundos faltam
            m = re.search(r"after (\d+) seconds?", r.text)
            if m:
                raise AuthError(f"Um código acabou de ser enviado. Confira o seu e-mail ou aguarde {m.group(1)} segundos para pedir outro.")
            raise AuthError("Muitos pedidos de código. Aguarde alguns minutos e tente de novo.")
        if r.status_code >= 400:
            log.warning("supabase otp %s: %s", r.status_code, r.text[:200])
            raise AuthError("Não consegui enviar o código agora. Tente de novo em instantes.")

    async def verify(self, email: str, code: str) -> str:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(f"{self.url}/auth/v1/verify", headers=self._h(), json={"type": "email", "email": email, "token": code})
        if r.status_code >= 400:
            raise AuthError("Código incorreto ou expirado.")
        got = str(((r.json() or {}).get("user") or {}).get("email") or "").strip().lower()
        if got != email:
            raise AuthError("Código incorreto ou expirado.")
        return got


def provider():
    if settings.SUPABASE_URL and settings.SUPABASE_ANON_KEY:
        return SupabaseAuth(settings.SUPABASE_URL, settings.SUPABASE_ANON_KEY)
    if settings.DEV:
        return DevAuth()
    raise RuntimeError("Login não configurado: faltam SUPABASE_URL e SUPABASE_ANON_KEY.")


async def turnstile_ok(token: str, ip: str) -> bool:
    """Verificação contra robôs (Cloudflare Turnstile). Sem as chaves, fica desligada."""
    if not (settings.TURNSTILE_SECRET and settings.TURNSTILE_SITE_KEY):
        return True
    if not token:
        return False
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                             data={"secret": settings.TURNSTILE_SECRET, "response": token[:2048], "remoteip": ip})
        return bool(r.json().get("success"))
    except Exception:  # noqa: BLE001
        return False
