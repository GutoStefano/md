"""O setor é fragmentado? (Prospecção, cartão da RAIS): app/rais.grupos_porte, metade_dos_empregos e nichos.fragmentacao."""
import unittest
from unittest import mock

from app import nichos, rais

FAIXAS = [2510, 828, 599, 522, 181, 114, 47, 24, 18]          # 1 a 4 … 1.000 ou mais


def resumo(emp=133160, emp_250=60000):
    return {"estabelecimentos": sum(FAIXAS), "empregos": emp, "empregos_250": emp_250,
            "faixas": [{"faixa": str(i), "estabelecimentos": n} for i, n in enumerate(FAIXAS)]}


class TestGrupos(unittest.TestCase):
    def test_soma_e_250_real(self):
        g = rais.grupos_porte(FAIXAS, 133160, 60000)
        self.assertEqual([x["grupo"] for x in g], ["até 9", "10 a 49", "50 a 249", "250 ou mais"])
        self.assertEqual(g[3]["unidades"], 47 + 24 + 18)
        self.assertEqual(g[3]["empregos"], 60000)                         # 250+ é o número real
        self.assertEqual(sum(x["empregos"] for x in g), 133160)           # o resto fecha com o total real
        self.assertAlmostEqual(sum(x["pct_unidades"] for x in g), 100, delta=0.2)

    def test_base_antiga_sem_250(self):
        g = rais.grupos_porte(FAIXAS, 133160, None)
        self.assertAlmostEqual(sum(x["empregos"] for x in g), 133160, delta=2)

    def test_metade(self):
        m = rais.metade_dos_empregos(FAIXAS, 133160, 60000)
        self.assertTrue(0 < m < 5, m)                                   # metade dos empregos nas maiores ~2% das unidades
        self.assertIsNone(rais.metade_dos_empregos([0] * 9, 0, None))


class TestFragmentacao(unittest.TestCase):
    def _rfb(self, redes):
        dados = {"estab": {"8122200|SP": 900, "8122200|RJ": 300}, "redes": {"8122200": redes}}
        return mock.patch.multiple(nichos, rfb_dados=lambda *a, **k: ("pronto", dados),
                                   _nomes_redes=lambda base, bs: {b: f"Rede {b}" for b in bs})

    def test_concentrado_pelo_porte_e_pulverizado_pelas_redes(self):
        with self._rfb([["11111111", "SP", 5], ["22222222", "RJ", 3]]), mock.patch.object(rais, "subclasses", lambda c: ["8122200"]):
            f = nichos.fragmentacao(resumo(emp_250=80000), ["8122200"], [], base="x")
        self.assertEqual(f["sinal"], "concentrado")
        self.assertEqual(f["sinal_emp"], "concentrado")
        self.assertEqual(f["sinal_redes"], "pulverizado")
        self.assertTrue(f["texto"].startswith("Concentrado pelo porte das unidades, mas pulverizado pelas redes"))
        self.assertEqual(f["redes"]["unidades"], 1200)
        self.assertEqual(f["redes"]["maiores"][0]["nome"], "Rede 11111111")
        self.assertEqual(f["alvos"], 522 + 181 + 114)

    def test_filtro_de_uf_e_redes_grandes(self):
        with self._rfb([["11111111", "SP", 150], ["11111111", "RJ", 200]]), mock.patch.object(rais, "subclasses", lambda c: ["8122200"]):
            f = nichos.fragmentacao(resumo(emp_250=5000), ["8122200"], ["SP"], base="x")
        self.assertEqual(f["redes"]["unidades"], 900)                    # só SP
        self.assertAlmostEqual(f["redes"]["pct_top10"], 16.7, delta=0.1)
        self.assertEqual(f["sinal"], "concentrado")                      # 16,7% ≥ 15% nas redes

    def test_sem_receita_usa_so_a_rais(self):
        with mock.patch.object(nichos, "rfb_dados", lambda *a, **k: ("sem_base", None)):
            f = nichos.fragmentacao(resumo(emp_250=2000), ["8122200"], [], base="x")
        self.assertIsNone(f["redes"])
        self.assertEqual(f["sinal"], "pulverizado")                      # 1,5% em 250+
        self.assertIsNone(nichos.fragmentacao(None, [], []))


if __name__ == "__main__":
    unittest.main()
