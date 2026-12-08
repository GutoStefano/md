"""Atualização da base de empresas baixada pelos clientes (app/rfb_download.py)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import rfb_download as rd


class TestAtualizacao(unittest.TestCase):
    def test_mes_mais_novo(self):
        self.assertEqual(rd.tem_atualizacao({"version": "202607", "sha256": "a"}, {"version": "202611", "sha256": "b"}), "nova")

    def test_mesmo_mes_republicado(self):
        # 05/12/2026: a 202611 foi republicada com o faturamento treinado; quem já tinha a 202611 precisa ver a troca
        self.assertEqual(rd.tem_atualizacao({"version": "202611", "sha256": "a"}, {"version": "202611", "sha256": "b"}), "revisao")

    def test_igual_ou_sem_dados(self):
        self.assertEqual(rd.tem_atualizacao({"version": "202611", "sha256": "a"}, {"version": "202611", "sha256": "a"}), "")
        self.assertEqual(rd.tem_atualizacao({"version": "202611"}, {"version": "202611", "sha256": "b"}), "")
        self.assertEqual(rd.tem_atualizacao(None, {"version": "202611", "sha256": "b"}), "")
        self.assertEqual(rd.tem_atualizacao({"version": "202611", "sha256": "a"}, None), "")
        self.assertEqual(rd.tem_atualizacao({"version": "202611", "sha256": "a"}, {"version": "202607", "sha256": "b"}), "")

    def test_status_avisa_revisao(self):
        loc = {"version": "202611", "sha256": "a", "file": "x", "size": 1}
        rem = {"version": "202611", "sha256": "b", "size": 2, "parts": [{}], "label": "Receita Federal 11/2026"}
        with mock.patch.object(rd, "local_info", return_value=loc), mock.patch.object(rd, "remote_info", return_value=rem):
            st = rd.status()
        self.assertTrue(st["update"])
        self.assertTrue(st["revisao"])

    def test_nome_final_nao_sobrescreve_o_arquivo_em_uso(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(rd, "RFB_DIR", Path(td)):
            self.assertEqual(rd.nome_final("202611", "abcdef0123"), "rfb_base_202611.parquet")
            (Path(td) / "rfb_base_202611.parquet").write_bytes(b"x")
            self.assertEqual(rd.nome_final("202611", "abcdef0123"), "rfb_base_202611_rabcdef01.parquet")


if __name__ == "__main__":
    unittest.main()
