"""Busca na web incluída (app/search.py): pelo servidor do MergeDesk, dentro da sessão de IA.

- fora de uma sessão de IA não busca (nada configurado no cliente);
- dentro da sessão manda o termo para /v1/ai/search com o token da sessão (nunca uma chave do cliente);
- erro de rede vira lista vazia (o estudo segue sem as fontes iniciais).
"""
import io
import json
import os
import sys
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import ai, search  # noqa: E402


class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


class BuscaIncluida(unittest.TestCase):
    def tearDown(self):
        ai._TL.s = None

    def test_fora_da_sessao_nao_busca(self):
        ai._TL.s = None
        self.assertIsNone(search.available())
        with mock.patch("urllib.request.urlopen") as uo:
            self.assertEqual(search.search("setor laboratórios"), [])
            uo.assert_not_called()

    def test_dentro_da_sessao_usa_o_servidor_com_o_token(self):
        ai._TL.s = NS(token="sfa_abc")
        self.assertEqual(search.available(), "sfa")
        seen = {}

        def fake(req, timeout=0):
            seen["url"], seen["key"] = req.full_url, req.get_header("X-api-key")
            seen["body"] = json.loads(req.data.decode("utf-8"))
            return _Resp(json.dumps({"results": [{"title": "Mercado", "url": "https://x.com", "snippet": "s"},
                                                 {"title": "", "url": ""}]}).encode("utf-8"))
        with mock.patch.object(ai, "gateway_url", return_value="https://api.teste/v1/ai"), \
                mock.patch("urllib.request.urlopen", side_effect=fake):
            res = search.search("setor laboratórios Brasil", n=6)
        self.assertEqual(seen["url"], "https://api.teste/v1/ai/search")
        self.assertEqual(seen["key"], "sfa_abc")
        self.assertEqual(seen["body"], {"q": "setor laboratórios Brasil", "n": 6})
        self.assertEqual(res, [{"title": "Mercado", "url": "https://x.com", "snippet": "s"}])

    def test_falha_de_rede_vira_lista_vazia(self):
        ai._TL.s = NS(token="sfa_abc")
        with mock.patch("urllib.request.urlopen", side_effect=OSError("sem rede")):
            self.assertEqual(search.search("x"), [])
            self.assertEqual(search.search_brief("x"), "")


if __name__ == "__main__":
    unittest.main()
