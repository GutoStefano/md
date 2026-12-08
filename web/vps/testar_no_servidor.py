"""Teste da versão web no servidor Linux, dentro do contêiner. Não usa IA nem Supabase, e apaga a conta de teste no fim:

    docker compose -f web/vps/docker-compose.yml exec -T web python - < web/vps/testar_no_servidor.py

Confere o que só existe no Linux: isolamento entre usuários do sistema, segredos fora do processo das contas, Chromium do Debian
gerando os PDFs, trava do Chromium contra leitura de arquivos, OCR e trava de uma análise por vez.
"""
from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "/srv/sfa")
falhas: list[str] = []


def conferir(nome: str, ok, info="") -> None:
    print(("ok  " if ok else "FALHOU ") + nome + (f"  [{str(info)[:300]}]" if info != "" else ""), flush=True)
    if not ok:
        falhas.append(nome)


def como(uid: int, codigo: str) -> subprocess.CompletedProcess:
    """Roda um trecho em Python como o usuário do sistema de uma conta."""
    return subprocess.run([sys.executable, "-c", codigo], user=uid, group=uid, extra_groups=[], capture_output=True, text=True, timeout=120,
                          env={"PATH": os.environ["PATH"], "HOME": "/tmp"})


def texto_do_pdf(arq: Path) -> str:
    from pypdf import PdfReader
    return "".join((p.extract_text() or "") for p in PdfReader(str(arq)).pages)


def imprimir(navegador: str, html: Path, pdf: Path, uid: int | None = None) -> str:
    perfil = tempfile.mkdtemp(prefix="mergedesk_pdf_", dir="/tmp")
    if uid:
        os.chown(perfil, uid, uid)
    kw = {"user": uid, "group": uid, "extra_groups": []} if uid else {}
    # Pasta pessoal própria, como no app (tenants.py): com HOME=/tmp, a primeira conta deixa .config e .cache lá
    # e o Chromium das contas seguintes não abre.
    subprocess.run([navegador, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--no-first-run", "--virtual-time-budget=8000",
                    f"--user-data-dir={perfil}", f"--print-to-pdf={pdf}", html.as_uri()], capture_output=True, timeout=90,
                   env={"PATH": os.environ["PATH"], "HOME": perfil}, **kw)
    fim = time.time() + 8
    while not (pdf.exists() and pdf.stat().st_size) and time.time() < fim:
        time.sleep(0.2)
    shutil.rmtree(perfil, ignore_errors=True)
    return texto_do_pdf(pdf) if pdf.exists() else ""


def main() -> int:
    print("máquina:", platform.machine(), "| memória:", round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1), "GB", flush=True)
    conferir("o contêiner roda como root, para separar as contas", os.geteuid() == 0)
    conferir("modo produção", os.environ.get("SFA_ENV") == "prod")
    conferir("nenhum arquivo de segredos na imagem", not list(Path("/srv/sfa").rglob("*.env")))
    conferir("testes e arquivos internos fora da imagem", not Path("/srv/sfa/web/tests").exists() and not Path("/srv/sfa/web/vps").exists())
    conferir("política do Chromium instalada", "file://*" in Path("/etc/chromium/policies/managed/mergedesk.json").read_text(encoding="utf-8"))
    for prog in ("chromium", "tesseract", "rclone"):
        conferir(f"{prog} instalado", shutil.which(prog))
    r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True)
    conferir("OCR em português e inglês", "por" in r.stdout and "eng" in r.stdout, r.stdout.split())

    from web import settings, store, tenants
    settings.DATA_ROOT.mkdir(parents=True, exist_ok=True)
    conferir("o servidor separa as contas por usuário do sistema", settings.RUN_AS_USERS)
    a = store.user_for_email(f"teste-servidor-a-{int(time.time())}@mergedesk.com.br")
    b = store.user_for_email(f"teste-servidor-b-{int(time.time())}@mergedesk.com.br")
    mg = tenants.Manager()
    uid_a, uid_b = tenants._uid(a), tenants._uid(b)

    async def subir():
        return await mg.get(a), await mg.get(b)

    try:
        ta, tb = asyncio.run(subir())
        conferir("o processo de cada conta abre", ta.alive() and tb.alive())
        st = Path(f"/proc/{ta.proc.pid}/status").read_text()
        conferir("o processo da conta não é root", f"Uid:\t{uid_a}" in st, [x for x in st.splitlines() if x.startswith("Uid")])
        # Lido com o usuário da própria conta: o Docker tira do root a permissão de ler o ambiente de outro usuário.
        r = como(uid_a, f"import sys;sys.stdout.write(open('/proc/{ta.proc.pid}/environ','rb').read().decode('utf-8','replace'))")
        am = r.stdout
        conferir("nenhum segredo chega ao processo da conta", r.returncode == 0 and "PATH=" in am
                 and not any(k in am for k in ("SFA_MASTER_KEY", "WEB_GATEWAY_SECRET", "SUPABASE", "TURNSTILE", "BACKUP_", "RCLONE_")), r.stderr[-200:])
        conferir("sem memória, o sistema derruba a conta primeiro", Path(f"/proc/{ta.proc.pid}/oom_score_adj").read_text().strip() == "800")

        pa, pb = tenants.account_dir(a), tenants.account_dir(b)
        (pb / "dados" / "segredo_b.txt").write_text("segredo-de-b")
        os.chown(pb / "dados" / "segredo_b.txt", uid_b, uid_b)
        conferir("o banco de contas é fechado", oct(settings.DB_PATH.stat().st_mode)[-3:] == "600", oct(settings.DB_PATH.stat().st_mode))
        conferir("a pasta da conta é fechada", oct(pa.stat().st_mode)[-3:] == "700", oct(pa.stat().st_mode))
        for nome, codigo in (("ler arquivo de outra conta", f"open({str(pb / 'dados' / 'segredo_b.txt')!r}).read()"),
                             ("listar a pasta de outra conta", f"import os;os.listdir({str(pb)!r})"),
                             ("listar as contas", f"import os;os.listdir({str(settings.ACCOUNTS_DIR)!r})"),
                             ("ler o banco de contas", f"open({str(settings.DB_PATH)!r},'rb').read()"),
                             ("ler os segredos do servidor de entrada", "open('/proc/1/environ','rb').read()"),
                             ("escrever no código do app", "open('/srv/sfa/app/invadido.py','w').write('x')"),
                             ("escrever na base compartilhada", "open('/data/compartilhado/invadido','w').write('x')")):
            r = como(uid_a, codigo)
            conferir(f"uma conta não consegue {nome}", r.returncode != 0, r.stderr.strip().splitlines()[-1:] if r.stderr else "")
        r = como(uid_a, f"open({str(pa / 'dados' / 'proprio.txt')!r},'w').write('x')")
        conferir("a conta escreve na própria pasta", r.returncode == 0, r.stderr[-200:])

        # PDFs, com o usuário da conta
        pasta = pa / "dados" / "outputs"
        pasta.mkdir(parents=True, exist_ok=True)
        os.chown(pasta, uid_a, uid_a)
        html = pasta / "t.html"
        html.write_text("<!doctype html><html><head><meta charset=utf-8></head><body><p id=s>SEM_SCRIPT</p><script>document.getElementById('s').textContent='COM_SCRIPT'</script></body></html>")
        os.chown(html, uid_a, uid_a)
        for nome, nav in (("relatórios em geral", settings.CHROMIUM), ("relatório da Análise", settings.CHROMIUM_JS)):
            pdf = pasta / "t.pdf"
            pdf.unlink(missing_ok=True)
            t = imprimir(nav, html, pdf, uid_a)
            conferir(f"Chromium de {nome} gera PDF como usuário da conta", "COM_SCRIPT" in t, t[:60])
            ataque = pasta / "ataque.html"
            ataque.write_text("<!doctype html><html><head><meta charset=utf-8></head><body>RELATORIO<script>location.href='file:///etc/passwd'</script></body></html>")
            os.chown(ataque, uid_a, uid_a)
            pdf.unlink(missing_ok=True)
            t = imprimir(nav, ataque, pdf, uid_a)
            conferir(f"Chromium de {nome} não abre arquivos do servidor", "root:" not in t, t[:60])

        from app import deck_pdf
        from types import SimpleNamespace
        deck_pdf.report = SimpleNamespace(_browser_candidates=lambda: [settings.CHROMIUM_JS])
        d = {"company_name": "Empresa fictícia", "date": "06/11/2026", "verdict": "FURTHER EXPLORE", "business_description": "Teste. [CIM, p. 1]", "slide3": {"bullets": ["Item. [Análise]"]}, "_meta": {"src_files": ["CIM.pdf"]}}
        pdf = Path(tempfile.mkdtemp()) / "relatorio.pdf"
        res = deck_pdf.fill(d, pdf)
        from pypdf import PdfReader
        conferir("o relatório da Análise sai em PDF, em paisagem", res.get("pdf_ok") and float(PdfReader(str(pdf)).pages[0].mediabox.width) > 900, res)
        tipos = {str(f[k].get_object().get("/Subtype")) for p in PdfReader(str(pdf)).pages for f in [(p.get("/Resources") or {}).get("/Font") or {}] for k in f}
        conferir("o relatório leva a fonte embutida", tipos and "/Type3" not in tipos, tipos)
        shutil.rmtree(pdf.parent, ignore_errors=True)

        # Trava de uma análise por vez (fcntl, no Linux)
        cod = ("import os;os.environ['BATIS_DATA_DIR']=%r;import sys;sys.path.insert(0,'/srv/sfa');from app import ai;import time;"
               "f=ai._TravaDoComputador._travar_arquivo();print('livre' if f else 'ocupada',flush=True);time.sleep(%s)")
        p1 = subprocess.Popen([sys.executable, "-c", cod % (str(pa / "dados"), 6)], user=uid_a, group=uid_a, extra_groups=[], stdout=subprocess.PIPE, text=True, env={"PATH": os.environ["PATH"], "HOME": "/tmp"})
        primeiro = p1.stdout.readline().strip()
        r = como(uid_a, cod % (str(pa / "dados"), 0))
        p1.terminate()
        conferir("a trava de uma análise por vez funciona no Linux", primeiro == "livre" and "ocupada" in r.stdout, (primeiro, r.stdout, r.stderr[-200:]))
    finally:
        mg.stop_all()
        for u in (a, b):
            store.delete_user(u["id"])
            tenants.delete_account_data(u)
    print("\nRESULTADO:", "tudo certo" if not falhas else f"{len(falhas)} falhas: " + json.dumps(falhas, ensure_ascii=False))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
