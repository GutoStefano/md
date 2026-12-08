"""Testes sem servidor do backup e das travas da web. Rode com o Python do app, na pasta do projeto:

    python -m unittest web.tests.test_web_seguranca   (ou: python web/tests/test_web_seguranca.py)
"""
from __future__ import annotations

import base64
import datetime as dt
import http.server
import io
import json
import os
import random
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

os.environ.setdefault("SFA_ENV", "dev")
_DADOS = tempfile.mkdtemp(prefix="seg_")
os.environ["SFA_DATA_ROOT"] = _DADOS

from web import backup, pdf_seguro, tenants  # noqa: E402

SEGREDO = b"CONTEUDO-CONFIDENCIAL-DO-RELATORIO"


def montar_dados(raiz: Path) -> dict[str, bytes]:
    """Duas contas, com o que deve entrar e o que deve ficar de fora."""
    db = sqlite3.connect(raiz / "web.sqlite3")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE users (id TEXT, email TEXT)")
    db.execute("INSERT INTO users VALUES ('a1', 'a@empresa.com.br')")
    db.commit()
    db.close()
    esperado = {}
    grande = random.Random(7).randbytes(3 * 1024 * 1024)       # maior que um pedaço da cifra e sem compressão
    for conta, extra in (("a1", b"x"), ("b2", b"y")):
        d = raiz / "contas" / conta / "dados"
        for rel, cont in ((f"outputs/Relatorio_{conta}.pdf", SEGREDO + extra), (f"outputs/Relatorio_{conta}.json", b'{"company_name":"Empresa"}'),
                          ("config.json", b'{"user_name":"Pessoa"}'), ("pipeline/maquina.json", b"[]"), ("outputs/acentuação ção.xlsx", grande + extra)):
            f = d / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(cont)
            esperado[f"contas/{conta}/dados/{rel}"] = cont
        for rel in ("uploads/lote/CIM_sigiloso.pdf", "pubcache/x.json", "ia_em_uso.lock", "outputs/_last_run.log", "rfb/base.parquet"):
            f = d / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"FICA-DE-FORA")
        (raiz / "contas" / conta / "processo.log").write_bytes(b"FICA-DE-FORA")
    (raiz / "compartilhado" / "rfb").mkdir(parents=True)
    (raiz / "compartilhado" / "rfb" / "base.parquet").write_bytes(b"FICA-DE-FORA")
    return esperado


class Backup(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="bk_"))
        self.dados = self.t / "dados"
        self.dados.mkdir()
        self.esperado = montar_dados(self.dados)
        self.dest = self.t / "destino"
        self.chave_arq = self.t / "chave_privada.txt"
        self.pub = backup.gerar_chave(self.chave_arq)
        self.priv = self.chave_arq.read_text(encoding="ascii").strip()
        self.env = mock.patch.dict(os.environ, {"SFA_DATA_ROOT": str(self.dados), "BACKUP_CHAVE_PUBLICA": self.pub, "BACKUP_PASTA": str(self.dest)})
        self.env.start()
        for k in ("BACKUP_REMOTO", "BACKUP_RESEND_KEY"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.t, ignore_errors=True)

    def _criar(self) -> Path:
        r = backup.criar()
        return self.dest / r["nome"]

    def test_ciclo_completo(self):
        arq = self._criar()
        fora = self.t / "restaurado"
        m = backup.restaurar(arq, self.priv, fora)
        self.assertEqual(m["contas"], 2)
        achados = {p.relative_to(fora).as_posix(): p.read_bytes() for p in fora.rglob("*") if p.is_file()}
        banco = achados.pop("web.sqlite3")
        self.assertEqual(achados, self.esperado, "os arquivos voltam iguais, nem mais nem menos")
        (self.t / "v.sqlite3").write_bytes(banco)
        db = sqlite3.connect(self.t / "v.sqlite3")
        self.assertEqual(db.execute("SELECT email FROM users").fetchone()[0], "a@empresa.com.br", "o banco volta legível, com o que estava no WAL")
        db.close()

    def test_nada_legivel_no_arquivo_e_sem_documentos_enviados(self):
        bruto = self._criar().read_bytes()
        for marca in (SEGREDO, b"a@empresa.com.br", b"Relatorio_a1", b"manifesto", b"FICA-DE-FORA"):
            self.assertNotIn(marca, bruto)
        fora = self.t / "r"
        backup.restaurar(self._ultimo(), self.priv, fora)
        for p in fora.rglob("*"):
            if p.is_file():
                self.assertNotIn(b"FICA-DE-FORA", p.read_bytes(), p.name)
        self.assertFalse(list(fora.rglob("uploads")), "documentos enviados têm prazo de 24 h: nunca vão para o backup")

    def _ultimo(self) -> Path:
        return self.dest / backup.destino_do_ambiente().listar()[-1]

    def test_chave_errada_nao_abre(self):
        arq = self._criar()
        outra = self.t / "outra.txt"
        backup.gerar_chave(outra)
        with self.assertRaises(backup.ErroBackup):
            backup.restaurar(arq, outra.read_text(encoding="ascii").strip(), self.t / "r")

    def test_arquivo_alterado_nao_abre(self):
        arq = self._criar()
        d = bytearray(arq.read_bytes())
        d[len(d) // 2] ^= 1
        arq.write_bytes(d)
        with self.assertRaises(backup.ErroBackup):
            backup.restaurar(arq, self.priv, self.t / "r")

    def test_arquivo_cortado_nao_abre(self):
        arq = self._criar()
        d = arq.read_bytes()
        for corte in (len(d) - 1, len(d) // 2, 60):
            arq.write_bytes(d[:corte])
            with self.assertRaises(backup.ErroBackup, msg=str(corte)):
                backup.restaurar(arq, self.priv, self.t / f"r{corte}")

    def test_pacote_forjado_nao_escreve_fora_da_pasta(self):
        for nome in ("../fora.txt", "/fora.txt", "a/../../fora.txt"):
            buf = io.BytesIO()
            cif = backup.Cifrador(buf, self.pub)
            with tarfile.open(fileobj=cif, mode="w|gz") as tar:
                backup._adicionar(tar, nome, b"invadiu")
            cif.terminar()
            arq = self.t / "forjado.mergebk"
            arq.write_bytes(buf.getvalue())
            with self.assertRaises(backup.ErroBackup):
                backup.restaurar(arq, self.priv, self.t / "alvo" / "dentro")
            self.assertFalse(list(self.t.rglob("fora.txt")), nome)

    def test_link_simbolico_nao_entra(self):
        d = self.dados / "contas" / "a1" / "dados"
        try:
            (d / "outputs" / "atalho.txt").symlink_to(self.chave_arq)
        except OSError:
            self.skipTest("este Windows não deixa criar links")
        fora = self.t / "r"
        backup.restaurar(self._criar(), self.priv, fora)
        self.assertFalse(list(fora.rglob("atalho.txt")))

    def test_o_servidor_nao_precisa_da_chave_privada(self):
        self.chave_arq.unlink()
        self._criar()
        self.assertEqual(len(backup.destino_do_ambiente().listar()), 1)

    def test_retencao(self):
        agora = dt.datetime(2026, 11, 6, 5, 30, tzinfo=dt.timezone.utc)
        nomes = [(agora - dt.timedelta(days=d)).strftime("mergedesk-web-%Y%m%d-%H%M%S.mergebk") for d in range(0, 60)]
        fica = [n for n in nomes if n not in backup.para_apagar(nomes, agora)]
        idades = [(agora - backup._data_do_nome(n)).days for n in fica]
        self.assertTrue(all(d in idades for d in range(0, 8)), "todos dos últimos 7 dias")
        self.assertLessEqual(max(idades), 30, "nada passa de 30 dias: é o que a política promete")
        self.assertLess(len(fica), 16)
        self.assertGreater(len([d for d in idades if d > 7]), 2, "um por semana depois disso")
        parado = [(agora - dt.timedelta(days=d)).strftime("mergedesk-web-%Y%m%d-%H%M%S.mergebk") for d in (90, 91, 92, 93)]
        self.assertEqual(backup.para_apagar(parado, agora), [parado[3]], "se o backup parou, os 3 mais novos não somem")

    def test_retencao_apaga_no_destino(self):
        agora = dt.datetime.now(dt.timezone.utc)
        self.dest.mkdir(exist_ok=True)
        velhos = [(agora - dt.timedelta(days=d)).strftime("mergedesk-web-%Y%m%d-%H%M%S.mergebk") for d in (1, 2, 3, 40, 41)]
        for n in velhos:
            (self.dest / n).write_bytes(b"x")
        backup.criar()
        restam = backup.destino_do_ambiente().listar()
        self.assertNotIn(velhos[3], restam)
        self.assertIn(velhos[0], restam)

    def test_rclone_de_mentira(self):
        """O mesmo caminho do envio remoto, com um rclone falso que grava numa pasta."""
        pasta = self.t / "remoto"
        pasta.mkdir()
        falso = self.t / "rclone_falso.py"
        falso.write_text(
            "import json,sys,pathlib\n"
            f"p=pathlib.Path(r'{pasta}')\n"
            "c=sys.argv[1]\n"
            "n=lambda s:s.split('/')[-1]\n"
            "if c=='rcat': (p/n(sys.argv[2])).write_bytes(sys.stdin.buffer.read())\n"
            "elif c=='lsjson': print(json.dumps([{'Name':f.name} for f in p.iterdir()]))\n"
            "elif c=='deletefile': (p/n(sys.argv[2])).unlink()\n", encoding="utf-8")
        cmd = self.t / "rclone_falso.cmd"
        cmd.write_text(f'@"{sys.executable}" "{falso}" %*\r\n', encoding="ascii")
        if os.name != "nt":
            self.skipTest("o rclone falso é um .cmd")
        dest = backup.Rclone("r2:bucket", str(cmd))
        nome = "mergedesk-web-20261106-053000.mergebk"
        dest.gravar(nome, lambda fh: backup.empacotar(self.dados, fh, self.pub))
        self.assertEqual(dest.listar(), [nome])
        backup.restaurar(pasta / nome, self.priv, self.t / "r")
        self.assertTrue((self.t / "r" / "contas" / "a1" / "dados" / "config.json").exists())
        dest.apagar(nome)
        self.assertEqual(dest.listar(), [])

    def test_falha_avisa_por_email_e_nao_mostra_segredo(self):
        recebidos = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                recebidos.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with mock.patch.dict(os.environ, {"BACKUP_RESEND_KEY": "chave-de-envio", "BACKUP_AVISO_PARA": "contato@mergedesk.com.br",
                                          "BACKUP_RESEND_URL": f"http://127.0.0.1:{srv.server_address[1]}/emails", "BACKUP_CHAVE_PUBLICA": "chave-quebrada"}):
            self.assertEqual(backup.main(["criar"]), 1)
        srv.shutdown()
        self.assertEqual(len(recebidos), 1)
        self.assertEqual(recebidos[0]["to"], ["contato@mergedesk.com.br"])
        self.assertIn("falhou", recebidos[0]["subject"])
        self.assertNotIn("chave-de-envio", json.dumps(recebidos[0]))

    def test_nao_sobrescreve_chave(self):
        with self.assertRaises(backup.ErroBackup):
            backup.gerar_chave(self.chave_arq)
        self.assertEqual(self.chave_arq.read_text(encoding="ascii").strip(), self.priv)
        self.assertEqual(len(base64.b64decode(self.pub)), 32)


class Travas(unittest.TestCase):
    def test_processo_da_conta_nao_recebe_segredos(self):
        origem = {"PATH": "/usr/bin", "LANG": "pt_BR.UTF-8", "SFA_MASTER_KEY": "x", "WEB_GATEWAY_SECRET": "x", "SUPABASE_ANON_KEY": "x", "TURNSTILE_SECRET": "x",
                  "BACKUP_RESEND_KEY": "x", "RCLONE_CONFIG_R2_SECRET_ACCESS_KEY": "x", "AWS_SECRET_ACCESS_KEY": "x", "RESEND_API_KEY": "x", "SEGREDO_NOVO_QUALQUER": "x"}
        linux = tenants.env_da_conta(origem, posix=True)
        self.assertEqual(linux, {"PATH": "/usr/bin", "LANG": "pt_BR.UTF-8"}, "no Linux só passa o que está na lista, inclusive se surgir segredo novo")
        win = tenants.env_da_conta(origem, posix=False)
        self.assertFalse([k for k in win if k.startswith(("SFA_", "WEB_", "SUPABASE", "TURNSTILE", "BACKUP_", "RCLONE_", "AWS_", "RESEND"))], win)

    def test_redirecionamento_nao_sobrevive(self):
        for ruim in ('<meta http-equiv="refresh" content="0;url=file:///etc/passwd">', "<META HTTP-EQUIV=Refresh CONTENT='0;url=file:///etc/passwd'>",
                     '<meta content="0;url=file:///etc/passwd" http-equiv="refresh">', '<meta\nhttp-equiv=refresh\ncontent=0;url=file:///etc/passwd>',
                     '<meta/http-equiv=refresh content=0;url=file:///etc/passwd>', '< meta http-equiv=refresh content=0;url=file:///etc/passwd>',
                     '<meta content="a>b" http-equiv=refresh content=0;url=file:///etc/passwd>'):
            s = pdf_seguro.sem_redirecionamento(f"<!doctype html><html><head><meta charset=utf-8><title>x</title></head><body>{ruim}<p>fim</p></body></html>")
            corpo = s.split("</head>")[1].lower()
            self.assertNotRegex(corpo, r"<\s*meta[\s/>]", ruim)
            self.assertIn("<meta charset=utf-8>", s, "o que é do modelo fica")
            self.assertIn("<p>fim</p>", s)

    def test_a_regra_da_pagina_continua_e_nao_se_apaga(self):
        arq = Path(tempfile.mkdtemp(prefix="pag_")) / "p.html"
        arq.write_text('<html><head><meta charset=utf-8></head><body><meta http-equiv="refresh" content="0;url=x"></body></html>', encoding="utf-8")
        pdf_seguro.proteger_html(arq)
        s = arq.read_text(encoding="utf-8")
        self.assertIn("Content-Security-Policy", s)
        self.assertNotIn('"refresh"', s)
        shutil.rmtree(arq.parent, ignore_errors=True)

    def test_limite_de_tentativas_nao_se_apaga(self):
        from web import gateway
        gateway._hits.clear()
        for _ in range(10):
            self.assertFalse(gateway.too_many("verify:alvo", 10, 900))
        self.assertTrue(gateway.too_many("verify:alvo", 10, 900))
        with mock.patch.object(gateway, "_HITS_MAX", 50):
            for i in range(60):
                gateway.too_many(f"chave:{i}", 5, 900)
            self.assertLessEqual(len(gateway._hits), 50, "a memória tem teto")
            self.assertTrue(gateway.too_many("chave:nova", 5, 900), "cheio: chave nova é recusada")
            self.assertTrue(gateway.too_many("verify:alvo", 10, 900), "e o bloqueio continua valendo")
        gateway._hits.clear()


def tearDownModule():
    shutil.rmtree(_DADOS, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
