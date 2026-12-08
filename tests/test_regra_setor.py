"""Régua de faturamento do setor (busca por setor): a regra da pesquisa, conferida com balanços reais, vira faixa de
faturamento e EBITDA por empresa. Sem IA e sem rede."""
import math
import unittest

import numpy as np
import pandas as pd

from app import receita, regra_setor as rs

ALVO = receita.ano_alvo()


class TestValidar(unittest.TestCase):
    def test_regra_valida_e_corrigida(self):
        g = rs.validar({"medida": "Funcionários", "min": "300000", "tipico": 200000, "max": 450000,
                        "margem_ebitda_min": 20, "margem_ebitda_max": 0.1,
                        "fontes": ["https://exemplo.com.br/estudo", {"titulo": "x", "url": "javascript:alert(1)"}], "obs": "  a  b "})
        self.assertEqual(g["medida"], "funcionario")
        self.assertEqual((g["min"], g["tipico"], g["max"]), (200000, 300000, 450000))      # fora de ordem: ordena
        self.assertEqual((g["margem_min"], g["margem_max"]), (0.1, 0.2))                   # 20 vira 20%; ordena
        self.assertEqual([f["url"] for f in g["fontes"]], ["https://exemplo.com.br/estudo"])   # link estranho sai
        self.assertEqual(g["obs"], "a b")

    def test_regra_absurda_ou_vazia_cai(self):
        self.assertIsNone(rs.validar(None))
        self.assertIsNone(rs.validar({"min": 0, "max": 0}))
        self.assertIsNone(rs.validar({"tipico": 500}))                                    # R$ 500 por funcionário/ano
        g = rs.validar({"medida": "por loja", "tipico": 2_000_000})
        self.assertEqual(g["medida"], "unidade")
        self.assertAlmostEqual(g["min"], 2_000_000 / 1.5)
        self.assertIsNone(g["margem_min"])


def _emp(nome, li=None, cvm=None, cb=None, ano=None, filiais=0, cnae="6204000"):
    return {"razao_social": nome, "nome_fantasia": None, "li_size": li, "rx_cvm_receita": cvm, "rx_cvm_ano": ano if cvm else None,
            "rx_cb_receita": cb, "rx_cb_ano": ano if cb else None, "n_filiais": filiais, "cnae_prin": cnae}


class TestCalibrar(unittest.TestCase):
    REGRA = rs.validar({"min": 200_000, "tipico": 300_000, "max": 450_000, "margem_ebitda_min": 10, "margem_ebitda_max": 20,
                        "fontes": ["https://exemplo.com.br/a"]})

    def test_tamanho_dentro_da_faixa(self):
        self.assertAlmostEqual(10 ** rs.x_centro((11, 50)), (11 * 50) ** 0.5, delta=0.5)  # α = 0: meio geométrico
        antes = rs.ALFA_ZIPF
        try:
            rs.ALFA_ZIPF = 1.0                                                            # Zipf: mais empresas perto do piso
            self.assertTrue(11 < 10 ** rs.x_centro((11, 50)) < (11 * 50) ** 0.5)
        finally:
            rs.ALFA_ZIPF = antes
        self.assertAlmostEqual(rs.x_centro((5, 5), "unidade"), math.log10(5))           # unidades: número exato

    def test_balanco_corrigido_e_por_funcionario(self):
        r = _emp("A", li="51-200", cb=10_000_000, ano=ALVO)
        self.assertAlmostEqual(rs.por_unidade(r, "funcionario"), 10_000_000 / 10 ** rs.x_centro((51, 200)))
        velho = _emp("B", li="51-200", cb=10_000_000, ano=ALVO - 7)
        self.assertIsNone(rs.por_unidade(velho, "funcionario"))                           # balanço antigo não é régua
        corr = rs.receita_publicada(_emp("C", cb=10_000_000, ano=ALVO - 2))[0]
        self.assertGreater(corr, 10_000_000)                                              # IPCA até o último ano fechado
        self.assertIsNone(rs.por_unidade(_emp("D", cb=10_000_000, ano=ALVO), "funcionario"))   # sem LinkedIn

    def test_bayes_empirico_encolhe_para_os_balancos(self):
        x = rs.x_centro((51, 200))
        g0 = rs.calibrar(self.REGRA, [], [])
        self.assertEqual(g0["base"], "pesquisa")
        self.assertAlmostEqual(g0["tipico"], 300_000)                                     # só a pesquisa
        self.assertIn("pela pesquisa do setor", rs.texto_regra(g0))
        g5 = rs.calibrar(self.REGRA, [], [(600_000, x)] * 5)
        g40 = rs.calibrar(self.REGRA, [], [(600_000, x)] * 40)
        self.assertEqual((g5["base"], g5["n"]), ("cnae", 5))
        self.assertTrue(300_000 < g5["tipico"] < g40["tipico"] < 600_000)               # mais balanço, mais perto deles
        self.assertGreater(g40["tipico"], 550_000)
        g2 = rs.calibrar(self.REGRA, [], [(600_000, x)] * 2)                             # poucos: conta pouco, mas conta
        self.assertEqual(g2["base"], "pesquisa")
        self.assertTrue(300_000 < g2["tipico"] < g5["tipico"])
        self.assertIsNone(rs.calibrar(None, [], [(600_000, x)] * 4))                     # sem pesquisa e poucos balanços
        self.assertEqual(rs.calibrar(None, [], [600_000] * 5)["base"], "cnae")             # só o número (sem tamanho) vale

    def test_lista_vale_mais_que_cnae_e_margem_continua(self):
        lista = [_emp(f"E{i}", li="51-200", cb=v, ano=ALVO) for i, v in enumerate((20e6, 25e6, 30e6))]
        g = rs.calibrar(self.REGRA, lista, [])
        self.assertEqual((g["base"], g["n"]), ("lista", 3))
        self.assertEqual(g["nomes"], ["E0", "E1", "E2"])
        reais = [v / 10 ** rs.x_centro((51, 200)) for v in (20e6, 25e6, 30e6)]
        media = 10 ** (sum(math.log10(v) for v in reais) / 3)
        self.assertTrue(min(media, 300_000) < g["tipico"] < max(media, 300_000))        # entre a pesquisa e os balanços
        self.assertLess(abs(math.log10(g["tipico"] / media)), abs(math.log10(g["tipico"] / 300_000)) + 0.05)
        self.assertEqual(g["margem_min"], 0.1)                                            # a margem da pesquisa continua
        self.assertIn("conferido com o balanço de 3 empresas da lista", rs.texto_regra(g))

    def test_elasticidade_pelo_tamanho(self):
        # balanços com faturamento ∝ funcionários^1,3: o β estimado sai bem acima de 1 (mas encolhido para ele)
        pts = [(300_000 * (10 ** x / 100) ** 0.3, x) for x in (1.2, 1.5, 1.8, 2.1, 2.4, 2.7, 3.0, 3.3) for _ in range(5)]
        g = rs.calibrar(None, [], pts)
        self.assertTrue(1.15 < g["beta"] <= 1.3)
        self.assertEqual(rs.calibrar(None, [], [(300_000, 2.0)] * 6)["beta"], rs.BETA0)   # sem variedade de tamanho
        # empresa pequena: o faturamento por pessoa da régua (de empresas maiores) é reduzido
        pequeno = rs.curva_regra(g, (11, 50), "funcionario")
        sem = rs.curva_regra(dict(g, beta=1.0), (11, 50), "funcionario")
        self.assertLess((pequeno * receita.GRID).sum(), (sem * receita.GRID).sum())


def _df_modelo(linhas):
    """Linhas com a estimativa do modelo já aplicada (como screening.aplicar_receita deixa)."""
    df = pd.DataFrame([dict(_emp(n, li=li, cvm=cvm, ano=ALVO if cvm else None), rx_ia=False) for n, li, cvm, _q in linhas])
    df["rx_q"] = [q for *_x, q in linhas]
    df["rx_min"] = [10 ** q[receita.QS.index(0.25)] if q else None for *_x, q in linhas]
    df["rx_max"] = [10 ** q[receita.QS.index(0.75)] if q else None for *_x, q in linhas]
    df["rx_p50"] = [10 ** q[receita.QS.index(0.5)] if q else None for *_x, q in linhas]
    df["rx_conf"] = ["baixa" if q else "" for *_x, q in linhas]
    df["rx_txt"] = ["modelo" if q else "" for *_x, q in linhas]
    df["rx_como"] = ["estimativa central R$ 1 mi; metade das chances entre R$ 1 a 2 mi e 80% entre R$ 1 a 3 mi; capital e idade"
                     if q else "" for *_x, q in linhas]
    return df


class TestAplicar(unittest.TestCase):
    REGRA = rs.validar({"min": 200_000, "tipico": 300_000, "max": 450_000, "margem_ebitda_min": 10, "margem_ebitda_max": 20})

    def test_mesma_faixa_do_linkedin_nao_sai_igual(self):
        pequena = receita.q_de_faixa(1e6, 3e6)            # o modelo (capital, idade, filiais…) acha uma menor
        grande = receita.q_de_faixa(8e6, 20e6)            # e outra maior, ambas com 11-50 no LinkedIn
        df = _df_modelo([("PEQUENA", "11-50", None, pequena), ("GRANDE", "11-50", None, grande)])
        rs.aplicar(df, rs.calibrar(self.REGRA, [], []))
        a, b = df.to_dict("records")
        self.assertLess(a["rx_p50"] * 1.5, b["rx_p50"])
        self.assertNotEqual(a["rx_txt"], b["rx_txt"])
        self.assertTrue(1e6 < a["rx_p50"] < 11 * 50 * 300_000)                              # entre o modelo e a regra
        self.assertIn("LinkedIn", a["rx_como"])
        self.assertIn("capital e idade", a["rx_como"])                                       # o porquê do modelo fica
        self.assertEqual(a["rx_como"].count("estimativa central"), 1)                        # só a central combinada
        self.assertEqual(len(a["rx_q"]), len(receita.QS))

    def test_peso_e_lei_do_simples(self):
        # modelo preso no teto do Simples; a regra sozinha passaria dele: a combinação fica perto do teto, não na regra
        simples = receita.q_de_faixa(2e6, 4.5e6)
        df = _df_modelo([("SIMPLES", "51-200", None, simples)])
        g = rs.calibrar(self.REGRA, [], [])
        rs.aplicar(df, g)
        r = df.to_dict("records")[0]
        so_regra = 10 ** rs.x_centro((51, 200)) * 300_000
        self.assertTrue(3e6 < r["rx_p50"] < so_regra)
        self.assertAlmostEqual((rs.combinar(None, np.ones(3) / 3, 0.4)).sum(), 1.0)
        p1, p2 = np.array([0.7, 0.2, 0.1]), np.array([0.1, 0.2, 0.7])
        self.assertTrue(np.allclose(rs.combinar(p1, p2, 0.0), p1))
        self.assertTrue(np.allclose(rs.combinar(p1, p2, 1.0), p2))

    def test_sem_modelo_balanco_e_sem_tamanho(self):
        df = _df_modelo([("SO LINKEDIN", "11-50", None, None), ("PUBLICA BALANCO", "51-200", 50_000_000, None),
                         ("SEM TAMANHO", None, None, receita.q_de_faixa(2e6, 8e6))])
        df.loc[1, ["rx_min", "rx_max", "rx_conf"]] = [50e6, 50e6, "alta"]
        g = rs.calibrar(self.REGRA, [], [])
        rs.aplicar(df, g)
        r = df.to_dict("records")
        self.assertTrue(11 * 200_000 < r[0]["rx_p50"] < 50 * 450_000)                       # sem modelo: só a regra
        self.assertAlmostEqual(r[0]["rx_p50"] / ((11 * 50) ** 0.5 * 300_000), 1, delta=0.1)
        self.assertIn("LinkedIn", r[0]["rx_como"])
        self.assertEqual((r[1]["rx_min"], r[1]["rx_conf"]), (50e6, "alta"))                  # balanço publicado fica
        self.assertAlmostEqual(r[1]["eb_min"], 5e6)                                          # e ganha o EBITDA (10% a 20%)
        self.assertAlmostEqual(r[1]["eb_max"], 10e6)
        self.assertEqual(r[2]["rx_txt"], "modelo")                                           # sem tamanho: estimativa de antes
        self.assertTrue(r[2]["eb_txt"])
        res = rs.resumo(g)
        self.assertEqual(res["margem"], "10% a 20%")


if __name__ == "__main__":
    unittest.main()
