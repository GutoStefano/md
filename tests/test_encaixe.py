"""Prospecção, etapa "separar o que presta": arquivo complementar de sócios (scripts/rfb_socios_extra.py), nota de encaixe
(screening.nota_linha), filtros de sucessão e controle, e vendas ao governo pelo PNCP (app/pncp.py, sem rede).
Tudo com dados fictícios."""
import datetime as dt
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import config, pncp, screening

RAIZ = Path(__file__).resolve().parent.parent
HOJE = dt.date(2026, 11, 21)


def _script():
    spec = importlib.util.spec_from_file_location("rfb_socios_extra", RAIZ / "scripts" / "rfb_socios_extra.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


COLS = ["cnpj", "razao_social", "nome_fantasia", "nat_jur_cod", "situacao", "data_inicio", "matriz", "uf", "municipio", "cnae_prin",
        "cnae_sec", "porte", "capital_social", "simples", "mei", "n_socios", "socio_60mais", "socio_pj", "socios", "n_filiais",
        "telefone", "email"]


def _emp(raiz, cnae="8640202", inicio=dt.date(1995, 3, 1), **kw):
    e = {"cnpj": f"{raiz}000100", "razao_social": f"SERVICOS {raiz} LTDA", "nome_fantasia": "", "nat_jur_cod": "2062", "situacao": "02",
         "data_inicio": inicio, "matriz": 1, "uf": "SP", "municipio": "7107", "cnae_prin": cnae, "cnae_sec": "", "porte": "05",
         "capital_social": 600000.0, "simples": 0, "mei": 0, "n_socios": 2, "socio_60mais": 0, "socio_pj": 0, "socios": "", "n_filiais": 1,
         "telefone": "", "email": ""}
    e.update(kw)
    return e


# sócios no layout da Receita (sem cabeçalho, ';'): raiz; tipo (1 PJ, 2 PF); nome; documento; qualificação; entrada; país;
# representante; nome do representante; qualificação do representante; faixa etária (7 = 61 a 70 anos)
SOCIOS = [
    # 10000001: fundador 60+ que é administrador, desde a abertura; família Bragança (sobrenome raro)
    ("10000001", "2", "JOAO PEREIRA BRAGANCA", "***111111**", "49", "19950310", "", "", "", "", "7"),
    ("10000001", "2", "MARIA BRAGANCA", "***222222**", "22", "20100101", "", "", "", "", "5"),
    # 10000002: dois "Silva" sem outro sobrenome em comum: não é família; sócio 60+ que entrou depois (não é fundador)
    ("10000002", "2", "ANA SILVA", "***333333**", "22", "20000101", "", "", "", "", "7"),
    ("10000002", "2", "PEDRO SILVA", "***444444**", "22", "20000101", "", "", "", "", "4"),
    # 10000003: sócio único
    ("10000003", "2", "CARLOS ALBERTO RAMOS FILHO", "***555555**", "49", "20180101", "", "", "", "", "5"),
    # 10000004: holding cujo sócio é um FIP (fundo por holding); 10000005: o FIP é sócio direto
    ("10000004", "1", "HOLDING ALFA PARTICIPACOES LTDA", "20000001000100", "22", "20190101", "", "", "", "", "0"),
    ("20000001", "1", "FUNDO GAMA", "30000001000100", "22", "20190101", "", "", "", "", "0"),
    ("10000005", "1", "BETA FUNDO DE INVESTIMENTO EM PARTICIPACOES MULTIESTRATEGIA", "30000002000100", "22", "20200101", "", "", "", "", "0"),
    # 10000006 e 10000007: o mesmo sócio-empresa em duas empresas da mesma classe = grupo do setor
    ("10000006", "1", "GRUPO DELTA SAUDE S.A.", "40000001000100", "22", "20150101", "", "", "", "", "0"),
    ("10000007", "1", "GRUPO DELTA SAUDE S.A.", "40000001000100", "22", "20160101", "", "", "", "", "0"),
]


class TestEncaixe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import duckdb
        import pandas as pd
        cls.dir = Path(tempfile.mkdtemp())
        linhas = [_emp("10000001", capital_social=2500000.0, n_filiais=4), _emp("10000002"), _emp("10000003", inicio=dt.date(2018, 1, 1)),
                  _emp("10000004", socio_pj=1), _emp("10000005", socio_pj=1), _emp("10000006", socio_pj=1), _emp("10000007", socio_pj=1),
                  _emp("10000008", simples=1, porte="03", capital_social=10000.0, inicio=dt.date(2022, 1, 1))]
        cls.base = cls.dir / "rfb_base_202607.parquet"
        con = duckdb.connect()
        con.register("df", pd.DataFrame(linhas, columns=COLS))
        con.execute(f"COPY (SELECT * FROM df) TO '{cls.base.as_posix()}' (FORMAT PARQUET)")
        con.close()
        csv = cls.dir / "csv"
        csv.mkdir()
        (csv / "Socios0_K3241.K03200Y0.D60711.SOCIOCSV").write_text(
            "\n".join(";".join(f'"{c}"' for c in r) for r in SOCIOS) + "\n", encoding="cp1252")
        cls.mod = _script()
        cvm = [("30000001", "FIP GAMA (CVM)", "fundo")]
        with mock.patch.object(cls.mod, "fundos_cvm", return_value=cvm):
            cls.info = cls.mod.montar(cls.base, csv, cls.dir / "rfb_socios_202607.parquet", dt.date(2026, 7, 31))
        con = duckdb.connect()
        cls.sx = {r[0]: dict(zip([d[0] for d in con.description], r)) for r in
                  con.execute(f"SELECT * FROM read_parquet('{(cls.dir / 'rfb_socios_202607.parquet').as_posix()}')").fetchall()}
        con.close()
        cls.dados_antes = config.DATA_DIR
        config.DATA_DIR = cls.dir / "dados"

    @classmethod
    def tearDownClass(cls):
        config.DATA_DIR = cls.dados_antes
        shutil.rmtree(cls.dir, ignore_errors=True)

    # ---------------------------------------------------------------- arquivo de sócios
    def test_sucessao(self):
        a = self.sx["10000001"]
        self.assertEqual((a["sx_60_anos"], a["sx_fundador60"], a["sx_adm60"], a["sx_familia"]), (31, 1, 1, 2))
        b = self.sx["10000002"]
        self.assertEqual((b["sx_60_anos"], b["sx_fundador60"], b["sx_familia"]), (26, 0, 0))     # "Silva" sozinho não é família
        self.assertEqual(self.sx["10000003"]["sx_unico"], 1)
        self.assertEqual(self.sx["10000001"]["sx_unico"], 0)

    def test_fundo_e_grupo(self):
        self.assertEqual((self.sx["10000004"]["sx_fundo"], self.sx["10000004"]["sx_fundo_nivel"]), ("FIP GAMA (CVM)", 2))
        self.assertEqual(self.sx["10000005"]["sx_fundo_nivel"], 1)                          # pelo nome, direto
        self.assertIsNone(self.sx["10000006"]["sx_fundo"])
        self.assertEqual((self.sx["10000006"]["sx_grupo_n"], self.sx["10000006"]["sx_grupo_nome"]), (2, "GRUPO DELTA SAUDE S.A."))
        self.assertEqual(self.sx["10000004"]["sx_pj"], "20000001")
        self.assertNotIn("JOAO", json.dumps(self.sx, default=str))                          # nenhum nome de pessoa sai

    # ---------------------------------------------------------------- nota
    def test_nota_linha(self):
        r = {**_emp("1"), **{k: v for k, v in self.sx["10000001"].items()}, "capital_social": 2500000.0, "n_filiais": 4}
        n, motivos, suc, ctrl = screening.nota_linha(r, {"perfil": "search_fund"}, HOJE)
        self.assertIn("fundador com 60+ ainda sócio, há 31 anos", motivos)
        self.assertIn("+15 fora do Simples", motivos)
        self.assertIn("Fundador 60+ há 31 anos", suc)
        self.assertEqual(ctrl, "")
        self.assertTrue(70 <= n <= 100)
        # private equity pesa mais o tamanho e menos a sucessão
        n_pe = screening.nota_linha(r, {"perfil": "private_equity"}, HOJE)[0]
        self.assertNotEqual(n, n_pe)
        # setor excluído pela tese tira 30
        n_ex = screening.nota_linha(r, {"perfil": "search_fund", "sectors_excluded": "laboratorios clinicos"}, HOJE)
        self.assertIn("-30 setor que a tese exclui", n_ex[1])
        # fundo entre os sócios derruba a nota
        f = {**_emp("4", socio_pj=1), **self.sx["10000004"]}
        n_f, mot_f, _s, ctrl_f = screening.nota_linha(f, {}, HOJE)
        self.assertIn("-40 já tem fundo entre os sócios (por holding): FIP Gama (cvm)", mot_f)
        self.assertEqual(screening._nome_empresa("CEDIM PARTICIPACOES SA"), "Cedim Participacoes S.A.")
        self.assertTrue(ctrl_f.startswith("Fundo (por holding)"))
        # sem o arquivo de sócios: fundo pelo nome do sócio
        g = _emp("9", socio_pj=1, socios="BETA FUNDO DE INVESTIMENTO EM PARTICIPACOES")
        self.assertEqual(screening.nota_linha(g, {}, HOJE)[3], "Fundo (pelo nome do sócio)")
        # sem fundo, o pandas traz NaN nas colunas de texto: não pode virar "Fundo: Nan"
        nan = {**_emp("7", socio_pj=1), "sx_unico": 0, "sx_fundo": float("nan"), "sx_grupo_n": float("nan"),
               "sx_grupo_nome": float("nan"), "sx_pj_nomes": float("nan")}
        n_nan, mot_nan, _s, ctrl_nan = screening.nota_linha(nan, {}, HOJE)
        self.assertNotIn("fundo", mot_nan)
        self.assertEqual(ctrl_nan, "Sócio é empresa")
        pequena = _emp("8", simples=1, porte="03", capital_social=10000.0, inicio=dt.date(2022, 1, 1))
        self.assertLess(screening.nota_linha(pequena, {}, HOJE)[0], 10)

    def test_camadas_novas(self):
        sem_sx = dict((n, c) for n, _l, c in screening._active_layers({"fundador_60": True, "sem_fundo": True, "familiar": True}, {"cnpj"}))
        self.assertNotIn("fundador_60", sem_sx)                                             # sem o arquivo, o filtro não entra
        self.assertIn("regexp_matches", sem_sx["sem_fundo"])                                # e o de fundo usa o nome
        com = dict((n, c) for n, _l, c in screening._active_layers({"fundador_60": True, "sem_fundo": True}, {"cnpj", "sx_unico"}))
        self.assertEqual(com["sem_fundo"], "sx_fundo IS NULL")

    def test_prospeccao_com_socios(self):
        out = self.dir / "p.xlsx"
        r = screening.run_screening(str(self.base), {"only_matriz": True}, str(out))
        self.assertTrue(r["socios_extra"])
        notas = [x["nota"] for x in r["pipeline_rows"]]
        self.assertEqual(notas, sorted(notas, reverse=True))                                 # da maior para a menor
        primeira = r["pipeline_rows"][0]
        self.assertEqual(primeira["cnpj"], "10000001000100")
        self.assertTrue(primeira["motivos"] and primeira["sucessao"])
        r2 = screening.run_screening(str(self.base), {"only_matriz": True, "sem_fundo": True, "sem_grupo": True}, str(out))
        self.assertEqual(r2["total"] - r2["excluidas"], 4)                                    # saem 2 com fundo e 2 do grupo
        r3 = screening.run_screening(str(self.base), {"only_matriz": True, "fundador_60": True}, str(out))
        self.assertEqual(r3["total"] - r3["excluidas"], 2)
        from openpyxl import load_workbook
        ws = load_workbook(out)["Aprovadas"]
        titulos = [c.value for c in ws[1]]
        self.assertEqual(titulos[0], "Nota de encaixe (estimativa)")
        self.assertIn("Por que essa nota", titulos)
        self.assertIn("Vendas ao governo em 12 meses (R$, PNCP)", titulos)

    # ---------------------------------------------------------------- PNCP
    def test_pncp_soma_e_cache(self):
        itens = [{"valorTotalHomologado": 1000.5, "idCompra": "A", "orgaoEntidadeCnpj": "1", "unidadeOrgaoUfSigla": "SP", "dataResultadoPncp": "2026-05-01T00:00:00"},
                 {"valorTotalHomologado": "2000", "idCompra": "B", "orgaoEntidadeCnpj": "2", "unidadeOrgaoUfSigla": "RJ", "dataResultadoPncp": "2026-09-01T00:00:00"},
                 {"valorTotalHomologado": 9999, "idCompra": "C", "dataCancelamentoPncp": "2026-09-02"}]
        r = pncp.resumo_itens(itens)
        self.assertEqual((r["valor"], r["itens"], r["compras"], r["orgaos"], r["ufs"], r["ultimo"]), (3000.5, 2, 2, 2, ["RJ", "SP"], "2026-09-01"))
        paginas = {1: {"resultado": itens[:2], "totalPaginas": 2}, 2: {"resultado": [itens[0]], "totalPaginas": 2}}
        with mock.patch.object(pncp, "_pagina", side_effect=lambda c, i, f, p: paginas[p]) as m:
            v = pncp.vendas("10.000.001/0001-00", hoje=HOJE)
        self.assertEqual(m.call_count, 2)
        self.assertEqual((v["valor"], v["itens"]), (4001.0, 3))
        self.assertEqual(pncp.vendas("123")["erro"], "CNPJ inválido")
        pncp._cache_gravar({"10000001000100": v, "10000002000100": {**v, "em": "2020-01-01T00:00:00"}})
        self.assertEqual(list(pncp.do_cache(["10000001000100", "10000002000100"])), ["10000001000100"])   # o velho expira


if __name__ == "__main__":
    unittest.main()
