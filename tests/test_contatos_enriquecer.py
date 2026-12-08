"""Busca de contatos, dez/2026: telefone (+55, fixo/celular), padrão de e-mail com nomes brasileiros, cargo, estado de
cada e-mail, planilha importada e a IA conferida na página. Sem serviços de terceiros com a chave do cliente (saíram em
05/12/2026). Sem internet e sem IA: a rede é trocada por respostas fixas."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import config
from app import contatos_web as C
from app import contatos_import as I
from app import contatos_enriquecer as E


class TestTelefone(unittest.TestCase):
    def test_tipos(self):
        self.assertEqual(C.telefone_br("(11) 3456-7890"), {"tel": "1134567890", "e164": "+551134567890", "tipo": "fixo"})
        self.assertEqual(C.telefone_br("+55 21 99888-7766")["tipo"], "celular")
        self.assertEqual(C.telefone_br("5521998887766")["e164"], "+5521998887766")
        self.assertEqual(C.telefone_br("(31) 8877-6655")["tel"], "31988776655")       # celular antigo ganha o 9
        self.assertEqual(C.telefone_br("0800 123 4567")["tipo"], "0800")

    def test_invalidos(self):
        self.assertIsNone(C.telefone_br("(20) 3456-7890"))                           # DDD que não existe
        self.assertIsNone(C.telefone_br("(11) 83456-7890"))                          # 11 dígitos sem o 9
        self.assertIsNone(C.telefone_br("12345"))
        self.assertEqual(C.extrair("<p>CNPJ 12.345.678/0001-90 · (20) 3333-4444 · (11) 3333-4444</p>", "x.com.br")["telefones"],
                         ["1133334444"])


class TestEmailEPadrao(unittest.TestCase):
    def test_email_valido(self):
        self.assertTrue(C.email_valido("joao.souza@acme.com.br"))
        for ruim in ("joao..souza@acme.com.br", ".joao@acme.com", "joao@acme", "joao souza@acme.com", "@acme.com"):
            self.assertFalse(C.email_valido(ruim), ruim)

    def test_padrao_exato_com_nome_brasileiro(self):
        self.assertEqual(C.padrao_de("maria.silva@x.com.br", "Maria da Silva Santos"), "nome.sobrenome|primeiro")
        self.assertEqual(C.padrao_de("maria.santos@x.com.br", "Maria da Silva Santos"), "nome.sobrenome")
        self.assertEqual(C.padrao_de("jcastelobranco@x.com.br", "José Castelo Branco"), "nsobrenome|composto")
        self.assertEqual(C.padrao_de("m.santos@x.com.br", "Maria dos Santos"), "n.sobrenome")
        self.assertEqual(C.padrao_de("maria.s@x.com.br", "Maria Santos"), "nome.s")
        self.assertEqual(C.padrao_de("contato@x.com.br", "Maria Santos"), "")

    def test_detecta_pelo_nome_conhecido_e_aplica_no_socio(self):
        # o site mostra "pedro.alves" e a planilha diz que é Pedro Henrique Alves: padrão = nome + último sobrenome
        pad = C.detectar_padroes(["pedro.alves@acme.com.br", "contato@acme.com.br"], ["Pedro Henrique Alves"])
        self.assertEqual(pad[0], "nome.sobrenome")
        # e-mail com o primeiro sobrenome vira esse padrão para os sócios
        pad = C.detectar_padroes(["ana.lima@acme.com.br"], ["Ana Lima Prado"])
        self.assertEqual(C.candidatos("Carlos Mota Ribeiro", "acme.com.br", pad)[0], "carlos.mota@acme.com.br")

    def test_candidatos_tiram_particulas_e_acento(self):
        c = C.candidatos("João da Conceição dos Santos", "acme.com.br")
        self.assertEqual(c[0], "joao.santos@acme.com.br")
        self.assertIn("joao.conceicao@acme.com.br", c)                                 # primeiro sobrenome também
        self.assertTrue(all(C.email_valido(x) for x in c))
        self.assertLessEqual(len(c), 3)

    def test_cargo_do_socio(self):
        pags = [("https://acme.com.br/equipe", "<h3>João Souza</h3><p>Sócio-fundador e CEO</p><h3>Ana Lima</h3><p>Designer</p>")]
        self.assertEqual(C.cargo_de("João da Silva Souza", pags), ("Sócio-fundador", "https://acme.com.br/equipe"))
        self.assertEqual(C.cargo_de("Ana Lima", pags), ("", ""))
        r = C.contato_de_socio("João Souza", "acme.com.br", pags, [])
        self.assertEqual((r["verif"], r["cargo"]), ("palpite", "Sócio-fundador"))
        self.assertTrue(r["em"])


class TestConsolidar(unittest.TestCase):
    def test_um_por_pessoa_e_o_mais_forte(self):
        achados = [{"nome": "João Souza", "email": "joao.souza@acme.com.br", "status": "INFERRED", "verif": "palpite"},
                   {"nome": "Maria Lima", "email": "maria@acme.com.br", "status": "CONFIRMED"}]
        imp = [{"nome": "Joao da Silva Souza", "email": "jsouza@acme.com.br", "status": "IMPORTED", "verif": "sua_base",
                "cargo": "Diretor"}]
        out = C.consolidar(achados, imp)
        self.assertEqual(len(out), 2)
        joao = next(p for p in out if p["nome"].lower().startswith("joao"))
        self.assertEqual((joao["email"], joao["verif"]), ("jsouza@acme.com.br", "sua_base"))
        self.assertIn("joao.souza@acme.com.br", joao["outros"])
        self.assertEqual(C.verif(next(p for p in out if p["nome"] == "Maria Lima")), "verificado")   # guardado antes: pelo status

    def test_melhor_socio_ignora_invalido(self):
        m = C.melhor_socio([{"email": "a@x.com", "verif": "invalido"}, {"email": "b@x.com", "status": "INFERRED"}])
        self.assertEqual(m["email"], "b@x.com")


class _Pasta(unittest.TestCase):
    """DATA_DIR temporário: nada encosta nos dados reais do usuário."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.ps = [mock.patch.object(config, "DATA_DIR", d), mock.patch.object(config, "CONFIG_PATH", d / "config.json"),
                   mock.patch.object(config, "UPLOADS_DIR", d / "uploads"), mock.patch.object(config, "OUTPUTS_DIR", d / "outputs"),
                   mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""})]
        for p in self.ps:
            p.start()

    def tearDown(self):
        for p in self.ps:
            p.stop()
        self.tmp.cleanup()


class TestImportar(_Pasta):
    CSV = ("Nome;Cargo;E-mail;Telefone;CNPJ;Site\n"
           "João Souza;Diretor;joao.souza@acme.com.br;(11) 99888-7766;11.222.333/0001-81;\n"
           "Maria Pessoal;Sócia;maria@gmail.com;;11222333000181;\n"
           "Pedro Alves;;pedro..alves@acme.com.br;;;\n"
           "Sem Nada;;;;;acme.com.br\n"
           "Carla Reis;CFO;carla@beta.ind.br;;;\n").encode("cp1252")

    def test_le_e_filtra(self):
        cont, res = I.ler(self.CSV, "meu_crm.csv")
        self.assertEqual(res["aceitas"], 2)
        self.assertEqual(res["pessoal"], 1)                       # Gmail fora (só e-mail da empresa)
        self.assertEqual(res["aceitas"] + res["pessoal"] + res["sem_empresa"] + res["sem_contato"] + res["invalidos"], res["lidas"])
        self.assertEqual(res["invalidos"], 1)
        joao = cont[0]
        self.assertEqual((joao["cnpj"], joao["verif"], joao["tel"]["tipo"]), ("11222333000181", "sua_base", "celular"))
        self.assertTrue(joao["fonte"].endswith("meu_crm.csv"))
        self.assertEqual(cont[1]["dominio"], "beta.ind.br")

    def test_guarda_sem_repetir_e_acha_por_cnpj_ou_dominio(self):
        I.importar(self.CSV, "a.csv")
        I.importar(self.CSV, "a.csv")                             # a mesma planilha duas vezes: não duplica
        self.assertEqual(len(I.da_empresa("11222333000181")), 1)
        self.assertEqual(I.da_empresa("", "www.beta.ind.br")[0]["nome"], "Carla Reis")
        self.assertEqual(I.resumo()["contatos"], 2)
        I.apagar()
        self.assertEqual(I.resumo()["contatos"], 0)

    def test_cabecalho_errado(self):
        with self.assertRaises(ValueError):
            I.ler(b"coluna1,coluna2\na,b\n", "x.csv")

    def test_xlsx(self):
        import io
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active
        ws.append(["Name", "Job Title", "Email", "Company Domain"])
        ws.append(["Ana Prado", "CEO", "ana@gama.com.br", "gama.com.br"])
        buf = io.BytesIO(); wb.save(buf)
        cont, res = I.ler(buf.getvalue(), "export.xlsx")
        self.assertEqual((res["aceitas"], cont[0]["cargo"]), (1, "CEO"))


class TestIA(unittest.TestCase):
    def test_so_passa_o_que_segue_as_regras(self):
        txt = """{"achados": [
          {"nome": "João Souza", "email": "joao@acme.com.br", "url": "https://sindicato.org.br/diretoria"},
          {"nome": "João Souza", "email": "joao@gmail.com", "url": "https://x.org"},
          {"nome": "João Souza", "email": "comercial@acme.com.br", "url": "https://x.org"},
          {"nome": "João Souza", "email": "joao@acme.com.br", "url": "https://www.linkedin.com/in/joao"},
          {"nome": "Fulano Qualquer", "email": "fulano@acme.com.br", "url": "https://x.org"}]}"""
        a = E.parse_ia(txt, "", "acme.com.br", ["João da Silva Souza"])
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["nome"], a[0]["email"]), ("João da Silva Souza", "joao@acme.com.br"))

    def test_confere_na_pagina(self):
        ach = {"nome": "João Souza", "email": "joao@acme.com.br", "url": "https://sindicato.org.br/diretoria"}
        with mock.patch.object(C, "buscar", lambda u: ("<p>Diretoria: João Souza (joao@acme.com.br)</p>", u)):
            self.assertEqual(E.conferir_na_pagina(ach)["verif"], "verificado")
        with mock.patch.object(C, "buscar", lambda u: ("<p>Diretoria: João Souza</p>", u)):
            self.assertIsNone(E.conferir_na_pagina(ach))               # a IA citou, mas a página não mostra: fora


class TestCascata(_Pasta):
    HOME = "<html><body><a href='mailto:contato@acme.com.br'>fale</a> <p>maria.lima@acme.com.br</p></body></html>"

    def setUp(self):
        super().setUp()
        def buscar(url):
            if url.endswith("robots.txt"):
                return "User-agent: *\nAllow: /", url
            return (self.HOME, url) if url.rstrip("/").endswith("acme.com.br") else None
        self.pp = [mock.patch.object(C, "buscar", buscar), mock.patch.object(C, "tem_mx", lambda d, cache=None: True),
                   mock.patch.object(C.time, "sleep", lambda s: None)]
        for p in self.pp:
            p.start()
        self.emp = {"cnpj": "11222333000181", "site": "https://acme.com.br", "socios": "JOAO DA SILVA SOUZA; ACME PARTICIPACOES LTDA"}

    def tearDown(self):
        for p in self.pp:
            p.stop()
        super().tearDown()

    def prog(self):
        return mock.Mock()

    def test_sem_ia_fica_palpite_e_nao_abre_ia(self):
        abriu = mock.Mock()
        r = E.enriquecer(self.emp, self.prog(), usar_ia=False, abrir_ia=abriu)
        abriu.assert_not_called()
        self.assertEqual(r["socios"][0]["email"], "joao.souza@acme.com.br")   # padrão nome.sobrenome visto no site
        self.assertEqual(r["socios"][0]["verif"], "palpite")
        self.assertFalse(r["ia"])
        self.assertIn("11222333000181", C._ler("socios.json"))               # a ficha lê dali

    def test_ia_so_quando_pendente(self):
        import contextlib
        abertas = []

        @contextlib.contextmanager
        def abrir():
            abertas.append(1)
            yield
        achado = {"nome": "Joao da Silva Souza", "email": "joao@acme.com.br", "status": "FOUND_WEB", "verif": "verificado",
                  "fonte": "https://sindicato.org.br"}
        with mock.patch.object(E, "_rodar_ia", lambda e, d, n, p: ([achado], 1, 3)):
            r = E.enriquecer(self.emp, self.prog(), usar_ia=True, abrir_ia=abrir)
        self.assertEqual(abertas, [1])
        self.assertTrue(r["ia"])
        self.assertEqual((r["socios"][0]["email"], r["socios"][0]["verif"]), ("joao@acme.com.br", "verificado"))
        self.assertTrue(any("descartado" in p for p in r["passos"]))

    def test_sem_socio_pessoa(self):
        e = dict(self.emp, socios="ACME PARTICIPACOES LTDA")
        with mock.patch("app.pubdata.cnpj", lambda c: None):
            r = E.enriquecer(e, self.prog())
        self.assertEqual(r["socios"], [])


class TestSemChaveDeTerceiros(_Pasta):
    def test_chaves_da_1940_saem_do_arquivo(self):
        import json
        config.CONFIG_PATH.write_text(json.dumps({"user_name": "Ana", "hunter_api_key": "AbCdEfGh12345678", "apollo_api_key": "x" * 20,
                                                  "contatos_servicos": [{"id": "hunter", "on": True}], "contatos_verificar": True}),
                                      encoding="utf-8")
        cfg = config.load_config()
        salvo = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
        for k in ("hunter_api_key", "apollo_api_key", "contatos_servicos", "contatos_verificar"):
            self.assertNotIn(k, cfg)
            self.assertNotIn(k, salvo)
        self.assertEqual(salvo["user_name"], "Ana")                      # o resto da configuração fica

    def test_enriquecer_nao_chama_servico_de_terceiro(self):
        src = Path(E.__file__).read_text(encoding="utf-8").lower()
        self.assertNotIn("api.hunter.io", src)
        self.assertNotIn("api.apollo.io", src)
        self.assertNotIn("_api_key", src)


class TestLinhaVermelha(unittest.TestCase):
    def test_nao_sonda_caixa_por_smtp(self):
        for mod in (C, E, I):
            src = Path(mod.__file__).read_text(encoding="utf-8")
            self.assertNotIn("import smtplib", src)
            self.assertNotIn("RCPT TO:", src.upper().replace("(RCPT TO)", ""))


if __name__ == "__main__":
    unittest.main()
