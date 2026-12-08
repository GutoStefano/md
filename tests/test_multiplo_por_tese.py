"""Múltiplo EV/EBITDA por tese (dez/2026): cada tese tem o seu (SaaS 6x, indústria 5x), as teses antigas herdam o
múltiplo geral que o fundo usava, e o painel/pipeline recalculam o EV de cada análise com o múltiplo da tese dela.
Também: as iniciais do analista saíram da tela e vêm do nome em Config › Equipe."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, home, prompts, tese  # noqa: E402


class _ConfigTemp(unittest.TestCase):
    def setUp(self):                              # config temporário: nunca toca o config real do usuário
        self._old = config.CONFIG_PATH
        config.CONFIG_PATH = Path(tempfile.mkdtemp(prefix="sfa_mult_")) / "config.json"

    def tearDown(self):
        config.CONFIG_PATH = self._old


class TestMultiploPorTese(_ConfigTemp):
    def test_teses_antigas_herdam_o_multiplo_geral(self):
        t = tese.preset("search_fund")
        del t["ev_multiple"]                                              # tese salva antes de dez/2026
        config.save_config({"ev_multiple": 6.0, "tese": t, "tese_ativa": "t_principal",
                            "teses": [{"id": "t_principal", "tese": t}, {"id": "t_ind00001", "tese": {**t, "nome": "Indústria"}}]})
        self.assertEqual([x["tese"]["ev_multiple"] for x in tese._carregar()["teses"]], [6.0, 6.0])
        self.assertEqual(config.ev_multiple(), 6.0)
        self.assertEqual(tese.current()["ev_multiple"], 6.0)

    def test_cada_tese_com_o_seu_multiplo(self):
        saas = tese.nova("Tese de SaaS")
        ind = tese.nova("Tese de Indústria")
        tese.save({**tese.get(saas), "ev_multiple": "6"}, saas)
        tese.save({**tese.get(ind), "ev_multiple": "5,5"}, ind)
        self.assertEqual((tese.get(saas)["ev_multiple"], tese.get(ind)["ev_multiple"]), (6.0, 5.5))
        tese.ativar(saas)
        self.assertEqual(config.ev_multiple(), 6.0)
        self.assertIn("Enterprise Value @6x EBITDA", prompts.get_system_prompt())
        with tese.usando(tese.get(ind), ind):                             # análise com a outra tese
            self.assertEqual(config.ev_multiple(), 5.5)
            self.assertEqual(tese.current_id(), ind)
            self.assertIn("Enterprise Value @5,5x EBITDA", prompts.get_system_prompt())
        self.assertEqual((config.ev_multiple(), tese.current_id()), (6.0, saas))
        self.assertIn("EV (6x EBITDA) < R$ 100 mi", tese.summary())

    def test_salvar_sem_o_multiplo_mantem_e_valor_fora_da_faixa_e_recusado(self):
        tid = tese.lista()["ativa"]
        tese.save({**tese.get(tid), "ev_multiple": 7}, tid)
        sem = {k: v for k, v in tese.get(tid).items() if k != "ev_multiple"}
        tese.save({**sem, "margin_min": 20}, tid)                          # outra tela salva sem o múltiplo
        self.assertEqual((tese.get(tid)["ev_multiple"], tese.get(tid)["margin_min"]), (7.0, 20))
        tese.save({**tese.get(tid), "ev_multiple": ""}, tid)               # campo apagado: fica o salvo
        self.assertEqual(tese.get(tid)["ev_multiple"], 7.0)
        with self.assertRaises(ValueError) as e:
            tese.save({**tese.get(tid), "ev_multiple": 45}, tid)
        self.assertIn("Múltiplo de EV/EBITDA", str(e.exception))
        self.assertTrue(tese.is_default(tese.get(tid) | {"margin_min": 15.0}))   # o múltiplo não conta como limite mudado

    def test_rota_da_tese_e_configuracoes(self):
        from fastapi.testclient import TestClient
        from app import main
        c = TestClient(main.app)
        tid = c.get("/api/tese").json()["id"]
        t = c.get("/api/tese").json()["tese"]
        r = c.post("/api/tese", json={"id": tid, "tese": {**t, "ev_multiple": "6,5"}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["tese"]["ev_multiple"], 6.5)
        self.assertEqual(c.get("/api/settings").json()["ev_multiple"], 6.5)
        c.post("/api/settings", json={"ev_multiple": 9})                    # o múltiplo geral não existe mais
        self.assertEqual(config.ev_multiple(), 6.5)
        self.assertNotIn('id="analyst"', c.get("/").text)                   # o campo das iniciais saiu
        self.assertIn('data-k="ev_multiple"', c.get("/").text)


class TestEVDasAnalises(_ConfigTemp):
    def test_multiplo_da_tese_de_cada_analise(self):
        saas = tese.nova("Tese de SaaS")
        tese.save({**tese.get(saas), "ev_multiple": 6}, saas)
        tese.save({**tese.get("t_principal"), "ev_multiple": 5}, "t_principal")
        mapa = tese.mapa_multiplos()
        self.assertEqual(tese.multiplo_da_analise({"tese_id": saas, "ev_multiple": 5.0}, mapa), 6.0)       # pelo id
        self.assertEqual(tese.multiplo_da_analise({"tese": {"nome": "Tese de SaaS"}, "ev_multiple": 4}, mapa), 6.0)  # pelo nome
        self.assertEqual(tese.multiplo_da_analise({"tese": {"nome": ""}}, mapa), 5.0)            # a tese principal
        self.assertEqual(tese.multiplo_da_analise({"tese_id": "t_apagada", "ev_multiple": 7.5}, mapa), 7.5)  # excluída: o da época
        self.assertEqual(tese.multiplo_da_analise({}, mapa), 5.0)                                 # sem nada: o da tese em uso
        # o EV da análise de SaaS sai a 6x mesmo com outra tese em uso
        data = {"financial_metrics": {"ebitda_margin": "R$ 2,0M EBITDA / 20% margem", "ev_5x_ebitda": "R$ 10M"},
                "_meta": {"ev_multiple": 6.0, "tese_id": saas}}
        self.assertEqual(home._financials(data, tese.multiplo_da_analise(data["_meta"], mapa))["ev"], 12_000_000)

    def test_job_guarda_o_id_da_tese(self):
        saas = tese.nova("Tese de SaaS")
        with tese.usando(tese.get(saas), saas):
            self.assertEqual(tese.current_id(), saas)
        with tese.usando(tese.get(saas)):                                  # quem fixou sem id (Prospecção)
            self.assertEqual(tese.current_id(), "")
        self.assertEqual(tese.current_id(), tese.lista()["ativa"])


class TestIniciais(_ConfigTemp):
    def test_iniciais_saem_do_nome(self):
        for nome, ini in (("Augusto Silva", "AS"), ("ana maria de souza lima", "AL"), ("Bruno", "B"),
                          ("  Carla   dos   Reis ", "CR")):
            config.save_config({"user_name": nome})
            self.assertEqual(config.analyst_initials(), ini, nome)

    def test_sem_nome_ficam_as_iniciais_salvas_menos_o_exemplo(self):
        config.save_config({"user_name": "", "analyst_initials": "XY"})
        self.assertEqual(config.analyst_initials(), "XY")
        config.save_config({"analyst_initials": "PA"})                     # o "PA" de fábrica não é de ninguém
        self.assertEqual(config.analyst_initials(), "")


if __name__ == "__main__":
    unittest.main()
