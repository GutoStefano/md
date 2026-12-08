"""Relatório da Análise em PDF: paisagem, um só tamanho de corpo, nada cortado, fontes visíveis. Sem IA."""
import contextlib
import json
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from app import config, deck_pdf, fontes, jobs, marca, report, scoring, tese


def analise(itens=4, texto="Margem de 18,8% com confirmação de contrato"):
    def L(s, tag="[CIM, p. 3]"):
        return [f"{texto} {s} {i}. {tag}" for i in range(itens)]
    return {
        "company_name": "Alfa Serviços (fictícia)", "date": "05/11/2026", "verdict": "FURTHER EXPLORE",
        "business_description": "A Alfa presta serviços recorrentes para indústrias. [CIM, p. 2]",
        "scorecard": {"leverage": {"answer": "N"}, "low_capex": {"answer": "Y"}},
        "financial_metrics": {"gross_margin": "41% em 2025 [Planilha, aba DRE]"},
        "slide2": {"key_considerations": L("consideração"), "questions": [f"Pergunta {i}?" for i in range(itens)]},
        "slide3": {"bullets": L("veredito", "[Análise]")},
        "fontes_web": [{"id": "F1", "nome": "IBGE", "titulo": "Pesquisa Anual de Serviços", "url": "https://ibge.gov.br/pas", "ano": "2023"},
                       {"id": "F2", "nome": "Revista do Setor", "titulo": "Sem confirmação", "url": "https://inventado.com/x"}],
        "pim": {
            "investment_thesis": L("tese"), "risks": L("risco"), "products_services": L("produto"), "business_model": L("modelo"),
            "market": {k: L(k, "[F1]") for k in ("market_definition", "value_chain", "industry_dynamics", "market_size",
                                                 "market_drivers", "growth_potential", "regulatory_landscape")},
            "customers": {k: L(k) for k in ("customer_segmentation", "revenue_concentration", "kyc", "churn",
                                            "revenue_recurrence", "key_account_profiles", "channel_assessment")},
            "competition": {"dynamics": L("dinâmica", "[F2]"), "positioning": L("posição"),
                            "profiles": [{"name": f"Player {i}", "points": L("perfil")} for i in range(4)]},
            "operations": L("operação"), "suppliers": L("fornecedor"), "team": L("time"), "regulatory": L("norma"),
            "growth": L("crescimento"), "exit": L("saída"),
        },
        "_meta": {"project": "Projeto Alfa", "ev_multiple": 6.0, "kind": "scorecard", "src_files": ["CIM_Alfa.pdf", "Modelo.xlsx"],
                  "web_resultados": [{"url": "https://www.ibge.gov.br/pas/"}]},
    }


LIMITES = [{"id": "cl_cac", "nome": "CAC", "op": "max", "valor": 500, "unidade": "R$"},
           {"id": "cl_ret", "nome": "Retenção", "op": "min", "valor": 90, "unidade": "%"},
           {"id": "cl_nps", "nome": "NPS", "op": "min", "valor": 50, "unidade": ""}]


def analise_com_limites(nome=None, base=None):
    """Passa pelo mesmo caminho da análise real: a IA traz os números e o app decide e confere a fonte."""
    lim = [dict(c) for c in LIMITES]
    if nome:
        lim[0]["nome"] = nome
    a = base or analise()
    a["scorecard"].update({"cl_cac": {"valor": 480, "justification": "Em 2025, despesas comerciais ÷ clientes novos. [CIM, p. 12]"},
                           "cl_ret": {"valor": 85, "justification": "Retenção de clientes em 2025. [Planilha, aba KPIs]"},
                           "cl_nps": {"valor": None, "justification": "o CIM não traz pesquisa de satisfação"}})
    scoring.apply_verdict_rule(a, tese.clean({"custom_limits": lim}))
    return a


class TestDados(unittest.TestCase):
    def test_ordem_das_paginas_igual_ao_relatorio_atual(self):
        d = deck_pdf.montar_dados(analise())
        titulos = [s.get("titulo", "capa") for s in d["secoes"]]
        self.assertEqual(titulos[:7], ["I. Company Scorecard", "I. Scorecard Rationale", "II. Considerations & Questions",
                                       "III. Investment Perspective", "capa", "1. Investment Thesis", "2. Financials"])
        self.assertEqual(titulos[-3:], ["14. Exit Strategies", "15. Sources", "16. Methodology"])
        self.assertEqual(len(titulos), 23)

    def test_multiplo_e_o_da_analise_nao_o_da_configuracao(self):
        with mock.patch.object(config, "ev_multiple", return_value=9.0):
            txt = json.dumps(deck_pdf.montar_dados(analise()), ensure_ascii=False)
        self.assertIn("@6x", txt)
        self.assertNotIn("@9x", txt)

    def test_analise_antiga_sem_multiplo_fica_em_5x(self):
        a = analise()
        del a["_meta"]["ev_multiple"]
        self.assertIn("@5x", json.dumps(deck_pdf.montar_dados(a), ensure_ascii=False))

    def test_todos_os_concorrentes_entram(self):
        d = deck_pdf.montar_dados(analise())
        comp = next(s for s in d["secoes"] if s.get("titulo") == "8. Competition")
        self.assertEqual(sum(len(l["cel"]) for l in comp["linhas"] if l.get("painel")), 4)

    def test_analise_antiga_sem_fontes_nao_ganha_pagina_de_fontes(self):
        a = analise()
        a.pop("fontes_web")
        a["_meta"].pop("src_files")
        self.assertNotIn("15. Sources", [s.get("titulo") for s in deck_pdf.montar_dados(a)["secoes"]])

    def test_link_nao_confirmado_nao_vira_clicavel(self):
        a = analise()
        fontes.aplicar(a)
        m = deck_pdf.montar_dados(a)["fontes"]
        self.assertEqual(m["F1"], {"rot": "IBGE, 2023", "url": "https://ibge.gov.br/pas"})
        self.assertEqual(m["F2"], {"rot": "Revista do Setor", "url": ""})

    def test_campos_malformados_nao_quebram(self):
        d = deck_pdf.montar_dados({"pim": "lixo", "slide2": None, "scorecard": 3})
        self.assertEqual(d["secoes"][0]["titulo"], "I. Company Scorecard")

    def test_limite_proprio_entra_depois_do_scorecard_com_numero_e_fonte(self):
        a = analise_com_limites()
        ln = deck_pdf.montar_dados(a)["secoes"][0]["linhas"]
        self.assertEqual([x["bloco"] for x in ln[:2]], ["sc", "desc"])
        cac, ret, nps = ln[2:5]
        self.assertEqual((cac["rot"], cac["val"], cac["op"], cac["prim"], cac["quebra"]), ("CAC ≤ R$ 500", "R$ 480", 0, True, True))
        self.assertIn("[CIM, p. 12]", cac["txt"])
        self.assertEqual((ret["rot"], ret["val"], ret["op"], ret["prim"], ret["quebra"]), ("Retenção ≥ 90%", "85%", 1, False, False))
        self.assertEqual((nps["val"], nps["op"]), ("—", 2))
        self.assertIn("Não informado no material", nps["txt"])

    def test_faixa_e_sim_nao_no_relatorio(self):
        a = analise()
        a["scorecard"].update({"cl_ch": {"valor": 9.5, "justification": "Churn LTM até set/2025. [Planilha, aba KPIs]"},
                               "cl_au": {"valor": True, "justification": "Balanço auditado por empresa independente. [CIM, p. 30]"},
                               "cl_cx": {"valor": "não", "justification": "Sem certificação. [CIM, p. 31]"}})
        scoring.apply_verdict_rule(a, tese.clean({"custom_limits": [
            {"id": "cl_ch", "nome": "Churn", "tipo": "pct", "op": "entre", "valor": 2, "valor2": 8, "periodo": "ltm"},
            {"id": "cl_au", "nome": "Auditoria externa", "tipo": "simnao", "valor": True},
            {"id": "cl_cx", "nome": "Certificação ISO", "tipo": "simnao", "valor": True}]}))
        ch, au, cx = deck_pdf.montar_dados(a)["secoes"][0]["linhas"][2:5]
        self.assertEqual((ch["rot"], ch["val"], ch["op"]), ("Churn entre 2% e 8% (LTM)", "9,5%", 1))
        self.assertEqual((au["rot"], au["val"], au["op"]), ("Auditoria externa: sim", "Sim", 0))
        self.assertEqual((cx["val"], cx["op"]), ("Não", 1))

    def test_item_sem_fonte_e_cobrado_e_item_sem_dado_nao(self):
        a = analise_com_limites()
        a["scorecard"]["cl_ret"]["justification"] = "85% em 2025"
        fontes.aplicar(a)
        self.assertTrue(a["scorecard"]["cl_ret"]["justification"].endswith("[Fonte não indicada]"))
        self.assertNotIn("[Fonte não indicada]", a["scorecard"]["cl_cac"]["justification"])
        self.assertNotIn("[Fonte não indicada]", a["scorecard"]["cl_nps"]["justification"])

    def test_relatorio_antigo_nao_herda_os_limites_de_hoje(self):
        hoje = tese.clean({"custom_limits": LIMITES})
        with mock.patch.object(tese, "current", return_value=hoje):
            ln = deck_pdf.montar_dados(analise())["secoes"][0]["linhas"]     # sem _meta.tese
            self.assertEqual([x["bloco"] for x in ln], ["sc", "desc"])
            a = analise()
            a["_meta"]["tese"] = tese.clean(None)                            # tese da época, sem limites
            self.assertEqual(len(deck_pdf.montar_dados(a)["secoes"][0]["linhas"]), 2)

    def test_nome_com_codigo_nao_abre_tag_na_pagina(self):
        a = analise_com_limites(nome="<img src=x onerror=alert(1)>")
        html = deck_pdf._html(deck_pdf.montar_dados(a))
        dados = html.split('id="dados">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<img", dados)
        self.assertIn("\\u003cimg", dados)


@unittest.skipUnless(report._browser_candidates(), "precisa do Edge ou do Chrome")
class TestPdfLimitesProprios(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def test_tabela_sai_no_pdf_com_numero_fonte_e_lacuna(self):
        a = analise_com_limites()
        fontes.aplicar(a)
        pdf = self.d / "Alfa.pdf"
        res = deck_pdf.fill(json.loads(json.dumps(a)), pdf)          # como vem do arquivo salvo, igual ao regerar sem IA
        self.assertTrue(res["pdf_ok"])
        from pypdf import PdfReader
        paginas = [(p.extract_text() or "") for p in PdfReader(str(pdf)).pages]
        self.assertNotIn("Fund Criteria", paginas[0])                # a primeira página do scorecard continua igual
        self.assertIn("I. Company Scorecard (cont.)", paginas[1])
        for trecho in ("Fund Criteria", "CAC ≤ R$ 500", "R$ 480", "[CIM, p. 12]", "Retenção ≥ 90%", "85%", "[Planilha, aba KPIs]", "NPS ≥ 50", "Não informado no material"):
            self.assertIn(trecho, paginas[1])

    def test_seis_limites_longos_nao_cortam_nem_encolhem(self):
        lim = [{"id": f"cl_l{i}", "nome": f"Critério do fundo com nome grande {i}", "op": "max", "valor": 1500000 + i, "unidade": "R$ mil"} for i in range(6)]
        a = analise()
        a["scorecard"].update({c["id"]: {"valor": 1200000, "justification": ("Base do número, com detalhes do cálculo feito sobre a planilha enviada. " * 7)[:490] + " [CIM, p. 12]"} for c in lim})
        scoring.apply_verdict_rule(a, tese.clean({"custom_limits": lim}))
        fontes.aplicar(a)
        _pp, info = deck_pdf.renderizar(deck_pdf.montar_dados(a), self.d, "longos", teste=True)
        self.assertEqual(info["estouros"], [])
        self.assertEqual(info["titulos"][:3], ["I. Company Scorecard", "I. Company Scorecard (cont.)", "I. Company Scorecard (cont.)"])


@unittest.skipUnless(report._browser_candidates(), "precisa do Edge ou do Chrome")
class TestPdf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        a = analise()
        fontes.aplicar(a)
        cls.a = a
        cls.pdf = cls.d / "Alfa_20261105_100000.pdf"
        cls.res = deck_pdf.fill(json.loads(json.dumps(a)), cls.pdf)
        from pypdf import PdfReader
        cls.r = PdfReader(str(cls.pdf))
        cls.texto = "\n".join((p.extract_text() or "") for p in cls.r.pages)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_todas_as_paginas_em_paisagem_16_9(self):
        self.assertTrue(self.res["pdf_ok"])
        self.assertEqual(self.res["paginas"], len(self.r.pages))
        for p in self.r.pages:
            self.assertAlmostEqual(float(p.mediabox.width), 960, delta=1)
            self.assertAlmostEqual(float(p.mediabox.height), 540, delta=1)

    def test_fonte_vai_dentro_do_pdf_e_e_a_archivo(self):
        vistas = {}
        for p in self.r.pages:
            fs = (p.get("/Resources") or {}).get("/Font") or {}
            for k in fs:
                o = fs[k].get_object()
                vistas[str(o.get("/BaseFont"))] = str(o.get("/Subtype"))
        self.assertTrue(vistas)
        self.assertTrue(all("Archivo" in n for n in vistas), vistas)
        self.assertNotIn("/Type3", vistas.values())

    def test_fontes_aparecem_com_nome_e_link_so_quando_confirmado(self):
        self.assertIn("[IBGE, 2023]", self.texto)
        self.assertIn("[CIM, p. 3]", self.texto)
        self.assertIn("[Análise]", self.texto)
        self.assertNotIn("[F1]", self.texto)
        self.assertIn("Documents Reviewed", self.texto)
        self.assertIn("CIM_Alfa.pdf", self.texto)
        self.assertIn("Link não confirmado", self.texto)
        links = []
        for p in self.r.pages:
            for an in (p.get("/Annots") or []):
                acao = an.get_object().get("/A")
                if acao and acao.get_object().get("/URI"):
                    links.append(str(acao.get_object()["/URI"]))
        self.assertIn("https://ibge.gov.br/pas", links)
        self.assertFalse([l for l in links if "inventado" in l])

    def test_texto_busca_e_copia_sem_ligadura(self):
        self.assertNotIn("ﬁ", self.texto)
        self.assertIn("confirmação", self.texto)

    def test_propriedades_e_marca(self):
        m = self.r.metadata
        self.assertEqual(m.get("/Author"), "MergeDesk")
        self.assertEqual(m.get("/Producer"), "MergeDesk")
        self.assertIn("Alfa Serviços", m.get("/Title"))
        destino = self.d / "marcado.pdf"
        with mock.patch.object(marca, "ref", return_value="SFA1-ABCDEF123456-A1B2C3-2610210930"):
            deck_pdf.fill(json.loads(json.dumps(self.a)), destino)
        self.assertEqual(marca.read(destino), "SFA1-ABCDEF123456-A1B2C3-2610210930")

    def test_nome_antigo_nao_aparece(self):
        self.assertFalse(re.search(r"SF ?Analy[sz]er|sfanalyser|Batis", self.texto + str(self.r.metadata), re.I))

    def test_texto_longo_vai_para_continuacao_sem_cortar_nem_encolher(self):
        a = analise(itens=30)
        fontes.aplicar(a)
        pp, info = deck_pdf.renderizar(deck_pdf.montar_dados(a), self.d / "longo", "l", teste=True)
        self.assertIsNotNone(pp)
        self.assertEqual(info["estouros"], [])
        self.assertEqual(info["paginas"], info["paginas_pdf"])
        self.assertEqual(info["tamanhos"], ["16px"])
        self.assertGreater(info["paginas"], 30)
        self.assertTrue(info["fonte"])
        self.assertTrue(any(t.endswith("(cont.)") for t in info["titulos"]))
        from pypdf import PdfReader
        texto = re.sub(r"\s+", "", "".join((p.extract_text() or "") for p in PdfReader(str(pp)).pages))
        for i in range(30):
            self.assertIn(re.sub(r"\s+", "", f"tese {i}. [CIM, p. 3]"), texto)

    def test_texto_malicioso_do_cim_vira_texto_e_nao_codigo(self):
        mal = ("</script><script>document.body.innerHTML='INVADIDO'</script><img src=x onerror=alert(1)> "
               "<!--<script> <b>negrito</b> [CIM]")
        a = analise()
        a["pim"]["risks"] = [mal]
        a["business_description"] = mal
        a["company_name"] = "Alfa <!--<script>"
        a["fontes_web"] = [{"id": "F1", "nome": "</script>", "titulo": "<img src=x>", "url": "javascript:alert(1)", "confirmada": True}]
        d = deck_pdf.montar_dados(a)
        self.assertEqual(d["fontes"]["F1"]["url"], "")
        html = deck_pdf._html(d)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("<!--<script", html.split('id="dados">', 1)[1].split("</script>", 1)[0])
        pp, info = deck_pdf.renderizar(d, self.d / "mal", "m", teste=True)
        self.assertIsNotNone(pp)
        self.assertEqual(info["estouros"], [])
        self.assertGreaterEqual(info["paginas"], 20, "a página montou inteira, sem o texto quebrar o layout")
        from pypdf import PdfReader
        texto = "".join((p.extract_text() or "") for p in PdfReader(str(pp)).pages)
        self.assertIn("onerror=alert(1)", re.sub(r"\s+", "", texto))
        self.assertIn("<b>negrito</b>", texto)

    def test_item_gigante_e_dividido_sem_cortar(self):
        a = analise(itens=1, texto="palavra " * 1500)
        pp, info = deck_pdf.renderizar(deck_pdf.montar_dados(a), self.d / "giga", "g", teste=True)
        self.assertIsNotNone(pp)
        self.assertEqual(info["estouros"], [])


class ProcessoFalso:
    """Navegador simulado: encerra na hora e grava o arquivo depois de `atraso` segundos (None = não grava)."""
    chamadas = 0
    roteiro = []

    def __init__(self, cmd, **_kw):
        pdf = next(c.split("=", 1)[1] for c in cmd if c.startswith("--print-to-pdf="))
        atraso = ProcessoFalso.roteiro[ProcessoFalso.chamadas]
        ProcessoFalso.chamadas += 1
        self.returncode = 0
        if atraso is not None:
            threading.Timer(atraso, lambda: Path(pdf).write_bytes(b"%PDF" + b"x" * 5000)).start()

    def poll(self):
        return 0


class TestImpressao(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.html, self.pdf = self.d / "a.html", self.d / "a.pdf"
        self.html.write_text("<html></html>", encoding="utf-8")
        ProcessoFalso.chamadas = 0
        self.pc = [mock.patch.object(deck_pdf.subprocess, "Popen", ProcessoFalso), mock.patch.object(deck_pdf, "ESPERA_APOS_SAIR", 1.5),
                   mock.patch.object(report, "_browser_candidates", return_value=["navegador.exe"]), mock.patch.object(config, "OUTPUTS_DIR", self.d)]
        for p in self.pc:
            p.start()

    def tearDown(self):
        for p in self.pc:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def test_navegador_encerra_antes_de_gravar_e_o_pdf_vale(self):
        ProcessoFalso.roteiro = [0.5]
        self.assertTrue(deck_pdf._imprimir(self.html, self.pdf))
        self.assertEqual(ProcessoFalso.chamadas, 1)

    def test_segunda_tentativa_salva_a_impressao(self):
        ProcessoFalso.roteiro = [None, 0.1]
        self.assertTrue(deck_pdf._imprimir(self.html, self.pdf))
        self.assertEqual(ProcessoFalso.chamadas, 2)
        self.assertIn("encerrou com código 0", (self.d / "_last_run.log").read_text(encoding="utf-8"))

    def test_desiste_depois_de_duas_falhas(self):
        ProcessoFalso.roteiro = [None, None]
        self.assertFalse(deck_pdf._imprimir(self.html, self.pdf))
        self.assertEqual(ProcessoFalso.chamadas, 2)


class TestSemNavegador(unittest.TestCase):
    def test_salva_html_e_avisa(self):
        d = Path(tempfile.mkdtemp())
        try:
            with mock.patch.object(deck_pdf, "_imprimir", return_value=False):
                res = deck_pdf.fill(analise(), d / "x.pdf")
            self.assertFalse(res["pdf_ok"])
            self.assertEqual(res["output"], "x.html")
            self.assertTrue((d / "x.html").exists())
            self.assertFalse((d / "x.pdf").exists())
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestFluxoDaAnalise(unittest.TestCase):
    """A tarefa inteira, com a IA substituída: o que sai dela é PDF + dados, com as fontes conferidas."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.pc = [mock.patch.object(config, "OUTPUTS_DIR", self.d), mock.patch.object(config, "mirror_outputs"),
                   mock.patch.object(jobs.ai, "session", return_value=contextlib.nullcontext())]
        for p in self.pc:
            p.start()

    def tearDown(self):
        for p in self.pc:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def _rodar(self, imprime=True):
        a = analise()
        a["pim"]["risks"].append("Risco sem origem")
        jid = "t1"
        jobs._JOBS[jid] = {"id": jid, "status": "queued", "project": "Projeto Alfa"}
        with mock.patch("app.analyze.analyze", return_value=a), \
                mock.patch.object(deck_pdf, "_imprimir", wraps=deck_pdf._imprimir if imprime else (lambda *x, **k: False)):
            jobs._run(jid, str(self.d), ["cim.pdf"], "Projeto Alfa")
        return jobs._JOBS.pop(jid)

    @unittest.skipUnless(report._browser_candidates(), "precisa do Edge ou do Chrome")
    def test_entrega_pdf_e_avisa_o_que_conferir(self):
        j = self._rodar()
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertTrue(j["output"].endswith(".pdf"))
        self.assertTrue((self.d / j["output"]).exists())
        self.assertFalse(list(self.d.glob("*.pptx")))
        self.assertFalse(list(self.d.glob("*.html")), "o HTML temporário não fica na pasta")
        self.assertIn("1 item sem fonte", j["detail"])
        self.assertIn("1 link não confirmado", j["detail"])
        d = json.loads((self.d / j["json"]).read_text(encoding="utf-8"))
        self.assertEqual(d["_meta"]["kind"], "scorecard")
        self.assertEqual(d["_meta"]["fontes"]["sem_fonte"], 1)
        self.assertEqual(d["pim"]["risks"][-1], "Risco sem origem [Fonte não indicada]")

    def test_sem_navegador_entrega_html_e_guarda_os_dados(self):
        j = self._rodar(imprime=False)
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertTrue(j["output"].endswith(".html"))
        self.assertIn("PDF indisponível", j["detail"])
        self.assertTrue((self.d / j["json"]).exists())


class TestHistorico(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.pc = [mock.patch.object(config, "output_dirs", return_value=[self.d]),
                   mock.patch.object(config, "OUTPUTS_DIR", self.d), mock.patch.object(config, "ensure_dirs")]
        for p in self.pc:
            p.start()

    def tearDown(self):
        for p in self.pc:
            p.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def _arq(self, nome):
        (self.d / nome).write_bytes(b"x" * 2048)

    def test_pdf_substitui_o_powerpoint_da_mesma_analise(self):
        for n in ("A_20261105_100000.pptx", "A_20261105_100000.pdf", "B_20261105_100000.pptx"):
            self._arq(n)
        files = sorted(i["file"] for i in jobs.history())
        self.assertEqual(files, ["A_20261105_100000.pdf", "B_20261105_100000.pptx"])

    def test_html_de_reserva_aparece_so_sem_pdf(self):
        for n in ("A_20261105_100000.html", "A_20261105_100000.pdf", "C_20261105_100000.html"):
            self._arq(n)
        files = sorted(i["file"] for i in jobs.history())
        self.assertEqual(files, ["A_20261105_100000.pdf", "C_20261105_100000.html"])

    @unittest.skipUnless(report._browser_candidates(), "precisa do Edge ou do Chrome")
    def test_gerar_pdf_de_analise_antiga(self):
        a = analise()
        del a["_meta"]["kind"]
        jp = self.d / "A_20261105_100000.json"
        jp.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
        self._arq("A_20261105_100000.pptx")
        with mock.patch.object(config, "mirror_outputs") as mir:
            res = deck_pdf.gerar_de_json(jp)
        self.assertTrue(res["pdf_ok"])
        mir.assert_called_once_with("A", "20261105_100000")
        self.assertTrue((self.d / "A_20261105_100000.pdf").exists())
        self.assertEqual(json.loads(jp.read_text(encoding="utf-8"))["_meta"]["kind"], "scorecard")
        itens = jobs.history()
        self.assertEqual([i["file"] for i in itens], ["A_20261105_100000.pdf"])
        self.assertEqual(itens[0]["kind"], "scorecard")


if __name__ == "__main__":
    unittest.main()
