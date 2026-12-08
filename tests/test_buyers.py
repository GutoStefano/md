"""Lista de compradores: estratégicos, grupos consolidadores e fundos de PE (base sintética, sem rede)."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import buyers, investors

LIMP, LIMP2, FAC, RH = "8121400", "8121499", "8111700", "7820500"   # LIMP2: mesma classe (81214), outra subclasse


def est(cnpj, razao, cnae, uf="SP", matriz=1, sec="", porte="05", cap=1e6, simples=0, socios="", mun="7107", ini="2000-01-01"):
    return {"cnpj": cnpj, "razao_social": razao, "nome_fantasia": "", "nat_jur_cod": "2062", "nat_jur_desc": "Ltda",
            "situacao": "02", "data_inicio": dt.date.fromisoformat(ini), "matriz": matriz, "uf": uf, "municipio": mun,
            "cnae_prin": cnae, "cnae_sec": sec, "porte": porte, "capital_social": cap, "simples": simples, "mei": 0,
            "n_socios": 2, "socio_60mais": 0, "socio_pj": 1 if any(w in socios for w in ("LTDA", "S/A", "FUNDO")) else 0,
            "socios": socios, "n_filiais": 1, "telefone": "11 5555", "email": "x@y"}


ROWS = [
    # empresa à venda: limpeza em SP, grupo ALVO HOLDING
    est("11111111000111", "ALVO LIMPEZA LTDA", LIMP, cap=1e6, socios="JOSE DA SILVA; ALVO HOLDING LTDA", sec=RH),
    # consolidador grande: mesma atividade, 3 estabelecimentos em 3 UFs, holding por trás
    est("22222222000122", "MEGA FACILITIES LTDA", LIMP, cap=50e6, socios="CONSOLIDA PARTICIPACOES LTDA"),
    est("22222222000203", "MEGA FACILITIES LTDA", LIMP, uf="RJ", matriz=2, cap=50e6),
    est("22222222000384", "MEGA FACILITIES LTDA", LIMP, uf="PR", matriz=2, cap=50e6),
    # mesmo grupo (CONSOLIDA): segunda empresa do setor → grupo consolidador
    est("33333333000133", "LIMPA BEM LTDA", LIMP, uf="MG", cap=3e6, socios="CONSOLIDA PARTICIPACOES LTDA"),
    # mesma classe (8129), outra subclasse
    est("44444444000144", "DEDETIZA SUL LTDA", LIMP2, uf="RS", cap=5e6),
    # faz limpeza como secundária
    est("55555555000155", "PREDIAL SERVICOS LTDA", FAC, cap=8e6, sec=f"{LIMP},4321500"),
    # pequena (Simples): sai com "só porte Demais"
    est("66666666000166", "LIMPEZA MINI LTDA", LIMP, porte="01", cap=2e4, simples=1),
    # em recuperação judicial: sempre fora
    est("77777777000177", "QUEBRADA LIMPEZA LTDA EM RECUPERACAO JUDICIAL", LIMP, cap=9e7),
    # do mesmo grupo da empresa à venda
    est("88888888000188", "IRMA DO ALVO LTDA", LIMP, cap=9e6, socios="ALVO HOLDING LTDA"),
    # menor que a empresa à venda (capital e estabelecimentos)
    est("99999999000199", "MENOR LIMPEZA LTDA", LIMP, cap=5e5),
    # atividade complementar (RH temporário)
    est("12121212000112", "TEMPORARIOS SA LTDA", RH, cap=20e6),
    # duas empresas do setor com um FIP como sócio (direto) e uma via holding
    est("13131313000113", "INVESTIDA UM LTDA", LIMP, cap=2e6, socios="ALFA FUNDO DE INVESTIMENTO EM PARTICIPACOES MULTIESTRATEGIA"),
    est("14141414000114", "INVESTIDA DOIS LTDA", LIMP, cap=2e6, socios="BETA HOLDING PARTICIPACOES LTDA"),
    est("15151515000115", "BETA HOLDING PARTICIPACOES LTDA", "6462000", cap=1e7, socios="BETA FUNDO DE INVESTIMENTO EM PARTICIPACOES"),
    # a holding CONSOLIDA também está na base (para achar o CNPJ do grupo)
    est("16161616000116", "CONSOLIDA PARTICIPACOES LTDA", "6462000", cap=1e8, socios="FULANO"),
]


def fip(nome, gp, gp_cnpj, set_=(), est_=("growth",), ano=2025, comprom=5e8, n_cot=30):
    return {"nome": nome, "tipo": "FIP", "gp": gp, "gp_cnpj": gp_cnpj, "gp_pf": False, "ativo": True, "ano": ano,
            "set": list(set_), "est": list(est_), "pl": comprom, "comprom": comprom, "integr": 0, "n_cot": n_cot, "cot": {}, "pct": {}}


CVM = {"ref_month": "202608", "months": ["202608"], "lps": [],
       "fips": {"1": fip("ALFA FUNDO DE INVESTIMENTO EM PARTICIPACOES MULTIESTRATEGIA", "ALFA GESTORA", "900"),
                "2": fip("BETA FUNDO DE INVESTIMENTO EM PARTICIPACOES", "BETA GESTORA", "901"),
                "3": fip("EDU FIP EDUCACAO", "EDU CAPITAL", "902", set_=("educacao",)),
                "4": fip("ADM FIP 1", "TRUST ADMINISTRADORA DE RECURSOS LTDA", "903", n_cot=2),
                "5": fip("ADM FIP 2", "TRUST ADMINISTRADORA DE RECURSOS LTDA", "903", n_cot=2)},
       "gps": [{"id": "900", "nome": "ALFA GESTORA", "fips": ["1"], "lps": []}, {"id": "901", "nome": "BETA GESTORA", "fips": ["2"], "lps": []},
               {"id": "902", "nome": "EDU CAPITAL", "fips": ["3"], "lps": ["a"] * 12}, {"id": "903", "nome": "TRUST", "fips": ["4", "5"], "lps": []}]}


class TestCompradores(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import duckdb
        import pandas as pd
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name) / "rfb_base_202607.parquet"
        con = duckdb.connect()
        con.register("df", pd.DataFrame(ROWS))
        con.execute(f"COPY (SELECT * FROM df) TO '{cls.base.as_posix()}' (FORMAT PARQUET)")
        con.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.p = [mock.patch.object(buyers, "base_path", return_value=self.base),
                  mock.patch.object(investors, "_load", return_value=CVM)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_le_a_empresa_a_venda_pela_base(self):
        t = buyers.target("11.111.111/0001-11")
        self.assertEqual(t["razao"], "ALVO LIMPEZA LTDA")
        self.assertEqual(t["cnae"], LIMP)
        self.assertEqual(t["municipio"], "São Paulo")
        self.assertEqual(t["grupos"], ["ALVO HOLDING LTDA"])
        self.assertEqual([s["c"] for s in t["sec"]], [RH])
        self.assertIn("Limpeza", t["cnae_desc"])

    def test_estrategicos_filtros_e_encaixe(self):
        r = buyers.search({"cnpj": "11111111000111"})
        nomes = [x["razao"] for x in r["strategic"]]
        self.assertEqual(nomes[0], "MEGA FACILITIES LTDA", "o maior e mais espalhado vem primeiro")
        self.assertNotIn("ALVO LIMPEZA LTDA", nomes, "a própria empresa não entra")
        self.assertNotIn("IRMA DO ALVO LTDA", nomes, "mesmo grupo fica de fora")
        self.assertNotIn("LIMPEZA MINI LTDA", nomes, "Simples fica de fora")
        self.assertNotIn("MENOR LIMPEZA LTDA", nomes, "menor que a empresa à venda")
        self.assertFalse(any("RECUPERACAO" in n for n in nomes))
        self.assertEqual(r["n_bad"], 1)
        fit = {x["razao"]: x["fit"] for x in r["strategic"]}
        self.assertEqual(fit["DEDETIZA SUL LTDA"], "classe")
        self.assertEqual(fit["PREDIAL SERVICOS LTDA"], "secundaria")
        self.assertEqual(fit["TEMPORARIOS SA LTDA"], "complementar", "a principal dele é uma secundária da empresa: complementar")
        self.assertTrue(all(0 < x["similar"] <= 100 for x in r["strategic"]))
        mega = r["strategic"][0]
        self.assertEqual(mega["ufs"], ["PR", "RJ", "SP"])
        self.assertEqual(mega["n_estab"], 3)
        self.assertTrue(any("Já opera em SP" in m for m in mega["motivos"]))
        self.assertTrue(any("50x" in m for m in mega["motivos"]))

    def test_opcoes(self):
        r = buyers.search({"cnpj": "11111111000111", "excl_group": False, "bigger": False, "only_big": False})
        nomes = [x["razao"] for x in r["strategic"]]
        for n in ("IRMA DO ALVO LTDA", "LIMPEZA MINI LTDA", "MENOR LIMPEZA LTDA"):
            self.assertIn(n, nomes)
        r = buyers.search({"cnpj": "11111111000111", "comp": [RH], "encaixes": ["complementar"]})
        self.assertEqual([x["razao"] for x in r["strategic"]], ["TEMPORARIOS SA LTDA"])
        r = buyers.search({"cnpj": "11111111000111", "ufs": ["RS"]})
        self.assertEqual([x["razao"] for x in r["strategic"]], ["DEDETIZA SUL LTDA"])
        r = buyers.search({"cnaes": [LIMP]})                    # só pelo setor, sem empresa à venda
        self.assertIsNone(r["target"])
        self.assertIn("ALVO LIMPEZA LTDA", [x["razao"] for x in r["strategic"]])

    def test_grupos_consolidadores(self):
        r = buyers.search({"cnpj": "11111111000111"})
        g = {x["nome"].upper(): x for x in r["groups"]}
        c = g["CONSOLIDA PARTICIPACOES LTDA"]
        self.assertEqual(c["n_emp"], 2)
        self.assertEqual(c["tipo"], "holding")
        self.assertEqual(c["cnpj"], "16161616000116")
        self.assertEqual(sorted(e["razao"] for e in c["empresas"]), ["LIMPA BEM LTDA", "MEGA FACILITIES LTDA"])
        self.assertNotIn("ALVO HOLDING LTDA", g, "o grupo da empresa à venda não conta a própria empresa")

    def test_fundos(self):
        r = buyers.search({"cnpj": "11111111000111"})
        f = {x["nome"]: x for x in r["funds"]}
        self.assertEqual(f["ALFA GESTORA"]["tipo"], "investida")
        self.assertEqual(f["ALFA GESTORA"]["investidas"][0]["empresa"], "INVESTIDA UM LTDA")
        self.assertEqual(f["BETA GESTORA"]["investidas"][0]["via"], "Beta Holding Participacoes Ltda", "achou o fundo via holding")
        self.assertNotIn("TRUST ADMINISTRADORA DE RECURSOS LTDA", f, "administradora fiduciária fica de fora")
        self.assertNotIn("EDU CAPITAL", f, "tese de outro setor não entra")
        r = buyers.search({"cnaes": ["8513900"]})
        self.assertEqual([x["nome"] for x in r["funds"] if x["tipo"] == "tese"], ["EDU CAPITAL"])

    def test_sem_base_da_cvm(self):
        with mock.patch.object(investors, "_load", side_effect=FileNotFoundError):
            r = buyers.search({"cnpj": "11111111000111"})
        self.assertIsNone(r["funds_base"])
        self.assertEqual(r["funds"], [])

    def test_excel_e_historico(self):
        out = Path(self.tmp.name) / "Compradores_x.xlsx"
        r = buyers.export_xlsx({"cnpj": "11111111000111"}, str(out))
        from openpyxl import load_workbook
        wb = load_workbook(out)
        self.assertEqual(wb.sheetnames, ["Resumo", "Estratégicos", "Grupos consolidadores", "Fundos de PE", "Método e fontes"])
        self.assertEqual(wb["Estratégicos"]["D2"].value, "MEGA FACILITIES LTDA")
        self.assertEqual(wb["Estratégicos"]["C1"].value, "Parecido (%)")
        self.assertFalse(wb["Estratégicos"].sheet_view.showGridLines)
        buyers.write_sidecar(out, r["target"], [{"desc": "Limpeza"}])
        meta = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(meta["_meta"]["kind"], "compradores")
        self.assertEqual(meta["_meta"]["cnpj"], "11111111000111")
        self.assertEqual(meta["company_name"], "ALVO LIMPEZA LTDA")


class TestPipeline(unittest.TestCase):
    def test_lista_de_compradores_entra_na_pasta_mas_nao_cria_deal(self):
        from app import pipeline, home
        now = dt.datetime.now()
        base = {"verdict": "", "project": "", "risco": "", "host": "h", "author": "", "analyst": "", "mine": True, "uf": "SP",
                "cidade": "", "setor": "", "receita": None, "ebitda": None, "ev5x": None, "margem": None, "net_income": None,
                "ebitda_alvo": None, "cost_usd": None}
        items = [{**base, "kind": "compradores", "file": "Compradores_1.xlsx", "company": "SO COMPRADORES LTDA",
                  "cnpj": "99999999000199", "mtime": now},
                 {**base, "kind": "compradores", "file": "Compradores_2.xlsx", "company": "ALVO LIMPEZA LTDA",
                  "cnpj": "11111111000111", "mtime": now},
                 {**base, "kind": "raiox", "file": "RaioX_1.pdf", "company": "ALVO LIMPEZA LTDA",
                  "cnpj": "11111111000111", "mtime": now}]
        with mock.patch.object(home, "_collect", return_value=items), mock.patch.object(pipeline, "all_events", return_value=[]):
            deals = pipeline.build()
        self.assertEqual(len(deals), 1, "lista de compradores sozinha não vira deal")
        self.assertEqual(sorted(f["file"] for f in deals[0]["files"]), ["Compradores_2.xlsx", "RaioX_1.pdf"])
        self.assertIn("Lista de compradores", [f["label"] for f in deals[0]["files"]])


if __name__ == "__main__":
    unittest.main()


INTER, TI, GESTSAUDE, ACAD, IMOB = "7490104", "6311900", "8660700", "9313100", "6821801"
ROWS_SAUDE = [
    est("20000000000100", "INTERMED SAUDE LTDA", INTER, sec=f"{TI},{GESTSAUDE}", cap=1e6),
    # academia que declara "intermediação" (genérico) como secundária: NÃO é compradora
    est("21000000000100", "ACADEMIA FIT LTDA", ACAD, sec=INTER, cap=90e6),
    # outra intermediadora, de outro ramo (imóveis): só a principal genérica em comum, NÃO entra
    est("22000000000100", "OUTRA INTERMEDIACAO DE IMOVEIS LTDA", INTER, sec=IMOB, cap=50e6),
    # mesma atividade e mesmo perfil (TI + gestão de saúde): entra como mesma atividade
    est("23000000000100", "REDE SAUDE INTERMEDIACAO LTDA", INTER, sec=f"{GESTSAUDE},{TI}", cap=20e6),
    # healthtech: principal é uma secundária da empresa e cobre o resto do perfil: complementar
    est("24000000000100", "HEALTHTECH DADOS LTDA", TI, sec=GESTSAUDE, cap=10e6),
]
STATS = {INTER: (274000, 22.0), TI: (135000, 6.8), GESTSAUDE: (20000, 4.0), ACAD: (62000, 5.8), IMOB: (50000, 8.0)}


class TestSemelhanca(unittest.TestCase):
    """Comprador estratégico tem que se parecer de verdade: CNAE genérico não traz candidato sozinho."""
    @classmethod
    def setUpClass(cls):
        import duckdb
        import pandas as pd
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name) / "rfb_base_202607.parquet"
        con = duckdb.connect()
        con.register("df", pd.DataFrame(ROWS_SAUDE))
        con.execute(f"COPY (SELECT * FROM df) TO '{cls.base.as_posix()}' (FORMAT PARQUET)")
        con.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.p = [mock.patch.object(buyers, "base_path", return_value=self.base),
                  mock.patch.object(buyers, "_cnae_stats", return_value=(5_700_000, STATS)),
                  mock.patch.object(investors, "_load", return_value=CVM)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_cnae_generico_nao_traz_comprador(self):
        r = buyers.search({"cnpj": "20000000000100", "bigger": False})
        fit = {x["razao"]: x["fit"] for x in r["strategic"]}
        self.assertNotIn("ACADEMIA FIT LTDA", fit, "academia com 'intermediação' como secundária não é compradora")
        self.assertNotIn("OUTRA INTERMEDIACAO DE IMOVEIS LTDA", fit, "só a atividade genérica em comum não basta")
        self.assertEqual(fit.get("REDE SAUDE INTERMEDIACAO LTDA"), "mesma")
        self.assertEqual(fit.get("HEALTHTECH DADOS LTDA"), "complementar")
        self.assertTrue(r["core"][0]["generico"])
        rede = next(x for x in r["strategic"] if x["razao"] == "REDE SAUDE INTERMEDIACAO LTDA")
        self.assertTrue(any("Em comum" in m for m in rede["motivos"]))

    def test_genericidade(self):
        n, st = buyers._cnae_stats(self.base)
        self.assertGreaterEqual(buyers._gen(st, INTER), buyers.GENERIC_G)
        self.assertLess(buyers._gen(st, GESTSAUDE), buyers.GENERIC_G)
        self.assertLess(buyers._w(n, st, INTER), buyers._w(n, st, GESTSAUDE))
