"""Base de Investidas PE: as investidas de TODOS os fundos do catálogo num arquivo só.

Por que existe (dez/2026): a pesquisa com IA cobre até 8 fundos por vez e custa caro (2 análises do plano,
modelo grande, muitas páginas lidas). Repetir a mesma pesquisa para cada cliente desperdiça dinheiro e
servidor. A base é montada pelo MergeDesk (scripts/base_investidas.py: modelo mais barato, só a lista do
portfólio com a fonte) e renovada só quando o portfólio do fundo muda. O app baixa o arquivo (como a base de
Transações) e consulta todos os fundos de uma vez, sem gastar análises.

A pesquisa com IA continua para as TESES (a história de cada plataforma) e alimenta a base:
- o que este computador achou entra na hora na base dele (minhas.json);
- o servidor recebe uma cópia (só dados públicos dos fundos, sem o nome de quem pesquisou), que o MergeDesk
  confere antes de publicar para todos.

A Análise usa a base: os casos de PE do setor da empresa entram no pedido à IA (bullet "Precedentes" da tese)
e numa página do PDF com a fonte de cada linha.

Arquivos em <dados>/pe/: base.json.gz (do servidor, renovada a cada 7 dias) e minhas.json."""
from __future__ import annotations

import datetime as _dt
import gzip
import json
import math
import re
import threading
import time
import unicodedata
from collections import Counter
from pathlib import Path

from . import config

PE_DIR = config.DATA_DIR / "pe"
_FILE = "base.json.gz"
_MINHAS = "minhas.json"
_TTL = 7 * 86400
_mem = {"t": 0.0, "b": None, "srv": None}
_LOCK = threading.Lock()

# Setores fixos da base: a busca em todos os fundos só funciona com o mesmo rótulo em todas as linhas.
SETORES = ["Indústria", "Serviços B2B", "Saúde", "Tecnologia e software", "Consumo e varejo",
           "Serviços financeiros", "Mídia e telecom", "Energia e utilities", "Logística e transporte",
           "Educação", "Agro e alimentos", "Imobiliário e construção"]
OUTROS = "Outros"

# rótulo livre (pesquisas antigas, outras línguas) → setor da base; a ordem importa (fintech antes de tech)
_ALIAS = [
    ("fintech", "Serviços financeiros"), ("insurtech", "Serviços financeiros"), ("financ", "Serviços financeiros"),
    ("insur", "Serviços financeiros"), ("segur", "Serviços financeiros"), ("banc", "Serviços financeiros"),
    ("bank", "Serviços financeiros"), ("pagament", "Serviços financeiros"), ("payment", "Serviços financeiros"),
    ("credito", "Serviços financeiros"), ("wealth", "Serviços financeiros"), ("asset manag", "Serviços financeiros"),
    ("edtech", "Educação"), ("educa", "Educação"), ("ensino", "Educação"), ("escola", "Educação"), ("school", "Educação"),
    ("universi", "Educação"), ("training", "Educação"),
    ("healthtech", "Saúde"), ("health", "Saúde"), ("saude", "Saúde"), ("farma", "Saúde"), ("pharma", "Saúde"),
    ("hospital", "Saúde"), ("laborat", "Saúde"), ("medic", "Saúde"), ("odonto", "Saúde"), ("dental", "Saúde"),
    ("veterin", "Saúde"), ("life science", "Saúde"), ("biotech", "Saúde"),
    ("agro", "Agro e alimentos"), ("agri", "Agro e alimentos"), ("aliment", "Agro e alimentos"),
    ("food", "Agro e alimentos"), ("bebida", "Agro e alimentos"), ("beverage", "Agro e alimentos"),
    ("proptech", "Imobiliário e construção"), ("imobil", "Imobiliário e construção"), ("real estate", "Imobiliário e construção"),
    ("constru", "Imobiliário e construção"), ("infraestrutura", "Imobiliário e construção"),
    ("telecom", "Mídia e telecom"), ("midia", "Mídia e telecom"), ("media", "Mídia e telecom"),
    ("entreten", "Mídia e telecom"), ("entertain", "Mídia e telecom"), ("publicidade", "Mídia e telecom"),
    ("advertis", "Mídia e telecom"),
    ("energ", "Energia e utilities"), ("utilit", "Energia e utilities"), ("power", "Energia e utilities"),
    ("renov", "Energia e utilities"), ("renewab", "Energia e utilities"), ("petrol", "Energia e utilities"),
    ("oil", "Energia e utilities"), ("saneamento", "Energia e utilities"), ("water", "Energia e utilities"),
    ("residuo", "Energia e utilities"), ("waste", "Energia e utilities"), ("ambient", "Energia e utilities"),
    ("environment", "Energia e utilities"),
    ("logist", "Logística e transporte"), ("transport", "Logística e transporte"), ("frete", "Logística e transporte"),
    ("shipping", "Logística e transporte"), ("aviat", "Logística e transporte"), ("aviac", "Logística e transporte"),
    ("software", "Tecnologia e software"), ("saas", "Tecnologia e software"), ("tech", "Tecnologia e software"),
    ("tecnolog", "Tecnologia e software"), ("informat", "Tecnologia e software"), ("cyber", "Tecnologia e software"),
    ("digital", "Tecnologia e software"), ("internet", "Tecnologia e software"), ("dados", "Tecnologia e software"),
    ("consum", "Consumo e varejo"), ("varej", "Consumo e varejo"), ("retail", "Consumo e varejo"),
    ("restaur", "Consumo e varejo"), ("hotel", "Consumo e varejo"), ("lazer", "Consumo e varejo"),
    ("leisure", "Consumo e varejo"), ("beleza", "Consumo e varejo"), ("beauty", "Consumo e varejo"),
    ("franqu", "Consumo e varejo"), ("franchis", "Consumo e varejo"), ("fitness", "Consumo e varejo"),
    ("commerce", "Consumo e varejo"), ("pet", "Consumo e varejo"),
    ("b2b", "Serviços B2B"), ("business serv", "Serviços B2B"), ("servic", "Serviços B2B"), ("outsourc", "Serviços B2B"),
    ("consult", "Serviços B2B"), ("engenharia", "Serviços B2B"), ("engineering", "Serviços B2B"),
    ("industr", "Indústria"), ("manufat", "Indústria"), ("manufact", "Indústria"), ("aeroesp", "Indústria"),
    ("aerospace", "Indústria"), ("defen", "Indústria"), ("quimic", "Indústria"), ("chemic", "Indústria"),
    ("embalag", "Indústria"), ("packag", "Indústria"), ("automot", "Indústria"), ("materia", "Indústria"),
]

# divisão do CNAE (2 dígitos) → setores da base em que procurar precedentes
_CNAE_SETOR = [
    ((1, 3), ["Agro e alimentos"]), ((5, 9), ["Energia e utilities", "Indústria"]),
    ((10, 12), ["Agro e alimentos", "Consumo e varejo"]), ((13, 15), ["Consumo e varejo", "Indústria"]),
    ((16, 20), ["Indústria"]), ((21, 21), ["Saúde"]), ((22, 33), ["Indústria"]),
    ((35, 39), ["Energia e utilities"]), ((41, 43), ["Imobiliário e construção"]),
    ((45, 47), ["Consumo e varejo"]), ((49, 53), ["Logística e transporte"]), ((55, 56), ["Consumo e varejo"]),
    ((58, 61), ["Mídia e telecom"]), ((62, 63), ["Tecnologia e software"]), ((64, 66), ["Serviços financeiros"]),
    ((68, 68), ["Imobiliário e construção"]), ((69, 74), ["Serviços B2B"]), ((75, 75), ["Saúde"]),
    ((77, 82), ["Serviços B2B"]), ((85, 85), ["Educação"]), ((86, 88), ["Saúde"]),
    ((90, 93), ["Consumo e varejo", "Mídia e telecom"]), ((94, 96), ["Serviços B2B", "Consumo e varejo"]),
]

_STOP = set("""
para pela pelo pelas pelos como mais menos entre sobre desde ainda onde quando sendo seus suas dela dele
empresa empresas companhia grupo cliente clientes servico servicos produto produtos solucao solucoes setor
mercado brasil brasileira brasileiro atividade atividades negocio negocios plataforma investida investimento
fundo fundos portfolio lider maior maiores principal principais atende atua oferece presta prestacao
operacao operacoes anos milhoes bilhoes receita total base forma outros outras todos todas cada parte
company companies provider providers leading leader services service solutions solution products product
business businesses global international based offers offering platform portfolio investment headquartered
which their with from that this have been into across through more than over also other
""".split())


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s or ""))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def _tokens(*textos: str) -> list[str]:
    """Palavras de conteúdo cortadas em 7 letras (laboratório/laboratorial/laboratories → 'laborat')."""
    out = []
    for t in textos:
        for w in re.findall(r"[a-z][a-z0-9]{3,}", _plain(t)):
            if w not in _STOP:
                out.append(w[:7])
    return out


def setor_base(setor: str, subsetor: str = "", descricao: str = "") -> str:
    """Rótulo livre → um dos SETORES (ou "Outros")."""
    s = (setor or "").strip()
    if s in SETORES:
        return s
    for txt in (setor, subsetor, descricao):
        p = _plain(txt)
        if not p:
            continue
        for k, v in _ALIAS:
            if k in p:
                return v
    return OUTROS


def setores_do_cnae(cnae: str) -> list[str]:
    m = re.match(r"\D*(\d{2})", str(cnae or ""))
    if not m:
        return []
    div = int(m.group(1))
    return [s for (a, b), ss in _CNAE_SETOR if a <= div <= b for s in ss]


def _chave(d: dict) -> str:
    return _plain(d.get("sponsor")).strip() + "|" + _plain(d.get("investida") or d.get("deal")).strip()


def _ano(v) -> int | None:
    m = re.search(r"(19|20)\d{2}", str(v or ""))
    return int(m.group(0)) if m else None


def _http(u) -> str:
    u = str(u or "").strip()
    return u if re.match(r"^https?://\S+$", u, re.I) else ""


def limpa_deal(d: dict, fundo_padrao: str = "") -> dict | None:
    """Uma linha no formato da base; None se faltar o essencial. Fonte só como URL; sem URL = estimativa."""
    if not isinstance(d, dict):
        return None
    tx = lambda k, n=300: str(d.get(k) or "").strip()[:n]   # noqa: E731
    sponsor, investida = tx("sponsor", 120) or fundo_padrao, tx("investida", 160) or tx("deal", 160)
    if not sponsor or not investida:
        return None
    fonte = _http(d.get("fonte"))
    est = bool(d.get("estimado")) or not fonte
    return {
        "sponsor": sponsor, "deal": tx("deal", 160) or investida,
        "setor": setor_base(tx("setor", 80), tx("subsetor"), tx("descricao", 600)),
        "subsetor": tx("subsetor", 200), "investida": investida, "site": _http(d.get("site")),
        "descricao": tx("descricao", 600), "papel": tx("papel", 40), "plataforma": tx("plataforma", 160),
        "pais": tx("pais", 60), "data_aquisicao": tx("data_aquisicao", 20) or "n/d", "status": tx("status", 40) or "n/d",
        "data_exit": tx("data_exit", 20), "fonte": fonte or "estimativa", "estimado": est,
    }


# ------------------------------------------------------------------ arquivos
def _vazia() -> dict:
    return {"versao": "", "fundos": {}, "deals": [], "teses": []}


def _servidor() -> dict | None:
    """Base publicada pelo MergeDesk (baixa de novo a cada 7 dias; sem internet, usa a última)."""
    p = PE_DIR / _FILE
    raw = None
    if not p.exists() or time.time() - p.stat().st_mtime > _TTL:
        try:
            from .rfb_download import _get, _key
            if not _key():                                    # sem licença não há o que baixar
                raise RuntimeError("sem licença")
            with _get("/v1/pebase", timeout=20) as r:
                raw = r.read()
            gzip.decompress(raw)                              # confere antes de gravar
            PE_DIR.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
        except Exception:
            raw = None
    if raw is None and p.exists():
        raw = p.read_bytes()
    if raw is None:
        return None
    try:
        b = json.loads(gzip.decompress(raw))
        return b if isinstance(b, dict) else None
    except Exception:
        return None


def _minhas() -> dict:
    p = PE_DIR / _MINHAS
    try:
        b = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(b, dict):
            b.setdefault("deals", [])
            b.setdefault("teses", [])
            return b
    except Exception:
        pass
    return {"deals": [], "teses": [], "importados": False}


def _grava_minhas(b: dict) -> None:
    PE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PE_DIR / (_MINHAS + ".tmp")
    tmp.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PE_DIR / _MINHAS)


def _junta(srv: dict | None, minhas: dict) -> dict:
    """Base do servidor + o que este computador pesquisou. A linha com fonte ganha da estimativa;
    entre duas com fonte, fica a mais recente (a do computador, que é da pesquisa mais nova)."""
    b = _vazia()
    if srv:
        b.update({k: srv.get(k) for k in ("versao", "gerada_em", "fundos") if srv.get(k) is not None})
    by = {}
    for origem, lst in (("base", (srv or {}).get("deals") or []), ("minhas", minhas.get("deals") or [])):
        for d in lst:
            d2 = limpa_deal(d)
            if not d2:
                continue
            d2["origem"] = origem
            k = _chave(d2)
            old = by.get(k)
            if old is None or (old["estimado"] and not d2["estimado"]) or (old["estimado"] == d2["estimado"] and origem == "minhas"):
                by[k] = d2
    b["deals"] = sorted(by.values(), key=lambda r: (_plain(r["sponsor"]), r["setor"], _plain(r["investida"])))
    teses, vistas = [], set()
    for t in list(minhas.get("teses") or []) + list((srv or {}).get("teses") or []):
        if not isinstance(t, dict):
            continue
        k = _plain(t.get("sponsor")) + "|" + _plain(t.get("plataforma") or t.get("titulo"))
        if k in vistas:
            continue
        vistas.add(k)
        teses.append(t)
    b["teses"] = teses
    cont = Counter(d["sponsor"] for d in b["deals"])
    fundos = {n: dict(f) for n, f in (b.get("fundos") or {}).items() if isinstance(f, dict)}
    for n in cont:
        fundos.setdefault(n, {})
    for n, f in fundos.items():
        f["n"] = cont.get(n, 0)
    b["fundos"] = fundos
    return b


def load(forcar: bool = False) -> dict:
    """Base completa (servidor + este computador). Nunca falha: sem nada, devolve a base vazia."""
    with _LOCK:
        if not forcar and _mem["b"] is not None and time.time() - _mem["t"] < 3600:
            return _mem["b"]
        _importa_excels()
        srv = _servidor()
        b = _junta(srv, _minhas())
        _mem.update(t=time.time(), b=b, srv=bool(srv))
        return b


def _esquece() -> None:
    _mem.update(t=0.0, b=None)


# ------------------------------------------------------------------ o que este computador pesquisou
def guardar_local(rows: list[dict], teses: list[dict] | None = None, data: str = "") -> int:
    """Soma à base deste computador o resultado de uma pesquisa com IA. Devolve quantas linhas entraram."""
    data = data or _dt.datetime.now().strftime("%d/%m/%Y")
    with _LOCK:
        m = _minhas()
        by = {_chave(d): d for d in m["deals"] if isinstance(d, dict)}
        n = 0
        for r in rows or []:
            d = limpa_deal(r)
            if not d:
                continue
            k = _chave(d)
            old = by.get(k)
            if old and not old.get("estimado") and d["estimado"]:
                continue                                         # não troca linha com fonte por estimativa
            d["visto_em"] = data
            by[k] = d
            n += 1
        m["deals"] = list(by.values())
        ts = {(_plain(t.get("sponsor")) + "|" + _plain(t.get("plataforma") or t.get("titulo"))): t
              for t in m["teses"] if isinstance(t, dict)}
        for t in teses or []:
            if isinstance(t, dict) and (t.get("plataforma") or t.get("titulo")):
                ts[_plain(t.get("sponsor")) + "|" + _plain(t.get("plataforma") or t.get("titulo"))] = {**t, "data": data}
        m["teses"] = list(ts.values())
        _grava_minhas(m)
        _esquece()
    return n


def _importa_excels() -> None:
    """Uma vez só: as planilhas de Investidas PE já geradas neste computador (e na pasta da equipe) entram na base."""
    m = _minhas()
    if m.get("importados"):
        return
    rows = []
    try:
        from openpyxl import load_workbook
        for d in config.output_dirs():
            for p in sorted(Path(d).glob("PE_Deals_*.xlsx"))[-60:]:
                if p.name.startswith("PE_Deals_Base_"):           # exportação da própria base: não é pesquisa
                    continue
                try:
                    wb = load_workbook(p, read_only=True, data_only=True)
                except Exception:
                    continue
                try:
                    rows += _le_excel(wb)
                except Exception:
                    pass
                finally:
                    wb.close()                                 # modo leitura deixa o arquivo aberto até fechar
    except Exception:
        rows = []
    by = {_chave(d): d for d in m["deals"] if isinstance(d, dict)}
    for r in rows:
        d = limpa_deal(r)
        if d and _chave(d) not in by:
            by[_chave(d)] = d
    m["deals"] = list(by.values())
    m["importados"] = True
    try:
        _grava_minhas(m)
    except Exception:
        pass


def _le_excel(wb) -> list[dict]:
    from .pe_deals import COLS
    nomes = {rot: k for k, rot, _ in COLS}
    ws = wb["Deals"] if "Deals" in wb.sheetnames else None
    if ws is None:
        return []
    cab, out = None, []
    for row in ws.iter_rows(values_only=True):
        vals = [str(v).strip() if v is not None else "" for v in row]
        if cab is None:
            if "Casa (Sponsor)" in vals:
                cab = [nomes.get(v, "") for v in vals]
            continue
        d = {k: v for k, v in zip(cab, vals) if k}
        if not d.get("sponsor"):
            continue
        d["investida"] = re.sub(r"\s*\(est\.\)$", "", d.get("investida", ""))
        d["estimado"] = not _http(d.get("fonte"))
        out.append(d)
    return out


def contribuir(rows: list[dict], teses: list[dict] | None, token: str) -> None:
    """Manda ao servidor a cópia da pesquisa (em segundo plano; falhar não atrapalha nada).
    Só dados públicos dos fundos; o servidor confere que veio de uma pesquisa de verdade (token da tarefa)."""
    if not token or not rows:
        return

    def _vai():
        try:
            from . import license as lic
            from .ai import _ids
            key, machine = _ids()
            deals = [d for d in (limpa_deal(r) for r in rows) if d][:400]
            lic._post("/v1/pebase/contribuir", {"key": key, "machine": machine, "token": token,
                                                "deals": deals, "teses": (teses or [])[:16]}, timeout=20)
        except Exception:
            pass
    threading.Thread(target=_vai, daemon=True).start()


# ------------------------------------------------------------------ consulta (todos os fundos de uma vez)
def _catalogo() -> dict:
    try:
        from .pe_deals import FUND_CATALOG
        return {f["name"]: f for f in FUND_CATALOG}
    except Exception:
        return {}


def status() -> dict:
    b = load()
    cat = _catalogo()
    setores = Counter(d["setor"] for d in b["deals"])
    return {
        "ok": bool(b["deals"]), "servidor": bool(_mem.get("srv")), "versao": b.get("versao") or "",
        "n_deals": len(b["deals"]), "n_fundos": len({d["sponsor"] for d in b["deals"]}), "n_teses": len(b["teses"]),
        "n_minhas": sum(1 for d in b["deals"] if d.get("origem") == "minhas"),
        "n_catalogo": len(cat),
        "setores": [{"nome": s, "n": setores[s]} for s in SETORES + [OUTROS] if setores.get(s, 0)],
        "regioes": sorted({f.get("region", "") for f in cat.values() if f.get("region")}),
    }


def _filtra(b: dict, f: dict) -> list[dict]:
    cat = _catalogo()
    q = _plain(f.get("q") or "").strip()
    termos = [t for t in re.split(r"\s+", q) if t]
    setores = set(f.get("setores") or [])
    fundos = {_plain(x) for x in (f.get("fundos") or []) if str(x).strip()}
    tipo, regiao = f.get("tipo") or "", f.get("regiao") or ""
    st, papel = _plain(f.get("status") or ""), _plain(f.get("papel") or "")
    desde = _ano(f.get("desde"))
    so_fonte = bool(f.get("so_fonte"))
    out = []
    for d in b["deals"]:
        if setores and d["setor"] not in setores:
            continue
        if fundos and _plain(d["sponsor"]) not in fundos:
            continue
        info = cat.get(d["sponsor"]) or {}
        if tipo and info.get("type") != tipo:
            continue
        if regiao and info.get("region") != regiao:
            continue
        if st:
            ds = _plain(d["status"])
            if st == "ativo" and "ativo" not in ds and "active" not in ds:
                continue
            if st == "exit" and "exit" not in ds and "vend" not in ds and "sold" not in ds:
                continue
            if st == "ipo" and "ipo" not in ds:
                continue
        if papel and not _plain(d["papel"]).startswith(papel[:5]):
            continue
        if desde and (_ano(d["data_aquisicao"]) or 0) < desde:
            continue
        if so_fonte and d["estimado"]:
            continue
        if termos:
            alvo = _plain(" ".join((d["sponsor"], d["investida"], d["deal"], d["subsetor"], d["descricao"], d["setor"],
                                    d.get("plataforma", ""), d.get("pais", ""))))
            if not all(t in alvo for t in termos):
                continue
        out.append(d)
    return out


def _teses_de(b: dict, rows: list[dict], f: dict, n: int = 12) -> list[dict]:
    """Teses já pesquisadas que casam com o resultado (mesmo fundo e mesma plataforma, ou o fundo no setor)."""
    if not b["teses"]:
        return []
    plats = {(_plain(r["sponsor"]), _plain(r.get("plataforma") or r["investida"])) for r in rows}
    fundos = {_plain(r["sponsor"]) for r in rows}
    q = _plain(f.get("q") or "")
    out = []
    for t in b["teses"]:
        sp, pl = _plain(t.get("sponsor")), _plain(t.get("plataforma"))
        if (sp, pl) in plats or (sp in fundos and (not q or q in _plain(json.dumps(t, ensure_ascii=False)))):
            out.append(t)
    return out[:n]


def search(f: dict | None = None, limite: int = 600) -> dict:
    f = f or {}
    b = load()
    rows = _filtra(b, f)
    por_fundo = Counter(r["sponsor"] for r in rows)
    return {"rows": rows[:limite], "total": len(rows), "mostrando": min(len(rows), limite),
            "por_fundo": por_fundo.most_common(), "teses": _teses_de(b, rows, f, n=6),
            "confirmados": sum(1 for r in rows if not r["estimado"])}


def export(f: dict | None = None) -> dict:
    """Excel do resultado (todas as linhas, sem limite da tela), no mesmo modelo da pesquisa com IA."""
    from .pe_deals import write_xlsx
    f = f or {}
    b = load()
    rows = _filtra(b, f)
    if not rows:
        raise ValueError("Nenhuma investida com esses filtros.")
    teses = _teses_de(b, rows, f, n=40)
    partes = []
    if f.get("setores"):
        partes.append(", ".join(f["setores"]))
    if f.get("q"):
        partes.append(f"\"{f['q']}\"")
    meta = {"date": _dt.datetime.now().strftime("%d/%m/%Y"),
            "funds_txt": f"{len({r['sponsor'] for r in rows})} fundos (Base de Investidas PE"
                         + (f", versão {b['versao']}" if b.get("versao") else "") + ")",
            "sectors_txt": " · ".join(partes) or "todos", "searches": 0}
    config.ensure_dirs()
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"PE_Deals_Base_{stamp}.xlsx"
    write_xlsx(rows, meta, str(out), teses)
    return {"output": out.name, "n": len(rows)}


def conhecidos(fundos: list[str], setores: list[str] | None = None, n: int = 60) -> list[dict]:
    """Deals da base para os fundos pedidos (com fonte): a pesquisa com IA não precisa achá-los de novo."""
    b = load()
    alvo = {_plain(x): x for x in fundos}
    rotulo = {}                                   # setor da base → o rótulo que o usuário escreveu (a planilha fica igual)
    for s in setores or []:
        rotulo.setdefault(setor_base(s), s)
    rotulo.pop(OUTROS, None)
    out = []
    for d in b["deals"]:
        if _plain(d["sponsor"]) not in alvo or d["estimado"] or (rotulo and d["setor"] not in rotulo):
            continue
        out.append({**d, "sponsor": alvo[_plain(d["sponsor"])], "setor": rotulo.get(d["setor"], d["setor"])})
    return out[:n]


# ------------------------------------------------------------------ precedentes para a Análise
def _idf(deals: list[dict]) -> dict:
    df = Counter()
    for d in deals:
        df.update(set(_tokens(d["subsetor"], d["descricao"])))
    n = max(1, len(deals))
    return {t: math.log(1 + n / c) for t, c in df.items()}


def precedentes(texto: str, setores: list[str] | None = None, n: int = 15, minimo: float = 4.0) -> list[dict]:
    """Casos da base parecidos com a empresa: mesmo setor (se informado) e palavras do nicho em comum.
    Pontua pela raridade da palavra na base e pela insistência dela no texto da empresa."""
    b = load()
    deals = b["deals"]
    if not deals or not (texto or "").strip():
        return []
    cand = [d for d in deals if not setores or d["setor"] in setores]
    if not cand:
        return []
    idf = _idf(deals)
    tf = Counter(_tokens(texto))
    if not tf:
        return []
    out = []
    for d in cand:
        doc = set(_tokens(d["subsetor"], d["descricao"]))
        comuns = [t for t in doc if t in tf]
        if not comuns:
            continue
        s = sum(idf.get(t, 0) * (1 + math.log(tf[t])) for t in comuns)
        if setores:
            s += 1.5
        if not d["estimado"]:
            s += 0.5
        if s >= minimo and (len(comuns) >= 2 or setores):
            out.append((s, d))
    out.sort(key=lambda x: -x[0])
    por_fundo, sel = Counter(), []
    for _, d in out:                                  # no máximo 3 por fundo: variedade de casos
        k = _plain(d["sponsor"])
        if por_fundo[k] >= 3:
            continue
        por_fundo[k] += 1
        sel.append(d)
        if len(sel) >= n:
            break
    return sel


def _linha_prompt(d: dict) -> str:
    extra = ", ".join(x for x in (d["papel"], d["data_aquisicao"] if d["data_aquisicao"] != "n/d" else "",
                                  d["status"] if d["status"] != "n/d" else "") if x)
    return (f"- {d['sponsor']} · {d['investida']} ({extra}) · {d['setor']}"
            + (f" / {d['subsetor']}" if d["subsetor"] else "") + (f": {d['descricao']}" if d["descricao"] else ""))


def bloco_prompt(itens: list[dict], teses: list[dict] | None = None) -> str:
    if not itens:
        return ""
    L = ["PRECEDENTES DE PE NO SETOR (base MergeDesk). Casos de fundos de private equity com descrição parecida com a "
         "desta empresa, escolhidos pelo app por semelhança de texto. Use no bullet \"Precedentes:\" da tese só os que "
         "forem do MESMO nicho da empresa, cite cada caso como [Base PE] e ignore os que não servirem:"]
    L += [_linha_prompt(d) for d in itens]
    for t in (teses or [])[:3]:
        L.append(f"- Tese já pesquisada · {t.get('sponsor')} · {t.get('plataforma')}: {t.get('titulo') or ''} "
                 f"{(t.get('resumo') or '')[:400]}")
    return "\n".join(L)


def _texto_arquivos(file_paths: list[str], limite: int = 80000) -> str:
    """Texto dos arquivos SEM OCR (rápido): PDF com texto, PowerPoint, Excel e texto puro."""
    import os
    from . import extract
    partes, total = [], 0
    for p in file_paths or []:
        ext = os.path.splitext(p)[1].lower()
        try:
            if ext == ".pdf":
                from pypdf import PdfReader
                rd = PdfReader(p)
                txt = "\n".join((pg.extract_text() or "") for pg in rd.pages[:60])
            elif ext == ".pptx":
                txt = extract._pptx_text(p)
            elif ext in (".xlsx", ".xlsm"):
                txt = extract._xlsx_text(p)[:20000]
            elif ext in (".txt", ".md", ".csv"):
                txt = extract._csv_text(p)
            else:
                continue
        except Exception:
            continue
        partes.append(txt)
        total += len(txt)
        if total >= limite:
            break
    return "\n".join(partes)[:limite]


def bloco_para_analise(file_paths: list[str]) -> str:
    """Antes da Análise: os precedentes que entram no pedido à IA ("" se a base não tem nada parecido)."""
    try:
        if not load()["deals"]:
            return ""
        itens = precedentes(_texto_arquivos(file_paths), None, n=15, minimo=6.0)
        if not itens:
            return ""
        b = load()
        plats = {(_plain(d["sponsor"]), _plain(d.get("plataforma") or d["investida"])) for d in itens}
        teses = [t for t in b["teses"] if (_plain(t.get("sponsor")), _plain(t.get("plataforma"))) in plats]
        return bloco_prompt(itens, teses)
    except Exception:  # noqa: BLE001 — dado extra: nunca derruba a análise
        return ""


def aplicar(analysis: dict) -> list[dict]:
    """Depois da Análise: os precedentes do setor (pelo CNAE) para a página do PDF, guardados em _meta."""
    try:
        b = load()
        if not b["deals"]:
            return []
        pim = analysis.get("pim") or {}
        partes = []
        for k in ("products_services", "business_model", "growth", "investment_thesis"):
            v = pim.get(k)
            partes += [str(x) for x in v] if isinstance(v, list) else [str(v or "")]
        partes.append(str(analysis.get("business_description") or ""))
        texto = re.sub(r"\[[^\]]*\]", " ", " ".join(partes))
        setores = setores_do_cnae(analysis.get("cnae_principal"))
        itens = precedentes(texto, setores or None, n=12, minimo=5.0 if setores else 7.0)
        if itens:
            analysis.setdefault("_meta", {})["precedentes_pe"] = {
                "versao": b.get("versao") or "", "setores": setores,
                "itens": [{k: d.get(k, "") for k in ("sponsor", "investida", "setor", "subsetor", "descricao", "papel",
                                                     "data_aquisicao", "status", "data_exit", "fonte", "estimado")}
                          for d in itens]}
        return itens
    except Exception:  # noqa: BLE001
        return []
