"""Portal da Transparência incluído no plano: as consultas vão pelo servidor do MergeDesk (sem rede, com fakes)."""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import govdata


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(url, code, body):
    return urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(json.dumps(body).encode()))


class TestGovPeloServidor(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.answers = []
        self.p = [
            mock.patch.object(govdata, "_route", side_effect=self._route),
            mock.patch.object(govdata.urllib.request, "urlopen", side_effect=self._open),
            mock.patch.object(govdata.time, "sleep", lambda s: None),
            # TCU/PGFN/IBAMA/MTE têm testes próprios (test_raiox_turbinado.py)
            mock.patch.object(govdata, "_extras", return_value=({"ok": False}, {"ok": False})),
        ]
        self.mode = "sfa"
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def _route(self):
        if self.mode == "sfa":
            return "sfa", {"x-sfa-key": "SFA-AAAA-AAAA-AAAA-AAAA", "x-sfa-machine": "pc1", "url": "https://api.test"}
        if self.mode == "own":
            return "own", "chave-propria"
        return None, None

    def _open(self, req, timeout=None, context=None):
        self.calls.append(req)
        ans = self.answers.pop(0) if self.answers else []
        if isinstance(ans, Exception):
            raise ans
        return _Resp(json.dumps(ans).encode())

    def test_consulta_vai_pelo_servidor_com_a_licenca(self):
        self.answers = [[{"tipoSancao": {"descricaoResumida": "Suspensão"}, "orgaoSancionador": {"nome": "CGU"}}], []]
        r = govdata.sanctions("12.345.678/0001-99")
        self.assertEqual(r["ceis"][0]["tipo"], "Suspensão")
        req = self.calls[0]
        self.assertTrue(req.full_url.startswith("https://api.test/v1/gov/ceis?codigoSancionado=12345678000199&pagina=1"))
        self.assertEqual(req.get_header("X-sfa-key"), "SFA-AAAA-AAAA-AAAA-AAAA")
        self.assertIsNone(req.get_header("Chave-api-dados"), "a chave da CGU não sai do servidor")

    def test_ocupado_tenta_de_novo_e_avisa_sem_dizer_que_nao_tem_sancao(self):
        busy = _http_error("u", 429, {"error": "Muitas consultas ao Portal da Transparência agora."})
        self.answers = [busy, busy, busy]
        with mock.patch("app.pubdata.cnpj", return_value={"razao_social": "EMPRESA X", "socios": []}):
            r = govdata.quick_check("12345678000199")
        self.assertFalse(r["ok"])
        self.assertIn("Muitas consultas", r["error"])
        self.assertEqual(len(self.calls), 3)

    def test_servidor_indisponivel_raio_x_segue_sem_o_bloco(self):
        self.answers = [_http_error("u", 503, {"error": "indisponível", "code": "gov_off"})]
        d = govdata.dossier("12345678000199", ["FULANO DE TAL"])
        self.assertEqual(d, {"data": {}, "brief": ""})

    def test_sem_licenca_usa_a_chave_propria_antiga(self):
        self.mode = "own"
        self.answers = [[], []]
        govdata.sanctions("12345678000199")
        req = self.calls[0]
        self.assertTrue(req.full_url.startswith(govdata._BASE + "/ceis?"))
        self.assertEqual(req.get_header("Chave-api-dados"), "chave-propria")

    def test_sem_licenca_e_sem_chave(self):
        self.mode = None
        self.assertFalse(govdata.available())
        self.assertEqual(govdata.quick_check("12345678000199"), {"ok": False, "error": "no_key"})
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
