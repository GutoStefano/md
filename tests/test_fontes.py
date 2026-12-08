"""Fontes da análise: todo item diz de onde veio e só link devolvido pela busca conta como confirmado. Sem IA."""
import types
import unittest

from app import fontes, prompts


def ns(**kw):
    return types.SimpleNamespace(**kw)


def base():
    return {
        "business_description": "Empresa de serviços. [CIM, p. 2]",
        "financial_metrics": {"gross_margin": "41% em 2025 [Planilha, aba DRE]", "net_debt": "não informado no CIM",
                              "leverage": "2x"},
        "slide2": {"key_considerations": ["Margem alta [CIM]"], "questions": ["Qual o churn?"]},
        "slide3": {"bullets": ["Vale seguir [Análise]"]},
        "fontes_web": [{"id": "F1", "nome": "IBGE", "titulo": "PAS", "url": "https://www.ibge.gov.br/pas/", "ano": "2023"},
                       {"id": "F2", "nome": "Blog", "titulo": "Sem prova", "url": "https://inventado.com/x"}],
        "pim": {"risks": ["Mercado cresce 9% [F1]", "Mercado cresce 9% [F9]", "Risco solto", "Tamanho [Fonte externa]"],
                "market": {"market_size": ["R$ 10 bi [F1] [F2]"]},
                "competition": {"dynamics": ["Disputa regional [Análise]"], "positioning": [],
                                "profiles": [{"name": "Redes", "points": ["25% do mercado"]}]}},
        "_meta": {"web_resultados": [{"url": "https://ibge.gov.br/pas"}]},
    }


class TestItem(unittest.TestCase):
    ids = {"F1"}

    def test_fonte_de_documento_e_da_web(self):
        for t in ("Margem 18% [CIM, p. 6]", "Receita [Planilha, aba DRE]", "Mercado [F1]", "Tese [Análise]", "Dado [planilha]"):
            self.assertEqual(fontes.conferir_item(t, self.ids), (t, "ok"))

    def test_sem_fonte_fica_visivel(self):
        self.assertEqual(fontes.conferir_item("Risco solto", self.ids), ("Risco solto [Fonte não indicada]", "sem_fonte"))

    def test_id_inexistente_nao_vale(self):
        self.assertEqual(fontes.conferir_item("Mercado [F9]", self.ids), ("Mercado [Fonte não indicada]", "sem_fonte"))

    def test_generica_nao_vale(self):
        self.assertEqual(fontes.conferir_item("Mercado [Fonte externa]", self.ids), ("Mercado [Fonte não indicada]", "sem_fonte"))

    def test_generica_sai_quando_ha_outra_fonte(self):
        self.assertEqual(fontes.conferir_item("Mercado [Fonte externa] [F1]", self.ids), ("Mercado [F1]", "ok"))

    def test_item_que_declara_falta_de_dado(self):
        self.assertEqual(fontes.conferir_item("não informado no CIM", self.ids)[1], "sem_dado")
        self.assertEqual(fontes.conferir_item("INFORMAÇÃO INSUFICIENTE: falta churn", self.ids)[1], "sem_dado")

    def test_colchete_que_nao_e_fonte_continua_no_texto(self):
        self.assertEqual(fontes.conferir_item("Ver nota [1] [CIM]", self.ids), ("Ver nota [1] [CIM]", "ok"))

    def test_nao_duplica_ao_conferir_de_novo(self):
        t, _ = fontes.conferir_item("Solto", self.ids)
        self.assertEqual(fontes.conferir_item(t, self.ids)[0].count("Fonte não indicada"), 1)


class TestBusca(unittest.TestCase):
    def test_coleta_da_resposta_da_ia(self):
        msg = ns(content=[
            ns(type="text", text="oi"),
            ns(type="web_search_tool_result", content=[
                ns(type="web_search_result", url="https://a.com/x", title="A  título", page_age="2024"),
                ns(type="web_search_result", url="https://www.a.com/x/", title="repetido")]),
            ns(type="web_search_tool_result", content=ns(type="web_search_tool_result_error", error_code="max_uses")),
        ])
        r = fontes.coletar_busca([msg, ns(content=None)])
        self.assertEqual(r, [{"url": "https://a.com/x", "titulo": "A título", "data": "2024"}])

    def test_chave_ignora_detalhes_do_link(self):
        self.assertEqual(fontes.chave_url("https://www.IBGE.gov.br/pas/?a=1#x"), fontes.chave_url("http://ibge.gov.br/pas"))
        self.assertEqual(fontes.chave_url("não é link"), "")

    def test_link_fora_da_busca_nao_e_confirmado(self):
        w = fontes.limpar_web([{"id": "f1", "nome": "A", "url": "https://a.com/x"}, {"id": "F2", "nome": "B", "url": "https://b.com"},
                               {"id": "F3", "nome": "C", "url": "javascript:alert(1)"}, {"id": "F1", "nome": "Repetido"}, "lixo"],
                              [{"url": "https://www.a.com/x/"}])
        self.assertEqual([f["id"] for f in w], ["F1", "F2", "F3"])
        self.assertEqual([f["confirmada"] for f in w], [True, False, False])
        self.assertEqual(w[2]["url"], "")

    def test_sem_busca_registrada_nada_e_confirmado(self):
        w = fontes.limpar_web([{"id": "F1", "nome": "A", "url": "https://a.com/x"}], [{"url": "https://a.com/x"}], capturou=False)
        self.assertFalse(w[0]["confirmada"])


class TestAplicar(unittest.TestCase):
    def test_resumo_e_texto_final(self):
        a = base()
        r = fontes.aplicar(a)
        self.assertEqual(a["pim"]["risks"][0], "Mercado cresce 9% [F1]")
        self.assertEqual(a["pim"]["risks"][1], "Mercado cresce 9% [Fonte não indicada]")
        self.assertEqual(a["pim"]["competition"]["profiles"][0]["points"][0], "25% do mercado [Fonte não indicada]")
        self.assertEqual(a["financial_metrics"]["leverage"], "2x [Fonte não indicada]")
        self.assertEqual(a["slide2"]["questions"], ["Qual o churn?"], "pergunta não leva fonte")
        self.assertEqual(r["sem_fonte"], 5)
        self.assertEqual(r["sem_dado"], 1)
        self.assertEqual((r["web"], r["web_confirmadas"], r["web_citadas"]), (2, 1, 2))
        self.assertEqual(a["_meta"]["fontes"], r)

    def test_analise_sem_campo_de_fontes_nao_quebra(self):
        r = fontes.aplicar({"pim": "lixo", "slide2": None})
        self.assertEqual(r["itens"], 0)

    def test_aviso_so_quando_ha_o_que_conferir(self):
        self.assertEqual(fontes.resumo_curto({"sem_fonte": 0, "web": 2, "web_confirmadas": 2, "busca_registrada": True}), "")
        self.assertEqual(fontes.resumo_curto({"sem_fonte": 1, "web": 3, "web_confirmadas": 1, "busca_registrada": True}),
                         "1 item sem fonte · 2 links não confirmados")
        self.assertEqual(fontes.resumo_curto({"sem_fonte": 0, "web": 3, "web_confirmadas": 0, "busca_registrada": False}), "")


class TestPedidoDaIA(unittest.TestCase):
    def test_esquema_exige_fontes_web(self):
        s = prompts.build_schema()
        self.assertIn("fontes_web", s["required"])
        self.assertEqual(s["properties"]["fontes_web"]["items"]["required"], ["id", "nome", "titulo", "url"])

    def test_itens_pedem_fonte_menos_as_perguntas(self):
        s = prompts.build_schema()["properties"]
        self.assertIn("colchetes", s["pim"]["properties"]["risks"]["description"])
        self.assertIn("colchetes", s["pim"]["properties"]["market"]["properties"]["market_size"]["description"])
        self.assertIn("colchetes", s["financial_metrics"]["properties"]["gross_margin"]["description"])
        self.assertIn("colchetes", s["business_description"]["description"])
        self.assertNotIn("colchetes", s["slide2"]["properties"]["questions"]["description"])

    def test_prompt_nao_pede_mais_fonte_generica(self):
        p = prompts.get_system_prompt()
        self.assertIn("FONTES (OBRIGATÓRIO)", p)
        self.assertIn("[CIM, p. 12]", p)
        self.assertNotIn("PowerPoint", p)
        self.assertIn('PROIBIDO: "[Fonte externa]"', p)

    def test_prompt_do_conector_nao_fala_em_pptx(self):
        self.assertNotIn(".pptx", prompts.get_mcp_prompt())


if __name__ == "__main__":
    unittest.main()
