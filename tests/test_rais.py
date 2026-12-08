"""Tamanho do setor pela RAIS (app/rais.py): somas por CNAE/UF/natureza/Simples, salário ponderado, variação contra
o ano anterior, textos do Estudo setorial e a aba "Setor (RAIS)" da Prospecção. Base fictícia pequena, sem IA."""
import datetime as dt
import gzip
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app import rais, screening

FAIXAS = ["1 a 4", "5 a 9", "10 a 19", "20 a 49", "50 a 99", "100 a 249", "250 a 499", "500 a 999", "1.000 ou mais"]


def _linha(nj, simples, faixas, empregos):
    return [nj, simples, *faixas, empregos]


BASE = {
    "v": 1, "ano": 2025, "fonte": "RAIS 2025 (teste)", "faixas": FAIXAS, "sub": {"8121400": "Limpeza em prédios"},
    "e": {
        # limpeza (classe 81214) em SP e RJ; outra subclasse da mesma divisão (8129000) em SP
        "8121400|SP": [_linha("S", 0, [10, 5, 4, 3, 2, 1, 0, 0, 0], 900), _linha("S", 1, [20, 4, 1, 0, 0, 0, 0, 0, 0], 120),
                       _linha("E", 1, [7, 0, 0, 0, 0, 0, 0, 0, 0], 14), _linha("P", 0, [0, 0, 0, 0, 0, 1, 0, 0, 0], 150)],
        "8121400|RJ": [_linha("S", 0, [2, 1, 1, 1, 0, 0, 0, 0, 0], 60)],
        "8129000|SP": [_linha("S", 0, [1, 0, 0, 0, 0, 0, 0, 0, 1], 1500)],
    },
    "w": {"8121400|SP": [["S", 2000.0, 1000], ["E", 1500.0, 10], ["P", 9000.0, 150]],
          "8121400|RJ": [["S", 3000.0, 50]]},
    "ant": {"ano": 2024, "e": {"8121400|SP": [["S", 40, 900]], "8121400|RJ": [["S", 4, 50]]}},
}


class TestRais(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        p = cls.dir / "rais.json.gz"
        with gzip.open(p, "wb") as f:
            f.write(json.dumps(BASE).encode("utf-8"))
        cls.antes = rais.BASE_PATH
        rais.BASE_PATH = p
        rais._CACHE.clear()

    @classmethod
    def tearDownClass(cls):
        rais.BASE_PATH = cls.antes
        rais._CACHE.clear()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_subclasse_classe_e_divisao(self):
        self.assertEqual(rais.subclasses(["8121-4/00"]), ["8121400"])
        self.assertEqual(rais.subclasses(["81214"]), ["8121400"])
        self.assertEqual(rais.subclasses(["81"]), ["8121400", "8129000"])
        self.assertEqual(rais.subclasses([]), ["8121400", "8129000"])
        self.assertIsNone(rais.resumo(["9999999"]))

    def test_recorte_da_prospeccao(self):
        r = rais.resumo(["8121400"], ["SP"], ("S",), 0)              # Ltda/S.A. fora do Simples, só SP
        self.assertEqual(r["estabelecimentos"], 25)
        self.assertEqual(r["empregos"], 900)
        self.assertEqual([f["estabelecimentos"] for f in r["faixas"]][:6], [10, 5, 4, 3, 2, 1])
        self.assertEqual(r["de_20_a_99"], 5)
        self.assertEqual(r["de_100_ou_mais"], 1)
        self.assertEqual(r["salario_medio"], 2000.0)
        self.assertEqual(r["recorte"], {"cnaes": ["8121-4/00"], "ufs": ["SP"], "nj": ["S"], "simples": 0})

    def test_privadas_somam_e_publico_fica_de_fora(self):
        r = rais.resumo(["81214"], None)                             # padrão: empresas privadas (S + E), Brasil
        self.assertEqual(r["estabelecimentos"], 25 + 25 + 7 + 5)
        self.assertEqual(r["empregos"], 900 + 120 + 14 + 60)
        self.assertEqual([u["uf"] for u in r["por_uf"]], ["SP", "RJ"])
        # salário ponderado pelo nº de vínculos: (2000*1000 + 1500*10 + 3000*50) / 1060
        self.assertAlmostEqual(r["salario_medio"], round((2000 * 1000 + 1500 * 10 + 3000 * 50) / 1060, 2))
        tudo = rais.resumo(["81214"], None, nj=None)                  # sem filtro de natureza: entra o público
        self.assertEqual(tudo["empregos"], r["empregos"] + 150)

    def test_variacao_compara_sem_o_filtro_do_simples(self):
        r = rais.resumo(["81214"], None, ("S",), 0)
        a = r["anterior"]
        self.assertEqual(a["ano"], 2024)
        # 2025 sem filtro do Simples: estabelecimentos S = 25 + 25 + 5 = 55, empregos = 900 + 120 + 60 = 1080
        self.assertEqual(a["var_estab_pct"], round((55 / 44 - 1) * 100, 1))
        self.assertEqual(a["var_emp_pct"], round((1080 / 950 - 1) * 100, 1))

    def test_textos_do_estudo(self):
        bloco, r = rais.prompt_block("81214")
        self.assertIn("RAIS 2025", bloco)
        self.assertIn("Estabelecimentos com empregado: 62", bloco)
        self.assertIn("Não invente", bloco)
        anexo = rais.appendix_md(r, "8121-4")
        self.assertIn("## Anexo: Mercado de trabalho do setor (RAIS 2025)", anexo)
        self.assertIn("| 1 a 4 | 39 |", anexo)
        self.assertIn("RAIS 2025 (teste)", anexo)
        self.assertNotIn("None", anexo)
        self.assertEqual(rais.prompt_block(None), ("", None))
        self.assertEqual(rais.appendix_md(None), "")

    def test_recorte_segue_os_filtros(self):
        r = screening.rais_do_recorte({"cnae_in": ["8121-4/00"], "ufs": ["SP", "RJ"], "exclude_simples_mei": True})
        self.assertEqual(r["recorte"]["nj"], ["S"])                  # base enxuta: Ltda/S.A.
        self.assertEqual(r["recorte"]["simples"], 0)
        self.assertEqual(r["estabelecimentos"], 25 + 5)
        r = screening.rais_do_recorte({"cnae_in": ["8121400"], "ufs": [], "only_ltda_sa": False})
        self.assertEqual(r["recorte"]["nj"], ["E", "S"])
        self.assertIsNone(r["recorte"]["simples"])

    def test_aba_setor_no_excel(self):
        import duckdb
        import pandas as pd
        from openpyxl import load_workbook
        from tests.test_screening_xlsx import COLS_BASE, _empresa
        df = pd.DataFrame([_empresa(1, cnae_prin="8121400"), _empresa(2, cnae_prin="8121400", socio_60mais=1)], columns=COLS_BASE)
        base = self.dir / "rfb_base_202607.parquet"
        con = duckdb.connect()
        con.register("df", df)
        con.execute(f"COPY (SELECT * FROM df) TO '{base.as_posix()}' (FORMAT PARQUET)")
        con.close()
        out = self.dir / "Prospeccao_teste.xlsx"
        res = screening.run_screening(str(base), {"cnae_in": ["8121-4/00"], "ufs": ["SP"], "exclude_simples_mei": True}, str(out))
        self.assertEqual(res["rais"]["estabelecimentos"], 25)
        wb = load_workbook(out)
        self.assertIn("Setor (RAIS)", wb.sheetnames)
        ws = wb["Setor (RAIS)"]
        textos = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
        self.assertIn("Tamanho do setor na RAIS 2025", textos)
        self.assertIn("Estabelecimentos com empregado", textos)
        self.assertTrue(any("Ltda e S.A. fora do Simples; SP" in t for t in textos))
        self.assertTrue(any(t.startswith("Fonte: RAIS 2025 (teste)") for t in textos))
        self.assertNotIn("None", " ".join(textos))


class TestBaseReal(unittest.TestCase):
    """A base que vai no app: ano, fonte e totais na ordem de grandeza oficial (RAIS 2025: ~60 mi de empregos)."""

    def test_base_do_app(self):
        p = Path(__file__).resolve().parent.parent / "assets" / "rais_base.json.gz"
        if not p.exists():
            self.skipTest("base RAIS ainda não gerada")
        b = json.loads(gzip.open(p).read().decode("utf-8"))
        self.assertGreaterEqual(b["ano"], 2025)
        self.assertIn("sem CNPJ", b["fonte"])
        emp = sum(r[11] for rows in b["e"].values() for r in rows)
        est = sum(sum(r[2:11]) for rows in b["e"].values() for r in rows)
        self.assertGreater(emp, 50_000_000)
        self.assertGreater(est, 3_000_000)
        self.assertGreater(len(b["w"]), 10_000)                       # salário médio presente
        self.assertTrue(b.get("ant"))


if __name__ == "__main__":
    unittest.main()
