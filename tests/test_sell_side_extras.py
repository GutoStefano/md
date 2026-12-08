"""Sell-side: Diagnóstico de venda, previsão de honorários e relatório ao cliente — sem IA e sem rede."""
import datetime as _dt
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import ai, pipeline, pipeline_report, sell_diag  # noqa: E402
from tests.test_analyze_models import Base, _msg, _Prog, THINK  # noqa: E402
from tests.test_pipeline import PipelineBase  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402

DIAG = {"company_name": "Bremmen Serviços", "resumo": "Empresa de controle de pragas.", "prontidao_nota": "82",
        "prontidao_label": "Precisa de preparação",                    # rótulo errado: tem de seguir a nota
        "blocos": [{"bloco": "Financeiro", "nota": 12, "comentario": "Margem boa"}],
        "equity_story": "Líder regional.", "destaques_cim": '[{"titulo": "Recorrência", "texto": "80% contratos"}]',
        "redutores_preco": [{"titulo": "Dono centraliza", "impacto": "Alto", "texto": "Tudo passa pelo dono.",
                             "como_mitigar": "Diretor comercial"}],
        "plano_acao": [{"acao": "Auditar 2024", "prioridade": "Alta", "prazo": "60 dias", "responsavel": "Cliente"}],
        "perguntas_compradores": [{"pergunta": "Churn?", "orientacao": "Mostrar a série."}],
        "financeiros": {"receita": "R$ 38,4 mi", "ebitda": "R$ 7,2 mi", "ebitda_brl": 7200000},
        "faixa_valor": {"multiplo_min": 5, "multiplo_max": 7, "racional": "Transações recentes no setor."}}


class Diagnostico(Base):
    def test_normaliza_nota_rotulo_e_listas(self):
        d = sell_diag.normalize(dict(DIAG))
        self.assertEqual((d["prontidao_nota"], d["prontidao_label"]), (82, "Pronta para ir a mercado"))
        self.assertEqual(d["blocos"][0]["nota"], 10.0)                # nota do bloco limitada a 10
        self.assertEqual(d["destaques_cim"][0]["titulo"], "Recorrência")  # lista que veio como texto JSON
        self.assertEqual(d["ajustes_ebitda"], [])

    def test_relatorio_tem_as_secoes_e_a_faixa_de_valor(self):
        md = sell_diag.build_md(sell_diag.normalize(dict(DIAG)))
        for s in ("Prontidão para venda", "Tese de venda", "O que pode derrubar o preço", "Plano de ação",
                  "Perguntas que os compradores vão fazer", "5,0x a 7,0x", "R$ 36,0 mi a R$ 50,4 mi"):
            self.assertIn(s, md)

    def test_secoes_novas_e_referencias_com_link(self):
        fin = dict(DIAG["financeiros"], divida_liquida_brl=3000000,
                   historico={"anos": ["2024", "2025"], "linhas": [{"indicador": "Receita", "valores": ["34,1", "38,4"]}]})
        d = dict(DIAG, financeiros=fin, mercado=[{"titulo": "Regulação", "texto": "Serviço obrigatório [1]."}],
                 cenarios_valor=[{"cenario": "Base", "multiplo": 6, "premissa": "Auditoria pronta"},
                                 {"cenario": "Otimista", "multiplo": 7, "ebitda_brl": 7600000, "premissa": "Com ajustes aceitos"}],
                 transacoes=[{"alvo": "Alvo X", "comprador": "Comprador Y", "valor": "não divulgado", "fonte": "[1]"}],
                 referencias=[{"titulo": "Norma", "fonte": "Anvisa", "data": "2022", "url": "https://www.exemplo.gov.br/a?b=1&c=2"},
                              {"titulo": "Ruim", "url": "javascript:alert(1)"}])
        md = sell_diag.build_md(sell_diag.normalize(d))
        for s in ("Números e indicadores", "| Receita | 34,1 | 38,4 |", "Mercado e setor", "Transações e múltiplos de referência",
                  "| Base | R$ 7,2 mi | 6,0x | R$ 43,2 mi | R$ 40,2 mi |",
                  "| Otimista | R$ 7,6 mi | 7,0x | R$ 53,2 mi | R$ 50,2 mi |", "Referências",
                  'href="https://www.exemplo.gov.br/a?b=1&amp;c=2"', ">exemplo.gov.br</a>", "[n] = fonte na lista"):
            self.assertIn(s, md)
        self.assertNotIn("javascript:", md)

    def test_sem_os_campos_novos_numera_sem_buracos(self):
        import re
        md = sell_diag.build_md(sell_diag.normalize(dict(DIAG)))
        nums = [int(n) for n in re.findall(r"^## (\d+)\.", md, re.M)]
        self.assertEqual(nums, list(range(1, len(nums) + 1)))
        for s in ("Mercado e setor", "Referências", "Cronograma", "[n] = fonte"):
            self.assertNotIn(s, md)
        self.assertIn("[Fonte externa] = pesquisa de mercado", md)

    def test_usa_a_propria_ferramenta_e_o_proprio_prompt(self):
        fd, doc = tempfile.mkstemp(suffix=".txt")
        os.write(fd, "Receita 2025: R$ 38 mi.".encode("utf-8")); os.close(fd)
        self.addCleanup(os.remove, doc)
        sub = NS(type="tool_use", name="submit_diagnostico", input=dict(DIAG))
        s = self.use([_msg([THINK, sub], "tool_use")])
        from app.analyze import run_structured
        out = run_structured([doc], _Prog(), system_text=sell_diag.SYSTEM_PROMPT, tool_name="submit_diagnostico",
                             schema=sell_diag.build_schema(), user_text="até {web_max} buscas")
        self.assertEqual(out["company_name"], "Bremmen Serviços")
        call = s.calls[0]
        self.assertIn("sell-side", call["system"][0]["text"])
        self.assertEqual([t["name"] for t in call["tools"]], ["web_search", "submit_diagnostico"])
        self.assertIn("até 8 buscas", call["messages"][0]["content"][-1]["text"])


class Honorarios(unittest.TestCase):
    def test_ponderado_por_etapa_e_mes(self):
        hoje = _dt.date(2026, 10, 28)
        deals = [{"id": "a", "name": "A", "lado": "venda", "stage": "ofertas", "fee": 1000000, "retainer": 20000},
                 {"id": "b", "name": "B", "lado": "venda", "stage": "pitch", "fee": 500000, "retainer": 15000},
                 {"id": "c", "name": "C", "lado": "venda", "stage": "dd", "fee": 800000, "previsao_closing": "2026-12"},
                 {"id": "d", "name": "D", "lado": "venda", "stage": "vendida", "fee": 900000},
                 {"id": "e", "name": "E", "lado": "compra", "stage": "cim", "fee": 999}]
        f = pipeline.fees(deals, today=hoje)
        self.assertEqual(f["n"], 3)
        self.assertEqual(f["total"], 2300000)
        self.assertEqual(f["ponderado"], 500000 + 25000 + 520000)
        self.assertEqual(f["retainer_mes"], 20000)                     # retainer de pitch não conta
        self.assertEqual((f["vendidas"], f["fee_vendidas"]), (1, 900000))
        mes = {m["mes"]: m for m in f["meses"]}
        self.assertEqual(mes["2026-12"]["success"], 520000)            # mês informado pelo assessor
        self.assertEqual(mes["2027-02"]["success"], 500000)            # ofertas: 4 meses até o closing
        self.assertEqual(mes["2027-02"]["retainer"], 20000)
        self.assertEqual(mes["2027-03"]["retainer"], 0)                # depois do closing previsto, sem retainer
        self.assertEqual(f["mandatos"][0]["id"], "c")

    def test_previsao_vencida_conta_no_mes_atual(self):
        f = pipeline.fees([{"id": "a", "name": "A", "lado": "venda", "stage": "closing", "fee": 100,
                            "previsao_closing": "2026-01"}], today=_dt.date(2026, 10, 5))
        self.assertEqual(f["mandatos"][0]["mes"], "2026-10")


class RelatorioCliente(PipelineBase):
    def setUp(self):
        super().setUp()
        self.p = mock.patch.object(pipeline.config, "lado", return_value="venda")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def test_compradores_anonimos_sem_notas_internas(self):
        d = pipeline.new_deal("Bremmen Serviços", "12345678000199")
        ref = d["id"]
        pipeline.add_event({"type": "stage", "ref": ref, "stage": "abordagem"})
        pipeline.add_buyers("Bremmen Serviços", "12345678000199", [
            {"name": "Consolidadora Alfa", "tipo": "estrategico"}, {"name": "Pampa Capital", "tipo": "fundo"}])
        pipeline.add_event({"type": "buyer", "ref": ref, "name": "Pampa Capital", "status": "ioi", "valor": "38000000"})
        pipeline.add_event({"type": "buyer", "ref": ref, "name": "Consolidadora Alfa", "status": "nda"})
        pipeline.add_event({"type": "note", "ref": ref, "text": "cliente quer 50 mi, segredo"})
        pipeline.add_event({"type": "task", "ref": ref, "text": "Enviar CIM aos fundos"})
        pipeline.add_event({"type": "task", "ref": ref, "text": "Reunião com a pampa capital"})
        d = pipeline.find(ref)
        md, label = pipeline_report.client_markdown(d, 7)
        self.assertIn("Fundo de PE A", md)
        self.assertIn("R$ 38,0 mi", md)
        self.assertIn("Abordagem de compradores", md)
        self.assertIn("Enviar CIM aos fundos", md)
        self.assertNotIn("Pampa", md)
        self.assertNotIn("pampa", md)                                   # nem dentro do texto das tarefas
        self.assertIn("Reunião com a Fundo de PE A", md)
        self.assertIn("Comprador estratégico A: NDA assinado", md.replace("**", ""))
        self.assertNotIn("segredo", md)
        self.assertNotIn("Ana", md)                                    # quem fez o quê na equipe não aparece
        md2, _ = pipeline_report.client_markdown(d, 7, nomes=True, proximos=False)
        self.assertIn("Pampa Capital", md2)
        self.assertNotIn("Enviar CIM", md2)

    def test_so_para_mandato_de_venda(self):
        with mock.patch.object(pipeline.config, "lado", return_value="compra"):
            d = pipeline.new_deal("Alvo", "")
        with self.assertRaises(ValueError):
            pipeline_report.generate_client(d["id"])


if __name__ == "__main__":
    unittest.main()


class OfertasEDataRoom(PipelineBase):
    def setUp(self):
        super().setUp()
        self.p = mock.patch.object(pipeline.config, "lado", return_value="venda")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def test_valores_digitados(self):
        m = pipeline.money_digits
        self.assertEqual([m("38.000.000"), m("R$ 38 mi"), m("38,5 mi"), m("1,2 bi"), m("25 mil"), m("25.000"), m("")],
                         ["38000000", "38000000", "38500000", "1200000000", "25000", "25000", ""])

    def test_imposto_por_faixa_e_liquido(self):
        self.assertAlmostEqual(pipeline._ir_ganho(4e6, "pf"), 600000)
        self.assertAlmostEqual(pipeline._ir_ganho(12e6, "pf"), 5e6 * .15 + 5e6 * .175 + 2e6 * .20)
        self.assertAlmostEqual(pipeline._ir_ganho(10e6, "pj"), 3.4e6)
        self.assertEqual(pipeline._ir_ganho(-1, "pf"), 0)
        c = pipeline.offer_calc(40e6, earnout=8e6, parcelado=0, retencao_pct=10, fee_pct=3, divida=2e6, custo_base=1e6)
        self.assertEqual((c["avista"], c["retido"], c["no_closing"], c["ajustado"], c["fee"]),
                         (32000000, 4000000, 28000000, 36000000, 1200000))
        ganho = 36e6 - 2e6 - 1e6
        self.assertEqual(c["liquido"], round(34e6 - 1.2e6 - pipeline._ir_ganho(ganho, "pf")))

    def test_comparador_ordena_pelo_ajustado(self):
        d = pipeline.new_deal("Bremmen", "12345678000199")
        ref = d["id"]
        pipeline.add_events([{"type": "field", "ref": ref, "field": "success_fee", "value": "3"},
                             {"type": "field", "ref": ref, "field": "divida_liquida", "value": "-1 mi"}])
        pipeline.add_event({"type": "buyer", "ref": ref, "name": "Fundo Alto", "tipo": "fundo", "status": "ioi",
                            "valor": "50 mi", "earnout": "20 mi"})
        pipeline.add_event({"type": "buyer", "ref": ref, "name": "Estratégico Firme", "tipo": "estrategico", "status": "bo",
                            "valor": "42 mi", "retencao_pct": "10", "exclusividade": "60"})
        d = pipeline.find(ref)
        self.assertEqual(d["mandato"]["divida_liquida"], -1000000)
        of = d["ofertas"]
        self.assertEqual([o["name"] for o in of], ["Estratégico Firme", "Fundo Alto"])   # 42 firme > 30 + 50% de 20
        self.assertTrue(of[0]["melhor"])
        self.assertEqual(of[1]["ajustado"], 40000000)
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "buyer", "ref": ref, "name": "X", "retencao_pct": "80"})

    def test_checklist_padrao_sem_repetir_e_no_relatorio(self):
        d = pipeline.new_deal("Bremmen", "12345678000199")
        ref = d["id"]
        r = pipeline.add_doc_template(ref)
        self.assertEqual(r["added"], len(pipeline.DOC_PADRAO))
        self.assertEqual(pipeline.add_doc_template(ref)["added"], 0)
        d = pipeline.find(ref)
        first = d["docs"][0]
        pipeline.add_event({"type": "doc", "ref": ref, "did": first["id"], "status": "recebido"})
        pipeline.add_event({"type": "doc", "ref": ref, "did": d["docs"][1]["id"], "status": "nao_aplica"})
        d = pipeline.find(ref)
        self.assertEqual(d["doc_counts"], {"total": len(pipeline.DOC_PADRAO) - 1, "recebidos": 1})
        md, _ = pipeline_report.client_markdown(d, 7)
        self.assertIn(f"1 de {len(pipeline.DOC_PADRAO) - 1}", md.replace("**", ""))
        self.assertIn(pipeline.DOC_PADRAO[2][1], md)
        self.assertNotIn(first["text"], md.split("Documentos do data room")[1])
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "doc", "ref": ref, "did": first["id"], "status": "talvez"})

    def test_followup_de_comprador_parado(self):
        d = pipeline.new_deal("Bremmen", "12345678000199")
        pipeline.add_event({"type": "buyer", "ref": d["id"], "name": "Fundo Lento", "status": "nda"})
        pipeline.add_event({"type": "buyer", "ref": d["id"], "name": "Na Lista", "status": "lista"})
        futuro = _dt.datetime.now() + _dt.timedelta(days=10)
        with mock.patch.object(pipeline._dt, "datetime", wraps=_dt.datetime) as dt:
            dt.now.return_value = futuro
            d = pipeline.find(d["id"])
        by = {b["name"]: b for b in d["buyers"]}
        self.assertTrue(by["Fundo Lento"]["parado"])
        self.assertFalse(by["Na Lista"]["parado"])                   # ainda não abordado: sem follow-up
        self.assertEqual(d["buyer_counts"]["parados"], 1)


class Excluir(PipelineBase):
    def test_excluir_tira_do_quadro_e_relatorio_novo_traz_de_volta(self):
        d = pipeline.new_deal("Empresa Teste", "")
        pipeline.add_event({"type": "note", "ref": d["id"], "text": "oi"})
        pipeline.add_event({"type": "delete", "ref": d["id"], "on": True})
        self.assertIsNone(pipeline.find(d["id"]))
        self.assertEqual([x for x in pipeline.board()["deals"] if x["name"] == "Empresa Teste"], [])
        self.items.append({"kind": "scorecard", "company": "Empresa Teste", "cnpj": "", "file": "novo.pptx",
                           "mtime": _dt.datetime.now() + _dt.timedelta(seconds=5), "author": "", "host": ""})
        self.assertIsNotNone(pipeline.find("file:novo.pptx"))
