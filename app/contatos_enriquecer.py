"""Enriquecer contato (botão na ficha da empresa, na lista de trabalho da Prospecção): procura o e-mail do dono em
cascata e para no primeiro e-mail verificado de cada sócio.

1. Grátis (o mesmo da busca automática, refeito na hora): sócios da Receita (base do app; sem eles, o QSA pela
   BrasilAPI), site da empresa, padrão de e-mail do domínio e a planilha que o usuário importou.
2. IA, só se ele escolher (1 análise do plano): procura o e-mail PROFISSIONAL do sócio publicado em outras páginas.
   O app abre a página citada e só aceita se o e-mail estiver escrito nela (a IA não inventa contato).

Sem serviços de terceiros com a chave do cliente (Hunter, Apollo): saíram em 05/12/2026, pedir que o cliente cole
chaves de outros serviços não é a experiência que o produto quer. Nunca sondagem SMTP (RCPT TO) deste computador.
Nunca: LinkedIn raspado, bases compradas sem origem ou vazadas, e-mail pessoal (Gmail…), endereço residencial.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import uuid

from . import config
from . import contatos_web as C


def _so_do_dominio(email: str, dom: str) -> str:
    e = str(email or "").strip().lower()
    return e if (C.email_valido(e) and C._norm_dom(e.split("@", 1)[1]) == C._norm_dom(dom)) else ""


# ------------------------------------------------------------------ IA (opcional): e-mail publicado em outras páginas
def _prompt_ia(e: dict, dom: str, nomes: list[str], date: str) -> str:
    exemplo = json.dumps({"achados": [{"nome": "nome do sócio, como na lista", "email": f"fulano@{dom}",
                                       "url": "https://… (a página exata onde o e-mail aparece escrito)",
                                       "trecho": "até 120 caracteres da página em volta do e-mail"}]}, ensure_ascii=False, indent=2)
    dados = "\n".join(f"- {k}: {v}" for k, v in (
        ("Razão social", e.get("razao_social")), ("Nome fantasia", e.get("nome_fantasia")), ("CNPJ", e.get("cnpj")),
        ("Cidade/UF", " / ".join(x for x in (e.get("cidade"), e.get("uf")) if x)), ("Atividade", e.get("setor")),
        ("Site", e.get("site"))) if v)
    socios = "\n".join(f"- {n}" for n in nomes)
    return f"""Você ajuda um fundo de investimento a fazer um primeiro contato COMERCIAL (B2B) com os donos de uma empresa
brasileira. Data: {date}.

EMPRESA:
{dados}
Domínio de e-mail da empresa: @{dom}

SÓCIOS (Receita Federal):
{socios}

TAREFA: no máximo 4 buscas na web. Procure páginas públicas que mostrem ESCRITO o e-mail profissional de cada sócio no
domínio @{dom}: site da empresa, associações e sindicatos do setor, eventos e palestras, editais e licitações, imprensa,
catálogos de fornecedores. Exemplos de busca: "Nome do Sócio" "@{dom}"  ·  "Nome do Sócio" "{e.get('nome_fantasia') or e.get('razao_social') or ''}" e-mail.

REGRAS (CRÍTICAS):
- Só e-mails que terminam em @{dom}. Nunca e-mail pessoal (Gmail, Hotmail, Outlook…), nunca telefone, nunca endereço.
- Não abra nem cite o LinkedIn.
- Só registre o que estiver escrito na página, com a URL exata dela. Não monte e-mail pelo padrão, não deduza.
- E-mail de setor (contato@, comercial@, vendas@) não é do sócio: não registre.
- Não achou: "achados" vazio. Isso é normal e esperado em empresa pequena.

FORMATO E EXECUÇÃO:
- Use Write UMA vez para salvar 'contato.json' com APENAS um JSON válido neste formato:
{exemplo}
- Depois de escrever 'contato.json', ENCERRE. Não responda em texto solto."""


def parse_ia(file_text: str | None, last_result: str, dom: str, nomes: list[str]) -> list[dict]:
    """Achados da IA que passam nas regras (domínio da empresa, e-mail de pessoa, sócio da lista). Função pura."""
    from . import claude_cli
    data = None
    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    out = []
    for a in ((data or {}).get("achados") if isinstance(data, dict) else []) or []:
        if not isinstance(a, dict):
            continue
        email = _so_do_dominio(a.get("email"), dom)
        url = str(a.get("url") or "").strip()
        nome = next((n for n in nomes if C._mesma_pessoa(n, str(a.get("nome") or ""))), "")
        if not email or not nome or C._local(email) in C._PAPEL or not url.startswith(("http://", "https://")):
            continue
        if "linkedin.com" in url.lower():
            continue
        out.append({"nome": nome, "email": email, "url": url[:500]})
    return out[:6]


def conferir_na_pagina(achado: dict) -> dict | None:
    """Abre a página citada pela IA e só aceita se o e-mail estiver escrito nela."""
    try:
        got = C.buscar(achado["url"])
    except Exception:
        return None
    if not got:
        return None
    html, final = got
    low = html.lower()
    if achado["email"] not in low and achado["email"] not in C._texto(html).lower():
        return None
    return {"nome": achado["nome"], "email": achado["email"], "status": "FOUND_WEB", "verif": "verificado",
            "fonte": final, "criterio": "publicado em outra página (achado pela IA e conferido pelo app)", "em": C._hoje()}


def _rodar_ia(e: dict, dom: str, nomes: list[str], prog) -> tuple[list[dict], int, int]:
    from . import ai
    wd = config.UPLOADS_DIR / ("ctt_" + uuid.uuid4().hex[:10])
    wd.mkdir(parents=True, exist_ok=True)
    prog.stage("A IA está procurando o e-mail do sócio em outras páginas…", 55, 85)
    file_text, last_result, buscas = ai.engine_run(str(wd), _prompt_ia(e, dom, nomes, _dt.date.today().strftime("%d/%m/%Y")),
                                                   "contato.json", prog, timeout=600, write_label="Conferindo as páginas…",
                                                   effort="low")
    achados = parse_ia(file_text, last_result, dom, nomes)
    prog.stage("Conferindo cada página citada…", 88, 95)
    ok = [c for c in (conferir_na_pagina(a) for a in achados) if c]
    return ok, len(achados) - len(ok), int(buscas or 0)


# ------------------------------------------------------------------ cascata de uma empresa
def _socios_da_empresa(e: dict) -> tuple[list[str], str]:
    nomes = C.nomes_socios(e.get("socios") or "", e.get("socio_pj"))
    if nomes:
        return nomes, "Receita Federal, base do app"
    try:                                             # sem sócios na base: QSA pela BrasilAPI (com cache e ReceitaWS de reserva)
        from . import pubdata
        d = pubdata.cnpj(e.get("cnpj") or "")
        qsa = "; ".join(str(s.get("nome") or "") for s in (d or {}).get("socios") or [])
        nomes = C.nomes_socios(qsa)
        if nomes:
            return nomes, (d or {}).get("fonte") or "Receita Federal · BrasilAPI"
    except Exception:
        pass
    return [], ""


def enriquecer(e: dict, prog, usar_ia: bool = False, abrir_ia=None) -> dict:
    """Roda a cascata para UMA empresa. `abrir_ia`: contexto que abre a sessão de IA (conta a análise) só se ela for usada.
    Devolve {"socios": [...], "passos": [...], "ia": bool, "dominio": str}."""
    cnpj = re.sub(r"\D", "", str(e.get("cnpj") or ""))
    passos: list[str] = []
    prog.stage("Lendo os sócios…", 5, 10)
    nomes, origem = _socios_da_empresa(e)
    if not nomes:
        return {"socios": [], "passos": ["Não há sócio pessoa física na Receita para procurar."], "ia": False}
    passos.append(f"Sócios: {', '.join(nomes)} ({origem}).")
    prog.stage("Visitando o site da empresa…", 12, 30)
    mx = C._ler("dominios.json")
    reg = C.coletar_empresa(e, mx, nomes)
    dom = reg.get("dominio") or ""
    if not dom:
        site = C._site_de(e)
        msg = (f"Não consegui abrir o site {site} (fora do ar ou endereço errado). Confira o site na ficha e tente de novo."
               if site else "A empresa não tem site nem e-mail próprio: não há domínio para procurar.")
        return {"socios": [], "passos": passos + [msg], "ia": False}
    if reg.get("mx") is False:
        return {"socios": [], "passos": passos + [f"O domínio {dom} não recebe e-mail (sem registro MX)."], "ia": False}
    pessoas = list(reg.get("socios") or [])
    ok = lambda: [p for p in pessoas if C.verif(p) in ("verificado", "sua_base")]          # noqa: E731
    pend = lambda: [n for n in nomes if not any(C._mesma_pessoa(n, p["nome"]) for p in ok())]   # noqa: E731
    passos.append(f"Site e padrão de e-mail: {len(ok())} de {len(nomes)} sócio(s) com e-mail verificado."
                  + (f" Padrão da empresa: {reg['padrao'].split('|')[0]}." if reg.get("padrao") else ""))

    ia = False
    if usar_ia and pend():                           # 2) IA, só com a escolha do usuário (conta 1 análise)
        from contextlib import nullcontext
        with (abrir_ia() if abrir_ia else nullcontext()):
            ia = True
            achados, descartados, buscas = _rodar_ia(e, dom, pend(), prog)
        pessoas = C.consolidar(pessoas + achados)
        passos.append(f"IA: {len(achados)} e-mail(s) publicado(s) e conferido(s) na página, {buscas} busca(s)"
                      + (f"; {descartados} descartado(s) porque a página não mostrava o e-mail." if descartados else "."))
    elif usar_ia:
        passos.append("IA não foi usada: todos os sócios já têm e-mail verificado.")

    pessoas = C.consolidar(pessoas)
    prog.stage("Guardando…", 96, 99)
    with C._LOCK:                                    # guarda no mesmo lugar da busca automática (a ficha lê dali)
        emp = C._ler("empresas.json")
        emp[cnpj] = {k: v for k, v in reg.items() if k != "socios"}
        C._gravar("empresas.json", emp)
        soc = C._ler("socios.json")
        soc[cnpj] = {"socios": [p for p in pessoas if p.get("status") != "IMPORTED"], "em": C._hoje()}
        C._gravar("socios.json", soc)
        C._gravar("dominios.json", mx)
        try:
            with (C._pasta() / "registro.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"em": _dt.datetime.now().isoformat(timespec="seconds"), "enriquecer": cnpj,
                                    "ia": ia, "verificados": len(ok())}, ensure_ascii=False) + "\n")
        except Exception:
            pass
    return {"socios": pessoas, "passos": passos, "ia": ia, "dominio": dom}
