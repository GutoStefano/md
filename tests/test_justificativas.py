"""Página "Por que cada marcação" (sem coluna de certeza, fonte em toda justificativa), dados do MergeDesk (RAIS e IBGE)
e metodologia. Sem IA."""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from app import deck_pdf, evidencias, fontes, prompts
from app.template_map import CRITERIA
from tests.test_deck_pdf import analise


def com_scorecard(**respostas):
    """Análise de exemplo com as respostas dadas (critério -> (resposta, certeza, justificativa, falta))."""
    a = analise(itens=2)
    for k, _l, _c in CRITERIA:
        op, cert, just, falta = respostas.get(k, ("Y", "media", "Texto de exemplo com número. [CIM, p. 4]", ""))
        a["scorecard"][k] = {"answer": op, "certeza": cert, "justification": just, **({"falta": falta} if falta else {})}
    return a


def linha(secao, nome):
    return next(l for l in secao["linhas"] if l["rot"].startswith(nome))


class DadosDoSetor(unittest.TestCase):
    def test_fragmentacao_pela_rais_no_estado_e_no_brasil(self):
        f = evidencias.fragmentacao("8122-2/00", "SP")
        self.assertIn("RAIS", f["texto"])
        self.assertIn("8122-2/00 em SP", f["texto"])
        self.assertGreater(f["estabelecimentos"], 100)
        self.assertEqual(f["sinal"], "pulverizado")
        br = evidencias.fragmentacao("8122200", "")
        self.assertIn("no Brasil", br["texto"])
        self.assertGreater(br["estabelecimentos"], f["estabelecimentos"])
        self.assertIsNone(evidencias.fragmentacao("abc", "SP"))

    def test_crises_pelo_ibge_industria_por_divisao_e_servicos_pelo_pib(self):
        ind = evidencias.ciclos("1091-1/01")                       # divisão 10: produtos alimentícios (PIM)
        self.assertIn("alimentícios", ind["setor"])
        self.assertIn("PIM", ind["fonte"])
        serv = evidencias.ciclos("8122-2/00")
        self.assertEqual(serv["setor"], "Outras atividades de serviços")
        self.assertIn("PIB", serv["texto"])
        self.assertEqual(evidencias.ciclos("4930-2/02")["sinal"], "cíclico")   # transporte: caiu mais que o PIB nas duas
        self.assertEqual(evidencias.ciclos("4120-4/00")["sinal"], "misto")     # construção: pior em 2015-16, melhor em 2020
        self.assertIsNone(evidencias.ciclos(""))

    def test_aplicar_guarda_na_analise_e_sem_cnae_nao_faz_nada(self):
        a = {"cnae_principal": "8122-2/00", "hq_uf": "SP"}
        ev = evidencias.aplicar(a)
        self.assertEqual(set(ev), {"fragmented_market", "acyclical"})
        self.assertIn("evidencias", a["_meta"])
        self.assertEqual(evidencias.aplicar({}), {})

    def test_confere_avisa_quando_o_dado_contraria_a_resposta(self):
        self.assertIn("pulverizado", evidencias.confere("fragmented_market", "N", {"sinal": "pulverizado"}))
        self.assertEqual(evidencias.confere("fragmented_market", "Y", {"sinal": "pulverizado"}), "")
        self.assertIn("Confira", evidencias.confere("acyclical", "Y", {"sinal": "cíclico"}))
        self.assertEqual(evidencias.confere("acyclical", "?", {"sinal": "cíclico"}), "")


class PaginaDeJustificativas(unittest.TestCase):
    def secao(self, a):
        fontes.aplicar(a)
        d = deck_pdf.montar_dados(a)
        return next(s for s in d["secoes"] if s.get("titulo") == "I. Scorecard Rationale"), d

    def test_vem_logo_depois_do_scorecard_com_os_20_criterios(self):
        s, d = self.secao(com_scorecard())
        self.assertEqual([x.get("titulo") for x in d["secoes"][:2]], ["I. Company Scorecard", "I. Scorecard Rationale"])
        self.assertEqual(len(s["linhas"]), 20)
        self.assertTrue(s["linhas"][0]["prim"])
        self.assertEqual([l["grupo"] for l in s["linhas"] if l["grupo"]], ["Industry Criteria", "Financial Criteria", "Business Criteria"])

    def test_interrogacao_diz_o_que_falta_sem_coluna_de_certeza(self):
        a = com_scorecard(competitive_advantage=("?", "baixa", "O CIM não compara preço com concorrentes.",
                                                 "Preço médio contra os 3 principais concorrentes: pedir ao vendedor."))
        s, _ = self.secao(a)
        l = linha(s, "Competitive Advantage")
        self.assertEqual(l["op"], "?")
        self.assertNotIn("cert", l)                                  # 06/12/2026: a coluna Confidence saiu do relatório
        self.assertTrue(any(x["t"] == "falta" and "pedir ao vendedor" in x["txt"] for x in l["extras"]))
        self.assertTrue(l["txt"].endswith("[Fonte não indicada]"))   # a IA não disse de onde veio: a lacuna aparece

    def test_toda_justificativa_termina_com_a_fonte(self):
        a = com_scorecard(industry_growth=("N", "media", "O mercado cresce 4% ao ano, abaixo de 10%. [F2]", ""),
                          fragmented_market=("Y", "alta", "Os 5 maiores somam 18% do mercado. [CIM, p. 6] [Análise]", ""),
                          decentralized=("N", "media", "Toda a produção sai de um único site.", ""),
                          acyclical=("Y", "media", "Uma fonte externa estima queda pequena em 2020. [Fonte externa]", ""))
        a["fontes_web"] = [{"id": "F2", "nome": "Associação X", "url": "https://exemplo.org/x"}]
        d = deck_pdf.montar_dados(a)                                 # análise antiga: sem passar pelo fontes.aplicar
        s = next(x for x in d["secoes"] if x.get("titulo") == "I. Scorecard Rationale")
        self.assertTrue(linha(s, "Industry Growth")["txt"].endswith("[F2]"))
        self.assertTrue(linha(s, "Fragmented Market")["txt"].endswith("[CIM, p. 6] [Análise]"))
        self.assertTrue(linha(s, "Decentralized")["txt"].endswith("[Fonte não indicada]"))
        acic = linha(s, "Acyclical")["txt"]
        self.assertNotIn("[Fonte externa]", acic)                    # termo genérico não vale como fonte
        self.assertTrue(acic.endswith("[Fonte não indicada]"))
        for l in s["linhas"]:
            self.assertRegex(l["txt"], r"\]$|^Não informado no material\.$")
        self.assertEqual(deck_pdf.montar_dados(a)["secoes"][1], s)   # gerar de novo não repete a marca

    def test_fonte_conferida_tambem_nos_criterios_padrao(self):
        a = com_scorecard(decentralized=("N", "media", "Toda a produção sai de um único site.", ""))
        r = fontes.aplicar(a)
        self.assertEqual(r["sem_fonte"], 1)
        self.assertGreaterEqual(r["itens"], 20)
        self.assertTrue(a["scorecard"]["decentralized"]["justification"].endswith("[Fonte não indicada]"))

    def test_dados_do_mergedesk_barreiras_e_crises_da_empresa(self):
        a = com_scorecard(fragmented_market=("N", "media", "Mercado concentrado em grandes redes. [F1]", ""))
        a.update({"cnae_principal": "8122-2/00", "hq_uf": "SP",
                  "barreiras": [{"tipo": "regulacao_licenca", "evidencia": "Licença sanitária obrigatória [CIM, p. 7]"},
                                {"tipo": "contratos_longos", "evidencia": "Contratos de 24 meses [CIM, p. 8]"}],
                  "crises": {"crise_2015_16": "não informado", "crise_2020": "Receita +6% em 2020 [CIM, p. 9]"}})
        evidencias.aplicar(a)
        s, _ = self.secao(a)
        frag = linha(s, "Fragmented Market")
        tipos = [x["t"] for x in frag["extras"]]
        self.assertIn("dado", tipos)
        dado = next(x["txt"] for x in frag["extras"] if x["t"] == "dado")
        self.assertRegex(dado, r"\[RAIS \d{4}, Ministério do Trabalho e Emprego\]$")   # a fonte oficial entre colchetes
        self.assertIn("confira", tipos)                              # IA disse N, RAIS mostra setor pulverizado
        defe = linha(s, "Defensible")
        self.assertTrue(any("Regulação ou licença" in x["txt"] and "Contratos longos" in x["txt"] for x in defe["extras"]))
        acic = linha(s, "Acyclical")
        emp = next(x["txt"] for x in acic["extras"] if x["t"] == "emp")
        self.assertIn("2020: Receita +6%", emp)
        self.assertNotIn("não informado", emp)

    def test_analise_antiga_sem_certeza_nem_dados_continua_saindo(self):
        a = analise(itens=2)                                         # só answer (e às vezes nem justificativa)
        s, _ = self.secao(a)
        l = linha(s, "Low CapEx")
        self.assertEqual(l["op"], "Y")
        self.assertEqual(l["txt"], "Não informado no material.")
        self.assertEqual(l["extras"], [])


class Metodologia(unittest.TestCase):
    def test_regra_de_cada_criterio_sem_jargao_interno(self):
        d = deck_pdf.montar_dados(com_scorecard())
        m = d["secoes"][-1]
        self.assertTrue(m["titulo"].endswith("Methodology"))
        regras = [i for ln in m["linhas"][1:] for c in ln["cel"] for i in c["itens"]]
        self.assertEqual(len(regras), 20)
        texto = json.dumps(m, ensure_ascii=False)
        for interno in ("financial_metrics", "pass_flags", "`", "Coerente"):
            self.assertNotIn(interno, texto)
        self.assertTrue(any(r.startswith("Fragmented Market:") and "40%" in r for r in regras))
        self.assertTrue(any(r.startswith("EBITDA margin >") and "%" in r for r in regras))
        self.assertIn("Como ler as justificativas", texto)
        self.assertIn("[Fonte não indicada]", texto)
        self.assertNotIn("Certeza", texto)

    def test_regra_limpa(self):
        t = ("Y se CapEx é baixo (≤ 5%). N se intensivo. Coerente com financial_metrics.capex e com pass_flags.high_capex. "
             "Y se há 2 barreiras (listadas em `barreiras`): licença.")
        r = deck_pdf._regra_limpa(t)
        self.assertNotIn("Coerente", r)
        self.assertNotIn("`", r)
        self.assertIn("Y se CapEx é baixo", r)


class PedidoAIA(unittest.TestCase):
    def test_formato_pede_certeza_cnae_e_barreiras(self):
        s = prompts.build_schema()
        crit = s["properties"]["scorecard"]["properties"]["fragmented_market"]
        self.assertIn("certeza", crit["required"])
        self.assertEqual(crit["properties"]["certeza"]["enum"], ["alta", "media", "baixa"])
        self.assertIn("falta", crit["properties"])
        for campo in ("cnae_principal", "barreiras"):
            self.assertIn(campo, s["required"])
        self.assertIn("crises", s["properties"])
        self.assertIn("Termina com a fonte", crit["properties"]["justification"]["description"])
        p = prompts.get_system_prompt()
        self.assertIn("CERTEZA de cada critério", p)
        self.assertIn("`justification` de CADA critério", p)
        self.assertIn("2015-16", p)


class NoPdf(unittest.TestCase):
    def test_paginas_novas_sem_cortar_nem_encolher(self):
        d = Path(tempfile.mkdtemp(prefix="batis_just_"))
        try:
            a = com_scorecard(competitive_advantage=("?", "baixa", "Sem comparação de preço no CIM. " * 3, "Pedir ao vendedor o preço médio."))
            a.update({"cnae_principal": "8122-2/00", "hq_uf": "SP"})
            evidencias.aplicar(a)
            fontes.aplicar(a)
            pp, info = deck_pdf.renderizar(deck_pdf.montar_dados(a), d, "j", teste=True)
            self.assertIsNotNone(pp)
            self.assertEqual(info["estouros"], [])
            from pypdf import PdfReader
            texto = "\n".join(p.extract_text() or "" for p in PdfReader(str(pp)).pages)
            self.assertIn("Scorecard Rationale", texto)
            self.assertIn("Dado do MergeDesk", texto)
            self.assertIn("Methodology", texto)
            self.assertTrue(re.search(r"Rationale & Source", texto))
            self.assertNotIn("Confidence", texto)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
