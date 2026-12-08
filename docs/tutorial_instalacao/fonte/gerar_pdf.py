# -*- coding: utf-8 -*-
"""Monta o guia de instalação do MergeDesk (HTML) e gera o PDF pelo Edge.
Uso: python gerar_pdf.py <saida.pdf> [--sem-periodo]"""
import json
import sys
from pathlib import Path

import os
sys.path.insert(0, os.environ.get("PW_LIB") or str(Path(__file__).resolve().parents[1] / "pw312"))
from playwright.sync_api import sync_playwright  # noqa: E402

AQUI = Path(__file__).resolve().parent
IMG = AQUI / "img"
SAIDA = Path(sys.argv[1])
COM_PERIODO = "--sem-periodo" not in sys.argv
COMPLETO = "--completo" in sys.argv        # sem a opção: capa + passos 1 a 4 (download até a ativação)
FUNDO = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--fundo=")), "")
APP = json.loads((IMG / "marks_app.json").read_text(encoding="utf-8"))

LINK = "https://api.mergedesk.com.br/instalador"
EMAIL = "contato@mergedesk.com.br"
EDITOR = "67.715.244 ANTONIO AUGUSTO RIGONI STEFANO"


def src(nome):
    return (IMG / nome).as_uri()


def fig(nome, marks=(), cap="", w="100%", ilustr=False):
    """marks: lista de (n, x, y, w, h) em fração da imagem."""
    m = "".join(
        f'<span class="mk" style="left:{x*100:.2f}%;top:{y*100:.2f}%;width:{ww*100:.2f}%;height:{hh*100:.2f}%"><b>{n}</b></span>'
        for n, x, y, ww, hh in marks)
    c = f'<figcaption>{cap}</figcaption>' if cap else ""
    return f'<figure style="width:{w}"><div class="shot"><img src="{src(nome)}">{m}</div>{c}</figure>'


def app_marks(nome, nums=None):
    d = APP[nome]
    out = []
    for i, k in enumerate(d["marks"]):
        n = nums[i] if nums else k["label"]
        out.append((n, k["x"], k["y"], k["w"], k["h"]))
    return out


def px(n, x, y, w, h, W, H):
    return (n, x / W, y / H, w / W, h / H)


DOBRA = ('<svg viewBox="60 70 280 260" xmlns="http://www.w3.org/2000/svg">'
         '<polygon points="70,80 130,80 230,270 170,270" fill="#AEB4BD"/><polygon points="330,80 270,80 170,270 230,270" fill="#A97C42"/>'
         '<polygon points="200,213 230,270 170,270" fill="#F6DFAE"/><rect x="70" y="80" width="60" height="240" fill="#F2EFEA"/>'
         '<rect x="270" y="80" width="60" height="240" fill="#D6B27C"/></svg>')


def passos(lista, cls=""):
    return f'<ol class="clk {cls}">' + "".join(f"<li><b>{n}</b><span>{t}</span></li>" for n, t in lista) + "</ol>"


def smartscreen(mais):
    corpo = ('<p>O Microsoft Defender SmartScreen impediu a inicialização de um aplicativo não reconhecido. '
             'A execução desse aplicativo pode colocar o computador em risco.</p>')
    if not mais:
        corpo += '<p><span class="ss-link">Mais informações<i class="mk mk-in"><b>1</b></i></span></p>'
        bot = '<span class="ss-btn">Não executar</span>'
    else:
        corpo += (f'<p class="ss-kv">Aplicativo:&nbsp;&nbsp;MergeDesk_Instalador.exe<br>'
                  f'<span class="ss-ed">Editor:&nbsp;&nbsp;{EDITOR}<i class="mk mk-in"><b>2</b></i></span></p>')
        bot = '<span class="ss-btn ss-run">Executar assim mesmo<i class="mk mk-in"><b>3</b></i></span><span class="ss-btn">Não executar</span>'
    return (f'<div class="ss"><div class="ss-x">✕</div><h4>O Windows protegeu o computador</h4>{corpo}'
            f'<div class="ss-bot">{bot}</div></div>')


periodo = ""
if COM_PERIODO:
    periodo = ('<div class="periodo' + (' quatro' if FUNDO else '') + '">' + (f'<div><span>Fundo</span><b>{FUNDO}</b></div>' if FUNDO else '') +
               '<div><span>Período de avaliação</span><b>10/12/2026 a 10/01/2027</b></div>'
               '<div><span>Chaves de acesso</span><b>3 chaves · uma por computador</b></div>'
               '<div><span>Suporte</span><b>' + EMAIL + '</b></div></div>')

W1, H1 = 815, 622
win01 = fig("win_01_boasvindas.png", [px(1, 583, 571, 100, 31, W1, H1)], "Tela 1 · Boas-vindas", "49%")
win02 = fig("win_02_tarefas.png", [px(2, 59, 226, 268, 22, W1, H1), px(3, 583, 571, 100, 31, W1, H1)],
            "Tela 2 · Atalho na Área de Trabalho", "49%")
win09 = fig("win_09_concluido.png", [px(4, 288, 186, 202, 22, W1, H1), px(5, 696, 571, 100, 31, W1, H1)],
            "Tela 3 · Instalação concluída", "49%")
win06 = fig("win_06c.png", [px(1, 318, 68, 205, 22, 536, 326), px(2, 50, 163, 435, 19, 536, 326),
                            px(3, 343, 280, 146, 32, 536, 326)], "Propriedades do arquivo · aba Assinaturas Digitais (trecho)", "49%")
win07 = fig("win_07c.png", [px(4, 82, 104, 200, 18, 470, 346), px(5, 154, 187, 275, 24, 470, 346),
                            px(6, 301, 297, 128, 32, 470, 346)], "Detalhes de Assinatura Digital (trecho)", "49%")
win08 = fig("win_08c.png", [px(7, 66, 313, 370, 40, 470, 458), px(8, 66, 365, 300, 24, 470, 458),
                            px(9, 66, 417, 370, 28, 470, 458)], "Certificado de assinatura de código (trecho)", "49%")

HTML = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>MergeDesk · Guia de instalação</title>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600&family=Manrope:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
@page {{ size: A4; margin: 15mm 15mm 17mm 15mm; }}
@page :first {{ margin: 0; }}
* {{ box-sizing: border-box; }}
:root {{ --ink:#1C2733; --sub:#4F5D6A; --mut:#7B8794; --line:#DCE1E6; --gold:#A97C42; --navy:#0E1119; --mk:#D9381E; --soft:#F4F2EC; --ok:#2E6B57; }}
html {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
body {{ margin:0; font-family:'Manrope',Segoe UI,sans-serif; color:var(--ink); font-size:10.2pt; line-height:1.5; }}
h1,h2,h3 {{ font-family:'Fraunces',Georgia,serif; font-weight:600; color:var(--ink); margin:0; }}
.pg {{ page-break-before: always; }}
.capa {{ height:297mm; width:210mm; display:flex; flex-direction:column; background:var(--navy); color:#fff; position:relative; overflow:hidden; }}
.capa .top {{ padding:26mm 22mm 0; display:flex; align-items:center; gap:14px; }}
.capa .top svg {{ width:46px; height:44px; }}
.capa .top .nm {{ font-family:'Fraunces',serif; font-size:21pt; letter-spacing:.2px; }}
.capa .mid {{ padding:44mm 22mm 0; }}
.capa .kick {{ color:#D6B27C; font-size:9pt; letter-spacing:2.4px; text-transform:uppercase; font-weight:600; }}
.capa h1 {{ color:#fff; font-size:31pt; line-height:1.12; margin:10px 0 14px; font-weight:500; }}
.capa .lead {{ color:#C5CBD3; font-size:12pt; max-width:140mm; }}
.capa .para {{ margin-top:30px; }} .capa .para span {{ display:block; color:#8E97A3; font-size:8pt; letter-spacing:1.6px; text-transform:uppercase; margin-bottom:6px; }}
.capa .para b {{ font-family:'Fraunces',serif; font-weight:500; font-size:19pt; color:#fff; }}
.capa .rule {{ width:52px; height:2px; background:var(--gold); margin:22px 0 0; }}
.periodo {{ margin:26mm 22mm 0; display:grid; grid-template-columns:1fr 1fr 1fr; border:1px solid #2A3140; border-radius:10px; }}
.periodo div {{ padding:14px 16px; border-left:1px solid #2A3140; }}
.periodo div:first-child {{ border-left:0; }}
.periodo.quatro {{ grid-template-columns:1fr 1fr; max-width:130mm; }} .periodo.quatro div:nth-child(odd) {{ border-left:0; }} .periodo.quatro div:nth-child(n+3) {{ border-top:1px solid #2A3140; }}
.periodo span {{ display:block; color:#8E97A3; font-size:8pt; letter-spacing:1.4px; text-transform:uppercase; margin-bottom:4px; }}
.periodo b {{ font-weight:600; font-size:10.5pt; color:#fff; }}
.capa .foot {{ margin-top:auto; padding:0 22mm 18mm; color:#8E97A3; font-size:8.6pt; display:flex; justify-content:space-between; }}
.capa .bigmark {{ position:absolute; right:-30mm; bottom:22mm; width:120mm; opacity:.07; }}
.sec {{ display:flex; align-items:baseline; gap:12px; border-bottom:1.5px solid var(--ink); padding-bottom:7px; margin-bottom:12px; }}
.sec .n {{ font-family:'IBM Plex Mono',monospace; color:var(--gold); font-size:9pt; letter-spacing:1px; font-weight:500; white-space:nowrap; }}
.sec h2 {{ font-size:18pt; }}
p {{ margin:0 0 8px; }}
.lead2 {{ color:var(--sub); font-size:10.5pt; margin-bottom:12px; }}
.row {{ display:flex; gap:2%; align-items:flex-start; justify-content:space-between; }}
figure {{ margin:0 0 12px; break-inside:avoid; }}
.shot {{ position:relative; border:1px solid var(--line); border-radius:6px; line-height:0; }}
.shot img {{ width:100%; border-radius:5px; }}
figcaption {{ font-size:8.4pt; color:var(--mut); margin-top:5px; line-height:1.35; }}
.mk {{ position:absolute; border:2.4px solid var(--mk); border-radius:6px; margin:-4px; padding:4px; box-sizing:content-box; }}
.mk > b, .clk li > b {{ display:inline-flex; align-items:center; justify-content:center; width:19px; height:19px; border-radius:50%;
  background:var(--mk); color:#fff; font:700 9pt/1 'Manrope',sans-serif; }}
.mk > b {{ position:absolute; left:-12px; top:-12px; }}
.mk-in {{ position:absolute; inset:-5px -6px; margin:0; padding:0; font-style:normal; }}
.clk {{ list-style:none; padding:0; margin:4px 0 10px; }}
.clk li {{ display:flex; gap:10px; align-items:flex-start; margin:0 0 6px; }}
.clk li > b {{ flex:none; margin-top:1px; }}
.clk li span b {{ font-weight:700; }}
.clk.two {{ columns:2; column-gap:18px; }} .clk.two li {{ break-inside:avoid; }}
.box {{ border:1px solid var(--line); border-left:3px solid var(--gold); background:var(--soft); border-radius:6px; padding:11px 14px; margin:0 0 12px; break-inside:avoid; }}
.box h3 {{ font-family:'Manrope',sans-serif; font-size:10.4pt; font-weight:700; margin-bottom:5px; }}
.box ul {{ margin:4px 0 0; padding-left:17px; }} .box li {{ margin:0 0 3px; }}
.box.ti {{ border-left-color:var(--ink); background:#fff; }}
code, .mono {{ font-family:'IBM Plex Mono',monospace; font-size:8.8pt; background:#EEF1F4; padding:1px 5px; border-radius:4px; }}
pre {{ font-family:'IBM Plex Mono',monospace; font-size:8.4pt; background:#1C2733; color:#E8ECF0; padding:9px 12px; border-radius:6px; margin:6px 0 4px; white-space:pre-wrap; }}
.steps {{ display:grid; grid-template-columns:repeat(4,1fr); gap:8px; margin:8px 0 14px; }}
.steps div {{ border:1px solid var(--line); border-radius:8px; padding:10px 11px; }}
.steps i {{ font-style:normal; font-family:'IBM Plex Mono',monospace; color:var(--gold); font-size:8.4pt; }}
.steps b {{ display:block; font-size:9.8pt; margin:2px 0 2px; }}
.steps span {{ color:var(--sub); font-size:8.6pt; line-height:1.35; display:block; }}
.kv {{ display:grid; grid-template-columns:42mm 1fr; border-top:1px solid var(--line); margin-bottom:12px; }}
.kv div {{ padding:7px 0; border-bottom:1px solid var(--line); }}
.kv div:nth-child(odd) {{ color:var(--mut); font-size:9pt; }}
.ss {{ background:#1D5EA8; color:#fff; font-family:'Segoe UI',sans-serif; padding:22px 26px 18px; border-radius:4px; position:relative; line-height:1.45; min-height:62mm; display:flex; flex-direction:column; }}
.ss h4 {{ font-weight:300; font-size:19pt; margin:6px 0 14px; font-family:'Segoe UI Light','Segoe UI',sans-serif; }}
.ss p {{ font-size:9.6pt; margin:0 0 10px; }}
.ss-x {{ position:absolute; right:12px; top:8px; font-size:10pt; opacity:.85; }}
.ss-link {{ text-decoration:underline; position:relative; }}
.ss-kv {{ font-size:9.4pt !important; }}
.ss-ed {{ position:relative; display:inline-block; }}
.ss-bot {{ margin-top:auto; display:flex; justify-content:flex-end; gap:8px; padding-top:10px; }}
.ss-btn {{ border:1.5px solid #fff; padding:5px 16px; font-size:9.2pt; position:relative; background:transparent; }}
.ss-run {{ background:#fff; color:#1D5EA8; font-weight:600; }}
.dl {{ border:1px solid var(--line); border-radius:8px; padding:12px 14px; display:flex; gap:12px; align-items:center; font-size:9.6pt; }}
.dl .ic {{ width:34px; height:40px; border:1.5px solid #9AA5B1; border-radius:4px; position:relative; flex:none; }}
.dl .ic:after {{ content:'EXE'; position:absolute; bottom:4px; left:0; right:0; text-align:center; font:700 6.5pt 'Manrope'; color:#5A6672; }}
.dl small {{ color:var(--mut); display:block; }}
.faq h3 {{ font-family:'Manrope',sans-serif; font-size:10.4pt; font-weight:700; margin:10px 0 3px; }}
.note {{ font-size:8.6pt; color:var(--mut); }}
.tag {{ display:inline-block; font-size:7.8pt; letter-spacing:1.2px; text-transform:uppercase; color:var(--gold); font-weight:700; margin-bottom:4px; }}
</style></head><body>

<section class="capa">
  <div class="top">{DOBRA}<div class="nm">MergeDesk</div></div>
  <div class="mid">
    <div class="kick">Guia de instalação</div>
    <h1>Como baixar, instalar e<br>{"ativar" if not COMPLETO else "configurar"} o MergeDesk</h1>
    <div class="lead">Passo a passo com as telas de onde clicar, do download {"à ativação da licença" if not COMPLETO else "à primeira análise"}. Leva cerca de 5 minutos por computador.</div>
    <div class="rule"></div>
  </div>
  {periodo}
  <div class="foot"><span>MergeDesk · mergedesk.com.br</span><span>Dezembro de 2026</span></div>
  <div class="bigmark">{DOBRA}</div>
</section>

<section class="pg">
  <div class="sec"><span class="n">ANTES DE COMEÇAR</span><h2>O que você precisa e o que recebeu</h2></div>
  <div class="row">
    <div style="width:49%">
      <div class="box"><h3>Requisitos</h3><ul>
        <li>Windows 10 ou 11, 64 bits.</li>
        <li>Internet durante a instalação e o uso.</li>
        <li>Cerca de 1 GB livre em disco.</li>
        <li><b>Não precisa de senha de administrador</b>: o MergeDesk instala só no usuário do Windows de quem instala.</li></ul></div>
    </div>
    <div style="width:49%">
      <div class="box"><h3>O que veio no e-mail</h3><ul>
        <li>O link do instalador oficial.</li>
        <li>Chaves de acesso no formato <span class="mono">SFA-XXXX-XXXX-XXXX-XXXX</span>. <b>Cada chave ativa um computador</b>: use uma chave diferente em cada máquina.</li>
        <li>Este guia.</li></ul></div>
    </div>
  </div>
  <h3 style="font-size:12.5pt;margin:4px 0 2px">Os passos</h3>
  <div class="steps">
    <div><i>PASSO 1</i><b>Baixar</b><span>O instalador oficial, de 3 MB.</span></div>
    <div><i>PASSO 2</i><b>Abrir</b><span>Se o Windows mostrar um aviso, saiba por quê.</span></div>
    <div><i>PASSO 3</i><b>Instalar</b><span>Três telas e cerca de um minuto.</span></div>
    <div><i>PASSO 4</i><b>Ativar a chave</b><span>Cole a sua chave e confira a licença.</span></div>
    <div><i>PASSO 5</i><b>Boas-vindas</b><span>Escolha buy-side ou sell-side e veja o tour.</span></div>
    <div><i>PASSO 6</i><b>Ajustes iniciais</b><span>Seu nome, a equipe e a tese do fundo.</span></div>
    <div><i>PASSO 7</i><b>Primeira análise</b><span>Envie o material e receba o relatório.</span></div>
    <div><i>EXTRA</i><b>Conferir o arquivo</b><span>Assinatura digital do instalador.</span></div>
  </div>
  <div class="box ti"><h3>Como ler as imagens</h3>
    <p style="margin:0">Os quadros vermelhos numerados mostram onde clicar, na ordem. As telas do MergeDesk neste guia usam dados fictícios (cliente “Fundo Exemplo”, chaves de exemplo). No seu computador aparecem o nome do seu fundo e as suas chaves.</p></div>
</section>

<section class="pg">
  <div class="sec"><span class="n">PASSO 1</span><h2>Baixar o instalador</h2></div>
  <p class="lead2">Abra o link abaixo no navegador. O download começa sozinho.</p>
  <div class="box" style="border-left-color:var(--mk)"><span class="tag">Link oficial</span><div style="font:600 12.5pt 'IBM Plex Mono',monospace">{LINK}</div>
    <div class="note" style="margin-top:3px">Baixa o arquivo <b>MergeDesk_Instalador.exe</b> (cerca de 3 MB). Ele busca a versão mais recente no servidor do MergeDesk durante a instalação.</div></div>
  <div class="row" style="margin-top:6px">
    <div style="width:49%">
      <div class="dl"><div class="ic"></div><div><b>MergeDesk_Instalador.exe</b><small>2,9 MB · Concluído</small><span style="text-decoration:underline">Abrir arquivo</span></div></div>
      <p class="note" style="margin-top:6px">Ilustração. Quando o download terminar, clique em <b>Abrir arquivo</b> no navegador, ou abra a pasta <b>Downloads</b> e dê dois cliques em <b>MergeDesk_Instalador.exe</b>.</p>
    </div>
    <div style="width:49%">
      <div class="box"><h3>Se o navegador perguntar se quer manter o arquivo</h3>
        <p style="margin:0">Alguns navegadores avisam que arquivos <b>.exe</b> “não são baixados com frequência”. Escolha <b>Manter</b> (no Edge, fica no menu <b>⋯</b> ao lado do arquivo). O motivo é o mesmo do aviso do Windows, explicado no próximo passo.</p></div>
    </div>
  </div>
  <div class="box ti" style="margin-top:4px"><h3>Por que o instalador não vai anexado ao e-mail</h3>
    <p style="margin:0">Gmail, Outlook e a maioria dos filtros corporativos bloqueiam anexos <b>.exe</b>. Baixar pelo link garante o arquivo oficial e sempre a versão mais recente.</p></div>
</section>

<section class="pg">
  <div class="sec"><span class="n">PASSO 2</span><h2>Abrir o instalador: o aviso do Windows</h2></div>
  <p class="lead2">Em alguns computadores, ao abrir o instalador, o Windows mostra uma tela azul dizendo que protegeu o computador. Em outros, o instalador abre direto. Os dois casos são normais.</p>
  <div class="box"><h3>Por que esse aviso aparece</h3><ul>
    <li>O <b>Microsoft Defender SmartScreen</b> mede a reputação de cada programa pelo número de pessoas que já o baixaram no mundo. Programas de empresas novas, com menos downloads, recebem o aviso até acumular reputação.</li>
    <li>O aviso <b>não</b> quer dizer que um vírus foi encontrado. Quando o antivírus encontra uma ameaça, a mensagem é outra e o arquivo é bloqueado ou apagado.</li>
    <li>O instalador do MergeDesk é <b>assinado digitalmente</b>. Por isso o Windows mostra quem é o editor. Toda versão também passa pelo Microsoft Defender antes de ser publicada.</li></ul></div>
  <div class="row">
    <figure style="width:49%">{smartscreen(False)}<figcaption>Ilustração · 1ª tela: clique em <b>Mais informações</b>.</figcaption></figure>
    <figure style="width:49%">{smartscreen(True)}<figcaption>Ilustração · 2ª tela: confira o editor e clique em <b>Executar assim mesmo</b>.</figcaption></figure>
  </div>
  {passos([(1, "Clique em <b>Mais informações</b>."),
           (2, f"Confira o <b>Editor</b>: deve aparecer <b>{EDITOR}</b>. É o nome empresarial registrado na Receita Federal (CNPJ 67.715.244/0001-21) da empresa responsável pelo MergeDesk."),
           (3, "Clique em <b>Executar assim mesmo</b>.")])}
  <p class="note">Se aparecer <b>Editor: Desconhecido</b> ou outro nome, não execute o arquivo e escreva para {EMAIL}. As cores e os textos da tela podem variar um pouco conforme a versão do Windows.</p>
</section>

<section class="pg">
  <div class="sec"><span class="n">PASSO 3</span><h2>Instalar</h2></div>
  <p class="lead2">O instalador baixa a versão mais recente (cerca de 100 MB), confere a integridade do arquivo e instala. Não pede senha de administrador.</p>
  <div class="row">{win01}{win02}</div>
  <div class="row">{win09}
    <div style="width:49%">
      {passos([(1, "Clique em <b>Avançar</b>."),
               (2, "Deixe marcado <b>Criar um atalho na Área de Trabalho</b>."),
               (3, "Clique em <b>Avançar</b>. O download e a instalação levam cerca de um minuto; aguarde a barra de progresso."),
               (4, "Deixe marcado <b>Abrir o MergeDesk agora</b>."),
               (5, "Clique em <b>Concluir</b>. O MergeDesk abre sozinho.")])}
      <p class="note">Depois, para abrir o MergeDesk, use o atalho <b>MergeDesk</b> na Área de Trabalho ou no menu Iniciar.</p>
    </div>
  </div>
</section>

<section class="pg">
  <div class="sec"><span class="n">PASSO 4</span><h2>Ativar a sua chave de acesso</h2></div>
  <p class="lead2">Na primeira abertura, o MergeDesk mostra a tela de ativação. Como você já recebeu as chaves, <b>não preencha o teste grátis</b>: use a sua chave.</p>
  <div class="row">
    {fig("app_01_bloqueio.png", app_marks("app_01_bloqueio"), "1ª abertura · tela de ativação", "45%")}
    <div style="width:53%">
      {fig("app_02_chave.png", app_marks("app_02_chave"), "Campo da chave (chave de exemplo)")}
      {passos([(1, "Clique em <b>Já tenho uma chave de assinatura</b>."),
               (2, "Cole uma das chaves recebidas por e-mail (<span class='mono'>SFA-…</span>)."),
               (3, "Clique em <b>Ativar licença</b>. O app libera na hora.")])}
    </div>
  </div>
  <div class="box"><h3>Uma chave por computador</h3>
    <p style="margin:0">Cada chave fica presa ao primeiro computador em que for ativada. Para usar em três computadores, ative uma chave diferente em cada um. Trocou de computador? Peça a transferência pelo e-mail {EMAIL}.</p></div>
</section>

<section class="pg">
  <div class="sec"><span class="n">CONFERÊNCIA</span><h2>Como ver que a licença está ativa</h2></div>
  <p class="lead2">A qualquer momento, abra a aba <b>Config</b> (no alto, à direita). O primeiro quadro, <b>Licença</b>, mostra a situação da assinatura deste computador.</p>
  {fig("app_05_licenca.png", app_marks("app_05_licenca"), "Config → Licença (exemplo com dados fictícios)")}
  <div class="kv">
    <div><b style="color:var(--mk)">1</b> · Situação</div><div><b>Ativa</b> quando a licença está válida e conferida com o servidor do MergeDesk.</div>
    <div><b style="color:var(--mk)">2</b> · Cliente</div><div>O nome do seu fundo e o plano contratado.</div>
    <div><b style="color:var(--mk)">3</b> · Pago até</div><div>Até quando o acesso está liberado{" (no período de avaliação, 10/01/2027)" if COM_PERIODO else ""}.</div>
    <div><b style="color:var(--mk)">4</b> · Chaves da sua equipe</div><div>Todas as chaves do fundo: qual está <b>neste computador</b>, quais estão <b>em uso</b> e quais estão <b>livres</b>. O botão <b>Copiar</b> ajuda a repassar uma chave livre a um colega.</div>
  </div>
  <p class="note">O botão <b>Verificar agora</b> confere a licença com o servidor na hora. A licença também é conferida sozinha enquanto o app está aberto.</p>
  <div class="row" style="margin-top:8px">
    {fig("app_06_cota.png", [], "Config → Análises mensais incluídas no seu plano (exemplo)", "58%")}
    <div style="width:40%"><p style="margin-top:2px">Logo abaixo da licença, este quadro mostra quantas análises do plano já foram usadas no mês e quantas restam. O mesmo número aparece no alto de todas as telas, em <b>Análises · 0 de 115</b>.</p></div>
  </div>
</section>

<section class="pg">
  <div class="sec"><span class="n">PASSO 5</span><h2>Boas-vindas e tour</h2></div>
  <p class="lead2">Logo depois da ativação, o MergeDesk pergunta como você vai usar e oferece um tour rápido pelas abas.</p>
  {fig("app_03_boasvindas.png", app_marks("app_03_boasvindas"), "Tela de boas-vindas")}
  {passos([(1, "Escolha <b>Buy-side</b> (comprar e investir). Fundos que também assessoram vendas podem escolher <b>Os dois</b>. Dá para mudar depois em Config."),
           (2, "Clique em <b>Começar</b> para ver o tour. Use <b>Próximo</b> em cada balão; no fim, clique em <b>Começar a usar</b>.")])}
  {fig("app_04_tour_c.png", [], "Tour: um balão explica cada aba. Dá para repetir o tour em Config → Assistente de configuração.")}
</section>

<section class="pg">
  <div class="sec"><span class="n">PASSO 6</span><h2>Ajustes iniciais na aba Config</h2></div>
  <p class="lead2">Dois ajustes rápidos deixam o histórico organizado por pessoa e as análises seguindo os critérios do fundo.</p>
  {fig("app_07_equipe.png", app_marks("app_07_equipe"), "Config → Equipe (histórico compartilhado)", "90%")}
  {passos([(1, "Escreva o <b>seu nome</b>. Ele aparece como autor das suas análises no histórico da equipe."),
           (2, "Equipe: o primeiro computador ativado cria a equipe do fundo. Quando um colega ativa outra chave, o computador dele aparece aqui como <b>aguardando aprovação</b>, com um código. Confira o código com ele e clique em <b>Aprovar</b>. A partir daí, as análises de todos aparecem no Histórico de cada um.")])}
  {fig("app_08_tese.png", app_marks("app_08_tese", [3]), "Config → Tese do fundo", "90%")}
  {passos([(3, "Em <b>Tese do fundo</b>, escolha o perfil mais próximo (Search fund, Private equity, Growth / family office) e ajuste os limites: múltiplo de EV/EBITDA, teto de valor, margem mínima e os demais. Toda análise segue esses critérios. Na mesma aba ficam o <b>Modelo dos relatórios</b> (logo, cores e nome do fundo no PDF) e <b>Privacidade e dados</b>.")])}
</section>

<section class="pg">
  <div class="sec"><span class="n">PASSO 7</span><h2>Primeira análise</h2></div>
  <p class="lead2">Na aba <b>Análise</b>, envie o material de uma empresa e receba o Scorecard e o relatório em PDF em poucos minutos.</p>
  {fig("app_09_analise.png", app_marks("app_09_analise"), "Aba Análise")}
  {passos([(1, "Dê um <b>codinome</b> ao projeto (ex.: Projeto Nexus). Ele organiza o histórico e dá nome ao arquivo."),
           (2, "Arraste o teaser, o CIM, a DRE, o balanço ou o modelo financeiro (PDF, Excel, PowerPoint, imagens ou texto)."),
           (3, "Clique em <b>Analisar empresa</b>. Cada análise usa 1 das análises mensais do plano. O resultado fica salvo na aba <b>Histórico</b>.")])}
  <p class="note">O Scorecard sugere as notas e mostra a fonte de cada uma; a decisão de seguir ou não com a empresa é sempre de uma pessoa da equipe.</p>
</section>

<section class="pg">
  <div class="sec"><span class="n">EXTRA</span><h2>Como conferir que o instalador é original</h2></div>
  <p class="lead2">Qualquer pessoa, ou a equipe de TI, pode conferir a assinatura digital do arquivo antes de abri-lo. Clique com o botão direito em <b>MergeDesk_Instalador.exe</b> → <b>Propriedades</b>.</p>
  <div class="row">{win06}{win07}</div>
  <div class="row">{win08}
    <div style="width:49%">
      {passos([(1, "Abra a aba <b>Assinaturas Digitais</b>."),
           (2, f"Na lista, o signatário é <b>{EDITOR}</b>. Selecione a linha."),
           (3, "Clique em <b>Detalhes</b>."),
           (4, "O Windows confirma: <b>Esta assinatura digital é válida</b>. Se o arquivo tivesse sido alterado depois de assinado, a mensagem seria outra."),
           (5, "Nome do signatário."),
           (6, "<b>Exibir Certificado</b> mostra o certificado."),
           (7, "Emitido para: o mesmo nome empresarial."),
           (8, "Emitido por: <b>Certum Code Signing 2021 CA</b>, autoridade certificadora reconhecida pelo Windows."),
           (9, "Validade do certificado.")])}
    </div>
  </div>
  <div class="box ti"><h3>Para a equipe de TI</h3>
    <p style="margin:0 0 4px">No PowerShell, na pasta do arquivo:</p>
    <pre>Get-AuthenticodeSignature .\\MergeDesk_Instalador.exe | Format-List Status, SignerCertificate</pre>
    <p style="margin:0">Deve retornar <b>Status: Valid</b> e o signatário <b>CN={EDITOR}</b>. O instalador baixa o pacote completo do servidor do MergeDesk e só instala se o SHA-256 conferir. Em ambientes com lista de aplicativos permitidos, é possível liberar pelo certificado do editor.</p></div>
</section>

<section class="pg faq">
  <div class="sec"><span class="n">DÚVIDAS</span><h2>Perguntas frequentes</h2></div>
  <h3>Posso usar a mesma chave em dois computadores?</h3>
  <p>Não. Cada chave funciona em um único computador. Use uma chave por máquina; em Config → Licença você vê quais estão livres.</p>
  <h3>Troquei ou formatei o computador. E agora?</h3>
  <p>Peça a transferência da chave pelo e-mail {EMAIL}, ou pelo link <b>Peça a transferência por e-mail</b> em Config → Licença.</p>
  <h3>Como recebo as atualizações?</h3>
  <p>O MergeDesk avisa quando há versão nova e se atualiza sozinho. O quadro <b>Atualizações</b>, em Config, mostra a versão instalada.</p>
  <h3>Onde ficam os arquivos e relatórios?</h3>
  <p>No próprio computador. Em Config → Privacidade e dados há a política de privacidade e o botão para abrir a pasta dos seus dados. Na equipe, os relatórios compartilhados são criptografados antes de sair do computador.</p>
  {"<h3>O que acontece depois de 10/01/2027?</h3><p>Sem renovação, o app deixa de rodar novas análises, mas o histórico e os relatórios gerados continuam disponíveis para consulta. Para continuar, fale com a gente.</p>" if COM_PERIODO else ""}
  <h3>Apareceu uma mensagem que não está neste guia</h3>
  <p>Tire um print da tela e mande para {EMAIL}.</p>
  <div class="box" style="margin-top:16px"><span class="tag">Suporte</span>
    <div style="font-size:12pt;font-weight:600">{EMAIL}</div>
    <div class="note">Respondemos em dias úteis. Para ajuda com a instalação, informe a versão do Windows e mande um print da tela.</div></div>
</section>
</body></html>"""

if not COMPLETO:                           # mantém capa (0) e passos 1 a 4 (2, 3, 4, 5)
    partes = HTML.split("<section")
    corpo = [partes[0]] + ["<section" + partes[i + 1] for i in (0, 2, 3, 4, 5)]
    fim = partes[-1][partes[-1].index("</section>") + len("</section>"):]
    corpo[-1] = corpo[-1].split("</section>")[0] + "</section>"
    HTML = "".join(corpo) + fim
html_path = AQUI / "guia.html"
html_path.write_text(HTML, encoding="utf-8")
FOOT = ('<div style="width:100%;font:7.5pt Manrope,Segoe UI,sans-serif;color:#7B8794;padding:0 15mm;display:flex;justify-content:space-between">'
        '<span>MergeDesk · Guia de instalação</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
with sync_playwright() as p:
    br = p.chromium.launch(channel="msedge", headless=True)
    pg = br.new_page()
    pg.goto(html_path.as_uri(), wait_until="networkidle")
    pg.evaluate("document.fonts.ready")
    pg.wait_for_timeout(800)
    pg.pdf(path=str(SAIDA), format="A4", print_background=True, prefer_css_page_size=True,
           display_header_footer=False)
    br.close()
print("ok", SAIDA)
