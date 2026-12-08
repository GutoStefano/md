import os
import sys
import socket
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import team_cloud


class TestAuthor(unittest.TestCase):
    def test_nome_gravado_no_relatorio_vence(self):
        self.assertEqual(team_cloud.author("  Maria   Souza ", "PC-QUALQUER"), "Maria Souza")

    def test_relatorio_antigo_deste_computador_usa_meu_nome(self):
        with mock.patch.object(team_cloud.config, "user_name", return_value="Augusto"):
            self.assertEqual(team_cloud.author("", socket.gethostname()), "Augusto")

    def test_relatorio_antigo_de_colega_usa_nome_da_equipe(self):
        devs = [{"name": "DESKTOP-THIAGO", "person": "Thiago"}, {"name": "NOTE-SEM-NOME", "person": ""}]
        with mock.patch.dict(team_cloud._status, {"devices": devs}):
            self.assertEqual(team_cloud.author("", "desktop-thiago"), "Thiago")
            self.assertEqual(team_cloud.author("", "NOTE-SEM-NOME"), "")    # tela mostra o computador
            self.assertEqual(team_cloud.author("", "OUTRO-PC"), "")

    def test_modo_pasta_nome_dos_colegas_pela_pasta_da_equipe(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            with mock.patch.object(team_cloud.config, "team_dir", return_value=td), \
                 mock.patch.object(team_cloud.config, "user_name", return_value="Augusto"), \
                 mock.patch.dict(team_cloud._status, {"devices": []}):
                team_cloud._people_cache["t"] = 0.0
                team_cloud.publish_name_to_folder()                          # este PC publica o próprio nome
                (td / "_pessoas" / "PC-COLEGA.json").write_text('{"host": "PC-COLEGA", "name": "Thiago"}', encoding="utf-8")
                team_cloud._people_cache["t"] = 0.0
                self.assertTrue((td / "_pessoas").is_dir())
                self.assertEqual(team_cloud.author("", "pc-colega"), "Thiago")
                with mock.patch.object(team_cloud.config, "user_name", return_value=""):
                    team_cloud.publish_name_to_folder()                      # apagou o nome: some da pasta
                self.assertEqual([f.name for f in (td / "_pessoas").glob("*.json")], ["PC-COLEGA.json"])


if __name__ == "__main__":
    unittest.main()
