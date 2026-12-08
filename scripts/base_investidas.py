# -*- coding: utf-8 -*-
"""Base de Investidas PE → R2 (pe/atual.json.gz), lida pelo app na aba Investidas PE e na Análise.

Como fica barato (dez/2026):
- Cada fundo é montado UMA vez, com o modelo mais barato do servidor (tipo "pebase": Sonnet, esforço baixo, até
  6 páginas, teto de US$ 0,80 por fundo) e só a lista do portfólio, com a fonte de cada linha. As teses (a parte
  cara) continuam na pesquisa com IA do cliente, que também alimenta a base.
- Depois, só refaz o fundo cuja página de portfólio mudou: o script baixa a página (HTTP comum, sem IA) e compara
  com a da última vez. Página que não muda (ou que só abre com JavaScript) é refeita a cada --idade-max dias.
- As pesquisas dos clientes chegam ao servidor como cópia (sem o nome de quem pesquisou). --juntar-copias confere
  cada linha abrindo a fonte (sem IA) e só junta a que a página confirma.

SEM CUSTO (o caminho escolhido em 07/12/2026, sem API paga):
  1) <py3127> -I scripts/coletar_portfolio.py --detalhes=60 "Fundo|https://site/portfolio" ...   (Edge invisível, sem IA)
  2) o Claude Code, na assinatura do usuário, lê pe_src/coleta/*.txt e grava server/pe_base/organizado/<fundo>.json
  3) python scripts/base_investidas.py --importar=server/pe_base/organizado --sem-enviar        (troca o fundo inteiro)

Uso:
  python scripts/base_investidas.py --teste                     sem IA e sem envio: dados fictícios, confere o caminho todo
  python scripts/base_investidas.py --fundos="KKR,EQT" --sem-enviar   monta só estes fundos (IA)
  python scripts/base_investidas.py --todos --limite=40          até 40 fundos que ainda não estão na base (IA)
  python scripts/base_investidas.py --atualizar                  só os fundos cujo portfólio mudou (IA só para eles)
  python scripts/base_investidas.py --juntar-copias              junta as pesquisas dos clientes conferidas (sem IA)
  python scripts/base_investidas.py --publicar                   só envia a base já montada

Custo: no máximo US$ 0,80 por fundo (teto do servidor); o esperado é US$ 0,30 a 0,60. O servidor ainda limita o
tipo "pebase" a US$ 150 no mês (teto_mes_usd), fora do teto dos clientes.
Requer: a licença deste computador na variável PEBASE_KEYS do servidor; wrangler logado (para enviar)."""
from __future__ import annotations

import contextlib
import datetime as _dt
import gzip
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BUCKET = "sf-analyser-dados"
WRANGLER = os.environ.get("WRANGLER") or str(Path(os.environ.get("LOCALAPPDATA", "")) / "BatisAnalyser" / "_toolchain" / "wr" / "node_modules" / ".bin" / "wrangler.cmd")
NODE_DIR = os.environ.get("NODE_DIR", r"C:\nodert\node-v22.14.0-win-x64")
ENV = {**os.environ, "PATH": NODE_DIR + os.pathsep + os.environ.get("PATH", "")}
UA = {"User-Agent": "Mozilla/5.0 (MergeDesk; +https://mergedesk.com.br)"}
USD_MAX_POR_FUNDO = 0.80


def arg(nome: str, padrao: str = "") -> str:
    for a in sys.argv[1:]:
        if a.startswith(f"--{nome}="):
            return a.split("=", 1)[1]
    return padrao


def flag(nome: str) -> bool:
    return f"--{nome}" in sys.argv


TESTE = flag("teste")
SRC = Path(arg("dir")) if arg("dir") else (Path(tempfile.mkdtemp(prefix="pebase_teste_")) if TESTE else
                                           Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser" / "pe_src")
SRC.mkdir(parents=True, exist_ok=True)
EST, BASE, OUT = SRC / "estado.json", SRC / "base.json", SRC / "pe_atual.json.gz"


def log(m: str) -> None:
    print(f"[{_dt.datetime.now():%H:%M:%S}] {m}", flush=True)


def ler(p: Path, padrao):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return padrao


def gravar(p: Path, obj) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


# --------------------------------------------------------------------------- página de portfólio (sem IA)
def baixar(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(3_000_000).decode("utf-8", "replace")


def texto_da_pagina(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def assinatura(url: str) -> str:
    """Hash do texto visível da página de portfólio ("" se não abriu)."""
    try:
        return hashlib.sha256(texto_da_pagina(baixar(url)).encode("utf-8")).hexdigest()[:16]
    except Exception:
        return ""


# --------------------------------------------------------------------------- IA (um fundo por vez)
def prompt_fundo(fundo: dict, setores: list[str], data: str, url: str = "") -> str:
    ex = json.dumps({"portfolio_url": "URL da página de portfólio oficial que você abriu", "deals": [{
        "investida": "nome da empresa", "descricao": "1 frase em português sobre o que a empresa faz",
        "setor": "EXATAMENTE um dos setores da lista", "subsetor": "curto e específico, em português (ex.: 'Software de gestão para clínicas')",
        "pais": "país da sede da investida", "papel": "plataforma | add-on | investimento isolado | n/d",
        "plataforma": "se for add-on: a investida principal; senão null", "data_aquisicao": "AAAA ou MM/AAAA se a página mostrar; senão null",
        "status": "Ativo no portfólio | Exited | IPO", "data_exit": "AAAA se houve saída e a página mostrar; senão null",
        "site": "site da investida se a página mostrar; senão null", "fonte": "URL da página onde você leu esta linha"}]},
        ensure_ascii=False, indent=2)
    dica = f"\nPágina de portfólio conhecida (comece por ela): {url}\n" if url else ""
    return f"""Você monta a Base de Investidas PE do MergeDesk. Data: {data}. Escreva em português do Brasil.

FUNDO: {fundo['name']} ({fundo.get('type', 'PE')}, foco: {fundo.get('region', 'n/d')}){dica}
TAREFA: liste TODAS as empresas do portfólio deste fundo, atuais e vendidas nos últimos 10 anos, a partir da página de
portfólio OFICIAL do fundo. Abra a página com web_fetch; se houver abas ou filtros ("realizadas", "exited", "current"),
páginas seguintes ou uma página por setor, abra também. NÃO pesquise cada empresa: use o que a página de portfólio mostra.
Use web_search só para achar a página de portfólio ou, se ela não abrir, uma lista pública do portfólio (comunicado ou
relatório anual do próprio fundo).

Setores (use EXATAMENTE um destes no campo "setor"): {", ".join(setores)}.

REGRAS:
- Não invente empresas, datas nem sites. Só o que a página (ou a fonte citada) mostra.
- "fonte" é sempre a URL da página aberta onde a empresa aparece. Sem data na página: null (não estime).
- Fundos de fundos, co-investimentos minoritários pequenos e créditos não entram; só investidas de private equity.

ORÇAMENTO: até 6 buscas/aberturas de página.

Use Write UMA vez para salvar 'portfolio.json' com APENAS um JSON válido neste formato:
{ex}
Depois de escrever 'portfolio.json', ENCERRE."""


class _Prog:
    def stage(self, label, pct=0, cap=0, detail=""):
        pass

    def note(self, d=""):
        pass

    def finish(self):
        pass


def _json(txt: str | None):
    if not txt:
        return None
    try:
        return json.loads(txt)
    except Exception:
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            return json.loads(m.group(0)) if m else None
        except Exception:
            return None


def montar_fundo(fundo: dict, url: str = "") -> tuple[str, list[dict]]:
    """(url do portfólio, linhas limpas) de um fundo, pela IA do servidor (tipo "pebase")."""
    from app import ai, pe_base
    data = _dt.date.today().strftime("%d/%m/%Y")
    with tempfile.TemporaryDirectory(prefix="pebase_") as wd:
        with ai.session("pebase"):
            txt, last, _n = ai.engine_run(wd, prompt_fundo(fundo, pe_base.SETORES, data, url), "portfolio.json", _Prog(),
                                          timeout=900, write_label="Consolidando…", effort="low")
    d = _json(txt) or _json(last) or {}
    linhas = []
    for x in (d.get("deals") or []):
        if isinstance(x, dict):
            x = {**x, "sponsor": fundo["name"]}
            if x.get("investida"):
                lin = pe_base.limpa_deal(x)
                if lin:
                    linhas.append(lin)
    return pe_base._http(d.get("portfolio_url")) or url, linhas


# --------------------------------------------------------------------------- modo de teste (sem IA, sem rede)
@contextlib.contextmanager
def _modo_teste():
    """Troca a IA e a página por respostas fictícias: confere o caminho todo sem gastar nada."""
    from app import ai
    chamadas = {"ia": 0}

    @contextlib.contextmanager
    def sessao(kind):
        assert kind == "pebase"
        yield None

    def motor(wd, prompt, fname, prog, **kw):
        chamadas["ia"] += 1
        nome = re.search(r"FUNDO: (.+?) \(", prompt).group(1)
        deals = [{"investida": f"Empresa Fictícia {i} ({nome})", "descricao": "Empresa fictícia de teste.",
                  "setor": ["Saúde", "Indústria", "Tecnologia e software"][i % 3], "subsetor": "Teste",
                  "status": "Ativo no portfólio", "fonte": f"https://exemplo.invalid/{i}"} for i in range(3)]
        return json.dumps({"portfolio_url": "https://exemplo.invalid/portfolio", "deals": deals}), "", 1

    velhos = (ai.session, ai.engine_run, globals()["assinatura"])
    ai.session, ai.engine_run = sessao, motor
    globals()["assinatura"] = lambda url: "mesma-pagina"
    try:
        yield chamadas
    finally:
        ai.session, ai.engine_run, globals()["assinatura"] = velhos


# --------------------------------------------------------------------------- cópias dos clientes (sem IA)
def _confirma(url: str, nome: str, cache: dict) -> bool:
    """A página da fonte cita a empresa? (abre a página, sem IA)."""
    from app import pe_base
    if not url:
        return False
    if url not in cache:
        try:
            cache[url] = pe_base._plain(texto_da_pagina(baixar(url, timeout=15)))
        except Exception:
            cache[url] = ""
    alvo = pe_base._plain(re.sub(r"\(.*?\)", " ", nome)).strip()
    palavras = [w for w in re.findall(r"[a-z0-9]{3,}", alvo)][:3]
    return bool(cache[url]) and bool(palavras) and all(w in cache[url] for w in palavras)


def juntar_copias(base: dict) -> int:
    from app import pe_base
    from app.rfb_download import _get
    hoje = _dt.date.today()
    meses = {hoje.strftime("%Y-%m"), (hoje.replace(day=1) - _dt.timedelta(days=1)).strftime("%Y-%m")}
    itens = []
    for mes in sorted(meses):
        cursor = ""
        while True:
            try:
                with _get(f"/v1/pebase/contrib?mes={mes}" + (f"&cursor={cursor}" if cursor else ""), timeout=60) as r:
                    d = json.loads(r.read())
            except Exception as e:  # noqa: BLE001
                log(f"cópias de {mes}: não deu para ler ({e})")
                break
            itens += d.get("itens") or []
            cursor = d.get("cursor") or ""
            if not cursor:
                break
    vistos = set(base.get("copias_lidas") or [])
    by = {pe_base._chave(x): x for x in base["deals"]}
    cache, novos = {}, 0
    for it in itens:
        if it.get("id") in vistos:
            continue
        for x in it.get("deals") or []:
            lin = pe_base.limpa_deal(x)
            if not lin or lin["estimado"] or pe_base._chave(lin) in by:
                continue
            if _confirma(lin["fonte"], lin["investida"], cache):
                lin["conferido_em"] = hoje.isoformat()
                by[pe_base._chave(lin)] = lin
                novos += 1
        for t in it.get("teses") or []:
            if isinstance(t, dict) and t.get("plataforma"):
                fontes = [i.get("fonte") for f in (t.get("fases") or []) for i in (f.get("itens") or []) if isinstance(i, dict)]
                if any(_confirma(u, t["plataforma"], cache) for u in fontes[:4] if u):
                    base.setdefault("teses", []).append({**t, "conferida_em": hoje.isoformat()})
        vistos.add(it.get("id"))
    base["deals"] = list(by.values())
    base["copias_lidas"] = sorted(vistos)[-5000:]
    log(f"cópias dos clientes: {len(itens)} lidas, {novos} linha(s) nova(s) conferidas")
    return novos


# --------------------------------------------------------------------------- sem IA paga
def importar(base: dict, estado: dict, cat: dict, origem: Path) -> int:
    """Junta à base os fundos organizados sem API paga (server/pe_base/organizado/*.json).

    Formato de cada arquivo: {"fundo", "portfolio_url", "coletado_em", "deals": [{investida, descricao, setor, subsetor,
    pais, papel, status, data_aquisicao, data_exit, site, fonte}]}. Linha sem fonte (URL) entra como estimativa.
    O fundo inteiro é trocado pela versão nova (as linhas antigas dele saem)."""
    from app import pe_base
    arquivos = sorted(origem.glob("*.json")) if origem.is_dir() else [origem]
    total = 0
    for f in arquivos:
        d = ler(f, None)
        if not isinstance(d, dict) or not d.get("fundo") or not isinstance(d.get("deals"), list):
            log(f"{f.name}: formato inválido, ignorado")
            continue
        n = next((k for k in cat if k.lower() == d["fundo"].strip().lower()), d["fundo"].strip())
        linhas = [x for x in (pe_base.limpa_deal({**r, "sponsor": n}) for r in d["deals"] if isinstance(r, dict)) if x]
        if not linhas:
            log(f"{f.name}: nenhuma linha válida, ignorado")
            continue
        url = pe_base._http(d.get("portfolio_url"))
        quando = str(d.get("coletado_em") or _dt.date.today().isoformat())[:10]
        base["deals"] = [x for x in base["deals"] if x["sponsor"] != n] + linhas
        info = cat.get(n, {})
        base["fundos"][n] = {"tipo": info.get("type", "PE"), "regiao": info.get("region", "n/d"), "portfolio": url,
                             "atualizado": quando, "n": len(linhas)}
        estado[n] = {"portfolio": url, "hash": assinatura(url) if url and not TESTE else "", "atualizado": quando,
                     "n": len(linhas), "origem": "sem-ia"}
        total += len(linhas)
        log(f"{n}: {len(linhas)} investidas ({sum(1 for x in linhas if x['estimado'])} sem fonte)")
    gravar(EST, estado)
    gravar(BASE, base)
    return total


# --------------------------------------------------------------------------- base e publicação
def escrever(base: dict) -> Path:
    from app import pe_base
    base["versao"] = _dt.date.today().isoformat()
    base["gerada_em"] = _dt.datetime.now().isoformat(timespec="seconds")
    pub = {k: base[k] for k in ("versao", "gerada_em", "fundos", "deals", "teses")}
    pub["setores"] = pe_base.SETORES
    raw = json.dumps(pub, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    OUT.write_bytes(gzip.compress(raw, 9))
    log(f"base: {len(pub['deals'])} investidas de {len(pub['fundos'])} fundos, {len(pub['teses'])} teses · "
        f"{OUT.stat().st_size / 1024:.0f} KB em {OUT}")
    return OUT


def publicar(out: Path) -> None:
    subprocess.run([WRANGLER, "r2", "object", "put", f"{BUCKET}/pe/atual.json.gz", "--file", str(out),
                    "--content-type", "application/gzip", "--remote"],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
                   cwd=str(ROOT / "server" / "license-worker"), env=ENV)
    log("enviada para o R2: pe/atual.json.gz")


def main() -> None:
    from app import pe_deals
    cat = {f["name"]: f for f in pe_deals.FUND_CATALOG}
    estado = ler(EST, {})
    base = ler(BASE, {"fundos": {}, "deals": [], "teses": []})
    enviar = not flag("sem-enviar") and not TESTE

    if flag("publicar"):
        publicar(escrever(base))
        return

    if arg("importar"):                     # sem IA paga: coletar_portfolio.py + organizado pelo Claude Code
        importar(base, estado, cat, Path(arg("importar")))
        out = escrever(base)
        if enviar:
            publicar(out)
        else:
            log("não enviada (--sem-enviar). Para publicar: python scripts/base_investidas.py --publicar")
        return

    with (_modo_teste() if TESTE else contextlib.nullcontext()) as teste:
        alvo: list[str] = []
        if arg("fundos"):
            for n in [x.strip() for x in arg("fundos").split(",") if x.strip()]:
                hit = next((k for k in cat if k.lower() == n.lower()), None)
                if not hit:
                    sys.exit(f"Fundo fora do catálogo: {n}")
                alvo.append(hit)
        elif flag("todos") or TESTE:
            alvo = [n for n in cat if n not in base["fundos"]]
        if flag("atualizar") or TESTE:
            idade_max = int(arg("idade-max", "120"))
            for n, st in estado.items():
                if n not in cat or n in alvo or not st.get("portfolio"):
                    continue
                dias = (_dt.date.today() - _dt.date.fromisoformat(st.get("atualizado", "2000-01-01"))).days
                h = assinatura(st["portfolio"])
                if (h and h != st.get("hash")) or dias >= idade_max:
                    alvo.append(n)
        limite = int(arg("limite", "3" if TESTE else "25"))
        alvo = alvo[:limite]
        if alvo:
            log(f"{len(alvo)} fundo(s) com IA · custo máximo US$ {len(alvo) * USD_MAX_POR_FUNDO:.2f} "
                f"(esperado US$ {len(alvo) * 0.3:.2f} a {len(alvo) * 0.6:.2f})")
        for i, n in enumerate(alvo, 1):
            st = estado.get(n, {})
            try:
                url, linhas = montar_fundo(cat[n], st.get("portfolio", ""))
            except Exception as e:  # noqa: BLE001 — um fundo que falha não para os outros
                log(f"{i}/{len(alvo)} {n}: falhou ({e})")
                continue
            if not linhas:
                log(f"{i}/{len(alvo)} {n}: nenhuma investida (mantida a versão anterior)")
                continue
            base["deals"] = [d for d in base["deals"] if d["sponsor"] != n] + linhas
            hoje = _dt.date.today().isoformat()
            base["fundos"][n] = {"tipo": cat[n]["type"], "regiao": cat[n]["region"], "portfolio": url, "atualizado": hoje,
                                 "n": len(linhas)}
            estado[n] = {"portfolio": url, "hash": assinatura(url) if url else "", "atualizado": hoje, "n": len(linhas)}
            gravar(EST, estado)
            gravar(BASE, base)
            log(f"{i}/{len(alvo)} {n}: {len(linhas)} investidas")
            time.sleep(0 if TESTE else 3)
        if flag("juntar-copias") and not TESTE:
            juntar_copias(base)
            gravar(BASE, base)
        out = escrever(base)
        if TESTE:
            from app import pe_base
            b = json.loads(gzip.decompress(out.read_bytes()))
            assert len(b["deals"]) == 3 * len(alvo) and all(d["sponsor"] in cat for d in b["deals"])
            assert {d["setor"] for d in b["deals"]} <= set(pe_base.SETORES)
            log(f"teste ok: {teste['ia']} chamada(s) simulada(s), nada enviado · pasta {SRC}")
            return
    if enviar:
        publicar(out)
    else:
        log("não enviada (--sem-enviar). Para publicar: python scripts/base_investidas.py --publicar")


if __name__ == "__main__":
    main()
