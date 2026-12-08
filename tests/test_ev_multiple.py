import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, home, prompts, template_map


class TestMultiploEV(unittest.TestCase):
    def _cfg(self, m):
        return mock.patch.object(config, "load_config", return_value={"ev_multiple": m})

    def test_formato_e_limites(self):
        self.assertEqual(config.fmt_multiple(5), "5x")
        self.assertEqual(config.fmt_multiple(6.5), "6,5x")
        with self._cfg("7,5"):
            self.assertEqual(config.ev_multiple(), 7.5)
        with self._cfg(99):
            self.assertEqual(config.ev_multiple(), 30.0)
        with self._cfg("abc"):
            self.assertEqual(config.ev_multiple(), 5.0)

    def test_prompt_do_scorecard_usa_o_multiplo(self):
        with self._cfg(5):
            p5 = prompts.get_system_prompt()
        self.assertIn("@5x EBITDA", p5)
        with self._cfg(6.5):
            p = prompts.get_system_prompt()
        self.assertNotIn("@5x EBITDA", p)
        self.assertIn("Enterprise Value @6,5x EBITDA", p)
        self.assertIn("6,5x o EBITDA do último ano ACTUAL", p)

    def test_ev_recalculado_no_multiplo_atual(self):
        data = {"financial_metrics": {"ebitda_margin": "R$ 6,0M EBITDA / 24% margem", "ev_5x_ebitda": "R$ 30M"},
                "_meta": {"ev_multiple": 5.0}}
        self.assertEqual(home._financials(data, 7.0)["ev"], 42_000_000)
        so_ev = {"financial_metrics": {"ev_5x_ebitda": "R$ 36M"}, "_meta": {"ev_multiple": 6.0}}
        f = home._financials(so_ev, 5.0)                     # análise antiga feita a 6x, painel em 5x
        self.assertEqual((f["ebitda"], f["ev"]), (6_000_000, 30_000_000))

    def test_rotulos_do_powerpoint(self):
        from pptx import Presentation
        prs = Presentation(str(config.TEMPLATE_PATH))
        with self._cfg(6.5):
            template_map.relabel_ev_multiple(prs)
        txt = " ".join(sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame)
        self.assertIn("Enterprise Value <100M (@6,5x EBITDA)", txt)
        self.assertIn("Enterprise Value @6,5x EBITDA", txt)
        self.assertNotIn("@5x", txt)


if __name__ == "__main__":
    unittest.main()
