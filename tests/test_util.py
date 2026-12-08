"""Helpers de nome de arquivo/empresa (app/util.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.util import sanitize_company, clean_company_name  # noqa: E402


class Sanitize(unittest.TestCase):
    def test_troca_espacos_e_limpa(self):
        self.assertEqual(sanitize_company("Padaria do Zé"), "Padaria_do_Zé")

    def test_remove_caracteres_de_caminho(self):
        out = sanitize_company("A/B: C*?")
        self.assertNotIn("/", out)
        self.assertNotIn(":", out)
        self.assertNotIn("*", out)

    def test_vazio_vira_placeholder(self):
        self.assertEqual(sanitize_company(""), "Empresa")
        self.assertEqual(sanitize_company(None), "Empresa")

    def test_limita_tamanho(self):
        self.assertLessEqual(len(sanitize_company("x" * 200)), 60)


class CleanCompanyName(unittest.TestCase):
    def test_nome_bom_passa(self):
        self.assertEqual(clean_company_name("Acme Ltda", "ProjetoX"), "Acme Ltda")

    def test_placeholder_cai_no_codinome(self):
        self.assertEqual(clean_company_name("informação insuficiente", "ProjetoX"),
                         "ProjetoX")
        self.assertEqual(clean_company_name("não identificado", "ProjetoX"), "ProjetoX")

    def test_nome_gigante_cai_no_codinome(self):
        self.assertEqual(clean_company_name("A" * 80, "ProjetoX"), "ProjetoX")

    def test_sem_nome_nem_projeto_vira_empresa(self):
        self.assertEqual(clean_company_name("", ""), "Empresa")
        self.assertEqual(clean_company_name(None, ""), "Empresa")


if __name__ == "__main__":
    unittest.main()
