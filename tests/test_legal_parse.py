"""Raio-X Jurídico (app/legal.py) — parse puro do JSON do motor.

Cobre: escada do veredito (alta→crítico), matriz sempre completa (13 categorias),
o bug do _match_cat (cliente NÃO pode cair em funcionário), normalização de
severidade e a regra "achado sem fonte não é fato".
"""
import os
import sys
import json
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.legal import parse_legal, _match_cat, _norm_sev, CATEGORIES  # noqa: E402


def _payload(findings):
    return json.dumps({"target": {"razao_social": "Alvo S.A."},
                       "findings": findings, "confidence": "media"},
                      ensure_ascii=False)


class Veredito(unittest.TestCase):
    def test_alta_vira_critico(self):
        d = parse_legal(_payload([{"categoria": "Fiscal", "severidade": "alta",
                                   "fonte_url": "http://x"}]), "", "00")
        self.assertEqual(d["veredito"], "critico")
        self.assertEqual(d["counts"]["alta"], 1)

    def test_media_vira_atencao(self):
        d = parse_legal(_payload([{"categoria": "Cível", "severidade": "media",
                                   "fonte_url": "http://x"}]), "", "00")
        self.assertEqual(d["veredito"], "atencao")

    def test_so_baixa_vira_leve(self):
        d = parse_legal(_payload([{"categoria": "Cível", "severidade": "baixa"}]),
                        "", "00")
        self.assertEqual(d["veredito"], "leve")

    def test_nada_encontrado_vira_limpo(self):
        d = parse_legal(_payload([]), "", "00")
        self.assertEqual(d["veredito"], "limpo")
        self.assertEqual(d["counts"]["total"], 0)

    def test_pior_severidade_domina(self):
        d = parse_legal(_payload([
            {"categoria": "Cível", "severidade": "baixa"},
            {"categoria": "Fiscal", "severidade": "alta", "fonte_url": "http://x"},
        ]), "", "00")
        self.assertEqual(d["veredito"], "critico")


class Matriz(unittest.TestCase):
    def test_sempre_lista_todas_as_categorias(self):
        d = parse_legal(_payload([]), "", "00")
        self.assertEqual(len(d["matrix"]), len(CATEGORIES))
        cats = {m["categoria"] for m in d["matrix"]}
        self.assertEqual(cats, set(CATEGORIES))

    def test_categoria_sem_achado_fica_nenhuma(self):
        d = parse_legal(_payload([]), "", "00")
        for m in d["matrix"]:
            self.assertEqual(m["severidade"], "nenhuma")
            self.assertEqual(m["n_achados"], 0)


class MatchCat(unittest.TestCase):
    def test_cliente_nao_cai_em_funcionario(self):
        # o bug do memory: prefixo comum "Reclamaç" fazia cliente cair em funcionários
        self.assertIn("clientes", _match_cat("Reclamações de clientes").lower())
        self.assertIn("funcion", _match_cat("Reclamações de funcionários").lower())

    def test_variacoes_toleradas(self):
        self.assertIn("Fiscal", _match_cat("dívida ativa PGFN"))
        self.assertIn("Trabalhista", _match_cat("passivo trabalhista TRT"))

    def test_desconhecida_cai_no_fallback(self):
        self.assertEqual(_match_cat("categoria inexistente xyz"), CATEGORIES[-1])


class Severidade(unittest.TestCase):
    def test_sinonimos(self):
        self.assertEqual(_norm_sev("HIGH"), "alta")
        self.assertEqual(_norm_sev("Média"), "media")
        self.assertEqual(_norm_sev("none"), "nenhuma")
        self.assertEqual(_norm_sev(""), "nenhuma")

    def test_desconhecida_vira_baixa(self):
        self.assertEqual(_norm_sev("qualquer coisa"), "baixa")


class Robustez(unittest.TestCase):
    def test_json_no_last_result_quando_sem_arquivo(self):
        d = parse_legal(None, _payload([{"categoria": "Fiscal",
                                         "severidade": "alta", "fonte_url": "http://x"}]),
                        "11.222.333/0001-44")
        self.assertEqual(d["veredito"], "critico")

    def test_entrada_lixo_nao_quebra(self):
        d = parse_legal("isso não é json", "nem isso", "00")
        self.assertEqual(d["veredito"], "limpo")
        self.assertEqual(len(d["matrix"]), len(CATEGORIES))


if __name__ == "__main__":
    unittest.main()
