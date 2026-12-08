"""Histórico compartilhado da equipe (app/jobs.history).

Cobre o bug do "sempre Você": 'meu' é decidido pelo HOST que gerou (estável),
não pelas iniciais (que colidem entre colegas). E o dedupe do mesmo relatório
espelhado na pasta da equipe (colapsa, preferindo a cópia local).
"""
import os
import sys
import json
import time
import tempfile
import shutil
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, jobs  # noqa: E402

MY_HOST = "MinhaMaquina"


class History(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="batis_hist_"))
        self.local = self.tmp / "local"
        self.team = self.tmp / "team"
        self.local.mkdir()
        self.team.mkdir()

        patchers = [
            mock.patch.object(config, "OUTPUTS_DIR", self.local),
            mock.patch.object(config, "output_dirs", lambda: [self.local, self.team]),
            mock.patch.object(config, "ensure_dirs", lambda: None),
            mock.patch("socket.gethostname", lambda: MY_HOST),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _report(self, folder, name, host, analyst="AS", kind="scorecard",
                company="Empresa X", when=None):
        pptx = folder / f"{name}.pptx"
        pptx.write_bytes(b"x" * 2048)
        (folder / f"{name}.json").write_text(json.dumps({
            "company_name": company, "verdict": "APROVADO",
            "_meta": {"host": host, "analyst": analyst, "kind": kind},
        }, ensure_ascii=False), encoding="utf-8")
        if when is not None:
            os.utime(pptx, (when, when))
        return pptx

    def test_meu_pelo_host_nao_pelas_iniciais(self):
        # colega usa as MESMAS iniciais "AS", mas host diferente → NÃO é meu
        self._report(self.local, "meu_rel", host=MY_HOST, analyst="AS")
        self._report(self.team, "rel_colega", host="PcDoThiago", analyst="AS")
        items = {i["file"]: i for i in jobs.history()}
        self.assertTrue(items["meu_rel.pptx"]["mine"])
        self.assertFalse(items["rel_colega.pptx"]["mine"])
        self.assertEqual(items["rel_colega.pptx"]["source"], "equipe")

    def test_dedupe_prefere_local(self):
        # mesmo relatório espelhado nos dois dirs → colapsa em 1, preferindo local
        t = time.time()
        self._report(self.local, "espelhado", host=MY_HOST, when=t)
        self._report(self.team, "espelhado", host=MY_HOST, when=t)
        rows = [i for i in jobs.history() if i["file"] == "espelhado.pptx"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "local")
        self.assertTrue(rows[0]["mine"])

    def test_sem_host_cai_no_is_local(self):
        # relatório antigo sem host no sidecar: 'meu' = está na minha pasta local
        p = self.team / "antigo.pptx"
        p.write_bytes(b"x" * 2048)
        (self.team / "antigo.json").write_text(
            json.dumps({"company_name": "Y", "verdict": ""}), encoding="utf-8")
        row = next(i for i in jobs.history() if i["file"] == "antigo.pptx")
        self.assertFalse(row["mine"])  # está na pasta da equipe

    def test_ignora_locks_do_office(self):
        (self.local / "~$travado.pptx").write_bytes(b"x")
        self._report(self.local, "valido", host=MY_HOST)
        files = {i["file"] for i in jobs.history()}
        self.assertIn("valido.pptx", files)
        self.assertNotIn("~$travado.pptx", files)


if __name__ == "__main__":
    unittest.main()
