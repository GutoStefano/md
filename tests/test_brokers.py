import datetime as _dt
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import brokers, config, pipeline  # noqa: E402
from tests.test_pipeline import PipelineBase, item  # noqa: E402

HOJE = _dt.date.today()


def dia(n: int) -> str:
    return (HOJE - _dt.timedelta(days=n)).isoformat()


class BrokersBase(PipelineBase):
    def setUp(self):
        super().setUp()
        root = Path(self.tmp.name)
        self.base_path = root / "brokers_base.json"
        self.base_path.write_text(json.dumps({"versao": "2026-11-12", "brokers": [
            {"id": "p-alfa-capital", "nome": "Alfa Capital Fictícia", "site": "https://alfa.example", "cidade": "São Paulo", "uf": "SP",
             "foco": ["Saúde", "Tecnologia"]},
            {"id": "p-beta-partners", "nome": "Beta Partners Fictícia", "uf": "RJ", "foco": ["Agro"]},
            {"id": "p-gama-ma", "nome": "Gama M&A Fictícia", "uf": "MG"}]}), encoding="utf-8")
        self.cfg = {"broker_followup_dias": 90}
        more = [mock.patch.object(brokers, "BASE_PATH", self.base_path),
                mock.patch.object(brokers.config, "load_config", side_effect=lambda: dict(self.cfg)),
                mock.patch.object(brokers.config, "save_config", side_effect=lambda up: self.cfg.update(up) or dict(self.cfg))]
        brokers._base_cache.update(mtime=None, data=None)
        for p in more:
            p.start()
        self.patches += more

    def b(self, bid):
        return brokers.find(bid)

    def contato(self, bid, n_dias, direcao="out", **kw):
        return brokers.registrar(bid, {"dia": dia(n_dias), "canal": kw.pop("canal", "email"), "dir": direcao, **kw})


class TestFila(BrokersBase):
    def test_lista_padrao_comeca_sem_contato(self):
        bd = brokers.board()
        self.assertEqual(len(bd["brokers"]), 3)
        self.assertEqual({b["fila"] for b in bd["brokers"]}, {"nunca"})
        self.assertEqual(bd["conta"]["nunca"], 3)
        self.assertEqual(bd["n_padrao"], 3)

    def test_noventa_dias_sem_contato_volta_para_a_fila(self):
        b = self.contato("p-alfa-capital", 100)
        self.assertEqual((b["fila"], b["ultima"], b["proximo"]), ("vencido", dia(100), dia(10)))
        b = self.contato("p-beta-partners", 85, "in")
        self.assertEqual((b["fila"], b["dias_proximo"]), ("semana", 5))
        b = self.contato("p-gama-ma", 20, "in")
        self.assertEqual(b["fila"], "em_dia")

    def test_aguardando_resposta_e_resposta_automatica(self):
        b = self.contato("p-alfa-capital", 10)
        self.assertEqual((b["fila"], b["aguardando_dias"]), ("aguardando", 10))
        b = self.contato("p-alfa-capital", 4, "in", canal="whatsapp")               # ela respondeu: o enviado fica respondido
        self.assertIsNone(b["aguardando_dias"])
        self.assertEqual(b["historico"][1]["respondida"], dia(4))
        self.assertEqual((b["ultima"], b["fila"]), (dia(4), "em_dia"))

    def test_marcar_como_respondido_conta_como_atividade(self):
        b = self.contato("p-alfa-capital", 95)
        iid = b["historico"][0]["iid"]
        b = brokers.add_event({"type": "bk_reply", "bid": "p-alfa-capital", "iid": iid, "dia": dia(2)})
        self.assertEqual((b["fila"], b["ultima"], b["aguardando_dias"]), ("em_dia", dia(2), None))

    def test_prazo_proprio_e_prazo_padrao(self):
        brokers.add_event({"type": "bk_field", "bid": "p-alfa-capital", "field": "prazo", "value": "30"})
        b = self.contato("p-alfa-capital", 35, "in")
        self.assertEqual((b["fila"], b["prazo"], b["prazo_proprio"]), ("vencido", 30, True))
        self.cfg["broker_followup_dias"] = 60
        b = self.contato("p-beta-partners", 65, "in")
        self.assertEqual((b["fila"], b["prazo"]), ("vencido", 60))

    def test_pausada_sai_da_fila(self):
        self.contato("p-alfa-capital", 120)
        self.assertEqual(brokers.board()["conta"]["vencido"], 1)
        b = brokers.add_event({"type": "bk_field", "bid": "p-alfa-capital", "field": "status", "value": "pausada"})
        self.assertEqual(b["fila"], "pausada")
        self.assertEqual(brokers.board()["conta"]["vencido"], 0)
        self.assertEqual(brokers.fila_contagem()["vencido"], 0)                    # nem na faixa do painel inicial

    def test_ordem_da_lista_pela_urgencia(self):
        self.contato("p-gama-ma", 20, "in")
        self.contato("p-beta-partners", 200)
        self.assertEqual([b["id"] for b in brokers.build()], ["p-beta-partners", "p-gama-ma", "p-alfa-capital"])


class TestMetaEAviso(BrokersBase):
    def test_meta_conta_boutiques_diferentes_com_enviei_nesta_semana(self):
        semana_passada = HOJE.weekday() + 1                                          # domingo passado
        self.contato("p-alfa-capital", 0)
        self.contato("p-alfa-capital", 0, canal="whatsapp")                         # a mesma boutique conta uma vez
        self.contato("p-beta-partners", 0, "in")                                     # recebido não conta
        self.contato("p-gama-ma", semana_passada)                                    # semana passada não conta
        m = brokers.meta_semana()
        self.assertEqual((m["feitas"], m["minhas"], m["alvo"], m["faltam"]), (1, 1, 10, 9))
        self.assertEqual(m["inicio"], (HOJE - _dt.timedelta(days=HOJE.weekday())).isoformat())
        self.cfg["broker_meta_semana"] = 1
        self.assertEqual(brokers.board()["meta"]["faltam"], 0)

    def test_aviso_uma_vez_por_dia_e_so_para_quem_usa(self):
        self.assertEqual(brokers.aviso_hoje(), "")                                   # nunca usou: nada
        self.contato("p-alfa-capital", 100)
        msg = brokers.aviso_hoje()
        self.assertEqual(msg, "1 boutique para recontatar hoje · meta da semana: 0 de 10 contatadas.")
        self.assertEqual(brokers.aviso_hoje(), "")                                   # já avisou hoje
        self.cfg["broker_aviso_dia"] = ""
        self.cfg["broker_aviso_windows"] = False
        self.assertEqual(brokers.aviso_hoje(), "")                                   # desligado

    def test_rota_do_aviso_chama_o_windows_uma_vez(self):
        from fastapi.testclient import TestClient
        from app import main
        self.contato("p-alfa-capital", 100)
        cli, chamadas = TestClient(main.app), []
        with mock.patch.object(main, "native_notify", side_effect=lambda p: chamadas.append(p)):
            r1 = cli.post("/api/brokers/aviso").json()
            r2 = cli.post("/api/brokers/aviso").json()
        self.assertEqual((r1["avisou"], r2["avisou"]), (True, False))
        self.assertEqual(chamadas, [{"title": "MergeDesk · Brokers", "message": r1["mensagem"]}])

    def test_sem_fila_e_meta_batida_nao_avisa(self):
        self.cfg["broker_meta_semana"] = 1
        self.contato("p-alfa-capital", 0)
        self.assertEqual(brokers.aviso_hoje(), "")


class TestListaPadraoAjustada(BrokersBase):
    def test_duplicado_juntado_e_removida_nao_perdem_o_historico(self):
        self.contato("p-alfa-capital", 10)
        # a equipe registrou contatos com a versão antiga da lista (ids que depois foram juntados ou removidos)
        pipeline.add_events([{"type": "bk_int", "bid": "p-alfa-velho", "dia": dia(3), "canal": "whatsapp", "dir": "in"},
                             {"type": "bk_int", "bid": "p-saiu", "dia": dia(2), "canal": "email", "dir": "out"}])
        self.base_path.write_text(json.dumps({"versao": "2026-11-12", "brokers": [
            {"id": "p-alfa-capital", "nome": "Alfa Capital Fictícia", "ids_antigos": ["p-alfa-velho"], "aliases": ["Alfa Velha Fictícia"]},
            {"id": "p-beta-partners", "nome": "Beta Partners Fictícia"}],
            "removidas": [{"id": "p-saiu", "nome": "Saiu Fictícia"}, {"id": "p-ninguem", "nome": "Ninguém Usou Fictícia"}]}), encoding="utf-8")
        brokers._base_cache.update(mtime=None, data=None)
        nomes = {b["nome"]: b for b in brokers.build()}
        self.assertEqual(sorted(nomes), ["Alfa Capital Fictícia", "Beta Partners Fictícia", "Saiu Fictícia"])   # a removida sem uso não volta
        a = nomes["Alfa Capital Fictícia"]
        self.assertEqual((a["ultimo"]["canal"], a["n_recebidos"], a["n_enviados"]), ("whatsapp", 1, 1))       # o histórico do id antigo veio junto
        self.assertEqual(brokers.new_broker({"nome": "Alfa Velha Fictícia"})["id"], "p-alfa-capital")           # o apelido não cria outra
        planilha = "Nome" + chr(10) + "Alfa Velha Fictícia" + chr(10)
        self.assertEqual(len(brokers.ler_planilha(planilha.encode(), "x.csv")), 1)
        self.assertEqual(brokers.importar(planilha.encode(), "x.csv")["novas"], 0)                             # importar o apelido não duplica


class TestCadastro(BrokersBase):
    def test_nova_boutique_e_sem_duplicar_a_padrao(self):
        nova = brokers.new_broker({"nome": "Delta Advisory Fictícia", "uf": "pr", "site": "delta.example"})
        self.assertEqual((nova["origem"], nova["uf"], nova["site"]), ("propria", "PR", "https://delta.example"))
        mesma = brokers.new_broker({"nome": "ALFA CAPITAL FICTICIA LTDA"})
        self.assertEqual(mesma["id"], "p-alfa-capital")
        self.assertEqual(len(brokers.build()), 4)

    def test_ocultar_e_voltar(self):
        brokers.add_event({"type": "bk_hide", "bid": "p-gama-ma", "on": True})
        bd = brokers.board()
        self.assertTrue(self.b("p-gama-ma")["oculta"])
        self.assertEqual(bd["conta"]["ocultas"], 1)
        brokers.new_broker({"nome": "Gama M&A Fictícia"})                          # cadastrar de novo traz de volta
        self.assertFalse(self.b("p-gama-ma")["oculta"])

    def test_excluir_some_da_lista_e_volta_ao_cadastrar_ou_importar(self):
        self.contato("p-beta-partners", 10)
        r = brokers.add_event({"type": "bk_del", "bid": "p-beta-partners", "on": True})
        self.assertEqual(r, {"id": "p-beta-partners", "excluida": True})          # a tela tira da lista
        bd = brokers.board()
        self.assertNotIn("p-beta-partners", [b["id"] for b in bd["brokers"]])    # nem em "Ver ocultas"
        self.assertEqual(bd["conta"]["ocultas"], 0)
        self.assertNotIn("Beta Partners Fictícia", brokers.nomes())
        self.assertIsNone(self.b("p-beta-partners"))
        volta = brokers.new_broker({"nome": "Beta Partners Fictícia"})             # cadastrar de novo traz de volta
        self.assertEqual(volta["id"], "p-beta-partners")
        self.assertEqual(volta["ultima"], dia(10))                                 # com o histórico
        brokers.add_event({"type": "bk_del", "bid": "p-gama-ma", "on": True})
        r = brokers.importar("Boutique\nGama M&A Fictícia\n".encode("utf-8"), "lista.csv")
        self.assertEqual(r["novas"], 1)                                            # a planilha também traz de volta
        self.assertEqual(len([b for b in brokers.build() if b["nome"] == "Gama M&A Fictícia"]), 1)   # sem duplicar

    def test_contatos_editar_e_apagar(self):
        b = brokers.add_event({"type": "bk_contact", "bid": "p-alfa-capital", "nome": "Pessoa Fictícia", "cargo": "Sócia",
                               "email": "Pessoa@Alfa.example"})
        c = b["contatos"][0]
        self.assertEqual((c["nome"], c["email"]), ("Pessoa Fictícia", "pessoa@alfa.example"))
        b = brokers.add_event({"type": "bk_contact", "bid": "p-alfa-capital", "cid": c["cid"], "nome": "Pessoa Fictícia", "cargo": "Diretora"})
        self.assertEqual((len(b["contatos"]), b["contatos"][0]["cargo"]), (1, "Diretora"))
        b = brokers.add_event({"type": "bk_contact_del", "bid": "p-alfa-capital", "cid": c["cid"]})
        self.assertEqual(b["contatos"], [])

    def test_validacoes(self):
        ruins = [{"type": "bk_int", "bid": "p-alfa-capital", "dia": (HOJE + _dt.timedelta(days=5)).isoformat()},
                 {"type": "bk_int", "bid": "p-alfa-capital", "canal": "pombo"},
                 {"type": "bk_int", "bid": "p-alfa-capital", "dir": "lado"},
                 {"type": "bk_field", "bid": "p-alfa-capital", "field": "email", "value": "não é e-mail"},
                 {"type": "bk_field", "bid": "p-alfa-capital", "field": "prazo", "value": "2"},
                 {"type": "bk_field", "bid": "p-alfa-capital", "field": "cnpj", "value": "1"},
                 {"type": "bk_field", "bid": "../x", "field": "nome", "value": "x"},
                 {"type": "bk_contact", "bid": "p-alfa-capital", "nome": ""}]
        for ev in ruins:
            with self.assertRaises(ValueError, msg=ev):
                pipeline.add_event(ev)


class TestPipeline(BrokersBase):
    def test_eventos_de_broker_nao_viram_deal(self):
        self.items = [item("a.pptx", "scorecard", "Tecnal Equipamentos")]
        antes = len(pipeline.build())
        self.contato("p-alfa-capital", 3)
        brokers.new_broker({"nome": "Delta Advisory Fictícia"})
        self.assertEqual(len(pipeline.build()), antes)

    def test_teaser_recebido_cria_deal_em_teaser(self):
        b = brokers.registrar("p-alfa-capital", {"dia": dia(1), "canal": "email", "dir": "in", "tipo": "teaser",
                                                 "empresa": "Clínica Fictícia Ltda"}, criar_deal=True)
        d = next(x for x in pipeline.build() if x["name"] == "Clínica Fictícia Ltda")
        self.assertEqual((d["stage"], d["origem"], d["broker"]), ("teaser", "broker", "Alfa Capital Fictícia"))
        self.assertEqual((b["n_deals"], b["teasers"]), (1, 1))                     # não conta duas vezes
        self.assertEqual(b["deals"][0]["id"], d["id"])

    def test_deal_do_pipeline_com_o_broker_conta_no_fluxo(self):
        self.items = [item("a.pptx", "scorecard", "Tecnal Equipamentos")]
        ref = pipeline.build()[0]["id"]
        pipeline.add_event({"type": "field", "ref": ref, "field": "origem", "value": "broker"})
        pipeline.add_event({"type": "field", "ref": ref, "field": "broker", "value": "BETA PARTNERS FICTICIA"})
        pipeline.add_event({"type": "stage", "ref": ref, "stage": "nda"})
        b = self.b("p-beta-partners")
        self.assertEqual((b["n_deals"], b["n_avancou"]), (1, 1))
        self.assertEqual(brokers.board()["conta"]["com_deals"], 1)

    def test_teaser_sem_criar_deal_conta_no_fluxo(self):
        b = brokers.registrar("p-gama-ma", {"dia": dia(1), "canal": "email", "dir": "in", "tipo": "teaser", "empresa": "Empresa X"})
        self.assertEqual((b["n_deals"], b["teasers"]), (0, 1))


class TestImportar(BrokersBase):
    def test_csv_com_ponto_e_virgula_acentos_e_linhas_repetidas(self):
        csv_ = ("Boutique;Site;Cidade;UF;Setores;Contato;Cargo\n"
                "Épsilon Fictícia;epsilon.example;Curitiba;PR;Saúde, Educação;Pessoa Um;Sócio\n"
                "Épsilon Fictícia;;;;;Pessoa Dois;Analista\n"
                "Alfa Capital Fictícia;;;;;;\n"
                ";;;;;;\n").encode("cp1252")
        r = brokers.importar(csv_, "lista.csv")
        self.assertEqual((r["novas"], r["repetidas"], r["total"]), (1, 1, 2))
        e = next(b for b in brokers.build() if b["nome"] == "Épsilon Fictícia")
        self.assertEqual((e["uf"], e["site"], e["foco"], [c["nome"] for c in e["contatos"]]),
                         ("PR", "https://epsilon.example", [], ["Pessoa Dois", "Pessoa Um"]))          # setor não entra (12/11)
        self.assertEqual(brokers.importar(csv_, "lista.csv")["novas"], 0)          # importar de novo não duplica

    def test_uma_coluna_so_com_virgula_no_nome(self):
        linhas = brokers.ler_planilha("Name\nRadice Fictícia\nCescon, Barrieu & Cia Fictícia Advogados\n\nSyntagma Fictícia\n".encode("utf-8-sig"), "Broker List.csv")
        self.assertEqual([l["nome"] for l in linhas], ["Radice Fictícia", "Cescon, Barrieu & Cia Fictícia Advogados", "Syntagma Fictícia"])

    def test_tipo_escrito_a_mao(self):
        linhas = brokers.ler_planilha("Account Name;Tipo;Site\nAlfa Fictícia;Broker;alfa.example\nBeta Fictícia;Assessoria;\nGama Fictícia;PE;\n".encode(), "ListACC.csv")
        self.assertEqual([(l["nome"], l.get("tipo"), l.get("site", "")) for l in linhas],
                         [("Alfa Fictícia", "boutique", "https://alfa.example"), ("Beta Fictícia", "assessor", ""), ("Gama Fictícia", "outro", "")])
        b = brokers.new_broker({"nome": "Sem Tipo Fictícia"})
        self.assertEqual((b["tipo"], b["tipo_label"]), ("", "Broker / assessor"))

    def test_planilha_sem_coluna_de_nome(self):
        with self.assertRaises(ValueError):
            brokers.importar(b"Site;Cidade\nx.example;SP\n", "x.csv")


if __name__ == "__main__":
    unittest.main()
