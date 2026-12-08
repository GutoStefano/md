"""Modelo dos relatórios (app/modelo.py): cada fundo com o seu logo, cores, fonte e capa, sem mexer no dos outros.

Sem IA. As partes que imprimem o PDF usam o Edge/Chrome do computador, como os testes do relatório da Análise."""
import base64
import io
import json
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from app import config, deck_pdf, main, modelo, report, team_cloud

FONTE_ARCHIVO = config.ASSETS_DIR / "fonts" / "Archivo-Regular.ttf"


def png(w, h, cor=(20, 40, 90, 255), margem=0) -> str:
    """PNG com um retângulo colorido e (opcional) sobra transparente em volta."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    im.paste(Image.new("RGBA", (w - 2 * margem, h - 2 * margem), cor), (margem, margem))
    out = io.BytesIO()
    im.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def jpg(w, h, cor=(255, 255, 255)) -> str:
    out = io.BytesIO()
    Image.new("RGB", (w, h), cor).save(out, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


class Base(unittest.TestCase):
    """Cada teste com as suas pastas: este computador, a pasta da equipe e a nuvem."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="batis_modelo_"))
        self.equipe = self.d / "equipe"
        self.equipe.mkdir()
        for alvo, nome, valor in ((modelo, "PESSOAL", self.d / "pessoal.json"), (modelo, "FUNDO_MEU", self.d / "fundo.json"),
                                  (modelo, "NUVEM", self.d / "nuvem"), (modelo, "EXEMPLOS", self.d / "exemplos"),
                                  (modelo, "TEAM_SUB", "_modelo"), (modelo, "_maquina", lambda: "pcana"),
                                  (config, "user_name", lambda: "Ana")):
            p = mock.patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        self.td = mock.patch.object(config, "team_dir", lambda: None)
        self.td.start()
        self.addCleanup(self.td.stop)
        self.addCleanup(shutil.rmtree, self.d, True)

    def com_equipe(self):
        self.td.stop()
        self.td = mock.patch.object(config, "team_dir", lambda: self.equipe)
        self.td.start()
        self.addCleanup(self.td.stop)          # sem isso o config.team_dir trocado vazava para os outros testes

    def colega(self, quando: str, **campos):
        """Modelo do fundo salvo no computador do Thiago, na pasta da equipe."""
        d = {**modelo.PADRAO, "nome": "Fundo do Thiago", **campos, "salvo_por": "Thiago", "salvo_em": quando, "maquina": "pcthiago"}
        (self.equipe / "_modelo").mkdir(exist_ok=True)
        (self.equipe / "_modelo" / "pcthiago.json").write_text(json.dumps(d), encoding="utf-8")


class Limpar(Base):
    def test_campos_desconhecidos_saem_e_opcoes_invalidas_viram_padrao(self):
        m = modelo.limpar({"nome": "  Atlas   Capital ", "fonte": ["x"], "estilo_capa": "roxa", "texto_pos": None,
                           "script": "<b>", "titulo_analise": "", "aviso": "  "})
        self.assertEqual(m["nome"], "Atlas Capital")
        self.assertEqual((m["fonte"], m["estilo_capa"], m["texto_pos"]), ("archivo", "escura", "esquerda"))
        self.assertEqual((m["titulo_analise"], m["aviso"]), (modelo.TITULO_PADRAO, modelo.AVISO_PADRAO))
        self.assertNotIn("script", m)

    def test_cor_invalida_e_recusada_com_motivo(self):
        for cor in ("red", "#12345", "#12345G", "url(x)", "#123456;}"):
            with self.assertRaisesRegex(ValueError, "cor principal"):
                modelo.limpar({"cor_principal": cor})

    def test_fonte_propria_precisa_do_arquivo(self):
        with self.assertRaisesRegex(ValueError, "arquivo da fonte"):
            modelo.limpar({"fonte": "propria"})

    def test_fonte_da_lista_descarta_arquivo_de_fonte(self):
        f = modelo.preparar_arquivo("fonte_arq", "a.ttf", b64(FONTE_ARCHIVO.read_bytes()))
        m = modelo.limpar({"fonte": "georgia", "fonte_arq": f})
        self.assertIsNone(m["fonte_arq"])


class Arquivos(Base):
    def test_logo_perde_a_sobra_transparente_e_sabe_se_e_escuro(self):
        a = modelo.preparar_arquivo("logo", "logo.png", png(400, 200, (10, 20, 40, 255), margem=50))
        self.assertEqual((a["w"], a["h"]), (300, 100))
        self.assertTrue(a["escuro"])
        claro = modelo.preparar_arquivo("logo", "logo.png", png(300, 100, (250, 250, 250, 255), margem=10))
        self.assertFalse(claro["escuro"])

    def test_logo_jpg_sem_transparencia_ganha_placa_na_capa_escura(self):
        a = modelo.preparar_arquivo("logo", "logo.jpg", jpg(300, 100))
        self.assertTrue(a["escuro"])                   # sem transparência: placa branca com margem

    def test_logo_grande_e_reduzido(self):
        a = modelo.preparar_arquivo("logo", "logo.png", png(5000, 1000))
        self.assertLessEqual(a["w"], modelo.LOGO_MAX[0])

    def test_svg_com_codigo_e_recusado_e_svg_limpo_passa(self):
        ruim = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        with self.assertRaisesRegex(ValueError, "código"):
            modelo.preparar_arquivo("logo", "x.svg", b64(ruim))
        ruim2 = b'<svg xmlns="http://www.w3.org/2000/svg"><rect onload="x()"/></svg>'
        with self.assertRaises(ValueError):
            modelo.preparar_arquivo("logo", "x.svg", b64(ruim2))
        bom = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
        a = modelo.preparar_arquivo("logo", "x.svg", b64(bom))
        self.assertEqual(a["mime"], "image/svg+xml")

    def test_arquivo_que_nao_e_imagem_nem_fonte(self):
        with self.assertRaisesRegex(ValueError, "imagem"):
            modelo.preparar_arquivo("logo", "a.png", b64(b"%PDF-1.7 qualquer coisa"))
        with self.assertRaisesRegex(ValueError, "fonte"):
            modelo.preparar_arquivo("fonte_arq", "a.ttf", b64(b"<html></html>"))
        with self.assertRaisesRegex(ValueError, "desconhecido"):
            modelo.preparar_arquivo("exe", "a.exe", b64(b"MZ"))

    def test_arquivo_grande_demais(self):
        with mock.patch.dict(modelo.MAX_MB, {"logo": 0.001}):
            with self.assertRaisesRegex(ValueError, "grande demais"):
                modelo.preparar_arquivo("logo", "logo.png", png(300, 300))

    def test_capa_vira_jpg_no_tamanho_e_mede_a_area_do_texto(self):
        im = Image.new("RGB", (3840, 2160), (255, 255, 255))
        im.paste(Image.new("RGB", (1920, 2160), (10, 10, 10)), (0, 0))          # metade esquerda escura
        out = io.BytesIO()
        im.save(out, "PNG")
        a = modelo.preparar_arquivo("capa_analise", "capa.png", b64(out.getvalue()))
        self.assertEqual(a["mime"], "image/jpeg")
        self.assertEqual((a["w"], a["h"]), modelo.CAPA_ALVO["capa_analise"])
        self.assertTrue(a["proporcao_ok"])
        self.assertLess(a["lum"]["esquerda"], 0.3)
        m = {**modelo.PADRAO, "capa_analise": a, "texto_pos": "esquerda"}
        self.assertTrue(modelo.texto_claro(m, "capa_analise"))
        self.assertFalse(modelo.texto_claro({**m, "texto_cor": "escuro"}, "capa_analise"))

    def test_capa_fora_do_formato_avisa_e_pequena_demais_e_recusada(self):
        a = modelo.preparar_arquivo("capa_analise", "c.jpg", jpg(1600, 1600))
        self.assertFalse(a["proporcao_ok"])
        with self.assertRaisesRegex(ValueError, "pequena demais"):
            modelo.preparar_arquivo("capa_relatorio", "c.jpg", jpg(300, 420))

    def test_salvar_confere_de_novo_o_arquivo(self):
        with self.assertRaises(ValueError):
            modelo.limpar({"logo": {"mime": "image/png", "b64": b64(b"nao e imagem")}})


class Niveis(Base):
    def test_sem_nada_salvo_vale_o_padrao(self):
        self.assertEqual(modelo.atual(), (None, "padrao"))

    def test_pessoal_vale_so_neste_computador(self):
        modelo.salvar({"nome": "Atlas"}, "pessoal")
        m, origem = modelo.atual()
        self.assertEqual((m["nome"], origem), ("Atlas", "pessoal"))
        self.assertEqual(list(self.equipe.iterdir()), [])                  # nada foi para a equipe

    def test_fundo_sem_equipe_configurada_e_recusado(self):
        with self.assertRaisesRegex(ValueError, "Equipe"):
            modelo.salvar({"nome": "Atlas"}, "fundo")

    def test_fundo_vai_para_a_pasta_da_equipe_e_apaga_o_pessoal(self):
        self.com_equipe()
        modelo.salvar({"nome": "Pessoal"}, "pessoal")
        e = modelo.salvar({"nome": "Atlas"}, "fundo")
        self.assertEqual(e["origem"], "fundo")
        self.assertTrue((self.equipe / "_modelo" / "pcana.json").is_file())
        self.assertFalse(modelo.PESSOAL.exists())
        self.assertTrue(e["fundo"]["meu"])

    def test_vale_o_salvo_por_ultimo_e_o_pessoal_vence_o_do_fundo(self):
        self.com_equipe()
        modelo.salvar({"nome": "Atlas"}, "fundo")
        self.colega("2099-01-01T10:00:00", cor_principal="#112233")
        m, origem = modelo.atual()
        self.assertEqual((m["nome"], m["cor_principal"], origem), ("Fundo do Thiago", "#112233", "fundo"))
        self.assertEqual(modelo.estado()["fundo"]["salvo_por"], "Thiago")
        modelo.salvar({"nome": "Só meu"}, "pessoal")
        self.assertEqual(modelo.atual()[0]["nome"], "Só meu")

    def test_colega_volta_ao_padrao_para_todos(self):
        self.com_equipe()
        modelo.salvar({"nome": "Atlas"}, "fundo")
        self.colega("2099-01-01T10:00:00", apagado=True)
        self.assertEqual(modelo.atual(), (None, "padrao"))

    def test_voltar_ao_padrao_do_fundo_grava_o_pedido_para_a_equipe(self):
        self.com_equipe()
        modelo.salvar({"nome": "Atlas"}, "fundo")
        time.sleep(1.1)                                                     # salvo_em tem precisão de segundos
        e = modelo.remover("fundo")
        self.assertEqual(e["origem"], "padrao")
        d = json.loads((self.equipe / "_modelo" / "pcana.json").read_text(encoding="utf-8"))
        self.assertTrue(d["apagado"])

    def test_modelo_da_nuvem_entra_no_calculo(self):
        modelo.NUVEM.mkdir(parents=True)
        d = {**modelo.PADRAO, "nome": "Da nuvem", "salvo_em": "2099-01-01T00:00:00", "maquina": "pcthiago"}
        (modelo.NUVEM / "_modelo_pcthiago.json").write_text(json.dumps(d), encoding="utf-8")
        self.assertEqual(modelo.atual()[0]["nome"], "Da nuvem")

    def test_arquivo_estragado_na_equipe_nao_derruba_e_fica_o_padrao(self):
        self.com_equipe()
        (self.equipe / "_modelo").mkdir()
        (self.equipe / "_modelo" / "pcx.json").write_text("{quebrado", encoding="utf-8")
        d = {"cor_principal": "vermelho", "salvo_em": "2099-01-01T00:00:00"}
        (self.equipe / "_modelo" / "pcy.json").write_text(json.dumps(d), encoding="utf-8")
        self.assertEqual(modelo.atual(), (None, "padrao"))


class Cores(Base):
    def test_cor_clara_vira_texto_legivel(self):
        c = modelo.paleta({"cor_principal": "#F5D90A", "cor_destaque": "#FFE680"})
        self.assertGreaterEqual(modelo.contraste(c["tinta"], "#FFFFFF"), 7)
        self.assertGreaterEqual(modelo.contraste(c["verde"], "#FFFFFF"), 4.5)
        self.assertEqual(c["capa_txt"], "#111111")                         # capa amarela: texto escuro
        self.assertEqual(c["fundo_capa"], "#F5D90A")

    def test_cor_escura_tem_capa_com_texto_branco(self):
        c = modelo.paleta({"cor_principal": "#0B2545", "cor_destaque": "#C9A227"})
        self.assertEqual(c["capa_txt"], "#FFFFFF")
        self.assertEqual(c["tinta"], "#0B2545")

    def test_sem_trocar_as_cores_o_relatorio_fica_com_as_do_mergedesk(self):
        m = modelo.limpar({"nome": "Atlas"})
        self.assertFalse(modelo.cores_proprias(m))
        self.assertNotIn(":root", modelo.css_analise(m))
        self.assertNotIn("--ink", modelo.ctx_relatorio(m)["css"])


class NaAnalise(Base):
    def dados(self, m):
        a = {"company_name": "Alfa", "date": "01/12/2026", "pim": {"investment_thesis": ["x"]}, "_meta": {}}
        return modelo.aplicar_analise(deck_pdf.montar_dados(a), m)

    def test_titulo_aviso_e_logo_na_capa_escura(self):
        logo = modelo.preparar_arquivo("logo", "l.png", png(300, 100, (10, 20, 40, 255)))
        d = self.dados(modelo.limpar({"nome": "Atlas", "titulo_analise": "Memorando de Investimento", "aviso": "Uso interno",
                                      "logo": logo}))
        capa = next(s for s in d["secoes"] if s["tipo"] == "capa")
        self.assertEqual((capa["titulo"], capa["aviso"]), ("Memorando de Investimento", "USO INTERNO"))
        self.assertIn("MEMORANDO DE INVESTIMENTO", [s.get("topo", [""])[0] for s in d["secoes"]])
        self.assertNotIn(deck_pdf.PIM, json.dumps(d))
        self.assertTrue(d["marca"]["placa"])                                # logo escuro na capa escura
        self.assertEqual(d["marca"]["rodape"], "Atlas · Uso interno")
        self.assertIn("Memorando de Investimento", d["titulo"])

    def test_versao_clara_do_logo_vai_na_capa_escura_sem_placa(self):
        logo = modelo.preparar_arquivo("logo", "l.png", png(300, 100, (10, 20, 40, 255)))
        claro = modelo.preparar_arquivo("logo_claro", "l.png", png(300, 100, (250, 250, 250, 255)))
        d = self.dados(modelo.limpar({"logo": logo, "logo_claro": claro}))
        self.assertFalse(d["marca"]["placa"])
        self.assertIn(claro["b64"], d["marca"]["logo_capa"])
        self.assertIn(logo["b64"], d["marca"]["logo_pag"])                  # nas páginas brancas, o logo normal

    def test_capa_com_arte_nao_poe_logo_e_pode_omitir_o_titulo(self):
        capa = modelo.preparar_arquivo("capa_analise", "c.jpg", jpg(1920, 1080, (10, 10, 10)))
        logo = modelo.preparar_arquivo("logo", "l.png", png(300, 100))
        d = self.dados(modelo.limpar({"capa_analise": capa, "logo": logo, "so_nome": True}))
        self.assertEqual(d["marca"]["logo_capa"], "")
        self.assertTrue(d["marca"]["so_nome"] and d["marca"]["arte"])
        css = modelo.css_analise(modelo.limpar({"capa_analise": capa}))
        self.assertIn(".capa.arte{background:#fff url(\"data:image/jpeg;base64,", css)
        self.assertIn("--capa-tt:#FFFFFF", css)                             # arte escura: texto claro

    def test_fonte_propria_entra_no_css_e_nada_fecha_o_style(self):
        f = modelo.preparar_arquivo("fonte_arq", "a.ttf", b64(FONTE_ARCHIVO.read_bytes()))
        css = modelo.css_analise(modelo.limpar({"fonte": "propria", "fonte_arq": f, "cor_principal": "#0B2545"}))
        self.assertIn('@font-face{font-family:"MarcaFonte"', css)
        self.assertIn('body{font-family:"MarcaFonte"', css)
        self.assertNotIn("<", css)

    def test_html_da_analise_recebe_o_css_e_os_dados_da_marca(self):
        m = modelo.limpar({"nome": "Atlas", "cor_principal": "#0B2545"})
        dados = self.dados(m)
        html = deck_pdf._html(dados, m)
        self.assertIn("--fundo-capa:#0B2545", html)
        self.assertNotIn("/*MARCA*/", html)
        self.assertIn('"rodape": "Atlas · Confidencial"', html)
        self.assertNotIn("--fundo-capa:#0B2545", deck_pdf._html(deck_pdf.montar_dados({}), None))


class NoRelatorioA4(Base):
    def test_sem_modelo_continua_o_mergedesk(self):
        h = report.render_html("Setor X", "01/12/2026", "texto", m=None)
        self.assertIn("Preparado por MergeDesk", h)
        self.assertIn("— MergeDesk</title>", h)
        self.assertIn('<svg viewBox="0 0 46 46" class="logo"', h)

    def test_com_modelo_sai_o_nome_do_fundo_e_o_logo(self):
        logo = modelo.preparar_arquivo("logo", "l.png", png(300, 100, (250, 250, 250, 255)))
        m = modelo.limpar({"nome": "Atlas Capital", "aviso": "Uso interno", "logo": logo, "estilo_capa": "clara"})
        h = report.render_html("Setor X", "01/12/2026", "texto", m=m)
        self.assertIn("Preparado por Atlas Capital", h)
        self.assertNotIn("MergeDesk", h)
        self.assertIn('class="logo-img"', h)
        self.assertIn('content:"Uso interno"', h)
        self.assertIn("Atlas Capital · Estudo Setorial — Setor X", h)

    def test_boutique_do_sell_side_continua_no_preparado_por(self):
        m = modelo.limpar({"nome": "Atlas Capital"})
        h = report.render_html("Empresa Y", "01/12/2026", "texto", eyebrow="Diagnóstico de venda", preparado_por="Boutique Z", m=m)
        self.assertIn("Preparado por Boutique Z", h)

    def test_modelo_sem_nome_nao_escreve_mergedesk(self):
        h = report.render_html("Setor X", "01/12/2026", "texto", m=modelo.limpar({"cor_principal": "#0B2545"}))
        self.assertNotIn("MergeDesk", h)
        self.assertNotIn("Preparado por", h)
        self.assertIn('class="cover escura"', h)
        self.assertIn(".cover.escura{background:#0B2545}", h)

    def test_capa_a4_com_arte_e_posicao(self):
        capa = modelo.preparar_arquivo("capa_relatorio", "c.jpg", jpg(1654, 2339, (240, 240, 240)))
        h = report.render_html("Setor X", "01/12/2026", "texto", m=modelo.limpar({"capa_relatorio": capa, "texto_pos": "base"}))
        self.assertIn('class="cover arte pos-base"', h)
        self.assertIn(".cover.arte h1{color:#111111}", h)                   # arte clara: texto escuro


class Nuvem(Base):
    def test_envia_o_modelo_do_fundo_e_recebe_o_do_colega(self):
        self.com_equipe()
        modelo.salvar({"nome": "Atlas"}, "fundo")
        key = os.urandom(32)
        store, listing, state = {}, {"objects": [], "deleted": []}, {}

        def fake_bin(method, path, data=None, headers=None, timeout=0):
            if method == "POST":
                store[headers["X-Obj-Id"]] = data
                return b"{}"
            return store[path.rsplit("/", 1)[1]]

        with mock.patch.object(team_cloud, "_bin", side_effect=fake_bin), \
             mock.patch.object(team_cloud, "_call", return_value=(200, listing)), \
             mock.patch.object(team_cloud, "team_key", return_value=key), \
             mock.patch.object(team_cloud, "_ident", return_value=("K", "pcana")), \
             mock.patch.object(team_cloud, "_push_pipeline", return_value="pipe"), \
             mock.patch("app.pipeline.machine", return_value="pcana"), \
             mock.patch.object(team_cloud, "_load_state", side_effect=lambda: json.loads(json.dumps(state or {"downloaded": {}, "uploaded": {}, "queue": []}))), \
             mock.patch.object(team_cloud, "_save_state", side_effect=lambda st: (state.clear(), state.update(st))), \
             mock.patch.dict(team_cloud._status, {"state": "pronto"}), \
             mock.patch.object(team_cloud, "CACHE", self.d / "cache"):
            team_cloud._sync_once()
            meu = team_cloud.obj_id(key, "_modelo_pcana.json")
            self.assertIn(meu, store)
            self.assertNotIn(b"Atlas", store[meu])                          # cifrado
            nome = "_modelo_pcthiago.json"
            oid = team_cloud.obj_id(key, nome)
            d = {**modelo.PADRAO, "nome": "Fundo do Thiago", "salvo_em": "2099-01-01T00:00:00", "maquina": "pcthiago"}
            store[oid] = team_cloud.seal(key, oid, nome, json.dumps(d).encode(), 0)
            listing["objects"] = [{"id": meu, "ts": "t0", "by": "pcana"}, {"id": oid, "ts": "t1", "by": "pcthiago"}]
            team_cloud._sync_once()
        self.assertTrue((modelo.NUVEM / nome).is_file())
        self.assertEqual(modelo.atual()[0]["nome"], "Fundo do Thiago")


class NoPdf(Base):
    """Imprime de verdade (Edge/Chrome), com o modelo do fundo."""

    def test_analise_e_estudo_saem_com_o_modelo(self):
        from pypdf import PdfReader
        logo = modelo.preparar_arquivo("logo", "l.png", png(300, 100, (10, 20, 40, 255)))
        m = modelo.limpar({"nome": "Atlas Capital", "titulo_analise": "Memorando de Investimento", "aviso": "Uso interno",
                           "cor_principal": "#0B2545", "cor_destaque": "#C9A227", "fonte": "georgia", "logo": logo})
        with mock.patch.object(modelo, "atual", return_value=(m, "pessoal")):
            a = {"company_name": "Alfa Serviços (fictícia)", "date": "01/12/2026", "verdict": "PASS",
                 "pim": {"investment_thesis": ["Tese de exemplo [CIM, p. 2]"]}, "_meta": {"kind": "scorecard"}}
            res = deck_pdf.fill(a, self.d / "analise.pdf")
            self.assertTrue(res["pdf_ok"])
            r = PdfReader(str(self.d / "analise.pdf"))
            texto = "\n".join(p.extract_text() or "" for p in r.pages)
            self.assertIn("Memorando de Investimento", texto)
            self.assertIn("Atlas Capital · Uso interno", texto)
            self.assertNotIn("Preliminary Investment Memorandum", texto)
            self.assertEqual(r.metadata.get("/Author"), "Atlas Capital")
            fontes = set()
            for p in r.pages:
                for k, f in ((p.get("/Resources") or {}).get("/Font") or {}).items():
                    fontes.add(str(f.get_object().get("/BaseFont")))
            self.assertTrue(any("Georgia" in f for f in fontes), fontes)
            imagens = sum(len(p.images) for p in r.pages)
            self.assertGreater(imagens, 1)                                  # logo na capa e nas páginas

            hp = self.d / "r.html"
            hp.write_text(report.render_html("Setor X", "01/12/2026", "# Título\n\nTexto.", m=m), encoding="utf-8")
            self.assertTrue(report._render_pdf(hp, self.d / "r.pdf"))
            t2 = "\n".join(p.extract_text() or "" for p in PdfReader(str(self.d / "r.pdf")).pages)
            self.assertIn("Preparado por Atlas Capital", t2)
            self.assertNotIn("MergeDesk", t2)

    def test_exemplo_em_pdf_fica_fora_do_historico_e_abre_pelo_app(self):
        from pypdf import PdfReader
        capa = modelo.preparar_arquivo("capa_analise", "c.jpg", jpg(1920, 1080, (20, 30, 60)))
        nome = modelo.exemplo({"nome": "Atlas", "capa_analise": capa})
        p = modelo.EXEMPLOS / nome
        self.assertEqual(len(PdfReader(str(p)).pages), 5)                   # 3 da Análise + capa e 1 página do estudo
        self.assertEqual(main._resolve_output(nome), p)
        self.assertIsNone(modelo.arquivo_exemplo("../" + nome.replace("Exemplo_modelo_", "x")))
        self.assertFalse(list(config.OUTPUTS_DIR.glob(nome)))


if __name__ == "__main__":
    unittest.main()
