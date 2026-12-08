"""Motor headless (app/claude_cli.py) — helpers puros.

_last_json: extrai o último JSON válido do stream do motor.
_locate_output: acha o arquivo mesmo quando o Claude Code novo o grava no PRÓPRIO
scratchpad (%TEMP%\\claude\\...) em vez do workdir — o gotcha de 13/08.
"""
import os
import sys
import time
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.claude_cli import _last_json, _locate_output  # noqa: E402


class LastJson(unittest.TestCase):
    def test_pega_ultima_linha_json(self):
        txt = 'ruído\n{"a": 1}\nmais ruído\n{"a": 2, "b": 3}'
        self.assertEqual(_last_json(txt), {"a": 2, "b": 3})

    def test_json_embutido_em_texto(self):
        self.assertEqual(_last_json('bla {"x": 10} bla'), {"x": 10})

    def test_sem_json_devolve_none(self):
        self.assertIsNone(_last_json("nenhum json aqui"))

    def test_ignora_linha_json_invalida(self):
        txt = '{quebrado\n{"ok": true}'
        self.assertEqual(_last_json(txt), {"ok": True})


class LocateOutput(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="batis_test_")
        self.workdir = Path(self.tmp) / "work"
        self.workdir.mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    # nomes únicos p/ os testes que varrem subpasta/scratch, senão o rglob no
    # %TEMP%\claude real poderia capturar um arquivo de uma execução de verdade.
    def test_prefere_arquivo_no_workdir(self):
        f = self.workdir / "batis_ut_analysis.json"
        f.write_text("{}", encoding="utf-8")
        got = _locate_output(str(self.workdir), "batis_ut_analysis.json", time.time() - 10)
        self.assertEqual(got, f)

    def test_acha_em_subpasta_do_workdir(self):
        sub = self.workdir / "sub"
        sub.mkdir()
        f = sub / "batis_ut_deals.json"
        f.write_text("{}", encoding="utf-8")
        got = _locate_output(str(self.workdir), "batis_ut_deals.json", time.time() - 10)
        self.assertEqual(got, f)

    def test_ignora_arquivo_anterior_a_run(self):
        f = self.workdir / "sub" / "batis_ut_old.json"
        f.parent.mkdir()
        f.write_text("{}", encoding="utf-8")
        antigo = time.time() - 3600
        os.utime(f, (antigo, antigo))
        # start APÓS o arquivo → não deve ser considerado (evita reusar saída velha)
        got = _locate_output(str(self.workdir), "batis_ut_old.json", time.time())
        self.assertIsNone(got)

    def test_nada_encontrado_devolve_none(self):
        got = _locate_output(str(self.workdir), "batis_ut_missing.json", time.time())
        self.assertIsNone(got)


if __name__ == "__main__":
    unittest.main()
