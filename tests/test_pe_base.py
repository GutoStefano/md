"""Base de Investidas PE (app/pe_base.py): todos os fundos de uma vez, sem IA. Dados fictícios; sem rede."""
import gzip
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, deck_pdf, pe_base, pe_deals  # noqa: E402


def deal(sponsor, investida, setor="Saúde", desc="Rede fictícia de laboratórios de análises clínicas", fonte="https://fundo.example/p",
         **kw):
    return {"sponsor": sponsor, "investida": investida, "setor": setor, "subsetor": kw.pop("subsetor", "Laboratórios clínicos"),
            "descricao": desc, "status": kw.pop("status", "Ativo no portfólio"), "fonte": fonte, "estimado": not fonte, **kw}


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "out").mkdir()
        self.root = root
        self.p = [mock.patch.object(pe_base, "PE_DIR", root / "pe"),
                  mock.patch.object(config, "OUTPUTS_DIR", root / "out"),
                  mock.patch.object(config, "output_dirs", lambda: [root / "out"]),
                  mock.patch.object(config, "ensure_dirs", lambda: None),
                  mock.patch("app.rfb_download._key", lambda: "")]           # sem licença: nada de rede
        for x in self.p:
            x.start()
        pe_base._esquece()

    def tearDown(self):
        for x in self.p:
            x.stop()
        pe_base._esquece()
        self.tmp.cleanup()

    def servidor(self, base: dict):
        """Simula a base publicada já baixada neste computador."""
        (self.root / "pe").mkdir(exist_ok=True)
        (self.root / "pe" / "base.json.gz").write_bytes(gzip.compress(json.dumps(base).encode("utf-8")))
        pe_base._esquece()


class TestSetores(unittest.TestCase):
    def test_rotulos_livres_viram_os_setores_da_base(self):
        self.assertEqual(pe_base.setor_base("Health"), "Saúde")
        self.assertEqual(pe_base.setor_base("Fintech"), "Serviços financeiros")
        self.assertEqual(pe_base.setor_base("Tech / Software"), "Tecnologia e software")
        self.assertEqual(pe_base.setor_base("Industrials"), "Indústria")
        self.assertEqual(pe_base.setor_base("B2B Services"), "Serviços B2B")
        self.assertEqual(pe_base.setor_base("", "Software de gestão para clínicas"), "Tecnologia e software")
        self.assertEqual(pe_base.setor_base("xyz"), pe_base.OUTROS)

    def test_cnae_aponta_o_setor_dos_precedentes(self):
        self.assertEqual(pe_base.setores_do_cnae("8640-2/02"), ["Saúde"])
        self.assertEqual(pe_base.setores_do_cnae("6201-5/01"), ["Tecnologia e software"])
        self.assertEqual(pe_base.setores_do_cnae(""), [])

    def test_linha_sem_url_vira_estimativa(self):
        d = pe_base.limpa_deal({"sponsor": "Fundo A", "investida": "X", "fonte": "javascript:alert(1)"})
        self.assertTrue(d["estimado"]); self.assertEqual(d["fonte"], "estimativa")
        self.assertIsNone(pe_base.limpa_deal({"sponsor": "", "investida": "X"}))


class TestBusca(_Base):
    def test_sem_base_nem_pesquisa_a_busca_volta_vazia(self):
        st = pe_base.status()
        self.assertFalse(st["ok"]); self.assertEqual(st["n_deals"], 0)
        self.assertEqual(pe_base.search({})["total"], 0)

    def test_todos_os_fundos_de_uma_vez_com_filtros(self):
        self.servidor({"versao": "2026-12-08", "fundos": {}, "teses": [], "deals": [
            deal("KKR", "Lab Fictício 1"), deal("EQT", "Lab Fictício 2", status="Exited"),
            deal("Blackstone", "Software Fictício", setor="Tecnologia e software", desc="Software fictício para clínicas",
                 subsetor="Software vertical"),
            deal("Pacific Lake Partners", "Escola Fictícia", setor="Educação", desc="Escolas fictícias", fonte="")]})
        r = pe_base.search({})
        self.assertEqual((r["total"], len(r["por_fundo"])), (4, 4))
        self.assertEqual(pe_base.search({"setores": ["Saúde"]})["total"], 2)
        self.assertEqual(pe_base.search({"q": "clinicas"})["total"], 3, "sem acento acha 'clínicas' (2 labs e o software)")
        self.assertEqual(pe_base.search({"q": "clinicas software"})["total"], 1, "todas as palavras")
        self.assertEqual(pe_base.search({"status": "exit"})["rows"][0]["investida"], "Lab Fictício 2")
        self.assertEqual(pe_base.search({"tipo": "Search Fund"})["rows"][0]["sponsor"], "Pacific Lake Partners")
        self.assertEqual(pe_base.search({"so_fonte": True})["total"], 3)
        st = pe_base.status()
        self.assertTrue(st["ok"]); self.assertEqual(st["versao"], "2026-12-08")
        self.assertEqual({x["nome"]: x["n"] for x in st["setores"]}["Saúde"], 2)

    def test_pesquisa_com_ia_entra_na_base_deste_computador(self):
        self.servidor({"deals": [deal("KKR", "Lab Fictício 1", fonte=""), deal("KKR", "Lab Fictício 9")]})
        n = pe_base.guardar_local([deal("KKR", "Lab Fictício 1", fonte="https://kkr.example/lab1"),
                                   deal("KKR", "Lab Fictício 9", fonte="")],
                                  [{"sponsor": "KKR", "plataforma": "Lab Fictício 1", "titulo": "Buy-and-build fictício"}])
        self.assertEqual(n, 2)
        rows = {r["investida"]: r for r in pe_base.search({})["rows"]}
        self.assertEqual(rows["Lab Fictício 1"]["fonte"], "https://kkr.example/lab1", "a linha com fonte ganha da estimativa")
        self.assertFalse(rows["Lab Fictício 9"]["estimado"], "a estimativa nova não apaga a linha com fonte da base")
        self.assertEqual(pe_base.status()["n_teses"], 1)
        self.assertEqual(len(pe_base.search({"q": "lab"})["teses"]), 1)

    def test_excel_da_base_e_as_planilhas_antigas_entram_uma_vez(self):
        self.servidor({"deals": [deal("KKR", "Lab Fictício 1"), deal("EQT", "Lab Fictício 2")]})
        out = pe_base.export({"setores": ["Saúde"]})
        self.assertEqual(out["n"], 2)
        self.assertTrue((self.root / "out" / out["output"]).exists())
        # uma planilha de pesquisa antiga (mesmo modelo) é lida de volta pela importação
        pe_deals.write_xlsx([deal("Advent International", "Lab Fictício 3")], {"date": "01/12/2026", "funds_txt": "x",
                                                                                 "sectors_txt": "y", "searches": 0},
                            str(self.root / "out" / "PE_Deals_20261201_100000.xlsx"))
        (self.root / "pe" / "minhas.json").unlink(missing_ok=True)
        pe_base._esquece()
        nomes = {r["investida"] for r in pe_base.search({})["rows"]}
        self.assertIn("Lab Fictício 3", nomes)
        self.assertNotIn("", nomes)
        self.assertTrue(json.loads((self.root / "pe" / "minhas.json").read_text(encoding="utf-8"))["importados"])

    def test_conhecidos_usam_o_rotulo_do_usuario_e_so_linhas_com_fonte(self):
        self.servidor({"deals": [deal("KKR", "Lab Fictício 1"), deal("KKR", "Lab Fictício 2", fonte=""),
                                 deal("KKR", "Software Fictício", setor="Tecnologia e software")]})
        ja = pe_base.conhecidos(["kkr"], ["Health"])
        self.assertEqual([(d["investida"], d["setor"], d["sponsor"]) for d in ja], [("Lab Fictício 1", "Health", "kkr")])


class TestPrecedentes(_Base):
    def setUp(self):
        super().setUp()
        self.servidor({"versao": "2026-12-08", "teses": [], "deals": [
            deal("KKR", "Lab Fictício 1", desc="Rede fictícia de laboratórios de análises clínicas e diagnóstico por imagem"),
            deal("EQT", "Lab Fictício 2", desc="Laboratórios fictícios de análises clínicas no interior"),
            deal("Blackstone", "Hotel Fictício", setor="Consumo e varejo", desc="Rede fictícia de hotéis de praia",
                 subsetor="Hotelaria")]})

    def test_analise_ganha_a_pagina_de_precedentes_com_a_fonte(self):
        from tests.test_deck_pdf import analise
        a = analise()
        a["cnae_principal"] = "8640-2/02"
        a["pim"]["products_services"] = ["Exames de análises clínicas em 12 laboratórios fictícios [CIM, p. 3]"]
        itens = pe_base.aplicar(a)
        self.assertEqual({d["investida"] for d in itens}, {"Lab Fictício 1", "Lab Fictício 2"})
        titulos = [s.get("titulo", "capa") for s in deck_pdf.montar_dados(a)["secoes"]]
        self.assertEqual(titulos[-4:], ["14. Exit Strategies", "15. PE Precedents", "16. Sources", "17. Methodology"])
        sec = next(s for s in deck_pdf.montar_dados(a)["secoes"] if s.get("titulo") == "15. PE Precedents")
        self.assertTrue(sec["linhas"][0]["ok"]); self.assertEqual(sec["linhas"][0]["url"], "https://fundo.example/p")

    def test_setor_sem_caso_parecido_nao_ganha_pagina(self):
        from tests.test_deck_pdf import analise
        a = analise()
        a["cnae_principal"] = "4120-4/00"                       # construção: nenhum caso na base fictícia
        self.assertEqual(pe_base.aplicar(a), [])
        self.assertNotIn("15. PE Precedents", [s.get("titulo") for s in deck_pdf.montar_dados(a)["secoes"]])

    def test_pedido_da_analise_leva_os_casos_parecidos(self):
        cim = self.root / "cim.txt"
        cim.write_text("A empresa fictícia opera laboratórios de análises clínicas. Os laboratórios fazem análises clínicas "
                       "e diagnóstico por imagem. " * 3, encoding="utf-8")
        bloco = pe_base.bloco_para_analise([str(cim)])
        self.assertIn("PRECEDENTES DE PE NO SETOR (base MergeDesk)", bloco)
        self.assertIn("[Base PE]", bloco)
        self.assertIn("Lab Fictício 1", bloco)
        self.assertNotIn("Hotel Fictício", bloco)

    def test_sem_base_o_pedido_da_analise_fica_igual(self):
        (self.root / "pe" / "base.json.gz").unlink()
        pe_base._esquece()
        self.assertEqual(pe_base.bloco_para_analise([__file__]), "")


class TestPesquisaComIA(_Base):
    def test_ia_recebe_os_deals_conhecidos_e_a_planilha_junta_os_dois(self):
        self.servidor({"deals": [deal("KKR", "Lab Fictício 1")]})
        prompts = []

        def fake_run(wd, prompt, fname, prog, **kw):
            prompts.append(prompt)
            return "{}", "", 3

        class P:
            def stage(self, *a, **k):
                pass

        with mock.patch.object(pe_deals.config, "UPLOADS_DIR", self.root / "up"), \
             mock.patch.object(pe_deals.ai, "engine_run", side_effect=fake_run), \
             mock.patch.object(pe_deals, "write_xlsx", lambda rows, meta, path, teses=None: Path(path).write_text("x")), \
             mock.patch.object(pe_deals, "parse_deals", side_effect=lambda t, l, b, s: [deal("KKR", "Lab Fictício 7")]):
            out = pe_deals.run_pe_deals(["KKR"], ["Health"], P())
        self.assertIn("DEALS JÁ CONHECIDOS", prompts[0])
        self.assertIn("Lab Fictício 1", prompts[0])
        self.assertEqual({r["investida"] for r in out["rows"]}, {"Lab Fictício 1", "Lab Fictício 7"})

    def test_sem_base_o_pedido_fica_como_antes(self):
        p = pe_deals._prompt(["KKR"], ["Health"], "08/12/2026")
        self.assertNotIn("DEALS JÁ CONHECIDOS", p)
        self.assertNotIn("{base_txt}", p)

    def test_copia_sem_token_nao_faz_nada(self):
        with mock.patch("threading.Thread") as th:
            pe_base.contribuir([deal("KKR", "X")], [], "")
            th.assert_not_called()


class TestDownload(_Base):
    def test_base_do_servidor_e_baixada_e_guardada(self):
        gz = gzip.compress(json.dumps({"versao": "2026-12-08", "deals": [deal("KKR", "Lab Fictício 1")]}).encode("utf-8"))

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return gz

        with mock.patch("app.rfb_download._key", lambda: "SFA-TEST-TEST-TEST-TEST"), \
             mock.patch("app.rfb_download._get", lambda path, timeout=30: R()) as _g:
            st = pe_base.status()
        self.assertTrue(st["ok"]); self.assertTrue(st["servidor"])
        self.assertTrue((self.root / "pe" / "base.json.gz").exists())


if __name__ == "__main__":
    unittest.main()
