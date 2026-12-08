"""Deal-breakers da tese no Scorecard: o app confere os fatos, mas NÃO decide o veredito (decisão humana, app/decisao.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.scoring import apply_verdict_rule, compute_verdict, deal_breakers  # noqa: E402


class TestDealBreakers(unittest.TestCase):
    def test_conta_os_acionados_e_nunca_decide(self):
        self.assertEqual(deal_breakers({"high_capex": True}), ["high_capex"])
        v, hit = compute_verdict({"high_capex": True, "growth_below_7": True, "ebitda_margin_below_15": False})
        self.assertEqual(v, "")                                     # sem veredito automático
        self.assertEqual(len(hit), 2)
        self.assertEqual(compute_verdict({}), ("", []))

    def test_apply_alinha_scorecard_e_slide3_sem_veredito(self):
        analysis = {
            "pass_flags": {
                "high_customer_concentration": True,
                "ebitda_margin_below_15": True,
                "market_not_fragmented": False,
                "high_capex": False,
                "growth_below_7": False,
            },
            "verdict": "PASS",                                       # a IA (ou um app antigo) não decide mais
            "scorecard": {"low_customer_conc": {"answer": "Y", "certeza": "alta", "falta": ""}, "ebitda_margin": True,
                          "fragmented_market": True, "low_capex": True},
            "slide3": {"verdict_line": "Veredito: PASS.", "bullets": ["algo"]},
            "red_team": ["premissa X não verificada"],
        }
        apply_verdict_rule(analysis)
        self.assertEqual(analysis["verdict"], "")
        self.assertNotIn("verdict_line", analysis["slide3"])
        self.assertEqual(analysis["scorecard"]["low_customer_conc"]["answer"], "N")
        self.assertEqual(analysis["scorecard"]["low_customer_conc"]["certeza"], "alta")    # alinhar não apaga a certeza
        self.assertEqual(analysis["scorecard"]["ebitda_margin"]["answer"], "N")
        self.assertEqual(analysis["scorecard"]["fragmented_market"]["answer"], "Y")
        b0 = analysis["slide3"]["bullets"][0]
        self.assertTrue(b0.startswith("Deal-breakers da tese acionados (2/5)"), b0)
        self.assertIn("acima do limite de alerta da tese (2)", b0)
        self.assertNotIn("⇒ PASS", " ".join(analysis["slide3"]["bullets"]))
        self.assertTrue(any("Red-team" in b for b in analysis["slide3"]["bullets"]))
        self.assertEqual(analysis["_meta"]["pass_flag_count"], 2)

    def test_frase_dos_deal_breakers_tem_fonte(self):
        # achado na análise real de 06/11/2026: a frase saía como "[Fonte não indicada]" e gerava o aviso "1 item sem fonte"
        from app import fontes, tese
        for flags, alerta in (({"high_customer_concentration": True, "ebitda_margin_below_15": True}, True),
                              ({"high_customer_concentration": True}, False)):
            a = {"pass_flags": flags, "slide3": {"bullets": []}, "scorecard": {}}
            apply_verdict_rule(a, tese.clean({}))
            self.assertTrue(a["slide3"]["bullets"][0].startswith("Deal-breakers da tese acionados"), a["slide3"]["bullets"])
            self.assertEqual("Atenção" in a["slide3"]["bullets"][0], alerta)
            self.assertEqual(fontes.aplicar(a)["sem_fonte"], 0, a["slide3"]["bullets"])


if __name__ == "__main__":
    unittest.main()
