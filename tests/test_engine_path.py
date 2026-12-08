import sys
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import claude_cli


class TestEnginePath(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "Claude" / "claude-code"
        self.old = root / "2.1.289" / "e1f0154146bb" / "claude.exe"
        self.new = root / "2.1.300" / "a9c2d7e01f33" / "claude.exe"
        for p in (self.old, self.new):
            p.parent.mkdir(parents=True)
            p.write_bytes(b"MZ")
        self.env = mock.patch.dict(os.environ, {"APPDATA": self.tmp.name, "LOCALAPPDATA": ""})
        self.env.start()
        self.which = mock.patch.object(claude_cli.shutil, "which", return_value=None)
        self.which.start()

    def tearDown(self):
        self.which.stop()
        self.env.stop()
        self.tmp.cleanup()

    def _find(self, override):
        with mock.patch.object(claude_cli.config, "load_config", return_value={"engine_path": override}):
            return claude_cli.find_engine()

    def test_caminho_com_versao_nao_prende_na_versao_velha(self):
        self.assertTrue(claude_cli.is_managed_path(str(self.old)))
        self.assertEqual(self._find(str(self.old)), str(self.new))

    def test_sem_caminho_usa_a_mais_nova(self):
        self.assertEqual(self._find(""), str(self.new))

    def test_caminho_personalizado_continua_valendo(self):
        custom = Path(self.tmp.name) / "Ferramentas" / "claude.exe"
        custom.parent.mkdir()
        custom.write_bytes(b"MZ")
        self.assertFalse(claude_cli.is_managed_path(str(custom)))
        self.assertEqual(self._find(str(custom)), str(custom))


if __name__ == "__main__":
    unittest.main()
