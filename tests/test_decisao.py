"""Decisão humana sobre a Análise (app/decisao.py): o app não decide PASS / FURTHER EXPLORE, quem decide registra.
Tudo numa pasta temporária: pipeline, saídas e pasta da equipe de mentira; o PDF não é refeito (regerar_pdf=False)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import config, decisao, pipeline, team_cloud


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

    def analise(self, nome="Projeto Teste", **extra):
        a = {"company_name": "Empresa Teste", "verdict": "PASS", "_meta": {"kind": "scorecard"}, **extra}
        (self.out / f"{nome}.json").write_text(json.dumps(a), encoding="utf-8")
        return nome


class TestDecidir(Base):
    def test_registra_evento_e_grava_no_json(self):
        ref = self.analise()
        r = decisao.decidir(ref + ".pdf", "FURTHER EXPLORE", "  bom   setor  ", regerar_pdf=False)
        self.assertEqual((r["ref"], r["decisao"], r["por"], r["nota"]), (ref, "FURTHER EXPLORE", "Ana", "bom setor"))
        a = json.loads((self.out / f"{ref}.json").read_text(encoding="utf-8"))
        self.assertEqual(a["verdict"], "FURTHER EXPLORE")
        self.assertEqual(a["_meta"]["decisao"]["por"], "Ana")
        self.assertEqual(decisao.mapa()[ref]["decisao"], "FURTHER EXPLORE")

    def test_a_mais_recente_vale_e_vazio_volta_a_pendente(self):
        ref = self.analise()
        decisao.decidir(ref, "PASS", regerar_pdf=False)
        decisao.decidir(ref, "FURTHER EXPLORE", regerar_pdf=False)
        self.assertEqual(decisao.mapa()[ref]["decisao"], "FURTHER EXPLORE")
        decisao.decidir(ref, "", regerar_pdf=False)
        self.assertEqual(decisao.mapa()[ref]["decisao"], "")
        a = json.loads((self.out / f"{ref}.json").read_text(encoding="utf-8"))
        self.assertEqual(a["verdict"], "")
        self.assertNotIn("decisao", a["_meta"])

    def test_recusa_decisao_invalida_outro_tipo_e_analise_inexistente(self):
        ref = self.analise()
        with self.assertRaises(ValueError):
            decisao.decidir(ref, "TALVEZ", regerar_pdf=False)
        raiox = self.analise("Raio X", _meta={"kind": "raiox"})
        with self.assertRaises(ValueError):
            decisao.decidir(raiox, "PASS", regerar_pdf=False)
        with self.assertRaises(ValueError):
            decisao.decidir("Nao Existe", "PASS", regerar_pdf=False)
        self.assertEqual(decisao.mapa(), {})

    def test_nota_limitada_e_ref_validada(self):
        base = {"id": "x", "t": "2026-12-03T10:00:00", "by": "Ana", "m": "pc", "type": "an_decisao"}
        ev = decisao.clean_event({"ref": "Projeto Teste", "decisao": "pass", "nota": "a" * 500}, base)
        self.assertEqual((ev["decisao"], len(ev["nota"])), ("PASS", 300))
        with self.assertRaises(ValueError):
            decisao.clean_event({"ref": "../fora", "decisao": "PASS"}, base)

    def test_decisao_nao_entra_como_deal_no_pipeline(self):
        ref = self.analise()
        decisao.decidir(ref, "PASS", regerar_pdf=False)
        with mock.patch("app.home._collect", return_value=[]):
            self.assertEqual(pipeline.build(), [])


class TestSobrepor(unittest.TestCase):
    def test_humana_automatica_e_pendente(self):
        dec = {"A": {"decisao": "PASS", "por": "Ana", "em": "2026-12-03T10:00", "nota": ""}}
        it = decisao.sobrepor({}, "A", dec, "FURTHER EXPLORE")
        self.assertEqual((it["verdict"], it["decisao"]["auto"], it["decisao"]["por"]), ("PASS", False, "Ana"))
        it = decisao.sobrepor({}, "B", dec, "PASS")
        self.assertEqual((it["verdict"], it["decisao"]["auto"]), ("PASS", True))
        it = decisao.sobrepor({}, "C", dec, "")
        self.assertEqual((it["verdict"], it["decisao"]), ("", None))


if __name__ == "__main__":
    unittest.main()
