"""Base de apoio da aba Transações, baixada do servidor do MergeDesk (scripts/publicar_base_transacoes.py).

- Fatos relevantes de M&A da CVM: listadas que compram ou vendem empresas divulgam a operação, muitas vezes
  com preço, receita, EBITDA e assessor. O app escolhe os do setor da empresa-alvo e a IA lê os que servem.
- Múltiplos das empresas listadas (CVM + cotação da B3): a IA só escolhe as comparáveis; os números vêm daqui.
- Damodaran: EV/EBITDA e EV/Receita médios por setor (mercados emergentes e global).

A base fica em <dados>/tx/base.json.gz e é renovada a cada 7 dias. Sem internet, usa a última baixada."""
from __future__ import annotations

import gzip
import json
import re
import statistics
import time
import unicodedata

from . import config

TX_DIR = config.DATA_DIR / "tx"
_FILE = "base.json.gz"
_TTL = 7 * 86400
_mem = {"t": 0.0, "b": None}


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def load() -> dict | None:
    if _mem["b"] is not None and time.time() - _mem["t"] < 3600:
        return _mem["b"]
    p = TX_DIR / _FILE
    raw = None
    if not p.exists() or time.time() - p.stat().st_mtime > _TTL:
        try:
            from .rfb_download import _get
            with _get("/v1/txbase", timeout=40) as r:
                raw = r.read()
            gzip.decompress(raw)                              # confere antes de gravar
            TX_DIR.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
        except Exception:
            raw = None
    if raw is None and p.exists():
        raw = p.read_bytes()
    if raw is None:
        return None
    try:
        b = json.loads(gzip.decompress(raw))
    except Exception:
        return None
    _mem.update(t=time.time(), b=b)
    return b


# Divisão do CNAE (2 dígitos) → setores da CVM em que procurar pares listados e fatos relevantes.
_CNAE_CVM = [
    ((1, 3), ["agricultura", "alimentos"]), ((5, 9), ["extracao mineral", "petroleo e gas"]),
    ((10, 11), ["alimentos", "bebidas e fumo"]), ((12, 12), ["bebidas e fumo"]), ((13, 15), ["textil e vestuario"]),
    ((16, 18), ["papel e celulose"]), ((19, 19), ["petroleo e gas"]), ((20, 20), ["quimica", "petroquimicos"]),
    ((21, 21), ["farmaceutico"]), ((22, 22), ["petroquimicos e borracha"]), ((23, 23), ["construcao civil"]),
    ((24, 25), ["metalurgia e siderurgia"]), ((26, 26), ["comunicacao e informatica", "maquinas, equipamentos"]),
    ((27, 30), ["maquinas, equipamentos"]), ((31, 33), ["maquinas, equipamentos", "construcao civil"]),
    ((35, 35), ["energia eletrica"]), ((36, 39), ["saneamento"]), ((41, 43), ["construcao civil"]),
    ((45, 47), ["comercio"]), ((49, 53), ["transporte e logistica"]), ((55, 56), ["hospedagem e turismo"]),
    ((58, 60), ["comunicacao e informatica"]), ((61, 61), ["telecomunicacoes"]), ((62, 63), ["comunicacao e informatica"]),
    ((64, 66), ["bancos", "intermediacao financeira", "seguradoras"]), ((68, 68), ["construcao civil"]),
    ((77, 77), ["transporte e logistica", "maquinas, equipamentos"]), ((85, 85), ["educacao"]),
    ((86, 88), ["servicos medicos", "farmaceutico"]), ((90, 93), ["brinquedos e lazer", "hospedagem e turismo"]),
]
_STOP = set("""atividade atividades servico servicos comercio fabricacao outros outras produtos produto
especificados anteriormente nao varejista atacadista exceto empresa empresas industria geral para
como pelo pela sobre entre equipamentos material materiais artigos""".split())


def _sectors(cnae: str) -> list[str]:
    m = re.match(r"\D*(\d{2})", str(cnae or ""))
    if not m:
        return []
    div = int(m.group(1))
    return [k for (a, b), ks in _CNAE_CVM if a <= div <= b for k in ks]


def _words(*texts: str) -> set[str]:
    out = set()
    for t in texts:
        for w in re.findall(r"[a-z]{5,}", _plain(t)):
            if w not in _STOP:
                out.add(w)
    return out


def select(base: dict, cnae: str, desc: str, setor: str = "") -> dict:
    """Recorte da base para a empresa-alvo: fatos relevantes candidatos, listadas do setor e setores do Damodaran."""
    secs = _sectors(cnae)
    words = _words(desc, setor)

    def sec_ok(s: str) -> bool:
        ps = _plain(s)
        return any(k in ps for k in secs)

    fat = []
    for f in base.get("fatos", []):
        hits = sum(1 for w in words if w in _plain(f.get("assunto", "")))
        score = (2 if secs and sec_ok(f.get("setor", "")) else 0) + hits
        if score:
            fat.append((score, f["d"], f))
    fat.sort(key=lambda x: (x[0], x[1]), reverse=True)
    fatos = [f for _, _, f in fat[:45]]

    lst = [x for x in base.get("listadas", []) if secs and sec_ok(x.get("setor", ""))]
    if len(lst) < 2:                                       # setor sem listadas: a IA escolhe entre todas
        lst = base.get("listadas", [])
    return {"fatos": fatos, "listadas": lst, "damodaran": base.get("damodaran", {}),
            "cotacao": base.get("cotacao", ""), "setores_cvm": secs}


def prompt_block(sel: dict) -> str:
    L = ["FONTES OFICIAIS JÁ SELECIONADAS PELO APP (use antes da busca livre)"]
    if sel["fatos"]:
        L.append("\nA) FATOS RELEVANTES DA CVM sobre compras e vendas de empresas (listadas são obrigadas a "
                 "divulgar; muitos trazem preço, receita, EBITDA e o assessor). Abra com web_fetch (até 10) os que "
                 "envolvem empresas com atividade SEMELHANTE à do alvo e extraia os números. Nesses, use "
                 "source_name = \"CVM · Fato relevante\" e source_url = o link da linha.")
        for i, f in enumerate(sel["fatos"], 1):
            L.append(f"[F{i}] {f['d']} · {f['empresa']} ({f['setor'] or 'setor n.d.'}) · {f['assunto']} · {f['url']}")
    if sel["listadas"]:
        L.append("\nB) EMPRESAS LISTADAS NA B3 (os múltiplos de cada uma já foram calculados pelo app com os balanços "
                 "da CVM e a cotação da B3). Escolha até 8 cujo NEGÓCIO mais se parece com o do alvo e devolva os "
                 "tickers em 'listed_peers'. Não escreva números delas.")
        for x in sel["listadas"]:
            L.append(f"- {x['nome']} ({'/'.join(x['tickers'][:2])}) · {x['setor']}")
    ind = [d["name"] for d in (sel.get("damodaran") or {}).get("setores", [])]
    if ind:
        L.append("\nC) SETORES DO DAMODARAN (NYU). Escolha o nome que melhor descreve o alvo e devolva-o, "
                 "exatamente como está escrito, em 'damodaran_industry':")
        L.append("; ".join(ind))
    return "\n".join(L)


def _stats(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {"n": len(vals), "median": round(statistics.median(vals), 2), "min": round(min(vals), 2),
            "max": round(max(vals), 2)}


def resolve(sel: dict, tickers, industry: str) -> dict:
    """Linhas e estatísticas a partir das escolhas da IA (os números vêm só da base)."""
    want = [str(t).strip().upper() for t in (tickers or []) if str(t).strip()][:8]
    rows = []
    for t in want:
        x = next((r for r in sel["listadas"] if t in r.get("tickers", [])), None) \
            or next((r for r in (load() or {}).get("listadas", []) if t in r.get("tickers", [])), None)
        if x and x not in rows:
            rows.append(x)
    dam = None
    name = _plain(industry or "")
    for d in (sel.get("damodaran") or {}).get("setores", []):
        if name and _plain(d["name"]) == name:
            dam = dict(d, data=(sel.get("damodaran") or {}).get("data", ""))
            break
    return {"rows": rows, "ev_ebitda": _stats([r.get("ev_ebitda") for r in rows]),
            "ev_receita": _stats([r.get("ev_receita") for r in rows]), "cotacao": sel.get("cotacao", ""),
            "damodaran": dam}
