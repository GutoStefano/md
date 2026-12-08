# -*- coding: utf-8 -*-
"""Proposta comercial do MergeDesk para um fundo (HTML -> PDF pelo Edge), no visual do guia de instalação.
Versão enxuta (pedido dele em 07/12/2026: "diminua esse tanto de informação, tá muito poluído"):
capa + valor e o que inclui + condições e próximos passos.
Uso: PW_LIB=<pasta do playwright> python gerar_proposta.py <saida.pdf> [--fundo=Nome] [--usuarios=3]
     [--por-usuario=690] [--desconto-anual=30] [--validade=10/01/2027] [--sem-avaliacao]
--desconto-anual: economia do plano anual sobre o mensal, em % (só o percentual aparece; sem valor nominal).
Pedido dele em 07/12: sem comparação com os planos de tabela; mostrar só o que vem na proposta
(tamanho da base, número de APIs, IA para o mercado financeiro).
--por-usuario: preço por usuário (um computador cada) no plano Fundo / Equipe, mensal e sem fidelidade.
  Sem a opção, usa o preço de tabela do Fundo / Equipe (bloco PRECOS, igual ao site e ao /v1/offer do worker)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.environ.get("PW_LIB") or str(Path(__file__).resolve().parents[1] / "pw312"))
from playwright.sync_api import sync_playwright  # noqa: E402

AQUI = Path(__file__).resolve().parent
SAIDA = Path(sys.argv[1])


def opt(nome, padrao=""):
    return next((a.split("=", 1)[1] for a in sys.argv if a.startswith(f"--{nome}=")), padrao)


# ---- PRECOS de tabela (iguais ao site em 07/12/2026) ----
TABELA_EQUIPE, ANALISES_EQUIPE = 2490, 115
# ---- o que vem incluído (base RFB 11/2026 publicada aos clientes em 29/11: 9.163.417 empresas ativas;
#      site: "25+ APIs de mercado"; modelo de faturamento retreinado em 05/12 com 143 mil empresas de receita conhecida)
EMPRESAS, APIS, TREINO = "9,2 mi", "25+", "143 mil"

FUNDO = opt("fundo")
N = int(opt("usuarios", "3"))
PU = int(opt("por-usuario", "0") or 0)
DESC_ANUAL = int(opt("desconto-anual", "0") or 0)
VALIDADE = opt("validade")
COM_AVALIACAO = "--sem-avaliacao" not in sys.argv
FIM_AVALIACAO = "10/01/2027"
EMAIL = "contato@mergedesk.com.br"


def brl(v):
    return "R$ " + f"{v:,.0f}".replace(",", ".")


TOTAL = PU * N if PU else TABELA_EQUIPE

DOBRA = ('<svg viewBox="60 70 280 260" xmlns="http://www.w3.org/2000/svg">'
         '<polygon points="70,80 130,80 230,270 170,270" fill="#AEB4BD"/><polygon points="330,80 270,80 170,270 230,270" fill="#A97C42"/>'
         '<polygon points="200,213 230,270 170,270" fill="#F6DFAE"/><rect x="70" y="80" width="60" height="240" fill="#F2EFEA"/>'
         '<rect x="270" y="80" width="60" height="240" fill="#D6B27C"/></svg>')

celulas = []
if FUNDO:
    celulas.append(("Fundo", FUNDO))
if COM_AVALIACAO:
    celulas.append(("Avaliação gratuita", f"até {FIM_AVALIACAO}"))
celulas.append(("Usuários", str(N)))
celulas.append(("Validade da proposta", VALIDADE) if VALIDADE else ("Contato", EMAIL))
info = '<div class="periodo quatro">' + "".join(f"<div><span>{a}</span><b>{b}</b></div>" for a, b in celulas) + "</div>"

cards = []
if PU:
    cards.append(f'<div><span>Por usuário</span><b>{brl(PU)}</b><small>por mês</small></div>')
    cards.append(f'<div class="on"><span>Total · {N} usuários</span><b>{brl(TOTAL)}</b><small>por mês</small></div>')
else:
    cards.append(f'<div class="on"><span>Plano Fundo / Equipe</span><b>{brl(TOTAL)}</b><small>por mês, até 4 usuários</small></div>')
if DESC_ANUAL:
    cards.append(f'<div><span>Plano anual</span><b>{DESC_ANUAL}%</b><small>de economia sobre o mensal</small></div>')
preco = '<div class="preco">' + "".join(cards) + "</div>"

kv = [("Cobrança", ("Mensal ou anual" if DESC_ANUAL else "Mensal") + ", por Pix ou cartão de crédito.")]
if DESC_ANUAL:
    kv.append(("Plano anual", f"{DESC_ANUAL}% de economia sobre o mensal, cobrado uma vez por ano."))
kv.append(("Fidelidade", ("Nenhuma no mensal" if DESC_ANUAL else "Nenhuma") + ". Ao cancelar, o acesso segue até o fim do mês já pago."))
if COM_AVALIACAO:
    kv.append(("Avaliação", f"Gratuita até {FIM_AVALIACAO}, sem cobrança automática ao final."))
kv.append(("Dados", "Ficam nos computadores da equipe, conforme o Termo de Segurança enviado."))
if VALIDADE:
    kv.append(("Validade", f"Proposta válida até {VALIDADE}."))
kv_html = "".join(f"<div>{a}</div><div>{b}</div>" for a, b in kv)

passo1 = f"Usem as {N} chaves até {FIM_AVALIACAO}." if COM_AVALIACAO else f"Usem o MergeDesk nos {N} computadores."

HTML = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>MergeDesk · Proposta comercial</title>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600&family=Manrope:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
@page {{ size: A4; margin: 15mm 15mm 17mm 15mm; }}
@page :first {{ margin: 0; }}
* {{ box-sizing: border-box; }}
:root {{ --ink:#1C2733; --sub:#4F5D6A; --mut:#7B8794; --line:#DCE1E6; --gold:#A97C42; --navy:#0E1119; --hl:#FBF7EF; }}
body {{ margin:0; font-family:'Manrope',Segoe UI,sans-serif; color:var(--ink); font-size:10.6pt; line-height:1.55; }}
h1,h2 {{ font-family:'Fraunces',Georgia,serif; font-weight:600; color:var(--ink); margin:0; }}
section.pg {{ break-before:page; padding-top:6mm; }}
.capa {{ height:297mm; width:210mm; display:flex; flex-direction:column; background:var(--navy); color:#fff; position:relative; overflow:hidden; }}
.capa .top {{ padding:26mm 22mm 0; display:flex; align-items:center; gap:14px; }}
.capa .top svg {{ width:46px; height:44px; }}
.capa .top .nm {{ font-family:'Fraunces',serif; font-size:21pt; letter-spacing:.2px; }}
.capa .mid {{ padding:44mm 22mm 0; }}
.capa .kick {{ color:#D6B27C; font-size:9pt; letter-spacing:2.4px; text-transform:uppercase; font-weight:600; }}
.capa h1 {{ color:#fff; font-size:31pt; line-height:1.12; margin:10px 0 14px; font-weight:500; }}
.capa .lead {{ color:#C5CBD3; font-size:12pt; max-width:140mm; }}
.capa .rule {{ width:52px; height:2px; background:var(--gold); margin:22px 0 0; }}
.periodo {{ margin:26mm 22mm 0; display:grid; border:1px solid #2A3140; border-radius:10px; }}
.periodo div {{ padding:14px 16px; border-left:1px solid #2A3140; }}
.periodo.quatro {{ grid-template-columns:1fr 1fr; max-width:140mm; }} .periodo.quatro div:nth-child(odd) {{ border-left:0; }} .periodo.quatro div:nth-child(n+3) {{ border-top:1px solid #2A3140; }}
.periodo span {{ display:block; color:#8E97A3; font-size:8pt; letter-spacing:1.4px; text-transform:uppercase; margin-bottom:4px; }}
.periodo b {{ font-weight:600; font-size:10.5pt; color:#fff; }}
.capa .foot {{ margin-top:auto; padding:0 22mm 18mm; color:#8E97A3; font-size:8.6pt; display:flex; justify-content:space-between; }}
.capa .bigmark {{ position:absolute; right:-30mm; bottom:22mm; width:120mm; opacity:.07; }}
.sec {{ display:flex; align-items:baseline; gap:12px; border-bottom:1.5px solid var(--ink); padding-bottom:8px; margin-bottom:16px; }}
.sec .n {{ font-family:'IBM Plex Mono',monospace; color:var(--gold); font-size:9pt; letter-spacing:1px; font-weight:500; white-space:nowrap; }}
.sec h2 {{ font-size:19pt; }}
.lead2 {{ color:var(--sub); font-size:11pt; margin:0 0 20px; }}
.t {{ font-size:8.4pt; letter-spacing:1.6px; text-transform:uppercase; color:var(--mut); font-weight:700; margin:30px 0 10px; }}
.preco {{ display:flex; gap:14px; }}
.preco div {{ flex:1; border:1px solid var(--line); border-radius:10px; padding:18px 20px 16px; }}
.preco div.on {{ border-color:var(--gold); background:var(--hl); }}
.preco span {{ display:block; font-size:8.2pt; letter-spacing:1.4px; text-transform:uppercase; color:var(--mut); font-weight:600; }}
.preco b {{ display:block; font-family:'Fraunces',serif; font-weight:500; font-size:30pt; line-height:1.1; margin:8px 0 2px; }}
.preco small {{ color:var(--sub); font-size:9.6pt; }}
.dest {{ display:grid; grid-template-columns:1fr 1fr 1fr; gap:14px; margin-bottom:16px; }}
.dest div {{ border-top:2px solid var(--gold); padding-top:10px; }}
.dest b {{ display:block; font-family:'Fraunces',serif; font-weight:500; font-size:24pt; line-height:1.1; }}
.dest span {{ display:block; color:var(--sub); font-size:9.4pt; line-height:1.4; margin-top:4px; }}
ul.ck {{ list-style:none; padding:0; margin:0; }}
ul.ck li {{ padding:9px 0 9px 20px; border-bottom:1px solid var(--line); position:relative; }}
ul.ck li:first-child {{ border-top:1px solid var(--line); }}
ul.ck li:before {{ content:""; position:absolute; left:2px; top:16px; width:7px; height:7px; background:var(--gold); border-radius:1px; }}
.kv {{ display:grid; grid-template-columns:36mm 1fr; border-top:1px solid var(--line); }}
.kv div {{ padding:10px 0; border-bottom:1px solid var(--line); }}
.kv div:nth-child(odd) {{ color:var(--mut); font-size:9.6pt; }}
.steps {{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; }}
.steps div {{ border:1px solid var(--line); border-radius:10px; padding:14px 15px; }}
.steps i {{ font-style:normal; font-family:'IBM Plex Mono',monospace; color:var(--gold); font-size:8.6pt; }}
.steps b {{ display:block; font-size:10.6pt; margin:3px 0 4px; }}
.steps span {{ color:var(--sub); font-size:9.4pt; line-height:1.45; display:block; }}
</style></head><body>

<section class="capa">
  <div class="top">{DOBRA}<div class="nm">MergeDesk</div></div>
  <div class="mid">
    <div class="kick">Proposta comercial</div>
    <h1>MergeDesk para<br>a equipe</h1>
    <div class="lead">Plano Fundo / Equipe para {N} usuários.</div>
    <div class="rule"></div>
  </div>
  {info}
  <div class="foot"><span>MergeDesk · mergedesk.com.br</span><span>Dezembro de 2026</span></div>
  <div class="bigmark">{DOBRA}</div>
</section>

<section class="pg">
  <div class="sec"><span class="n">01</span><h2>Plano e proposta</h2></div>
  <p class="lead2">Plano Fundo / Equipe para {N} usuários, com tudo incluído.</p>
  {preco}
  <div class="t">O que vem incluído</div>
  <div class="dest">
    <div><b>{EMPRESAS}</b><span>empresas ativas do Brasil na base, com sócios, faturamento estimado e riscos</span></div>
    <div><b>{APIS}</b><span>APIs e bases de mercado</span></div>
    <div><b>{ANALISES_EQUIPE}</b><span>análises de IA por mês, compartilhadas pela equipe</span></div>
  </div>
  <ul class="ck">
    <li><b>IA treinada para o mercado financeiro:</b> metodologia de private equity e M&amp;A e modelo próprio de faturamento treinado com {TREINO} empresas de receita conhecida</li>
    <li>Todas as ferramentas: análise de CIM, estudo setorial, transações, Raio-X, prospecção e lista de compradores</li>
    <li><b>Ecossistema da equipe sincronizado por todo o time:</b> pipeline, histórico e painel compartilhados na nuvem criptografada, com {N} usuários de chave própria</li>
  </ul>
</section>

<section class="pg">
  <div class="sec"><span class="n">02</span><h2>Condições e próximos passos</h2></div>
  <div class="kv">{kv_html}</div>
  <div class="t">Próximos passos</div>
  <div class="steps">
    <div><i>01</i><b>Avaliar</b><span>{passo1}</span></div>
    <div><i>02</i><b>Aprovar</b><span>Respondam para {EMAIL}.</span></div>
    <div><i>03</i><b>Pagar</b><span>Enviamos o link de pagamento. A licença continua nas mesmas chaves.</span></div>
  </div>
</section>
</body></html>"""

html_path = AQUI / "proposta.html"
html_path.write_text(HTML, encoding="utf-8")
with sync_playwright() as p:
    br = p.chromium.launch(channel="msedge", headless=True)
    pg = br.new_page()
    pg.goto(html_path.as_uri(), wait_until="networkidle")
    pg.evaluate("document.fonts.ready")
    pg.wait_for_timeout(800)
    pg.pdf(path=str(SAIDA), format="A4", print_background=True, prefer_css_page_size=True)
    br.close()
print("ok", SAIDA)
