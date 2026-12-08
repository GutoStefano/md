"""Busca de peers por setor em palavras: a IA lista as empresas (aqui, uma lista escrita no teste) e app/busca_peers.py
acha cada uma numa base fictícia pequena, sem confundir com homônimos. Sem IA e sem rede."""
import datetime as dt
import shutil
import tempfile
import unittest
from pathlib import Path

from app import busca_peers as bp
from app import nicho_ia, screening

COLS = ["cnpj", "razao_social", "nome_fantasia", "nat_jur_cod", "nat_jur_desc", "situacao", "data_inicio", "matriz", "uf", "municipio",
        "cnae_prin", "cnae_sec", "porte", "capital_social", "simples", "mei", "n_socios", "socio_60mais", "socio_pj", "socios",
        "n_filiais", "telefone", "email"]
CORE = ["6201501", "6202300", "6204000", "6209100"]


def _e(raiz, razao, fantasia=None, **kw):
    e = {"cnpj": f"{raiz}000100", "razao_social": razao, "nome_fantasia": fantasia, "nat_jur_cod": "2062",
         "nat_jur_desc": "Sociedade Empresária Limitada", "situacao": "02", "data_inicio": dt.date(2010, 1, 1), "matriz": 1,
         "uf": "SP", "municipio": "7107", "cnae_prin": "6201501", "cnae_sec": "6202300", "porte": "05", "capital_social": 500000.0,
         "simples": 0, "mei": 0, "n_socios": 2, "socio_60mais": 0, "socio_pj": 0, "socios": "SÓCIO A; SÓCIO B", "n_filiais": 0,
         "telefone": "11 3333-0000", "email": None}
    e.update(kw)
    return e


LINHAS = [
    _e("10000001", "MBLABS SERVICOS DE TECNOLOGIA LTDA", "MBLABS", cnae_prin="6311900", capital_social=1010000.0,
       email="mblabs@mblabs.com.br", data_inicio=dt.date(2013, 9, 13)),
    _e("10000002", "MAURICIO FICTICIO SOLUCOES EM TECNOLOGIA LTDA", "MB LABS", simples=1, porte="01", capital_social=1000.0,
       email="mauricio@gmail.com", data_inicio=dt.date(2025, 8, 28)),                       # homônimo pequeno
    _e("10000003", "STEFANINI CONSULTORIA E ASSESSORIA EM INFORMATICA S.A.", nat_jur_cod="2054", capital_social=10_000_000.0,
       email="tributos@stefanini.com", data_inicio=dt.date(1987, 10, 9)),
    _e("10000004", "STEFANINI CYBER SEGURANCA S.A.", nat_jur_cod="2054", capital_social=20_000_000.0,
       email="tributos@stefanini.com", data_inicio=dt.date(2016, 4, 29)),                    # mesmo grupo, mais nova
    _e("10000005", "UDS SISTEMAS LTDA", "MWORK", uf="PR", cnae_prin="6202300"),            # homônimo em outra UF
    _e("10000006", "ATELIWARE PARTICIPACOES LTDA", cnae_prin="6462000", email="adm@ateliware.com"),   # holding do grupo
    _e("10000007", "ATELIWARE SOFTWARE LTDA", uf="PR"),
    _e("10000008", "FCAMARA CONSULTORIA LTDA", situacao="08"),                               # baixada: não é peer
    _e("10000009", "JUNG SQUADS DE TECNOLOGIA LTDA", "JUNGSOFT", cnae_prin="6209100"),       # termo do ramo no nome
    _e("10000010", "SQUADRA PARTICIPACOES LTDA", cnae_prin="6462000"),                       # SQUADRA não é SQUAD
    _e("10000011", "SQUAD SAUDE SOFTWARE LTDA", cnae_prin="6201501"),                        # outra atividade (excluir)
    _e("10000012", "SQUAD TECH COMERCIO LTDA", cnae_prin="4751201"),                         # CNAE principal fora do ramo
    _e("10000013", "CODIGO FICTICIO TECNOLOGIA LTDA", "CODIGOX", porte="03"),                # citada, porte pequeno
    _e("10000014", "PAGAMAX INSTITUICAO DE PAGAMENTO LTDA", cnae_prin="8291100", capital_social=1e9),   # CNAE de outro ramo
    _e("10000015", "TELEPAGO SOLUCOES LTDA", "TELEPAGO", cnae_prin="6202300"),              # 1ª palavra rara
    *[_e(f"1000002{i}", f"BILHETE {c} LTDA", cnae_prin="6202300") for i, c in enumerate("ABCD")],   # 1ª palavra comum
    _e("10000030", "ZAGO TECNOLOGIA S.A.", nat_jur_cod="2054", cnae_prin="4619200", cnae_sec="", capital_social=2e8),  # talvez
]


class TestBuscaPeers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import duckdb
        import pandas as pd
        cls.dir = Path(tempfile.mkdtemp())
        cls.base = cls.dir / "rfb_base_202607.parquet"
        con = duckdb.connect()
        con.register("df", pd.DataFrame(LINHAS, columns=COLS))
        con.execute(f"COPY (SELECT * FROM df) TO '{cls.base.as_posix()}' (FORMAT PARQUET)")
        con.close()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_funcoes_basicas(self):
        self.assertEqual(bp.norm("F. Câmara & Cia"), "F CAMARA CIA")
        self.assertEqual(bp.dominio("https://www.FCamara.com.br/sobre"), "fcamara.com.br")
        self.assertEqual(bp.dominio("gmail.com"), "")                   # e-mail pessoal não identifica empresa
        self.assertEqual(bp.dominio("linkedin.com/company/x"), "")
        self.assertEqual(bp.cnpj_basico("11.222.333/0001-81"), "11222333")
        self.assertEqual(bp.cnpj_basico("11.222.333/0001-82"), "")       # dígito verificador errado
        self.assertEqual(bp.cnpj_basico("11222333"), "11222333")
        import re
        rx = bp.nome_regex("MB Labs")
        for nome in ("MBLABS SERVICOS", "MB LABS", "X MB-LABS"):
            self.assertTrue(re.search(rx, nome), nome)
        self.assertFalse(re.search(bp.nome_regex("UDS"), "FUNDS LTDA"))   # marca curta: palavra inteira
        t = bp.termo_regex("squad")
        self.assertTrue(re.search(t, "JUNG SQUADS DE TECNOLOGIA"))
        self.assertFalse(re.search(t, "SQUADRA PARTICIPACOES"))
        self.assertEqual(bp.termo_regex("tecnologia"), "")                # genérico demais
        self.assertEqual(bp.compat_cnae("6201501", "", CORE), 3)
        self.assertEqual(bp.compat_cnae("6311900", "", CORE), 2)          # mesma seção (Informação e Comunicação)
        self.assertEqual(bp.compat_cnae("6462000", "", CORE), 1)          # holding
        self.assertEqual(bp.compat_cnae("4751201", "4751202,6201501", CORE), 1)   # só um secundário do ramo
        self.assertEqual(bp.compat_cnae("8630503", "", CORE), 0)

    def test_cnpj_inventado_nao_vale(self):
        emp = bp.preparar([{"nome": "Empresa Real", "cnpj": "11.222.333/0001-81"}])[0]
        row = {"cnpj": "11222333000181", "razao_social": "OUTRA COISA LTDA", "cnae_prin": "6201501"}
        self.assertEqual(bp.pontua(emp, row, CORE)[0], 0)
        row["razao_social"] = "EMPRESA REAL TECNOLOGIA LTDA"
        self.assertEqual(bp.pontua(emp, row, CORE), (100, "cnpj"))

    def test_acha_cada_empresa_sem_confundir(self):
        empresas = bp.preparar([
            {"nome": "MB Labs", "site": "mblabs.com.br", "uf": "SP"},
            {"nome": "Stefanini", "site": "stefanini.com", "uf": "SP"},
            {"nome": "UDS Tecnologia", "site": "uds.com.br", "uf": "GO"},
            {"nome": "Ateliware", "site": "ateliware.com", "uf": "PR"},
            {"nome": "FCamara", "site": "fcamara.com.br", "uf": "SP"},
            {"nome": "Codigo X", "razao_social": "Codigo Ficticio Tecnologia Ltda", "exemplo": True},
            {"nome": "MB Labs"},                                            # repetida: some
        ])
        r = bp.localizar(self.base, empresas, CORE, termos=["squad", "tecnologia"], excluir=["saude"])
        por_marca = {a["marca"]: a for a in r["achadas"]}
        self.assertEqual(por_marca["MB Labs"]["basico"], "10000001")       # o site vence o homônimo pequeno
        self.assertEqual(por_marca["Stefanini"]["basico"], "10000003")     # mesmo grupo: a mais antiga
        self.assertEqual(por_marca["Ateliware"]["basico"], "10000007")     # a operacional antes da holding
        self.assertEqual(por_marca["Codigo X"]["via"], "nome")
        self.assertTrue(por_marca["Codigo X"]["exemplo"])
        fora = {f["nome"] for f in r["fora"]}
        self.assertEqual(fora, {"UDS Tecnologia", "FCamara"})              # homônimo em outra UF e empresa baixada ficam fora
        self.assertEqual([p["basico"] for p in r["por_termo"]], ["10000009"])   # só JUNG SQUADS: sem SQUADRA, saúde e comércio

    def test_cnae_de_outro_ramo_primeira_palavra_e_talvez(self):
        empresas = bp.preparar([{"nome": "Pagamax", "uf": "SP"}, {"nome": "Telepago Telemetria"},
                                {"nome": "Bilhete Vending"}, {"nome": "Zago", "uf": "SP"}])
        r = bp.localizar(self.base, empresas, CORE)
        achou = {a["marca"]: a["basico"] for a in r["achadas"]}
        self.assertEqual(achou.get("Pagamax"), "10000014")          # nome raro e empresa grande: o CNAE diferente não barra
        self.assertEqual(achou.get("Telepago Telemetria"), "10000015")   # a IA juntou uma descrição ao nome
        fora = {f["nome"]: f for f in r["fora"]}
        self.assertNotIn("talvez", fora["Bilhete Vending"])          # BILHETE é comum (4 empresas): não sugere nada
        self.assertEqual(fora["Zago"]["talvez"]["basico"], "10000030")   # nome curto e CNAE de outro ramo: o usuário decide

    def test_prospeccao_mostra_todas_as_achadas(self):
        out = self.dir / "peers.xlsx"
        filtros = {"only_ativa": True, "only_matriz": True,
                   "peers": {"cnpjs": ["10000013", "10000001", "10000009"],
                             "origem": {"10000013": "exemplo", "10000001": "ia", "10000009": "nome"},
                             "marca": {"10000013": "Codigo X", "10000001": "MB Labs"},
                             "regra": {"min": 200000, "tipico": 300000, "max": 450000, "margem_ebitda_min": 10,
                                       "margem_ebitda_max": 20, "fontes": ["https://exemplo.com.br/estudo"]},
                             "cnaes": ["6204000"],
                             "fora": [{"nome": "Empresa Sem Cadastro", "site": "semcadastro.com.br", "uf": "SP"},
                                      {"nome": "Zago", "talvez": {"razao_social": "ZAGO TECNOLOGIA S.A.", "cnpj": "10000030000100"}}]}}
        r = screening.run_screening(str(self.base), filtros, str(out))
        self.assertTrue(r["peers"])
        self.assertEqual(r["regra"]["base"], "pesquisa")                    # base fictícia sem balanços: vale a pesquisa
        self.assertEqual(r["regra"]["margem"], "10% a 20%")
        self.assertTrue(all(x["eb_txt"] for x in r["pipeline_rows"] if x["rx_txt"]))   # EBITDA pela margem
        from openpyxl import load_workbook
        titulos = [c.value for c in load_workbook(out).worksheets[0][1]]
        self.assertIn("Como entrou na lista", titulos)
        self.assertIn("EBITDA provável: de (R$)", titulos)
        wf = load_workbook(out)["Citadas fora da base"]                   # as não achadas ficam no Excel para pesquisar depois
        self.assertEqual([c.value for c in wf[2]][:3], ["Empresa Sem Cadastro", "SP", "semcadastro.com.br"])
        self.assertEqual(wf.cell(3, 5).value, "10.000.030/0001-00")
        self.assertIn("google.com/search?q=Zago+CNPJ", wf.cell(3, 6).hyperlink.target)
        rows = r["pipeline_rows"]
        self.assertEqual([x["cnpj"][:8] for x in rows], ["10000013", "10000001", "10000009"])   # exemplo, IA, nome
        self.assertEqual([x["origem"] for x in rows], ["exemplo", "ia", "nome"])
        self.assertEqual(rows[1]["marca"], "MB Labs")
        self.assertTrue(out.exists())


class TestPedidoIA(unittest.TestCase):
    def test_parse_valida_e_marca_o_exemplo(self):
        txt = ('{"resumo":"Squads de TI","fora":"software próprio","termos_nome":["squad","Squad","bodyshop","ti"],'
               '"cnaes":["6204-0/00","9999999"],"excluir":["saude"],'
               '"empresas":[{"nome":"FCamara","site":"fcamara.com.br"},{"nome":""},{"nome":"Opah IT"}]}')
        r = nicho_ia.parse(txt, setor="squad as a service", exemplo="fcamara")
        self.assertEqual([c["codigo"] for c in r["cnaes"]], ["6204000"])     # CNAE inexistente sai
        self.assertEqual(r["nao_e"], "software próprio")                     # não colide com "fora" (lista das não achadas)
        self.assertIsNone(r["receita"])                                        # a IA não mandou a régua: fica sem
        r4 = nicho_ia.parse('{"empresas":[{"nome":"X"}],"receita":{"min":250000,"max":400000,"margem_ebitda_min":12}}')
        self.assertEqual((r4["receita"]["min"], r4["receita"]["max"]), (250000, 400000))
        self.assertEqual(r["termos"], ["squad", "bodyshop"])                 # repetido e curto saem
        self.assertEqual([e["nome"] for e in r["empresas"]], ["FCamara", "Opah IT"])
        self.assertTrue(r["empresas"][0]["exemplo"])                         # o exemplo do usuário é reconhecido
        r2 = nicho_ia.parse(txt, setor="x", exemplo="Jaya Tech")
        self.assertEqual(r2["empresas"][0], {"nome": "Jaya Tech", "exemplo": True})   # exemplo que a IA esqueceu entra
        r3 = nicho_ia.parse(txt, setor="x", exemplo="11.222.333/0001-81")
        self.assertFalse(any(e.get("exemplo") for e in r3["empresas"]))      # CNPJ é tratado pela base, não aqui

    def test_prompt_pede_site_uf_e_nao_inventar(self):
        p = nicho_ia._prompt("squad as a service", "FCamara")
        self.assertIn('"exemplo": true', p)
        self.assertIn("FCamara", p)
        for trecho in ("site", "uf", "SÓ se tiver certeza", "Não invente"):
            self.assertIn(trecho, p)


if __name__ == "__main__":
    unittest.main()


class TestRotaDaProspeccao(unittest.TestCase):
    """A rota que a tela chama: devolve a régua do setor (antes ficava de fora) e segue a tese escolhida."""
    @classmethod
    def setUpClass(cls):
        TestBuscaPeers.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        import tempfile as _tf
        from unittest import mock
        from app import config, tese
        self.cfg_dir = Path(_tf.mkdtemp(prefix="sfa_prosp_"))
        self.pt = [mock.patch.object(config, "CONFIG_PATH", self.cfg_dir / "config.json"),
                   mock.patch.object(config, "OUTPUTS_DIR", self.cfg_dir / "saidas"),
                   mock.patch.object(config, "screening_base_path", lambda: self.base)]
        for p in self.pt:
            p.start()
        self.tese = tese

    def tearDown(self):
        for p in self.pt:
            p.stop()
        shutil.rmtree(self.cfg_dir, ignore_errors=True)

    def _rodar(self, filtros):
        from fastapi.testclient import TestClient
        from app import main
        r = TestClient(main.app).post("/api/screening/run", json={"filters": filtros})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_regra_do_setor_chega_na_tela(self):
        d = self._rodar({"only_ativa": True, "only_matriz": True,
                         "peers": {"cnpjs": ["10000001"], "origem": {"10000001": "ia"}, "cnaes": ["6204000"],
                                   "regra": {"min": 200000, "tipico": 300000, "max": 450000, "margem_ebitda_min": 10,
                                             "margem_ebitda_max": 20}}})
        self.assertTrue(d["peers"])
        self.assertEqual(d["regra"]["margem"], "10% a 20%")                    # o bloco "Faturamento estimado" aparece

    def test_busca_segue_a_tese_escolhida(self):
        t = self.tese
        ind = t.nova("Tese de Indústria")
        t.save({**t.get(ind), "revenue_min_mm": 10, "revenue_max_mm": 100, "ufs": ["SP", "PR"]}, ind)
        self.assertEqual(t.filtros_prospeccao(t.get(ind)), {"ufs": ["PR", "SP"], "rec_min_mm": 10, "rec_max_mm": 100})
        d = self._rodar({"only_ativa": True, "tese_id": ind})
        self.assertEqual(d["tese"]["perfil"], "Tese de Indústria")            # nota e faixa vêm da tese escolhida
        self.assertIn("10 a 100", d["tese"]["faixa"])
        self.assertEqual(t.current()["revenue_min_mm"], 0)                     # a tese em uso não mudou
        d2 = self._rodar({"only_ativa": True})
        self.assertNotEqual(d2["tese"]["perfil"], "Tese de Indústria")

    def test_filtros_salvos_na_tese(self):
        t = self.tese
        saas = t.nova("Tese de SaaS")
        f = t.salvar_prospeccao(saas, {"cnae_in": ["6201501", " "], "ufs": ["sp", "XX"], "min_idade": "5",
                                       "socio_sucessao": 1, "nao_existe": True, "peers": {"cnpjs": ["1"]}})
        self.assertEqual(f, {"cnae_in": ["6201501"], "ufs": ["SP"], "min_idade": 5, "socio_sucessao": True})
        self.assertEqual(t.filtros_prospeccao(t.get(saas)), f)                 # salvos valem no lugar do foco do fundo
        self.assertTrue(t.is_default(t.get("t_principal")))
