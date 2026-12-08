"""IA incluída (app/ai.py + app/analyze.py) — sem rede, com uma sessão e um cliente falsos.

Garante que:
- a análise e as pesquisas pedem o modelo "sfa-auto" (quem escolhe o modelo é o servidor) e nunca
  forçam a ferramenta;
- recusa do modelo principal refaz no "sfa-fallback";
- o plano B ("agora chame…") mantém system e tools idênticos;
- engine_run (substituto do Claude Code local) devolve o arquivo da ferramenta Write, continua em
  pause_turn e adapta os nomes das ferramentas no prompt;
- a conferência de cota e as mensagens de erro não citam fornecedor.
"""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import ai, analyze as an  # noqa: E402


def _usage():
    return NS(input_tokens=1000, output_tokens=500, cache_creation_input_tokens=0, cache_read_input_tokens=0)


def _msg(content, stop="end_turn"):
    return NS(content=content, stop_reason=stop, usage=_usage())


SUBMIT = NS(type="tool_use", name="submit_analysis", input={"company_name": "Empresa Teste", "verdict": "GO"})
THINK = NS(type="thinking", thinking="")


class _Stream:
    def __init__(self, final): self.final = final
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def __iter__(self): return iter(())
    def get_final_message(self): return self.final


class _FakeSession:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.profile = {"effort": "medium", "max_tokens": 64000, "web_max": 8}
        self.client = NS(messages=NS(stream=self._stream))

    effort = property(lambda self: "medium")
    max_tokens = property(lambda self: 64000)
    web_max = property(lambda self: 8)

    def _stream(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})   # retrato no momento da chamada
        return _Stream(self.replies.pop(0))


class _Prog:
    def stage(self, *a, **k): pass
    def note(self, *a, **k): pass


class Base(unittest.TestCase):
    def use(self, replies):
        s = _FakeSession(replies)
        ai._TL.s = s
        self.addCleanup(lambda: setattr(ai._TL, "s", None))
        return s


class Analise(Base):
    def setUp(self):
        fd, self.doc = tempfile.mkstemp(suffix=".txt")
        os.write(fd, "Receita 2025: R$ 40 mi. EBITDA: R$ 8 mi.".encode("utf-8"))
        os.close(fd)
        self.addCleanup(os.remove, self.doc)

    def test_normal_modelo_do_servidor_sem_forcar(self):
        s = self.use([_msg([THINK, SUBMIT], "tool_use")])
        out = an.analyze([self.doc], _Prog())
        kw = s.calls[0]
        self.assertEqual(kw["model"], "sfa-auto")
        self.assertNotIn("tool_choice", kw)
        self.assertEqual(kw["max_tokens"], 64000)
        self.assertEqual(kw["output_config"], {"effort": "medium"})
        self.assertEqual(out["company_name"], "Empresa Teste")
        meta = out["_meta"]
        self.assertEqual(meta["engine"], "IA do MergeDesk")
        self.assertNotIn("model", meta)
        self.assertNotIn("cost_usd", meta)

    def test_recusa_refaz_no_reserva(self):
        s = self.use([_msg([], "refusal"), _msg([SUBMIT], "tool_use")])
        out = an.analyze([self.doc], _Prog())
        self.assertEqual([c["model"] for c in s.calls], ["sfa-auto", "sfa-fallback"])
        self.assertTrue(out["_meta"]["fallback"])

    def test_plano_b_mesmo_system_e_tools(self):
        s = self.use([_msg([THINK, NS(type="text", text="pesquisei")]), _msg([SUBMIT], "tool_use")])
        an.analyze([self.doc], _Prog())
        a, b = s.calls
        self.assertEqual(a["system"], b["system"])
        self.assertEqual(a["tools"], b["tools"])
        self.assertNotIn("tool_choice", b)
        self.assertEqual(b["messages"][-2]["content"][0].type, "thinking")

    def test_recusa_dupla_erro_claro(self):
        self.use([_msg([], "refusal"), _msg([], "refusal")])
        with self.assertRaises(an.AnalysisError):
            an.analyze([self.doc], _Prog())


class Pesquisa(Base):
    def setUp(self):
        self.wd = tempfile.mkdtemp()

    def _write(self, content):
        return NS(type="tool_use", name="Write", input={"file_path": "raiox.json", "content": content})

    def test_devolve_o_arquivo_e_grava_no_workdir(self):
        s = self.use([_msg([self._write('{"ok": 1}')], "tool_use")])
        txt, last, n = ai.engine_run(self.wd, "Use WebSearch/WebFetch e salve com Write.", "raiox.json", _Prog())
        self.assertEqual(txt, '{"ok": 1}')
        with open(os.path.join(self.wd, "raiox.json"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), '{"ok": 1}')
        prompt = s.calls[0]["messages"][0]["content"]
        self.assertIn("web_search/web_fetch", prompt)
        self.assertNotIn("WebSearch", prompt)
        names = [t.get("name") for t in s.calls[0]["tools"]]
        self.assertEqual(names, ["web_search", "web_fetch", "Write"])
        self.assertEqual(s.calls[0]["model"], "sfa-auto")

    def test_pause_turn_continua_a_mesma_conversa(self):
        s = self.use([_msg([NS(type="text", text="buscando")], "pause_turn"), _msg([self._write("x")], "tool_use")])
        txt, _, _ = ai.engine_run(self.wd, "p", "raiox.json", _Prog())
        self.assertEqual(txt, "x")
        second = s.calls[1]["messages"]
        self.assertEqual(second[-1]["role"], "assistant")      # sem mensagem nova do usuário

    def test_sem_write_pede_uma_vez_e_desiste(self):
        s = self.use([_msg([NS(type="text", text='{"a": 1}')]), _msg([NS(type="text", text="ok")])])
        txt, last, _ = ai.engine_run(self.wd, "p", "raiox.json", _Prog())
        self.assertIsNone(txt)
        self.assertEqual(len(s.calls), 2)
        self.assertIn("Write", s.calls[1]["messages"][-1]["content"])

    def test_recusa_recomeca_no_reserva(self):
        s = self.use([_msg([], "refusal"), _msg([self._write("y")], "tool_use")])
        txt, _, _ = ai.engine_run(self.wd, "p", "raiox.json", _Prog())
        self.assertEqual(txt, "y")
        self.assertEqual([c["model"] for c in s.calls], ["sfa-auto", "sfa-fallback"])
        self.assertEqual(len(s.calls[1]["messages"]), 1)


class Cota(unittest.TestCase):
    def tearDown(self):
        ai._QUOTA.update(t=0.0, v=None)

    def _q(self, **kw):
        base = {"used": 0, "limit": 60, "tier": "individual", "today": 0, "daily": 15,
                "weights": {"analise": 1, "setor": 2, "pedeals": 3}}
        base.update(kw)
        ai._QUOTA.update(t=9e18, v=base)

    def test_cota_do_mes(self):
        self._q(used=59)
        self.assertIsNone(ai.check("analise"))
        self.assertIn("acabaram", ai.check("setor"))       # estudo setorial conta 2

    def test_limite_do_dia(self):
        self._q(today=15)
        self.assertIn("diário", ai.check("analise"))

    def test_teste_gratis(self):
        self._q(used=3, limit=3, tier="trial")
        self.assertIn("teste grátis", ai.check("analise"))

    def test_sessao_recusada_vem_com_a_mensagem_do_servidor(self):
        with mock.patch.object(ai._lic, "_post", return_value=(402, {"error": "As análises do seu plano neste mês acabaram (60 de 60).", "code": "cota_esgotada"})), \
                mock.patch.object(ai, "_ids", return_value=("SFA-AAAA-AAAA-AAAA-AAAA", "pc")):
            with self.assertRaises(ai.AIError) as ctx:
                ai.Session("analise")
        self.assertIn("60 de 60", str(ctx.exception))
        self.assertEqual(ctx.exception.code, "cota_esgotada")


class SemFornecedor(unittest.TestCase):
    def test_erros_tecnicos_viram_mensagem_neutra(self):
        from app.jobs import _friendly_error
        for raw in ["Error code: 400 - anthropic invalid_request_error", "Claude respondeu erro", "invalid x-api-key"]:
            msg = _friendly_error(raw)
            self.assertNotIn("nthropic", msg)
            self.assertNotIn("Claude", msg)
        self.assertIn("MergeDesk", _friendly_error("Error code: 529 overloaded"))


if __name__ == "__main__":
    unittest.main()
