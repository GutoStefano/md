"""Modelo dos relatórios em PowerPoint editável (app/modelo_pptx.py): o app monta, o cliente edita e salva, o app relê.
As edições do cliente são simuladas com o python-pptx (as mesmas caixas e propriedades que o PowerPoint grava)."""
import base64
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lxml import etree
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches

from app import main, modelo, modelo_pptx

NAVY, GOLD = "#0B2545", "#C9A227"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def png(cor=(11, 37, 69, 255), w=600, h=160, margem=20) -> bytes:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((margem, margem, w - margem, h - margem), fill=cor)
    o = io.BytesIO()
    im.save(o, "PNG")
    return o.getvalue()


def asset(tipo, b):
    return modelo.preparar_arquivo(tipo, "x.png", base64.b64encode(b).decode())


def formas(slide):
    return {sh.name: sh for sh in slide.shapes}


def trocar_imagem(slide, nome, b):
    """Como o "Alterar imagem" do PowerPoint: a caixa continua com o mesmo nome e lugar, a imagem muda."""
    velho = formas(slide)[nome]
    x, y, h = velho.left, velho.top, velho.height
    velho._element.getparent().remove(velho._element)
    novo = slide.shapes.add_picture(io.BytesIO(b), x, y, height=h)
    novo.name = nome


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="batis_ppt_"))
        for alvo, nome, valor in ((modelo_pptx, "EDITAVEL", self.d / "editavel"),
                                  (modelo_pptx, "powerpoint_disponivel", lambda: False)):   # nunca abre o PowerPoint de verdade
            p = mock.patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.d, True)

    def editar(self, fn):
        """Abre o PowerPoint gerado, aplica a edição do cliente e salva por cima (como o Ctrl+S)."""
        prs = Presentation(str(modelo_pptx.caminho()))
        fn(prs)
        prs.save(str(modelo_pptx.caminho()))


class IdaEVolta(Base):
    def test_sem_mexer_volta_o_mesmo_modelo(self):
        m = modelo.limpar({"nome": "Atlas Capital", "cor_principal": NAVY, "cor_destaque": GOLD, "fonte": "georgia",
                           "titulo_analise": "Memorando de Investimento", "aviso": "Uso interno", "logo": asset("logo", png())})
        p = modelo_pptx.gerar(m)
        self.assertTrue(p.is_file())
        prs = Presentation(str(p))
        self.assertEqual(len(prs.slides), 6)
        self.assertAlmostEqual(prs.slide_width / 914400, 13.333, places=2)
        sl = list(prs.slides)
        self.assertEqual([modelo_pptx._achar(sl, n) for n in (modelo_pptx.A4_MOLDURA, modelo_pptx.A4_INT, modelo_pptx.A4_INV)],
                         [2, 3, 4])                                    # capa dos estudos, páginas A4, capa investidores
        for nome in ("MD_A4P_Area", "MD_A4P_Titulo", "MD_A4P_Faixa", "MD_A4P_Tabela_Cabecalho", "MD_A4P_Citacao",
                     "MD_A4P_Indicador", "MD_A4P_Rodape", "MD_A4P_Numero"):
            self.assertIn(nome, formas(prs.slides[3]))
        self.assertIn("MD_A4_Tipo", formas(prs.slides[4]))
        for nome in ("MD_Capa_Fundo", "MD_Logo_Capa", "MD_Titulo", "MD_Aviso"):
            self.assertIn(nome, formas(prs.slides[0]))
        for nome in ("MD_Titulo_Pagina", "MD_Destaque", "MD_Logo_Pagina", "MD_Nome_Fundo", "MD_Area_Conteudo", "MD_Numero"):
            self.assertIn(nome, formas(prs.slides[1]))
        for nome in ("MD_Pagina_A4", "MD_A4_Tipo", "MD_A4_Titulo", "MD_A4_Subtitulo", "MD_A4_Data"):
            self.assertIn(nome, formas(prs.slides[2]))
        campos, avisos = modelo_pptx.ler()
        self.assertEqual((campos["cor_principal"], campos["cor_destaque"], campos["estilo_capa"]), (NAVY, GOLD, "escura"))
        self.assertEqual((campos["titulo_analise"], campos["aviso"], campos["nome"]), ("Memorando de Investimento", "Uso interno", "Atlas Capital"))
        self.assertEqual(campos["fonte"], "georgia")
        self.assertEqual(campos["logo"]["mime"], "image/png")
        self.assertIsNone(campos["ppt"])                                   # sem PowerPoint aqui: sem desenho livre
        self.assertTrue(any("PowerPoint instalado" in a for a in avisos))
        modelo.limpar({**m, **campos})                                  # o rascunho passa na validação do salvar

    def test_modelo_padrao_vem_com_a_vaga_do_logo_e_ela_nao_vira_logo(self):
        modelo_pptx.gerar({})
        campos, _ = modelo_pptx.ler()
        self.assertNotIn("logo", campos)
        self.assertNotIn("logo_claro", campos)
        self.assertEqual(campos["nome"], "")
        self.assertEqual(campos["cor_principal"], modelo.PADRAO["cor_principal"])

    def test_rascunho_incompleto_ainda_gera(self):
        p = modelo_pptx.gerar({"fonte": "propria", "nome": "Atlas", "cor_principal": "lixo"})
        self.assertTrue(p.is_file())

    def test_arte_da_capa_vai_e_volta(self):
        arte = Image.new("RGB", (1920, 1080), (20, 30, 60))
        o = io.BytesIO()
        arte.save(o, "PNG")
        modelo_pptx.gerar(modelo.limpar({"capa_analise": modelo.preparar_arquivo("capa_analise", "c.png", base64.b64encode(o.getvalue()).decode())}))
        self.assertNotIn("MD_Logo_Capa", formas(Presentation(str(modelo_pptx.caminho())).slides[0]))
        campos, _ = modelo_pptx.ler()
        self.assertEqual(campos["capa_analise"]["mime"], "image/jpeg")


class EdicoesDoCliente(Base):
    def test_cores_textos_logo_e_fonte_trocados(self):
        modelo_pptx.gerar({})
        logo_escuro, logo_branco = png((90, 30, 60, 255)), png((255, 255, 255, 255))

        def edicao(prs):
            s1, s2 = prs.slides[0], prs.slides[1]
            f1, f2 = formas(s1), formas(s2)
            f1["MD_Capa_Fundo"].fill.fore_color.rgb = RGBColor.from_string("5A1E3C")
            f2["MD_Destaque"].fill.fore_color.rgb = RGBColor.from_string("D98C3A")
            r = f1["MD_Titulo"].text_frame.paragraphs[0].runs[0]
            r.text, r.font.name = "Memorando de Investimento", "Times New Roman"
            f1["MD_Aviso"].text_frame.paragraphs[0].runs[0].text = "Estritamente confidencial"
            f2["MD_Nome_Fundo"].text_frame.paragraphs[0].runs[0].text = "Fundo Exemplo Vinho"
            trocar_imagem(s1, "MD_Logo_Capa", logo_branco)
            trocar_imagem(s2, "MD_Logo_Pagina", logo_escuro)
        self.editar(edicao)
        campos, _ = modelo_pptx.ler()
        self.assertEqual((campos["cor_principal"], campos["cor_destaque"]), ("#5A1E3C", "#D98C3A"))
        self.assertEqual((campos["titulo_analise"], campos["aviso"], campos["nome"]),
                         ("Memorando de Investimento", "Estritamente confidencial", "Fundo Exemplo Vinho"))
        self.assertEqual(campos["fonte"], "times")
        self.assertTrue(campos["logo"]["escuro"])                       # o do rodapé (página branca)
        self.assertFalse(campos["logo_claro"]["escuro"])                # o branco da capa escura

    def test_cor_do_tema_com_mais_escuro_25(self):
        modelo_pptx.gerar({})

        def edicao(prs):
            sp = formas(prs.slides[1])["MD_Destaque"]._element
            fill = sp.find(".//" + _A + "solidFill")
            for c in list(fill):
                fill.remove(c)
            sc = etree.SubElement(fill, _A + "schemeClr", val="accent1")
            etree.SubElement(sc, _A + "lumMod", val="75000")
        self.editar(edicao)
        campos, _ = modelo_pptx.ler()
        tema, _ = modelo_pptx._tema(__import__("zipfile").ZipFile(modelo_pptx.caminho()))
        base = tema["accent1"]
        self.assertNotEqual(campos["cor_destaque"], base)
        self.assertLess(modelo.lum(campos["cor_destaque"]), modelo.lum(base))   # mais escuro que a cor do tema

    def test_capa_clara_pega_a_cor_principal_do_titulo(self):
        modelo_pptx.gerar({})

        def edicao(prs):
            formas(prs.slides[0])["MD_Capa_Fundo"].fill.fore_color.rgb = RGBColor.from_string("FFFFFF")
            formas(prs.slides[1])["MD_Titulo_Pagina"].text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor.from_string("123A6B")
        self.editar(edicao)
        campos, _ = modelo_pptx.ler()
        self.assertEqual((campos["estilo_capa"], campos["cor_principal"]), ("clara", "#123A6B"))

    def test_imagem_inserida_por_cima_da_capa_vira_arte(self):
        modelo_pptx.gerar({})
        arte = Image.new("RGB", (1920, 1080), (40, 70, 50))
        o = io.BytesIO()
        arte.save(o, "JPEG")

        def edicao(prs):
            pic = prs.slides[0].shapes.add_picture(io.BytesIO(o.getvalue()), 0, 0, prs.slide_width, prs.slide_height)
            pic.name = "Imagem 7"
        self.editar(edicao)
        campos, _ = modelo_pptx.ler()
        self.assertEqual(campos["capa_analise"]["mime"], "image/jpeg")

    def test_logo_novo_no_lugar_da_vaga_apagada(self):
        modelo_pptx.gerar(modelo.limpar({"estilo_capa": "clara"}))

        def edicao(prs):
            s1 = prs.slides[0]
            v = formas(s1)["MD_Logo_Capa"]
            v._element.getparent().remove(v._element)
            pic = s1.shapes.add_picture(io.BytesIO(png()), Inches(0.8), Inches(0.6), height=Inches(0.8))
            pic.name = "Imagem 3"
        self.editar(edicao)
        campos, _ = modelo_pptx.ler()
        self.assertEqual(campos["logo"]["mime"], "image/png")

    def test_fonte_que_nao_esta_no_computador(self):
        modelo_pptx.gerar({})
        self.editar(lambda prs: setattr(formas(prs.slides[0])["MD_Titulo"].text_frame.paragraphs[0].runs[0].font, "name", "Gotham Rounded"))
        with mock.patch.object(modelo_pptx, "fonte_instalada", return_value=None):
            campos, avisos = modelo_pptx.ler()
        self.assertEqual(campos["fonte"], "arial")
        self.assertTrue(any("Gotham Rounded" in a for a in avisos))

    @unittest.skipUnless(os.name == "nt" and Path(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "Candara.ttf").exists(),
                         "precisa da fonte Candara do Windows")
    def test_fonte_instalada_vira_fonte_propria(self):
        modelo_pptx.gerar({})
        self.editar(lambda prs: setattr(formas(prs.slides[0])["MD_Titulo"].text_frame.paragraphs[0].runs[0].font, "name", "Candara"))
        campos, _ = modelo_pptx.ler()
        self.assertEqual(campos["fonte"], "propria")
        self.assertTrue(campos["fonte_arq"]["nome"].lower().startswith("candara"))
        modelo.limpar(campos)


class Arquivo(Base):
    def test_enviado_e_erros(self):
        modelo_pptx.gerar(modelo.limpar({"nome": "Atlas"}))
        campos, _ = modelo_pptx.ler(modelo_pptx.caminho().read_bytes())
        self.assertEqual(campos["nome"], "Atlas")
        with self.assertRaisesRegex(ValueError, "não é um PowerPoint"):
            modelo_pptx.ler(b"%PDF-1.7")
        modelo_pptx.caminho().unlink()
        with self.assertRaisesRegex(ValueError, "Abrir no PowerPoint"):
            modelo_pptx.ler()

    def test_abre_pelo_app_e_fica_fora_do_historico(self):
        modelo_pptx.gerar({})
        self.assertEqual(main._resolve_output(modelo_pptx.NOME_ARQUIVO), modelo_pptx.caminho())
        self.assertIsNone(modelo_pptx.arquivo_editavel("../" + modelo_pptx.NOME_ARQUIVO + "x"))
        self.assertTrue(modelo_pptx.estado()["existe"])

    @unittest.skipUnless(os.name == "nt", "só o Windows trava arquivo aberto")
    def test_aberto_no_powerpoint_nao_e_sobrescrito(self):
        modelo_pptx.gerar(modelo.limpar({"nome": "Primeiro"}))
        antes = modelo_pptx.caminho().read_bytes()
        import msvcrt
        fh = open(modelo_pptx.caminho(), "r+b")
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)              # como o PowerPoint com o arquivo aberto
            modelo_pptx.gerar(modelo.limpar({"nome": "Segundo"}))
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            fh.close()
        self.assertEqual(modelo_pptx.caminho().read_bytes(), antes)
        self.assertFalse((modelo_pptx.EDITAVEL / "~gerando.pptx").exists())


def png_slide(w, h, cor=(11, 37, 69)) -> bytes:
    im = Image.new("RGB", (w, h), (255, 255, 255))
    ImageDraw.Draw(im).rectangle((0, 0, w // 2, h), fill=cor)
    o = io.BytesIO()
    im.save(o, "PNG")
    return o.getvalue()


class DesenhoLivre(Base):
    """O slide vira a capa/página: o "PowerPoint" é simulado (grava imagens nos caminhos pedidos)."""

    def setUp(self):
        super().setUp()
        self.copias = []

        def exportar(copia, saidas, prazo=90):
            self.copias.append(Presentation(str(copia)))
            for n, caminho, w, h in saidas:
                Path(caminho).write_bytes(png_slide(w // 8, h // 8, (n * 37 % 256, 60, 90)))
            return ""
        for alvo, nome, valor in ((modelo_pptx, "powerpoint_disponivel", lambda: True),
                                  (modelo_pptx, "_exportar_slides", exportar)):
            p = mock.patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)

    def test_le_o_lugar_e_o_estilo_das_caixas_e_tira_do_desenho(self):
        modelo_pptx.gerar(modelo.limpar({"cor_principal": NAVY}))

        def edicao(prs):
            emp = formas(prs.slides[0])["MD_Empresa"]
            emp.left, emp.top = Inches(6.5), Inches(5.0)              # 624 x 480 px no PDF
            emp.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor.from_string("C9A227")
            emp.text_frame.paragraphs[0].alignment = 3                 # à direita
            area = formas(prs.slides[1])["MD_Area_Conteudo"]
            area.left, area.width = Inches(2), Inches(9)
        self.editar(edicao)
        campos, avisos = modelo_pptx.ler()
        ppt = campos["ppt"]
        self.assertEqual(avisos, [])
        emp = next(c for c in ppt["campos_capa"] if c["campo"] == "empresa")
        self.assertAlmostEqual(emp["x"], 624, delta=1)
        self.assertAlmostEqual(emp["y"], 480, delta=1)
        self.assertEqual((emp["cor"], emp["alinhar"], emp["caixa_alta"]), (GOLD, "right", True))
        self.assertAlmostEqual(emp["tam"], 19.5 * 96 / 72, delta=0.2)          # 19,5 pt = 26 px
        area = next(c for c in ppt["campos_pagina"] if c["campo"] == "area")
        self.assertAlmostEqual(area["x"], 192, delta=1)
        self.assertAlmostEqual(area["w"], 864, delta=1)
        self.assertEqual({c["campo"] for c in ppt["campos_a4"]}, {"tipo", "titulo", "subtitulo", "data"})
        data = next(c for c in ppt["campos_a4"] if c["campo"] == "data")
        self.assertEqual(data["modelo_texto"], "Data: {data}")
        s1 = formas(self.copias[0].slides[0])                              # o desenho vai sem as caixas do app
        self.assertNotIn("MD_Empresa", s1)
        self.assertIn("MD_Titulo", s1)
        self.assertNotIn("MD_Area_Conteudo", formas(self.copias[0].slides[1]))
        self.assertEqual((ppt["capa"]["w"], ppt["a4"]["h"] > ppt["a4"]["w"]), (320, True))   # a A4 é recortada em pé
        m = modelo.limpar(campos)
        self.assertTrue(m["ppt"]["pptx"])
        return m

    def test_powerpoint_antigo_sem_a_capa_a4_avisa(self):
        modelo_pptx.gerar({})

        def tira_a4(prs):
            sld = prs.slides._sldIdLst[2]
            prs.part.drop_rel(sld.rId)
            prs.slides._sldIdLst.remove(sld)
        self.editar(tira_a4)
        campos, avisos = modelo_pptx.ler()
        self.assertIsNone(campos["ppt"]["a4"])
        self.assertTrue(any("capa dos relatórios em A4" in a for a in avisos))

    def test_falha_do_powerpoint_nao_mexe_no_desenho(self):
        """O PowerPoint ocupado não pode apagar o desenho salvo: sem "ppt" nos campos, a tela avisa e não aplica."""
        modelo_pptx.gerar({})
        falha = mock.Mock(return_value="O PowerPoint não desenhou os slides.")
        with mock.patch.object(modelo_pptx, "_exportar_slides", falha), mock.patch.object(modelo_pptx, "ESPERA_REPETIR", 0):
            campos, avisos = modelo_pptx.ler()
        self.assertNotIn("ppt", campos)
        self.assertEqual(falha.call_count, 2)                             # tenta de novo antes de desistir
        self.assertIn("O PowerPoint não desenhou os slides.", avisos)

    def test_abrir_de_novo_mantem_o_desenho_e_recomecar_troca(self):
        m = self.test_le_o_lugar_e_o_estilo_das_caixas_e_tira_do_desenho()
        modelo_pptx.caminho().unlink()
        modelo_pptx.gerar(m)                                               # volta o PowerPoint que o cliente desenhou
        emp = formas(Presentation(str(modelo_pptx.caminho())).slides[0])["MD_Empresa"]
        self.assertAlmostEqual(emp.left / 914400, 6.5, places=2)
        modelo_pptx.gerar(m, recomecar=True)
        emp = formas(Presentation(str(modelo_pptx.caminho())).slides[0])["MD_Empresa"]
        self.assertAlmostEqual(emp.left / 914400, modelo_pptx.MX, places=2)

    def test_pdf_da_analise_e_capa_a4_com_o_desenho(self):
        from pypdf import PdfReader
        from app import deck_pdf, report
        m = self.test_le_o_lugar_e_o_estilo_das_caixas_e_tira_do_desenho()
        with mock.patch.object(modelo, "atual", return_value=(m, "pessoal")):
            a = {"company_name": "Alfa Serviços (fictícia)", "date": "02/12/2026", "verdict": "PASS",
                 "pim": {"investment_thesis": ["Tese de exemplo [CIM, p. 2]"]}, "_meta": {"kind": "scorecard"}}
            res = deck_pdf.fill(a, self.d / "analise.pdf")
        self.assertTrue(res["pdf_ok"])
        r = PdfReader(str(self.d / "analise.pdf"))
        capa = next(pg for pg in r.pages if "ALFA SERVIÇOS" in (pg.extract_text() or "").upper() and "Thesis" not in (pg.extract_text() or ""))
        self.assertTrue(capa.images, "a capa leva a imagem do slide")
        txt = "\n".join(pg.extract_text() or "" for pg in r.pages)
        self.assertIn("1. Investment Thesis", txt)
        h = report.render_html("Relatório do pipeline", "02/12/2026", "texto", eyebrow="Relatório para investidores",
                               subtitle="4º trimestre", m=m)
        self.assertIn('class="cover ppt"', h)
        for t in ("Relatório para investidores", "Relatório do pipeline", "4º trimestre", "Data: 02/12/2026"):
            self.assertIn(f">{t}</div>", h)

    def test_caixas_com_valores_estranhos_sao_limpas(self):
        ppt = {"capa": {"mime": "image/png", "b64": base64.b64encode(png_slide(64, 36)).decode()},
               "campos_capa": [{"campo": "empresa", "x": "1e9", "fonte": 'Arial";}body{x:1', "cor": "red", "alinhar": "meio",
                                "tam": -5}, {"campo": "script"}]}
        m = modelo.limpar({"ppt": ppt})
        c = m["ppt"]["campos_capa"]
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["x"], c[0]["cor"], c[0]["alinhar"], c[0]["tam"]), (3000, "#000000", "left", 3))
        self.assertNotIn('"', c[0]["fonte"])
        self.assertNotIn(";", modelo.estilo_campo(c[0], "Arial").split("font-family:")[1].split(";")[0])
        self.assertIsNone(modelo.limpar({"ppt": {"capa": {"mime": "image/png", "b64": base64.b64encode(b"nada").decode()}}})["ppt"])

    def test_paginas_a4_editadas_viram_o_estilo_do_relatorio(self):
        from app import report
        modelo_pptx.gerar(modelo.limpar({"cor_principal": NAVY}))

        def edicao(prs):
            f = formas(prs.slides[3])
            f["MD_A4P_Faixa"].fill.solid()
            f["MD_A4P_Faixa"].fill.fore_color.rgb = RGBColor.from_string("8B1E3F")
            f["MD_A4P_Tabela_Cabecalho"].fill.solid()
            f["MD_A4P_Tabela_Cabecalho"].fill.fore_color.rgb = RGBColor.from_string("1E5A8B")
            r = f["MD_A4P_Titulo"].text_frame.paragraphs[0].runs[0]
            r.font.color.rgb = RGBColor.from_string("C9A227")
            f["MD_A4P_Numero"].text_frame.paragraphs[0].runs[0].text = "Página 2"
        self.editar(edicao)
        campos, avisos = modelo_pptx.ler()
        self.assertEqual(avisos, [])
        est = campos["ppt"]["estilos_a4"]
        self.assertEqual(est["h2"]["fundo"], {"cor": "#8B1E3F"})
        self.assertEqual(est["th"]["fundo"], {"cor": "#1E5A8B"})
        self.assertEqual(est["h1"]["cor"], GOLD)
        self.assertEqual(est["numero"]["modelo_texto"], "Página {n}")
        self.assertTrue(campos["ppt"]["pag_a4"])
        a = est["area"]
        self.assertAlmostEqual(a["x"], 14 * 794 / 210, delta=1.5)        # 14 mm da borda da folha
        self.assertGreater(a["h"], 900)
        pag = formas(self.copias[0].slides[3])                             # o fundo da página vai sem os exemplos
        self.assertFalse([n for n in pag if n.startswith("MD_A4P_")])
        self.assertIn(modelo_pptx.A4_INT, pag)
        m = modelo.limpar(campos)
        h = report.render_html("Estudo setorial", "02/12/2026", "# Visão geral\n\n## Mercado\n\ntexto", m=m)
        self.assertIn("#8B1E3F", h)
        self.assertIn("#1E5A8B", h)
        self.assertIn("@page :first", h)
        self.assertIn('content:"Página " counter(page)', h)
        self.assertIn(m["ppt"]["pag_a4"]["b64"][:200], h)                 # o desenho é o fundo de toda página

    def test_capa_para_investidores_e_dos_relatorios_do_pipeline(self):
        from app import report
        modelo_pptx.gerar({})

        def edicao(prs):
            t = formas(prs.slides[4])["MD_A4_Titulo"]
            t.left = t.left + Inches(0.5)
        self.editar(edicao)
        campos, _ = modelo_pptx.ler()
        ppt = campos["ppt"]
        self.assertTrue(ppt["a4_inv"])
        self.assertNotEqual(ppt["a4_inv"]["b64"], ppt["a4"]["b64"])
        self.assertEqual({c["campo"] for c in ppt["campos_a4_inv"]}, {"tipo", "titulo", "subtitulo", "data"})
        m = modelo.limpar(campos)
        inv = report.render_html("Pipeline", "02/12/2026", "texto", eyebrow="Relatório para investidores", capa="investidores", m=m)
        est = report.render_html("Setor", "02/12/2026", "texto", m=m)
        self.assertIn(m["ppt"]["a4_inv"]["b64"][:200], inv)
        self.assertNotIn(m["ppt"]["a4"]["b64"][:200], inv)
        self.assertIn(m["ppt"]["a4"]["b64"][:200], est)
        sem = dict(m, ppt={**m["ppt"], "a4_inv": None, "campos_a4_inv": []})   # PowerPoint antigo: usa a capa dos estudos
        self.assertIn(m["ppt"]["a4"]["b64"][:200], report.render_html("P", "02/12/2026", "t", capa="investidores", m=sem))


class VersaoAnterior(Base):
    """PowerPoint feito antes das páginas A4 e da capa para investidores (4 slides), com a página encolhida."""

    def antigo(self, prs):
        lista = prs.slides._sldIdLst
        for i in (4, 3):                                                   # tira a capa investidores e as páginas A4
            el = list(lista)[i]
            prs.part.drop_rel(el.rId)
            lista.remove(el)
        s = prs.slides[2]
        mol = formas(s)[modelo_pptx.A4_MOLDURA]
        mol.height = int(mol.height * 0.8)                                 # a página encolhida sem querer
        meu = s.shapes.add_textbox(Inches(9), Inches(2), Inches(2), Inches(0.5))
        meu.name = "Meu desenho"
        meu.text_frame.text = "Selo do fundo"
        fora = s.shapes.add_textbox(Inches(0.2), Inches(0.2), Inches(1), Inches(0.5))
        fora.name = "Caixa 9"
        fora.text_frame.text = "X"

    def test_abrir_de_novo_ganha_os_slides_novos_e_endireita(self):
        modelo_pptx.gerar({})
        self.editar(self.antigo)
        self.assertEqual(len(Presentation(str(modelo_pptx.caminho())).slides), 4)
        with mock.patch.object(modelo_pptx, "powerpoint_disponivel", lambda: True), \
                mock.patch.object(modelo_pptx, "_exportar_slides", lambda c, s, prazo=90: [Path(x[1]).write_bytes(png_slide(64, 36)) for x in s] and ""):
            _, avisos = modelo_pptx.ler()
        self.assertTrue(any("versão anterior" in a for a in avisos))
        self.assertTrue(any("não está mais no formato A4" in a for a in avisos))
        self.assertTrue(any("fora da página" in a for a in avisos))
        modelo_pptx.gerar({})                                              # Abrir no PowerPoint (o modelo sem desenho lido)
        prs = Presentation(str(modelo_pptx.caminho()))
        sl = list(prs.slides)
        self.assertEqual(len(sl), 6)
        self.assertEqual([modelo_pptx._achar(sl, n) for n in (modelo_pptx.A4_MOLDURA, modelo_pptx.A4_INT, modelo_pptx.A4_INV)],
                         [2, 3, 4])
        self.assertIn("Instrucoes_Titulo", formas(sl[5]))
        self.assertIn("Meu desenho", formas(sl[2]))                         # o desenho do cliente fica
        self.assertIn("Meu desenho", formas(sl[4]))                         # e a capa nova começa igual
        mol = formas(sl[2])[modelo_pptx.A4_MOLDURA]
        self.assertAlmostEqual(mol.height / mol.width, modelo_pptx.A4_PROP, places=2)
        self.assertTrue(any("slides novos" in a for a in modelo_pptx.AVISOS_GERAR))
        self.assertTrue(any("voltou ao formato A4" in a for a in modelo_pptx.AVISOS_GERAR))
        self.assertFalse(modelo_pptx.caminho().with_name(modelo_pptx.GERADO).exists())


class ArquivoDoCliente(Base):
    """O PowerPoint que o cliente salvou nunca é trocado sem ele pedir (era o que apagava a edição da página A4)."""

    def test_arquivo_do_app_e_refeito_e_o_editado_fica(self):
        modelo_pptx.gerar(modelo.limpar({"nome": "Primeiro"}))
        self.assertTrue(modelo_pptx.caminho().with_name(modelo_pptx.GERADO).is_file())
        modelo_pptx.gerar(modelo.limpar({"nome": "Segundo"}))               # ninguém mexeu: refaz com a tela
        self.assertEqual(formas(Presentation(str(modelo_pptx.caminho())).slides[1])["MD_Nome_Fundo"].text_frame.text, "Segundo")

        def edicao(prs):
            t = formas(prs.slides[2])["MD_A4_Titulo"]
            t.left = Inches(1)
        self.editar(edicao)
        modelo_pptx.gerar(modelo.limpar({"nome": "Terceiro"}))              # o modelo da tela sem o desenho lido
        prs = Presentation(str(modelo_pptx.caminho()))
        self.assertAlmostEqual(formas(prs.slides[2])["MD_A4_Titulo"].left / 914400, 1, places=2)
        self.assertEqual(formas(prs.slides[1])["MD_Nome_Fundo"].text_frame.text, "Segundo")
        modelo_pptx.gerar(modelo.limpar({"nome": "Quarto"}), recomecar=True)  # "Começar um PowerPoint novo"
        prs = Presentation(str(modelo_pptx.caminho()))
        self.assertEqual(formas(prs.slides[1])["MD_Nome_Fundo"].text_frame.text, "Quarto")
        self.assertNotAlmostEqual(formas(prs.slides[2])["MD_A4_Titulo"].left / 914400, 1, places=2)


if __name__ == "__main__":
    unittest.main()
