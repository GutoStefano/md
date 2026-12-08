"""Pastas do app com o nome MergeDesk (1.9.42): a pasta de dados e a pasta da equipe no OneDrive
deixam de se chamar BatisAnalyser. Tudo em pastas temporárias; não toca nas pastas reais. Não chama a IA."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import config


class PastaDeDados(unittest.TestCase):
    def setUp(self):
        self.local = Path(tempfile.mkdtemp(prefix="mergedesk_teste_"))
        self.velha = self.local / "BatisAnalyser" / "data"
        self.nova = self.local / "MergeDesk" / "data"

    def tearDown(self):
        shutil.rmtree(self.local, ignore_errors=True)

    def _dados_antigos(self, extra_no_pai: bool = False):
        (self.velha / "outputs").mkdir(parents=True)
        (self.velha / "outputs" / "relatorio.pdf").write_bytes(b"%PDF teste")
        cfg = {"user_name": "Ana", "screening_base": str(self.velha / "rfb" / "base.parquet"),
               "team_dir": r"\\servidor\equipe"}
        (self.velha / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        if extra_no_pai:
            (self.velha.parent / "_toolchain").mkdir()

    def test_app_instalado_renomeia_e_apaga_a_pasta_antiga(self):
        self._dados_antigos()
        d = config.pasta_de_dados(self.local, migrar=True)
        self.assertEqual(d, self.nova)
        self.assertEqual((self.nova / "outputs" / "relatorio.pdf").read_bytes(), b"%PDF teste")
        self.assertFalse((self.local / "BatisAnalyser").exists())
        cfg = json.loads((self.nova / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["screening_base"], str(self.nova / "rfb" / "base.parquet"))
        self.assertEqual(cfg["team_dir"], r"\\servidor\equipe")       # caminho fora da pasta: não muda
        self.assertEqual(cfg["user_name"], "Ana")

    def test_pasta_antiga_com_outras_coisas_fica_so_com_elas(self):
        self._dados_antigos(extra_no_pai=True)
        d = config.pasta_de_dados(self.local, migrar=True)
        self.assertEqual(d, self.nova)
        self.assertFalse(self.velha.exists())
        self.assertTrue((self.local / "BatisAnalyser" / "_toolchain").is_dir())

    def test_codigo_fonte_e_testes_nao_mexem(self):
        self._dados_antigos()
        self.assertEqual(config.pasta_de_dados(self.local, migrar=False), self.velha)
        self.assertTrue(self.velha.is_dir())
        self.assertFalse(self.nova.exists())

    def test_arquivo_preso_usa_a_antiga_desta_vez(self):
        self._dados_antigos()
        with mock.patch.object(config.os, "rename", side_effect=PermissionError("em uso")):
            d = config.pasta_de_dados(self.local, migrar=True, tentativas=2)
        self.assertEqual(d, self.velha)
        self.assertTrue((self.velha / "outputs" / "relatorio.pdf").is_file())
        self.assertEqual(config.pasta_de_dados(self.local, migrar=True), self.nova)   # próxima abertura

    def test_as_duas_existem_vale_a_nova_e_a_antiga_fica_intacta(self):
        self._dados_antigos()
        self.nova.mkdir(parents=True)
        self.assertEqual(config.pasta_de_dados(self.local, migrar=True), self.nova)
        self.assertTrue((self.velha / "outputs" / "relatorio.pdf").is_file())

    def test_instalacao_nova_usa_mergedesk(self):
        self.assertEqual(config.pasta_de_dados(self.local, migrar=True), self.nova)
        self.assertFalse((self.local / "BatisAnalyser").exists())


class PastaDaEquipe(unittest.TestCase):
    def setUp(self):
        self.one = Path(tempfile.mkdtemp(prefix="mergedesk_onedrive_"))
        self.velha = self.one / "BatisAnalyser-Equipe"
        self.nova = self.one / "MergeDesk-Equipe"

    def tearDown(self):
        shutil.rmtree(self.one, ignore_errors=True)

    def test_app_instalado_renomeia_a_pasta_do_onedrive(self):
        self.velha.mkdir()
        (self.velha / "rfb_base_202611.parquet").write_bytes(b"x" * 10)
        with mock.patch.object(config.sys, "frozen", True, create=True), \
                mock.patch.object(config, "team_dir", return_value=None), \
                mock.patch.dict(os.environ, {"OneDrive": str(self.one)}):
            d = config.default_shared_dir()
        self.assertEqual(d, self.nova)
        self.assertTrue((self.nova / "rfb_base_202611.parquet").is_file())
        self.assertFalse(self.velha.exists())

    def test_quem_nao_tinha_pasta_ganha_a_mergedesk(self):
        with mock.patch.object(config, "team_dir", return_value=None), \
                mock.patch.dict(os.environ, {"OneDrive": str(self.one)}):
            d = config.default_shared_dir()
        self.assertEqual(d, self.nova)
        self.assertTrue(self.nova.is_dir())
        self.assertFalse(self.velha.exists())

    def test_codigo_fonte_nao_renomeia(self):
        self.velha.mkdir()
        with mock.patch.object(config.sys, "frozen", False, create=True):
            self.assertEqual(config._pasta_equipe_nova(self.velha), self.velha)
        self.assertTrue(self.velha.is_dir())

    def test_pasta_escolhida_com_nome_antigo_e_atualizada_no_config(self):
        self.velha.mkdir()
        salvo = {}
        with mock.patch.object(config.sys, "frozen", True, create=True), \
                mock.patch.object(config, "load_config", return_value={"team_dir": str(self.velha)}), \
                mock.patch.object(config, "save_config", side_effect=salvo.update):
            d = config.team_dir()
        self.assertEqual(d, self.nova)
        self.assertEqual(salvo, {"team_dir": str(self.nova)})

    def test_outra_pasta_escolhida_nao_muda(self):
        outra = self.one / "Pasta do fundo"
        outra.mkdir()
        with mock.patch.object(config, "load_config", return_value={"team_dir": str(outra)}), \
                mock.patch.object(config, "save_config") as sv:
            self.assertEqual(config.team_dir(), outra)
        sv.assert_not_called()


class NomeDoExe(unittest.TestCase):
    """BatisAnalyser.exe vira MergeDesk.exe. Atalhos e registro reais nunca são tocados aqui."""

    def setUp(self):
        from app import updater
        self.up = updater
        self.d = Path(tempfile.mkdtemp(prefix="mergedesk_exe_"))
        self.dados = self.d / "dados"
        self.exe_velho = self.d / "BatisAnalyser.exe"
        self.exe_novo = self.d / "MergeDesk.exe"
        self.chamadas = []
        for nome, valor in (("_consertar_atalhos", lambda v, n: self.chamadas.append(("atalhos", v, n)) or 2),
                            ("_consertar_registro", lambda v, n: self.chamadas.append(("registro", v, n)) or True)):
            p = mock.patch.object(updater, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(updater.sys, "frozen", True, create=True)
        p.start()
        self.addCleanup(p.stop)
        exe_antes = updater.sys.executable
        self.addCleanup(setattr, updater.sys, "executable", exe_antes)
        self.addCleanup(shutil.rmtree, self.d, True)

    def _esperar_marca(self):
        import time
        for _ in range(100):
            if (self.dados / "nome_exe_mergedesk.ok").exists():
                return True
            time.sleep(0.02)
        return False

    def _esperar(self, cond):
        import time
        for _ in range(200):
            if cond():
                return True
            time.sleep(0.02)
        return False

    def test_exe_com_nome_antigo_se_copia_e_conserta_os_atalhos(self):
        # o exe em uso não pode mudar de nome (o PyInstaller encerra o programa): ele se COPIA para MergeDesk.exe
        self.exe_velho.write_bytes(b"MZ teste")
        self.up.sys.executable = str(self.exe_velho)
        self.assertEqual(self.up.trocar_nome_do_exe(self.dados), "copiando")
        self.assertTrue(self._esperar_marca())
        self.assertTrue(self.exe_velho.exists())                         # o arquivo em uso fica onde está
        self.assertEqual(self.exe_novo.read_bytes(), b"MZ teste")
        self.assertEqual(Path(self.up.sys.executable), self.exe_velho)  # sys.executable não muda
        self.assertIn(("atalhos", self.exe_velho.resolve(), self.exe_novo.resolve()), self.chamadas)
        self.assertFalse((self.d / "MergeDesk.copia.exe").exists())

    def test_nome_antigo_nao_rebaixa_um_mergedesk_mais_novo(self):
        import os, time
        self.exe_velho.write_bytes(b"MZ velho")
        self.exe_novo.write_bytes(b"MZ mais novo")
        agora = time.time()
        os.utime(self.exe_velho, (agora - 3600, agora - 3600))
        self.up.sys.executable = str(self.exe_velho)
        self.assertEqual(self.up.trocar_nome_do_exe(self.dados), "copiando")
        self.assertTrue(self._esperar_marca())
        self.assertEqual(self.exe_novo.read_bytes(), b"MZ mais novo")

    def test_nome_antigo_mais_novo_atualiza_a_copia(self):
        # atualizou pelo app na mesma sessão: o BatisAnalyser.exe novo substitui o MergeDesk.exe antigo
        import os, time
        self.exe_velho.write_bytes(b"MZ 1.9.43")
        self.exe_novo.write_bytes(b"MZ 1.9.42")
        agora = time.time()
        os.utime(self.exe_novo, (agora - 3600, agora - 3600))
        self.dados.mkdir(parents=True)
        (self.dados / "nome_exe_mergedesk.ok").write_text("1 atalho(s) trocado(s)\n", encoding="utf-8")
        self.up.sys.executable = str(self.exe_velho)
        self.assertEqual(self.up.trocar_nome_do_exe(self.dados), "copiando")
        # espera pela data (stat não abre o arquivo; ler durante a troca impediria o os.replace no Windows)
        alvo = self.exe_velho.stat().st_mtime
        self.assertTrue(self._esperar(lambda: self.exe_novo.stat().st_mtime >= alvo - 1
                                      and not (self.d / "MergeDesk.copia.exe").exists()))
        self.assertEqual(self.exe_novo.read_bytes(), b"MZ 1.9.43")
        import time as _t
        _t.sleep(0.1)
        self.assertEqual(self.chamadas, [])                              # atalhos já trocados: não repete

    def test_ja_com_nome_novo_conserta_uma_vez_so_e_apaga_sobra(self):
        self.exe_novo.write_bytes(b"MZ")
        self.exe_velho.write_bytes(b"MZ velho")
        self.up.sys.executable = str(self.exe_novo)
        self.assertEqual(self.up.trocar_nome_do_exe(self.dados), "ja_novo")
        self.assertFalse(self.exe_velho.exists())
        self.assertTrue(self._esperar_marca())
        self.chamadas.clear()
        self.assertEqual(self.up.trocar_nome_do_exe(self.dados), "ja_novo")
        self.assertEqual(self.chamadas, [])

    def test_codigo_fonte_nao_mexe(self):
        self.exe_velho.write_bytes(b"MZ")
        self.up.sys.executable = str(self.exe_velho)
        with mock.patch.object(self.up.sys, "frozen", False, create=True):
            self.assertEqual(self.up.trocar_nome_do_exe(self.dados), "nada")
        self.assertTrue(self.exe_velho.exists())

    def test_limpeza_apaga_sobras_com_os_dois_nomes(self):
        for n in ("MergeDesk.old.exe", "MergeDesk.update.exe", "BatisAnalyser.old.exe", "BatisAnalyser.update.exe"):
            (self.d / n).write_bytes(b"x")
        self.up._cleanup(self.exe_novo)
        self.assertEqual(sorted(p.name for p in self.d.iterdir()), [])

    def test_pasta_da_equipe_recebe_mergedesk_e_perde_o_nome_antigo(self):
        app_dir = self.d / "equipe" / "_app"
        app_dir.mkdir(parents=True)
        (app_dir / "BatisAnalyser.exe").write_bytes(b"MZ antigo")
        (app_dir / "version.txt").write_text("1.9.41", encoding="utf-8")
        self.exe_novo.write_bytes(b"MZ 1.9.42")
        self.up._push("1.9.42", self.exe_novo, app_dir)
        self.assertEqual((app_dir / "MergeDesk.exe").read_bytes(), b"MZ 1.9.42")
        self.assertFalse((app_dir / "BatisAnalyser.exe").exists())
        self.assertEqual((app_dir / "version.txt").read_text(encoding="utf-8"), "1.9.42")


@unittest.skipUnless(os.name == "nt", "atalhos do Windows")
class AtalhosDeVerdade(unittest.TestCase):
    """Roda o PowerShell de verdade, mas só numa pasta temporária (MD_PASTAS_ATALHOS)."""

    def test_atalho_que_abria_o_exe_antigo_passa_a_abrir_o_novo(self):
        import subprocess
        from app import updater
        d = Path(tempfile.mkdtemp(prefix="mergedesk_lnk_"))
        self.addCleanup(shutil.rmtree, d, True)
        velho, novo, outro = d / "BatisAnalyser.exe", d / "MergeDesk.exe", d / "Outro.exe"
        for f in (velho, novo, outro):
            f.write_bytes(b"MZ")
        (d / "sub").mkdir()
        criar = ("$w=New-Object -ComObject WScript.Shell;"
                 "$a=$w.CreateShortcut($env:L1);$a.TargetPath=$env:V;$a.IconLocation=$env:V+',0';$a.Arguments='--x';$a.Save();"
                 "$b=$w.CreateShortcut($env:L2);$b.TargetPath=$env:O;$b.Save()")
        env = {**os.environ, "L1": str(d / "sub" / "MergeDesk.lnk"), "L2": str(d / "Outro.lnk"), "V": str(velho), "O": str(outro)}
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", criar], env=env, check=True,
                       capture_output=True)
        with mock.patch.dict(os.environ, {"MD_PASTAS_ATALHOS": str(d)}):
            self.assertEqual(updater._consertar_atalhos(velho, novo), 1)
        ler = ("$w=New-Object -ComObject WScript.Shell;foreach($l in @($env:L1,$env:L2)){$s=$w.CreateShortcut($l);"
               "Write-Output ($s.TargetPath+'|'+$s.IconLocation+'|'+$s.Arguments)}")
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ler], env=env,
                             capture_output=True, text=True).stdout.strip().splitlines()
        self.assertEqual(out[0], f"{novo}|{novo},0|--x")
        self.assertTrue(out[1].startswith(f"{outro}|"))


if __name__ == "__main__":
    unittest.main()
