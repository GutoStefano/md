"""Render a Markdown sector report into a branded MergeDesk PDF.

Pipeline: Markdown -> HTML (Jinja template with MergeDesk styling) -> PDF (printed
by Edge/Chrome in headless mode, which is already on the machine).
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import datetime as _dt
from pathlib import Path

import markdown as _md
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import config

_MD_EXT = ["tables", "fenced_code", "sane_lists", "attr_list", "toc"]


def _md_to_html(md_text: str) -> str:
    return _md.markdown(md_text, extensions=_MD_EXT, output_format="html5")


def _css_str(s: str, limit: int = 112) -> str:
    """Texto seguro p/ dentro de content:"…" do CSS (sem aspas/barras/quebras, truncado)."""
    s = " ".join(str(s or "").split())
    s = s.replace("\\", "").replace('"', "'").replace("<", "").replace(">", "")
    return (s[: limit - 1] + "…") if len(s) > limit else s


def _reg_app_path(exe: str) -> str | None:
    """Resolve an installed browser via the Windows 'App Paths' registry key
    (works even when it is in a non-standard folder)."""
    try:
        import winreg
    except Exception:  # noqa: BLE001
        return None
    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, key) as k:
                val, _ = winreg.QueryValueEx(k, None)
                if val and Path(val.strip('"')).exists():
                    return val.strip('"')
        except OSError:
            continue
    return None


def _browser_candidates() -> list[str]:
    """All Chromium browsers we can drive for printing, best first.
    Edge browser → Chrome → (last resort) the WebView2 runtime the GUI already uses."""
    import glob as _glob
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pfx = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    out: list[str] = []

    def add(p):
        if p and Path(p).exists() and p not in out:
            out.append(p)

    add(_reg_app_path("msedge.exe"))
    add(_reg_app_path("chrome.exe"))
    for p in (rf"{pf}\Microsoft\Edge\Application\msedge.exe",
              rf"{pfx}\Microsoft\Edge\Application\msedge.exe",
              rf"{pf}\Google\Chrome\Application\chrome.exe",
              rf"{pfx}\Google\Chrome\Application\chrome.exe",
              rf"{local}\Google\Chrome\Application\chrome.exe"):
        add(p)
    add(shutil.which("msedge"))
    add(shutil.which("chrome"))
    # last resort: the Edge WebView2 runtime (always present — the app's GUI uses it)
    for base in (rf"{pfx}\Microsoft\EdgeWebView\Application",
                 rf"{pf}\Microsoft\EdgeWebView\Application"):
        for exe in sorted(_glob.glob(rf"{base}\*\msedgewebview2.exe"), reverse=True):
            add(exe)
    return out


def _find_browser() -> str | None:
    cands = _browser_candidates()
    return cands[0] if cands else None


# Perfil temporário do navegador (mergedesk_pdf_*, alguns MB por tentativa). Medido no Edge: com o PC ocioso a pasta sai na
# hora; com a CPU saturada, matar só o processo principal deixou os filhos segurando a pasta por mais de 90 s, e até o
# taskkill levou 32 s. Por isso encerra a árvore inteira e em segundo plano: o relatório nunca espera essa limpeza.
_PERFIL_PRAZO = 120.0       # segundos insistindo; depois desiste e anota no log
_PERFIL_INTERVALO = 0.25    # segundos entre as tentativas


def _encerrar_navegador(proc) -> None:
    """Encerra o navegador e os processos filhos, que são quem segura os arquivos do perfil."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(proc.pid), "/T", "/F"], timeout=_PERFIL_PRAZO,
                           creationflags=subprocess.CREATE_NO_WINDOW,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
    if proc.poll() is None:                    # fora do Windows, ou o taskkill não adiantou
        proc.kill()


def _limpar_tentativa(proc, profile: str, log: Path) -> None:
    """Roda em segundo plano ao fim de cada tentativa: encerra o navegador, apaga o perfil e confere se a pasta sumiu."""
    try:
        if proc is not None:
            _encerrar_navegador(proc)
    except Exception:  # noqa: BLE001
        pass
    limite = time.monotonic() + _PERFIL_PRAZO
    while time.monotonic() < limite:
        if proc is None or proc.poll() is not None:
            shutil.rmtree(profile, ignore_errors=True)
            if not os.path.exists(profile):
                return
        time.sleep(_PERFIL_INTERVALO)
    try:
        with log.open("a", encoding="utf-8") as f:
            f.write(f"\n[pdf] perfil não apagado: {profile}\n")
    except Exception:  # noqa: BLE001
        pass


def _esperar_gravar(pdf_path: Path, limite: float = 8.0) -> None:
    """O arquivo aparece antes de o navegador terminar de gravar (PDF com a arte da capa passa de alguns MB):
    espera o tamanho parar de mudar, para a marca d'água não ser gravada num arquivo pela metade."""
    t0, ultimo, iguais = time.time(), -1, 0
    while time.time() - t0 < limite:
        try:
            tam = pdf_path.stat().st_size
        except OSError:
            tam = -1
        iguais = iguais + 1 if tam == ultimo and tam > 0 else 0
        if iguais >= 2:
            return
        ultimo = tam
        time.sleep(0.1)


def _render_pdf(html_path: Path, pdf_path: Path) -> bool:
    log = config.OUTPUTS_DIR / "_last_run.log"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    browsers = _browser_candidates()
    if not browsers:
        try:
            log.open("a", encoding="utf-8").write("\n[pdf] nenhum navegador Chromium encontrado\n")
        except Exception:  # noqa: BLE001
            pass
        return False
    # try each browser with new- then legacy-headless until a PDF appears.
    # IMPORTANTE: o Edge/Chrome escreve o PDF de forma ASSÍNCRONA — o processo pode
    # retornar antes do arquivo existir. Então lançamos e FAZEMOS POLL do arquivo,
    # em vez de checar na hora (bug antigo que caía sempre pro HTML).
    for browser in browsers:
        for headless in ("--headless=new", "--headless"):
            profile = tempfile.mkdtemp(prefix="mergedesk_pdf_")
            cmd = [browser, headless, "--disable-gpu", "--no-pdf-header-footer",
                   "--no-first-run", "--disable-extensions", "--no-default-browser-check",
                   f"--user-data-dir={profile}",
                   f"--print-to-pdf={pdf_path}", html_path.as_uri()]
            try:
                if pdf_path.exists():
                    pdf_path.unlink()
            except Exception:  # noqa: BLE001
                pass
            proc = None
            try:
                proc = subprocess.Popen(cmd, creationflags=flags,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                deadline = time.time() + 90            # generoso p/ relatórios grandes
                ready = False
                while time.time() < deadline:
                    if pdf_path.exists() and pdf_path.stat().st_size > 2000:
                        ready = True
                        break
                    if proc.poll() is not None:        # processo saiu — dá uma última chance ao FS
                        for _ in range(8):
                            if pdf_path.exists() and pdf_path.stat().st_size > 2000:
                                ready = True
                                break
                            time.sleep(0.4)
                        break
                    time.sleep(0.4)
                if ready:
                    _esperar_gravar(pdf_path)
                    return True
                try:
                    log.open("a", encoding="utf-8").write(
                        f"\n[pdf] sem arquivo: {Path(browser).name} {headless}\n")
                except Exception:  # noqa: BLE001
                    pass
            except Exception as e:  # noqa: BLE001
                try:
                    log.open("a", encoding="utf-8").write(f"\n[pdf] erro: {Path(browser).name} {e}\n")
                except Exception:  # noqa: BLE001
                    pass
            finally:
                try:
                    threading.Thread(target=_limpar_tentativa, args=(proc, profile, log),
                                     daemon=True, name="pdf-perfil").start()
                except Exception:  # noqa: BLE001
                    pass
    return False


_ATUAL = object()      # render_html sem `m`: usa o modelo do fundo em uso


def render_html(sector: str, date: str, md_text: str, *, eyebrow: str = "Estudo Setorial",
                subtitle: str = "Mercado Brasileiro · Horizonte 2020–2030 · BRL", preparado_por: str = "",
                capa: str = "estudo", m=_ATUAL) -> str:
    """HTML do relatório A4. m: modelo do fundo (app/modelo.py); None = padrão MergeDesk. Sem o modelo, o nome
    MergeDesk aparece na capa e no rodapé; com ele, sai o nome do fundo (ou nada, se o modelo não tiver nome).
    capa="investidores": relatório do pipeline e do processo de venda (usa a capa própria do PowerPoint, se houver)."""
    if m is _ATUAL:
        from . import modelo
        m, _ = modelo.atual()
    marca = None
    nome = (preparado_por or (m or {}).get("nome") or "").strip()
    if m:
        from . import modelo
        marca = modelo.ctx_relatorio(m, capa=capa,
                                     rodape=f"{nome} · {eyebrow} — {sector}" if nome else f"{eyebrow} — {sector}")
        marca["css"] = marca["css"].replace("</", "<\\/")
        valores = {"tipo": eyebrow, "titulo": sector, "subtitulo": subtitle, "data": date}
        for c in marca.get("ppt_a4") or []:               # capa A4 desenhada no PowerPoint: o texto de cada caixa
            c["texto"] = (c.get("modelo") or "{data}").replace("{data}", date) if c["campo"] == "data" else valores.get(c["campo"], "")
    if marca:
        preparado = nome
        rodape = f"{nome} · {eyebrow} — {sector}" if nome else f"{eyebrow} — {sector}"
        titulo_doc = f"{eyebrow} — {sector}" + (f" — {nome}" if nome else "")
    else:
        preparado = nome or "MergeDesk · Financial Market Intelligence"
        rodape = f"{nome or 'MergeDesk'} · {eyebrow} — {sector}"
        titulo_doc = f"{eyebrow} — {sector} — MergeDesk"
    env = Environment(
        loader=FileSystemLoader(str(config.RESOURCE_DIR / "templates")),
        autoescape=select_autoescape(["html"]))
    return env.get_template("report.html").render(
        title=sector, sector=sector, eyebrow=eyebrow, subtitle=subtitle,
        date=date, body=_md_to_html(md_text), year=_dt.datetime.now().year, preparado_por=preparado,
        titulo_doc=titulo_doc, marca=marca,
        aviso_txt=_css_str(marca["aviso"] if marca else "Confidencial", 60),
        conf_txt=(marca["aviso"] if marca else "Documento Confidencial"),
        footer_txt=_css_str(rodape))


def build_report(sector: str, date: str, md_text: str, base: str, stamp: str, *,
                 eyebrow: str = "Estudo Setorial",
                 subtitle: str = "Mercado Brasileiro · Horizonte 2020–2030 · BRL",
                 kind: str = "setor", extra_meta: dict | None = None, preparado_por: str = "") -> dict:
    config.ensure_dirs()
    html = render_html(sector, date, md_text, eyebrow=eyebrow, subtitle=subtitle, preparado_por=preparado_por,
                       capa="investidores" if kind == "pipeline" else "estudo")     # pipeline: investidores e cliente

    html_path = config.OUTPUTS_DIR / f"{base}_{stamp}.html"
    md_path = config.OUTPUTS_DIR / f"{base}_{stamp}.md"
    pdf_path = config.OUTPUTS_DIR / f"{base}_{stamp}.pdf"
    html_path.write_text(html, encoding="utf-8")
    md_path.write_text(md_text, encoding="utf-8")

    pdf_ok = _render_pdf(html_path, pdf_path)
    from .marca import stamp as _marca                     # marca d'água invisível (licença que gerou)
    _marca(html_path)
    if pdf_ok:
        _marca(pdf_path)

    # sidecar so the history list can show this study (with who made it)
    primary = pdf_path.name if pdf_ok else html_path.name
    analyst = config.analyst_initials()
    from . import claude_cli  # lazy: evita ciclo de import
    meta = {"kind": kind, "sector": sector, "date": date,
            "primary": primary, "analyst": analyst,
            "host": socket.gethostname(), "author": config.user_name(),
            "cost_usd": claude_cli.LAST_RUN.get("cost_usd"),
            "tokens": claude_cli.LAST_RUN.get("tokens"),
            "duration_s": claude_cli.LAST_RUN.get("duration_s")}
    if extra_meta:
        meta.update({k: v for k, v in extra_meta.items() if v not in (None, "")})
    (config.OUTPUTS_DIR / f"{base}_{stamp}.json").write_text(
        json.dumps({"company_name": sector, "verdict": "", "_meta": meta},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    config.mirror_outputs(base, stamp)  # share to the team folder if configured

    return {"pdf": pdf_path.name if pdf_ok else None,
            "html": html_path.name, "md": md_path.name,
            "output": primary, "pdf_ok": pdf_ok}
