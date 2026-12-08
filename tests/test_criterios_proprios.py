"""Critérios próprios da tese (dez/2026): pergunta de sim ou não respondida pela IA (ex.: "É defensável?"), com a régua do
fundo e a certeza, e a biblioteca de critérios prontos (CAC, LTV/CAC, NRR, fundador fica na transição...)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, prompts, scoring, tese  # noqa: E402


def _t(*lim):
    return tese.clean({"custom_limits": list(lim)})


class TestPerguntaDeSimOuNao(unittest.TestCase):
    def test_rotulos_naturais_para_pergunta(self):
        t = _t({"id": "cl_a", "nome": "É defensável?", "tipo": "simnao", "valor": True},
               {"id": "cl_b", "nome": "A operação depende do dono?", "tipo": "simnao", "valor": False},
               {"id": "cl_c", "nome": "Auditoria externa", "tipo": "simnao", "valor": True})
        a, b, c = t["custom_limits"]
        self.assertEqual([tese.rotulo_proprio(x) for x in (a, b, c)],
                         ["É defensável?", "A operação depende do dono? Não", "Auditoria externa: sim"])
        self.assertEqual([tese.flag_label(x["id"], t) for x in (a, b, c)],
                         ["É defensável? Não", "A operação depende do dono? Sim", "Auditoria externa: não"])

    def test_prompt_e_schema_da_pergunta(self):
        t = _t({"id": "cl_a", "nome": "É defensável?", "tipo": "simnao", "valor": True,
                "como": "tem patente, marca forte ou contratos longos", "periodo": "ltm"},
               {"id": "cl_b", "nome": "CAC", "tipo": "moeda", "op": "max", "valor": 500, "unidade": "R$"})
        p = tese.prompt_proprios(t)
        linha = next(x for x in p.splitlines() if "cl_a" in x)
        self.assertIn('pergunta "É defensável?"; passa com sim', linha)
        self.assertIn("O que conta como SIM para este fundo: tem patente", linha)
        self.assertIn("certeza", linha)
        self.assertNotIn("Período", linha)                              # pergunta não tem período
        self.assertEqual(t["custom_limits"][0]["periodo"], "")
        self.assertIn("Período", next(x for x in p.splitlines() if "cl_b" in x))
        sch = tese.schema_proprios(t)
        self.assertEqual(sch["cl_a"]["required"], ["valor", "justification", "certeza"])
        self.assertEqual(sch["cl_a"]["properties"]["certeza"]["enum"], ["alta", "media", "baixa"])
        self.assertEqual(sch["cl_b"]["required"], ["valor", "justification"])
        with tese.usando(t):                                              # entra no prompt e no schema da análise
            self.assertIn("É defensável?", prompts.get_system_prompt())
            self.assertIn("cl_a", prompts.build_schema()["properties"]["scorecard"]["properties"])

    def test_resposta_da_ia_vira_y_n_ou_interrogacao_com_certeza(self):
        t = _t({"id": "cl_a", "nome": "É defensável?", "tipo": "simnao", "valor": True},
               {"id": "cl_b", "nome": "Depende do dono?", "tipo": "simnao", "valor": False})
        for cid, valor, esperado in (("cl_a", True, "Y"), ("cl_a", False, "N"), ("cl_a", None, "?"),
                                     ("cl_b", False, "Y"), ("cl_b", True, "N")):
            a = {"pass_flags": {}, "scorecard": {cid: {"valor": valor, "certeza": "media",
                                                        "justification": "Contratos de 5 anos [CIM, p. 8]"}}}
            scoring.apply_verdict_rule(a, t)
            self.assertEqual(a["scorecard"][cid]["answer"], esperado, (cid, valor))
            self.assertEqual(a["scorecard"][cid]["certeza"], "media")

    def test_nome_maior_e_explicacao_maior(self):
        nome = "O fundador continua na operação depois da venda da empresa?"
        self.assertLessEqual(len(nome), tese.MAX_NOME_PROPRIO)
        c = _t({"nome": nome, "tipo": "simnao", "valor": True, "como": "x" * 400})["custom_limits"][0]
        self.assertEqual((c["nome"], len(c["como"])), (nome, tese.MAX_COMO_PROPRIO))


class TestCriteriosProntos(unittest.TestCase):
    def test_todos_os_prontos_sao_validos(self):
        prontos = tese.criterios_prontos()
        nomes = [it["nome"] for g in prontos for it in g["itens"]]
        self.assertGreaterEqual(len(nomes), 25)
        self.assertEqual(len(nomes), len({n.casefold() for n in nomes}))     # sem nome repetido
        self.assertIn("Perguntas de sim ou não", [g["grupo"] for g in prontos])
        for g in prontos:
            for it in g["itens"]:
                c = dict(it)
                if c["valor"] is None:                                       # o usuário digita o valor
                    c["valor"] = 1
                lim = tese.clean({"custom_limits": [c]})["custom_limits"][0]
                self.assertEqual((lim["nome"], lim["tipo"]), (it["nome"], it["tipo"]), it)
                self.assertEqual(lim["como"], it["como"])                     # cabe inteiro, nada cortado
                self.assertTrue(it["como"])
                if it["tipo"] != "simnao":
                    self.assertIn(it["op"], ("min", "max"))
                    self.assertEqual(lim["unidade"], it["unidade"])

    def test_cabem_dez_prontos_numa_tese(self):
        itens = [dict(it, valor=1 if it["valor"] is None else it["valor"]) for g in tese.criterios_prontos() for it in g["itens"]][:10]
        self.assertEqual(len(tese.clean({"custom_limits": itens})["custom_limits"]), 10)

    def test_rota_entrega_os_prontos(self):
        from fastapi.testclient import TestClient
        from app import main
        old = config.CONFIG_PATH
        config.CONFIG_PATH = Path(tempfile.mkdtemp(prefix="sfa_prontos_")) / "config.json"
        try:
            d = TestClient(main.app).get("/api/tese").json()
        finally:
            config.CONFIG_PATH = old
        self.assertEqual(d["max_proprios"], 10)
        self.assertEqual(d["proprios"]["prontos"], tese.criterios_prontos())
        self.assertEqual(d["proprios"]["tipos"]["simnao"], "Pergunta de sim ou não")


if __name__ == "__main__":
    unittest.main()
