"""Login da web pelo Supabase, com a resposta dele simulada: chave só no apikey e o pedido no formato do código por e-mail."""
import asyncio
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

_D = tempfile.mkdtemp(prefix="web_auth_")
os.environ.setdefault("SFA_DATA_ROOT", _D)      # settings cria uma chave de desenvolvimento ao importar

import httpx  # noqa: E402

from web import auth  # noqa: E402

CHAVE = "sb_publishable_exemplo"
_Real = httpx.AsyncClient


def tearDownModule():
    shutil.rmtree(_D, ignore_errors=True)


class TestSupabase(unittest.TestCase):
    def _rodar(self, resposta, chamada):
        pedidos = []

        def app(req):
            pedidos.append(req)
            return resposta
        cli = lambda **kw: _Real(transport=httpx.MockTransport(app), **kw)  # noqa: E731
        with mock.patch.object(auth.httpx, "AsyncClient", cli):
            return asyncio.run(chamada(auth.SupabaseAuth("https://proj.supabase.co", CHAVE))), pedidos[0]

    def test_chave_nova_vai_so_no_apikey(self):
        _, req = self._rodar(httpx.Response(200, json={}), lambda a: a.send("ana@acme.com.br"))
        self.assertEqual(req.headers["apikey"], CHAVE)
        self.assertNotIn("authorization", req.headers)

    def test_pede_o_codigo_criando_a_conta_no_primeiro_acesso(self):
        _, req = self._rodar(httpx.Response(200, json={}), lambda a: a.send("ana@acme.com.br"))
        self.assertEqual(str(req.url), "https://proj.supabase.co/auth/v1/otp")
        self.assertEqual(json.loads(req.content), {"email": "ana@acme.com.br", "create_user": True})

    def test_confere_o_codigo_pelo_tipo_email(self):
        email, req = self._rodar(httpx.Response(200, json={"user": {"email": "Ana@Acme.com.br"}}), lambda a: a.verify("ana@acme.com.br", "123456"))
        self.assertEqual(email, "ana@acme.com.br")
        self.assertEqual(str(req.url), "https://proj.supabase.co/auth/v1/verify")
        self.assertEqual(json.loads(req.content), {"type": "email", "email": "ana@acme.com.br", "token": "123456"})
        self.assertNotIn("authorization", req.headers)

    def test_codigo_errado_e_outro_email_nao_entram(self):
        with self.assertRaises(auth.AuthError):
            self._rodar(httpx.Response(403, json={}), lambda a: a.verify("ana@acme.com.br", "000000"))
        with self.assertRaises(auth.AuthError):
            self._rodar(httpx.Response(200, json={"user": {"email": "outra@acme.com.br"}}), lambda a: a.verify("ana@acme.com.br", "123456"))

    def test_limite_do_supabase_vira_aviso_claro(self):
        with self.assertRaises(auth.AuthError) as e:
            self._rodar(httpx.Response(429, json={}), lambda a: a.send("ana@acme.com.br"))
        self.assertIn("Aguarde alguns minutos", str(e.exception))

    def test_intervalo_entre_codigos_mostra_os_segundos(self):
        corpo = {"code": 429, "error_code": "over_email_send_rate_limit", "msg": "For security purposes, you can only request this after 42 seconds."}
        with self.assertRaises(auth.AuthError) as e:
            self._rodar(httpx.Response(429, json=corpo), lambda a: a.send("ana@acme.com.br"))
        self.assertIn("aguarde 42 segundos", str(e.exception))
        self.assertNotIn("For security", str(e.exception))


if __name__ == "__main__":
    unittest.main()
