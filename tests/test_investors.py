"""Prospecção de investidores: classificação dos fundos de PE e filtros (sem rede, com dados de exemplo)."""
import gzip
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import investors as inv


def fund(nome, gp, gp_cnpj, tipo="FIP", ano=2020, pf=False, sit="Em Funcionamento Normal"):
    return {"gp": gp, "gp_cnpj": gp_cnpj, "gp_pf": pf, "tipo": tipo, "nome": nome, "sit": sit, "ano": ano}


class TestClassificacao(unittest.TestCase):
    def test_setor_pelo_nome_e_tipo(self):
        self.assertIn("agro", inv.sectors_of("CERES CONFINA FIAGRO RESPONSABILIDADE LIMITADA", "FIAGRO"))
        self.assertIn("infra", inv.sectors_of("XYZ FUNDO DE INVESTIMENTO EM PARTICIPAÇÕES EM INFRAESTRUTURA"))
        self.assertIn("tech", inv.sectors_of("ALEXIA VENTURES 2 FIP MULTIESTRATÉGIA"))
        self.assertEqual(inv.sectors_of("ALEPO 95 FIP MULTIESTRATÉGIA"), [])

    def test_fiagro_de_participacao_x_credito(self):
        self.assertIn("fiagro", inv.strats_of("PINHEIROS FIP EM CADEIAS AGROINDUSTRIAIS - FIP FIAGRO", "FIAGRO"))
        self.assertIn("agrocred", inv.strats_of("EXITUS FIAGRO - IMOBILIÁRIO", "FIAGRO"))
        self.assertIn("agrocred", inv.strats_of("URA FIAGRO", "FIAGRO", fiagro_kind="cred"))
        self.assertIn("fiagro", inv.strats_of("URA FIAGRO", "FIAGRO", fiagro_kind="eq"))
        self.assertIn("esg", inv.strats_of("POSITIVE VENTURES FIP MULTIESTRATÉGIA IS", "FIP"))


class TestBusca(unittest.TestCase):
    def setUp(self):
        who = {
            # fundos de PE (as gestoras X e Y levantam)
            "1": fund("AGRO BRASIL FIP MULTIESTRATÉGIA", "GESTORA X", "900"),
            "2": fund("TECH VENTURES FIP CAPITAL SEMENTE", "GESTORA Y", "901", ano=2024),
            "3": fund("TERRAS FIAGRO IMOBILIÁRIO", "GESTORA Y", "901", tipo="FIAGRO"),
            "4": fund("CASA FIC FIP", "FAMILIA ALFA GESTAO", "800"),        # fundo de PE da própria investidora
            # fundos que aplicam em PE (investidores)
            "10": fund("ALFA EXCLUSIVO FIM", "FAMILIA ALFA GESTAO", "800", tipo="FIF"),
            "11": fund("BETA FIC", "BETA ASSET", "801", tipo="FIF"),
            "12": fund("JOAO FIM", "JOAO DA SILVA", "123", tipo="FIF", pf=True),
        }
        excl = {"10": True, "11": False}
        pe = {"1", "2", "3", "4"}
        quad = {"1": {"pl": 5e8, "comprom": 6e8, "integr": 4e8, "n_cot": 12,
                      "cot": {"efpc": 2, "pf": 10}, "pct": {"efpc": 40.0, "pf": 60.0}},
                "2": {"pl": 1e8, "comprom": 1e8, "integr": 5e7, "n_cot": 30, "cot": {"pf": 30}, "pct": {"pf": 100.0}}}
        ref, snaps = "202608", ["202608", "202508", "202408", "202308"]
        hold = [
            ("202608", "10", "ALFA", "1", 80e6, 0), ("202508", "10", "ALFA", "1", 70e6, 0),
            ("202608", "10", "ALFA", "2", 20e6, 5e6),                                  # novo no último ano
            ("202308", "10", "ALFA", "3", 9e6, 0),                                    # Fiagro de terras, já saiu
            ("202608", "10", "ALFA", "4", 500e6, 0),                                  # fundo da própria gestora
            ("202608", "11", "BETA", "2", 3e6, 0), ("202508", "11", "BETA", "2", 3e6, 0),   # BETA já estava
            ("202608", "12", "JOAO", "1", 50e6, 0),                                   # gestor PF: fica de fora
        ]
        data = inv._aggregate(who, excl, {}, pe, quad, hold, ref, snaps, {"3": "cred"})
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name) / "base.json.gz"
        with gzip.open(base, "wt", encoding="utf-8") as fh:
            json.dump(data, fh)
        self.p = mock.patch.object(inv, "BASE", base)
        self.p.start()
        inv._MEM.update(mtime=0.0, data=None)

    def tearDown(self):
        self.p.stop()
        inv._MEM.update(mtime=0.0, data=None)
        self.tmp.cleanup()

    def test_investidores_sem_pf_e_sem_fundo_proprio(self):
        r = inv.search({"lens": "lps"})
        nomes = [x["nome"] for x in r["rows"]]
        self.assertEqual(sorted(nomes), ["BETA ASSET", "FAMILIA ALFA GESTAO"])
        alfa = next(x for x in r["rows"] if x["nome"] == "FAMILIA ALFA GESTAO")
        self.assertEqual((alfa["total"], alfa["n_fips"], alfa["perfil"], alfa["novos"]), (100e6, 2, "family", 1))
        own = inv.search({"lens": "lps", "own": True, "q": "alfa"})["rows"][0]
        self.assertEqual(own["total"], 600e6)

    def test_historico_em_agro_e_foco(self):
        r = inv.search({"lens": "lps", "sectors": ["agro"]})
        self.assertEqual([x["nome"] for x in r["rows"]], ["FAMILIA ALFA GESTAO"])
        self.assertEqual(r["rows"][0]["sec_v"], 80e6)                    # Fiagro de terras não conta (só participação)
        self.assertEqual(inv.search({"lens": "lps", "sectors": ["agro"], "equity_only": False})["rows"][0]["sec_v"], 89e6)
        self.assertEqual(inv.search({"lens": "lps", "sectors": ["tech"], "focus": True})["n"], 1)   # BETA: 100% venture

    def test_filtros_de_atividade_tamanho_e_perfil(self):
        self.assertEqual([x["nome"] for x in inv.search({"lens": "lps", "recent": True})["rows"]], ["FAMILIA ALFA GESTAO"])
        self.assertEqual(inv.search({"lens": "lps", "min_total": 50})["n"], 1)
        self.assertEqual(inv.search({"lens": "lps", "perfil": "gestora"})["rows"][0]["nome"], "BETA ASSET")
        self.assertEqual(inv.search({"lens": "lps", "strats": ["venture"]})["n"], 2)

    def test_gestoras_com_fundo_de_pensao_entre_os_cotistas(self):
        g = inv.search({"lens": "gps", "cotistas": ["efpc"]})
        self.assertEqual([x["nome"] for x in g["rows"]], ["GESTORA X"])
        self.assertEqual(g["rows"][0]["n_lps"], 1)
        self.assertEqual(inv.search({"lens": "gps", "since": 2023})["rows"][0]["nome"], "GESTORA Y")
        det = inv.detail("gps", "900")
        self.assertEqual(det["lps"], ["FAMILIA ALFA GESTAO"])

    def test_detalhe_do_investidor(self):
        d = inv.detail("lps", "800")
        self.assertEqual([i["nome"] for i in d["items"]], ["AGRO BRASIL FIP MULTIESTRATÉGIA", "TECH VENTURES FIP CAPITAL SEMENTE",
                                                           "TERRAS FIAGRO IMOBILIÁRIO"])
        self.assertFalse(d["items"][-1]["atual"])

    def test_excel(self):
        out = Path(self.tmp.name) / "inv.xlsx"
        r = inv.export_xlsx({"lens": "lps", "sectors": ["agro"]}, str(out))
        self.assertEqual(r["n"], 1)
        self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main()
