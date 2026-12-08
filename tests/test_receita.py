"""Faturamento estimado (app/receita.py): curva de probabilidade, regras da lei, BNDES corrigido pelo tempo, saída do
Simples, CVM, PNCP, registros do setor, chance de estar na faixa, filtro e a leitura do resultado da IA
(app/receita_ia.py). Sem IA e sem rede."""
import datetime as dt
import json
import math
import unittest

import pandas as pd

from app import receita, receita_ia, screening

LAB = {"cnae_prin": "8640202", "uf": "SP", "simples": 0, "mei": 0, "porte": "05"}
HOJE = dt.date(2026, 11, 21)


def est(r, **kw):
    return receita.estimar(r, hoje=HOJE, **kw)


class TestBasico(unittest.TestCase):
    def test_regua_do_bndes_por_ano(self):
        self.assertEqual(receita.faixa_bndes("MÉDIA", 2014), (16e6, 90e6))
        self.assertEqual(receita.faixa_bndes("GRANDE", 2014), (90e6, None))        # média-grande contava como grande
        self.assertEqual(receita.faixa_bndes("MEDIA", 2023), (4.8e6, 300e6))
        self.assertEqual(receita.faixa_bndes("PEQUENA", 2017), (360e3, 3.6e6))
        self.assertIsNone(receita.faixa_bndes("MÉDIA", 1990))

    def test_textos(self):
        self.assertEqual(receita.faixa_txt(8e6, 20e6), "R$ 8 a 20 mi")
        self.assertEqual(receita.faixa_txt(300e6, None), "acima de R$ 300 mi")
        self.assertEqual(receita.faixa_txt(0, 4.8e6), "até R$ 4,8 mi")
        self.assertEqual(receita.faixa_txt(200e3, 700e3), "R$ 200 a 700 mil")
        self.assertEqual(receita.brl(850e3), "R$ 850 mil")

    def test_tempo_e_tetos(self):
        g, sd = receita.fator_tempo(2012, 2025)
        self.assertGreater(10 ** g, 2.0)                    # a inflação mais que dobrou os preços desde 2012
        self.assertGreater(sd, 0.2)
        self.assertEqual(receita.fator_tempo(2025, 2025), (0.0, 0.0))
        self.assertEqual((receita.teto_simples(2010), receita.teto_simples(2015), receita.teto_simples(2020)), (2.4e6, 3.6e6, 4.8e6))
        self.assertEqual(receita.teto_mei(2016), 60e3)


class TestCurva(unittest.TestCase):
    def test_lei(self):
        m = est({"mei": 1})
        self.assertLess(m["max"], 100e3)
        s = est({"simples": 1, "cnae_prin": "8640202", "uf": "SP", "rx_pct": 0.9, "rx_peer_n": 400})
        self.assertLessEqual(s["max"], 4.8e6 * 1.25)
        self.assertLess(receita.chance(s, 10e6, 0), 0.05)
        self.assertEqual(est({})["min"], None)                                       # nada sobre a empresa: sem estimativa

    def test_percentis_em_ordem_e_texto(self):
        e = est({**LAB, "rx_pct": 0.6, "rx_peer_n": 400})
        self.assertTrue(e["min"] < e["p50"] < e["max"])
        self.assertEqual(e["q"], sorted(e["q"]))
        self.assertTrue(e["como"][0].startswith("estimativa central"))
        self.assertIn(e["conf"], ("alta", "média", "baixa"))

    def test_cvm_vale_sozinha(self):
        e = est({**LAB, "rx_cvm_receita": 42e6, "rx_cvm_ano": 2025, "rx_bndes_porte": "PEQUENA", "rx_bndes_ano": 2024})
        self.assertEqual((e["min"], e["max"], e["conf"]), (42e6, 42e6, "alta"))
        self.assertEqual(receita.chance(e, 10e6, 50e6), 1.0)
        self.assertEqual(receita.chance(e, 50e6, 0), 0.0)

    def test_bndes_puxa_a_curva(self):
        sem = est({**LAB, "rx_pct": 0.5, "rx_peer_n": 400})
        com = est({**LAB, "rx_pct": 0.5, "rx_peer_n": 400, "rx_bndes_porte": "MÉDIA", "rx_bndes_ano": 2024})
        self.assertGreater(com["p50"], sem["p50"])
        self.assertGreater(receita.chance(com, 4.8e6, 300e6), receita.chance(sem, 4.8e6, 300e6))
        self.assertTrue(any("BNDES: porte média em 2024" in c for c in com["como"]))

    def test_bndes_antigo_corrigido_pela_inflacao(self):
        e = est({**LAB, "rx_pct": 0.5, "rx_peer_n": 400, "rx_bndes16_porte": "MÉDIA", "rx_bndes16_ano": 2012})
        txt = " ".join(e["como"])
        self.assertIn("em valores de 2025", txt)
        sem = est({**LAB, "rx_pct": 0.5, "rx_peer_n": 400})
        self.assertGreater(e["p50"], sem["p50"] * 1.5)         # R$ 16 a 90 mi em 2011 puxa para cima, mas pesa menos que um recente
        self.assertLess(10 ** (e["q"][receita._I75] - e["q"][receita._I25]), 10 ** 3)

    def test_saida_do_simples(self):
        sem = est({**LAB, "rx_pct": 0.3, "rx_peer_n": 400})
        com = est({**LAB, "rx_pct": 0.3, "rx_peer_n": 400, "rx_simp_exc": 201901})
        self.assertGreater(com["p50"], sem["p50"])
        self.assertTrue(any("saiu do Simples em 01/2019" in c and "por volta de 2018" in c for c in com["como"]))
        ainda = est({**LAB, "simples": 1, "rx_pct": 0.3, "rx_peer_n": 400, "rx_simp_exc": 201901})
        self.assertFalse(any("saiu do Simples" in c for c in ainda["como"]))          # voltou ao Simples: não vale

    def test_pncp_e_piso(self):
        g = est({**LAB, "rx_pct": 0.1, "rx_peer_n": 400}, gov=30e6)
        self.assertGreaterEqual(g["p50"], 28e6)                                          # o que vendeu ao governo é piso
        self.assertGreater(receita.chance(g, 28e6, 0), 0.75)

    def test_modelo_treinado_e_gemeas(self):
        e = est({**LAB, "rx_mu": 7.2, "rx_sd": 0.3})
        self.assertAlmostEqual(math.log10(e["p50"]), 7.2, delta=0.1)
        g = est({**LAB, "rx_mu": 7.2, "rx_sd": 0.3, "rx_g_n": 40, "rx_g_p10": 7.3, "rx_g_p50": 7.6, "rx_g_p90": 7.9})
        self.assertGreater(g["p50"], e["p50"])
        self.assertTrue(any("40 empresas gêmeas" in c for c in g["como"]))

    def test_lote_igual_a_um_por_um(self):
        rows = [{**LAB, "rx_pct": p, "rx_peer_n": 400} for p in (0.1, 0.5, 0.9)] + [{"mei": 1}, {}]
        lote = receita.estimar_lote(rows, hoje=HOJE, chunk=2)
        for r, e in zip(rows, lote):
            self.assertEqual(e["txt"], est(r)["txt"])


class TestChanceEFiltro(unittest.TestCase):
    def test_chance(self):
        e = {"q": receita.q_de_faixa(10e6, 40e6)}
        self.assertAlmostEqual(receita.chance(e, 10e6, 40e6), 0.8, delta=0.03)
        self.assertGreater(receita.chance(e, 0, 20e6), 0.4)
        self.assertIsNone(receita.chance(e, 0, 0))
        self.assertIsNone(receita.chance({"min": None, "max": None}, 1e6, 0))

    def test_filtro_pela_chance(self):
        q_alto, q_baixo = receita.q_de_faixa(12e6, 30e6), receita.q_de_faixa(1e6, 3e6)
        df = pd.DataFrame({"rx_min": [12e6, 1e6, None], "rx_max": [30e6, 3e6, None], "rx_q": [q_alto, q_baixo, None]})
        fica, fora = screening.filtrar_receita(df, {"rec_min_mm": 10, "rec_max_mm": 100})
        self.assertEqual((len(fica), fora), (2, 1))                                     # quem não tem estimativa fica
        self.assertEqual(screening.filtrar_receita(df, {})[1], None)
        _f, fora0 = screening.filtrar_receita(df, {"rec_min_mm": 10, "rec_max_mm": 100, "rec_chance_min": 0})
        self.assertEqual(fora0, 0)


class TestRegistros(unittest.TestCase):
    def test_escolas(self):
        e = est({**LAB, "cnae_prin": "8513900", "ed_matriculas": 800, "ed_escolas": 2, "ed_ano": "2024"})
        self.assertTrue(800 * 500 * 12 * 0.8 <= e["p50"] <= 800 * 3000 * 12 * 1.2)
        self.assertTrue(any("Censo Escolar 2024: 800 matrículas em 2 escolas privadas" in c for c in e["como"]))
        fab = est({**LAB, "cnae_prin": "2229399", "ed_matriculas": 800})                # fábrica com escola: não vale
        self.assertFalse(any("Censo Escolar" in c for c in fab["como"]))

    def test_saude(self):
        e = est({**LAB, "sd_prof": 120, "sd_fte": 80.0, "sd_unidades": 3, "sd_leitos": 0, "sd_ref": "202610"})
        self.assertTrue(any("CNES 10/2026: 120 profissionais" in c for c in e["como"]))
        ind = est({**LAB, "cnae_prin": "2512800", "sd_prof": 5, "sd_fte": 2.0})          # ambulatório da fábrica: não vale
        self.assertFalse(any("CNES" in c for c in ind["como"]))

    def test_transportadora_pequena(self):
        e = est({**LAB, "cnae_prin": "4930202", "porte": "01", "tr_ativo": 1, "tr_equiparado": 1, "rx_pct": 0.5, "rx_peer_n": 300})
        self.assertLess(e["p50"], 3 * receita.RECEITA_VEICULO)
        e2 = est({**LAB, "cnae_prin": "4930202", "tr_ativo": 1, "tr_equiparado": 0, "tr_desde": 2010, "rx_pct": 0.5, "rx_peer_n": 300})
        self.assertTrue(any("mais de 3 veículos, registrada desde 2010" in c for c in e2["como"]))


class TestSetoresNovos(unittest.TestCase):
    BASE = {"uf": "SP", "simples": 0, "mei": 0, "porte": "05", "rx_pct": 0.5, "rx_peer_n": 300}

    def test_provedor_de_internet(self):
        e = est({**self.BASE, "cnae_prin": "6110803", "isp_pf": 8000, "isp_pj": 300, "isp_ref": "2026-09"})
        lo, hi = (8000 * 70 + 300 * 120) * 12, (8000 * 130 + 300 * 400) * 12
        self.assertTrue(lo * 0.8 <= e["p50"] <= hi * 1.2)
        self.assertTrue(any("Anatel 09/2026: 8.300 acessos" in c for c in e["como"]))
        loja = est({**self.BASE, "cnae_prin": "4751201", "isp_pf": 8000})               # loja de informática com acessos: não vale
        self.assertFalse(any("Anatel" in c for c in loja["como"]))

    def test_hotel_faculdade_e_divida(self):
        h = est({**self.BASE, "cnae_prin": "5510801", "ht_uhs": 120, "ht_n": 2, "ht_ref": "2º trimestre de 2026"})
        self.assertTrue(any("120 quartos em 2 meios de hospedagem" in c for c in h["como"]))
        self.assertTrue(120 * 35e3 * 0.8 <= h["p50"] <= 120 * 180e3)
        f = est({**self.BASE, "cnae_prin": "8532500", "es_pres": 3000, "es_ead": 5000, "es_ano": "2024"})
        self.assertTrue(any("3.000 matrículas presenciais e 5.000 a distância" in c for c in f["como"]))
        d = est({**self.BASE, "cnae_prin": "2512800", "of_valor": 200e6, "of_ano": 2024})
        self.assertTrue(any("emitiu R$ 200 mi em debêntures" in c for c in d["como"]))
        banco = est({**self.BASE, "cnae_prin": "6499999", "of_valor": 200e6, "of_ano": 2024})
        self.assertFalse(any("debêntures" in c for c in banco["como"]))               # securitizadora: o devedor é outro

    def test_equipamentos_e_ans(self):
        e = est({**self.BASE, "cnae_prin": "8640203", "sd_eq_hemo": 40, "sd_prof": 80, "sd_fte": 50, "sd_ref": "202610"})
        self.assertTrue(any("40 máquinas de hemodiálise" in c for c in e["como"]))
        self.assertTrue(40 * 150e3 * 0.7 <= e["p50"] <= 40 * 450e3)
        hosp = est({**self.BASE, "cnae_prin": "8610101", "sd_eq_tc": 2, "sd_prof": 300, "sd_fte": 200, "sd_ref": "202610"})
        self.assertFalse(any("tomógrafo" in c for c in hosp["como"]))                  # hospital: vale o quadro, não o aparelho
        a = est({**self.BASE, "cnae_prin": "6550200", "ans_receita": 85e6, "ans_ano": "2025"})
        self.assertEqual((a["min"], a["conf"]), (85e6, "alta"))


class TestLinkedIn(unittest.TestCase):
    def test_linha_e_prova_sem_modelo(self):
        e = est({**LAB, "rx_mu": 6.5, "rx_sd": 0.4, "li_size": "51-200", "li_via": "domínio"})
        self.assertTrue(any("LinkedIn: 51 a 200 funcionários" in c and "pelo domínio do site" in c and "People Data Labs" in c
                            for c in e["como"]))
        sem = est({**LAB, "rx_pct": 0.3, "rx_peer_n": 400})
        com = est({**LAB, "rx_pct": 0.3, "rx_peer_n": 400, "li_size": "201-500", "li_via": "nome"})
        self.assertGreater(com["p50"], sem["p50"] * 2)                                 # sem modelo treinado, vira prova
        grande = est({**LAB, "rx_pct": 0.3, "rx_peer_n": 400, "li_size": "10001+"})
        self.assertTrue(any("mais de 10 mil funcionários" in c for c in grande["como"]))
        self.assertFalse(any("LinkedIn" in c for c in est({**LAB, "li_size": "abc"})["como"]))


class TestCentralDeBalancos(unittest.TestCase):
    def _html(self, linhas):
        tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in l) + "</tr>" for l in linhas)
        return f"<table><thead><tr><th></th><th>01/01/2024</th><th>31/12/2024</th></tr></thead>{tr}</table>"

    def test_leitor_da_dre(self):
        from scripts import coletar_central_balancos as C
        soma = self._html([["4", "RECEITAS", "2.393.713,98", "2.076.440,01"],
                           ["41101", "", "RECEITA DA PRESTACAO DE SERVICOS", "2.524.296,29", "2.305.933,14"],
                           ["41201", "", "( - ) IMPOSTOS INCIDENTES S/ VENDAS", "(325.230,54)", "(235.412,54)"],
                           ["41301", "", "JUROS E DESCONTOS", "66.027,54", "3.760,26"],
                           ["3", "CUSTOS E DESPESAS", "(3.333.115,37)", "(2.320.628,08)"]])
        r = C.receita(C.linhas_dre(soma))
        self.assertEqual((r["bruta"], r["como"]), (2524296.29, "soma das receitas de vendas e serviços"))
        linha = self._html([["3.01", "RECEITA OPERACIONAL BRUTA", "15.200.000,00", "12.000.000,00"],
                            ["3.02", "RECEITA LÍQUIDA", "13.100.000,00", "10.500.000,00"]])
        r2 = C.receita(C.linhas_dre(linha))
        self.assertEqual((r2["bruta"], r2["liquida"]), (15.2e6, 13.1e6))
        holding = self._html([["1", "RESULTADO FINANCEIRO", "14.059.519,23", "(42.477.714,80)"],
                              ["2", "", "RECEITAS FINANCEIRAS", "2.198,03", "(2.911,99)"]])
        self.assertIsNone(C.receita(C.linhas_dre(holding)))                          # holding: sem receita operacional

    def test_prova_exata(self):
        e = est({**LAB, "rx_mu": 6.5, "rx_sd": 0.4, "rx_cb_receita": 23e6, "rx_cb_ano": 2024})
        self.assertEqual((e["min"], e["conf"]), (23e6, "alta"))
        self.assertIn("Central de Balanços", e["como"][0])
        sem = est({**LAB, "rx_mu": 6.5, "rx_sd": 0.4, "rx_cb_receita": 23e6, "rx_cb_ano": 2024}, usar_cvm=False)
        self.assertNotEqual(sem["min"], 23e6)                                         # a validação consegue tirar a verdade


class TestIA(unittest.TestCase):
    def test_numero_sem_fonte_nao_passa(self):
        r = receita_ia.parse(json.dumps({"tipo": "informado", "faturamento_min": 20e6, "faturamento_max": 20e6, "fontes": []}))
        self.assertEqual((r["tipo"], r["min"]), ("nao_encontrado", None))

    def test_informado_com_fonte(self):
        r = receita_ia.parse(json.dumps({"tipo": "informado", "faturamento_min": 30e6, "faturamento_max": 25e6, "ano": 2025,
                                         "confianca": "alta", "empresa_confirmada": True, "metodo": "Ranking setorial.",
                                         "fontes": [{"url": "https://exemplo.com.br/ranking", "o_que_diz": "faturou R$ 25 a 30 mi"}]}))
        self.assertEqual((r["tipo"], r["min"], r["max"], r["ano"], r["conf"]), ("informado", 25e6, 30e6, 2025, "alta"))
        e = receita_ia.estimativa(r)
        self.assertEqual(e["txt"], "R$ 25 a 30 mi (2025)")
        self.assertTrue(e["ia"])
        self.assertIn("fonte: https://exemplo.com.br/ranking (faturou R$ 25 a 30 mi)", e["como"])

    def test_homonimo_baixa_a_confianca(self):
        r = receita_ia.parse(json.dumps({"tipo": "calculado", "faturamento_min": 5e6, "faturamento_max": 9e6, "confianca": "alta",
                                         "empresa_confirmada": False, "fontes": [{"url": "https://linkedin.com/company/x"}]}))
        self.assertEqual(r["conf"], "média")
        self.assertIn("atenção", " ".join(receita_ia.estimativa(r)["como"]))
        self.assertIsNone(receita_ia.estimativa(receita_ia.parse("")))


if __name__ == "__main__":
    unittest.main()
