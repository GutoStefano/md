"""Raio-X turbinado: certidão consolidada do TCU + dívida ativa (PGFN), IBAMA e trabalho escravo (MTE)."""
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import govdata, legal

TCU_OK = {"certidoes": [
    {"emissor": "TCU", "descricao": "Licitantes Inidôneos", "situacao": "NADA_CONSTA", "linkConsultaManual": "https://tcu"},
    {"emissor": "CNJ", "descricao": "CNIA - Improbidade e Inelegibilidade", "situacao": "NADA_CONSTA"},
    {"emissor": "Portal da Transparência", "descricao": "CEIS", "situacao": "CONSTA", "observacao": "1 registro"},
    {"emissor": "Portal da Transparência", "descricao": "CNEP", "situacao": "SISTEMA_INDISPONIVEL"},
]}
PGFN = {"n": 4, "v": 1250000.5, "aj": 1, "de": "2019-03-02",
        "s": {"cb": [2, 1000000.0], "ng": [2, 250000.5]}, "o": {"np": [3, 1200000.0], "fg": [1, 50000.5]}}
IBAMA = {"an": 2, "av": 80000.0, "ad": "2025-06-01", "en": 1, "ea": 12.5, "ed": "2024-01-01", "uf": ["MT"],
         "ul": [{"d": "2025-06-01", "v": 50000.0, "t": "Flora", "m": "Sorriso/MT"}]}
MTE = {"it": [{"cnpj": "12345678000199", "tr": 7, "cnae": "0151-2/01", "dec": "10/02/2025", "inc": "06/10/2026", "ano": 2024}]}
DD = {"cnpj": "12345678000199", "raiz": "12345678",
      "bases": {"pgfn": {"ver": "2026T2", "rec": PGFN}, "ibama": {"ver": "20261018", "rec": IBAMA}, "mte": {"ver": "20261006", "rec": MTE}}}
DD_LIMPO = {"bases": {"pgfn": {"ver": "2026T2", "rec": None}, "ibama": {"ver": "20261018", "rec": None}, "mte": {"ver": "20261006", "rec": None}}}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestRaioXTurbinado(unittest.TestCase):
    def setUp(self):
        self.calls, self.tcu, self.dd = [], TCU_OK, DD
        self.p = [
            mock.patch.object(govdata, "_route", return_value=("sfa", {"x-sfa-key": "SFA-K", "x-sfa-machine": "pc1", "url": "https://api.test"})),
            mock.patch.object(govdata.urllib.request, "urlopen", side_effect=self._open),
            mock.patch.object(govdata.time, "sleep", lambda s: None),
        ]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def _open(self, req, timeout=None, context=None):
        url = req.full_url
        self.calls.append(req)
        if "certidoes-apf" in url:
            ans = self.tcu
        elif "/v1/dd/" in url:
            ans = self.dd
        else:
            ans = []                                    # CGU: nada encontrado
        if isinstance(ans, Exception):
            raise ans
        return _Resp(json.dumps(ans).encode())

    def test_certidao_tcu(self):
        r = govdata.tcu_certidoes("12.345.678/0001-99")
        self.assertTrue(r["ok"])
        self.assertEqual((r["consta"], r["indisp"], len(r["itens"])), (1, 1, 4))
        self.assertIn("12345678000199", self.calls[0].full_url)
        self.assertEqual(govdata.tcu_certidoes("123"), {"ok": False})

    def test_tcu_fora_do_ar(self):
        self.tcu = OSError("timeout")
        self.assertEqual(govdata.tcu_certidoes("12345678000199"), {"ok": False})

    def test_bases_dd_vao_pelo_servidor_com_a_licenca(self):
        r = govdata.dd_bases("12345678000199")
        self.assertTrue(r["ok"])
        self.assertEqual(r["bases"]["pgfn"]["rec"]["n"], 4)
        req = self.calls[0]
        self.assertEqual(req.full_url, "https://api.test/v1/dd/12345678000199")
        self.assertEqual(req.get_header("X-sfa-key"), "SFA-K")

    def test_bases_dd_sem_licenca(self):
        with mock.patch.object(govdata, "_route", return_value=("own", "k")):
            self.assertEqual(govdata.dd_bases("12345678000199")["ok"], False)
        self.assertEqual(self.calls, [])

    def test_linhas_do_prompt(self):
        tcu = govdata.tcu_certidoes("12345678000199")
        L = "\n".join(govdata.dd_lines(tcu, govdata.dd_bases("12345678000199")))
        self.assertIn("CERTIDÃO CONSOLIDADA TCU/CNJ/CGU: RED FLAG", L)
        self.assertIn("DÍVIDA ATIVA DA UNIÃO (PGFN, posição 2º tri/2026", L)
        self.assertIn("RED FLAG (dívida em cobrança)", L)
        self.assertIn("IBAMA: 2 autos de infração", L)
        self.assertIn("TRABALHO ESCRAVO", L)
        self.assertIn("CONSTA", L)
        limpo = "\n".join(govdata.dd_lines({"ok": False}, DD_LIMPO))
        self.assertIn("nenhuma inscrição", limpo)
        self.assertIn("não consta", limpo)
        self.assertNotIn("RED FLAG", limpo)

    def test_checagem_rapida_traz_certidoes_e_bases(self):
        with mock.patch("app.pubdata.cnpj", return_value={"razao_social": "EMPRESA X", "socios": []}):
            r = govdata.quick_check("12345678000199")
        self.assertTrue(r["ok"])
        self.assertEqual(r["certidoes"]["consta"], 1)
        self.assertEqual(r["dd"]["bases"]["mte"]["rec"]["it"][0]["tr"], 7)

    def test_raio_x_segue_com_tcu_e_bases_se_a_cgu_cair(self):
        with mock.patch.object(govdata, "sanctions", side_effect=govdata.GovUnavailable("fora")):
            d = govdata.dossier("12345678000199", [])
        self.assertIn("DÍVIDA ATIVA", d["brief"])
        self.assertNotIn("sancoes", d["data"])
        md = legal._gov_md(d["data"])
        self.assertIn("### Dívida ativa da União (PGFN · posição 2º tri/2026)", md)
        self.assertNotIn("### Sanções", md)

    def test_relatorio_completo(self):
        d = govdata.dossier("12345678000199", [])
        md = legal._gov_md(d["data"])
        for s in ("### Certidão consolidada (TCU · CNJ · CGU)", "| CEIS | Portal da Transparência | **CONSTA** |",
                  "| Em cobrança | 2 |", "### Meio ambiente (IBAMA)", "Sorriso/MT",
                  "### Trabalho escravo", "**CONSTA** — 7 trabalhador(es)", "### Sanções (CEIS / CNEP)"):
            self.assertIn(s, md)


if __name__ == "__main__":
    unittest.main()
