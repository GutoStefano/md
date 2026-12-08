"""Marca d'água invisível nos arquivos gerados (PPTX, XLSX, PDF e HTML).

Cada arquivo leva um identificador da licença e do computador que o gerou, sem mudar nada do que
aparece na tela ou na impressão:
  - PPTX/XLSX: propriedade "Identificador" do documento (docProps/core.xml, dc:identifier);
  - PDF: campo /SFARef nos metadados (gravado como atualização incremental: o conteúdo original fica intacto);
  - HTML: <meta name="sfa-ref">.

Formato: SFA1-<12 hex do SHA-256 da chave>-<6 hex do computador>-<AAMMDDhhmm>. A chave em si nunca vai
no arquivo; para rastrear, cole o identificador na busca do painel admin (ele compara o hash de cada
licença) ou use scripts/ler_marca.py.

Tudo aqui é "melhor esforço": se algo falhar, o arquivo fica exatamente como estava e nada é interrompido.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

PREFIX = "SFA1"
_RX = re.compile(r"SFA1-[0-9A-F]{12}-[0-9A-F]{6}-\d{10}")


def ref() -> str:
    """Identificador desta licença + computador + momento (minuto)."""
    try:
        from . import license as L
        key = L.norm_key((L._load() or {}).get("key") or L._key_from_cfg())
        mid = L.machine_id()
    except Exception:
        key, mid = "", ""
    k = hashlib.sha256(key.encode()).hexdigest()[:12].upper() if key else "0" * 12
    m = hashlib.sha256(("m|" + mid).encode()).hexdigest()[:6].upper() if mid else "0" * 6
    return f"{PREFIX}-{k}-{m}-{_dt.datetime.now().strftime('%y%m%d%H%M')}"


def key_tag(key: str) -> str:
    """Os 12 hex que identificam uma chave (o mesmo cálculo do painel admin)."""
    return hashlib.sha256(key.strip().upper().encode()).hexdigest()[:12].upper()


# ------------------------------------------------------------------ OOXML (pptx / xlsx)
def _patch_core(xml: str, value: str) -> str | None:
    """Põe/atualiza <dc:identifier> com a declaração do namespace no próprio elemento (vale em qualquer core.xml)."""
    el = f'<dc:identifier xmlns:dc="http://purl.org/dc/elements/1.1/">{escape(value)}</dc:identifier>'
    xml = re.sub(r"<dc:identifier\b[^>]*/>", "", xml)
    xml = re.sub(r"<dc:identifier\b[^>]*>.*?</dc:identifier>", "", xml, flags=re.S)
    end = xml.rstrip()
    if not end.endswith("</cp:coreProperties>"):
        return None
    return end[: -len("</cp:coreProperties>")] + el + "</cp:coreProperties>"


def _stamp_ooxml(path: Path, value: str) -> bool:
    with zipfile.ZipFile(path) as z:                      # lê tudo e fecha (no Windows o arquivo aberto não pode ser trocado)
        names = z.namelist()
        if "docProps/core.xml" not in names:
            return False
        items = [(info, z.read(info.filename)) for info in z.infolist()]
    core = dict((i.filename, d) for i, d in items)["docProps/core.xml"].decode("utf-8")
    new = _patch_core(core, value)
    if not new or new == core:
        return False
    from xml.dom import minidom
    minidom.parseString(new.encode("utf-8"))              # XML válido, senão não mexe
    fd, tmp = tempfile.mkstemp(suffix=path.suffix, dir=str(path.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w") as out:            # mesma ordem, mesmos nomes e compressão
            for info, data in items:
                out.writestr(info, new.encode("utf-8") if info.filename == "docProps/core.xml" else data,
                             compress_type=info.compress_type)
        with zipfile.ZipFile(tmp) as chk:                 # confere antes de trocar
            if chk.testzip() is not None or value not in chk.read("docProps/core.xml").decode("utf-8"):
                raise ValueError("verificação falhou")
        os.replace(tmp, path)
        return True
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ PDF
def _stamp_pdf(path: Path, value: str) -> bool:
    from pypdf import PdfReader, PdfWriter
    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=str(path.parent))
    os.close(fd)
    try:
        w = PdfWriter(str(path), incremental=True)        # só acrescenta no fim do arquivo
        w.add_metadata({"/SFARef": value})
        with open(tmp, "wb") as fh:
            w.write(fh)
        r = PdfReader(tmp)
        if len(r.pages) != len(PdfReader(str(path)).pages) or (r.metadata or {}).get("/SFARef") != value:
            raise ValueError("verificação falhou")
        os.replace(tmp, path)
        return True
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ HTML
def _stamp_html(path: Path, value: str) -> bool:
    s = path.read_text(encoding="utf-8")
    if 'name="sfa-ref"' in s or "<head>" not in s:
        return False
    path.write_text(s.replace("<head>", f'<head>\n<meta name="sfa-ref" content="{escape(value)}">', 1), encoding="utf-8")
    return True


def stamp(path, value: str | None = None) -> str | None:
    """Grava a marca no arquivo. Nunca levanta erro: devolve o identificador ou None."""
    try:
        p = Path(path)
        if not p.is_file():
            return None
        value = value or ref()
        ext = p.suffix.lower()
        ok = (_stamp_ooxml(p, value) if ext in (".pptx", ".xlsx", ".docx")
              else _stamp_pdf(p, value) if ext == ".pdf"
              else _stamp_html(p, value) if ext in (".html", ".htm") else False)
        return value if ok else None
    except Exception:
        return None


def read(path) -> str | None:
    """Lê a marca de um arquivo (para conferência)."""
    p = Path(path)
    ext = p.suffix.lower()
    try:
        if ext in (".pptx", ".xlsx", ".docx"):
            with zipfile.ZipFile(p) as z:
                m = _RX.search(z.read("docProps/core.xml").decode("utf-8"))
        elif ext == ".pdf":
            from pypdf import PdfReader
            m = _RX.search(str((PdfReader(str(p)).metadata or {}).get("/SFARef") or ""))
        else:
            m = _RX.search(p.read_text(encoding="utf-8", errors="ignore"))
        return m.group(0) if m else None
    except Exception:
        return None
