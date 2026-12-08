"""Estrutura da oferta: correção das parcelas, do earn-out e da retenção (IPCA, CDI, prefixado), prazos, chance do
earn-out, rollover, base do preço e as premissas do mandato (taxa de desconto, IPCA e CDI)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import pipeline  # noqa: E402
from tests.test_pipeline import PipelineBase  # noqa: E402

PREM = {"taxa_desconto": 15.0, "ipca_aa": 4.5, "cdi_aa": 13.65}


def calc(**kw):
    estrutura = kw.pop("estrutura", {})
    return pipeline.offer_calc(kw.pop("valor", 40e6), estrutura=estrutura, premissas=kw.pop("premissas", PREM), **kw)


class Conta(unittest.TestCase):
    def test_sem_estrutura_e_a_conta_de_antes(self):
        velha = pipeline.offer_calc(40e6, earnout=8e6, parcelado=6e6, prazo_meses=24, retencao_pct=10, fee_pct=3, divida=2e6)
        nova = calc(earnout=8e6, parcelado=6e6, prazo_meses=24, retencao_pct=10, fee_pct=3, divida=2e6)
        self.assertEqual(velha["ajustado"], nova["ajustado"])
        self.assertEqual(velha["ajustado"], round(26e6 + 6e6 / 1.15 ** 2 + 4e6))

    def test_parcelas_corrigidas_pelo_ipca(self):
        careca = calc(parcelado=10e6, prazo_meses=24, estrutura={"parc_indice": "ipca", "parc_taxa": "0"})
        mais4 = calc(parcelado=10e6, prazo_meses=24, estrutura={"parc_indice": "ipca", "parc_taxa": "4"})
        self.assertEqual(careca["vp_parcelado"], round(10e6 * 1.045 ** 2 / 1.15 ** 2))
        self.assertEqual(mais4["vp_parcelado"], round(10e6 * (1.045 * 1.04) ** 2 / 1.15 ** 2))
        self.assertGreater(mais4["ajustado"], careca["ajustado"])

    def test_cdi_e_prefixado(self):
        cdi = calc(parcelado=10e6, prazo_meses=12, estrutura={"parc_indice": "cdi", "parc_taxa": "2"})
        pre = calc(parcelado=10e6, prazo_meses=12, estrutura={"parc_indice": "pre", "parc_taxa": "12"})
        self.assertEqual(cdi["vp_parcelado"], round(10e6 * (1 + 0.1365 + 0.02) / 1.15))
        self.assertEqual(pre["vp_parcelado"], round(10e6 * 1.12 / 1.15))

    def test_varias_parcelas_valem_mais_que_uma_no_fim(self):
        uma = calc(parcelado=12e6, prazo_meses=24)
        oito = calc(parcelado=12e6, prazo_meses=24, estrutura={"parcelas_n": "8"})
        self.assertGreater(oito["vp_parcelado"], uma["vp_parcelado"])
        self.assertEqual(oito["vp_parcelado"], round(sum(1.5e6 / 1.15 ** (3 * i / 12) for i in range(1, 9))))

    def test_earn_out_com_prazo_chance_e_correcao(self):
        c = calc(earnout=10e6, estrutura={"earnout_prazo": "24", "earnout_prob": "30", "eo_indice": "ipca", "eo_taxa": "0"})
        self.assertEqual(c["vp_earnout"], round(0.3 * 10e6 * 1.045 ** 2 / 1.15 ** 2))
        self.assertEqual(c["earnout_prob"], 30)
        self.assertEqual(c["ajustado"], round(30e6 + 0.3 * 10e6 * 1.045 ** 2 / 1.15 ** 2))

    def test_retencao_liberada_depois(self):
        c = calc(retencao_pct=10, estrutura={"retencao_prazo": "18", "ret_indice": "cdi", "ret_taxa": "0"})
        self.assertEqual((c["retido"], c["no_closing"]), (4000000, 36000000))
        self.assertEqual(c["vp_retido"], round(4e6 * 1.1365 ** 1.5 / 1.15 ** 1.5))
        self.assertEqual(c["ajustado"], round(36e6 + 4e6 * 1.1365 ** 1.5 / 1.15 ** 1.5))

    def test_rollover_sai_do_closing(self):
        c = calc(estrutura={"rollover_pct": "20"})
        self.assertEqual((c["rollover"], c["avista"], c["no_closing"], c["ajustado"]), (8000000, 32000000, 32000000, 40000000))

    def test_base_do_preco_equity_nao_desconta_a_divida(self):
        ev = calc(divida=5e6, trib="nao")
        eq = calc(divida=5e6, trib="nao", estrutura={"base_preco": "equity"})
        self.assertEqual((ev["liquido"], eq["liquido"], eq["base_preco"]), (35000000, 40000000, "equity"))

    def test_taxa_de_desconto_do_mandato(self):
        c = calc(parcelado=10e6, prazo_meses=12, premissas={**PREM, "taxa_desconto": 10.0})
        self.assertEqual(c["vp_parcelado"], round(10e6 / 1.10))


class NoMandato(PipelineBase):
    def setUp(self):
        super().setUp()
        self.p = mock.patch.object(pipeline.config, "lado", return_value="venda")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def test_campos_novos_salvos_e_premissas(self):
        ref = pipeline.new_deal("Empresa Fictícia", "12345678000199")["id"]
        pipeline.add_events([{"type": "field", "ref": ref, "field": "taxa_desconto", "value": "12"},
                             {"type": "field", "ref": ref, "field": "ipca_aa", "value": "5,0"}])
        pipeline.add_event({"type": "buyer", "ref": ref, "name": "Comprador Fictício", "tipo": "fundo", "status": "bo",
                            "valor": "30 mi", "parcelado": "10 mi", "prazo_parcelado": "24", "parcelas_n": "4",
                            "parc_indice": "ipca", "parc_taxa": "4", "earnout_metrica": "ebitda", "capital_giro": "sim"})
        d = pipeline.find(ref)
        prem = d["mandato"]["premissas"]
        self.assertEqual((prem["taxa_desconto"], prem["ipca_aa"], prem["fonte"]["taxa_desconto"]), (12.0, 5.0, "definido no mandato"))
        o = d["ofertas"][0]
        self.assertEqual((o["parc_indice"], o["parc_taxa"], o["parcelas_n"], o["earnout_metrica"], o["capital_giro"]),
                         ("ipca", "4", "4", "ebitda", "sim"))
        esperado = sum(2.5e6 * (1.05 * 1.04) ** (6 * i / 12) / 1.12 ** (6 * i / 12) for i in range(1, 5))
        self.assertEqual(o["vp_parcelado"], round(esperado))

    def test_validacoes(self):
        ref = pipeline.new_deal("Empresa Fictícia", "12345678000199")["id"]
        ruins = [{"parc_indice": "selic"}, {"parcelas_n": "0"}, {"earnout_prob": "120"}, {"rollover_pct": "95"},
                 {"base_preco": "outro"}, {"parc_taxa": "abc"}]
        for r in ruins:
            with self.assertRaises(ValueError, msg=r):
                pipeline.add_event({"type": "buyer", "ref": ref, "name": "X", "status": "ioi", "valor": "10 mi", **r})
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "field", "ref": ref, "field": "cdi_aa", "value": "80"})


if __name__ == "__main__":
    unittest.main()
