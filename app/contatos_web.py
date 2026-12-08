"""Busca de contatos (Fase 1): os canais PÚBLICOS da própria empresa, a partir do site dela.

Para cada empresa aprovada na Prospecção, visita só páginas públicas do site da própria empresa (início, contato,
sobre, equipe…) e junta: e-mails do próprio domínio, telefones, WhatsApp e a página da empresa no LinkedIn. Verifica o
domínio (registro MX). Tudo com a página de origem e a data; o status é sempre PUBLICLY_FOUND (achado, não deduzido).

Regras (ver o roteiro do Contact Finder):
- roda no computador do usuário; sem API paga;
- respeita robots.txt; no máximo 1 pedido por segundo por site, páginas de até 1 MB, até 10 páginas por site;
- para no site se aparecer captcha, login ou bloqueio;
- proteção contra SSRF: só http/https, recusa endereços internos/privados (confere o IP depois de resolver o nome);
- não lê o LinkedIn (só guarda o link da página da empresa, se o próprio site publicar);
- Fase 2 (dono): e-mail do sócio achado no site ou montado pelo padrão da empresa (nomes brasileiros: partículas,
  primeiro ou último sobrenome, composto), cargo quando o site mostra, telefone conferido (+55, fixo ou celular) e o
  estado de cada e-mail (verificado, catch-all, palpite, inválido, não deu para verificar);
- nunca sonda a caixa de e-mail no servidor (RCPT TO) daqui: o IP do usuário iria para listas de spam. A conferência
  da caixa, quando ele quiser, é por um serviço de verificação com a chave dele (app/contatos_enriquecer.py).
"""
from __future__ import annotations

import datetime as _dt
import ipaddress
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

from . import config

UA = "MergeDesk/1.0 (+https://mergedesk.com.br)"
PAGINAS = ["", "contato", "contato.html", "fale-conosco", "fale-conosco.html", "sobre", "sobre-nos", "quem-somos",
           "empresa", "institucional", "equipe", "nossa-equipe", "time", "nosso-time", "diretoria", "socios", "a-empresa",
           "contact", "about", "team"]
MAX_PAGINAS = 10
MAX_BYTES = 1_000_000
TIMEOUT = 10
MAX_REDIR = 3
CACHE_DIAS = 90
_CAPTCHA = re.compile(r"captcha|cf-chl|cdn-cgi/challenge|just a moment|attention required|checking your browser|"
                      r"verifique que você|verificação de segurança|acesso negado|access denied", re.I)
_EMAIL = re.compile(r"[a-z0-9][a-z0-9._%+-]{0,63}@([a-z0-9.-]+\.[a-z]{2,})", re.I)
# "nome (arroba) dominio (ponto) com", "nome [at] dominio [dot] com"
_EMAIL_OFUSC = re.compile(r"([a-z0-9][a-z0-9._%+-]{0,63})\s*[\(\[]?\s*(?:@|arroba|\bat\b)\s*[\)\]]?\s*"
                          r"([a-z0-9.-]+?)\s*[\(\[]?\s*(?:\.|ponto|\bdot\b)\s*[\)\]]?\s*([a-z]{2,})", re.I)
_TEL = re.compile(r"(?:\+?55\s*)?\(?\d{2}\)?[\s.-]?\d{4,5}[\s.-]?\d{4}")
_WA = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=|whatsapp\.com/send\?phone=)(\+?\d{10,15})", re.I)
_LI = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/company/[A-Za-z0-9\-_%.]+", re.I)
_TAG = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.S | re.I)
_HTML = re.compile(r"<[^>]+>")
_LOCK = threading.Lock()


# ------------------------------------------------------------------ SSRF: só http/https e endereço público
def _publico(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for *_x, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


def _url_ok(url: str) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.hostname) and _publico(u.hostname)


class _SemRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):      # não segue sozinho: seguimos à mão, revalidando cada salto
        return None


_OPENER = urllib.request.build_opener(_SemRedir)


def buscar(url: str) -> tuple[str, str] | None:
    """Baixa uma página pública com segurança. Devolve (texto, url_final) ou None. Segue redirecionamentos à mão."""
    for _ in range(MAX_REDIR + 1):
        if not _url_ok(url):
            return None
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
            with _OPENER.open(req, timeout=TIMEOUT) as r:
                ctype = (r.headers.get("Content-Type") or "").lower()
                if "html" not in ctype and "text" not in ctype and ctype:
                    return None
                raw = r.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raw = raw[:MAX_BYTES]
            enc = "utf-8"
            m = re.search(rb'charset=["\']?([\w-]+)', raw[:4000], re.I)
            if m:
                enc = m.group(1).decode("ascii", "ignore")
            txt = raw.decode(enc, "replace") if enc.lower() not in ("", "none") else raw.decode("utf-8", "replace")
            if _CAPTCHA.search(txt[:5000]):
                raise _Parar()
            return txt, url
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                loc = e.headers.get("Location")
                if not loc:
                    return None
                url = urljoin(url, loc)
                continue
            return None
        except _Parar:
            raise
        except Exception:
            return None
    return None


class _Parar(Exception):
    pass


# ------------------------------------------------------------------ extração (pura, testável)
def _texto(html: str) -> str:
    return unescape(_HTML.sub(" ", _TAG.sub(" ", html)))


def _norm_dom(d: str) -> str:
    return re.sub(r"^www\.", "", (d or "").strip().lower().rstrip("."))


# DDDs que existem no Brasil (Anatel). Celular: 11 dígitos com 9 depois do DDD; fixo: 10 dígitos começando em 2 a 5.
_DDD = {11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 24, 27, 28, 31, 32, 33, 34, 35, 37, 38, 41, 42, 43, 44, 45, 46, 47,
        48, 49, 51, 53, 54, 55, 61, 62, 63, 64, 65, 66, 67, 68, 69, 71, 73, 74, 75, 77, 79, 81, 82, 83, 84, 85, 86, 87, 88,
        89, 91, 92, 93, 94, 95, 96, 97, 98, 99}


def telefone_br(raw) -> dict | None:
    """Telefone brasileiro conferido: {"tel": só dígitos com DDD, "e164": "+55…", "tipo": "celular"|"fixo"|"0800"}.
    None se não for um número válido (DDD inexistente, tamanho errado, celular sem o 9…). Regras da Anatel, sem biblioteca."""
    d = re.sub(r"\D", "", str(raw or ""))
    if re.fullmatch(r"0[3589]00\d{7}", d):
        return {"tel": d, "e164": "+55" + d[1:], "tipo": d[:4]}
    if len(d) in (12, 13) and d.startswith("55"):
        d = d[2:]
    elif len(d) in (11, 12) and d.startswith("0"):          # 0 de longa distância na frente
        d = d[1:]
    if len(d) not in (10, 11) or int(d[:2]) not in _DDD:
        return None
    if len(d) == 11:
        return {"tel": d, "e164": "+55" + d, "tipo": "celular"} if d[2] == "9" else None
    if d[2] in "2345":
        return {"tel": d, "e164": "+55" + d, "tipo": "fixo"}
    if d[2] in "6789":                                        # celular antigo, sem o 9 da frente
        d = d[:2] + "9" + d[2:]
        return {"tel": d, "e164": "+55" + d, "tipo": "celular"}
    return None


_EMAIL_OK = re.compile(r"[a-z0-9](?:[a-z0-9._%+-]{0,62}[a-z0-9])?@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")


def email_valido(e: str) -> bool:
    """Formato de e-mail aceitável (sem ponto duplo, sem ponto na ponta, domínio com extensão)."""
    e = str(e or "").strip().lower()
    return bool(_EMAIL_OK.fullmatch(e)) and ".." not in e and len(e) <= 254


def extrair(html: str, dominio: str) -> dict:
    """E-mails do próprio domínio, telefones, WhatsApp e LinkedIn da empresa de uma página (só texto visível e mailto)."""
    dom = _norm_dom(dominio)
    low = html.lower()
    txt = _texto(html)
    mailtos = " ".join(re.findall(r'mailto:([^"\'?>\s]+)', low))      # e-mails em links clicáveis
    emails = set()
    for m in _EMAIL.finditer(txt + " " + mailtos):                   # só o que está à vista, nunca dentro de <script>
        if _norm_dom(m.group(1)) == dom:
            emails.add(m.group(0).lower())
    for u, d, t in _EMAIL_OFUSC.findall(txt):
        cand = f"{u}@{d}.{t}".lower()
        if _norm_dom(f"{d}.{t}") == dom and _EMAIL.fullmatch(cand):
            emails.add(cand)
    tels, wa = set(), set()
    for raw in _TEL.findall(txt):
        t = telefone_br(raw)
        if t:
            tels.add(t["tel"])
    for n in _WA.findall(low):
        wa.add(re.sub(r"\D", "", n))
    li = _LI.search(html)
    return {"emails": sorted(emails), "telefones": sorted(tels), "whatsapp": sorted(wa),
            "linkedin": li.group(0) if li else ""}


def _links_internos(html: str, base_url: str, dom: str) -> list[str]:
    out = []
    for href in re.findall(r'href=["\']([^"\']+)["\']', html, re.I):
        u = urljoin(base_url, href.strip())
        p = urlparse(u)
        if p.scheme in ("http", "https") and _norm_dom(p.hostname or "") == dom and re.search(
                r"contato|fale|sobre|quem-somos|institu|empresa|equipe|time|diretoria|lideranca|socios|contact|about|team",
                p.path, re.I):
            out.append(urlunparse((p.scheme, p.netloc, p.path, "", "", "")))
    return out


# ------------------------------------------------------------------ domínio e site da empresa
def _site_de(r: dict) -> str:
    """Site oficial mais provável: o domínio do e-mail da Receita (se for próprio) ou o site já guardado."""
    from .screening import PROVEDORES, ESCRITORIOS
    site = str(r.get("site") or "").strip()
    if site:
        return site if site.startswith("http") else "https://" + site
    email = str(r.get("email") or "").strip().lower()
    obs = str(r.get("email_obs") or "")
    if "@" in email and "contador" not in obs and "escritório" not in obs and "escritorio" not in obs:
        dom = _norm_dom(email.split("@", 1)[1])
        if dom and dom not in PROVEDORES and dom not in ESCRITORIOS and "." in dom:
            return "https://" + dom
    return ""


# ------------------------------------------------------------------ MX por DNS sobre HTTPS (sem dnspython)
def tem_mx(dominio: str, cache: dict | None = None) -> bool | None:
    dom = _norm_dom(dominio)
    if not dom:
        return None
    if cache is not None and dom in cache and _recente(cache[dom].get("em"), 30):
        return cache[dom].get("mx")
    ok = None
    for base in ("https://dns.google/resolve", "https://cloudflare-dns.com/dns-query"):
        try:
            u = f"{base}?name={urllib.parse.quote(dom)}&type=MX"
            req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "application/dns-json"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                d = json.loads(r.read(100_000).decode("utf-8", "replace"))
            ok = any(a.get("type") == 15 for a in d.get("Answer") or [])
            break
        except Exception:
            continue
    if cache is not None and ok is not None:
        cache[dom] = {"mx": ok, "em": _hoje()}
    return ok


# ------------------------------------------------------------------ cache
def _pasta() -> Path:
    p = config.DATA_DIR / "contatos"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _ler(nome: str) -> dict:
    try:
        return json.loads((_pasta() / nome).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _gravar(nome: str, dados: dict) -> None:
    p = _pasta() / nome
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def _hoje() -> str:
    return _dt.date.today().isoformat()


def _recente(iso: str | None, dias: int) -> bool:
    try:
        return (_dt.date.today() - _dt.date.fromisoformat(str(iso)[:10])).days <= dias
    except Exception:
        return False


# ------------------------------------------------------------------ Fase 2: contato do sócio/administrador
_PAPEL = {"contato", "contatos", "comercial", "vendas", "venda", "sac", "financeiro", "atendimento", "faleconosco",
          "fale", "suporte", "adm", "administrativo", "administracao", "rh", "marketing", "compras", "diretoria",
          "gerencia", "info", "ouvidoria", "imprensa", "cobranca", "juridico", "contabil", "fiscal", "recepcao",
          "secretaria", "no-reply", "noreply", "newsletter", "no_reply", "empresa", "site", "web"}
_PART = {"da", "de", "do", "das", "dos", "e", "di", "del", "van", "von", "la"}
_PJ_RX = re.compile(r"\b(LTDA|LIMITADA|S\.?\s?A\.?|EIRELI|MEI|EPP|CIA|COMPANHIA|SOCIEDADE|EMPRESA|HOLDING|"
                    r"PARTICIP|ADMINISTRA|EMPREEND|COMERCIO|INDUSTRIA|SERVICOS|ME)\b", re.I)


def _tokens(nome: str) -> list[str]:
    n = re.sub(r"[^a-z ]", " ", _norm_txt_simples(nome)).split()
    return [t for t in n if t not in _PART and len(t) >= 2]


def _norm_txt_simples(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


def nomes_socios(socios: str, socio_pj=0) -> list[str]:
    """Nomes de pessoa física da lista de sócios (descarta empresas e sócios óbvios PJ). Até 3."""
    out = []
    for raw in re.split(r"\s*;\s*", str(socios or "")):
        nome = raw.strip()
        if not nome or _PJ_RX.search(nome) or re.search(r"\d", nome):
            continue
        if len(_tokens(nome)) >= 2:
            out.append(" ".join(w.lower() if w.lower() in _PART else w.capitalize() for w in nome.split()))
    vistos, uniq = set(), []
    for n in out:
        k = _norm_txt_simples(n)
        if k not in vistos:
            vistos.add(k)
            uniq.append(n)
    return uniq[:3]


def _local(email: str) -> str:
    return email.split("@", 1)[0].lower()


# Padrões de e-mail de pessoa: nome do padrão -> como montar o que vem antes do @ (p = primeiro nome, s = sobrenome).
_MOLDES = {
    "nome.sobrenome": lambda p, s: f"{p}.{s}", "nome": lambda p, s: p, "n.sobrenome": lambda p, s: f"{p[0]}.{s}",
    "nsobrenome": lambda p, s: f"{p[0]}{s}", "nomesobrenome": lambda p, s: f"{p}{s}", "nome_sobrenome": lambda p, s: f"{p}_{s}",
    "nome-sobrenome": lambda p, s: f"{p}-{s}", "nome.s": lambda p, s: f"{p}.{s[0]}", "nomes": lambda p, s: f"{p}{s[0]}",
    "sobrenome.nome": lambda p, s: f"{s}.{p}", "sobrenome": lambda p, s: s,
}
_ALIAS = {"inicialsobrenome": "nsobrenome"}            # nome antigo (cache de antes de dez/2026)
_ORDEM = list(_MOLDES)                                  # desempate: os mais comuns primeiro


def _sobrenomes(tk: list[str]) -> dict:
    """Sobrenomes possíveis de um nome brasileiro já sem partículas (de, da, dos…): o último (o mais usado no e-mail),
    o primeiro (Maria SILVA Santos) e o composto (os dois últimos juntos: Castelo Branco -> castelobranco)."""
    sob = tk[1:]
    out = {"ultimo": sob[-1]}
    if len(sob) >= 2:
        out["primeiro"] = sob[0]
        out["composto"] = sob[-2] + sob[-1]
    return out


def _abrir(chave: str) -> tuple[str, str]:
    p, _x, s = str(chave or "").partition("|")
    return _ALIAS.get(p, p), (s or "ultimo")


def local_para(nome: str, chave: str) -> str:
    """O que vem antes do @ para esta pessoa neste padrão ("nome.sobrenome", "n.sobrenome|primeiro"…). '' se não der."""
    tk = _tokens(nome)
    if len(tk) < 2:
        return ""
    p, sv = _abrir(chave)
    s, f = _sobrenomes(tk).get(sv), _MOLDES.get(p)
    return f(tk[0], s) if (f and s) else ""


def padrao_de(email: str, nome: str) -> str:
    """Qual padrão (e qual sobrenome) produz este e-mail a partir deste nome; '' se nenhum."""
    lp, tk = _local(email), _tokens(nome)
    if len(tk) < 2:
        return ""
    for sv, s in _sobrenomes(tk).items():
        for p, f in _MOLDES.items():
            if p == "nome" and sv != "ultimo":
                continue
            if f(tk[0], s) == lp:
                return p if sv == "ultimo" else f"{p}|{sv}"
    return ""


def candidatos(nome: str, dominio: str, padroes: list[str] | None = None) -> list[str]:
    """Até 3 e-mails candidatos para a pessoa: primeiro os padrões vistos na empresa; sem exemplo, os mais comuns no
    Brasil (nome.sobrenome, nome, nome + primeiro sobrenome…). Nome curto demais não gera nada."""
    tk = _tokens(nome)
    if len(tk) < 2 or len(dominio) < 4:
        return []
    comuns = ["nome.sobrenome", "nome"] + (["nome.sobrenome|primeiro"] if len(tk) >= 3 else []) + ["nomesobrenome", "n.sobrenome"]
    out, vistos = [], set()
    for k in list(padroes or []) + comuns:
        lp = local_para(nome, k)
        if lp and lp not in vistos and len(lp) >= 3 and email_valido(f"{lp}@{dominio}"):
            vistos.add(lp)
            out.append(f"{lp}@{dominio}")
        if len(out) >= 3:
            break
    return out


def detectar_padroes(emails: list[str], nomes: list[str] | None = None) -> list[str]:
    """Padrões de e-mail da empresa, a partir dos e-mails do domínio que parecem de pessoa (mais frequente primeiro).
    Quando o nome da pessoa é conhecido (sócios, sua planilha), o padrão sai exato e pesa mais; sem nome, pela forma."""
    cont: dict[str, int] = {}
    for e in emails:
        lp = _local(e)
        if lp in _PAPEL or len(lp) < 3 or any(ch.isdigit() for ch in lp):
            continue
        exato = ""
        for n in nomes or []:
            exato = padrao_de(e, n)
            if exato:
                break
        if exato:
            cont[exato] = cont.get(exato, 0) + 3
            continue
        if len(lp) < 4:
            continue
        m = re.fullmatch(r"([a-z]+)([._-])([a-z]+)", lp)
        if m:
            a, sep, b = m.groups()
            k = ({"_": "nome_sobrenome", "-": "nome-sobrenome"}.get(sep) or
                 ("n.sobrenome" if len(a) == 1 else "nome.s" if len(b) == 1 else "nome.sobrenome"))
        elif re.fullmatch(r"[a-z]{3,}", lp):
            k = "nome"
        else:
            continue
        cont[k] = cont.get(k, 0) + 1
    return sorted(cont, key=lambda k: (-cont[k], _ORDEM.index(_abrir(k)[0]) if _abrir(k)[0] in _ORDEM else 99))


def _emails_dominio(texto: str, mailtos: str, dom: str) -> list[str]:
    out = []
    for m in _EMAIL.finditer(texto + " " + mailtos):
        if _norm_dom(m.group(1)) == dom:
            out.append(m.group(0).lower())
    return out


# Cargo de dono/direção escrito perto do nome da pessoa no site da empresa (só para os sócios da Receita).
_CARGO = re.compile(r"\b(s[óo]ci[oa](?:[\s-](?:fundador[a]?|diretor[a]?|administrador[a]?|gerente|propriet[áa]ri[oa]))?|"
                    r"co-?fundador[a]?|fundador[a]?|ceo|cfo|coo|cto|presidente|propriet[áa]ri[oa]|administrador[a]?|"
                    r"diretor[a]?(?:[\s-](?:geral|executiv[oa]|presidente|comercial|financeir[oa]|administrativ[oa]|"
                    r"t[ée]cnic[oa]|industrial|de opera[çc][õo]es))?|managing partner|founder|owner|gerente geral)\b", re.I)
_ACENTO = {"socio": "sócio", "socia": "sócia", "proprietario": "proprietário", "proprietaria": "proprietária",
           "tecnico": "técnico", "tecnica": "técnica", "operacoes": "operações", "financeiro": "financeiro"}


_BLOCO = re.compile(r"<(?:br|/p|/h[1-6]|/div|/li|/td|/tr|/section|/article|/header|/footer|/figcaption)\b[^>]*>", re.I)


def cargo_de(nome: str, paginas: list[tuple]) -> tuple[str, str]:
    """(cargo, página) se o site mostra o nome da pessoa com um cargo de dono/direção junto; senão ("", "").
    Olha o resto da linha e a linha seguinte (nome no título, cargo embaixo) e, antes do nome, só a mesma linha
    ("CEO: Fulano"), para não pegar o cargo da pessoa de cima na página de equipe."""
    tk = _tokens(nome)
    if len(tk) < 2:
        return "", ""
    rx = re.compile(r"\b" + re.escape(tk[0]) + r"\b(?:[^\w\n]+\w+){0,3}?[^\w\n]+" + re.escape(tk[-1]) + r"\b")
    for url, html in paginas:
        txt = _norm_txt_simples(unescape(_HTML.sub(" ", _BLOCO.sub("\n", _TAG.sub(" ", html)))))
        txt = re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", txt))
        for m in rx.finditer(txt):
            ini = txt.rfind("\n", 0, m.start()) + 1
            depois = txt[m.end():].split("\n")
            for jan in ((depois[0] + " | " + (depois[1] if len(depois) > 1 else ""))[:110], txt[max(ini, m.start() - 40):m.start()]):
                c = _CARGO.search(jan)
                if c:
                    cargo = " ".join(_ACENTO.get(w, w) for w in re.split(r"\s+", c.group(1).lower()))
                    cargo = "-".join(_ACENTO.get(w, w) for w in cargo.split("-"))
                    return (cargo.upper() if len(cargo) <= 3 else cargo[:1].upper() + cargo[1:]), url
    return "", ""


# Verificação de cada e-mail de pessoa (os 5 estados do roteiro) + "da sua planilha" (contato que o usuário já tinha).
VERIF_TXT = {"sua_base": "da sua planilha", "verificado": "verificado", "catch-all": "não confirmável (o servidor aceita qualquer endereço)",
             "desconhecido": "não deu para verificar", "palpite": "palpite (não confirmado)", "invalido": "inválido"}
VERIF_RANK = {"sua_base": 0, "verificado": 1, "catch-all": 2, "desconhecido": 3, "palpite": 4, "invalido": 9}
_VERIF_DE = {"CONFIRMED": "verificado", "PUBLICLY_FOUND": "verificado", "FOUND_WEB": "verificado", "IMPORTED": "sua_base",
             "INFERRED": "palpite"}


def verif(s: dict) -> str:
    """Estado de verificação de um contato de pessoa (os guardados antes de dez/2026 não têm o campo: vem do status)."""
    v = str((s or {}).get("verif") or "")
    return v if v in VERIF_RANK else _VERIF_DE.get((s or {}).get("status"), "desconhecido")


def contato_de_socio(nome: str, dom: str, paginas: list[tuple], padroes: list[str]) -> dict | None:
    """Acha ou deduz o e-mail de UMA pessoa. CONFIRMED (nome e e-mail juntos), PUBLICLY_FOUND (e-mail com o nome dela
    publicado) ou INFERRED (montado pelo padrão = "palpite"). Nunca marca deduzido como confirmado. Com data e cargo."""
    tk = _tokens(nome)
    if len(tk) < 2:
        return None
    cargo, cargo_url = cargo_de(nome, paginas)
    extra = {"em": _hoje(), **({"cargo": cargo, "cargo_fonte": cargo_url} if cargo else {})}
    cand = candidatos(nome, dom, padroes)
    cand_lp = {_local(c) for c in cand}
    publicado = None
    for url, html in paginas:
        texto = _texto(html)
        low = texto.lower()
        mailtos = " ".join(re.findall(r'mailto:([^"\'?>\s]+)', html.lower()))
        for e in set(_emails_dominio(texto, mailtos, dom)):
            lp = _local(e)
            pos = low.find(e)
            if pos >= 0 and lp not in _PAPEL:
                jan = low[max(0, pos - 140):pos] + " " + low[pos + len(e):pos + len(e) + 140]   # ao redor, sem o próprio e-mail
                if tk[0] in jan or tk[-1] in jan:
                    return {"nome": nome, "email": e, "status": "CONFIRMED", "verif": "verificado", "fonte": url,
                            "criterio": "nome e e-mail na mesma página oficial", **extra}
            if (lp in cand_lp or padrao_de(e, nome)) and publicado is None:
                publicado = {"nome": nome, "email": e, "status": "PUBLICLY_FOUND", "verif": "verificado", "fonte": url,
                             "criterio": "e-mail com o nome da pessoa, publicado no site", **extra}
    if publicado:
        return publicado
    if cand:
        forca = ("padrão visto em e-mails da própria empresa" if padroes else "sem exemplo no site: padrão mais comum no Brasil")
        return {"nome": nome, "email": cand[0], "status": "INFERRED", "verif": "palpite", "fonte": "", "criterio": forca,
                "outros": cand[1:], **extra}
    return None


def _mesma_pessoa(a: str, b: str) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta) >= 2 and len(tb) >= 2 and ta[0] == tb[0] and (ta[-1] == tb[-1] or ta[-1] in tb or tb[-1] in ta)


def consolidar(achados: list[dict], importados: list[dict] | None = None) -> list[dict]:
    """Um registro por pessoa na empresa: junta o que veio do site, dos serviços, da IA e da sua planilha. Fica o
    e-mail mais forte (sua planilha > verificado > catch-all > não verificado > palpite); os outros vão em "outros"."""
    pessoas: list[dict] = []
    for s in list(importados or []) + list(achados or []):
        if not s or not s.get("nome"):
            continue
        s = dict(s)
        s["verif"] = verif(s)
        par = next((p for p in pessoas if _mesma_pessoa(p["nome"], s["nome"])), None)
        if par is None:
            pessoas.append(s)
            continue
        fraco, forte = (par, s) if VERIF_RANK.get(s["verif"], 9) < VERIF_RANK.get(par["verif"], 9) else (s, par)
        junto = dict(forte)
        outros = [e for e in [fraco.get("email")] + list(fraco.get("outros") or []) + list(forte.get("outros") or [])
                  if e and e != forte.get("email")]
        if outros:
            junto["outros"] = list(dict.fromkeys(outros))[:3]
        for k in ("cargo", "cargo_fonte", "tel"):
            if not junto.get(k) and fraco.get(k):
                junto[k] = fraco[k]
        pessoas[pessoas.index(par)] = junto
    return sorted(pessoas, key=lambda p: VERIF_RANK.get(p["verif"], 9))


# ------------------------------------------------------------------ uma empresa
def _robots(site: str):
    p = urlparse(site)
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(f"{p.scheme}://{p.netloc}/robots.txt")
    try:
        got = buscar(f"{p.scheme}://{p.netloc}/robots.txt")
        rp.parse((got[0] if got else "").splitlines())
    except Exception:
        rp.parse([])
    return rp


def _crawl(site: str) -> tuple[list[tuple], str, bool]:
    """Visita o site e devolve ([(url, html)], site_final, captcha?). Respeita robots, 1 req/s, até MAX_PAGINAS."""
    dom = _norm_dom(urlparse(site).hostname or "")
    try:
        rp = _robots(site)
    except _Parar:
        return [], site, True
    vistos: set[str] = set()
    fila = [urljoin(site, p) for p in PAGINAS]
    paginas, final_site = [], site
    for url in fila:
        if len(paginas) >= MAX_PAGINAS:
            break
        url = urlunparse(urlparse(url)._replace(query="", fragment=""))
        if url in vistos:
            continue
        vistos.add(url)
        try:
            if not rp.can_fetch(UA, url):
                continue
        except Exception:
            pass
        try:
            got = buscar(url)
        except _Parar:
            return paginas, final_site, True
        time.sleep(1.0)
        if not got:
            continue
        html, final = got
        paginas.append((final, html))
        for lk in _links_internos(html, final, dom)[:4]:
            if lk not in vistos and len(fila) < 12:
                fila.append(lk)
    return paginas, final_site, False


def _importados(cnpj: str, dom: str) -> list[dict]:
    """Contatos que o usuário importou da planilha dele para esta empresa (por CNPJ ou pelo domínio do site)."""
    try:
        from . import contatos_import
        return contatos_import.da_empresa(cnpj, dom)
    except Exception:
        return []


def coletar_empresa(r: dict, mx_cache: dict | None = None, socios: list[str] | None = None,
                    importados: list[dict] | None = None) -> dict:
    """Canais públicos de uma empresa e, se `socios` vier, o contato de cada dono/administrador. Nunca levanta.
    Todo dado sai com a origem (página) e a data em que foi visto."""
    cnpj = re.sub(r"\D", "", str(r.get("cnpj") or ""))
    site = _site_de(r)
    hoje = _hoje()
    reg: dict = {"cnpj": cnpj, "site": "", "status": "NOT_FOUND", "em": hoje,
                 "emails": [], "telefones": [], "whatsapp": [], "linkedin": "", "mx": None, "socios": []}
    if not site or not _url_ok(site):
        return reg
    dom = _norm_dom(urlparse(site).hostname or "")
    reg["dominio"] = dom
    reg["mx"] = tem_mx(dom, mx_cache)
    paginas, final_site, captcha = _crawl(site)
    if captcha:
        reg["erro"] = "captcha"
    emails, tels, wa, li = {}, {}, {}, ""
    for url, html in paginas:
        ext = extrair(html, dom)
        for e in ext["emails"]:
            emails.setdefault(e, url)
        for t in ext["telefones"]:
            tels.setdefault(t, url)
        for w in ext["whatsapp"]:
            wa.setdefault(w, url)
        li = li or ext["linkedin"]
    reg["site"] = final_site
    reg["emails"] = [{"email": e, "fonte": f, "em": hoje} for e, f in list(emails.items())[:6]]
    reg["telefones"] = [{**(telefone_br(t) or {"tel": t}), "fonte": f, "em": hoje} for t, f in list(tels.items())[:6]]
    reg["whatsapp"] = [{"num": w, **{k: v for k, v in (telefone_br(w) or {}).items() if k != "tel"}, "fonte": f, "em": hoje}
                       for w, f in list(wa.items())[:4]]
    reg["linkedin"] = li
    if reg["emails"] or reg["telefones"] or reg["whatsapp"] or reg["linkedin"]:
        reg["status"] = "PUBLICLY_FOUND"
    if socios:
        imp = _importados(cnpj, dom) if importados is None else importados
        conhecidos = list(emails) + [x["email"] for x in imp if str(x.get("email") or "").endswith("@" + dom)]
        padroes = detectar_padroes(conhecidos, list(socios) + [x["nome"] for x in imp if x.get("nome")])
        achados = []
        for nome in socios[:3]:
            c = contato_de_socio(nome, dom, paginas, padroes) if (reg["mx"] is not False) else None
            if c:
                achados.append(c)
        reg["socios"] = consolidar(achados, imp)
        if padroes:
            reg["padrao"] = padroes[0]
    return reg


# ------------------------------------------------------------------ lote (job)
def _n2() -> int:
    try:
        return max(0, min(300, int(config.load_config().get("contatos_n2") or 50)))
    except (TypeError, ValueError):
        return 50


def coletar_lote(empresas: list[dict], prog=None, n2: int | None = None) -> dict:
    """Busca os canais de todas as empresas e o contato do dono nas `n2` primeiras (ordem = nota). Cache de 90 dias."""
    if n2 is None:
        n2 = _n2()
    cache = _ler("empresas.json")
    soc_cache = _ler("socios.json")
    mx_cache = _ler("dominios.json")
    resultado: dict[str, dict] = {}
    pendentes = []                                   # (empresa, precisa_dono)
    for i, r in enumerate(empresas):
        cnpj = re.sub(r"\D", "", str(r.get("cnpj") or ""))
        if len(cnpj) != 14:
            continue
        dono = i < n2 and bool(nomes_socios(r.get("socios") or "", r.get("socio_pj")))
        ch = cache.get(cnpj)
        sc = soc_cache.get(cnpj)
        if ch and _recente(ch.get("em"), CACHE_DIAS) and (not dono or (sc and _recente(sc.get("em"), CACHE_DIAS))):
            reg = dict(ch)
            reg["socios"] = (sc or {}).get("socios", []) if dono else ch.get("socios", [])
            imp = _importados(cnpj, reg.get("dominio") or "")
            if imp:                                  # planilha importada depois da busca: entra sem refazer a visita ao site
                reg["socios"] = consolidar(reg["socios"], imp)
            resultado[cnpj] = reg
        else:
            pendentes.append((r, dono))
    total = len(empresas)
    t0 = time.time()
    feitos = len(resultado)
    if prog:
        prog.stage(f"Buscando contatos: {feitos} de {total}…", feitos, total or 1)

    def um(par):
        r, dono = par
        try:
            socios = nomes_socios(r.get("socios") or "", r.get("socio_pj")) if dono else None
            return coletar_empresa(r, mx_cache, socios)
        except Exception as e:  # noqa: BLE001
            return {"cnpj": re.sub(r"\D", "", str(r.get("cnpj") or "")), "status": "NOT_FOUND", "erro": str(e)[:80],
                    "em": _hoje(), "socios": []}

    with ThreadPoolExecutor(max_workers=4) as ex:
        for reg in ex.map(um, pendentes):
            feitos += 1
            c = reg.get("cnpj")
            if c:
                resultado[c] = reg
                cache[c] = {k: v for k, v in reg.items() if k != "socios"}
                if reg.get("socios"):
                    soc_cache[c] = {"socios": reg["socios"], "em": _hoje()}
            if prog:
                prog.stage(f"Buscando contatos: {feitos} de {total}…", feitos, total or 1)
    with _LOCK:
        _gravar("empresas.json", {k: v for k, v in cache.items() if _recente(v.get("em"), CACHE_DIAS + 30)})
        _gravar("socios.json", {k: v for k, v in soc_cache.items() if _recente(v.get("em"), CACHE_DIAS + 30)})
        _gravar("dominios.json", mx_cache)
        try:
            (_pasta() / "registro.jsonl").open("a", encoding="utf-8").write(
                json.dumps({"em": _dt.datetime.now().isoformat(timespec="seconds"), "empresas": len(empresas),
                            "buscadas": len(pendentes), "com_canal": sum(1 for v in resultado.values() if v.get("status") == "PUBLICLY_FOUND"),
                            "segundos": round(time.time() - t0)}, ensure_ascii=False) + "\n")
        except Exception:
            pass
    return resultado


# ------------------------------------------------------------------ Excel dos contatos da empresa (Fase 1)
_COLS = [("nota", "Nota"), ("cnpj", "CNPJ"), ("razao_social", "Razão social"), ("nome_fantasia", "Nome fantasia"),
         ("cidade", "Cidade"), ("uf", "UF"), ("setor", "Atividade"), ("rx_txt", "Faturamento estimado"),
         ("c_site", "Site"), ("c_emails", "E-mails da empresa"), ("c_tel", "Telefones do site"),
         ("c_tel164", "Telefones (+55 e tipo)"), ("c_wa", "WhatsApp"), ("c_li", "LinkedIn da empresa"), ("c_fonte", "Fonte (páginas)"), ("c_status", "Status"),
         ("s_nome", "Sócio (dono)"), ("s_cargo", "Cargo do sócio"), ("s_email", "E-mail do sócio"),
         ("s_status", "Status do e-mail do sócio"), ("s_fonte", "Fonte do sócio"), ("s_em", "Data do dado do sócio"),
         ("email", "E-mail do cadastro (Receita)"), ("email_obs", "Cadastro é de quem")]
_STATUS = {"PUBLICLY_FOUND": "encontrado no site", "NOT_FOUND": "nada encontrado"}
_RANK = {"CONFIRMED": 0, "PUBLICLY_FOUND": 1, "FOUND_WEB": 1, "INFERRED": 2}


def melhor_socio(socios: list[dict]) -> dict | None:
    """O contato de sócio mais forte (sua planilha > verificado > catch-all > não verificado > palpite; inválido fica fora)."""
    socios = [s for s in (socios or []) if s.get("email") and verif(s) != "invalido"]
    return min(socios, key=lambda s: (VERIF_RANK.get(verif(s), 9), _RANK.get(s.get("status"), 9))) if socios else None


def _fmt_cnpj(c: str) -> str:
    c = re.sub(r"\D", "", str(c or ""))
    return re.sub(r"^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$", r"\1.\2.\3/\4-\5", c) if len(c) == 14 else c


def escrever_xlsx(empresas: list[dict], contatos: dict, out_path: str) -> None:
    """Planilha com os canais públicos da empresa e o e-mail do sócio. Cabeçalho na linha 1 (entra direto em CRM)."""
    from . import planilha as P
    linhas = []
    for e in empresas:
        cnpj = re.sub(r"\D", "", str(e.get("cnpj") or ""))
        c = contatos.get(cnpj) or {}
        fontes = sorted({x["fonte"] for k in ("emails", "telefones", "whatsapp") for x in (c.get(k) or []) if x.get("fonte")})
        row = dict(e)
        row["cnpj"] = _fmt_cnpj(cnpj)
        row["c_site"] = c.get("site") or ""
        row["c_emails"] = ", ".join(x["email"] for x in c.get("emails") or [])
        row["c_tel"] = ", ".join(_fmt_tel(x["tel"]) for x in c.get("telefones") or [])
        row["c_tel164"] = ", ".join(f'{x["e164"]} ({x["tipo"]})' for x in c.get("telefones") or [] if x.get("e164"))
        row["c_wa"] = ", ".join("https://wa.me/" + x["num"] for x in c.get("whatsapp") or [])
        row["c_li"] = c.get("linkedin") or ""
        row["c_fonte"] = "; ".join(fontes)
        row["c_status"] = _STATUS.get(c.get("status"), "nada encontrado")
        s = melhor_socio(c.get("socios"))
        if s:
            row["s_nome"] = s.get("nome", "")
            row["s_cargo"] = s.get("cargo", "")
            row["s_email"] = s["email"] + (f" ({', '.join(s['outros'])})" if s.get("outros") else "")
            row["s_status"] = VERIF_TXT.get(verif(s), "")
            row["s_fonte"] = s.get("fonte") or s.get("criterio", "")
            row["s_em"] = "/".join(reversed(str(s.get("em") or c.get("em") or "")[:10].split("-")))
        linhas.append(row)
    larg = {k: min(max(max([len(t)] + [len(str(r.get(k, "") or "")) for r in linhas] + [0]) + 2, 10), 55) for k, t in _COLS}
    wb = P.livro()
    P.tabela(P.aba(wb, "Contatos"), [(t, larg[k], "centro" if k == "uf" else "txt") for k, t in _COLS],
             [[row.get(k, "") if row.get(k) is not None else "" for k, _t in _COLS] for row in linhas], fixas=3)
    P.pagina(P.aba(wb, "Nota"), "Busca de contatos", "Como ler esta planilha", "",
             [("p", "Canais públicos da própria empresa, achados no site dela. Status \"encontrado no site\" quer dizer que o "
                    "endereço estava publicado na página indicada em Fonte."),
              ("p", "E-mail do sócio: \"da sua planilha\" veio da planilha que você importou; \"verificado\" estava publicado "
                    "no site da empresa junto com o nome dele; \"palpite\" foi montado pelo padrão de e-mail da empresa e não "
                    "foi confirmado."),
              ("p", "Confira na fonte antes de usar. Escreva do seu próprio e-mail, em volume pequeno.")], larguras=(120,))
    try:
        P.salvar(wb, out_path)
    except Exception:
        wb.save(out_path)


def _fmt_tel(d: str) -> str:
    d = re.sub(r"\D", "", str(d or ""))
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return d
