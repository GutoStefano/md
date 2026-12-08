"""Base de empresas da Prospecção (Receita Federal, versão enxuta) baixada do servidor do MergeDesk.

Na primeira vez que a pessoa usa a Prospecção, o app baixa a base (~270 MB, em partes de ~95 MB),
confere o SHA-256 de cada parte e do arquivo final e guarda em <dados>/rfb/rfb_base_AAAAMM.parquet.
Quando o servidor publica um mês novo, a aba oferece "Atualizar base". O download retoma por parte:
se a internet cair, as partes já conferidas não são baixadas de novo.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.request
from pathlib import Path

from . import config

RFB_DIR = config.DATA_DIR / "rfb"
_CUR = "atual.json"
_lock = threading.Lock()
_job = {"running": False, "done": 0, "total": 0, "error": "", "version": "", "phase": ""}
_remote = {"t": 0.0, "v": None}


def _key() -> str:
    from . import license as lic
    try:
        return lic.norm_key(lic._load().get("key") or lic._key_from_cfg())
    except Exception:
        return ""


def _get(path: str, timeout: float = 30.0):
    from .license import server_url
    from . import __version__
    req = urllib.request.Request(server_url() + path, headers={
        "X-License-Key": _key(), "User-Agent": f"MergeDesk/{__version__}"})
    return urllib.request.urlopen(req, timeout=timeout)


def local_info() -> dict | None:
    """Base baixada e conferida neste computador (ou None)."""
    try:
        cur = json.loads((RFB_DIR / _CUR).read_text(encoding="utf-8"))
        f = RFB_DIR / cur["file"]
        if f.is_file() and f.stat().st_size == int(cur["size"]):
            return {**cur, "path": str(f)}
    except Exception:
        pass
    return None


def remote_info(force: bool = False) -> dict | None:
    """Versão publicada no servidor (cache de 1 h). None sem internet/licença ou se ainda não publicada."""
    if not force and _remote["v"] is not None and time.time() - _remote["t"] < 3600:
        return _remote["v"]
    try:
        with _get("/v1/rfb/meta", timeout=10) as r:
            v = json.loads(r.read().decode("utf-8", "replace"))
        if isinstance(v, dict) and v.get("version") and v.get("parts"):
            _remote.update({"t": time.time(), "v": v})
            return v
    except Exception:
        pass
    return None


def tem_atualizacao(loc: dict | None, rem: dict | None) -> str:
    """"" (nada), "nova" (mês mais novo) ou "revisao" (mesmo mês republicado com arquivo diferente; em 05/12/2026 a base
    202611 foi republicada com o modelo de faturamento treinado, e só a comparação do mês não oferecia a troca)."""
    if not (loc and rem):
        return ""
    rv, lv = str(rem.get("version") or ""), str(loc.get("version") or "")
    if rv > lv:
        return "nova"
    rs, ls = str(rem.get("sha256") or ""), str(loc.get("sha256") or "")
    return "revisao" if rv == lv and rs and ls and rs != ls else ""


def status() -> dict:
    loc, rem = local_info(), remote_info()
    with _lock:
        job = dict(_job)
    upd = tem_atualizacao(loc, rem)
    return {"local": loc, "remote": {k: rem[k] for k in ("version", "size", "rows", "label") if k in rem} if rem else None,
            "update": bool(upd), "revisao": upd == "revisao", "job": job}


def nome_final(ver: str, sha256: str) -> str:
    """Nome do arquivo baixado. Na revisão do mesmo mês o nome muda, para não sobrescrever o arquivo em uso."""
    nome = f"rfb_base_{ver}.parquet"
    return f"rfb_base_{ver}_r{sha256[:8]}.parquet" if (RFB_DIR / nome).exists() else nome


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _set(**kw) -> None:
    with _lock:
        _job.update(kw)


def _run(meta: dict) -> None:
    ver, parts = str(meta["version"]), meta["parts"]
    RFB_DIR.mkdir(parents=True, exist_ok=True)
    total = int(meta["size"])
    _set(running=True, done=0, total=total, error="", version=ver, phase="baixando")
    try:
        done = 0
        files = []
        for i, p in enumerate(parts):
            fp = RFB_DIR / f"rfb_{ver}.part{i}"
            files.append(fp)
            if fp.is_file() and fp.stat().st_size == int(p["size"]) and _sha(fp) == p["sha256"]:
                done += int(p["size"]); _set(done=done); continue          # parte já conferida (retomada)
            for attempt in range(3):
                try:
                    h = hashlib.sha256(); got = 0
                    with _get(f"/v1/rfb/{ver}/part/{i}", timeout=60) as r, open(fp, "wb") as out:
                        for b in iter(lambda: r.read(1 << 20), b""):
                            out.write(b); h.update(b); got += len(b); _set(done=done + got)
                    if got == int(p["size"]) and h.hexdigest() == p["sha256"]:
                        break
                    raise IOError("parte corrompida")
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(3 * (attempt + 1))
            done += int(p["size"]); _set(done=done)
        _set(phase="conferindo")
        final = RFB_DIR / nome_final(ver, str(meta["sha256"]))
        tmp = final.with_suffix(".tmp")
        with open(tmp, "wb") as out:
            for fp in files:
                with open(fp, "rb") as f:
                    for b in iter(lambda: f.read(1 << 20), b""):
                        out.write(b)
        if tmp.stat().st_size != total or _sha(tmp) != meta["sha256"]:
            tmp.unlink(missing_ok=True)
            raise IOError("o arquivo final não confere; tente de novo")
        tmp.replace(final)
        (RFB_DIR / _CUR).write_text(json.dumps({"version": ver, "file": final.name, "size": total,
                                                "sha256": meta["sha256"], "rows": meta.get("rows"),
                                                "label": meta.get("label", "")}), encoding="utf-8")
        for fp in files:
            fp.unlink(missing_ok=True)
        for old in RFB_DIR.glob("rfb_base_*.parquet"):          # libera o espaço da versão anterior
            if old != final:
                try:
                    old.unlink(missing_ok=True)
                except OSError:                                 # aberto numa busca: fica para a próxima atualização
                    pass
        _set(running=False, phase="pronto")
    except Exception as e:
        _set(running=False, phase="erro",
             error="Não foi possível baixar a base: " + (str(e) or "erro de conexão") + ". Verifique a internet e tente de novo.")


def start() -> dict:
    """Começa (ou retoma) o download em segundo plano."""
    with _lock:
        if _job["running"]:
            return {"ok": True, "running": True}
    meta = remote_info(force=True)
    if not meta:
        return {"ok": False, "error": "Não consegui falar com o servidor da base. Verifique a internet "
                                      "e se o app está ativado (teste grátis ou assinatura)."}
    threading.Thread(target=_run, args=(meta,), daemon=True).start()
    return {"ok": True, "running": True}
