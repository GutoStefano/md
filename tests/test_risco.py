"""Alertas de risco na Prospecção (app/screening.py): recuperação judicial, dívida ativa (PGFN), embargo (IBAMA) e
lista suja (MTE). Sem rede: só as regras e as camadas SQL."""
import unittest

import pandas as pd

from app import screening


class TestRisco(unittest.TestCase):
    def test_recuperacao_pelo_nome_e_pela_receita(self):
        pts, txt = screening.risco_info({"razao_social": "METALURGICA EXEMPLO LTDA - EM RECUPERAÇÃO JUDICIAL"})
        self.assertIn("-40", str([round(v) for v, _ in pts]))
        self.assertTrue(txt.startswith("Recuperação"))
        pts2, txt2 = screening.risco_info({"razao_social": "EXEMPLO LTDA", "rk_situacao": "falência"})
        self.assertEqual(txt2, "Falência")
        self.assertEqual(screening.risco_info({"razao_social": "RECUPERADORA DE CREDITO LTDA"}), ([], ""))  # não é recuperação judicial

    def test_divida_absoluta_e_relativa(self):
        _p, txt = screening.risco_info({"rk_pgfn_total": 3e6, "rk_pgfn_cobranca": 1.5e6, "rk_pgfn_ref": "2026T2"})
        self.assertIn("Dívida ativa", txt)
        pts, txt = screening.risco_info({"rk_pgfn_total": 400e3, "rk_pgfn_cobranca": 300e3, "rx_p50": 2e6})   # 15% do faturamento
        self.assertIn("Dívida ativa", txt)
        pts, txt = screening.risco_info({"rk_pgfn_total": 400e3, "rk_pgfn_cobranca": 300e3, "rx_p50": 30e6})  # 1%: só −5, sem alerta
        self.assertEqual((txt, [round(v) for v, _ in pts]), ("", [-5]))
        self.assertTrue(any("2º tri/2026" in t for _v, t in screening.risco_info({"rk_pgfn_total": 3e6, "rk_pgfn_cobranca": 2e6,
                                                                                  "rk_pgfn_ref": "2026T2"})[0]))

    def test_embargo_lista_suja_e_autos(self):
        _p, txt = screening.risco_info({"rk_ibama_embargos": 2, "rk_mte": 1, "rk_ibama_autos": 3, "rk_ibama_ultimo": "2025-03-01"})
        self.assertEqual(txt, "Lista suja do MTE; Embargo do IBAMA; Autos do IBAMA")
        antigo = screening.risco_info({"rk_ibama_autos": 1, "rk_ibama_ultimo": "2001-01-01"})
        self.assertEqual(antigo, ([], ""))

    def test_filtro_relativo_e_camadas(self):
        df = pd.DataFrame({"rk_pgfn_cobranca": [300e3, 300e3, None], "rx_p50": [2e6, 30e6, 5e6]})
        fica, fora = screening.filtrar_divida(df, {"sem_divida_alta": True})
        self.assertEqual((len(fica), fora), (2, 1))
        self.assertEqual(screening.filtrar_divida(df, {})[1], None)
        cols = {"rk_pgfn_total", "razao_social"}
        nomes = [n for n, _l, _c in screening._active_layers({"sem_recuperacao": True, "sem_divida_alta": True, "sem_embargo": True,
                                                              "sem_lista_suja": True}, cols)]
        self.assertEqual(nomes, ["recuperacao", "divida", "embargo", "lista_suja"])
        sem_arquivo = screening._active_layers({"sem_recuperacao": True, "sem_embargo": True}, {"razao_social"})
        self.assertEqual([n for n, _l, _c in sem_arquivo], ["recuperacao"])            # pelo nome; embargo precisa do arquivo
        self.assertIn("RECUPERACAO JUDICIAL", sem_arquivo[0][2])

    def test_filtros_no_esquema(self):
        f = {x["id"]: x for x in screening.filter_schema()}
        self.assertTrue(f["sem_recuperacao"]["default"] and f["sem_lista_suja"]["default"])
        self.assertFalse(f["sem_divida_alta"]["default"] or f["sem_embargo"]["default"])
        self.assertEqual({f[k]["grupo"] for k in ("sem_recuperacao", "sem_divida_alta", "sem_embargo", "sem_lista_suja")}, {"risco"})


if __name__ == "__main__":
    unittest.main()
