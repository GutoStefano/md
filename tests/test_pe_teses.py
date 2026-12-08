"""Investidas PE: as teses contadas pela IA (fases, números, alavancas, situação, riscos e como seria no Brasil).
Usa uma resposta fictícia do motor: nenhum teste chama a IA."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import pe_deals  # noqa: E402

RESPOSTA = {
    "deals": [{"sponsor": "Fundo Fictício Partners", "investida": "Plataforma Fictícia Inc.", "setor": "Tecnologia",
               "papel": "plataforma", "status": "Ativo no portfólio", "fonte": "https://exemplo.test/portfolio", "estimado": False}],
    "teses": [{
        "sponsor": "Fundo Fictício Partners LLC", "setor": "Tecnologia", "plataforma": "Plataforma Fictícia Inc.",
        "titulo": "Buy-and-build em software de autoatendimento", "resumo": "Comprou a líder do nicho e consolidou.",
        "perfil_gestora": "Especialista em software.", "tese": "Receita recorrente num mercado fragmentado.",
        "fases": [{"periodo": "2020", "titulo": "Comprar a plataforma",
                   "itens": [{"texto": "Investimento majoritário em dezembro de 2020.", "fonte": "https://exemplo.test/release"},
                             {"texto": "Fundador seguiu como CEO.", "fonte": "estimativa"},
                             {"texto": "", "fonte": "https://exemplo.test/vazio"}]},
                  {"periodo": "2021", "titulo": "Sem itens", "itens": []}],
        "numeros": [{"rotulo": "Prêmio sobre a cotação", "valor": "34%", "fonte": "https://exemplo.test/8k"},
                    {"rotulo": "EV", "valor": "US$ 850 mi", "fonte": "não sei"},
                    {"rotulo": "sem valor", "valor": ""}],
        "alavancas": ["M&A de concorrentes", ""],
        "situacao": {"texto": "Ativo no portfólio.", "fonte": "https://exemplo.test/portfolio"},
        "riscos": ["Integração das aquisições"],
        "brasil": ["Mercado de micro markets ainda pequeno e fragmentado"],
    }, {"sponsor": "Outro", "titulo": ""}],
}


class Teses(unittest.TestCase):
    def setUp(self):
        self.teses = pe_deals.parse_teses(json.dumps(RESPOSTA), "", ["Fundo Fictício Partners"])

    def test_limpa_e_marca_estimativas(self):
        self.assertEqual(len(self.teses), 1)                               # tese sem plataforma nem título sai
        t = self.teses[0]
        self.assertEqual((t["sponsor"], t["plataforma"]), ("Fundo Fictício Partners", "Plataforma Fictícia Inc."))
        self.assertEqual(len(t["fases"]), 1)                                # fase sem itens sai
        itens = t["fases"][0]["itens"]
        self.assertEqual([(x["fonte"], x["estimado"]) for x in itens],
                         [("https://exemplo.test/release", False), ("", True)])   # item vazio sai; "estimativa" vira estimado
        self.assertEqual([(n["rotulo"], n["estimado"]) for n in t["numeros"]], [("Prêmio sobre a cotação", False), ("EV", True)])
        self.assertEqual((t["alavancas"], t["situacao"]["estimado"]), (["M&A de concorrentes"], False))

    def test_relatorio_tem_a_historia_e_as_fontes(self):
        md = pe_deals.teses_markdown(self.teses, {"date": "13/11/2026", "funds_txt": "Fundo Fictício Partners", "sectors_txt": "Tecnologia"})
        for trecho in ("## Fundo Fictício Partners · Plataforma Fictícia Inc.", "### Comprar a plataforma (2020)",
                       "Investimento majoritário em dezembro de 2020. ([fonte](https://exemplo.test/release))",
                       "Fundador seguiu como CEO. *(estimativa)*", "| Prêmio sobre a cotação | 34% | [fonte](https://exemplo.test/8k) |",
                       "| EV | US$ 850 mi | estimativa |", "### Como seria no Brasil (análise)"):
            self.assertIn(trecho, md)

    def test_excel_ganha_a_aba_teses(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "PE_Deals_teste.xlsx"
            rows = pe_deals.parse_deals(json.dumps(RESPOSTA), "", ["Fundo Fictício Partners"], ["Tecnologia"])
            pe_deals.write_xlsx(rows, {"date": "13/11/2026", "funds_txt": "x", "sectors_txt": "y", "searches": 3}, str(out), self.teses)
            wb = load_workbook(out)
            self.assertEqual(wb.sheetnames[:2], ["Deals", "Teses"])
            ws = wb["Teses"]
            self.assertEqual(ws.cell(1, 5).value, "Texto")                                 # cabeçalho na linha 1
            textos = [ws.cell(r, 5).value for r in range(2, ws.max_row + 1)]
            self.assertIn("Investimento majoritário em dezembro de 2020.", textos)
            self.assertIn("Mercado de micro markets ainda pequeno e fragmentado", textos)

    def test_prompt_pede_as_teses_e_proibe_inventar(self):
        p = pe_deals._prompt(["Fundo Fictício Partners"], ["Tecnologia"], "13/11/2026")
        for trecho in ("PARTE 2 · TESES", "Como seria no Brasil", "NÃO responda de memória", '"teses"', "FORA DO BRASIL"):
            self.assertIn(trecho, p)


if __name__ == "__main__":
    unittest.main()
