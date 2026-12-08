"""Troca única Opus 4.x -> Opus 5.5 na configuração salva (app/config.py, out/2026).

- quem estava no Opus 4.8 passa para o 5.5 uma vez, e isso fica gravado (model_rev = 1);
- quem depois escolher o 4.8 de propósito não é trocado de novo;
- quem usa outro modelo (ex.: Sonnet) não é tocado;
- o resto da configuração (chave, esforço) continua igual.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config  # noqa: E402


class MigracaoModelo(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "config.json"
        self.patches = [mock.patch.object(config, "CONFIG_PATH", self.path),
                        mock.patch.object(config, "ensure_dirs", lambda: None),
                        mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.dir.cleanup()

    def _save(self, d):
        self.path.write_text(json.dumps(d), encoding="utf-8")

    def _disk(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_opus48_vira_55_uma_vez_e_mantem_o_resto(self):
        self._save({"model": "claude-opus-4-8", "effort": "low", "anthropic_api_key": "sk-x"})
        cfg = config.load_config()
        self.assertEqual(cfg["model"], "claude-opus-5-5")
        self.assertEqual(cfg["effort"], "low")
        disk = self._disk()
        self.assertEqual((disk["model"], disk["model_rev"], disk["anthropic_api_key"]),
                         ("claude-opus-5-5", 1, "sk-x"))

    def test_quem_volta_para_o_48_nao_e_trocado_de_novo(self):
        self._save({"model": "claude-opus-4-8", "model_rev": 1})
        self.assertEqual(config.load_config()["model"], "claude-opus-4-8")

    def test_sonnet_nao_e_tocado(self):
        self._save({"model": "claude-sonnet-4-6"})
        self.assertEqual(config.load_config()["model"], "claude-sonnet-4-6")
        self.assertEqual(self._disk()["model_rev"], 1)

    def test_instalacao_nova_ja_vem_no_55(self):
        cfg = config.load_config()
        self.assertEqual((cfg["model"], cfg["effort"]), ("claude-opus-5-5", "medium"))
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
