"""Lista de trabalho da Prospecção (app/prospects.py) e detector de contador (screening.contato_info / contatos_comuns).
Eventos num pipeline temporário, base fictícia pequena, sem IA e sem rede."""
import datetime as _dt
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import pipeline, prospects, screening  # noqa: E402
from tests.test_pipeline import PipelineBase  # noqa: E402

HOJE = _dt.date.today()


def dia(n: int) -> str:
    return (HOJE - _dt.timedelta(days=n)).isoformat()


EMPRESAS = [
    {"cnpj": "11111111000191", "razao_social": "ALFA SERVICOS FICTICIOS LTDA", "nome_fantasia": "Alfa Fictícia", "uf": "SP", "cidade": "Campinas",
     "setor": "Laboratórios clínicos", "cnae": "8640202", "nota": 88, "motivos": ["+25 fundador com 60+", "+15 fora do Simples"],
     "telefone": "11 30000000", "email": "contato@alfaficticia.com.br", "site": "https://alfaficticia.com.br", "email_obs": "da própria empresa"},
    {"cnpj": "22222222000191", "razao_social": "BETA FICTICIA S.A.", "uf": "RJ", "nota": 61, "email": "x@contabilfulano.com.br",
     "email_obs": "de escritório de contabilidade"},
    {"cnpj": "33333333000191", "razao_social": "GAMA FICTICIA LTDA", "uf": "MG", "nota": 40},
]


class ListaBase(PipelineBase):
    def setUp(self):
        super().setUp()
        self.cfg = {}
        more = [mock.patch.object(prospects.config, "load_config", side_effect=lambda: dict(self.cfg)),
                mock.patch.object(prospects.config, "save_config", side_effect=lambda up: self.cfg.update(up) or dict(self.cfg))]
        for p in more:
            p.start()
        self.patches += more
        prospects.adicionar(EMPRESAS)

    def it(self, pid):
        return prospects.find(pid)

    def ev(self, **kw):
        return prospects.add_event(kw)


class TestLista(ListaBase):
    def test_adicionar_sem_repetir(self):
        bd = prospects.board()
        self.assertEqual(len(bd["itens"]), 3)
        self.assertEqual({i["fila"] for i in bd["itens"]}, {"a_contatar"})
        self.assertEqual(bd["conta"]["a_contatar"], 3)
        self.assertEqual(prospects.adicionar(EMPRESAS[:2]), {"added": 0, "existing": 2})
        a = self.it("11111111000191")
        self.assertEqual((a["nome"], a["nota"], a["site"], a["email_obs"]), ("Alfa Fictícia", 88, "https://alfaficticia.com.br", "da própria empresa"))
        self.assertIn("fundador", a["motivos"])
        self.assertEqual(bd["itens"][0]["pid"], "11111111000191")                    # a maior nota primeiro entre as a contatar

    def test_contato_status_e_fila(self):
        a = self.ev(type="pr_int", pid="11111111000191", canal="email", dir="out", dia=dia(10), resumo="Mandei apresentação")
        self.assertEqual((a["status"], a["fila"], a["proximo"]), ("contatada", "vencido", dia(3)))   # sem resposta: 7 dias
        self.assertTrue(a["aguardando"])
        a = self.ev(type="pr_int", pid="11111111000191", canal="ligacao", dir="in", dia=dia(1))
        self.assertEqual((a["status"], a["aguardando"]), ("respondeu", False))
        self.assertEqual(a["proximo"], (HOJE + _dt.timedelta(days=6)).isoformat())
        a = self.ev(type="pr_status", pid="11111111000191", status="reuniao", dia=dia(0))
        self.assertEqual((a["status"], a["dias_proximo"]), ("reuniao", 14))
        a = self.ev(type="pr_status", pid="11111111000191", status="agora_nao", dia=dia(0))
        self.assertEqual((a["fila"], a["dias_proximo"]), ("adiada", 180))
        a = self.ev(type="pr_field", pid="11111111000191", field="retorno", value=(HOJE + _dt.timedelta(days=3)).isoformat())
        self.assertEqual((a["fila"], a["dias_proximo"]), ("semana", 3))                  # o prazo escolhido vale mais
        a = self.ev(type="pr_status", pid="11111111000191", status="descartada")
        self.assertEqual((a["fila"], a["proximo"]), ("descartada", ""))
        self.assertEqual(prospects.board()["conta"]["total"], 2)

    def test_campos_tirar_e_voltar(self):
        a = self.ev(type="pr_field", pid="22222222000191", field="owner", value="Bruno")
        self.assertEqual(a["owner"], "Bruno")
        a = self.ev(type="pr_field", pid="22222222000191", field="email", value="Socio@Betaficticia.com.br")
        self.assertEqual((a["email"], a["email_obs"]), ("socio@betaficticia.com.br", ""))   # editado: a observação antiga sai
        self.assertIn("Bruno", prospects.board()["donos"])
        self.ev(type="pr_hide", pid="22222222000191", on=True)
        self.assertTrue(self.it("22222222000191")["oculta"])
        self.assertEqual(prospects.adicionar(EMPRESAS[1:2])["added"], 1)                # tirada volta pela Prospecção
        b = self.it("22222222000191")
        self.assertFalse(b["oculta"])
        self.assertEqual((b["owner"], b["email"]), ("Bruno", "socio@betaficticia.com.br"))   # e guarda o que a equipe editou
        with self.assertRaises(ValueError):
            self.ev(type="pr_status", pid="22222222000191", status="ganhou")
        with self.assertRaises(ValueError):
            self.ev(type="pr_field", pid="123", field="owner", value="x")
        with self.assertRaises(ValueError):
            self.ev(type="pr_field", pid="22222222000191", field="email", value="não é e-mail")

    def test_meta_aviso_e_pipeline(self):
        self.ev(type="pr_int", pid="11111111000191", dir="out", dia=dia(0))
        self.ev(type="pr_int", pid="22222222000191", dir="out", dia=dia(0))
        self.ev(type="pr_int", pid="33333333000191", dir="out", dia=dia(30))
        m = prospects.meta_semana()
        self.assertEqual((m["feitas"], m["minhas"], m["alvo"]), (2, 2, prospects.META_PADRAO))
        txt = prospects.aviso_hoje()
        self.assertIn("1 empresa da prospecção para retomar hoje", txt)
        self.assertIn("meta da semana: 2 de 20", txt)
        self.assertEqual(prospects.aviso_hoje(), "")                                   # no máximo um por dia
        self.assertEqual(pipeline.build(), [])                                          # os eventos pr_* não viram deals
        pipeline.bulk_add([{"cnpj": "33333333000191", "razao_social": "GAMA FICTICIA LTDA", "uf": "MG"}], "contato")
        self.assertTrue(self.it("33333333000191")["no_pipeline"])
        out = Path(self.tmp.name) / "lista.xlsx"
        self.assertEqual(prospects.export_xlsx(str(out))["linhas"], 3)
        from openpyxl import load_workbook
        ws = load_workbook(out)["Lista de trabalho"]
        self.assertEqual(ws.cell(1, 1).value, "Empresa")
        self.assertFalse(ws.sheet_view.showGridLines)


class TestContador(unittest.TestCase):
    CC = {"emails": {"fiscal@escritoriox.com.br": 214, "contador123@gmail.com": 57}, "fones": {"1130000000": 88},
          "dominios": {"gmail.com": 100000, "netsite.com.br": 4000, "escritoriox.com.br": 300}}

    def test_classifica(self):
        c = screening.contato_info
        self.assertEqual(c("CONTATO@ALFAFICTICIA.COM.BR", "", self.CC), {"site": "https://alfaficticia.com.br", "email_obs": "da própria empresa", "tel_obs": ""})
        self.assertEqual(c("contador123@gmail.com", "", self.CC)["email_obs"], "do contador (em 57 empresas)")
        self.assertEqual(c("joao@gmail.com", "", self.CC)["email_obs"], "pessoal: pode ser do dono")
        self.assertEqual(c("outro@escritoriox.com.br", "", self.CC)["email_obs"], "de escritório de contabilidade")
        self.assertEqual(c("a@contabilizei.com.br", "", {})["email_obs"], "de escritório de contabilidade")
        self.assertEqual(c("a@netsite.com.br", "", self.CC)["email_obs"], "pessoal: pode ser do dono")
        self.assertIn("provedor ou grupo", c("a@grupoz.com.br", "", {"dominios": {"grupoz.com.br": 40}})["email_obs"])
        self.assertEqual(c("", "(11) 3000-0000", self.CC)["tel_obs"], "do contador (em 88 empresas)")
        self.assertEqual(c("", "11 99999999", self.CC)["tel_obs"], "telefone genérico")
        self.assertEqual(c("", "11 32323232", self.CC)["tel_obs"], "")

    def test_conta_na_base_e_guarda(self):
        import duckdb
        import pandas as pd
        from app import config
        d = Path(tempfile.mkdtemp())
        try:
            linhas = [{"cnpj": f"{i:08d}000100", "matriz": 1, "email": "fiscal@escritoriox.com.br" if i < 31 else f"c@empresa{i}.com.br",
                       "telefone": "11 30000000" if i < 35 else f"11 4{i:07d}"} for i in range(40)]
            linhas.append({"cnpj": "00000001000200", "matriz": 2, "email": "fiscal@escritoriox.com.br", "telefone": ""})   # filial não conta
            base = d / "rfb_base_202607.parquet"
            con = duckdb.connect()
            con.register("df", pd.DataFrame(linhas))
            con.execute(f"COPY (SELECT * FROM df) TO '{base.as_posix()}' (FORMAT PARQUET)")
            con.close()
            with mock.patch.object(config, "DATA_DIR", d / "dados"):
                screening._CC.update(chave="", dados=None, rodando=None)
                cc = screening.contatos_comuns(base)
                self.assertEqual(cc["emails"], {"fiscal@escritoriox.com.br": 31})
                self.assertEqual(cc["fones"], {"1130000000": 35})
                self.assertTrue(list((d / "dados" / "contatos").glob("comuns_*.json")))
                screening._CC.update(chave="", dados=None)
                self.assertEqual(screening.contatos_comuns(base, esperar=False)["fones"], {"1130000000": 35})   # do disco
        finally:
            screening._CC.update(chave="", dados=None, rodando=None)
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
