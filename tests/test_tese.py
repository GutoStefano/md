"""Tese do fundo: limites do Scorecard, deal-breakers e regra do veredito configuráveis."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, prompts, scoring, tese  # noqa: E402


def _t(**kw):
    t = copy.deepcopy(tese.DEFAULT)
    flags = kw.pop("flags_on", None)
    t.update(kw)
    if flags:
        t["flags_on"].update(flags)
    return tese.clean(t)


class TestPadrao(unittest.TestCase):
    def test_padrao_e_o_de_search_fund(self):
        t = tese.clean(None)
        self.assertTrue(tese.is_default(t))
        self.assertEqual(tese.active_flags(t), tese.CORE_FLAGS)
        self.assertEqual(t["flags_to_pass"], 2)
        self.assertEqual(list(tese.label_map(t)), ["EV vs. bar Search Fund (<R$100M)"])   # padrão: só o rótulo do teto de EV muda
        self.assertEqual(tese.label_map(t)["EV vs. bar Search Fund (<R$100M)"], "EV vs. teto da tese (< R$ 100 mi)")

    def test_prompt_padrao_mantem_os_numeros_de_antes(self):
        p = prompts.SYSTEM_PROMPT.format(criteria_list=prompts._criteria_list(tese.clean(None)), metric_list=prompts._metric_list(),
                                         verdict_rules=tese.prompt_rules(tese.clean(None)))
        for s in ("margem EBITDA < 15%", "crescimento < 7% a.a.", "alerta a partir de 2 deal-breaker(s)", "< R$ 100 mi"):
            self.assertIn(s, p)


class TestLimites(unittest.TestCase):
    def test_rubrica_e_rotulos_seguem_a_tese(self):
        t = _t(margin_min=20, ev_max_mm=500, leverage_max=3, rev_growth_min=8, profitable_years=2)
        r = tese.rubric({}, t)
        self.assertIn("> 20%", r["ebitda_margin"])
        self.assertIn("R$ 500 mi", r["enterprise_value"])
        self.assertIn("< 3x", r["leverage"])
        m = tese.label_map(t)
        self.assertEqual(m["EBITDA margin > 15%"], "EBITDA margin > 20%")
        self.assertEqual(m["Enterprise Value <100M"], "Enterprise Value <500M")
        self.assertEqual(m["Profitable (L3Y)"], "Profitable (L2Y)")
        self.assertEqual(tese.ev_short(1500), "1,5B")

    def test_valores_fora_da_faixa_sao_recusados(self):
        with self.assertRaises(ValueError):
            _t(margin_min=150)
        with self.assertRaises(ValueError):
            _t(revenue_min_mm=80, revenue_max_mm=20)
        with self.assertRaises(ValueError):
            _t(flags_on={k: False for k in tese.FLAGS})

    def test_aceita_numero_em_texto_brasileiro(self):
        t = tese.clean({"ev_max_mm": "1.500", "leverage_max": "2,5x", "margin_min": "18%"})
        self.assertEqual((t["ev_max_mm"], t["leverage_max"], t["margin_min"]), (1500.0, 2.5, 18.0))


class TestVeredito(unittest.TestCase):
    """Desde dez/2026 o veredito é humano: aqui só se confere quais deal-breakers foram acionados."""
    def test_limite_de_alerta_nao_decide(self):
        for n in (1, 3):                                          # o limite de alerta da tese não muda a contagem nem decide
            v, hit = scoring.compute_verdict({"high_capex": True, "growth_below_7": True}, _t(flags_to_pass=n))
            self.assertEqual((v, sorted(hit)), ("", ["growth_below_7", "high_capex"]))

    def test_deal_breaker_desligado_nao_conta(self):
        t = _t(flags_on={"high_capex": False})
        v, hit = scoring.compute_verdict({"high_capex": True, "growth_below_7": True}, t)
        self.assertEqual((v, hit), ("", ["growth_below_7"]))

    def test_criterios_opcionais_so_ligam_com_conteudo(self):
        t = _t(flags_on={"out_of_size": True, "excluded_sector": True, "out_of_region": True})
        self.assertFalse(any(t["flags_on"][k] for k in tese.EXTRA_FLAGS))   # sem porte/setor/UF, ficam desligados
        t = _t(revenue_min_mm=20, revenue_max_mm=60, sectors_excluded="varejo", ufs=["sp", "PR", "XX"],
               flags_on={"out_of_size": True, "excluded_sector": True, "out_of_region": True})
        self.assertEqual(t["ufs"], ["PR", "SP"])
        self.assertEqual(len(tese.active_flags(t)), 8)
        sch = tese.schema_flags(t)
        self.assertIn("out_of_size", sch["required"])
        self.assertIn("R$ 20 mi e R$ 60 mi", sch["properties"]["out_of_size"]["description"])
        v, hit = scoring.compute_verdict({"out_of_size": True, "excluded_sector": True}, t)
        self.assertEqual((v, sorted(hit)), ("", ["excluded_sector", "out_of_size"]))

    def test_analise_guarda_a_tese_e_usa_a_dela(self):
        t = _t(flags_to_pass=1, margin_min=25)
        a = {"pass_flags": {"ebitda_margin_below_15": True}, "scorecard": {}, "slide3": {"bullets": []}}
        scoring.apply_verdict_rule(a, t)
        self.assertEqual(a["verdict"], "")
        self.assertEqual(a["_meta"]["tese"]["margin_min"], 25)
        self.assertIn("margem EBITDA < 25%", a["slide3"]["bullets"][0])
        self.assertIn("limite de alerta da tese (1)", a["slide3"]["bullets"][0])
        b = {"pass_flags": {"ebitda_margin_below_15": True}, "_meta": {"tese": t}}
        scoring.apply_verdict_rule(b)                             # sem tese explícita: usa a guardada na análise
        self.assertEqual((b["verdict"], b["_meta"]["pass_flags_hit"]), ("", ["ebitda_margin_below_15"]))


class TestSalvarEPrompt(unittest.TestCase):
    def setUp(self):                              # config temporário: nunca toca o config real do usuário
        self._old = config.CONFIG_PATH
        config.CONFIG_PATH = Path(tempfile.mkdtemp(prefix="sfa_tese_")) / "config.json"

    def tearDown(self):
        config.CONFIG_PATH = self._old

    def test_salva_e_o_prompt_da_analise_respeita(self):
        tese.save({**tese.preset("private_equity"), "sectors_excluded": "varejo", "flags_on": {"excluded_sector": True}})
        self.assertEqual(tese.current()["ev_max_mm"], 500)
        p = prompts.get_system_prompt()
        self.assertIn("< R$ 500 mi", p)
        self.assertIn("margem EBITDA < 12%", p)
        self.assertIn("Setores que o fundo NÃO investe: varejo", p)
        self.assertIn("excluded_sector", prompts.build_schema()["properties"]["pass_flags"]["required"])


CAC = {"id": "cl_cac", "nome": "CAC", "op": "max", "valor": 500, "unidade": "R$", "como": "despesas de vendas ÷ clientes novos"}
RET = {"id": "cl_ret", "nome": "Retenção", "op": "min", "valor": 90, "unidade": "%", "como": ""}


class TestLimitesProprios(unittest.TestCase):
    def test_texto_digitado_vira_numero_e_ganha_id(self):
        t = tese.clean({"custom_limits": [{"nome": "  CAC\n", "valor": "R$ 1.500,50", "unidade": "R$"}, {"nome": "LTV/CAC", "valor": "3x", "op": "min", "unidade": "x"}]})
        cac, ltv = t["custom_limits"]
        self.assertEqual((cac["nome"], cac["valor"], cac["op"]), ("CAC", 1500.5, "max"))
        self.assertRegex(cac["id"], r"^cl_[0-9a-f]{8}$")
        self.assertEqual((ltv["valor"], ltv["op"]), (3.0, "min"))
        self.assertFalse(t["flags_on"][cac["id"]])                # só derruba o deal se o usuário ligar

    def test_id_salvo_nao_muda_e_o_interruptor_e_guardado(self):
        t = _t(custom_limits=[CAC], flags_on={"cl_cac": True})
        self.assertEqual(t["custom_limits"][0]["id"], "cl_cac")
        self.assertTrue(t["flags_on"]["cl_cac"])
        self.assertEqual(tese.clean(t), t)                        # limpar de novo não altera nada
        t2 = _t(flags_on={"cl_cac": True})                        # limite apagado não deixa interruptor solto
        self.assertNotIn("cl_cac", t2["flags_on"])

    def test_entradas_invalidas_sao_recusadas(self):
        for ruim, msg in (({"nome": "", "valor": 1}, "nome"), ({"nome": "CAC", "valor": ""}, "valor"), ({"nome": "CAC", "valor": "abc"}, "valor"),
                          ({"nome": "CAC", "valor": True}, "valor"), ({"nome": "CAC", "valor": "nan"}, "valor"), ({"nome": "CAC", "valor": 1e13}, "grande")):
            with self.assertRaisesRegex(ValueError, msg):
                tese.clean({"custom_limits": [ruim]})
        with self.assertRaisesRegex(ValueError, "Já existe"):
            tese.clean({"custom_limits": [{"nome": "CAC", "valor": 1}, {"nome": "cac", "valor": 2}]})
        with self.assertRaisesRegex(ValueError, "no máximo 10"):
            tese.clean({"custom_limits": [{"nome": f"L{i}", "valor": i} for i in range(11)]})
        self.assertEqual(len(tese.clean({"custom_limits": [{"nome": f"L{i}", "valor": i} for i in range(10)]})["custom_limits"]), 10)

    def test_rotulos_e_formatos(self):
        casos = [({"nome": "CAC", "op": "max", "valor": 500, "unidade": "R$"}, "CAC ≤ R$ 500", "CAC acima de R$ 500"),
                 ({"nome": "Retenção", "op": "min", "valor": 90, "unidade": "%"}, "Retenção ≥ 90%", "Retenção abaixo de 90%"),
                 ({"nome": "LTV/CAC", "op": "min", "valor": 2.5, "unidade": "x"}, "LTV/CAC ≥ 2,5x", "LTV/CAC abaixo de 2,5x"),
                 ({"nome": "Payback", "op": "max", "valor": 12, "unidade": "meses"}, "Payback ≤ 12 meses", "Payback acima de 12 meses"),
                 ({"nome": "Ticket", "op": "min", "valor": 1500, "unidade": "R$ mil"}, "Ticket ≥ R$ 1.500 mil", "Ticket abaixo de R$ 1.500 mil"),
                 ({"nome": "Base", "op": "min", "valor": 2500000, "unidade": ""}, "Base ≥ 2.500.000", "Base abaixo de 2.500.000")]
        for c, rot, lbl in casos:
            t = tese.clean({"custom_limits": [{**c, "id": "cl_x"}]})
            self.assertEqual(tese.rotulo_proprio(t["custom_limits"][0]), rot)
            self.assertEqual(tese.flag_label("cl_x", t), lbl)

    def test_tipos_faixa_periodo_e_sim_nao(self):
        lim = [{"id": "cl_a", "nome": "Churn", "tipo": "pct", "op": "entre", "valor": "2", "valor2": "8", "unidade": "qualquer", "periodo": "ltm"},
               {"id": "cl_b", "nome": "CAC", "tipo": "moeda", "op": "max", "valor": 400, "unidade": "R$ mil", "periodo": "ultimo_ano"},
               {"id": "cl_c", "nome": "Dívida", "tipo": "multiplo", "op": "max", "valor": "2,5", "unidade": ""},
               {"id": "cl_d", "nome": "Payback", "tipo": "prazo", "op": "max", "valor": 18, "unidade": "meses", "periodo": "media_3a"},
               {"id": "cl_e", "nome": "Lojas", "tipo": "numero", "op": "min", "valor": 10, "unidade": "lojas", "periodo": "atual"},
               {"id": "cl_f", "nome": "Auditoria externa", "tipo": "simnao", "op": "igual", "valor": True, "periodo": "inventado"}]
        t = tese.clean({"custom_limits": lim})
        a, b, c, d, e, f = t["custom_limits"]
        self.assertEqual((a["unidade"], a["valor"], a["valor2"], a["periodo"]), ("%", 2.0, 8.0, "ltm"))   # o tipo manda na unidade
        self.assertEqual((c["unidade"], c["valor"]), ("x", 2.5))
        self.assertEqual((f["op"], f["valor"], f["unidade"], f["periodo"]), ("igual", 1.0, "", ""))     # período fora da lista some
        self.assertNotIn("valor2", b)
        self.assertEqual(tese.clean(t), t)
        rot = [tese.rotulo_proprio(x) for x in t["custom_limits"]]
        self.assertEqual(rot, ["Churn entre 2% e 8% (LTM)", "CAC ≤ R$ 400 mil (último ano)", "Dívida ≤ 2,5x",
                               "Payback ≤ 18 meses (média 3 anos)", "Lojas ≥ 10 lojas (hoje)", "Auditoria externa: sim"])
        self.assertEqual(tese.flag_label("cl_a", t), "Churn fora de 2% a 8% (LTM)")
        self.assertEqual(tese.flag_label("cl_f", t), "Auditoria externa: não")
        p = tese.prompt_proprios(t)
        for trecho in ("pontos percentuais (9% = 9", "`valor` em R$ mil", "Período: últimos 12 meses (LTM)", "em vezes",
                       "converta: 2 anos = 24 meses", "`valor` em lojas", "true (sim) ou false (não)", "use o mais próximo e diga qual"):
            self.assertIn(trecho, p)
        sch = tese.schema_proprios(t)
        self.assertEqual(sch["cl_f"]["properties"]["valor"]["type"], ["boolean", "null"])
        self.assertEqual(sch["cl_a"]["properties"]["valor"]["type"], ["number", "null"])

    def test_faixa_e_sim_nao_decididos_pelo_app(self):
        t = tese.clean({"custom_limits": [{"id": "cl_a", "nome": "Churn", "tipo": "pct", "op": "entre", "valor": 2, "valor2": 8},
                                          {"id": "cl_f", "nome": "Auditoria", "tipo": "simnao", "valor": "sim"},
                                          {"id": "cl_g", "nome": "Sócio vende tudo", "tipo": "simnao", "valor": "não"}]})
        casos = [("cl_a", 2, "Y"), ("cl_a", 8, "Y"), ("cl_a", 5.5, "Y"), ("cl_a", 1.9, "N"), ("cl_a", 8.1, "N"), ("cl_a", None, "?"),
                 ("cl_f", True, "Y"), ("cl_f", "sim", "Y"), ("cl_f", False, "N"), ("cl_f", "não", "N"), ("cl_f", None, "?"), ("cl_f", "talvez", "?"),
                 ("cl_g", False, "Y"), ("cl_g", True, "N")]
        for cid, valor, esperado in casos:
            a = {"pass_flags": {}, "scorecard": {cid: {"valor": valor, "justification": "Base [CIM, p. 2]"}}}
            scoring.apply_verdict_rule(a, t)
            self.assertEqual(a["scorecard"][cid]["answer"], esperado, (cid, valor))
        c = t["custom_limits"][1]
        self.assertEqual((tese.fmt_medido(c, 1.0), tese.fmt_medido(c, 0.0), tese.fmt_medido(c, None)), ("Sim", "Não", "—"))

    def test_faixa_e_sim_nao_invalidos(self):
        for ruim, msg in (({"nome": "Churn", "tipo": "pct", "op": "entre", "valor": 8, "valor2": 2}, "maior que o primeiro"),
                          ({"nome": "Churn", "tipo": "pct", "op": "entre", "valor": 2}, "segundo valor"),
                          ({"nome": "Auditoria", "tipo": "simnao", "valor": "talvez"}, "sim ou não")):
            with self.assertRaisesRegex(ValueError, msg):
                tese.clean({"custom_limits": [ruim]})

    def test_limite_antigo_ganha_o_tipo_pela_unidade(self):
        antigos = [({"nome": "A", "valor": 1, "unidade": "%"}, "pct"), ({"nome": "B", "valor": 1, "unidade": "x"}, "multiplo"),
                   ({"nome": "C", "valor": 1, "unidade": "R$ mil"}, "moeda"), ({"nome": "D", "valor": 1, "unidade": "meses"}, "prazo"),
                   ({"nome": "E", "valor": 1, "unidade": "clientes"}, "numero"), ({"nome": "F", "valor": 1, "unidade": ""}, "numero"),
                   ({"nome": "G", "valor": 1, "unidade": "R$ milhões"}, "moeda")]
        tipos = []
        for parte in (antigos[:4], antigos[4:]):                          # no máximo 6 por tese
            tipos += [c["tipo"] for c in tese.clean({"custom_limits": [c for c, _ in parte]})["custom_limits"]]
        self.assertEqual(tipos, [tp for _, tp in antigos])
        g = tese.clean({"custom_limits": [antigos[6][0]]})["custom_limits"][0]
        self.assertEqual(g["unidade"], "R$ milhões")                       # escala digitada antes continua valendo

    def test_sem_limite_proprio_nada_muda(self):
        t = tese.clean(None)
        self.assertEqual(tese.prompt_proprios(t), "")
        self.assertEqual(tese.schema_proprios(t), {})
        self.assertEqual(list(tese.flag_labels(t)), list(tese.FLAGS))
        self.assertNotIn("limite", tese.summary(t))

    def test_prompt_e_schema(self):
        t = _t(custom_limits=[CAC, RET], flags_on={"cl_cac": True})
        p = prompts._criteria_list(t)
        self.assertIn('cl_cac ("CAC ≤ R$ 500")', p)
        self.assertIn("despesas de vendas ÷ clientes novos", p)
        self.assertIn("NUNCA use média do setor", p)
        self.assertIn("`valor` = null", p)
        regra = tese.prompt_rules(t)
        self.assertIn("a tese define 6 deal-breaker(s)", regra)
        self.assertIn("Você NÃO decide o veredito", regra)
        self.assertIn("CAC acima de R$ 500", regra)
        self.assertNotIn("Retenção", regra)                       # desligado não entra na regra
        sch = tese.schema_proprios(t)
        self.assertEqual(sch["cl_cac"]["properties"]["valor"]["type"], ["number", "null"])
        self.assertEqual(sch["cl_cac"]["required"], ["valor", "justification"])
        self.assertNotIn("cl_cac", tese.schema_flags(t)["properties"])   # o veredito usa o número, não uma opinião

    def test_o_app_decide_pelo_numero_e_nao_pela_ia(self):
        casos = [(CAC, 480, "Y"), (CAC, 500, "Y"), (CAC, 500.01, "N"), (RET, 90, "Y"), (RET, 89.9, "N"), (CAC, "480", "Y"),
                 (CAC, None, "?"), (CAC, "não informado", "?"), (CAC, True, "?"), (CAC, float("nan"), "?"), (CAC, "R$ 480 mil", "?")]
        for lim, valor, esperado in casos:
            t = _t(custom_limits=[lim])
            a = {"pass_flags": {}, "scorecard": {lim["id"]: {"answer": "Y" if esperado != "Y" else "N", "valor": valor, "justification": "Base [CIM, p. 2]"}}}
            scoring.apply_verdict_rule(a, t)
            self.assertEqual(a["scorecard"][lim["id"]]["answer"], esperado, (lim["nome"], valor))

    def test_ia_nao_devolve_o_campo_nao_quebra(self):
        t = _t(custom_limits=[CAC])
        for sc in ({}, {"cl_cac": None}, {"cl_cac": True}, {"cl_cac": "lixo"}, None, 3):
            a = {"pass_flags": {}, "scorecard": sc}
            scoring.apply_verdict_rule(a, t)
            self.assertEqual(a["scorecard"]["cl_cac"]["answer"], "?")
            self.assertEqual(a["scorecard"]["cl_cac"]["justification"], "Não informado no material.")

    def test_deal_breaker_conta_so_quando_ligado_e_com_numero(self):
        def veredito(valor, ligado=True, ia_flag=False):
            t = _t(custom_limits=[CAC], flags_on={"cl_cac": ligado}, flags_to_pass=1)
            a = {"pass_flags": {"cl_cac": ia_flag}, "scorecard": {"cl_cac": {"valor": valor, "justification": "x [CIM, p. 1]"}}, "slide3": {"bullets": []}}
            scoring.apply_verdict_rule(a, t)
            return a
        a = veredito(900)
        self.assertEqual(a["verdict"], "")                                                # nunca decide sozinho
        self.assertEqual(a["_meta"]["pass_flags_hit"], ["cl_cac"])
        self.assertIn("CAC acima de R$ 500", a["slide3"]["bullets"][0])
        self.assertEqual(veredito(300)["_meta"]["pass_flags_hit"], [])
        self.assertEqual(veredito(None)["_meta"]["pass_flags_hit"], [])                   # sem o dado não aciona
        self.assertEqual(veredito(900, ligado=False)["_meta"]["pass_flags_hit"], [])      # desligado só informa
        self.assertEqual(veredito(300, ia_flag=True)["_meta"]["pass_flags_hit"], [])      # opinião da IA em pass_flags não conta

    def test_so_o_limite_proprio_ligado_ja_vale(self):
        t = _t(custom_limits=[CAC], flags_on={**{k: False for k in tese.FLAGS}, "cl_cac": True})
        self.assertEqual(tese.active_flags(t), ["cl_cac"])
        self.assertIn("a tese define 1 deal-breaker(s) abaixo", tese.prompt_rules(t))
        self.assertEqual(t["flags_to_pass"], 1)

    def test_scorecard_nao_leva_o_limite_que_iria_para_o_vendedor(self):
        a = {"pass_flags": {}, "scorecard": {"cl_cac": {"valor": None, "justification": "CIM não abre os clientes novos"}}}
        scoring.apply_verdict_rule(a, _t(custom_limits=[CAC]))
        d = a["scorecard"]["cl_cac"]
        self.assertEqual(d["criterio"], "CAC")
        self.assertEqual(d["justification"], "Não informado no material: CIM não abre os clientes novos")
        from app import qa
        self.assertNotIn("500", qa._brief(a))                     # o Q&A não recebe _meta, onde fica a tese

    def test_tese_guardada_no_relatorio_vale_na_recontagem(self):
        t = _t(custom_limits=[CAC], flags_on={"cl_cac": True}, flags_to_pass=1)
        b = {"pass_flags": {}, "scorecard": {"cl_cac": {"valor": 900}}, "_meta": {"tese": t}}
        scoring.apply_verdict_rule(b)
        self.assertEqual((b["verdict"], b["_meta"]["pass_flags_hit"]), ("", ["cl_cac"]))

    def test_perfil_e_resumo(self):
        self.assertEqual(tese.preset("private_equity")["custom_limits"], [])
        self.assertIn("1 critério próprio", tese.summary(_t(custom_limits=[CAC])))
        self.assertIn("2 critérios próprios", tese.summary(_t(custom_limits=[CAC, RET])))
        self.assertFalse(tese.is_default(_t(custom_limits=[CAC])))


class TestSalvarLimitesProprios(unittest.TestCase):
    def setUp(self):
        self._old = config.CONFIG_PATH
        config.CONFIG_PATH = Path(tempfile.mkdtemp(prefix="sfa_tese_")) / "config.json"

    def tearDown(self):
        config.CONFIG_PATH = self._old

    def test_salva_e_a_analise_seguinte_pede_o_dado(self):
        tese.save({"custom_limits": [CAC], "flags_on": {"cl_cac": True}})
        self.assertEqual(tese.current()["custom_limits"][0]["id"], "cl_cac")
        self.assertIn('cl_cac ("CAC ≤ R$ 500")', prompts.get_system_prompt())
        sc = prompts.build_schema()["properties"]["scorecard"]
        self.assertIn("cl_cac", sc["required"])
        self.assertIn("valor", sc["properties"]["cl_cac"]["properties"])
        self.assertEqual(len(sc["required"]), 21)


class TestPowerPoint(unittest.TestCase):
    def test_rotulo_quebrado_em_varios_pedacos(self):
        from pptx import Presentation
        from pptx.util import Inches
        prs = Presentation()
        s = prs.slides.add_slide(prs.slide_layouts[6])
        tf = s.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame
        p = tf.paragraphs[0]
        for part in ("EBITDA ", "margin > ", "15%"):
            r = p.add_run(); r.text = part
        tese.relabel(prs, _t(margin_min=18))
        self.assertEqual(tf.text, "EBITDA margin > 18%")


if __name__ == "__main__":
    unittest.main()


class TestVariasTeses(unittest.TestCase):
    """Várias teses com nome (Tese de SaaS, Tese de Indústria...): a ativa vale no app todo; uma análise pode usar outra."""
    def setUp(self):                              # config temporário: nunca toca o config real do usuário
        self._old = config.CONFIG_PATH
        config.CONFIG_PATH = Path(tempfile.mkdtemp(prefix="sfa_teses_")) / "config.json"

    def tearDown(self):
        config.CONFIG_PATH = self._old

    def test_quem_tinha_uma_tese_ganha_a_lista_com_ela(self):
        config.save_config({"tese": tese.clean({**tese.preset("private_equity")})})
        ls = tese.lista()
        self.assertEqual([x["nome"] for x in ls["teses"]], ["Tese principal"])
        self.assertEqual(ls["ativa"], "t_principal")
        self.assertEqual(tese.get(None)["ev_max_mm"], 500)

    def test_criar_editar_ativar_e_excluir(self):
        saas = tese.nova("Tese de SaaS", "t_principal")                   # começa como cópia da aberta
        tese.save({**tese.get(saas), "recurring_min": 80, "margin_min": 10}, saas)
        self.assertEqual(tese.current()["recurring_min"], 60)               # editar outra tese não muda a ativa
        tese.ativar(saas)
        self.assertEqual((tese.current()["recurring_min"], tese.current()["nome"]), (80, "Tese de SaaS"))
        self.assertTrue(tese.summary().startswith("Tese de SaaS (Search fund) · "))
        ind = tese.nova("Tese de Indústria")
        tese.renomear(ind, "  Indústria   B2B ")
        self.assertEqual([x["nome"] for x in tese.lista()["teses"]], ["Tese principal", "Tese de SaaS", "Indústria B2B"])
        tese.excluir(saas)                                                  # a ativa saiu: a primeira assume
        self.assertEqual(tese.lista()["ativa"], "t_principal")
        self.assertEqual(tese.current()["recurring_min"], 60)
        tese.excluir(ind)
        with self.assertRaises(ValueError):
            tese.excluir("t_principal")                                     # fica pelo menos uma
        with self.assertRaises(ValueError):
            tese.nova("   ")                                                # precisa de nome

    def test_analise_com_outra_tese_sem_mudar_a_ativa(self):
        saas = tese.nova("Tese de SaaS")
        tese.save({**tese.get(saas), "margin_min": 25}, saas)
        with tese.usando(tese.get(saas)):
            self.assertEqual(tese.current()["margin_min"], 25)              # a análise lê a tese escolhida
            self.assertIn("margem EBITDA < 25%", prompts.get_system_prompt())
        self.assertEqual(tese.current()["margin_min"], 15)                  # fora dela, vale a ativa
        self.assertFalse(tese.is_default(tese.get(saas)))
        self.assertTrue(tese.is_default(tese.clean({"nome": "Só o nome"})))  # nome não conta como mudança de limite

    def test_analise_recebe_a_tese_escolhida_na_tela(self):
        from unittest import mock
        from fastapi.testclient import TestClient
        from app import jobs, main
        saas = tese.nova("Tese de SaaS")
        with mock.patch.object(main, "_ai_gate", lambda kind: None), \
                mock.patch.object(config, "UPLOADS_DIR", Path(tempfile.mkdtemp(prefix="sfa_up_"))), \
                mock.patch.object(jobs, "create_job", return_value="j1") as cj:
            r = TestClient(main.app).post("/api/analyze", data={"tese_id": saas},
                                          files=[("files", ("a.pdf", b"%PDF-1.4", "application/pdf"))])
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(cj.call_args.kwargs["tese_t"]["nome"], "Tese de SaaS")
            TestClient(main.app).post("/api/analyze", files=[("files", ("a.pdf", b"%PDF-1.4", "application/pdf"))])
            self.assertIsNone(cj.call_args.kwargs["tese_t"])                 # sem escolha: vale a em uso
