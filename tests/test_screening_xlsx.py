"""Planilha da Prospecção de clientes: só as colunas que ajudam a decidir, nomes em português, números e datas de verdade,
sem a coluna Motivo. Roda o funil de verdade (DuckDB) sobre uma base fictícia pequena."""
import datetime as dt
import shutil
import tempfile
import unittest
from pathlib import Path

from app import screening

COLS_BASE = ["cnpj", "razao_social", "nome_fantasia", "nat_jur_cod", "nat_jur_desc", "situacao", "data_inicio", "matriz", "uf", "municipio",
             "cnae_prin", "cnae_sec", "porte", "capital_social", "simples", "mei", "n_socios", "socio_60mais", "socio_pj", "socios",
             "n_filiais", "telefone", "email"]


def _empresa(n, **kw):
    e = {"cnpj": f"1122233300{n:02d}{n:02d}", "razao_social": f"EMPRESA FICTÍCIA {n} LTDA", "nome_fantasia": f"FICTÍCIA {n}",
         "nat_jur_cod": "2062", "nat_jur_desc": "Sociedade Empresária Limitada", "situacao": "02", "data_inicio": dt.date(2000 + n, 3, 15),
         "matriz": 1, "uf": "SP", "municipio": "7107", "cnae_prin": "4520001", "cnae_sec": "4530703,4520002", "porte": "05",
         "capital_social": 250000.0 * n, "simples": 0, "mei": 0, "n_socios": 2, "socio_60mais": 0, "socio_pj": 0,
         "socios": "SÓCIO FICTÍCIO A; SÓCIO FICTÍCIO B", "n_filiais": n, "telefone": "11 99999-0000", "email": f"contato{n}@ficticia.com.br"}
    e.update(kw)
    return e


class TestPlanilhaProspeccao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import duckdb
        import pandas as pd
        cls.dir = Path(tempfile.mkdtemp())
        linhas = [_empresa(1, razao_social="LIMPEZA FICTÍCIA SERVIÇOS LTDA"),          # recorrência pelo nome -> Aprovadas
                  _empresa(2, socio_60mais=1),                                         # sócio 60+ -> Aprovadas
                  _empresa(3, municipio="8599", porte="03"),                           # porte pequeno -> Avaliar
                  _empresa(4, situacao="08")]                                          # inativa: sai no filtro
        df = pd.DataFrame(linhas, columns=COLS_BASE)
        base = cls.dir / "rfb_base_202607.parquet"
        con = duckdb.connect()
        con.register("df", df)
        con.execute(f"COPY (SELECT * FROM df) TO '{base.as_posix()}' (FORMAT PARQUET)")
        con.close()
        cls.out = cls.dir / "prospeccao.xlsx"
        cls.res = screening.run_screening(str(base), {"only_ativa": True}, str(cls.out))
        from openpyxl import load_workbook
        cls.wb = load_workbook(cls.out)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_abas_e_contagens(self):
        from app import rais                                   # com a base da RAIS no app, entra a aba do setor
        setor = ["Setor (RAIS)"] if rais.disponivel() else []
        self.assertEqual(self.wb.sheetnames, ["Aprovadas", "Avaliar", *setor, "Como ler", "Funil", "SQL"])
        self.assertEqual((self.res["aprovadas"], self.res["avaliar"], self.res["excluidas"]), (2, 1, 1))

    def test_so_as_colunas_que_importam_e_sem_motivo(self):
        ws = self.wb["Aprovadas"]
        titulos = [c.value for c in ws[1]]
        self.assertEqual(titulos, [t for _c, t, _w, _k in screening._COLUNAS])
        for fora in ("motivo", "Motivo", "nat_jur_cod", "situacao", "matriz", "cnae_sec", "mei", "modelo"):
            self.assertNotIn(fora, titulos)
        self.assertIn("Atividade principal", titulos)

    def test_valores_legiveis(self):
        ws = self.wb["Aprovadas"]
        col = {c.value: i for i, c in enumerate(ws[1])}
        linha = [c.value for c in ws[2]]
        self.assertRegex(linha[col["CNPJ"]], r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$")
        self.assertEqual(linha[col["Cidade"]], "São Paulo")
        self.assertTrue(linha[col["Atividade principal"]].startswith("4520-0/01 · Serviços de manutenção"))
        self.assertIsInstance(linha[col["Fundada em"]], dt.datetime)                     # data de verdade, ordena no Excel
        self.assertEqual(ws.cell(2, col["Fundada em"] + 1).number_format, "DD/MM/YYYY")
        self.assertIsInstance(linha[col["Capital social (R$)"]], (int, float))
        self.assertEqual(ws.cell(2, col["Capital social (R$)"] + 1).number_format, "#,##0")
        self.assertIsInstance(linha[col["Anos de empresa"]], int)
        self.assertEqual(linha[col["Porte"]], "Média ou grande")
        self.assertIn(linha[col["Sócio com 60+"]], ("Sim", "Não"))
        valores = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
        self.assertIn("Sim", [v[col["Recorrência provável"]] for v in valores])       # a limpeza, pelo nome
        av = self.wb["Avaliar"]
        self.assertEqual(av.cell(2, col["Porte"] + 1).value, "Pequena (EPP)")
        self.assertEqual(av.cell(2, col["Cidade"] + 1).value, "Caxias do Sul")

    def test_visual(self):
        ws = self.wb["Aprovadas"]
        self.assertEqual(ws.freeze_panes, "D2")                                         # nota, CNPJ e razão social
        self.assertEqual(ws.auto_filter.ref.split(":")[0], "A1")                         # filtro em cada coluna, cabeçalho na linha 1
        larguras = [ws.column_dimensions[chr(65 + i)].width for i in range(len(screening._COLUNAS))]
        self.assertTrue(all(w >= 8 for w in larguras), larguras)
        self.assertGreaterEqual(ws.column_dimensions["C"].width, len("LIMPEZA FICTÍCIA SERVIÇOS LTDA") + 2)
        self.assertEqual(ws.cell(1, 1).fill.fill_type, None)                             # visual único: sem faixa colorida
        self.assertEqual(ws.cell(1, 1).border.bottom.style, "medium")
        self.assertEqual(ws.cell(2, 3).font.name, "Aptos")

    def test_como_ler_explica_as_abas_e_a_fonte(self):
        txt = " ".join(str(c.value or "") for row in self.wb["Como ler"].iter_rows() for c in row)
        for trecho in ("Aprovadas", "Avaliar", "Funil", "nunca inventa", "versão de 07/2026"):
            self.assertIn(trecho, txt)
        self.assertNotIn("Receita Federal", txt)

    def test_aba_vazia_nao_quebra(self):
        out = self.dir / "vazia.xlsx"
        r = screening.run_screening(str(self.dir / "rfb_base_202607.parquet"), {"only_ativa": True, "ufs": ["AC"]}, str(out))
        self.assertEqual(r["passaram"], 0)
        from openpyxl import load_workbook
        wb = load_workbook(out)
        self.assertEqual(wb["Aprovadas"].cell(2, 1).value, "Nenhuma empresa nesta aba.")


if __name__ == "__main__":
    unittest.main()
