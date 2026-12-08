# -*- coding: utf-8 -*-
"""Coleta, SEM IA, a página de portfólio de fundos de PE para a Base de Investidas (scripts/base_investidas.py).

Abre cada endereço num Edge invisível (funciona também em sites feitos com JavaScript), desce a página até o fim para
carregar tudo, e guarda o que serve para montar a lista de investidas:
  - os links que parecem de uma investida (…/portfolio/<empresa>, …/investidas/<empresa>, …);
  - os textos alternativos dos logotipos (muitos sites só mostram o logo da empresa);
  - os títulos e o texto visível da página (cortado);
  - se o endereço for a página inicial, segue o link de "Portfólio"/"Investidas" que achar.
Depois disso, quem organiza (setor, descrição, situação) é o Claude Code na assinatura do usuário, sem API paga, e o
resultado entra na base com: python scripts/base_investidas.py --importar=<pasta ou arquivo>.

Uso (Python com Playwright, o do _toolchain):
  py3127 -I scripts/coletar_portfolio.py --saida=<pasta> "Nome do fundo|https://url1|https://url2" ...
  py3127 -I scripts/coletar_portfolio.py --saida=<pasta> --lista=<urls.json>      {"Fundo": ["url", ...], ...}
  --detalhes=N  abre até N páginas de investida no site do fundo (setor, ano, situação costumam estar lá)
  --sites=N     abre o site de até N investidas (o logo leva ao site da empresa) e guarda título e descrição
  --trecho=N    tamanho do trecho de cada página de investida (padrão 700; menor em fundos enormes)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urljoin, urlparse

LOCAL = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser"
sys.path.insert(0, str(LOCAL / "_toolchain" / "pwlibs"))

# palavras que indicam a página (ou o link) do portfólio, em português, inglês e espanhol
CHAVES = ("portfolio", "portafolio", "portfólio", "investidas", "investimentos", "investments", "companies",
          "our-companies", "empresas", "participadas", "investees", "businesses", "negocios", "holdings")
# só estas marcam o link de UMA investida (…/portfolio/<empresa>); "negocios", "businesses" etc. são menus do site
CHAVES_EMPRESA = ("portfolio", "portafolio", "portfólio", "investidas", "investments", "companies", "our-companies",
                  "empresas", "participadas", "investees")
TEXTO_MAX = 18000


def arg(nome: str, padrao: str = "") -> str:
    for a in sys.argv[1:]:
        if a.startswith(f"--{nome}="):
            return a.split("=", 1)[1]
    return padrao


def slug(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:60] or "fundo"


_JS = r"""() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
                        return s.display !== 'none' && s.visibility !== 'hidden' && (r.width > 0 || r.height > 0); };
  // texto do "cartão" em volta do link (fundo, país, ano, situação costumam estar ali)
  const cartao = (el) => { let e = el;
      for (let i = 0; i < 5 && e.parentElement; i++) { e = e.parentElement; const t = (e.innerText || '').trim();
          if (t.length >= 15) return t.length <= 400 ? t.replace(/\s*\n\s*/g, ' | ') : ''; }
      return ''; };
  const arqImg = (a) => { const i = a.querySelector('img'); if (!i) return '';
      try { return decodeURIComponent(new URL(i.currentSrc || i.src || i.getAttribute('data-src') || '', location.href).pathname.split('/').pop() || ''); } catch (e) { return ''; } };
  const links = [...document.querySelectorAll('a[href]')].map(a => ({
      href: a.href, txt: (a.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 200),
      alt: [...a.querySelectorAll('img[alt]')].map(i => i.alt.trim()).filter(Boolean).join(' / ').slice(0, 160),
      title: (a.getAttribute('title') || a.getAttribute('aria-label') || '').trim().slice(0, 160),
      img: arqImg(a), ctx: cartao(a) }));
  const alts = [...document.querySelectorAll('img[alt]')].map(i => i.alt.trim()).filter(t => t && t.length < 90);
  const tits = [...document.querySelectorAll('h1,h2,h3,h4,h5')].filter(vis).map(h => (h.innerText || '').trim().replace(/\s+/g, ' ')).filter(t => t && t.length < 160);
  // logos sem texto alternativo: o nome do arquivo costuma ser o da empresa (…/uploads/2024/05/vero-logo.png)
  const arq = (u) => { try { return decodeURIComponent(new URL(u, location.href).pathname.split('/').pop() || ''); } catch (e) { return ''; } };
  const imgs = [...document.querySelectorAll('img')].filter(vis).map(i => arq(i.currentSrc || i.src || i.getAttribute('data-src') || ''))
      .concat([...document.querySelectorAll('[style*="background-image"]')].filter(vis)
              .map(e => { const m = (e.getAttribute('style') || '').match(/url\(["']?([^"')]+)/); return m ? arq(m[1]) : ''; }))
      .map(f => f.replace(/\.(png|jpe?g|svg|webp|gif|avif)$/i, '').replace(/[-_]\d{2,4}x\d{2,4}$/, '').replace(/[-_]+/g, ' ').trim())
      .filter(t => t && t.length < 70 && !/^\d+$/.test(t) && !/^(img|image|imagem|logo|icon|banner|bg|background)\s*\d*$/i.test(t));
  return { title: document.title, url: location.href, links, alts, tits, imgs, texto: (document.body ? document.body.innerText : '') };
}"""


def abrir(pg, url: str) -> dict | None:
    try:
        pg.goto(url, wait_until="domcontentloaded", timeout=45000)
        try:
            pg.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        # aviso de cookies: só recusa (nunca aceita); a página costuma estar inteira por baixo do aviso
        for rot in ("Rejeitar", "Recusar", "Reject", "Decline", "Rechazar"):
            try:
                b = pg.get_by_role("button", name=re.compile(rf"^\s*{rot}", re.I))
                if b.count():
                    b.first.click(timeout=1500)
                    break
            except Exception:
                pass
        altura = 0
        for _ in range(25):                                  # desce até o fim (carrega listas preguiçosas)
            pg.mouse.wheel(0, 2500)
            pg.wait_for_timeout(450)
            h = pg.evaluate("() => document.body ? document.body.scrollHeight : 0")
            if h == altura:
                break
            altura = h
        # botões "ver mais"/"load more"
        mais = re.compile(r"^\s*(ver mais|carregar mais|load more|show more|view more|mostrar mais|see more|more)\s*$", re.I)
        for _ in range(int(arg("mais", "8") or 8)):       # fundos grandes: --mais=80 (cada clique traz mais uma leva)
            try:
                b = None
                for cand in (pg.get_by_role("button", name=mais), pg.get_by_role("link", name=mais), pg.get_by_text(mais)):
                    if cand.count() and cand.last.is_visible():
                        b = cand.last
                        break
                if b is None:
                    break
                antes = pg.evaluate("() => document.body.innerText.length")
                b.scroll_into_view_if_needed(timeout=2000)
                b.click(timeout=3000)
                pg.wait_for_timeout(1500)
                if pg.evaluate("() => document.body.innerText.length") <= antes:   # não trouxe nada novo: acabou
                    break
            except Exception:
                break
        d = pg.evaluate(_JS)
        # abas/filtros ("Todas", "Portfólio atual", "Realizadas"…): clica em cada uma e soma o que aparecer
        aqui = pg.url
        try:
            abas = pg.get_by_text(_ABAS)
            for i in range(min(abas.count(), 8)):
                try:
                    a = abas.nth(i)
                    if not a.is_visible():
                        continue
                    a.click(timeout=2000)
                    pg.wait_for_timeout(1500)
                    if pg.url.split("#")[0] != aqui.split("#")[0]:       # virou outra página: volta
                        pg.goto(aqui, wait_until="domcontentloaded", timeout=30000)
                        pg.wait_for_timeout(1500)
                        continue
                    for _ in range(6):
                        pg.mouse.wheel(0, 2500)
                        pg.wait_for_timeout(350)
                    _soma(d, pg.evaluate(_JS))
                except Exception:
                    continue
        except Exception:
            pass
        return d
    except Exception as e:  # noqa: BLE001
        print(f"   não abriu {url}: {e}", flush=True)
        return None


_ABAS = re.compile(r"^\s*(todas|todos|all|ver todos|ver todas|view all|see all|show all|current portfolio|current|"
                   r"portf[oó]lio atual|atuais|ativas|ativos|realizad[oa]s|desinvestid[oa]s|exited|realized|past|"
                   r"past investments|former|hist[oó]rico|fund [ivx]+|fundo [ivx]+|fondo [ivx]+|fund \d|fundo \d|fondo \d)\s*$", re.I)


def _soma(d: dict, n: dict) -> None:
    """Junta à coleta o que apareceu depois de um clique (sem repetir)."""
    vistos = {(l["href"], l["txt"], l["alt"]) for l in d["links"]}
    d["links"] += [l for l in n["links"] if (l["href"], l["txt"], l["alt"]) not in vistos]
    d["alts"] = list(dict.fromkeys(d["alts"] + n["alts"]))
    d["imgs"] = list(dict.fromkeys(d.get("imgs", []) + n.get("imgs", [])))
    d["tits"] = list(dict.fromkeys(d["tits"] + n["tits"]))
    if n["texto"] and n["texto"] not in d["texto"]:
        novo = [x for x in n["texto"].splitlines() if x.strip() and x not in d["texto"]]
        if novo:
            d["texto"] += "\n[depois do clique numa aba]\n" + "\n".join(novo)


def detalhes(pg, d: dict, n_max: int) -> list[dict]:
    """Abre as páginas de cada investida (no site do fundo) e guarda um trecho: setor, ano, situação costumam estar lá."""
    out = []
    for e in [x for x in links_de_empresa(d) if _mesmo_site(x["href"], d["url"])][:n_max]:
        try:
            pg.goto(e["href"], wait_until="domcontentloaded", timeout=30000)
            try:
                pg.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            t = pg.evaluate("() => (document.querySelector('main') || document.body).innerText")
            t = re.sub(r"\s*\n\s*", " | ", t or "").strip()
            nome = (e["alt"] or e["txt"]).split("/")[0].replace("MAIS INFORMAÇÕES", "").strip()
            k = t.lower().find(nome.lower()[:12]) if nome else -1
            out.append({"href": e["href"], "nome": nome, "trecho": t[max(k, 0):max(k, 0) + int(arg("trecho", "700") or 700)]})
        except Exception:
            continue
    return out


# sites que nunca são de uma investida (redes sociais, selos, ferramentas do próprio site)
_NAO_EMPRESA = re.compile(r"linkedin|twitter|x\.com|facebook|instagram|youtube|vimeo|spotify|whatsapp|wa\.me|tiktok|google\.|"
                          r"apple\.com|cookieyes|onetrust|anbima|unpri|bcorporation|cloudflare|wordpress|wix\.com|"
                          r"altareturn|intralinks|dealcloud|efront|maps\.|goo\.gl|bit\.ly|mailto:|tel:|javascript:", re.I)


def externos(d: dict) -> list[dict]:
    """Links para o site de cada investida (o logo da empresa no portfólio leva ao site dela): um por domínio."""
    out, vistos = [], set()
    for l in d["links"]:
        h = l["href"]
        if not h.startswith("http") or _mesmo_site(h, d["url"]) or _NAO_EMPRESA.search(h):
            continue
        if not (l.get("img") or l["alt"]) and len(l["txt"]) > 60:        # link de texto comprido: notícia, não logo
            continue
        dom = urlparse(h).netloc.lower().removeprefix("www.")
        if dom in vistos:
            continue
        vistos.add(dom)
        out.append({"href": h, "dominio": dom, "logo": l["alt"] or l.get("img", ""), "txt": l["txt"], "ctx": l.get("ctx", "")})
    return out


def sites(pg, d: dict, n_max: int) -> list[dict]:
    """Abre a página inicial de cada investida e guarda o título e a descrição que a própria empresa publica."""
    out = []
    for e in externos(d)[:n_max]:
        r = dict(e)
        try:
            pg.goto(e["href"], wait_until="domcontentloaded", timeout=25000)
            pg.wait_for_timeout(1200)
            info = pg.evaluate("""() => { const m = (s) => { const x = document.querySelector(s); return x ? (x.content || '').trim() : ''; };
                return { t: document.title || '', d: m('meta[name="description"]') || m('meta[property="og:description"]'),
                         h: ((document.querySelector('h1') || {}).innerText || '').trim().slice(0, 160) }; }""")
            r.update({"titulo": info["t"][:160], "desc": info["d"][:400], "h1": info["h"]})
        except Exception:
            r.update({"titulo": "", "desc": "", "h1": "", "erro": "não abriu"})
        out.append(r)
    return out


def _mesmo_site(a: str, b: str) -> bool:
    ha, hb = urlparse(a).netloc.lower().removeprefix("www."), urlparse(b).netloc.lower().removeprefix("www.")
    return ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha)


def links_de_empresa(d: dict) -> list[dict]:
    """Links que parecem de uma investida: …/<chave>/<algo> no mesmo site, ou com logo (alt) dentro."""
    out, vistos = [], set()
    base = d["url"]
    for l in d["links"]:
        h = l["href"].split("#")[0]
        if not h.startswith("http"):
            continue
        p = urlparse(h).path.lower().rstrip("/")
        partes = [x for x in p.split("/") if x]
        interno = _mesmo_site(h, base)
        tem_chave = any(any(c in x for c in CHAVES_EMPRESA) for x in partes[:-1]) and len(partes) >= 2
        externo_com_logo = (not interno) and bool(l["alt"])
        if (interno and tem_chave) or externo_com_logo:
            k = (h, l["txt"], l["alt"])
            if k not in vistos and h.rstrip("/") != base.rstrip("/"):
                vistos.add(k)
                out.append({"href": h, "txt": l["txt"], "alt": l["alt"], "title": l["title"]})
    return out


def link_do_portfolio(d: dict) -> list[str]:
    """Na página inicial: os links do menu que levam ao portfólio."""
    achados = []
    for l in d["links"]:
        h = l["href"].split("#")[0]
        rot = (l["txt"] + " " + l["title"]).lower()
        p = urlparse(h).path.lower()
        if h.startswith("http") and _mesmo_site(h, d["url"]) and (
                any(c in p for c in CHAVES) or re.search(r"portf[oó]lio|investidas|empresas investidas|our companies|portafolio", rot)):
            if h.rstrip("/") not in [x.rstrip("/") for x in achados] and h.rstrip("/") != d["url"].rstrip("/"):
                achados.append(h)
    # o mais curto primeiro (geralmente a página-índice do portfólio, não a de uma empresa)
    return sorted(achados, key=lambda u: (len(urlparse(u).path.strip("/").split("/")), len(u)))[:3]


def compacto(nome: str, paginas: list[dict]) -> str:
    """Texto curto para quem vai organizar (o Claude Code): links de empresa, logos, títulos e texto da página."""
    linhas = [f"FUNDO: {nome}"]
    for d in paginas:
        linhas.append(f"\n=== PÁGINA: {d['url']}  ({d['title']})")
        emp = links_de_empresa(d)
        if emp:
            linhas.append(f"-- links que parecem de investidas ({len(emp)}):")
            for e in emp:
                linhas.append(f"   {e['txt'] or e['title'] or '-'} | logo: {e['alt'] or '-'} | {e['href']}")
        alts = list(dict.fromkeys(a for a in d["alts"] if not re.search(r"logo (do|da)? ?(site|header|footer)|^logo$|icon|seta|arrow", a, re.I)))
        if alts:
            linhas.append(f"-- textos de logos/imagens ({len(alts)}): " + " ; ".join(alts[:400]))
        ja = {slug(x) for x in alts}
        imgs = [x for x in dict.fromkeys(d.get("imgs") or []) if slug(x) not in ja]
        if imgs:
            linhas.append(f"-- nomes de arquivo das imagens ({len(imgs)}): " + " ; ".join(imgs[:400]))
        tits = list(dict.fromkeys(d["tits"]))
        if tits:
            linhas.append(f"-- títulos ({len(tits)}): " + " ; ".join(tits[:300]))
        det = d.get("detalhes") or []
        if det:
            linhas.append(f"-- páginas de cada investida ({len(det)}), trecho:")
            for x in det:
                linhas.append(f"   [{x['nome']}] {x['href']} :: {x['trecho']}")
        sit = d.get("sites") or []
        if sit:
            linhas.append(f"-- investidas pelo site de cada uma ({len(sit)}): domínio | cartão no portfólio | logo | título do site :: descrição do site")
            for x in sit:
                linhas.append(f"   {x['dominio']} | {x['ctx'][:220] or '-'} | {x['logo'][:60] or '-'} | "
                              f"{x.get('titulo') or x.get('h1') or '-'} :: {x.get('desc') or x.get('erro') or '-'}")
        elif arg("cartoes"):                     # sem abrir os sites: só o cartão de cada investida (já basta em sites bons)
            ext = [x for x in externos(d) if x["ctx"]]
            if len(ext) >= 3:
                sit = ext
                linhas.append(f"-- investidas pelo cartão no portfólio ({len(ext)}): domínio | cartão | logo")
                for x in ext:
                    linhas.append(f"   {x['dominio']} | {x['ctx'][:300]} | {x['logo'][:60] or '-'}")
        t = re.sub(r"\n\s*\n+", "\n", d["texto"]).strip()
        lim = TEXTO_MAX if (emp or alts or imgs or len(paginas) == 1) else 1500          # página inicial: só o começo
        if det or sit:
            lim = min(lim, 3000)                                                  # o trecho de cada investida já basta
        linhas.append(f"-- texto visível ({len(t)} caracteres{', cortado' if len(t) > lim else ''}):\n{t[:lim]}")
    return "\n".join(linhas)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    from playwright.sync_api import sync_playwright
    saida = Path(arg("saida") or (LOCAL / "pe_src" / "coleta"))
    saida.mkdir(parents=True, exist_ok=True)
    pedidos: dict[str, list[str]] = {}
    if arg("lista"):
        pedidos.update(json.loads(Path(arg("lista")).read_text(encoding="utf-8")))
    for a in sys.argv[1:]:
        if not a.startswith("--"):
            nome, *urls = [x.strip() for x in a.split("|")]
            pedidos[nome] = urls
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        ctx = nav.new_context(viewport={"width": 1440, "height": 1000}, locale="pt-BR",
                              user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                         "Chrome/131.0 Safari/537.36 Edg/131.0")
        for nome, urls in pedidos.items():
            print(f"{nome}:", flush=True)
            pg = ctx.new_page()
            paginas, abertas = [], set()
            fila = list(urls)
            while fila and len(paginas) < 6:
                u = fila.pop(0)
                if u.rstrip("/") in abertas:
                    continue
                abertas.add(u.rstrip("/"))
                d = abrir(pg, u)
                if not d:
                    continue
                paginas.append(d)
                emp = links_de_empresa(d)
                print(f"   {d['url']}  · {len(emp)} links de investida · {len(d['alts'])} logos · {len(d['texto'])} caracteres", flush=True)
                if len(emp) < 3 and len(paginas) == 1 and len(urls) == 1:      # parece a página inicial: segue o menu
                    fila += [x for x in link_do_portfolio(d) if x.rstrip("/") not in abertas]
            n_det = int(arg("detalhes", "0") or 0)
            if n_det:
                for d in paginas:
                    if len([x for x in links_de_empresa(d) if _mesmo_site(x["href"], d["url"])]) >= 3:
                        d["detalhes"] = detalhes(pg, d, n_det)
                        print(f"   {len(d['detalhes'])} página(s) de investida lidas", flush=True)
            n_sit = int(arg("sites", "0") or 0)
            if n_sit:
                for d in paginas:
                    if len(externos(d)) >= 3:
                        d["sites"] = sites(pg, d, n_sit)
                        print(f"   {len(d['sites'])} site(s) de investida lidos", flush=True)
            pg.close()
            if not paginas:
                print("   nada coletado", flush=True)
                continue
            arq = saida / slug(nome)
            (arq.with_suffix(".json")).write_text(json.dumps({"fundo": nome, "coletado_em": time.strftime("%Y-%m-%d"),
                                                               "paginas": paginas}, ensure_ascii=False), encoding="utf-8")
            (arq.with_suffix(".txt")).write_text(compacto(nome, paginas), encoding="utf-8")
            print(f"   → {arq.with_suffix('.txt')}", flush=True)
        nav.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
