"""Erro que ninguém tratou no servidor do app: a tela recebe uma frase clara em JSON (antes chegava "Internal Server
Error" em texto e aparecia "Unexpected token 'I'… is not valid JSON")."""
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import main, tese

RAIZ = Path(__file__).resolve().parents[1]


class TestErroInterno(unittest.TestCase):
    def test_erro_inesperado_vira_mensagem_clara(self):
        cli = TestClient(main.app, raise_server_exceptions=False)
        with mock.patch.object(tese, "lista", side_effect=RuntimeError("falha qualquer")):
            r = cli.get("/api/tese")
        self.assertEqual(r.status_code, 500)
        d = r.json()                                                   # é JSON, não texto
        self.assertEqual(d["error"], main.ERRO_INTERNO)                 # as telas leem "error" ou "detail"
        self.assertEqual(d["detail"], main.ERRO_INTERNO)
        self.assertIn("contato@mergedesk.com.br", d["error"])
        self.assertNotIn("falha qualquer", d["error"])                  # o detalhe técnico fica só no registro

    def test_erro_conhecido_continua_com_a_mensagem_propria(self):
        cli = TestClient(main.app, raise_server_exceptions=False)
        r = cli.post("/api/peers/buscar", json={"setor": "x"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("setor", r.json()["error"])

    def test_tela_tambem_traduz_resposta_ilegivel(self):
        js = (RAIZ / "static" / "dialogo.js").read_text(encoding="utf-8")
        self.assertIn("e instanceof SyntaxError", js)
        self.assertIn(main.ERRO_INTERNO, js)                            # a mesma frase nos dois lados
        html = (RAIZ / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("/static/dialogo.js"), html.index("/static/app.js"))   # carrega antes das telas


if __name__ == "__main__":
    unittest.main()
