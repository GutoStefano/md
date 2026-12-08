"""Q&A (data request): perguntas pela IA (simulada) e o Excel no modelo ID · Tópico · Item · Status."""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, qa
from app.util import Progress

ANALISE = {"company_name": "Bremmen Controle de Pragas Ltda", "verdict": "FURTHER EXPLORE",
           "financial_metrics": {"ebitda_margin": "24,3% em 2025 (17,9% em 2024)"},
           "scorecard": {"recurring_revenue": {"answer": "?", "justification": "contratos não informados"}},
           "_meta": {"project": "Projeto Bremmen", "src_dir": "lote1", "src_files": ["cim.txt"]}}

ITENS = [
    {"topico": "Financeiro", "item": "O que explica o salto de margem EBITDA (17,9% → 24,3%) em 2025?"},
    {"topico": "Transação", "item": "Qual é o motivo da venda?"},
    {"topico": "Comercial", "item": "Qual % da receita é recorrente/contratada vs. spot?"},
    {"topico": "Comercial", "item": "Qual % da receita é recorrente/contratada vs. spot?"},          # repetida
    {"topico": "Financeiro", "item": "O scorecard indica red flag na margem?"},                     # termo interno
    {"topico": "Inventado", "item": "Há vantagem competitiva além da regulatória?"},                 # tópico fora da lista
    {"topico": "Comercial", "item": "1. Quem são os 10 maiores clientes e quanto representam da receita?"},
    {"topico": "Jurídico e regulatório", "item": "Há contingências trabalhistas ou fiscais relevantes?"},
]


def _msg(items):
    blk = types.SimpleNamespace(type="tool_use", name="submit_qa", input={"items": items})
    return types.SimpleNamespace(content=[blk], stop_reason="tool_use")


class TestQA(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        (t / "out").mkdir()
        (t / "up" / "lote1").mkdir(parents=True)
        (t / "up" / "lote1" / "cim.txt").write_text("CIM: receita 2025 de R$ 30,2 mi; frota terceirizada.", encoding="utf-8")
        (t / "out" / "Projeto_Bremmen_20261018_100000.json").write_text(json.dumps(ANALISE, ensure_ascii=False), encoding="utf-8")
        self.p = [mock.patch.object(config, "OUTPUTS_DIR", t / "out"), mock.patch.object(config, "UPLOADS_DIR", t / "up"),
                  mock.patch.object(config, "output_dirs", lambda: [t / "out"]), mock.patch.object(config, "mirror_outputs", lambda *a: None),
                  mock.patch.object(config, "ensure_dirs", lambda: None),
                  mock.patch.object(qa.ai, "current", return_value=types.SimpleNamespace(max_tokens=64000))]
        for x in self.p:
            x.start()
        self.sent = []

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.tmp.cleanup()

    def _stream(self, s, **kw):
        self.sent.append(kw)
        return _msg(ITENS)

    def test_limpeza_e_ordem_dos_topicos(self):
        out = qa.clean_items(ITENS)
        self.assertEqual([x["topico"] for x in out][:2], ["Transação", "Estratégia e posicionamento"])
        self.assertEqual(sum(1 for x in out if "recorrente" in x["item"]), 1, "repetida sai")
        self.assertFalse(any("red flag" in x["item"].lower() for x in out), "termo interno sai")
        self.assertIn("Quem são os 10 maiores clientes e quanto representam da receita?", [x["item"] for x in out], "sem numeração")

    def test_brief_nao_leva_o_que_traz_os_limites_do_comprador(self):
        a = {"verdict": "PASS", "pass_flags": {"rationale": "churn 9% > 8%"},
             "slide3": {"bullets": ["Atenção: churn acima do corte"]},
             "financial_metrics": {"ebitda_margin": "18,8%", "ev_vs_bar": "R$ 36 mi < teto de R$ 100 mi"},
             "red_team": ["premissa X"], "_meta": {"tese": {"custom_limits": []}}}
        b = qa._brief(a)
        for fora in ("rationale", "Atenção", "teto de R$", "PASS", "custom_limits"):
            self.assertNotIn(fora, b)
        for dentro in ("18,8%", "premissa X"):
            self.assertIn(dentro, b)

    def test_termos_de_limite_do_comprador_saem(self):
        saem = ["O churn está acima do limite do fundo?", "Isso aciona algum deal-breaker do contrato?",
                "Como isso conversa com a tese do fundo?", "Isso ultrapassa os limites da tese?"]
        ficam = ["Qual o limite de crédito com os bancos?", "Há tese tributária em discussão judicial?"]
        out = [x["item"] for x in qa.clean_items([{"topico": "Financeiro", "item": i} for i in saem + ficam])]
        self.assertEqual(sorted(out), sorted(ficam))

    def test_limite_proprio_nao_vai_ao_vendedor(self):
        a = dict(ANALISE, _meta={"tese": {"custom_limits": [{"id": "cl_a", "nome": "Churn anual", "op": "max", "valor": 8, "unidade": "%"},
                                                            {"id": "cl_b", "nome": "CAC", "op": "max", "valor": 1500, "unidade": "R$"}]}})
        saem = ["O churn de 9% está acima do limite de 8%?", "O CAC supera o teto de R$ 1.500?", "Qual churn acima de 8 % seria aceitável?",
                "O CAC passa do limite de R$1.500?"]
        ficam = ["O churn de 8% é de logos ou de receita?", "Qual o limite de 18% previsto no covenant?", "Qual o limite de 8,5% do contrato?",
                 "Qual o CAC dos últimos 3 anos?",
                 "Há limite de reajuste nos 8 maiores contratos?"]        # o número sem a unidade não é o limite (caso real da Bremmen)
        itens = [{"topico": "Financeiro", "item": i} for i in saem + ficam]
        with mock.patch.object(qa.ai, "stream", return_value=_msg(itens)):
            out = [x["item"] for x in qa.generate(a, "", Progress())]
        self.assertEqual(sorted(out), sorted(ficam))
        self.assertEqual(len(qa.sem_limites(itens, ANALISE)), len(itens), "sem limites próprios, nada muda")

    def test_gera_excel_no_modelo(self):
        with mock.patch.object(qa.ai, "stream", side_effect=self._stream):
            r = qa.run("Projeto_Bremmen_20261018_100000.pptx", Progress())
        self.assertTrue(r["with_docs"])
        prompt = json.dumps(self.sent[0]["messages"], ensure_ascii=False)
        self.assertIn("frota terceirizada", prompt, "lê o texto dos documentos originais")
        self.assertIn("24,3%", prompt, "e a análise")
        self.assertNotIn("src_dir", prompt, "sem os dados internos do app")
        self.assertEqual(self.sent[0]["max_tokens"], 24000)
        from openpyxl import load_workbook
        p = config.OUTPUTS_DIR / r["output"]
        self.assertTrue(r["output"].startswith("QA_Projeto_Bremmen_"))
        wb = load_workbook(p)
        ws = wb["Data Request"]
        # desenho de 06/12/2026: minimalista, título grande, percentual concluído no topo, status com ponto colorido
        self.assertFalse(ws.sheet_view.showGridLines)
        self.assertFalse(ws.sheet_view.showRowColHeaders)
        self.assertEqual([ws[f"{c}7"].value for c in "BCDE"], ["ID", "TÓPICO", "ITEM", "STATUS"])
        self.assertEqual(ws["B2"].value, "Q&A  ·  DATA REQUEST")
        self.assertEqual(ws["B3"].value, "Projeto Bremmen")
        self.assertRegex(ws["B4"].value, r"^\d+ itens em \d+ tópicos  ·  emitido em \d{2}/\d{2}/\d{4}$")
        self.assertEqual(ws["B7"].border.bottom.style, "medium")
        self.assertFalse(ws["B7"].fill.fgColor.rgb[-6:] == "3B8897", "sem a faixa colorida antiga")
        self.assertEqual(ws["D8"].font.name, "Aptos")
        n = r["n"]
        last = 7 + n
        self.assertEqual([ws[f"B{i}"].value for i in (8, 9, last)], [1, 2, n], "ID fixo (a resposta cita o número)")
        self.assertEqual(ws["B9"].number_format, "00")
        self.assertEqual(ws["C8"].value, "Transação")
        self.assertEqual({ws[f"E{i}"].value for i in range(8, last + 1)}, {"Pendente"})
        self.assertIn("●", ws["E8"].number_format)
        self.assertIsNone(ws[f"D{last + 1}"].value)
        self.assertTrue(ws["E3"].value.startswith("=IFERROR(") and f"D8:D{last}" in ws["E3"].value)
        self.assertEqual(ws.freeze_panes, "A8")
        self.assertEqual(len(ws.conditional_formatting), 3, "status, tópico repetido e item concluído")
        import zipfile
        xml = zipfile.ZipFile(p).read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("<v>0</v>", xml, "percentual já vem calculado (Modo Protegido não recalcula)")
        self.assertIn(f"<v>0 de {n} itens</v>", xml)
        tudo = " ".join(str(c.value or "") for row in ws.iter_rows() for c in row).lower()
        for proibido in ("batis", "search fund", "red flag", "fundo de investimento"):
            self.assertNotIn(proibido, tudo)
        self.assertEqual(len(ws.data_validations.dataValidation), 1, "lista de status")
        side = json.loads(p.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(side["_meta"]["kind"], "qa")
        self.assertEqual(side["company_name"], "Bremmen Controle de Pragas Ltda")

    def test_analise_de_outro_computador_sem_documentos(self):
        a = dict(ANALISE, _meta={"project": "X"})
        self.assertEqual(qa.source_text(a), "")
        self.assertEqual(qa.source_text(dict(ANALISE, _meta={"src_dir": "..", "src_files": ["cim.txt"]})), "")

    def test_analise_inexistente(self):
        with self.assertRaises(FileNotFoundError):
            qa.find_analysis("Nao_Existe_20260101_000000.pptx")
        with self.assertRaises(FileNotFoundError):
            qa.find_analysis("../segredo.pptx")


if __name__ == "__main__":
    unittest.main()
