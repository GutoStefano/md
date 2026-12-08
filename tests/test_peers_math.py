"""Aritmética das Transações Comparáveis (app/peers.py).

Estes números NUNCA vêm do modelo — são calculados em Python a partir dos
absolutos (EV, receita, EBITDA) que o motor coletou com fonte. É o cálculo que
vira valuation, então é o que mais não pode regredir.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.peers import (  # noqa: E402
    to_float, normalize_cnpj, format_cnpj, fmt_brl, fmt_mult, fmt_pct,
    _enrich, _stats, _summarize,
)


class ToFloat(unittest.TestCase):
    def test_none_e_vazio(self):
        self.assertIsNone(to_float(None))
        self.assertIsNone(to_float(""))
        self.assertIsNone(to_float("R$ n.d."))  # sem dígitos → None

    def test_numeros_puros(self):
        self.assertEqual(to_float(10), 10.0)
        self.assertEqual(to_float(3.5), 3.5)

    def test_multiplicadores_bi_mi(self):
        self.assertEqual(to_float("R$ 1,2 bi"), 1_200_000_000.0)
        self.assertEqual(to_float("350 mi"), 350_000_000.0)
        self.assertEqual(to_float("US$ 70m"), 70_000_000.0)

    def test_multiplicadores_por_extenso_acentuado(self):
        # o \b antigo não disparava após "õ/ã" → lia "R$ 2 bilhões" como R$ 2 (perigoso)
        self.assertEqual(to_float("2 bilhões"), 2_000_000_000.0)
        self.assertEqual(to_float("R$ 4,5 milhões"), 4_500_000.0)

    def test_prefixo_moeda_nao_vira_unidade(self):
        # "R$"/"US$" não podem ser confundidos com multiplicador
        self.assertEqual(to_float("R$ 1000"), 1000.0)
        self.assertEqual(to_float("US$ 250"), 250.0)

    def test_convencao_decimal_pt_e_en(self):
        # último separador = ponto decimal (cobre 1.234,56 e 1,234.56)
        self.assertEqual(to_float("1.234,56"), 1234.56)
        self.assertEqual(to_float("1,234.56"), 1234.56)

    def test_milhares_sem_decimal(self):
        self.assertEqual(to_float("1.000.000"), 1_000_000.0)   # só pontos
        self.assertEqual(to_float("1,000,000"), 1_000_000.0)   # só vírgulas
        self.assertEqual(to_float("1,5"), 1.5)                 # vírgula decimal única


class Cnpj(unittest.TestCase):
    def test_normalize_tira_pontuacao(self):
        self.assertEqual(normalize_cnpj("12.345.678/0001-90"), "12345678000190")

    def test_format_valido(self):
        self.assertEqual(format_cnpj("12345678000190"), "12.345.678/0001-90")

    def test_format_invalido_devolve_original(self):
        self.assertEqual(format_cnpj("123"), "123")


class Formatacao(unittest.TestCase):
    def test_fmt_brl_faixas(self):
        self.assertEqual(fmt_brl(None), "n.d.")
        self.assertEqual(fmt_brl(1_500_000_000), "R$ 1,5 bi")
        self.assertEqual(fmt_brl(350_000_000), "R$ 350 mi")
        self.assertEqual(fmt_brl(12_000), "R$ 12 mil")

    def test_fmt_mult_e_pct(self):
        self.assertEqual(fmt_mult(None), "n.d.")
        self.assertEqual(fmt_mult(8.0), "8,0x")
        self.assertEqual(fmt_pct(None), "n.d.")
        self.assertEqual(fmt_pct(100), "100%")


class Enrich(unittest.TestCase):
    def test_calcula_multiplos_a_partir_dos_absolutos(self):
        e = _enrich({"ev_brl": 350_000_000, "revenue_brl": 200_000_000,
                     "ebitda_brl": 40_000_000})
        self.assertEqual(e["ev_revenue"], 1.75)   # 350/200
        self.assertEqual(e["ev_ebitda"], 8.8)     # 350/40

    def test_respeita_multiplo_da_fonte_quando_dado(self):
        e = _enrich({"ev_brl": 350_000_000, "ebitda_brl": 40_000_000,
                     "ev_ebitda": 9.9})
        self.assertEqual(e["ev_ebitda"], 9.9)     # não recalcula por cima da fonte

    def test_sem_dados_fica_none_nunca_inventa(self):
        e = _enrich({"target_name": "X"})
        self.assertIsNone(e["ev_revenue"])
        self.assertIsNone(e["ev_ebitda"])
        self.assertEqual(e["target_name"], "X")

    def test_nao_divide_por_zero(self):
        e = _enrich({"ev_brl": 100, "revenue_brl": 0, "ebitda_brl": 0})
        self.assertIsNone(e["ev_revenue"])
        self.assertIsNone(e["ev_ebitda"])


class StatsESintese(unittest.TestCase):
    def test_stats_ignora_none(self):
        s = _stats([1.0, None, 3.0])
        self.assertEqual(s["n"], 2)
        self.assertEqual(s["median"], 2.0)

    def test_stats_vazio_e_none(self):
        self.assertIsNone(_stats([]))
        self.assertIsNone(_stats([None, None]))

    def test_implied_ev_usa_mediana(self):
        txs = [{"ev_revenue": 1.5, "ev_ebitda": 8.0},
               {"ev_revenue": 2.5, "ev_ebitda": 10.0}]
        summ = _summarize(txs, tgt_rev=100.0, tgt_eb=20.0)
        # mediana EV/EBITDA=9.0 → EV=9.0*20=180 ; mediana EV/Rec=2.0 → EV=2.0*100=200
        self.assertEqual(summ["implied"]["ev_ebitda"]["ev"], 180)
        self.assertEqual(summ["implied"]["ev_revenue"]["ev"], 200)

    def test_sem_metrica_alvo_nao_ha_implied(self):
        txs = [{"ev_revenue": 2.0, "ev_ebitda": 9.0}]
        summ = _summarize(txs, tgt_rev=None, tgt_eb=None)
        self.assertEqual(summ["implied"], {})


if __name__ == "__main__":
    unittest.main()
