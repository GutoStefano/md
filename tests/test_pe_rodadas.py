import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import pe_deals


class _Prog:
    def __init__(self):
        self.labels = []

    def stage(self, label, pct, cap, detail=""):
        self.labels.append((label, round(pct), round(cap)))

    def note(self, d):
        pass


class TestRodadas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.p = [mock.patch.object(pe_deals.config, "UPLOADS_DIR", root / "up"),
                  mock.patch.object(pe_deals.config, "OUTPUTS_DIR", root / "out"),
                  mock.patch.object(pe_deals.config, "ensure_dirs", lambda: (root / "out").mkdir(exist_ok=True)),
                  mock.patch.object(pe_deals, "write_xlsx", lambda rows, meta, path, teses=None: Path(path).write_text("x"))]
        for x in self.p:
            x.start()
        (root / "up").mkdir()

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.tmp.cleanup()

    # o teto por pesquisa hoje é 8 (uma rodada); a divisão em rodadas segue testada com o teto antigo
    @mock.patch.object(pe_deals, "MAX_TOTAL", 40)
    def test_19_fundos_viram_3_rodadas_num_excel_so(self):
        calls = []

        def fake_run(wd, prompt, fname, prog, **kw):
            calls.append(prompt)
            prog.stage("Pesquisando…", 50, 90)
            return "json", "", 2

        funds = [f"Fundo {i}" for i in range(19)] + ["fundo 3"]          # repetido (maiúsc./minúsc.) não conta
        with mock.patch.object(pe_deals.ai, "engine_run", side_effect=fake_run), \
             mock.patch.object(pe_deals, "parse_deals", side_effect=lambda t, l, b, s: [{"fundo": f, "estimado": False} for f in b]):
            prog = _Prog()
            out = pe_deals.run_pe_deals(funds, ["Health"], prog)
        self.assertEqual(len(calls), 3)
        self.assertEqual((out["n"], out["rodadas"], out["rodadas_ok"], out["searches"]), (19, 3, 3, 6))
        self.assertTrue(any(l.startswith("Rodada 3 de 3 · ") for l, _, _ in prog.labels))
        pcts = [p for _, p, _ in prog.labels]
        self.assertEqual(pcts, sorted(pcts))                                # a barra só anda para a frente

    @mock.patch.object(pe_deals, "MAX_TOTAL", 40)
    def test_rodada_que_falha_mantem_as_anteriores(self):
        n = {"i": 0}

        def fake_run(wd, prompt, fname, prog, **kw):
            n["i"] += 1
            if n["i"] == 2:
                raise RuntimeError("limite do plano")
            return "json", "", 1

        with mock.patch.object(pe_deals.ai, "engine_run", side_effect=fake_run), \
             mock.patch.object(pe_deals, "parse_deals", side_effect=lambda t, l, b, s: [{"fundo": f, "estimado": True} for f in b]):
            out = pe_deals.run_pe_deals([f"F{i}" for i in range(12)], [], _Prog())
        self.assertEqual((out["n"], out["rodadas_ok"], out["rodadas"]), (8, 1, 2))
        self.assertIn("limite do plano", out["aviso"])

    def test_teto_de_8_fundos_por_pesquisa(self):
        with mock.patch.object(pe_deals.ai, "engine_run", return_value=("j", "", 0)), \
             mock.patch.object(pe_deals, "parse_deals", side_effect=lambda t, l, b, s: [{"fundo": f} for f in b]):
            out = pe_deals.run_pe_deals([f"F{i}" for i in range(60)], [], _Prog())
        self.assertEqual((out["n"], out["rodadas"]), (8, 1))
        self.assertEqual(pe_deals.catalog()["max_funds"], 8)


if __name__ == "__main__":
    unittest.main()
