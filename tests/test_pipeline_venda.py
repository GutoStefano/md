import unittest
from unittest import mock

from app import pipeline
from tests.test_pipeline import PipelineBase


class TestMandatos(PipelineBase):
    def setUp(self):
        super().setUp()
        self.p_lado = mock.patch.object(pipeline.config, "lado", return_value="venda")
        self.p_lado.start()

    def tearDown(self):
        self.p_lado.stop()
        super().tearDown()

    def test_modo_venda_cria_mandato_em_pitch(self):
        d = pipeline.new_deal("Bremmen Serviços", "12345678000199")
        self.assertEqual(d["lado"], "venda")
        self.assertEqual(d["stage"], "pitch")
        pipeline.add_event({"type": "stage", "ref": d["id"], "stage": "mandato"})
        pipeline.add_events([{"type": "field", "ref": d["id"], "field": "valor_ref", "value": "R$ 40.000.000"},
                             {"type": "field", "ref": d["id"], "field": "success_fee", "value": "3,5%"}])
        d = pipeline.find(d["id"])
        self.assertEqual(d["stage"], "mandato")
        self.assertEqual(d["mandato"]["valor_ref"], 40000000)
        self.assertEqual(d["mandato"]["fee_estimado"], 1400000)
        self.assertIn("mandato", [s["stage"] for s in d["stage_days"]])

    def test_compradores_do_mandato(self):
        r = pipeline.add_buyers("Bremmen Serviços", "12345678000199", [
            {"name": "Consolidadora Alfa", "cnpj": "11223344000100", "tipo": "estrategico", "score": 92},
            {"name": "Holding Ômega", "tipo": "consolidador", "score": 70},
            {"name": "Pampa Capital", "tipo": "fundo", "score": 65}])
        self.assertEqual(r["added"], 3)
        again = pipeline.add_buyers("Bremmen Serviços", "12345678000199", [{"name": "Consolidadora Alfa", "cnpj": "11223344000100"}])
        self.assertEqual(again["added"], 0)                      # não repete quem já está na lista
        ref = r["id"]
        pipeline.add_event({"type": "buyer", "ref": ref, "bid": "c11223344000100", "status": "nda"})
        pipeline.add_event({"type": "buyer", "ref": ref, "name": "Pampa Capital", "status": "ioi", "valor": "38000000"})
        pipeline.add_event({"type": "buyer", "ref": ref, "name": "Holding Ômega", "status": "desistiu"})
        pipeline.add_event({"type": "field", "ref": ref, "field": "success_fee", "value": "2"})
        d = pipeline.find(ref)
        c = d["buyer_counts"]
        self.assertEqual((c["total"], c["abordados"], c["nda"], c["ofertas"], c["saiu"]), (3, 2, 2, 1, 1))
        self.assertEqual(d["buyers"][0]["name"], "Pampa Capital")   # mais avançado no processo primeiro
        self.assertEqual(d["mandato"]["melhor_oferta"], 38000000)
        self.assertEqual(d["mandato"]["fee_estimado"], 760000)   # 2% da melhor oferta
        self.assertTrue(any("oferta indicativa" in a["what"] for a in d["activity"]))

    def test_encerrar_com_motivo_e_validacoes(self):
        d = pipeline.new_deal("Alfa", "")
        pipeline.add_event({"type": "stage", "ref": d["id"], "stage": "encerrado", "reason": "compradores"})
        d = pipeline.find(d["id"])
        self.assertEqual(d["discard"]["label"], "Sem compradores interessados")
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "stage", "ref": d["id"], "stage": "encerrado", "reason": "dono"})
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "buyer", "ref": d["id"], "name": "X", "status": "inexistente"})
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "field", "ref": d["id"], "field": "success_fee", "value": "80"})

    def test_quadro_tem_os_dois_lados(self):
        pipeline.new_deal("Mandato Um", "")
        with mock.patch.object(pipeline.config, "lado", return_value="compra"):
            pipeline.new_deal("Alvo de Compra", "")
        b = pipeline.board()
        lados = {d["name"]: d["lado"] for d in b["deals"]}
        self.assertEqual(lados, {"Mandato Um": "venda", "Alvo de Compra": "compra"})
        self.assertEqual(b["stages_sell"][0]["id"], "pitch")
        self.assertIn("buyer_status", b)

    def test_deal_antigo_continua_de_compra(self):
        with mock.patch.object(pipeline.config, "lado", return_value="compra"):
            d = pipeline.new_deal("Antiga", "")
            pipeline.add_event({"type": "stage", "ref": d["id"], "stage": "loi"})
        d = pipeline.find(d["id"])
        self.assertEqual((d["lado"], d["stage"]), ("compra", "loi"))


if __name__ == "__main__":
    unittest.main()
