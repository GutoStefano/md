import unittest

from app import peers, txbase

BASE = {
    "cotacao": "2026-10-27",
    "fatos": [
        {"d": "2025-11-28", "empresa": "ARMAC", "setor": "Serviços Transporte e Logística",
         "assunto": "Contrato de Compra e Venda para a aquisição de 100% das ações da Braslift", "url": "https://cvm/1"},
        {"d": "2024-02-01", "empresa": "YDUQS", "setor": "Educação", "assunto": "Aquisição de faculdade", "url": "https://cvm/2"},
        {"d": "2023-05-05", "empresa": "OUTRA", "setor": "Alimentos", "assunto": "Aquisição de locadora de máquinas", "url": "https://cvm/3"},
    ],
    "listadas": [
        {"nome": "ARMAC", "setor": "Serviços Transporte e Logística", "tickers": ["ARML3"], "ano": "2025",
         "receita": 1.9e9, "ebitda": 6.6e8, "mcap": 1.2e9, "ev": 3.0e9, "ev_ebitda": 4.6, "ev_receita": 1.6},
        {"nome": "LOCALIZA", "setor": "Serviços Transporte e Logística", "tickers": ["RENT3", "RENT4"], "ano": "2025",
         "receita": 4.2e10, "ebitda": 1.4e10, "mcap": 3.4e10, "ev": 6.7e10, "ev_ebitda": 4.8, "ev_receita": 1.6},
        {"nome": "VAMOS", "setor": "Serviços Transporte e Logística", "tickers": ["VAMO3"], "ano": "2025",
         "receita": 5e9, "ebitda": 3e9, "mcap": 4e9, "ev": 1.5e10, "ev_ebitda": None, "ev_receita": 3.0},
        {"nome": "YDUQS", "setor": "Educação", "tickers": ["YDUQ3"], "ano": "2025",
         "receita": 6e9, "ebitda": 2e9, "mcap": 5e9, "ev": 9e9, "ev_ebitda": 4.5, "ev_receita": 1.5},
    ],
    "damodaran": {"data": "2026-01-05", "setores": [
        {"name": "Transportation", "ev_ebitda_em": 9.9, "ev_ebitda_gl": 11.2, "ev_receita_em": 1.2, "ev_receita_gl": 1.3}]},
}


class TxBase(unittest.TestCase):
    def test_select_por_setor_e_palavra(self):
        s = txbase.select(BASE, "7739-0/99", "Aluguel de máquinas e equipamentos (locadora)")
        urls = [f["url"] for f in s["fatos"]]
        self.assertEqual(urls[0], "https://cvm/1")             # setor da CVM bate
        self.assertIn("https://cvm/3", urls)                     # palavra "locadora" no assunto
        self.assertNotIn("https://cvm/2", urls)
        self.assertEqual({x["nome"] for x in s["listadas"]}, {"ARMAC", "LOCALIZA", "VAMOS"})

    def test_sem_setor_usa_todas_as_listadas(self):
        s = txbase.select(BASE, "", "xyz")
        self.assertEqual(len(s["listadas"]), 4)

    def test_resolve_numeros_so_da_base(self):
        s = txbase.select(BASE, "7739-0/99", "aluguel")
        m = txbase.resolve(s, ["arml3", "RENT4", "VAMO3", "NAOEXISTE3"], "transportation")
        self.assertEqual([r["nome"] for r in m["rows"]], ["ARMAC", "LOCALIZA", "VAMOS"])
        self.assertEqual(m["ev_ebitda"]["n"], 2)                 # VAMOS sem EV/EBITDA fica fora da mediana
        self.assertAlmostEqual(m["ev_ebitda"]["median"], 4.7)
        self.assertEqual(m["damodaran"]["name"], "Transportation")

    def test_prompt_e_relatorio(self):
        s = txbase.select(BASE, "7739-0/99", "aluguel")
        blk = txbase.prompt_block(s)
        self.assertIn("[F1] 2025-11-28", blk)
        self.assertIn("ARML3", blk)
        self.assertIn("Transportation", blk)
        p = peers._tx_prompt("00.000.000/0001-00", "X", "01/01/2026", blk)
        self.assertIn("listed_peers", p)
        m = txbase.resolve(s, ["ARML3", "RENT3"], "Transportation")
        summ = peers._summarize([], None, 1e7)
        md = peers._build_md({"cnpj": "x"}, [], summ, "d", None, 1e7, "baixa", "", m)
        self.assertIn("Múltiplos de mercado", md)
        self.assertIn("4,7x", md)
        self.assertIn("Damodaran", md)

    def test_regioes(self):
        self.assertEqual(peers._region("Brasil"), "Brasil")
        self.assertEqual(peers._region("Estados Unidos"), "Américas")
        self.assertEqual(peers._region("México"), "Américas")
        self.assertEqual(peers._region("Reino Unido"), "Europa")
        self.assertEqual(peers._region("Japão"), "Outros")
        tx = [peers._enrich({"target_name": "A", "country": "Brasil", "ev_ebitda": 6}),
              peers._enrich({"target_name": "B", "country": "Brasil", "ev_ebitda": 8}),
              peers._enrich({"target_name": "C", "country": "Estados Unidos", "ev_ebitda": 11}),
              peers._enrich({"target_name": "D", "country": "Alemanha", "ev_ebitda": 9.5})]
        s = peers._summarize(tx, None, 1e7)
        self.assertEqual(s["by_region"]["Brasil"]["ev_ebitda"]["median"], 7.0)
        self.assertEqual(s["by_region"]["Américas"]["implied_ev_ebitda"], 110000000)
        md = peers._build_md({"cnpj": "x"}, tx, s, "d", None, 1e7, "média", "")
        self.assertIn("### Brasil · 2 transações", md)
        self.assertIn("### Europa · 1 transação", md)
        self.assertIn("Comparação por região", md)

    def test_assessores(self):
        tx = [peers._enrich({"target_name": "A", "advisor_sell": "BR Partners", "advisor_buy": "Itaú BBA"}),
              peers._enrich({"target_name": "B", "advisor_sell": "BR Partners; Lazard"}), peers._enrich({"target_name": "C"})]
        a = peers._advisors(tx)
        self.assertEqual(a[0]["name"], "BR Partners")
        self.assertEqual(a[0]["n"], 2)
        self.assertEqual({x["name"] for x in a}, {"BR Partners", "Itaú BBA", "Lazard"})


if __name__ == "__main__":
    unittest.main()
