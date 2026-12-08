"""Ajustes do comitê no Scorecard (app/ajustes.py) e a recontagem dos deal-breakers (app/scoring.recontar).
Tudo numa pasta temporária: pipeline, saídas e pasta da equipe de mentira; o PDF não é refeito (regerar_pdf=False)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import ajustes, config, decisao, deck_pdf, pipeline, scoring, team_cloud, tese
from tests.test_deck_pdf import analise


def _analise_tese(**tese_extra):
    """Uma análise que passou pelo caminho real (apply_verdict_rule) com uma tese conhecida."""
    a = analise()
    a["scorecard"].update({
        "low_customer_conc": {"answer": "N", "justification": "Maior cliente com 40% da receita. [CIM, p. 9]", "certeza": "alta"},
        "fragmented_market": {"answer": "Y", "justification": "Centenas de empresas regionais. [F1]", "certeza": "media",
                              "mudaria": "Um player com mais de 20% do mercado."},
        "ebitda_margin": {"answer": "Y", "justification": "Margem de 18,8% em 2025. [CIM, p. 3]", "certeza": "alta"},
    })
    a["pass_flags"] = {"high_customer_concentration": True, "ebitda_margin_below_15": False, "market_not_fragmented": False,
                       "high_capex": False, "growth_below_7": False, "rationale": "Concentração alta."}
    t = tese.clean({"flags_to_pass": 2, **tese_extra})
    scoring.apply_verdict_rule(a, t)
    return a


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.out = root / "saidas"
        self.out.mkdir()
        self.team = root / "equipe"
        self.team.mkdir()
        self.patches = [
            mock.patch.object(pipeline, "DIR", root / "pipeline"),
            mock.patch.object(pipeline, "CLOUD_CACHE", root / "nuvem"),
            mock.patch.object(pipeline.config, "team_dir", return_value=self.team),
            mock.patch.object(pipeline, "machine", return_value="pcana0000000000a"),
            mock.patch.object(pipeline, "who", return_value="Ana"),
            mock.patch.object(team_cloud, "sync_soon", lambda: None),
            mock.patch.object(config, "OUTPUTS_DIR", self.out),
            mock.patch.object(config, "output_dirs", return_value=[self.out]),
            mock.patch.object(config, "ensure_dirs", lambda: None),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def gravar(self, a, nome="Projeto Alfa_20261204_101010"):
        (self.out / f"{nome}.json").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
        return nome

    def ler(self, nome="Projeto Alfa_20261204_101010"):
        return json.loads((self.out / f"{nome}.json").read_text(encoding="utf-8"))


class TestAplicar(unittest.TestCase):
    def test_troca_guarda_a_resposta_da_ia_e_desfaz(self):
        a = _analise_tese()
        mudou = ajustes.aplicar(a, {"fragmented_market": {"resposta": "N", "por": "Ana", "em": "2026-12-04T10:00", "nota": "dois players"}})
        self.assertTrue(mudou)
        d = a["scorecard"]["fragmented_market"]
        self.assertEqual((d["answer"], d["answer_ia"]), ("N", "Y"))
        self.assertEqual(a["_meta"]["ajustes"]["fragmented_market"],
                         {"de": "Y", "para": "N", "por": "Ana", "em": "2026-12-04T10:00", "nota": "dois players"})
        # voltar à resposta da IA (resposta vazia) apaga o registro e o answer_ia
        self.assertTrue(ajustes.aplicar(a, {"fragmented_market": {"resposta": ""}}))
        d = a["scorecard"]["fragmented_market"]
        self.assertEqual(d["answer"], "Y")
        self.assertNotIn("answer_ia", d)
        self.assertNotIn("ajustes", a["_meta"])
        self.assertFalse(ajustes.aplicar(a, {"fragmented_market": {"resposta": ""}}))   # nada mais a mudar

    def test_escolher_a_mesma_resposta_da_ia_nao_e_ajuste(self):
        a = _analise_tese()
        self.assertFalse(ajustes.aplicar(a, {"ebitda_margin": {"resposta": "Y"}}))
        self.assertNotIn("ajustes", a["_meta"])

    def test_criterio_que_a_analise_nao_tem_e_ignorado(self):
        a = _analise_tese()
        self.assertFalse(ajustes.aplicar(a, {"cl_inexistente": {"resposta": "N"}}))


class TestRecontar(unittest.TestCase):
    def test_ajuste_aciona_deal_breaker_e_refaz_o_ponto_do_slide3(self):
        a = _analise_tese()
        self.assertEqual(a["_meta"]["pass_flags_hit"], ["high_customer_concentration"])
        ajustes.aplicar(a, {"fragmented_market": {"resposta": "N", "por": "Ana"}})
        self.assertEqual(sorted(a["_meta"]["pass_flags_hit"]), ["high_customer_concentration", "market_not_fragmented"])
        self.assertTrue(a["pass_flags"]["market_not_fragmented"])
        linhas = [b for b in a["slide3"]["bullets"] if b.startswith(scoring.PREFIXO)]
        self.assertEqual(len(linhas), 1)                             # nunca duplica o ponto
        self.assertIn("(2/", linhas[0])
        self.assertIn("limite de alerta da tese (2)", linhas[0])
        self.assertIn("Considera os ajustes do comitê", linhas[0])
        self.assertEqual(a["_meta"]["pass_flags_ia"]["market_not_fragmented"], False)   # o que a análise conferiu fica guardado

    def test_ajuste_que_tira_o_unico_deal_breaker_diz_que_nao_ha_nenhum(self):
        a = _analise_tese()
        ajustes.aplicar(a, {"low_customer_conc": {"resposta": "Y", "por": "Ana", "nota": "contrato novo dilui"}})
        self.assertEqual(a["_meta"]["pass_flags_hit"], [])
        self.assertFalse(a["pass_flags"]["high_customer_concentration"])
        linhas = [b for b in a["slide3"]["bullets"] if b.startswith(scoring.PREFIXO)]
        self.assertEqual(linhas, [f"{scoring.PREFIXO}: nenhum, depois dos ajustes do comitê. [Análise]"])

    def test_desfazer_tudo_volta_ao_que_a_analise_conferiu(self):
        a = _analise_tese()
        bullets = list(a["slide3"]["bullets"])
        flags = dict(a["pass_flags"])
        ajustes.aplicar(a, {"fragmented_market": {"resposta": "N"}, "low_customer_conc": {"resposta": "Y"}})
        ajustes.aplicar(a, {"fragmented_market": {"resposta": ""}, "low_customer_conc": {"resposta": ""}})
        self.assertEqual(a["pass_flags"], flags)
        self.assertEqual(a["slide3"]["bullets"], bullets)
        self.assertEqual(a["_meta"]["pass_flags_hit"], ["high_customer_concentration"])
        self.assertNotIn("pass_flags_ia", a["_meta"])
        self.assertNotIn("pass_flags_hit_ia", a["_meta"])

    def test_criterio_sem_deal_breaker_nao_marca_ajuste_no_ponto(self):
        a = _analise_tese()
        ajustes.aplicar(a, {"ebitda_margin": {"resposta": "?"}})       # deal-breaker de margem: N -> só N aciona
        linha = next(b for b in a["slide3"]["bullets"] if b.startswith(scoring.PREFIXO))
        self.assertIn("(1/", linha)

    def test_limite_proprio_ajustado_vira_deal_breaker(self):
        lim = [{"id": "cl_cac", "nome": "CAC", "op": "max", "valor": 500, "unidade": "R$"}]
        a = _analise_tese(custom_limits=lim, flags_on={"cl_cac": True})
        a["scorecard"]["cl_cac"] = {"answer": "Y", "valor": 480, "justification": "CAC de R$ 480. [CIM, p. 12]"}
        scoring.recontar(a)
        self.assertNotIn("cl_cac", a["_meta"]["pass_flags_hit"])
        ajustes.aplicar(a, {"cl_cac": {"resposta": "N", "nota": "CAC sem o custo do time comercial"}})
        self.assertIn("cl_cac", a["_meta"]["pass_flags_hit"])
        self.assertNotIn("cl_cac", a["pass_flags"])                    # limite próprio não entra nas flags fixas


class TestAjustar(Base):
    def test_grava_eventos_json_e_mapa_da_equipe(self):
        ref = self.gravar(_analise_tese())
        r = ajustes.ajustar(ref + ".pdf", [{"criterio": "fragmented_market", "resposta": "n", "nota": "  dois   players  "}],
                            regerar_pdf=False)
        self.assertEqual(r["ref"], ref)
        self.assertEqual(r["ajustes"]["fragmented_market"]["para"], "N")
        self.assertEqual(r["ajustes"]["fragmented_market"]["por"], "Ana")
        self.assertIn("market_not_fragmented", r["deal_breakers"])
        a = self.ler(ref)
        self.assertEqual(a["scorecard"]["fragmented_market"]["answer"], "N")
        self.assertEqual(a["_meta"]["ajustes"]["fragmented_market"]["nota"], "dois players")
        self.assertEqual(ajustes.mapa()[ref]["fragmented_market"]["resposta"], "N")

    def test_igual_a_ia_vira_desfazer_e_valida_entrada(self):
        ref = self.gravar(_analise_tese())
        ajustes.ajustar(ref, [{"criterio": "fragmented_market", "resposta": "N", "nota": "x"}], regerar_pdf=False)
        ajustes.ajustar(ref, [{"criterio": "fragmented_market", "resposta": "Y"}], regerar_pdf=False)   # = IA
        a = self.ler(ref)
        self.assertEqual(a["scorecard"]["fragmented_market"]["answer"], "Y")
        self.assertNotIn("ajustes", a["_meta"])
        for itens in ([{"criterio": "nao_existe", "resposta": "N"}], [{"criterio": "leverage", "resposta": "TALVEZ"}], []):
            with self.assertRaises(ValueError):
                ajustes.ajustar(ref, itens, regerar_pdf=False)
        with self.assertRaises(ValueError):
            ajustes.ajustar("Nao Existe", [{"criterio": "leverage", "resposta": "Y"}], regerar_pdf=False)

    def test_so_a_analise_scorecard(self):
        a = _analise_tese()
        a["_meta"]["kind"] = "raiox"
        ref = self.gravar(a, "Raio X Alfa")
        with self.assertRaises(ValueError):
            ajustes.ajustar(ref, [{"criterio": "leverage", "resposta": "Y"}], regerar_pdf=False)

    def test_estado_da_janela_de_revisao(self):
        ref = self.gravar(_analise_tese(reguas={"fragmented_market": "Nenhum concorrente com mais de 10% na região."}))
        ajustes.ajustar(ref, [{"criterio": "low_customer_conc", "resposta": "Y", "nota": "contrato novo"}], regerar_pdf=False)
        decisao.decidir(ref, "FURTHER EXPLORE", "seguir com cautela", regerar_pdf=False)
        e = ajustes.estado(ref)
        self.assertEqual(len([i for i in e["itens"] if i["grupo"] != "Fund Criteria"]), 20)
        it = {i["criterio"]: i for i in e["itens"]}
        self.assertEqual((it["low_customer_conc"]["resposta"], it["low_customer_conc"]["ia"]), ("Y", "N"))
        self.assertEqual(it["low_customer_conc"]["ajuste"]["nota"], "contrato novo")
        self.assertEqual(it["fragmented_market"]["mudaria"], "Um player com mais de 20% do mercado.")
        self.assertTrue(it["fragmented_market"]["regua_fundo"])
        self.assertIn("10% na região", it["fragmented_market"]["regra"])
        self.assertFalse(it["ebitda_margin"]["regua_fundo"])
        self.assertEqual(it["ebitda_margin"]["certeza"], "alta")
        self.assertEqual(e["decisao"]["decisao"], "FURTHER EXPLORE")
        self.assertFalse(e["decisao"]["auto"])
        self.assertEqual(e["deal_breakers"], [])

    def test_evento_invalido_e_recusado(self):
        base = {"id": "x", "t": "2026-12-04T10:00:00", "by": "Ana", "m": "pc", "type": "an_ajuste"}
        ev = ajustes.clean_event({"ref": "Projeto Alfa", "criterio": "leverage", "resposta": "n", "nota": "a" * 500}, base)
        self.assertEqual((ev["resposta"], len(ev["nota"])), ("N", 300))
        for ruim in ({"ref": "../fora", "criterio": "leverage", "resposta": "Y"},
                     {"ref": "Projeto Alfa", "criterio": "Leverage; drop", "resposta": "Y"},
                     {"ref": "Projeto Alfa", "criterio": "leverage", "resposta": "SIM"}):
            with self.assertRaises(ValueError):
                ajustes.clean_event(ruim, base)

    def test_ajuste_nao_entra_como_deal_no_pipeline(self):
        ref = self.gravar(_analise_tese())
        ajustes.ajustar(ref, [{"criterio": "leverage", "resposta": "Y", "nota": "x"}], regerar_pdf=False)
        with mock.patch("app.home._collect", return_value=[]):
            self.assertEqual(pipeline.build(), [])


class TestPdfComAjustes(Base):
    def test_gerar_de_json_aplica_ajustes_e_decisao_da_equipe(self):
        ref = self.gravar(_analise_tese())
        # o colega ajustou e decidiu (eventos da equipe); este PC ainda tem o JSON original
        pipeline.add_events([{"type": "an_ajuste", "ref": ref, "criterio": "fragmented_market", "resposta": "N", "nota": "dois players"},
                             {"type": "an_decisao", "ref": ref, "decisao": "PASS", "nota": "concentração"}])
        visto = {}

        def fill(a, destino):
            visto["a"] = a
            return {"pdf_ok": False}
        with mock.patch.object(deck_pdf, "fill", side_effect=fill):
            deck_pdf.gerar_de_json(self.out / f"{ref}.json")
        a = visto["a"]
        self.assertEqual(a["scorecard"]["fragmented_market"]["answer"], "N")
        self.assertEqual(a["_meta"]["ajustes"]["fragmented_market"]["por"], "Ana")
        self.assertEqual(a["verdict"], "PASS")
        self.assertEqual(a["_meta"]["decisao"]["decisao"], "PASS")


class TestRelatorio(unittest.TestCase):
    def _just(self, a):
        d = deck_pdf.montar_dados(a)
        return next(s for s in d["secoes"] if s.get("titulo", "").startswith("I. Scorecard Rationale")), d

    def test_justificativas_mostram_ajuste_ia_e_o_que_mudaria(self):
        a = _analise_tese()
        ajustes.aplicar(a, {"fragmented_market": {"resposta": "N", "por": "Ana", "em": "2026-12-04T10:00:00", "nota": "dois players"}})
        txt = json.dumps(deck_pdf.montar_dados(a), ensure_ascii=False)
        self.assertIn("Ajustado pelo comitê: Y → N. Por Ana em 04/12/2026: dois players", txt)
        self.assertIn("Mudaria a resposta: Um player com mais de 20% do mercado.", txt)

    def test_legenda_no_scorecard_quando_ha_ajuste(self):
        def bloco(a):
            d = deck_pdf.montar_dados(a)
            sc = next(s for s in d["secoes"] if s.get("titulo") == "I. Company Scorecard")
            return next(ln for ln in sc["linhas"] if isinstance(ln, dict) and ln.get("bloco") == "sc")
        a = _analise_tese()
        self.assertEqual(bloco(a)["legenda"], "")
        ajustes.aplicar(a, {"leverage": {"resposta": "Y", "por": "Ana"}})
        b = bloco(a)
        self.assertIn("Ajustado pelo comitê", b["legenda"])
        marcadas = [ln["rot"] for col in b["colunas"] for ln in (col.get("linhas") if isinstance(col, dict) else col) if ln.get("aj")]
        self.assertEqual(len(marcadas), 1)

    def test_metodologia_marca_a_regua_do_fundo(self):
        a = _analise_tese(reguas={"defensible": "Contrato de 5 anos com multa de saída."})
        txt = json.dumps(deck_pdf.montar_dados(a), ensure_ascii=False)
        self.assertIn("(régua do fundo): Contrato de 5 anos com multa de saída.", txt)
        self.assertIn("O MergeDesk não decide o deal", txt)


class TestRegua(unittest.TestCase):
    def test_limpa_so_os_criterios_de_julgamento_e_limita_o_texto(self):
        t = tese.clean({"reguas": {"fragmented_market": "  Nenhum   player com mais de 10%. ", "ebitda_margin": "x",
                                   "defensible": "", "decentralized": "a" * 900, "inventado": "y"}})
        self.assertEqual(set(t["reguas"]), {"fragmented_market", "decentralized"})
        self.assertEqual(t["reguas"]["fragmented_market"], "Nenhum player com mais de 10%.")
        self.assertLessEqual(len(t["reguas"]["decentralized"]), tese.MAX_REGUA)
        self.assertEqual(tese.clean({"reguas": "texto"})["reguas"], {})

    def test_regua_entra_no_prompt_no_lugar_da_regra_padrao(self):
        from app.template_map import CRITERIA_RUBRIC
        t = tese.clean({"reguas": {"mission_critical": "Exigido por norma da ANVISA."}})
        r = tese.rubric(CRITERIA_RUBRIC, t)
        self.assertTrue(r["mission_critical"].startswith("RÉGUA DO FUNDO"))
        self.assertIn("Exigido por norma da ANVISA.", r["mission_critical"])
        self.assertEqual(r["acyclical"], CRITERIA_RUBRIC["acyclical"])
        self.assertEqual(tese.regua_ou_regra("mission_critical", r, t), "Exigido por norma da ANVISA.")
        self.assertEqual(tese.regua_ou_regra("acyclical", r, t), CRITERIA_RUBRIC["acyclical"])

    def test_resumo_e_deal_breaker_de_mercado_usam_a_regua(self):
        t = tese.clean({"reguas": {"fragmented_market": "Nenhum player com mais de 10% na região."}})
        self.assertIn("1 régua própria", tese.summary(t))
        self.assertIn("10% na região", tese.flag_desc("market_not_fragmented", t))
        self.assertFalse(tese.is_default(t))

    def test_reguas_padrao_para_a_tela(self):
        rg = tese.reguas_padrao()
        self.assertEqual([r["k"] for r in rg], tese.REGUA_CRITERIOS)
        for r in rg:
            self.assertTrue(r["rotulo"] and r["pt"] and r["padrao"])
            self.assertNotIn("`", r["padrao"])
            self.assertNotIn("pass_flags", r["padrao"])


class TestPrompt(unittest.TestCase):
    def test_schema_pede_o_que_mudaria_a_resposta(self):
        from app import prompts
        crit = prompts.build_schema()["properties"]["scorecard"]["properties"]["leverage"]
        self.assertIn("mudaria", crit["properties"])
        self.assertIn("mudaria", crit["required"])
        self.assertIn("`mudaria`", prompts.get_system_prompt())


if __name__ == "__main__":
    unittest.main()
