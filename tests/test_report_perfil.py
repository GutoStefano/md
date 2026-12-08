"""O perfil temporário do navegador (mergedesk_pdf_*) não pode ficar para trás no disco. Não chama a IA.

Cada impressão de relatório cria um perfil com alguns MB. Sem limpeza, o %TEMP% do cliente e o servidor da versão web
acumulam pastas para sempre. Os testes usam um %TEMP% próprio: nunca enxergam nem apagam as pastas reais.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import report  # noqa: E402


def _perfil_de(cmd) -> str:
    return next(c.split("=", 1)[1] for c in cmd if c.startswith("--user-data-dir="))


class _Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="sfa_perfil_"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.temp = self.d / "temp"
        self.temp.mkdir()
        self.html = self.d / "r.html"
        self.html.write_text("<html><body>teste</body></html>", encoding="utf-8")
        self.pdf = self.d / "r.pdf"
        self.log = self.d / "_last_run.log"
        for alvo, nome, valor in ((tempfile, "tempdir", str(self.temp)), (report.config, "OUTPUTS_DIR", self.d)):
            p = mock.patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)

    def perfis(self) -> list[str]:
        return sorted(n.name for n in self.temp.iterdir() if n.name.startswith("mergedesk_pdf_"))

    def esperar_sumir(self, prazo: float = 10.0) -> bool:
        limite = time.monotonic() + prazo
        while time.monotonic() < limite:
            if not self.perfis():
                return True
            time.sleep(0.02)
        return False


class ProcFalso:
    """No lugar do navegador: grava o PDF (ou não) e anota a ordem do que aconteceu."""
    pid = 4242

    def __init__(self, caso, cmd):
        self.caso = caso
        self.returncode = 0 if caso.sai_sozinho else None
        caso.eventos.append("abre")
        caso.tentativas.append(_perfil_de(cmd))
        if caso.gera_pdf:
            caso.pdf.write_bytes(b"%PDF" + b"x" * 3000)
        if caso.ao_abrir:
            caso.ao_abrir(_perfil_de(cmd))

    def poll(self):
        if self.returncode is None and self.caso.encerrado and self.caso.morre.is_set():
            self.returncode = 1
        return self.returncode

    def kill(self):
        self.caso.eventos.append("kill")
        self.caso.encerrado = True
        if self.caso.kill_falha:
            raise OSError("acesso negado")


class ComNavegadorFalso(_Base):
    def setUp(self):
        super().setUp()
        self.eventos, self.tentativas, self.presos = [], [], []
        self.gera_pdf, self.sai_sozinho, self.kill_falha, self.encerrado = True, False, False, False
        self.taskkill_falha = False
        self.ao_abrir = None
        self.morre = threading.Event()
        self.morre.set()
        rmtree_real = shutil.rmtree

        def rmtree(path, *a, **k):
            if "mergedesk_pdf_" in str(path):
                self.eventos.append("rmtree")
            return rmtree_real(path, *a, **k)

        def taskkill(cmd, **k):
            self.eventos.append("taskkill")
            self.argumentos_taskkill = cmd
            if self.taskkill_falha:
                raise OSError("taskkill bloqueado")
            self.morre.wait(k.get("timeout"))
            self.encerrado = True

        for alvo, nome, valor in ((report.subprocess, "Popen", lambda cmd, **k: ProcFalso(self, cmd)),
                                  (report.subprocess, "run", taskkill),
                                  (report.shutil, "rmtree", rmtree),
                                  (report, "_browser_candidates", lambda: ["navegador"]),
                                  (report, "_PERFIL_INTERVALO", 0.02)):
            p = mock.patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._fim_das_limpezas)

    def _fim_das_limpezas(self):
        """Solta o que estava preso e espera a limpeza acabar, antes de desfazer as trocas do teste."""
        self.morre.set()
        for f in self.presos:
            f.close()
        for t in threading.enumerate():
            if t.name == "pdf-perfil":
                t.join(5)

    def test_pdf_pronto_apaga_o_perfil(self):
        self.assertTrue(report._render_pdf(self.html, self.pdf))
        self.assertTrue(self.esperar_sumir(), f"sobrou: {self.perfis()}")
        self.assertTrue(self.pdf.exists())

    @unittest.skipUnless(os.name == "nt", "o taskkill só existe no Windows")
    def test_encerra_a_arvore_e_so_depois_apaga(self):
        report._render_pdf(self.html, self.pdf)
        self.assertTrue(self.esperar_sumir())
        self.assertEqual(self.eventos, ["abre", "taskkill", "rmtree"])
        self.assertEqual(self.argumentos_taskkill[1:], ["/PID", "4242", "/T", "/F"])
        self.assertTrue(os.path.isabs(self.argumentos_taskkill[0]), "caminho absoluto, nunca o que estiver no PATH")

    def test_cada_tentativa_sem_pdf_apaga_o_seu_perfil(self):
        self.gera_pdf, self.sai_sozinho = False, True
        with mock.patch.object(report, "_browser_candidates", lambda: ["a", "b"]), mock.patch.object(report.time, "sleep"):
            self.assertFalse(report._render_pdf(self.html, self.pdf))
            self.assertTrue(self.esperar_sumir(), f"sobrou: {self.perfis()}")
        self.assertEqual(len(set(self.tentativas)), 4)                   # 2 navegadores x 2 modos de headless
        self.assertNotIn("taskkill", self.eventos)                       # o processo já tinha saído sozinho

    def test_navegador_que_nao_abre_nao_deixa_perfil(self):
        with mock.patch.object(report.subprocess, "Popen", side_effect=OSError("não abriu")):
            self.assertFalse(report._render_pdf(self.html, self.pdf))
        self.assertTrue(self.esperar_sumir(), f"sobrou: {self.perfis()}")

    def test_sem_taskkill_usa_o_kill_e_apaga_igual(self):
        self.taskkill_falha = True
        self.assertTrue(report._render_pdf(self.html, self.pdf))
        self.assertTrue(self.esperar_sumir(), f"sobrou: {self.perfis()}")
        self.assertIn("kill", self.eventos)

    def test_falha_ao_encerrar_nao_derruba_o_relatorio(self):
        self.taskkill_falha = self.kill_falha = True
        with mock.patch.object(report, "_PERFIL_PRAZO", 0.2):
            self.assertTrue(report._render_pdf(self.html, self.pdf))
            self._fim_das_limpezas()

    def test_processo_lento_nao_atrasa_e_so_apaga_depois_que_ele_morre(self):
        """Sob carga, o Edge levou mais de 30 s para morrer."""
        self.morre.clear()
        t0 = time.monotonic()
        self.assertTrue(report._render_pdf(self.html, self.pdf))
        self.assertLess(time.monotonic() - t0, 0.5)
        time.sleep(0.15)
        self.assertEqual(len(self.perfis()), 1)
        self.assertNotIn("rmtree", self.eventos)
        self.morre.set()
        self.assertTrue(self.esperar_sumir(), f"sobrou: {self.perfis()}")

    @unittest.skipUnless(os.name == "nt", "só o Windows impede apagar arquivo aberto")
    def test_arquivo_preso_nao_atrasa_e_a_pasta_some_depois(self):
        self.ao_abrir = lambda perfil: self.presos.append(open(os.path.join(perfil, "preso.txt"), "w"))
        t0 = time.monotonic()
        self.assertTrue(report._render_pdf(self.html, self.pdf))
        self.assertLess(time.monotonic() - t0, 0.5)
        limite = time.monotonic() + 5
        while time.monotonic() < limite and self.eventos.count("rmtree") < 2:
            time.sleep(0.01)
        self.assertGreaterEqual(self.eventos.count("rmtree"), 2, "precisa tentar de novo")
        self.assertEqual(len(self.perfis()), 1)                          # o rmtree não conseguiu, de fato
        self.presos[0].close()
        self.assertTrue(self.esperar_sumir(), f"sobrou: {self.perfis()}")
        self.assertFalse(self.log.exists())

    def test_desiste_no_prazo_e_registra_no_log(self):
        with mock.patch.object(report, "_PERFIL_PRAZO", 0.2), mock.patch.object(report.shutil, "rmtree"):   # nunca sai
            self.assertTrue(report._render_pdf(self.html, self.pdf))
            self._fim_das_limpezas()
        self.assertFalse(any(t.name == "pdf-perfil" for t in threading.enumerate()), "a insistência precisa terminar")
        self.assertIn("[pdf] perfil não apagado", self.log.read_text(encoding="utf-8"))


@unittest.skipUnless(report._browser_candidates(), "precisa do Edge ou do Chrome")
class ComNavegadorDeVerdade(_Base):
    def test_pdf_sai_valido_e_a_pasta_some_de_fato(self):
        from pypdf import PdfReader
        self.html.write_text("<!doctype html><html><head><meta charset=utf-8></head><body>"
                             + "<p>Relatório de teste, sem dados reais.</p>" * 400 + "</body></html>", encoding="utf-8")
        self.assertTrue(report._render_pdf(self.html, self.pdf))
        self.assertGreater(len(PdfReader(str(self.pdf)).pages), 0)
        self.assertTrue(self.esperar_sumir(60), f"sobrou: {self.perfis()}")


if __name__ == "__main__":
    unittest.main()
