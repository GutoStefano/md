import datetime as _dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import pipeline, team_cloud


def item(file, kind, company, cnpj="", days=1, verdict="", **kw):
    d = {"file": file, "kind": kind, "company": company, "cnpj": cnpj, "verdict": verdict,
         "mtime": _dt.datetime.now() - _dt.timedelta(days=days), "risco": "", "uf": "SP", "cidade": "", "setor": "",
         "receita": None, "ebitda": None, "margem": None, "ev5x": None, "author": "Ana", "host": "PC-ANA", "mine": True}
    d.update(kw)
    return d


class PipelineBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.team = root / "equipe"
        self.team.mkdir()
        self.items = []
        self.patches = [
            mock.patch.object(pipeline, "DIR", root / "pipeline"),
            mock.patch.object(pipeline, "CLOUD_CACHE", root / "nuvem"),
            mock.patch.object(pipeline.config, "team_dir", return_value=self.team),
            mock.patch.object(pipeline, "machine", return_value="pcana0000000000a"),
            mock.patch.object(pipeline, "who", return_value="Ana"),
            mock.patch("app.home._collect", side_effect=lambda: list(self.items)),
            mock.patch.object(team_cloud, "sync_soon", lambda: None),
            mock.patch.object(pipeline.config, "lado", return_value="compra"),   # não depende do lado escolhido neste PC
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()


class TestAgrupamento(PipelineBase):
    def test_cnpj_une_scorecard_raiox_e_transacoes(self):
        self.items = [item("a.pptx", "scorecard", "Loglife (Sure Logística Ltda)", verdict="FURTHER EXPLORE"),
                      item("b.pdf", "raiox", "LOGLIFE LTDA", cnpj="12345678000199"),
                      item("c.pdf", "transacoes", "Loglife Ltda.", cnpj="12.345.678/0001-99")]
        deals = pipeline.build()
        self.assertEqual(len(deals), 1)
        d = deals[0]
        self.assertEqual(d["cnpj"], "12345678000199")
        self.assertEqual(sorted(d["kinds"]), ["raiox", "scorecard", "transacoes"])
        self.assertEqual(d["stage"], "triagem")
        self.assertEqual(d["verdict"], "FURTHER EXPLORE")

    def test_nomes_genericos_nao_se_misturam(self):
        self.items = [item("a.pptx", "scorecard", "Grupo Alfa"), item("b.pptx", "scorecard", "Grupo Beta"),
                      item("c.pdf", "setor", "Laticínios no Brasil")]          # estudo setorial não vira deal
        self.assertEqual(sorted(d["name"] for d in pipeline.build()), ["Grupo Alfa", "Grupo Beta"])


class TestEventos(PipelineBase):
    def test_etapa_nota_tarefa_e_dois_computadores(self):
        self.items = [item("a.pptx", "scorecard", "Tecnal Equipamentos")]
        ref = pipeline.build()[0]["id"]
        pipeline.add_event({"type": "stage", "ref": ref, "stage": "nda"})
        n = pipeline.add_event({"type": "note", "ref": ref, "text": "Dono quer vender em 2027"})
        t = pipeline.add_event({"type": "task", "ref": ref, "text": "Pedir DRE 2025", "due": "2026-10-20"})
        # um colega (outro computador) move para CIM depois, pela pasta da equipe
        later = (_dt.datetime.now().astimezone() + _dt.timedelta(minutes=5)).isoformat(timespec="seconds")
        (self.team / pipeline.TEAM_SUB / "pcthiago0000000b.json").write_text(json.dumps({"events": [
            {"id": "f" * 16, "t": later, "by": "Thiago", "m": "pcthiago0000000b", "type": "stage", "ref": ref, "stage": "cim"},
            {"id": "e" * 16, "t": later, "by": "Thiago", "m": "pcthiago0000000b", "type": "task_done", "ref": ref,
             "target": t["id"], "done": True}]}), encoding="utf-8")
        d = pipeline.find(ref)
        self.assertEqual((d["stage"], d["stage_by"]), ("cim", "Thiago"))
        self.assertEqual(d["notes"][0]["text"], "Dono quer vender em 2027")
        self.assertTrue(d["tasks"][0]["done"])
        self.assertEqual(d["n_open"], 0)
        pipeline.add_event({"type": "note_del", "ref": ref, "target": n["id"]})
        self.assertEqual(pipeline.find(ref)["notes"], [])
        self.assertTrue((self.team / pipeline.TEAM_SUB / "pcana0000000000a.json").exists())   # espelhou na pasta

    def test_juntar_mover_ocultar(self):
        self.items = [item("a.pptx", "scorecard", "CBRdoc"), item("b.pptx", "scorecard", "Purilub"),
                      item("c.pdf", "setor", "Equipamentos de laboratório")]
        ids = {d["name"]: d["id"] for d in pipeline.build()}
        pipeline.add_event({"type": "link", "ref": ids["CBRdoc"], "file": "c.pdf"})         # anexa o estudo
        pipeline.add_event({"type": "merge", "ref": ids["CBRdoc"], "other": ids["Purilub"]})
        deals = pipeline.build()
        self.assertEqual(len(deals), 1)
        self.assertEqual(sorted(f["file"] for f in deals[0]["files"]), ["a.pptx", "b.pptx", "c.pdf"])
        pipeline.add_event({"type": "hide", "ref": ids["Purilub"], "on": True})
        self.assertTrue(pipeline.board()["deals"][0]["hidden"])

    def test_empresa_nova_pelo_cnpj_nao_duplica(self):
        d1 = pipeline.new_deal("Padrão Indústria", "11222333000181", "contato", {"uf": "MG"})
        d2 = pipeline.new_deal("", "11.222.333/0001-81")
        self.assertEqual(d1["id"], d2["id"])
        self.assertEqual((d1["stage"], d1["uf"], d1["cnpj_fmt"]), ("contato", "MG", "11.222.333/0001-81"))
        self.items = [item("x.pdf", "raiox", "PADRAO INDUSTRIA LTDA", cnpj="11222333000181")]
        self.assertEqual(len(pipeline.build()), 1)                        # o Raio-X cai na mesma pasta

    def test_coluna_teaser_entre_contato_e_nda(self):
        ids = [s for s, _ in pipeline.STAGES]
        self.assertEqual(ids[:4], ["triagem", "contato", "teaser", "nda"])
        self.assertEqual([s["id"] for s in pipeline.board()["stages"]], ids)          # o quadro mostra a coluna nova
        self.assertIn("teaser", pipeline.ACTIVE_STAGES)                             # parada no teaser também avisa
        # empresa analisada e nunca adicionada à mão: cai em Triagem
        self.items = [item("a.pptx", "scorecard", "Tecnal Equipamentos", cnpj="11222333000181")]
        d = pipeline.build()[0]
        self.assertEqual(d["stage"], "triagem")
        pipeline.add_event({"type": "stage", "ref": d["id"], "stage": "teaser"})
        self.assertEqual(pipeline.find(d["id"])["stage"], "teaser")
        # quem foi de Contato direto para o NDA conta como se tivesse passado pelo Teaser (funil do relatório)
        pipeline.add_event({"type": "stage", "ref": d["id"], "stage": "nda"})
        self.assertTrue(pipeline.find(d["id"])["reach"].get("teaser"))

    def test_adicionada_a_mao_nao_volta_para_triagem_ao_analisar(self):
        d1 = pipeline.new_deal("Padrão Indústria", "11222333000181", "teaser")
        self.assertEqual(d1["stage"], "teaser")
        self.items = [item("s.pptx", "scorecard", "Padrão Indústria Ltda", cnpj="11.222.333/0001-81", verdict="FURTHER EXPLORE")]
        deals = pipeline.build()
        self.assertEqual(len(deals), 1)                                              # a análise entra na mesma pasta
        self.assertEqual((deals[0]["stage"], deals[0]["verdict"]), ("teaser", "FURTHER EXPLORE"))

    def test_eventos_invalidos(self):
        for bad in ({"type": "stage", "ref": "nome:x y", "stage": "fechado"}, {"type": "x", "ref": "nome:ab"},
                    {"type": "note", "ref": "../../etc", "text": "oi"}, {"type": "field", "ref": "nome:ab", "field": "cnpj", "value": "123"}):
            with self.assertRaises(ValueError):
                pipeline.add_event(bad)


class TestNovidades(PipelineBase):
    def _colega(self, events):
        (self.team / pipeline.TEAM_SUB).mkdir(exist_ok=True)
        (self.team / pipeline.TEAM_SUB / "pcthiago0000000b.json").write_text(json.dumps({"events": events}), encoding="utf-8")

    @staticmethod
    def _ago(days):
        return (_dt.datetime.now().astimezone() - _dt.timedelta(days=days)).isoformat(timespec="seconds")

    def test_parado_e_tempo_em_cada_etapa(self):
        self.items = [item("a.pptx", "scorecard", "Arkmeds", days=40)]
        ref = pipeline.build()[0]["id"]
        self._colega([{"id": "1" * 16, "t": self._ago(30), "by": "Thiago", "m": "x", "type": "stage", "ref": ref, "stage": "contato"},
                      {"id": "2" * 16, "t": self._ago(25), "by": "Thiago", "m": "x", "type": "stage", "ref": ref, "stage": "nda"}])
        d = pipeline.find(ref)
        self.assertTrue(d["stale"])
        self.assertEqual(d["idle_days"], 25)
        dias = {s["stage"]: s["days"] for s in d["stage_days"]}
        self.assertAlmostEqual(dias["triagem"], 10, delta=0.1)
        self.assertAlmostEqual(dias["contato"], 5, delta=0.1)
        self.assertAlmostEqual(dias["nda"], 25, delta=0.1)
        self.assertIsNotNone(d["reach"].get("contato"))
        pipeline.add_event({"type": "note", "ref": ref, "text": "Liguei hoje"})       # mexeu: deixa de estar parado
        self.assertFalse(pipeline.find(ref)["stale"])

    def test_datas_ajustadas_no_calendario(self):
        self.items = [item("a.pptx", "scorecard", "Arkmeds", days=40)]
        ref = pipeline.build()[0]["id"]
        t_nda = self._ago(25)
        self._colega([{"id": "1" * 16, "t": self._ago(30), "by": "Thiago", "m": "x", "type": "stage", "ref": ref, "stage": "contato"},
                      {"id": "2" * 16, "t": t_nda, "by": "Thiago", "m": "x", "type": "stage", "ref": ref, "stage": "nda"}])
        d = pipeline.find(ref)
        self.assertEqual([s["key"] for s in d["timeline"]], ["inicio", "1" * 16, "2" * 16])
        dia = lambda n: (_dt.date.today() - _dt.timedelta(days=n)).isoformat()
        # encurta o Contato (a NDA começa antes) e muda o início da Triagem
        pipeline.add_event({"type": "datas", "ref": ref, "starts": {"2" * 16: dia(28), "inicio": dia(35)}})
        d = pipeline.find(ref)
        dias = {s["stage"]: s["days"] for s in d["stage_days"]}
        self.assertAlmostEqual(dias["triagem"], 5, delta=0.6)
        self.assertAlmostEqual(dias["contato"], 2, delta=0.6)
        self.assertAlmostEqual(dias["nda"], 28, delta=0.6)
        tl = {s["stage"]: s for s in d["timeline"]}
        self.assertTrue(tl["nda"]["ajustada"] and tl["triagem"]["ajustada"] and not tl["contato"]["ajustada"])
        self.assertEqual(d["stage_at"][:10], dia(28))                     # o "desde" da etapa atual acompanha
        self.assertIn("ajustou as datas do calendário", [a["what"] for a in d["activity"]])
        self.assertEqual(d["stage_log"][1]["t"][:10], dia(28))
        # o histórico original continua: o evento de etapa não mudou
        evs = json.loads((self.team / pipeline.TEAM_SUB / "pcthiago0000000b.json").read_text(encoding="utf-8"))["events"]
        self.assertEqual((evs[1]["stage"], evs[1]["t"]), ("nda", t_nda))
        meus = pipeline._read_file(pipeline.own_path())
        self.assertEqual([e["type"] for e in meus if e["ref"] == ref], ["datas"])      # a correção é um evento novo
        # uma data que inverteria a ordem não inverte: a etapa nunca começa antes da anterior
        pipeline.add_event({"type": "datas", "ref": ref, "starts": {"1" * 16: dia(20)}})
        d = pipeline.find(ref)
        starts = [s["start"] for s in d["timeline"]]
        self.assertEqual(starts, sorted(starts))
        for ruim in ({"inicio": (_dt.date.today() + _dt.timedelta(days=2)).isoformat()}, {"inicio": "2026-13-01"}, {"x" * 16: dia(3)},
                     {"inicio": "ontem"}, {}):
            with self.assertRaises(ValueError):
                pipeline.add_event({"type": "datas", "ref": ref, "starts": ruim})

    def test_codinome_do_projeto(self):
        self.items = [item("a.pptx", "scorecard", "Loglife Ltda", project="Express"),
                      item("b.pptx", "scorecard", "Projeto Atlas", project="Atlas")]
        ds = {d["name"]: d for d in pipeline.build()}
        self.assertEqual(ds["Loglife Ltda"]["project"], "Projeto Express")
        self.assertEqual(ds["Projeto Atlas"]["project"], "")             # o nome já é o codinome: não repete
        ref = ds["Loglife Ltda"]["id"]
        pipeline.add_event({"type": "field", "ref": ref, "field": "projeto", "value": "Projeto Nexus"})
        self.assertEqual(pipeline.find(ref)["project"], "Projeto Nexus")
        pipeline.add_event({"type": "field", "ref": ref, "field": "projeto", "value": ""})
        self.assertEqual(pipeline.find(ref)["project"], "")              # removido de propósito

    def test_triagem_antiga_nao_conta_como_parada(self):
        self.items = [item("a.pptx", "scorecard", "Topgen", days=90)]
        self.assertFalse(pipeline.build()[0]["stale"])

    def test_motivo_do_descarte_e_correcao(self):
        self.items = [item("a.pptx", "scorecard", "Purilub")]
        ref = pipeline.build()[0]["id"]
        pipeline.add_event({"type": "stage", "ref": ref, "stage": "nda"})
        pipeline.add_event({"type": "stage", "ref": ref, "stage": "descartado", "reason": "preco", "reason_note": "pediu 9x"})
        d = pipeline.find(ref)
        self.assertEqual((d["discard"]["reason"], d["discard"]["label"], d["discard"]["from"]), ("preco", "Preço / valuation", "nda"))
        since = d["stage_at"]
        pipeline.add_event({"type": "stage", "ref": ref, "stage": "descartado", "reason": "dono"})   # corrige o motivo
        d = pipeline.find(ref)
        self.assertEqual((d["discard"]["reason"], d["stage_at"]), ("dono", since))   # não "reinicia" o tempo na etapa
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "stage", "ref": ref, "stage": "descartado", "reason": "nao-existe"})
        pipeline.add_event({"type": "stage", "ref": ref, "stage": "contato"})
        self.assertEqual(pipeline.find(ref)["discard"], {})                           # voltou ao funil

    def test_empresa_nova_com_codinome_do_projeto(self):
        from app import main, pubdata
        with mock.patch.object(pubdata, "cnpj", return_value={"razao_social": "PADRAO INDUSTRIA LTDA", "municipio": "BELO HORIZONTE", "uf": "MG"}):
            d = main.pipeline_new({"cnpj": "11.222.333/0001-81", "projeto": "Atlas", "stage": "contato", "broker": "Boutique X"})
        self.assertEqual((d["project"], d["stage"], d["broker"], d["cidade"]), ("Projeto Atlas", "contato", "Boutique X", "Belo Horizonte"))
        with mock.patch.object(pubdata, "cnpj", return_value={}):
            d2 = main.pipeline_new({"name": "Sem Projeto Ltda"})
        self.assertEqual(d2["project"], "")

    def test_origem_broker_e_prospeccao(self):
        self.items = [item("a.pptx", "scorecard", "CBRdoc")]
        ref = pipeline.build()[0]["id"]
        pipeline.add_event({"type": "field", "ref": ref, "field": "origem", "value": "broker"})
        pipeline.add_event({"type": "field", "ref": ref, "field": "broker", "value": "Boutique X"})
        d = pipeline.find(ref)
        self.assertEqual((d["origem_label"], d["broker"]), ("Broker / assessor", "Boutique X"))
        with self.assertRaises(ValueError):
            pipeline.add_event({"type": "field", "ref": ref, "field": "origem", "value": "jornal"})
        r = pipeline.bulk_add([{"cnpj": "11222333000181", "razao_social": "PADRAO INDUSTRIA LTDA", "nome_fantasia": "Padrão",
                                "uf": "MG", "setor": "Fabricação de tintas", "cnae": "2071100"},
                               {"cnpj": "11.222.333/0001-81", "razao_social": "PADRAO INDUSTRIA LTDA"},
                               {"cnpj": "123"}], "contato")
        self.assertEqual((r["added"], r["existing"]), (1, 1))
        p = pipeline.find("cnpj:11222333000181")
        self.assertEqual((p["name"], p["stage"], p["origem"], p["uf"], p["setor"]), ("Padrão", "contato", "prospeccao", "MG", "Fabricação de tintas"))
        self.items.append(item("b.pptx", "scorecard", "Padrão Indústria Ltda"))      # análise depois cai na mesma pasta
        self.assertEqual(len([d for d in pipeline.build() if d["name"] == "Padrão"]), 1)
        self.assertEqual(len(pipeline.build()), 2)

    def test_relatorio_para_investidores(self):
        from app import pipeline_report as pr
        self.items = [item("a.pptx", "scorecard", "Loglife", days=50), item("b.pptx", "scorecard", "Arkmeds", days=40),
                      item("c.pptx", "scorecard", "Topgen", days=20)]
        ids = {d["name"]: d["id"] for d in pipeline.build()}
        self._colega([
            {"id": "1" * 16, "t": self._ago(35), "by": "T", "m": "x", "type": "stage", "ref": ids["Loglife"], "stage": "nda"},
            {"id": "2" * 16, "t": self._ago(10), "by": "T", "m": "x", "type": "stage", "ref": ids["Loglife"], "stage": "loi"},
            {"id": "3" * 16, "t": self._ago(5), "by": "T", "m": "x", "type": "stage", "ref": ids["Arkmeds"], "stage": "descartado", "reason": "dono"},
            {"id": "4" * 16, "t": self._ago(5), "by": "T", "m": "x", "type": "field", "ref": ids["Loglife"], "field": "origem", "value": "broker"},
            {"id": "5" * 16, "t": self._ago(5), "by": "T", "m": "x", "type": "field", "ref": ids["Loglife"], "field": "broker", "value": "Boutique X"}])
        with mock.patch("app.home._collect", side_effect=lambda: list(self.items)):
            md, label = pr.build_markdown("tudo")
            self.assertIn("triou **3** empresa(s)", md)
            self.assertIn("enviou **1** LOI(s)", md)
            self.assertIn("Dono não quer vender", md)
            self.assertIn("| Broker / assessor | 1 | 1 (100%) | 1 |", md)
            self.assertIn("| Boutique X | 1 | 1 |", md)
            self.assertIn("### Loglife · LOI", md)
            md2, _ = pr.build_markdown("30d", anon=True)
            self.assertNotIn("Loglife", md2)
            self.assertIn("Empresa A", md2)
        a, b, lbl = pr.period("trimestre_anterior")
        self.assertEqual((a.day, (b + _dt.timedelta(seconds=1)).day), (1, 1))
        self.assertIn("trimestre", lbl)
        with self.assertRaises(ValueError):
            pr.period("custom", "", "")


class TestNuvem(PipelineBase):
    """O pipeline vai criptografado para a nuvem e volta quando o colega muda o dele."""

    def test_envia_o_meu_e_baixa_o_do_colega_quando_muda(self):
        key = os.urandom(32)
        store, listing = {}, {"objects": [], "deleted": []}

        def fake_bin(method, path, data=None, headers=None, timeout=0):
            if method == "POST":
                store[headers["X-Obj-Id"]] = data
                return b"{}"
            return store[path.rsplit("/", 1)[1]]

        state = {}
        with mock.patch.object(team_cloud, "_bin", side_effect=fake_bin), \
             mock.patch.object(team_cloud, "_call", return_value=(200, listing)), \
             mock.patch.object(team_cloud, "team_key", return_value=key), \
             mock.patch.object(team_cloud, "_ident", return_value=("K", "pcana0000000000a")), \
             mock.patch.object(team_cloud, "_load_state", side_effect=lambda: json.loads(json.dumps(state or {"downloaded": {}, "uploaded": {}, "queue": []}))), \
             mock.patch.object(team_cloud, "_save_state", side_effect=lambda st: (state.clear(), state.update(st))), \
             mock.patch.dict(team_cloud._status, {"state": "pronto"}), \
             mock.patch.object(team_cloud, "CACHE", Path(self.tmp.name) / "cache"):
            self.items = [item("a.pptx", "scorecard", "Arkmeds")]
            ref = pipeline.build()[0]["id"]
            pipeline.add_event({"type": "stage", "ref": ref, "stage": "loi"})
            team_cloud._sync_once()
            own_oid = team_cloud.obj_id(key, "_pipeline_pcana0000000000a.json")
            self.assertIn(own_oid, store)                                   # enviei o meu (cifrado)
            self.assertNotIn(b"Arkmeds", store[own_oid])
            # colega publica o dele; depois atualiza
            def publish(stage, ts):
                name = "_pipeline_pcthiago0000000b.json"
                oid = team_cloud.obj_id(key, name)
                body = json.dumps({"events": [{"id": "a" * 16, "t": "2099-01-01T00:00:00+00:00", "by": "Thiago",
                                               "m": "pcthiago0000000b", "type": "stage", "ref": ref, "stage": stage}]}).encode()
                store[oid] = team_cloud.seal(key, oid, name, body, 0)
                listing["objects"] = [{"id": own_oid, "ts": "t0", "by": "pcana0000000000a"}, {"id": oid, "ts": ts, "by": "pcthiago0000000b"}]
            publish("cim", "t1")
            team_cloud._sync_once()
            self.assertEqual(pipeline.find(ref)["stage"], "cim")
            publish("nda", "t2")
            team_cloud._sync_once()
            self.assertEqual(pipeline.find(ref)["stage"], "nda")


if __name__ == "__main__":
    unittest.main()
