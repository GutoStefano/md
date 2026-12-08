import unittest

from app import ibge


class TestIbge(unittest.TestCase):
    def test_nicho_curado(self):
        c = ibge.resolve_cnae("Lavanderias industriais e hospitalares no Brasil")
        self.assertEqual(c["id"], "96017")
        self.assertEqual(c["via"], "nicho")

    def test_classe_pelo_nome(self):
        c = ibge.resolve_cnae("Transporte Rodoviário de Carga no Brasil")
        self.assertEqual(c["id"], "49302")
        ind = ibge.indicators(c)
        self.assertTrue(ind and ind[0]["rpo"] > 0 and "IBGE" in ind[0]["fonte"])

    def test_sem_correspondencia_nao_inventa(self):
        self.assertIsNone(ibge.resolve_cnae("energia nuclear de marte"))
        block, cnae, ind = ibge.prompt_block("energia nuclear de marte")
        self.assertEqual((block, ind), ("", []))
        self.assertEqual(ibge.appendix_md(cnae, ind), "")

    def test_setor_sem_cobertura_do_ibge(self):
        c = ibge.resolve_cnae("Hospitais de pequeno e médio porte no Brasil")
        self.assertEqual(c["id"], "86101")
        self.assertEqual(ibge.indicators(c), [])

    def test_anexo_preserva_virgulas_dos_nomes(self):
        c = ibge.resolve_cnae("Laticínios regionais no Brasil")
        md = ibge.appendix_md(c, ibge.indicators(c))
        self.assertIn("Anexo: Indicadores oficiais do IBGE", md)
        self.assertIn("| Receita por pessoa ocupada |", md)
        self.assertNotIn("Laticínios.", md.split("|")[8])

    def test_formato_cnae(self):
        self.assertEqual(ibge.fmt_cnae("96017"), "9601-7")
        self.assertEqual(ibge.fmt_cnae("8640202"), "8640-2/02")
        self.assertEqual(ibge.fmt_cnae("864"), "864")
        self.assertEqual([ibge.nivel_cnae(c) for c in ("8640202", "86402", "864", "86")],
                         ["subclasse", "classe", "grupo", "divisão"])

    def test_atividade_detalhada_pelo_nome(self):
        c = ibge.resolve_cnae("Laboratórios clínicos no Brasil")
        self.assertEqual((c["id"], c["nivel"], c["via"]), ("8640202", "subclasse", "nome"))
        self.assertEqual(c["classe"], "86402")

    def test_nicho_em_subclasse_usa_a_classe_do_ibge(self):
        c = ibge.resolve_cnae("Laboratórios de análise de alimentos no Brasil")
        self.assertEqual((c["id"], c["nivel"], c["via"]), ("7120100", "subclasse", "nicho"))
        ind = ibge.indicators(c)
        self.assertTrue(ind)
        self.assertTrue(all(len(r["cnae"]) <= 4 for r in ind))       # o IBGE não publica por subclasse
        block, _, _ = ibge.prompt_block("Laboratórios de análise de alimentos no Brasil")
        self.assertIn("(subclasse): 7120-1/00", block)

    def test_subsetor_e_setor(self):
        g = ibge.resolve_cnae("Atividades de atenção ambulatorial executadas por médicos e odontólogos no Brasil")
        self.assertEqual((g["id"], g["nivel"]), ("86305", "classe"))     # nome igual: vale a classe
        d = ibge.resolve_cnae("Atividades de atenção à saúde humana no Brasil")
        self.assertEqual((d["id"], d["nivel"]), ("86", "divisão"))
        self.assertTrue(all(r["nivel"] == "Divisão" for r in ibge.indicators(d)))
        ind = ibge.indicators(ibge.resolve_cnae("Transporte rodoviário de carga no Brasil"))
        self.assertTrue(ind)

    def test_todos_os_nichos_apontam_para_codigo_que_existe(self):
        import json
        from app import config
        nichos = json.loads((config.ASSETS_DIR / "cnae_classes.json").read_text(encoding="utf-8"))["nichos"]
        sugestoes = json.loads((config.RESOURCE_DIR / "static" / "data" / "setores_nicho.json").read_text(encoding="utf-8"))
        self.assertGreater(len(nichos), 300)
        for nome, cod in nichos.items():
            c = ibge.resolve_cnae(nome)
            self.assertIsNotNone(c, nome)
            self.assertEqual((c["id"], c["via"]), (cod, "nicho"), nome)
        self.assertEqual(list(nichos), sugestoes)          # a lista do campo Setor é a mesma do mapa


if __name__ == "__main__":
    unittest.main()
