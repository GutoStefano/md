"""Turn uploaded broker files (PDF / Excel / PPTX / image / text) into Anthropic
content blocks. PDFs are sent natively (Claude reads layout, tables and charts);
spreadsheets and presentations are converted to text.
"""
from __future__ import annotations

import base64
import os

# Native-PDF limits for a single request (Anthropic): ~100 pages / 32 MB.
PDF_MAX_BYTES = 28 * 1024 * 1024
PDF_MAX_PAGES = 100

IMAGE_MEDIA = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif",
}
MAX_SHEET_ROWS = 300
MAX_SHEET_COLS = 40


def _text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def _pdf_block(path: str) -> list[dict]:
    size = os.path.getsize(path)
    pages = None
    try:
        from pypdf import PdfReader
        pages = len(PdfReader(path).pages)
    except Exception:
        pages = None

    name = os.path.basename(path)
    if size <= PDF_MAX_BYTES and (pages is None or pages <= PDF_MAX_PAGES):
        with open(path, "rb") as fh:
            data = base64.standard_b64encode(fh.read()).decode("ascii")
        return [
            _text_block(f"=== Arquivo (PDF): {name} ==="),
            {"type": "document",
             "source": {"type": "base64", "media_type": "application/pdf",
                        "data": data}},
        ]
    # Too large for native PDF -> extract text.
    return [_text_block(f"=== Arquivo (PDF, texto extraído): {name} ===\n"
                        + _pdf_text(path))]


def _pdf_text(path: str) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        out = []
        for i, page in enumerate(reader.pages):
            out.append(f"[Página {i+1}]\n{page.extract_text() or ''}")
        return "\n\n".join(out)
    except Exception as e:  # pragma: no cover
        return f"(falha ao extrair texto do PDF: {e})"


def _xlsx_text(path: str) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append(f"--- Planilha: {ws.title} ---")
        for r, row in enumerate(ws.iter_rows(values_only=True)):
            if r >= MAX_SHEET_ROWS:
                parts.append("... (linhas adicionais omitidas)")
                break
            cells = ["" if c is None else str(c) for c in row[:MAX_SHEET_COLS]]
            if any(cells):
                parts.append("\t".join(cells))
    wb.close()
    return "\n".join(parts)


def _csv_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read(500_000)


def _pptx_text(path: str) -> str:
    from pptx import Presentation
    prs = Presentation(path)
    parts = []
    for i, slide in enumerate(prs.slides):
        parts.append(f"[Slide {i+1}]")
        for shp in slide.shapes:
            if shp.has_text_frame and shp.text_frame.text.strip():
                parts.append(shp.text_frame.text)
    return "\n".join(parts)


def _image_block(path: str, media: str) -> list[dict]:
    with open(path, "rb") as fh:
        data = base64.standard_b64encode(fh.read()).decode("ascii")
    return [
        _text_block(f"=== Arquivo (imagem): {os.path.basename(path)} ==="),
        {"type": "image",
         "source": {"type": "base64", "media_type": media, "data": data}},
    ]


def build_content_blocks(file_paths: list[str]) -> list[dict]:
    """Build the ordered list of content blocks for the user message."""
    blocks: list[dict] = []
    for path in file_paths:
        ext = os.path.splitext(path)[1].lower()
        name = os.path.basename(path)
        try:
            if ext == ".pdf":
                blocks += _pdf_block(path)
            elif ext in IMAGE_MEDIA:
                blocks += _image_block(path, IMAGE_MEDIA[ext])
            elif ext in (".xlsx", ".xlsm"):
                blocks.append(_text_block(
                    f"=== Arquivo (Excel): {name} ===\n" + _xlsx_text(path)))
            elif ext == ".csv":
                blocks.append(_text_block(
                    f"=== Arquivo (CSV): {name} ===\n" + _csv_text(path)))
            elif ext == ".pptx":
                blocks.append(_text_block(
                    f"=== Arquivo (PPTX): {name} ===\n" + _pptx_text(path)))
            elif ext in (".txt", ".md"):
                blocks.append(_text_block(
                    f"=== Arquivo (texto): {name} ===\n" + _csv_text(path)))
            else:
                blocks.append(_text_block(
                    f"(Arquivo não suportado e ignorado: {name})"))
        except Exception as e:
            blocks.append(_text_block(f"(Falha ao ler {name}: {e})"))
    return blocks


SUPPORTED_EXTS = {".pdf", ".xlsx", ".xlsm", ".csv", ".pptx", ".txt", ".md"} | set(IMAGE_MEDIA)


_TESS_CMD = None


def _tesseract_cmd():
    """Localiza o binário do Tesseract (bundle > PATH > Program Files). '' se não houver."""
    global _TESS_CMD
    if _TESS_CMD is not None:
        return _TESS_CMD or None
    import shutil
    found = shutil.which("tesseract")
    if not found:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for p in (os.path.join(here, "assets", "tesseract", "tesseract.exe"),
                  r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
            if os.path.exists(p):
                found = p
                break
    _TESS_CMD = found or ""
    return found


def _ocr(path: str) -> str:
    """OCR de uma imagem (grátis, Tesseract). Retorna '' se indisponível/falhar."""
    cmd = _tesseract_cmd()
    if not cmd:
        return ""
    try:
        import pytesseract
        from PIL import Image
        pytesseract.pytesseract.tesseract_cmd = cmd
        return (pytesseract.image_to_string(Image.open(path), lang="por+eng") or "").strip()
    except Exception:
        return ""


def extract_text(file_paths: list[str]) -> str:
    """Consolidate every uploaded file into ONE plain-text blob.

    Used by the Pro (engine) mode so Claude reads a small text file instead of
    spending time/tokens rendering a large PDF via the Read tool.
    """
    parts: list[str] = []
    for path in file_paths:
        ext = os.path.splitext(path)[1].lower()
        name = os.path.basename(path)
        try:
            if ext == ".pdf":
                body = _pdf_text(path)
            elif ext in (".xlsx", ".xlsm"):
                body = _xlsx_text(path)
            elif ext == ".csv":
                body = _csv_text(path)
            elif ext == ".pptx":
                body = _pptx_text(path)
            elif ext in (".txt", ".md"):
                body = _csv_text(path)
            elif ext in IMAGE_MEDIA:
                body = _ocr(path) or "(imagem — será lida por visão pelo motor)"
            else:
                body = "(formato não suportado)"
        except Exception as e:  # noqa: BLE001
            body = f"(falha ao ler: {e})"
        parts.append(f"================ ARQUIVO: {name} ================\n{body}")
    return "\n\n".join(parts)
