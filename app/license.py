"""Licença por assinatura (mensalidade).

Fluxo:
- O cliente digita a chave (SFA-XXXX-XXXX-XXXX-XXXX). O app ATIVA a chave no servidor,
  que prende a licença a este computador (limite de computadores por chave).
- O servidor devolve uma autorização ASSINADA (Ed25519). O app confere a assinatura com
  a chave pública abaixo, então ela não pode ser falsificada editando arquivos.
- O app reconfere ao abrir e a cada poucas horas. Sem internet, a última autorização vale
  por até 7 dias (ou até o fim da carência, o que vier antes).
- Mensalidade vencida (passada a carência), licença suspensa ou cancelada => as análises
  ficam bloqueadas; histórico e relatórios antigos continuam acessíveis.

A trava só é ligada quando há um servidor configurado (LICENSE_SERVER embutido no build ou
`update_url` nas configurações). Sem servidor, o app funciona como antes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import socket
import threading
import time
import urllib.error
import urllib.request

from . import config

# Endereço do servidor de licenças (Cloudflare Worker). Preenchido após o deploy.
LICENSE_SERVER = "https://api.mergedesk.com.br"
# Chave pública Ed25519 (não é segredo). A privada fica só no servidor.
PUBLIC_KEY_B64 = "yf7zBcb/cSQGcIX8snDvug0pf6T6egMSUT6gTr94aMA="

REFRESH_EVERY_S = 6 * 3600         # reconfere com o servidor a cada 6 h
_STATE_FILE = "license.json"
_LOCK = threading.Lock()
_LAST_ERR = {"msg": ""}

MSG_NO_KEY = "Ative sua licença do MergeDesk para usar as ferramentas de análise."


# ------------------------------------------------------------------ configuração
def server_url() -> str:
    try:
        cfg = config.load_config()
        return (cfg.get("update_url") or LICENSE_SERVER or "").strip().rstrip("/")
    except Exception:
        return (LICENSE_SERVER or "").strip().rstrip("/")


def enforced() -> bool:
    return bool(server_url())


def _key_from_cfg() -> str:
    try:
        return (config.load_config().get("license_key") or "").strip()
    except Exception:
        return ""


def norm_key(k: str) -> str:
    raw = "".join(ch for ch in (k or "").upper() if ch.isalnum())
    body = raw[3:] if raw.startswith("SFA") else raw
    if len(body) != 16:
        return ""
    return "SFA-" + "-".join(body[i:i + 4] for i in range(0, 16, 4))


def machine_id() -> str:
    """Identificador estável deste computador (MachineGuid do Windows, com hash)."""
    guid = ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                            0, winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)) as k:
            guid = str(winreg.QueryValueEx(k, "MachineGuid")[0])
    except Exception:
        guid = ""
    if not guid:
        import uuid
        guid = f"{uuid.getnode():x}"
    return hashlib.sha256(("sfa|" + guid).encode()).hexdigest()[:32]


def machine_name() -> str:
    try:
        return socket.gethostname()[:60]
    except Exception:
        return ""


# ------------------------------------------------------------------ estado local
def _state_path():
    return config.DATA_DIR / _STATE_FILE


def _load() -> dict:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(st: dict) -> None:
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _state_path().write_text(json.dumps(st), encoding="utf-8")
    except Exception:
        pass


def _b64url_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_token(token: str) -> dict | None:
    """Confere a assinatura e devolve o conteúdo da autorização (ou None)."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        body_s, sig_s = (token or "").split(".", 1)
        body, sig = _b64url_dec(body_s), _b64url_dec(sig_s)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY_B64)).verify(sig, body)
        return json.loads(body.decode("utf-8"))
    except Exception:
        return None


# ------------------------------------------------------------------ servidor
def _post(path: str, payload: dict, timeout: float = 10.0) -> tuple[int, dict]:
    from . import __version__
    data = json.dumps({**payload, "version": __version__}).encode("utf-8")
    req = urllib.request.Request(server_url() + path, data=data, method="POST", headers={
        "content-type": "application/json", "User-Agent": f"MergeDesk/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")
        except Exception:
            return e.code, {}


def _accept(token: str, key: str) -> dict | None:
    p = verify_token(token)
    if not p or p.get("k") != key or p.get("m") != machine_id():
        return None
    st = _load()
    st.update({"key": key, "token": token, "checked_at": time.time(),
               "max_seen": max(time.time(), float(st.get("max_seen") or 0))})
    _save(st)
    return p


def request_trial_code(name: str, email: str, fund: str = "") -> dict:
    """Pede ao servidor o código do teste grátis, enviado ao e-mail informado. Devolve {ok, code_sent} ou {ok: False, error}.
    code_sent False: este computador já tem teste (ou o servidor ainda não pede código) e o teste sai direto."""
    if not enforced():
        return {"ok": False, "error": "Servidor de licenças não configurado neste app."}
    try:
        code, d = _post("/v1/trial/codigo", {"machine": machine_id(), "machine_name": machine_name(),
                                             "name": (name or "").strip(), "email": (email or "").strip(),
                                             "fund": (fund or "").strip()})
    except Exception:
        return {"ok": False, "error": "Sem conexão com o servidor. Verifique a internet e tente de novo."}
    if code == 404:
        return {"ok": True, "code_sent": False}
    if code != 200:
        return {"ok": False, "status_code": code, "error": d.get("error") or f"Não foi possível enviar o código (erro {code})."}
    return {"ok": True, "code_sent": bool(d.get("code_sent"))}


def start_trial(name: str, email: str, fund: str = "", codigo: str = "") -> dict:
    """Pede o teste grátis (um por computador), com o código que chegou por e-mail. Devolve {ok, error?, status}."""
    if not enforced():
        return {"ok": False, "error": "Servidor de licenças não configurado neste app."}
    try:
        code, d = _post("/v1/trial", {"machine": machine_id(), "machine_name": machine_name(),
                                      "name": (name or "").strip(), "email": (email or "").strip(),
                                      "fund": (fund or "").strip(), "code": (codigo or "").strip()})
    except Exception:
        return {"ok": False, "error": "Sem conexão com o servidor. Verifique a internet e tente de novo."}
    if code != 200 or not d.get("token") or not d.get("key"):
        return {"ok": False, "error": d.get("error") or f"Não foi possível iniciar o teste (erro {code})."}
    k = norm_key(d["key"])
    if not _accept(d["token"], k):
        return {"ok": False, "error": "Resposta do servidor inválida (assinatura não confere)."}
    try:
        config.save_config({"license_key": k})
    except Exception:
        pass
    return {"ok": True, "status": status(), "existing": bool(d.get("existing"))}


def _running_jobs() -> int:
    try:
        from . import jobs
        with jobs._LOCK:
            return sum(1 for j in jobs._JOBS.values()
                       if j.get("status") in ("queued", "running") and not j.get("sample"))
    except Exception:
        return 0


def consume(kind: str = "") -> None:
    """Registra uma análise concluída (desconta do teste grátis). Offline: fica pendente e é
    enviada na próxima conferência."""
    if not enforced():
        return
    with _LOCK:
        st = _load()
        key = norm_key(st.get("key") or _key_from_cfg())
        if not key:
            return
        st["pending_uses"] = int(st.get("pending_uses") or 0) + 1
        _save(st)
    threading.Thread(target=_flush_uses, args=(kind,), daemon=True).start()


def _flush_uses(kind: str = "") -> None:
    with _LOCK:
        st = _load()
        n = int(st.get("pending_uses") or 0)
        key = norm_key(st.get("key") or _key_from_cfg())
        if n <= 0 or not key:
            return
        try:
            code, d = _post("/v1/use", {"key": key, "machine": machine_id(), "kind": kind, "count": n})
        except Exception:
            return
        if code == 200 and d.get("token"):
            st = _load(); st["pending_uses"] = max(0, int(st.get("pending_uses") or 0) - n); _save(st)
            _accept(d["token"], key)


def activate(key: str) -> dict:
    """Ativa a chave neste computador. Devolve {ok, error?, status}."""
    if not enforced():
        return {"ok": False, "error": "Servidor de licenças não configurado neste app."}
    k = norm_key(key)
    if not k:
        return {"ok": False, "error": "Chave em formato inválido. Ela tem o formato SFA-XXXX-XXXX-XXXX-XXXX."}
    try:
        code, d = _post("/v1/activate", {"key": k, "machine": machine_id(), "name": machine_name()})
    except Exception:
        return {"ok": False, "error": "Sem conexão com o servidor de licenças. Verifique a internet e tente de novo."}
    if code != 200 or not d.get("token"):
        return {"ok": False, "error": d.get("error") or f"Não foi possível ativar (erro {code})."}
    if not _accept(d["token"], k):
        return {"ok": False, "error": "Resposta do servidor inválida (assinatura não confere)."}
    try:                                   # guarda a chave também nas configurações (usada nas atualizações)
        config.save_config({"license_key": k})
    except Exception:
        pass
    return {"ok": True, "status": status()}


def refresh(force: bool = False) -> None:
    """Reconfere com o servidor (silencioso). Mantém a última autorização se estiver offline."""
    if not enforced():
        return
    with _LOCK:
        st = _load()
        key = norm_key(st.get("key") or _key_from_cfg())
        if not key:
            return
        p = verify_token(st.get("token") or "")
        every = REFRESH_EVERY_S if (p and p.get("st") == "active") else 900   # bloqueado: reconfere a cada 15 min
        if not force and time.time() - float(st.get("checked_at") or 0) < every:
            return
    _flush_uses()
    with _LOCK:
        st = _load()
        try:
            code, d = _post("/v1/check", {"key": key, "machine": machine_id()})
        except Exception:
            _LAST_ERR["msg"] = "offline"
            return
        _LAST_ERR["msg"] = ""
        if code == 200 and d.get("token"):
            _accept(d["token"], key)
        elif code in (404, 409):
            # chave excluída ou computador desvinculado: descarta a autorização local
            st.pop("token", None)
            st["revoked_msg"] = d.get("error") or "Licença desvinculada deste computador."
            st["checked_at"] = time.time()
            _save(st)


def deactivate() -> dict:
    """Uso interno/suporte: o app NÃO oferece mais esse botão. Uma chave fica presa ao primeiro
    computador; trocar de computador é feito pelo suporte no painel."""
    st = _load()
    key = norm_key(st.get("key") or _key_from_cfg())
    if key and enforced():
        try:
            _post("/v1/deactivate", {"key": key, "machine": machine_id()})
        except Exception:
            pass
    _save({})
    try:
        config.save_config({"license_key": ""})
    except Exception:
        pass
    return {"ok": True}


# ------------------------------------------------------------------ situação atual
def status() -> dict:
    """Situação da licença neste computador, pronta para a interface."""
    if not enforced():
        return {"enforced": False, "ok": True}
    st = _load()
    key = norm_key(st.get("key") or _key_from_cfg())
    base = {"enforced": True, "key_masked": (key[:8] + "…" + key[-4:]) if key else "", "key": key,
            "machine": machine_name()}
    if not key:
        return {**base, "ok": False, "code": "sem_licenca", "msg": MSG_NO_KEY}
    p = verify_token(st.get("token") or "")
    if not p or p.get("k") != key or p.get("m") != machine_id():
        msg = st.get("revoked_msg") or "Não foi possível confirmar sua licença. Conecte-se à internet e clique em Verificar."
        return {**base, "ok": False, "code": "nao_confirmada", "msg": msg}
    now = time.time()
    clock_back = now + 86400 < float(st.get("max_seen") or 0)      # relógio do PC voltado p/ trás
    trial = bool(p.get("tr"))
    info = {**base, "customer": p.get("cu", ""), "plan": p.get("pl", ""), "paid_until": p.get("pu", ""),
            "phase": p.get("phase", ""), "checked_at": st.get("checked_at"),
            "offline_until": p.get("exp"), "grace_end": p.get("ge"),
            "trial": trial, "sales_url": p.get("su", ""), "sales_email": p.get("se", ""),
            "email": p.get("em", ""), "contact": p.get("ct", "")}
    if trial:
        left = max(0, int(p.get("ul") or 0) - int(st.get("pending_uses") or 0))
        info.update({"uses_left": left, "max_uses": int(p.get("ux") or 0), "trial_end": p.get("pu", "")})
        if p.get("st") == "active" and left <= 0:
            return {**info, "ok": False, "code": "teste_encerrado",
                    "msg": f"Seu teste terminou: você usou as {info['max_uses']} análises do período grátis. "
                           "Assine o MergeDesk para continuar usando."}
    if p.get("st") != "active":
        return {**info, "ok": False, "code": p.get("st") or "bloqueada",
                "msg": p.get("msg") or "Sua licença está bloqueada."}
    if clock_back or now > float(p.get("exp") or 0):
        return {**info, "ok": False, "code": "expirada_offline",
                "msg": "Faz tempo que o app não confere a licença. Conecte-se à internet e clique em Verificar."}
    if now > max(float(st.get("max_seen") or 0), 0):
        st["max_seen"] = now
        _save(st)
    out = {**info, "ok": True, "code": p.get("phase") or "em_dia", "msg": p.get("msg", "")}
    if p.get("phase") in ("carencia", "teste"):
        out["days_left"] = max(0, int((float(p.get("ge") or 0) - now) // 86400))
    return out


def blocked_message() -> str | None:
    """Mensagem de bloqueio se a licença não permitir usar as ferramentas agora; None se liberado."""
    s = status()
    if not s.get("ok"):
        return s.get("msg") or MSG_NO_KEY
    if s.get("trial") and int(s.get("uses_left") or 0) - _running_jobs() <= 0:
        return "As análises em andamento já usam o restante do seu teste grátis. Aguarde terminarem."
    return None


_OFFER = {"t": 0.0, "v": None}


def offer() -> dict | None:
    """Planos e preços do servidor (/v1/offer), com cache de 10 min. None se indisponível."""
    if not enforced():
        return None
    if _OFFER["v"] is not None and time.time() - _OFFER["t"] < 600:
        return _OFFER["v"]
    try:
        from . import __version__
        req = urllib.request.Request(server_url() + "/v1/offer", headers={"User-Agent": f"MergeDesk/{__version__}"})
        with urllib.request.urlopen(req, timeout=8) as r:
            v = json.loads(r.read().decode("utf-8", "replace"))
        if isinstance(v, dict) and v.get("plans"):
            _OFFER.update({"t": time.time(), "v": v})
    except Exception:
        pass
    return _OFFER["v"]


def checkout(plan: str, cycle: str, cpf_cnpj: str, name: str = "", fund: str = "", email: str = "",
             method: str = "pix") -> dict:
    """Gera a cobrança (Asaas) para assinar. Se o app tem licença (teste/vencida), o pagamento vai
    para a MESMA chave e o app destrava sozinho quando o pagamento confirma."""
    if not enforced():
        return {"ok": False, "error": "Servidor de licenças não configurado neste app."}
    s = status()
    st = _load()
    key = norm_key(st.get("key") or _key_from_cfg())
    body = {"plan": plan, "cycle": cycle, "cpfCnpj": cpf_cnpj,
            "name": (name or s.get("contact") or s.get("customer") or "").strip(),
            "fund": (fund or s.get("customer") or "").strip(),
            "email": (email or s.get("email") or "").strip(),
            "key": key, "machine": machine_id(), "method": "card" if method == "card" else "pix"}
    try:
        code, d = _post("/v1/checkout", body, timeout=30)
    except Exception:
        return {"ok": False, "error": "Sem conexão com o servidor. Verifique a internet e tente de novo."}
    if code != 200 or not d.get("order"):
        return {"ok": False, "error": d.get("error") or f"Não foi possível gerar a cobrança (erro {code})."}
    return {"ok": True, **d}


def team_keys() -> dict:
    """Chaves do mesmo cliente/assinatura (uma por computador), para distribuir à equipe."""
    if not enforced():
        return {"keys": []}
    st = _load()
    key = norm_key(st.get("key") or _key_from_cfg())
    if not key:
        return {"keys": []}
    try:
        code, d = _post("/v1/group", {"key": key, "machine": machine_id()})
    except Exception:
        return {"keys": [], "error": "offline"}
    return {"keys": d.get("keys", []) if code == 200 else [], "key": key}


def start_background() -> None:
    """Reconfere ao abrir e periodicamente, sem travar a interface."""
    if not enforced():
        return

    def loop():
        refresh(force=True)
        while True:
            time.sleep(600)
            try:
                refresh()
            except Exception:
                pass
    threading.Thread(target=loop, daemon=True).start()
