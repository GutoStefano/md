"""Confere no navegador os critérios próprios em Config › Tese do fundo: número com limite e pergunta de sim ou não, a biblioteca
de prontos, editar, ligar como deal-breaker, trocar de perfil e remover (até 10 por tese).

Fora da suíte automática, porque precisa do Edge e do Playwright. Abre o app real com uma pasta de dados temporária, sem IA:

    "%LOCALAPPDATA%\\BatisAnalyser\\_toolchain\\py3127\\tools\\python.exe" tests\\limites_proprios_no_navegador.py [pasta para as fotos]
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
LOCAL = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser"
sys.path.insert(0, str(LOCAL / "_toolchain" / "pwlibs"))
from playwright.sync_api import sync_playwright  # noqa: E402

PY = LOCAL / "runtime" / "python" / "python.exe"
PORTA = 8798
BASE = f"http://127.0.0.1:{PORTA}"
ATAQUE = "<img src=x onerror=window.__xss=1>"
falhas: list[str] = []


def conferir(nome, ok, info=""):
    print(("ok     " if ok else "FALHOU ") + nome + (f"  [{str(info)[:300]}]" if info != "" else ""), flush=True)
    if not ok:
        falhas.append(nome)


def tese_salva() -> dict:
    return json.loads(urllib.request.urlopen(BASE + "/api/tese", timeout=10).read())


def preencher(pg, nome, valor, op="max", un="", como="", tipo=None, valor2="", periodo=""):
    """O tipo sai da unidade, como o usuário escolheria: % vira percentual, R$ vira dinheiro, x vira múltiplo."""
    tipo = tipo or ("pct" if un == "%" else "multiplo" if un == "x" else "moeda" if un.startswith(("R$", "US$"))
                    else "prazo" if un in ("dias", "meses", "anos") else "numero")
    if tipo == "simnao":
        pg.click('[data-cl-modo="sn"]')
        pg.fill("#tsClNome", nome)
        pg.select_option("#tsClOp", op if op in ("sim", "nao") else "sim")
        pg.fill("#tsClComo", como)
        return
    pg.click('[data-cl-modo="num"]')
    pg.fill("#tsClNome", nome)
    pg.select_option("#tsClTipo", tipo)
    pg.select_option("#tsClOp", op)
    if tipo in ("moeda", "prazo"):
        pg.select_option("#tsClUnSel", un)
    elif tipo == "numero":
        pg.fill("#tsClUn", un)
    if tipo != "simnao":
        pg.fill("#tsClValor", valor)
    if op == "entre":
        pg.fill("#tsClValor2", valor2)
    pg.select_option("#tsClPer", periodo)
    pg.fill("#tsClComo", como)


def adicionar(pg, nome, valor, **kw):
    pg.click("#tsClAdd")
    preencher(pg, nome, valor, **kw)
    pg.click("#tsClOk")
    pg.wait_for_timeout(400)


def abrir_config(pg):
    """A tela de licença cobre o app numa instalação nova. Só nesta página de teste ela fica escondida: o teste é da tela de Config."""
    pg.add_style_tag(content="#licLock, .driver-overlay, .driver-popover{display:none !important}")
    pg.evaluate("switchTab('settings')")
    pg.wait_for_timeout(400)


def main() -> int:
    fotos = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    dados = Path(tempfile.mkdtemp(prefix="limites_app_"))
    env = {**os.environ, "BATIS_DATA_DIR": str(dados), "BATIS_PORT": str(PORTA), "BATIS_HOST": "127.0.0.1"}
    srv = subprocess.Popen([str(PY), str(RAIZ / "serve.py"), "--no-browser"], env=env, cwd=str(RAIZ), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                tese_salva()
                break
            except Exception:
                time.sleep(0.5)
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", headless=True)
            pg = b.new_page(viewport={"width": 1500, "height": 1000})
            erros: list[str] = []
            pg.on("pageerror", lambda e: erros.append(str(e)))
            pg.goto(BASE + "/", wait_until="domcontentloaded")
            pg.wait_for_timeout(2500)
            abrir_config(pg)
            pg.locator("#teseCard").scroll_into_view_if_needed()

            conferir("o botão de adicionar aparece e o formulário não", pg.is_visible("#tsClAdd") and not pg.is_visible("#tsClForm"))
            conferir("sem limite criado, nenhuma linha extra", pg.locator("#tsCl .ts-cl").count() == 0)

            pg.click("#tsClAdd")
            conferir("abrir o formulário esconde o botão", pg.is_visible("#tsClForm") and not pg.is_visible("#tsClAdd"))
            conferir("critério novo começa na pergunta de sim ou não, com os prontos à vista",
                     pg.get_attribute('[data-cl-modo="sn"]', "aria-checked") == "true" and pg.is_visible("#tsClLib")
                     and not pg.is_visible("#tsClValor") and pg.inner_text("#tsClNomeT") == "Pergunta")
            pg.click("#tsClOk")
            conferir("sem pergunta, avisa e não salva", "pergunta" in pg.inner_text("#tsClErr") and tese_salva()["tese"]["custom_limits"] == [], pg.inner_text("#tsClErr"))
            pg.click('[data-cl-modo="num"]')
            conferir("no número aparecem tipo, período e valor", pg.is_visible("#tsClTipo") and pg.is_visible("#tsClPer") and pg.is_visible("#tsClValor")
                     and "simnao" not in [o.get_attribute("value") for o in pg.locator("#tsClTipo option").all()])
            pg.fill("#tsClNome", "CAC")
            pg.click("#tsClOk")
            conferir("sem valor, avisa e não salva", "valor" in pg.inner_text("#tsClErr") and tese_salva()["tese"]["custom_limits"] == [], pg.inner_text("#tsClErr"))
            preencher(pg, "CAC", "abc", un="R$")
            pg.click("#tsClOk")
            pg.wait_for_timeout(400)
            conferir("valor que não é número mostra o erro do servidor", "número" in pg.inner_text("#tsClErr") and pg.is_visible("#tsClForm"), pg.inner_text("#tsClErr"))
            preencher(pg, "CAC", "1.500", un="R$", como="despesas de vendas ÷ clientes novos")
            if fotos:
                pg.locator("#teseCard .ts-sec").first.screenshot(path=str(fotos / "tela_formulario.png"))
            pg.click("#tsClOk")
            pg.wait_for_timeout(500)
            if fotos:
                pg.locator("#teseCard .ts-sec").first.screenshot(path=str(fotos / "tela_um_limite.png"))

            d = tese_salva()
            lim = d["tese"]["custom_limits"]
            conferir("salva o limite com o número certo", len(lim) == 1 and lim[0]["valor"] == 1500 and lim[0]["nome"] == "CAC", lim)
            cid = lim[0]["id"]
            conferir("o formulário fecha e o botão volta", not pg.is_visible("#tsClForm") and pg.is_visible("#tsClAdd"))
            conferir("a linha mostra o rótulo do relatório", "CAC ≤ R$ 1.500" in pg.inner_text("#tsCl"), pg.inner_text("#tsCl"))
            conferir("adicionar não troca o perfil", d["tese"]["perfil"] == "search_fund", d["tese"]["perfil"])
            conferir("o resumo conta o limite", "1 critério próprio" in pg.inner_text("#tsResumo"), pg.inner_text("#tsResumo"))

            sw = pg.locator(f'[data-flag="{cid}"]')
            conferir("aparece em Deal-breakers, desligado", sw.count() == 1 and not sw.is_checked() and "CAC acima de R$ 1.500" in pg.inner_text("#tsFlags"))
            pg.locator(f'label:has([data-flag="{cid}"])').click()
            pg.wait_for_timeout(400)
            d = tese_salva()
            conferir("ligar como deal-breaker salva", d["tese"]["flags_on"][cid] is True)
            conferir("a regra passa a contar 6", "dos 6" in pg.inner_text("#tsNof"), pg.inner_text("#tsNof"))

            campo = pg.locator(f'[data-clid="{cid}"] [data-cl-valor]')
            campo.fill("800,5")
            pg.wait_for_timeout(1000)
            conferir("editar o número salva sozinho", tese_salva()["tese"]["custom_limits"][0]["valor"] == 800.5)
            conferir("o campo não é redesenhado enquanto digita", campo.input_value() == "800,5", campo.input_value())
            campo.fill("")
            pg.locator("#teseCard .ts-resumo").click()
            pg.wait_for_timeout(400)
            conferir("campo vazio não apaga o limite", tese_salva()["tese"]["custom_limits"][0]["valor"] == 800.5)
            conferir("e volta a mostrar o último valor", pg.locator(f'[data-clid="{cid}"] [data-cl-valor]').input_value() == "800,5")

            pg.click(f'[data-clid="{cid}"] [data-cl-edit]')
            conferir("editar traz os dados", pg.input_value("#tsClNome") == "CAC" and pg.input_value("#tsClTipo") == "moeda"
                     and pg.input_value("#tsClUnSel") == "R$" and "vendas" in pg.input_value("#tsClComo"))
            preencher(pg, "CAC pago", "300", op="min", un="R$ mil")
            pg.click("#tsClOk")
            pg.wait_for_timeout(400)
            d = tese_salva()
            c = d["tese"]["custom_limits"][0]
            conferir("editar mantém o id e o interruptor", c["id"] == cid and d["tese"]["flags_on"][cid] is True and c["op"] == "min", c)
            conferir("o rótulo acompanha", "CAC pago ≥ R$ 300 mil" in pg.inner_text("#tsCl") and "CAC pago abaixo de R$ 300 mil" in pg.inner_text("#tsFlags"))

            adicionar(pg, "cac PAGO", "1")
            conferir("nome repetido é recusado, com o formulário aberto", "Já existe" in pg.inner_text("#tsClErr") and pg.is_visible("#tsClForm"), pg.inner_text("#tsClErr"))
            pg.click("#tsClCancel")
            conferir("cancelar fecha sem salvar", not pg.is_visible("#tsClForm") and len(tese_salva()["tese"]["custom_limits"]) == 1)

            adicionar(pg, ATAQUE, "1")
            conferir("nome com código aparece como texto", ATAQUE in pg.inner_text("#tsCl") and ATAQUE in pg.inner_text("#tsFlags"))
            conferir("nenhuma tag entra na página e nada roda", pg.locator("#teseCard img").count() == 0 and pg.evaluate("window.__xss") is None)

            pg.click('[data-perfil="private_equity"]')
            pg.wait_for_timeout(500)
            d = tese_salva()
            conferir("trocar de perfil muda os limites fixos", d["tese"]["ev_max_mm"] == 500 and d["tese"]["perfil"] == "private_equity")
            conferir("e mantém os limites próprios e o interruptor", len(d["tese"]["custom_limits"]) == 2 and d["tese"]["flags_on"][cid] is True)
            pg.click("#tsReset")
            pg.wait_for_timeout(500)
            d = tese_salva()
            conferir("restaurar o padrão também os mantém", d["tese"]["ev_max_mm"] == 100 and len(d["tese"]["custom_limits"]) == 2)

            # tipos novos: faixa com período, sim ou não, múltiplo e prazo
            pg.click("#tsClAdd")
            preencher(pg, "Churn", "2", op="entre", valor2="8", un="%", periodo="ltm")
            prev = pg.inner_text("#tsClPrev")
            conferir("a prévia explica a faixa", "entre 2% e 8%" in prev and "fora da faixa" in prev and "LTM" in prev, prev)
            conferir("na faixa aparecem os dois valores", pg.is_visible("#tsClValor2") and pg.inner_text("#tsClV1") .startswith("De"))
            pg.click("#tsClOk"); pg.wait_for_timeout(450)
            pg.click("#tsClAdd")
            pg.click('[data-cl-modo="num"]'); pg.click('[data-cl-modo="sn"]')
            pg.fill("#tsClNome", "Auditoria externa")
            conferir("no sim ou não, sem número nem unidade", not pg.is_visible("#tsClValor") and not pg.is_visible("#tsClUnW")
                     and not pg.is_visible("#tsClPer"))
            conferir("a prévia do sim ou não", "for sim" in pg.inner_text("#tsClPrev"), pg.inner_text("#tsClPrev"))
            pg.click("#tsClOk"); pg.wait_for_timeout(450)
            adicionar(pg, "Dívida/EBITDA", "2,5", un="x")
            adicionar(pg, "Payback", "18", un="meses", periodo="media_3a")
            lista, flags = pg.inner_text("#tsCl"), pg.inner_text("#tsFlags")
            for rot in ("Churn entre 2% e 8% (LTM)", "Auditoria externa: sim", "Dívida/EBITDA ≤ 2,5x", "Payback ≤ 18 meses (média 3 anos)"):
                conferir(f"a linha mostra {rot}", rot in lista, lista)
            conferir("deal-breakers dizem o contrário", "Churn fora de 2% a 8% (LTM)" in flags and "Auditoria externa: não" in flags, flags)
            conferir("o sim ou não não tem campo de número", pg.locator('#tsCl .ts-cl:has-text("Auditoria") [data-cl-valor]').count() == 0)
            fim = pg.locator('#tsCl .ts-cl:has-text("Churn") [data-cl-valor2]')
            fim.fill("9"); pg.wait_for_timeout(1000)
            churn = [c for c in tese_salva()["tese"]["custom_limits"] if c["nome"] == "Churn"][0]
            conferir("editar o fim da faixa na linha salva sozinho", churn["valor2"] == 9 and churn["periodo"] == "ltm" and churn["tipo"] == "pct", churn)
            pg.click('#tsCl .ts-cl:has-text("Churn") [data-cl-edit]')
            conferir("editar a faixa traz tipo, condição e período", pg.input_value("#tsClTipo") == "pct" and pg.input_value("#tsClOp") == "entre"
                     and pg.input_value("#tsClValor2") == "9" and pg.input_value("#tsClPer") == "ltm")
            if fotos:
                pg.locator("#tsClForm").screenshot(path=str(fotos / "tela_faixa.png"))
            pg.click("#tsClCancel")
            conferir("com seis, ainda dá para adicionar", len(tese_salva()["tese"]["custom_limits"]) == 6 and pg.is_visible("#tsClAdd"))

            # pergunta de sim ou não escrita pelo usuário, com o que conta como sim
            pg.click("#tsClAdd")
            preencher(pg, "É defensável?", "", tipo="simnao", como="tem patente, marca forte ou contratos longos")
            conferir("a prévia da pergunta explica que a IA responde", "A IA responde" in pg.inner_text("#tsClPrev")
                     and "for sim" in pg.inner_text("#tsClPrev"), pg.inner_text("#tsClPrev"))
            if fotos:
                pg.locator("#tsClForm").screenshot(path=str(fotos / "tela_pergunta.png"))
            pg.click("#tsClOk")
            pg.wait_for_timeout(400)
            c = [x for x in tese_salva()["tese"]["custom_limits"] if x["nome"] == "É defensável?"]
            conferir("a pergunta é salva como sim ou não", len(c) == 1 and c[0]["tipo"] == "simnao" and c[0]["valor"] == 1 and "patente" in c[0]["como"], c)
            conferir("a linha mostra a pergunta e com o que passa", "É defensável?" in pg.inner_text("#tsCl") and "passa com" in pg.inner_text("#tsCl"))
            conferir("o deal-breaker diz a resposta que pesa contra", "É defensável? Não" in pg.inner_text("#tsFlags"), pg.inner_text("#tsFlags"))

            # biblioteca: um número pronto (preenche tudo) e uma pergunta pronta
            pg.click("#tsClAdd")
            pg.click('[data-cl-grupo]:has-text("SaaS")')
            pg.click('[data-cl-pronto]:has-text("LTV/CAC")')
            conferir("o pronto preenche o formulário", pg.input_value("#tsClNome") == "LTV/CAC" and pg.input_value("#tsClTipo") == "multiplo"
                     and pg.input_value("#tsClOp") == "min" and pg.input_value("#tsClValor") == "3" and pg.input_value("#tsClPer") == "ultimo_ano"
                     and "CAC" in pg.input_value("#tsClComo"))
            if fotos:
                pg.locator("#tsClForm").screenshot(path=str(fotos / "tela_pronto.png"))
            pg.click("#tsClOk"); pg.wait_for_timeout(450)
            pg.click("#tsClAdd")
            pg.click('[data-cl-grupo]:has-text("SaaS")')
            conferir("o pronto que já está na tese fica desligado", pg.locator('[data-cl-pronto]:has-text("LTV/CAC")').is_disabled())
            pg.click('[data-cl-pronto="1:0"]')                          # CAC: o primeiro do grupo SaaS
            conferir("pronto sem valor padrão pede o valor", pg.input_value("#tsClValor") == "" and pg.evaluate("document.activeElement.id") == "tsClValor")
            pg.click('[data-cl-grupo]:has-text("sim ou não")')
            pg.click('[data-cl-pronto]:has-text("depende do dono")')
            conferir("a pergunta pronta vai para o modo sim ou não, passando com não",
                     pg.get_attribute('[data-cl-modo="sn"]', "aria-checked") == "true" and pg.input_value("#tsClOp") == "nao")
            pg.click("#tsClOk"); pg.wait_for_timeout(450)
            adicionar(pg, "Margem bruta", "40", op="min", un="%")
            conferir("no décimo critério o botão some", len(tese_salva()["tese"]["custom_limits"]) == 10 and not pg.is_visible("#tsClAdd"),
                     len(tese_salva()["tese"]["custom_limits"]))
            pg.click('#tsCl .ts-cl:has-text("É defensável?") [data-cl-edit]')
            conferir("editar a pergunta abre no modo sim ou não, sem a biblioteca",
                     pg.get_attribute('[data-cl-modo="sn"]', "aria-checked") == "true" and not pg.is_visible("#tsClLib")
                     and pg.input_value("#tsClNome") == "É defensável?")
            pg.click("#tsClCancel")
            if fotos:
                pg.locator("#teseCard").screenshot(path=str(fotos / "tela_dez_criterios.png"))

            pg.reload(wait_until="domcontentloaded")
            pg.wait_for_timeout(2500)
            abrir_config(pg)
            conferir("depois de reabrir, continuam lá", pg.locator("#tsCl .ts-cl").count() == 10)

            pg.click(f'[data-clid="{cid}"] [data-cl-del]')
            pg.wait_for_timeout(500)
            d = tese_salva()
            conferir("remover apaga o limite e o interruptor", cid not in [c["id"] for c in d["tese"]["custom_limits"]] and cid not in d["tese"]["flags_on"])
            conferir("com vaga de novo, o botão volta", pg.is_visible("#tsClAdd"))
            while pg.locator("#tsCl [data-cl-del]").count():
                pg.locator("#tsCl [data-cl-del]").first.click()
                pg.wait_for_timeout(350)
            d = tese_salva()
            conferir("removidos todos, a tese volta a ser a padrão", d["tese"]["custom_limits"] == [] and d["padrao"] is True, d["padrao"])
            conferir("nenhum erro de script", not erros, erros[:3])
            b.close()
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except Exception:
            srv.kill()
        shutil.rmtree(dados, ignore_errors=True)
    print("\nRESULTADO:", "tudo certo" if not falhas else f"{len(falhas)} falhas: {falhas}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
