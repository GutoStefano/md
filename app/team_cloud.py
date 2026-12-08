"""Equipe na nuvem do MergeDesk — histórico compartilhado com criptografia de ponta a ponta.

Garantias:
- Cada arquivo é cifrado NESTE computador (AES-256-GCM) antes de sair. O servidor guarda só blocos
  cifrados com ids opacos: não vê conteúdo, nomes de empresas nem nomes de arquivos.
- A chave da equipe (32 bytes) existe só nos computadores da equipe. Ela viaja "embrulhada" para a
  chave pública X25519 de cada computador; a chave privada fica protegida pelo Windows (DPAPI).
- Computador novo entra por aprovação de um colega (com código de segurança para conferir) ou com o
  código da equipe (mostrado uma vez a quem cria a equipe; também serve de recuperação).
- Só RESULTADOS sobem (pasta de relatórios). O CIM e as planilhas do broker nunca saem do PC.

Os relatórios dos colegas são decifrados em <dados>/equipe/nuvem, que entra em config.output_dirs():
o Histórico, a Home e as prévias funcionam sem mudança.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config

DIR = config.DATA_DIR / "equipe"
CACHE = DIR / "nuvem"
_STATE = DIR / "estado.json"
_DEV_KEY = DIR / "computador.chave"      # chave privada X25519 (DPAPI)
_TEAM_KEY = DIR / "equipe.chave"          # chave da equipe (DPAPI)
_RECOVERY = DIR / "codigo.pendente"       # código da equipe até a pessoa confirmar que guardou (DPAPI)
_EXTS = {".pptx", ".pdf", ".json", ".md", ".html", ".xlsx"}
_MAGIC = b"SFT1"
_SYNC_EVERY = 180
_lock = threading.RLock()
_status = {"state": "desligado", "error": "", "devices": [], "team": "", "last_sync": "", "queue": 0}
_wake = threading.Event()


# ------------------------------------------------------------------ utilidades
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Protege/abre bytes com a conta do Windows (copiar a pasta para outro PC não abre)."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    inp = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 0x01, ctypes.byref(out)):
        raise OSError("DPAPI falhou")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _save_secret(path: Path, data: bytes) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_dpapi(data, True))


def _load_secret(path: Path) -> bytes | None:
    try:
        return _dpapi(path.read_bytes(), False)
    except Exception:
        return None


def _load_state() -> dict:
    try:
        return json.loads(_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"downloaded": {}, "uploaded": {}, "queue": []}


def _save_state(st: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = _STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_STATE)


# ------------------------------------------------------------------ criptografia
def _device_key():
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    raw = _load_secret(_DEV_KEY)
    if raw:
        return X25519PrivateKey.from_private_bytes(raw)
    k = X25519PrivateKey.generate()
    from cryptography.hazmat.primitives import serialization as s
    _save_secret(_DEV_KEY, k.private_bytes(s.Encoding.Raw, s.PrivateFormat.Raw, s.NoEncryption()))
    return k


def _pub_bytes(priv) -> bytes:
    from cryptography.hazmat.primitives import serialization as s
    return priv.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)


def fingerprint(pub: bytes) -> str:
    """Código de segurança (o colega confere o mesmo código nos dois computadores)."""
    h = hashlib.sha256(b"sfa-team-fp" + pub).hexdigest().upper()
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def _kek(shared: bytes, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"sfa-team-wrap").derive(shared)


def wrap_for(team_key: bytes, recipient_pub: bytes) -> str:
    """Embrulha a chave da equipe para a chave pública de um computador (X25519 + HKDF + AES-GCM)."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    eph = X25519PrivateKey.generate()
    eph_pub = _pub_bytes(eph)
    kek = _kek(eph.exchange(X25519PublicKey.from_public_bytes(recipient_pub)), eph_pub + recipient_pub)
    nonce = secrets.token_bytes(12)
    return _b64(eph_pub + nonce + AESGCM(kek).encrypt(nonce, team_key, b"sfa-team-key"))


def unwrap(blob: str, priv) -> bytes:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = _unb64(blob)
    eph_pub, nonce, ct = raw[:32], raw[32:44], raw[44:]
    kek = _kek(priv.exchange(X25519PublicKey.from_public_bytes(eph_pub)), eph_pub + _pub_bytes(priv))
    return AESGCM(kek).decrypt(nonce, ct, b"sfa-team-key")


_ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # sem 0/O/1/I


def new_recovery_code() -> str:
    c = "".join(secrets.choice(_ALPHA) for _ in range(24))   # ~120 bits
    return "-".join(c[i:i + 4] for i in range(0, 24, 4))


def _norm_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch in _ALPHA)


def _code_kek(code: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(_norm_code(code).encode())


def wrap_with_code(team_key: bytes, code: str) -> tuple[str, str]:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return _b64(salt), _b64(nonce + AESGCM(_code_kek(code, salt)).encrypt(nonce, team_key, b"sfa-team-recovery"))


def unwrap_with_code(salt: str, wrap: str, code: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = _unb64(wrap)
    return AESGCM(_code_kek(code, _unb64(salt))).decrypt(raw[:12], raw[12:], b"sfa-team-recovery")


def verifier(team_key: bytes) -> str:
    return _b64(hmac.new(team_key, b"sfa-team-verifier", hashlib.sha256).digest())


def obj_id(team_key: bytes, name: str) -> str:
    """Id opaco e estável por arquivo (o servidor não deduz o nome)."""
    return hmac.new(team_key, b"obj:" + name.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def seal(team_key: bytes, oid: str, name: str, data: bytes, mtime: float) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    head = json.dumps({"name": name, "mtime": mtime}, ensure_ascii=False).encode("utf-8")
    plain = len(head).to_bytes(4, "big") + head + data
    nonce = secrets.token_bytes(12)
    return _MAGIC + nonce + AESGCM(team_key).encrypt(nonce, plain, oid.encode())   # id no AAD: não dá p/ trocar blobs


def open_sealed(team_key: bytes, oid: str, blob: bytes) -> tuple[dict, bytes]:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if blob[:4] != _MAGIC:
        raise ValueError("formato desconhecido")
    plain = AESGCM(team_key).decrypt(blob[4:16], blob[16:], oid.encode())
    n = int.from_bytes(plain[:4], "big")
    return json.loads(plain[4:4 + n].decode("utf-8")), plain[4 + n:]


# ------------------------------------------------------------------ servidor
def _ident() -> tuple[str, str]:
    from . import license as lic
    try:
        key = lic.norm_key(lic._load().get("key") or lic._key_from_cfg())
    except Exception:
        key = ""
    return key, lic.machine_id()


def _call(path: str, payload: dict | None = None, timeout: float = 20.0) -> tuple[int, dict]:
    from . import license as lic
    key, machine = _ident()
    return lic._post(path, {**(payload or {}), "key": key, "machine": machine}, timeout=timeout)


def _bin(method: str, path: str, data: bytes | None = None, headers: dict | None = None, timeout: float = 120.0):
    from . import license as lic
    from . import __version__
    key, machine = _ident()
    h = {"X-License-Key": key, "X-Machine": machine, "User-Agent": f"MergeDesk/{__version__}"}
    h.update(headers or {})
    if data is not None:
        h["content-type"] = "application/octet-stream"
    req = urllib.request.Request(lic.server_url() + path, data=data, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------------ estado da equipe
def enabled() -> bool:
    """Nuvem só quando NÃO há pasta da empresa configurada (a pasta própria tem prioridade)."""
    from . import license as lic
    return lic.enforced() and not (config.load_config().get("team_dir") or "").strip()


def team_key() -> bytes | None:
    return _load_secret(_TEAM_KEY)


def _set(**kw) -> None:
    with _lock:
        _status.update(kw)


def status() -> dict:
    with _lock:
        st = dict(_status)
    priv = None
    try:
        priv = _device_key()
    except Exception:
        pass
    st["my_fp"] = fingerprint(_pub_bytes(priv)) if priv else ""
    st["recovery_code"] = (_load_secret(_RECOVERY) or b"").decode() or None
    st["mode"] = "pasta" if (config.load_config().get("team_dir") or "").strip() else "nuvem"
    return st


def author(saved: str, host: str) -> str:
    """Quem fez a análise, para o Histórico: o nome gravado no relatório; nos relatórios antigos
    (sem nome), o nome de quem usa o computador que gerou (este PC ou um colega da equipe na nuvem).
    Vazio se não houver nome conhecido (a tela então mostra o nome do computador)."""
    saved = " ".join(str(saved or "").split())
    if saved or not host:
        return saved
    import socket
    h = host.strip().lower()
    if h == (socket.gethostname() or "").strip().lower():
        return config.user_name()
    with _lock:
        devs = list(_status.get("devices") or [])
    for d in devs:
        if (d.get("name") or "").strip().lower() == h and (d.get("person") or "").strip():
            return d["person"].strip()
    return _folder_people().get(h, "")


# ------------------------------------------------------------------ nomes na pasta da empresa
# No modo "pasta da empresa" não há servidor: cada PC deixa um arquivinho
# <pasta da equipe>\_pessoas\<computador>.json com o nome de quem o usa. Assim o Histórico
# dos colegas mostra o nome também nas análises antigas (gravadas só com o computador).
_PEOPLE_DIR = "_pessoas"
_people_cache: dict = {"t": 0.0, "dir": "", "map": {}}


def publish_name_to_folder() -> None:
    try:
        td = config.team_dir()
        import socket
        host = (socket.gethostname() or "").strip()
        if not td or not host or not td.exists():
            return
        f = td / _PEOPLE_DIR / ("".join(c if c.isalnum() or c in "-_." else "_" for c in host) + ".json")
        name = config.user_name()
        if not name:
            f.unlink(missing_ok=True)
        else:
            data = {"host": host, "name": name}
            try:
                if json.loads(f.read_text(encoding="utf-8")) == data:
                    return
            except Exception:
                pass
            f.parent.mkdir(exist_ok=True)
            f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        _people_cache["t"] = 0.0
    except Exception:
        pass


def _folder_people() -> dict:
    td = config.team_dir()
    if not td:
        return {}
    now = time.time()
    if _people_cache["dir"] == str(td) and now - _people_cache["t"] < 60:
        return _people_cache["map"]
    m = {}
    try:
        for f in (td / _PEOPLE_DIR).glob("*.json"):
            try:
                j = json.loads(f.read_text(encoding="utf-8"))
                h, n = str(j.get("host") or "").strip().lower(), " ".join(str(j.get("name") or "").split())[:60]
                if h and n:
                    m[h] = n
            except Exception:
                continue
    except Exception:
        pass
    _people_cache.update(t=now, dir=str(td), map=m)
    return m


def refresh() -> dict:
    """Fala com o servidor: registra este PC, cria a equipe (1º PC) ou recebe a chave (aprovado)."""
    from . import license as lic
    if not enabled():
        _set(state="desligado", error="")
        return status()
    priv = _device_key()
    pub = _pub_bytes(priv)
    code, d = _call("/v1/team/status", {"pub": _b64(pub), "fp": fingerprint(pub), "name": lic.machine_name(),
                                        "person": config.user_name()})
    if code == 403 and d.get("code") == "sem_equipe":
        _set(state="sem_equipe", error="", devices=[])
        return status()
    if code != 200:
        _set(state="erro", error=d.get("error") or f"Servidor respondeu {code}.")
        return status()
    _set(team=d.get("team", ""), devices=d.get("devices", []))
    if not d.get("has_key"):                                   # primeiro computador: cria a equipe
        k = secrets.token_bytes(32)
        rc = new_recovery_code()
        salt, rwrap = wrap_with_code(k, rc)
        c2, d2 = _call("/v1/team/init", {"wrap": wrap_for(k, pub), "recovery": {"salt": salt, "wrap": rwrap},
                                         "verifier": verifier(k)})
        if c2 == 200:
            _save_secret(_TEAM_KEY, k)
            _save_secret(_RECOVERY, rc.encode())
            return refresh()
        if c2 != 409:
            _set(state="erro", error=d2.get("error") or "Não consegui criar a equipe.")
            return status()
        return refresh()                                       # outro PC criou ao mesmo tempo
    if d.get("me") == "active" and d.get("wrap"):
        if not team_key():
            try:
                _save_secret(_TEAM_KEY, unwrap(d["wrap"], priv))
            except Exception:
                _set(state="erro", error="Não consegui abrir a chave da equipe neste computador.")
                return status()
        _set(state="pronto", error="")
    else:
        _set(state="pendente", error="")
    return status()


def approve(device_id: str) -> dict:
    k = team_key()
    dev = next((x for x in _status.get("devices", []) if x.get("id") == device_id and x.get("status") == "pending"), None)
    if not k or not dev or not dev.get("pub"):
        return {"ok": False, "error": "Pedido não encontrado. Atualize e tente de novo."}
    code, d = _call("/v1/team/approve", {"device": device_id, "wrap": wrap_for(k, _unb64(dev["pub"]))})
    refresh()
    return {"ok": code == 200, "error": d.get("error", "")}


def deny(device_id: str) -> dict:
    code, d = _call("/v1/team/deny", {"device": device_id})
    refresh()
    return {"ok": code == 200, "error": d.get("error", "")}


def join_with_code(code_text: str) -> dict:
    code, d = _call("/v1/team/recovery")
    if code != 200:
        return {"ok": False, "error": d.get("error") or "Não consegui falar com o servidor."}
    try:
        k = unwrap_with_code(d["salt"], d["wrap"], code_text)
    except Exception:
        return {"ok": False, "error": "Código da equipe incorreto."}
    priv = _device_key()
    c2, d2 = _call("/v1/team/join", {"wrap": wrap_for(k, _pub_bytes(priv)), "verifier": verifier(k)})
    if c2 != 200:
        return {"ok": False, "error": d2.get("error") or "Não foi possível entrar na equipe."}
    _save_secret(_TEAM_KEY, k)
    refresh()
    sync_soon()
    return {"ok": True}


def recovery_ack() -> None:
    """A pessoa confirmou que guardou o código da equipe: apaga a cópia local."""
    try:
        _RECOVERY.unlink()
    except FileNotFoundError:
        pass


# ------------------------------------------------------------------ sincronização
def enqueue(base: str, stamp: str) -> None:
    """Chamado quando um relatório fica pronto (config.mirror_outputs)."""
    if not enabled():
        return
    with _lock:
        st = _load_state()
        for f in config.OUTPUTS_DIR.glob(f"{base}_{stamp}.*"):
            if f.suffix.lower() in _EXTS and f.name not in st["queue"]:
                st["queue"].append(f.name)
        _save_state(st)
    sync_soon()


def enqueue_all_existing() -> int:
    """Envia para a equipe os relatórios que este PC já tinha (botão em Configurações)."""
    with _lock:
        st = _load_state()
        n = 0
        for f in sorted(config.OUTPUTS_DIR.iterdir()):
            if f.is_file() and f.suffix.lower() in _EXTS and not f.name.startswith("~") \
                    and f.name not in st["queue"] and f.name not in st["uploaded"].values():
                st["queue"].append(f.name)
                n += 1
        _save_state(st)
    sync_soon()
    return n


def delete_remote(filenames: list[str]) -> str:
    """Apaga da equipe os arquivos que ESTE PC enviou. Devolve erro (ou '')."""
    k = team_key()
    if not k or not enabled():
        return ""
    with _lock:
        st = _load_state()
        err = ""
        for name in filenames:
            oid = obj_id(k, name)
            if oid in st["uploaded"]:
                code, d = _call("/v1/team/del", {"id": oid})
                if code == 200:
                    st["uploaded"].pop(oid, None)
                else:
                    err = d.get("error") or "Não consegui apagar da equipe."
            if name in st["queue"]:
                st["queue"].remove(name)
        _save_state(st)
    return err


def _sync_once() -> None:
    k = team_key()
    if _status.get("state") != "pronto" or not k:
        return
    _, machine = _ident()
    with _lock:
        st = _load_state()
        queue = list(st["queue"])
    for name in queue:                                       # 1) envia o que ficou pronto aqui
        f = config.OUTPUTS_DIR / name
        if f.is_file():
            oid = obj_id(k, name)
            try:
                _bin("POST", "/v1/team/put", seal(k, oid, name, f.read_bytes(), f.stat().st_mtime), {"X-Obj-Id": oid})
                mine = True
            except urllib.error.HTTPError as e:
                if e.code != 403:
                    raise
                mine = False                                 # já está na equipe, enviado por outro PC: não trava a fila
            with _lock:
                st = _load_state()
                if mine:
                    st["uploaded"][oid] = name
                if name in st["queue"]:
                    st["queue"].remove(name)
                _save_state(st)
        else:
            with _lock:
                st = _load_state()
                if name in st["queue"]:
                    st["queue"].remove(name)
                _save_state(st)
    own_pipe = _push_pipeline(k)                             # 1b) pipeline deste PC (se mudou)
    own_mod = _push_modelo(k)                                # 1c) modelo dos relatórios do fundo salvo aqui (se mudou)
    code, lst = _call("/v1/team/list")                       # 2) baixa o que os colegas geraram
    if code != 200:
        raise IOError(lst.get("error") or f"lista {code}")
    CACHE.mkdir(parents=True, exist_ok=True)
    with _lock:
        st = _load_state()
    live = st.setdefault("live", {})                         # pipeline dos colegas: oid -> {name, ts}
    for o in lst.get("objects", []):
        oid = o["id"]
        if oid in (own_pipe, own_mod):
            continue
        if oid in live:                                      # arquivo "vivo": baixa de novo quando muda
            if live[oid].get("ts") != o.get("ts"):
                _, data = open_sealed(k, oid, _bin("GET", f"/v1/team/get/{oid}"))
                _save_live(live[oid]["name"], data)
                live[oid]["ts"] = o.get("ts")
                with _lock:
                    cur = _load_state()
                    cur.setdefault("live", {})[oid] = live[oid]
                    _save_state(cur)
            continue
        if oid in st["downloaded"] or oid in st["uploaded"]:
            continue
        blob = _bin("GET", f"/v1/team/get/{oid}")
        meta, data = open_sealed(k, oid, blob)
        name = Path(meta.get("name", "")).name
        if (name.startswith(_PIPE_PREFIX) or name.startswith(_MOD_PREFIX)) and name.endswith(".json"):
            _save_live(name, data)
            live[oid] = {"name": name, "ts": o.get("ts")}
            with _lock:
                cur = _load_state()
                cur.setdefault("live", {})[oid] = live[oid]
                _save_state(cur)
            continue
        if not name or Path(name).suffix.lower() not in _EXTS:
            continue
        if o.get("by") == machine and (config.OUTPUTS_DIR / name).exists():
            st["uploaded"][oid] = name                       # é meu e já está aqui
        else:
            dest = CACHE / name
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
            try:
                os.utime(dest, (meta.get("mtime") or time.time(),) * 2)
            except Exception:
                pass
            st["downloaded"][oid] = name
        with _lock:
            cur = _load_state()
            cur["downloaded"].update(st["downloaded"])
            cur["uploaded"].update(st["uploaded"])
            _save_state(cur)
    gone = set(lst.get("deleted", []))                       # 3) aplica o que os colegas apagaram
    if gone:
        with _lock:
            st = _load_state()
            for oid in list(st["downloaded"]):
                if oid in gone:
                    try:
                        (CACHE / st["downloaded"][oid]).unlink()
                    except FileNotFoundError:
                        pass
                    st["downloaded"].pop(oid)
            _save_state(st)
    with _lock:
        q = len(_load_state()["queue"])
    _set(last_sync=time.strftime("%d/%m %H:%M"), queue=q, error="")


# ------------------------------------------------------------------ pipeline de deals (arquivo "vivo")
# Ao contrário dos relatórios (enviados uma vez), o arquivo de eventos do pipeline de cada PC
# muda o tempo todo: é reenviado quando muda e baixado de novo quando o do colega muda.
_PIPE_PREFIX = "_pipeline_"


def _push_pipeline(k: bytes) -> str:
    """Envia o pipeline deste PC se mudou desde o último envio. Devolve o id do objeto."""
    from . import pipeline
    own = pipeline.own_path()
    name = _PIPE_PREFIX + own.name
    oid = obj_id(k, name)
    if own.is_file():
        mt = own.stat().st_mtime
        with _lock:
            sent = _load_state().get("live_up")
        if sent != mt:
            _bin("POST", "/v1/team/put", seal(k, oid, name, own.read_bytes(), mt), {"X-Obj-Id": oid})
            with _lock:
                cur = _load_state()
                cur["live_up"] = mt
                _save_state(cur)
    return oid


def _save_pipeline(name: str, data: bytes) -> None:
    from . import pipeline
    pipeline.CLOUD_CACHE.mkdir(parents=True, exist_ok=True)
    dest = pipeline.CLOUD_CACHE / Path(name).name
    tmp = dest.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(dest)


# Modelo dos relatórios do fundo (app/modelo.py): também "vivo", um arquivo por computador; vale o salvo por último.
_MOD_PREFIX = "_modelo_"


def _push_modelo(k: bytes) -> str:
    """Envia o modelo do fundo salvo neste PC se mudou desde o último envio. Devolve o id do objeto."""
    from . import modelo, pipeline
    name = _MOD_PREFIX + pipeline.machine() + ".json"
    oid = obj_id(k, name)
    own = modelo.FUNDO_MEU
    if own.is_file():
        mt = own.stat().st_mtime
        with _lock:
            sent = _load_state().get("live_up_modelo")
        if sent != mt:
            _bin("POST", "/v1/team/put", seal(k, oid, name, own.read_bytes(), mt), {"X-Obj-Id": oid})
            with _lock:
                cur = _load_state()
                cur["live_up_modelo"] = mt
                _save_state(cur)
    return oid


def _save_live(name: str, data: bytes) -> None:
    if Path(name).name.startswith(_MOD_PREFIX):
        from . import modelo
        modelo.NUVEM.mkdir(parents=True, exist_ok=True)
        dest = modelo.NUVEM / Path(name).name
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(dest)
    else:
        _save_pipeline(name, data)


def sync_soon() -> None:
    _wake.set()


def _loop() -> None:
    time.sleep(8)
    while True:
        try:
            if enabled():
                refresh()                                    # estado + pedidos de aprovação novos
                _sync_once()
            else:
                _set(state="desligado")
        except Exception as e:  # noqa: BLE001 — sem internet etc.: tenta de novo depois
            _set(error="Sem conexão com a nuvem da equipe agora; tento de novo em alguns minutos.")
            _ = e
        _wake.wait(_SYNC_EVERY)
        _wake.clear()


def start_background() -> None:
    threading.Thread(target=_loop, daemon=True, name="equipe-nuvem").start()
