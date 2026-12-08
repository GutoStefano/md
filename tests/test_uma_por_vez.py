"""Uma análise por vez em cada computador: no mesmo app, com o app aberto duas vezes e depois de uma queda. Sem IA."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import ai, config
from app import license as lic
from app.jobs import _friendly_error

RAIZ = Path(__file__).resolve().parents[1]
SEGURA = """
import os, sys
sys.path.insert(0, sys.argv[1])
from app import ai
ai._TRAVA.entrar("setor")
print("segurando", flush=True)
sys.stdin.readline()
"""


class SessaoFalsa:
    fim = []

    def __init__(self, kind, sample=False):
        self.kind = kind

    def end(self, ok):
        SessaoFalsa.fim.append(ok)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.pc = [mock.patch.object(config, "DATA_DIR", self.d), mock.patch.object(ai, "_TRAVA", ai._TravaDoComputador()),
                   mock.patch.object(ai, "Session", SessaoFalsa)]
        for p in self.pc:
            p.start()
        SessaoFalsa.fim = []

    def tearDown(self):
        for p in self.pc:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)


class TestTrava(Base):
    def test_segunda_analise_e_recusada_com_o_nome_da_primeira(self):
        self.assertEqual(ai.ocupada(), "")
        with ai.session("setor"):
            self.assertEqual(ai.ocupada(), "Já existe uma análise rodando neste computador (Estudo Setorial). Aguarde ela terminar para iniciar outra.")
            with self.assertRaises(ai.AIError) as e:
                with ai.session("analise"):
                    self.fail("não podia abrir a segunda")
            self.assertEqual(e.exception.code, "analise_em_andamento")
        self.assertEqual(SessaoFalsa.fim, [True], "só a primeira abriu e encerrou")

    def test_libera_ao_terminar_falhar_ou_nao_conseguir_abrir(self):
        with ai.session("analise"):
            pass
        self.assertEqual(ai.ocupada(), "")
        with self.assertRaises(ValueError):
            with ai.session("analise"):
                raise ValueError("erro no meio")
        self.assertEqual(ai.ocupada(), "")
        self.assertEqual(SessaoFalsa.fim, [True, False])
        with mock.patch.object(ai, "Session", side_effect=ai.AIError("cota", "cota")):
            with self.assertRaises(ai.AIError):
                with ai.session("analise"):
                    pass
        self.assertEqual(ai.ocupada(), "", "o servidor recusou: não fica presa")

    def test_cliques_ao_mesmo_tempo_so_um_entra(self):
        barreira, entrou, recusou = threading.Barrier(8), [], []
        solta = threading.Event()

        def tenta():
            barreira.wait()
            try:
                with ai.session("analise"):
                    entrou.append(1)
                    solta.wait(3)
            except ai.AIError:
                recusou.append(1)
        ts = [threading.Thread(target=tenta) for _ in range(8)]
        [t.start() for t in ts]
        for _ in range(300):
            if len(recusou) == 7:
                break
            threading.Event().wait(0.01)
        solta.set()
        [t.join() for t in ts]
        self.assertEqual((len(entrou), len(recusou)), (1, 7))

    def test_problema_no_disco_nao_impede_o_cliente(self):
        arquivo = self.d / "um_arquivo"
        arquivo.write_text("x")
        with mock.patch.object(config, "DATA_DIR", arquivo / "dentro"):
            self.assertEqual(ai.ocupada(), "")
            with ai.session("analise"):
                self.assertIn("Já existe uma análise rodando neste computador.", ai.ocupada(), "dentro do mesmo app a trava continua valendo")
            self.assertEqual(ai.ocupada(), "")


class TestDoisProcessos(Base):
    def _outro_app(self):
        env = dict(os.environ, BATIS_DATA_DIR=str(self.d))
        p = subprocess.Popen([sys.executable, "-c", SEGURA, str(RAIZ)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.stdout.close(), p.stdin.close()))
        self.assertEqual(p.stdout.readline().strip(), "segurando")
        return p

    def test_app_aberto_duas_vezes_nao_roda_duas(self):
        p = self._outro_app()
        self.assertIn("Já existe uma análise rodando neste computador", ai.ocupada())
        with self.assertRaises(ai.AIError):
            with ai.session("analise"):
                self.fail("não podia abrir com o outro app rodando")
        p.stdin.write("\n"); p.stdin.flush(); p.wait(15)
        self.assertEqual(ai.ocupada(), "")

    def test_app_que_caiu_nao_prende_o_computador(self):
        p = self._outro_app()
        self.assertTrue(ai.ocupada())
        p.kill(); p.wait(15)
        self.assertEqual(ai.ocupada(), "", "o sistema solta a trava quando o processo morre")
        with ai.session("analise"):
            pass


class TestPedidos(Base):
    def setUp(self):
        super().setUp()
        from app import main
        self.cli = TestClient(main.app)
        self.extra = [mock.patch.object(lic, "blocked_message", return_value=None), mock.patch.object(ai, "check", return_value=None)]
        for p in self.extra:
            p.start()

    def tearDown(self):
        for p in self.extra:
            p.stop()
        super().tearDown()

    def test_todas_as_abas_recebem_o_aviso_na_hora(self):
        pedidos = [("/api/study", {"sector": "Laboratórios"}), ("/api/transactions", {"setor": "x"}), ("/api/qa", {"file": "a.pdf"}),
                   ("/api/enrich", {"companies": []}), ("/api/pe/run", {"funds": ["x"]}), ("/api/legal", {"cnpj": "11222333000181"}),
                   ("/api/contatos/enriquecer", {"empresa": {"cnpj": "11222333000181"}, "usar_ia": True})]
        with mock.patch("app.qa.find_analysis", return_value=self.d / "a.json"), ai.session("analise"):
            r = self.cli.post("/api/analyze", files=[("files", ("a.pdf", b"x", "application/pdf"))])
            self.assertEqual(r.status_code, 409)
            self.assertIn("Já existe uma análise rodando neste computador", r.json()["error"], "a tela lê o campo error")
            for rota, corpo in pedidos:
                r = self.cli.post(rota, json=corpo)
                if r.status_code in (400, 422):
                    continue                                # validação do pedido vem antes em algumas rotas
                self.assertEqual(r.status_code, 409, rota)
                self.assertIn("Aguarde ela terminar", r.json()["error"], rota)

    def test_sem_analise_rodando_o_pedido_passa_da_trava(self):
        with mock.patch("app.jobs.create_study_job", return_value="j1"):
            r = self.cli.post("/api/study", json={"sector": "Laboratórios"})
        self.assertEqual(r.status_code, 200, r.text)

    def test_tudo_que_gasta_ia_passa_pela_trava(self):
        fonte = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
        self.assertEqual(fonte.count("_ai_gate(") - 1, 10, "uma por tipo de tarefa: análise, setor, transações, Q&A, enriquecimento, Raio-X, Investidas PE, faturamento com IA, busca de peers, enriquecer contato")


class TestSessaoReal(unittest.TestCase):
    def test_avisa_o_servidor_que_nada_mais_roda_aqui(self):
        visto = {}

        def post(path, body, timeout=0):
            visto.update(body)
            return 409, {"error": "Já existe uma análise rodando neste computador. Aguarde ela terminar para iniciar outra.", "code": "analise_em_andamento"}
        with mock.patch.object(ai, "_ids", return_value=("SFA-X", "pc")), mock.patch.object(ai._lic, "_post", post):
            with self.assertRaises(ai.AIError) as e:
                ai.Session("analise")
        self.assertIs(visto["livre"], True)
        self.assertEqual(e.exception.code, "analise_em_andamento")


class TestMensagem(unittest.TestCase):
    def test_limite_da_ia_pede_2_minutos(self):
        for raw in ("Error code: 429", "rate_limit_error"):
            self.assertEqual(_friendly_error(raw), "Muitas análises ao mesmo tempo. Aguarde 2 minutos e tente de novo.")

    def test_botao_gerar_pdf_le_o_campo_certo_do_erro(self):
        js = (RAIZ / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('d.error || d.detail || "Não consegui gerar o PDF."', js)


if __name__ == "__main__":
    unittest.main()
