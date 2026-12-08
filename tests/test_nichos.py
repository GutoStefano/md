"""Explorador de nichos (app/nichos.py) e busca de CNAE por palavra (screening.contar_por_cnae, prefixo de classe):
RAIS e Receita fictícias pequenas, sem IA e sem rede."""
import datetime as dt
import gzip
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app import config, nichos, rais, screening

FAIXAS = ["1 a 4", "5 a 9", "10 a 19", "20 a 49", "50 a 99", "100 a 249", "250 a 499", "500 a 999", "1.000 ou mais"]


def _l(nj, simples, faixas, emp, emp250):
    return [nj, simples, *faixas, emp, emp250]


# três setores em SP/RJ: laboratório (pulverizado, crescendo), limpeza (concentrada em unidades grandes), escola (pequena)
RAIS = {
    "v": 2, "ano": 2025, "fonte": "RAIS 2025 (teste)", "faixas": FAIXAS,
    "sub": {"8640202": "Laboratórios clínicos", "8121400": "Limpeza em prédios", "8513900": "Ensino fundamental"},
    "e": {
        "8640202|SP": [_l("S", 0, [40, 20, 15, 12, 6, 2, 0, 0, 0], 1800, 0), _l("E", 0, [5, 0, 0, 0, 0, 0, 0, 0, 0], 10, 0)],
        "8640202|RJ": [_l("S", 0, [20, 8, 5, 4, 2, 1, 0, 0, 0], 700, 0)],
        "8121400|SP": [_l("S", 0, [30, 10, 6, 5, 3, 2, 2, 1, 1], 6000, 4500)],
        "8513900|SP": [_l("S", 1, [3, 2, 1, 0, 0, 0, 0, 0, 0], 40, 0)],
    },
    "w": {"8640202|SP": [["S", 4000.0, 1700]], "8640202|RJ": [["S", 3000.0, 650]], "8121400|SP": [["S", 2000.0, 5800]]},
    "ant": {"ano": 2024, "e": {"8640202|SP": [["S", 90, 1500]], "8640202|RJ": [["S", 38, 600]], "8121400|SP": [["S", 60, 6000]]}},
}

COLS = ["cnpj", "razao_social", "nat_jur_cod", "situacao", "matriz", "uf", "cnae_prin", "cnae_sec", "simples", "mei", "socio_60mais",
        "data_inicio", "porte", "capital_social", "socio_pj"]


def _emp(n, cnae, uf="SP", matriz=1, raiz=None, **kw):
    raiz = raiz or f"{n:08d}"
    e = {"cnpj": f"{raiz}{(1 if matriz == 1 else n):04d}00", "razao_social": f"EMPRESA {n} LTDA", "nat_jur_cod": "2062", "situacao": "02",
         "matriz": matriz, "uf": uf, "cnae_prin": cnae, "cnae_sec": "", "simples": 0, "mei": 0, "socio_60mais": 0,
         "data_inicio": dt.date(2001, 1, 1), "porte": "05", "capital_social": 100000.0, "socio_pj": 0}
    e.update(kw)
    return e


class TestNichos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import duckdb
        import pandas as pd
        cls.dir = Path(tempfile.mkdtemp())
        p = cls.dir / "rais.json.gz"
        with gzip.open(p, "wb") as f:
            f.write(json.dumps(RAIS).encode("utf-8"))
        cls.rais_antes = rais.BASE_PATH
        rais.BASE_PATH = p
        rais._CACHE.clear()

        linhas = []
        # laboratórios: 30 matrizes em SP (12 com sócio 60+), 10 no RJ; uma rede com 6 filiais em SP
        linhas += [_emp(i, "8640202", socio_60mais=1 if i < 12 else 0) for i in range(30)]
        linhas += [_emp(100 + i, "8640202", uf="RJ") for i in range(10)]
        linhas += [_emp(200 + i, "8640202", matriz=2, raiz="77777777") for i in range(6)]
        # limpeza: 15 matrizes, duas do Simples (não contam como alvo) e uma rede grande
        linhas += [_emp(300 + i, "8121400", simples=1 if i < 2 else 0, cnae_sec="8129000,8640202" if i == 5 else "") for i in range(15)]
        linhas += [_emp(400 + i, "8121400", matriz=2, raiz="88888888") for i in range(20)]
        df = pd.DataFrame(linhas, columns=COLS)
        cls.base = cls.dir / "rfb_base_202607.parquet"
        con = duckdb.connect()
        con.register("df", df)
        con.execute(f"COPY (SELECT * FROM df) TO '{cls.base.as_posix()}' (FORMAT PARQUET)")
        con.close()

        cls.dados_antes, cls.base_antes = config.DATA_DIR, config.screening_base_path
        config.DATA_DIR = cls.dir / "dados"
        config.screening_base_path = lambda: cls.base
        nichos._RFB.update(estado="", chave="", dados=None, erro="")
        nichos._NOMES.clear()
        screening._CONTAGENS.clear()

    @classmethod
    def tearDownClass(cls):
        rais.BASE_PATH = cls.rais_antes
        rais._CACHE.clear()
        config.DATA_DIR, config.screening_base_path = cls.dados_antes, cls.base_antes
        nichos._RFB.update(estado="", chave="", dados=None, erro="")
        nichos._NOMES.clear()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def _linha(self, r, c):
        return next(x for x in r["linhas"] if x["cnae"] == c)

    def test_rais_por_subclasse(self):
        r = rais.por_subclasse(["SP"], ("S",), None)
        lab = r["8640202"]
        self.assertEqual(lab["faixas"], [40, 20, 15, 12, 6, 2, 0, 0, 0])
        self.assertEqual((lab["emp"], lab["emp_250"], lab["emp_ant"]), (1800, 0, 1500))
        self.assertEqual(lab["sal"], [4000.0 * 1700, 1700])
        self.assertNotIn("8513900", rais.por_subclasse(["SP"], ("S",), 0))       # a escola é do Simples
        self.assertEqual(nichos.rais_contagens(["SP", "RJ"])["8640202"], [12 + 6 + 2 + 4 + 2 + 1, 0])

    def test_ranking_com_receita(self):
        r = nichos.ranking(["SP", "RJ"], "subclasse", esperar=True)
        self.assertEqual(r["rfb"]["estado"], "pronto")
        lab, limp = self._linha(r, "8640202"), self._linha(r, "8121400")
        self.assertEqual(lab["alvos"], 27)                                          # 20 a 249 empregados, SP + RJ
        self.assertEqual(lab["var_emp"], round((2500 / 2100 - 1) * 100, 1))
        self.assertEqual(lab["salario"], round((4000 * 1700 + 3000 * 650) / 2350, 2))
        self.assertEqual((lab["rf_n"], lab["rf_60"]), (40, 30.0))                   # 12 de 40 matrizes com sócio 60+
        self.assertEqual(lab["conc_redes"], round(6 / 46 * 100, 1))                 # a rede de 6 unidades, entre 46 ativas
        self.assertEqual(lab["pulv"], "Intermediário")                              # 13% das unidades: perto do limite de 15%
        self.assertEqual(limp["conc_emp"], 75.0)                                    # 4.500 de 6.000 empregos em unidades 250+
        self.assertEqual(limp["pulv"], "Concentrado")
        self.assertEqual(limp["rf_n"], 13)                                          # as duas do Simples ficam fora
        self.assertEqual(limp["var_emp"], 0.0)                                      # 6.000 empregos nos dois anos
        self.assertEqual(lab["ufs_top"][0][0], "SP")

    def test_nota_e_criterios(self):
        r = nichos.ranking(["SP", "RJ"], "subclasse", esperar=True)
        lab, limp = self._linha(r, "8640202"), self._linha(r, "8121400")
        self.assertIsNotNone(lab["nota"])
        self.assertGreater(lab["p"]["alvos"], limp["p"]["alvos"])
        self.assertGreater(lab["p"]["cresc"], limp["p"]["cresc"] if limp["p"]["cresc"] is not None else -1)
        self.assertEqual(nichos.nota({"alvos": 1.0, "pulv": 0.0, "cresc": None, "suc": None}), 50)
        self.assertIsNone(nichos.nota({"alvos": 1.0, "pulv": None, "cresc": None, "suc": None}))   # um só critério com dado
        self.assertEqual(nichos.nota({"alvos": 0.25}, ["alvos"]), 25)
        self.assertEqual(nichos._posicoes({"a": 1, "b": 2, "c": 2}), {"a": 0.0, "b": 0.75, "c": 0.75})

    def test_nivel_classe_e_sem_base(self):
        r = nichos.ranking([], "classe", esperar=True)
        lab = self._linha(r, "86402")
        self.assertEqual(lab["subs"], ["8640202"])
        self.assertEqual(lab["secao"], "Q")
        antes = config.screening_base_path
        config.screening_base_path = lambda: self.dir / "nao_existe.parquet"
        try:
            r2 = nichos.ranking(["SP"], "subclasse")
            self.assertEqual(r2["rfb"]["estado"], "sem_base")
            self.assertIsNone(self._linha(r2, "8640202")["rf_60"])
        finally:
            config.screening_base_path = antes

    def test_excel(self):
        out = self.dir / "nichos.xlsx"
        nichos.excel(str(out), ["SP"], "subclasse", ["alvos", "suc"], ["8121400", "8640202"])
        from openpyxl import load_workbook
        wb = load_workbook(out)
        self.assertEqual(wb.sheetnames, ["Nichos", "Como ler"])
        ws = wb["Nichos"]
        self.assertFalse(ws.sheet_view.showGridLines)
        self.assertEqual([ws.cell(2, 2).value, ws.cell(3, 2).value], ["8121-4/00", "8640-2/02"])    # ordem da tela
        self.assertEqual(ws.cell(1, 1).font.name, "Aptos")                                      # visual único (app/planilha.py)
        self.assertEqual(ws.cell(1, 1).border.bottom.style, "medium")
        self.assertEqual(wb["Como ler"]["B3"].value, "Como ler esta planilha")

    def test_contagem_por_cnae_e_prefixo(self):
        cont = screening.contar_por_cnae(str(self.base), {"only_matriz": True, "exclude_simples_mei": True, "ufs": ["SP"],
                                                          "cnae_in": ["9999999"]})          # a lista de CNAEs não conta
        self.assertEqual(cont, {"8640202": 30, "8121400": 13})
        layers = dict((n, c) for n, _l, c in screening._active_layers({"cnae_in": ["86402", "8121-4/00"], "cnae_sec_out": ["86402"]}))
        self.assertIn("cnae_prin LIKE '86402%'", layers["cnae"])
        self.assertIn("cnae_prin IN ('8121400')", layers["cnae"])
        import duckdb
        n = duckdb.sql(f"SELECT COUNT(*) FROM read_parquet('{self.base.as_posix()}') WHERE matriz = 1 AND ({layers['cnae']}) "
                       f"AND {layers['cnae_sec']}").fetchone()[0]
        self.assertEqual(n, 40 + 15 - 1)                     # a limpeza com 8640202 como secundário sai

    def test_camada_de_peers(self):
        # busca de peers: a lista de raízes de CNPJ achadas vira uma camada IN (...) só com dígitos
        layers = dict((n, c) for n, _l, c in screening._active_layers(
            {"peers": {"cnpjs": ["12.345.678", "11222333000181", "x", "123", "12345678"]}}))
        self.assertEqual(layers["peers"], "substr(cnpj, 1, 8) IN ('11222333','12345678')")
        self.assertEqual(screening._active_layers({"peers": {}}), [])
        self.assertEqual(screening._active_layers({"peers": "x"}), [])          # tipo errado não quebra
        self.assertNotIn("nome_in", {x["id"] for x in screening.filter_schema()})   # o filtro antigo saiu da tela


if __name__ == "__main__":
    unittest.main()
