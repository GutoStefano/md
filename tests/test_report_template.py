"""Guarda-corpo estático do template do PDF (templates/report.html).

O rodapé "MergeDesk · … · Confidencial" já cobriu texto do corpo: uma faixa
position:fixed fica DENTRO da área de impressão e esconde as últimas linhas de cada
página. A correção definitiva usa as caixas de margem do @page (@bottom-left/right),
que ficam fora da área de texto. Este teste falha se alguém voltar à faixa fixa.
"""
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "report.html"


class FooterCss(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = TEMPLATE.read_text(encoding="utf-8")

    def test_rodape_usa_caixas_de_margem_do_page(self):
        # o rodapé vive na margem do @page: nunca cobre o texto do corpo
        self.assertRegex(self.css, r"@bottom-left\s*\{")
        self.assertRegex(self.css, r"@bottom-right\s*\{")

    def test_sem_faixa_fixa_antiga(self):
        self.assertNotIn(".pagehead", self.css)
        self.assertNotRegex(self.css, r"position:\s*fixed")

    def test_page_reserva_margem_inferior(self):
        m = re.search(r"@page\s*\{\s*size:A4;\s*margin:([^;]*);", self.css)
        self.assertIsNotNone(m)
        margins = re.findall(r"(\d+)mm", m.group(1))
        self.assertEqual(len(margins), 4, "esperava margin de 4 valores no @page")
        self.assertGreaterEqual(int(margins[2]), 22, "margem inferior deve abrigar o rodapé")


class TabelaQuebraEntrePaginas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = TEMPLATE.read_text(encoding="utf-8")

    def test_thead_repete_por_pagina(self):
        self.assertRegex(self.css, r"thead\s*\{[^}]*table-header-group")

    def test_linhas_nao_partem(self):
        self.assertRegex(self.css, r"\btr\s*\{[^}]*page-break-inside\s*:\s*avoid")

    def test_tabela_pode_quebrar(self):
        # a <table> NÃO pode ter page-break-inside:avoid (senão tabela longa estoura)
        m = re.search(r"(?<![\w.-])table\s*\{([^}]*)\}", self.css)
        if m:
            self.assertNotIn("page-break-inside:avoid", m.group(1).replace(" ", ""))


if __name__ == "__main__":
    unittest.main()
