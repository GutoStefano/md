"""Busca de contatos (app/contatos_web.py), Fase 1: canais públicos da empresa. Sem internet: usa páginas de exemplo e
troca a rede por fixtures. Cobre extração, SSRF, robots, status e a planilha."""
import os
import tempfile
import unittest

from app import contatos_web as C

HOME = """<html><head><meta charset="utf-8"></head><body>
<nav><a href="/contato">Contato</a> <a href="/sobre">Sobre</a> <a href="https://x.com/outra">externo</a></nav>
<a href="mailto:contato@acme.com.br">Fale conosco</a>
Telefone: (11) 3456-7890 — WhatsApp: <a href="https://wa.me/5511998887766">chame</a>
<a href="https://www.linkedin.com/company/acme-brasil">LinkedIn</a>
<script>var oculto = "naoquero@acme.com.br";</script>
parceiro@fornecedor.com
</body></html>"""
CONTATO = """<html><body>Comercial: vendas@acme.com.br e suporte (arroba) acme (ponto) com (ponto) br
Fone (11) 2222-3333</body></html>"""


def _fake_net(paginas, mx=True):
    """Substitui buscar() e tem_mx() por respostas fixas, por caminho (a chave é o último segmento da URL)."""
    def buscar(url):
        if url.endswith("robots.txt"):
            return "User-agent: *\nAllow: /", url
        seg = url.rstrip("/").rsplit("/", 1)[-1]
        chave = "" if seg == "acme.com.br" else seg
        if chave in paginas:
            return paginas[chave], url
        return None
    return buscar, (lambda dom, cache=None: mx)


class TestExtracao(unittest.TestCase):
    def test_so_texto_visivel_e_mailto(self):
        e = C.extrair(HOME, "acme.com.br")
        self.assertIn("contato@acme.com.br", e["emails"])            # do mailto
        self.assertNotIn("naoquero@acme.com.br", e["emails"])        # dentro de <script>: não entra
        self.assertNotIn("parceiro@fornecedor.com", e["emails"])     # outro domínio: fora
        self.assertEqual(e["telefones"], ["1134567890"])
        self.assertEqual(e["whatsapp"], ["5511998887766"])
        self.assertEqual(e["linkedin"], "https://www.linkedin.com/company/acme-brasil")

    def test_email_ofuscado(self):
        e = C.extrair("suporte (arroba) acme (ponto) com", "acme.com")
        self.assertIn("suporte@acme.com", e["emails"])

    def test_links_internos(self):
        li = C._links_internos(HOME, "https://acme.com.br/", "acme.com.br")
        self.assertIn("https://acme.com.br/contato", li)
        self.assertNotIn("https://x.com/outra", " ".join(li))        # domínio externo não entra


class TestSSRF(unittest.TestCase):
    def test_bloqueia_interno_e_esquema(self):
        for u in ("http://127.0.0.1/", "http://10.0.0.1/", "http://192.168.0.1/", "http://169.254.1.1/",
                  "http://[::1]/", "ftp://acme.com.br/", "file:///etc/passwd"):
            self.assertFalse(C._url_ok(u), u)

    def test_site_de(self):
        self.assertEqual(C._site_de({"email": "joao@acme.com.br"}), "https://acme.com.br")
        self.assertEqual(C._site_de({"email": "x@gmail.com"}), "")                       # provedor
        self.assertEqual(C._site_de({"email": "x@contabilizei.com.br"}), "")             # escritório de contador
        self.assertEqual(C._site_de({"email": "x@acme.com.br", "email_obs": "contador"}), "")
        self.assertEqual(C._site_de({"site": "acme.com.br"}), "https://acme.com.br")


class TestColeta(unittest.TestCase):
    def setUp(self):
        self._b, self._mx = C.buscar, C.tem_mx

    def tearDown(self):
        C.buscar, C.tem_mx = self._b, self._mx

    def _patch(self, paginas, mx=True):
        C.buscar, C.tem_mx = _fake_net(paginas, mx)

    def test_coleta_empresa(self):
        self._patch({"": HOME, "contato": CONTATO})
        r = C.coletar_empresa({"cnpj": "11222333000181", "site": "https://acme.com.br"})
        self.assertEqual(r["status"], "PUBLICLY_FOUND")
        self.assertTrue(r["mx"])
        emails = {x["email"] for x in r["emails"]}
        self.assertIn("contato@acme.com.br", emails)
        self.assertIn("vendas@acme.com.br", emails)
        self.assertEqual(r["linkedin"], "https://www.linkedin.com/company/acme-brasil")
        self.assertTrue(all(x["fonte"].startswith("https://acme.com.br") for x in r["emails"]))

    def test_sem_site_nada(self):
        r = C.coletar_empresa({"cnpj": "11222333000181", "email": "x@gmail.com"})
        self.assertEqual(r["status"], "NOT_FOUND")
        self.assertEqual(r["emails"], [])

    def test_para_em_captcha(self):
        def buscar(url):
            if url.endswith("robots.txt"):
                return "User-agent: *\nAllow: /", url
            raise C._Parar()
        C.buscar, C.tem_mx = buscar, (lambda d, cache=None: True)
        r = C.coletar_empresa({"cnpj": "11222333000181", "site": "https://acme.com.br"})
        self.assertEqual(r.get("erro"), "captcha")

    def test_respeita_robots(self):
        def buscar(url):
            if url.endswith("robots.txt"):
                return "User-agent: *\nDisallow: /", url
            return HOME, url
        C.buscar, C.tem_mx = buscar, (lambda d, cache=None: True)
        r = C.coletar_empresa({"cnpj": "11222333000181", "site": "https://acme.com.br"})
        self.assertEqual(r["emails"], [])                            # robots proíbe tudo: não lê nada


class TestSocio(unittest.TestCase):
    def test_nomes_socios(self):
        n = C.nomes_socios("João da Silva; ACME PARTICIPACOES LTDA; Maria Oliveira; 12.345 FULANO", 1)
        self.assertEqual(len(n), 2)
        self.assertTrue(any("silva" in C._norm_txt_simples(x) for x in n))
        self.assertFalse(any("ACME" in x.upper() and "LTDA" in x.upper() for x in n))

    def test_candidatos_e_padrao(self):
        self.assertEqual(C.candidatos("Ana Beatriz Costa", "acme.com.br")[0], "ana.costa@acme.com.br")
        self.assertEqual(C.candidatos("Ze", "acme.com.br"), [])                      # nome curto: nada
        self.assertEqual(C.detectar_padroes(["joao.souza@acme.com.br", "m.alves@acme.com.br", "contato@acme.com.br"])[0], "nome.sobrenome")

    def test_confirmado_publico_e_inferido(self):
        pags = [("https://acme.com.br/equipe", "<p>João Souza, diretor — joao.souza@acme.com.br</p>")]
        self.assertEqual(C.contato_de_socio("João da Silva Souza", "acme.com.br", pags, [])["status"], "CONFIRMED")
        pub = [("https://acme.com.br", "<p>Contato: joao.souza@acme.com.br</p>")]
        self.assertEqual(C.contato_de_socio("João Souza", "acme.com.br", pub, [])["status"], "PUBLICLY_FOUND")
        inf = C.contato_de_socio("Maria Oliveira", "acme.com.br", [], ["nome.sobrenome"])
        self.assertEqual((inf["status"], inf["email"]), ("INFERRED", "maria.oliveira@acme.com.br"))

    def test_nao_confunde_papel_com_pessoa(self):
        # "vendas@" perto do nome não vira contato confirmado da pessoa (é papel, não pessoa)
        pags = [("https://acme.com.br", "<p>Fale com João: vendas@acme.com.br</p>")]
        r = C.contato_de_socio("João Pereira Lima", "acme.com.br", pags, [])
        self.assertNotEqual(r["email"], "vendas@acme.com.br")
        self.assertEqual(r["status"], "INFERRED")

    def test_melhor_socio(self):
        m = C.melhor_socio([{"email": "a@x.com", "status": "INFERRED"}, {"email": "b@x.com", "status": "CONFIRMED"}])
        self.assertEqual(m["email"], "b@x.com")


class TestXlsx(unittest.TestCase):
    def test_planilha(self):
        import openpyxl
        emp = [{"cnpj": "11222333000181", "razao_social": "ACME LTDA", "nome_fantasia": "Acme", "uf": "SP",
                "email": "x@contabilizei.com.br", "email_obs": "contador"}]
        cont = {"11222333000181": {"cnpj": "11222333000181", "site": "https://acme.com.br", "status": "PUBLICLY_FOUND",
                                   "emails": [{"email": "contato@acme.com.br", "fonte": "https://acme.com.br/contato"}],
                                   "telefones": [{"tel": "1134567890", "fonte": "https://acme.com.br"}],
                                   "whatsapp": [], "linkedin": "https://linkedin.com/company/acme"}}
        out = os.path.join(tempfile.gettempdir(), "contatos_teste_unit.xlsx")
        C.escrever_xlsx(emp, cont, out)
        ws = openpyxl.load_workbook(out).active
        head = [c.value for c in ws[1]]
        self.assertIn("E-mails da empresa", head)
        self.assertIn("Status", head)
        linha = {head[i]: c.value for i, c in enumerate(ws[2])}
        self.assertEqual(linha["Site"], "https://acme.com.br")
        self.assertEqual(linha["E-mails da empresa"], "contato@acme.com.br")
        self.assertEqual(linha["Telefones do site"], "(11) 3456-7890")
        self.assertEqual(linha["Status"], "encontrado no site")


if __name__ == "__main__":
    unittest.main()
