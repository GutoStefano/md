"""Vendas ao governo pelo PNCP (Portal Nacional de Contratações Públicas), para a Prospecção.

Fonte: API de dados abertos do Compras.gov.br, módulo de contratações da Lei 14.133 (resultados dos itens, por
fornecedor). Pública e sem chave. Cobre a União, os estados e os municípios que publicam no PNCP; contratos
antigos (Lei 8.666) e entes que ainda não publicam ficam de fora, e isso é dito na tela e no Excel.

O número é o VALOR HOMOLOGADO dos itens que a empresa ganhou nos últimos 12 meses: indica quanto ela vende ao
setor público. Não é faturamento: ata de registro de preço pode não virar compra inteira, e a consulta usa só o
CNPJ da matriz (vendas feitas por filiais ficam de fora).

Consulta empresa a empresa (cerca de 3 s cada), em segundo plano, com cache de 15 dias em <dados>/pncp_cache.json.
"""
from __future__ import annotations

import datetime as _dt
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import config

API = "https://dadosabertos.compras.gov.br/modulo-contratacoes/3_consultarResultadoItensContratacoes_PNCP_14133"
FONTE = ("PNCP, resultados de contratações da Lei 14.133 (dadosabertos.compras.gov.br): valor homologado dos itens "
         "ganhos nos últimos 12 meses, pelo CNPJ da matriz")
UA = {"User-Agent": "MergeDesk/1.0 (+https://mergedesk.com.br)", "Accept": "application/json"}
TTL_DIAS = 15
MAX_PAGINAS = 6                  # 500 itens por página
MAX_EMPRESAS = 100
_LOCK = threading.Lock()
_JOBS: dict = {}


def _cache_path():
    return config.DATA_DIR / "pncp_cache.json"


def _cache_ler() -> dict:
    try:
        return json.loads(_cache_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _cache_gravar(c: dict) -> None:
    p = _cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def do_cache(cnpjs) -> dict:
    """cnpj -> resultado, só o que está no cache e dentro do prazo (sem rede). Usado ao montar a planilha."""
    c, out = _cache_ler(), {}
    limite = (_dt.datetime.now() - _dt.timedelta(days=TTL_DIAS)).isoformat()
    for k in cnpjs or []:
        v = c.get(k)
        if v and v.get("em", "") >= limite and "erro" not in v:
            out[k] = v
    return out


def _pagina(cnpj: str, ini: str, fim: str, pagina: int) -> dict:
    q = urllib.parse.urlencode({"pagina": pagina, "tamanhoPagina": 500, "niFornecedor": cnpj,
                                "dataResultadoPncpInicial": ini, "dataResultadoPncpFinal": fim})
    for tent in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{API}?{q}", headers=UA), timeout=60) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and tent < 2:
                time.sleep(3 + tent * 5)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError):
            if tent < 2:
                time.sleep(2)
                continue
            raise
    return {}


def resumo_itens(itens: list) -> dict:
    """Soma os itens homologados (sem os cancelados)."""
    validos = [x for x in itens if not x.get("dataCancelamentoPncp") and "cancel" not in str(x.get("situacaoCompraItemResultadoNome") or "").lower()]
    total = 0.0
    for x in validos:
        try:
            total += float(x.get("valorTotalHomologado") or 0)
        except (TypeError, ValueError):
            pass
    datas = sorted(str(x.get("dataResultadoPncp") or "")[:10] for x in validos if x.get("dataResultadoPncp"))
    return {"valor": round(total, 2), "itens": len(validos), "compras": len({x.get("idCompra") for x in validos if x.get("idCompra")}),
            "orgaos": len({x.get("orgaoEntidadeCnpj") for x in validos if x.get("orgaoEntidadeCnpj")}),
            "ufs": sorted({x.get("unidadeOrgaoUfSigla") for x in validos if x.get("unidadeOrgaoUfSigla")}),
            "ultimo": datas[-1] if datas else ""}


def vendas(cnpj: str, hoje: _dt.date | None = None) -> dict:
    """Vendas homologadas ao governo nos últimos 12 meses para o CNPJ (14 dígitos)."""
    cnpj = "".join(ch for ch in str(cnpj or "") if ch.isdigit())
    if len(cnpj) != 14:
        return {"erro": "CNPJ inválido"}
    hoje = hoje or _dt.date.today()
    ini, fim = (hoje - _dt.timedelta(days=365)).isoformat(), hoje.isoformat()
    itens, pag, total_pag = [], 1, 1
    while pag <= min(total_pag, MAX_PAGINAS):
        d = _pagina(cnpj, ini, fim, pag)
        itens += d.get("resultado") or []
        total_pag = int(d.get("totalPaginas") or 1)
        pag += 1
    r = resumo_itens(itens)
    r.update(periodo=f"{ini} a {fim}", incompleto=total_pag > MAX_PAGINAS, em=_dt.datetime.now().isoformat(timespec="seconds"))
    return r


# ------------------------------------------------------------------ consulta em lote (segundo plano)
def iniciar(empresas: list[dict]) -> dict:
    """empresas: [{cnpj, nome}]. Devolve {id}; o andamento sai em estado(id)."""
    lista, vistos = [], set()
    for e in empresas or []:
        c = "".join(ch for ch in str(e.get("cnpj") or "") if ch.isdigit())
        if len(c) == 14 and c not in vistos:
            vistos.add(c)
            lista.append({"cnpj": c, "nome": str(e.get("nome") or "")[:120]})
    lista = lista[:MAX_EMPRESAS]
    jid = uuid.uuid4().hex[:12]
    with _LOCK:
        for k in [k for k, v in _JOBS.items() if v["estado"] != "rodando"][:-5]:
            _JOBS.pop(k, None)
        _JOBS[jid] = {"id": jid, "estado": "rodando", "total": len(lista), "feitos": 0, "res": {}, "erros": 0, "output": "", "fonte": FONTE}
    threading.Thread(target=_rodar, args=(jid, lista), daemon=True, name="pncp").start()
    return {"id": jid, "total": len(lista)}


def _rodar(jid: str, lista: list[dict]) -> None:
    cache = _cache_ler()
    limite = (_dt.datetime.now() - _dt.timedelta(days=TTL_DIAS)).isoformat()
    for e in lista:
        c = e["cnpj"]
        v = cache.get(c)
        if not (v and v.get("em", "") >= limite and "erro" not in v):
            try:
                v = vendas(c)
            except Exception as ex:  # noqa: BLE001
                v = {"erro": f"PNCP fora do ar ou lento agora ({str(ex)[:80]})"}
            if "erro" not in v:
                cache[c] = v
        with _LOCK:
            j = _JOBS[jid]
            j["res"][c] = v
            j["feitos"] += 1
            j["erros"] += 1 if "erro" in v else 0
    try:
        _cache_gravar(cache)
    except Exception:
        pass
    out = ""
    try:
        out = _excel(lista, _JOBS[jid]["res"])
    except Exception:
        out = ""
    with _LOCK:
        _JOBS[jid].update(estado="pronto", output=out)


def estado(jid: str) -> dict | None:
    with _LOCK:
        j = _JOBS.get(jid)
        return json.loads(json.dumps(j)) if j else None


def _excel(lista: list[dict], res: dict) -> str:
    from . import planilha as P
    wb = P.livro()
    dados = []
    for e in sorted(lista, key=lambda e: -float((res.get(e["cnpj"]) or {}).get("valor") or 0)):
        v = res.get(e["cnpj"]) or {}
        c = e["cnpj"]
        obs = v.get("erro") or ("Mais de 3.000 itens: soma parcial." if v.get("incompleto") else "")
        dados.append([e["nome"], f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}", v.get("valor"), v.get("itens"), v.get("compras"),
                      v.get("orgaos"), ", ".join(v.get("ufs") or []), v.get("ultimo") or "", obs])
    P.tabela(P.aba(wb, "Vendas ao governo"),
             [("Empresa", 46), ("CNPJ", 21), ("Valor homologado em 12 meses (R$)", 20, "dinheiro"), ("Itens ganhos", 12, "int"),
              ("Licitações", 12, "int"), ("Órgãos compradores", 14, "int"), ("UFs dos órgãos", 18), ("Último resultado", 14),
              ("Observação", 40)], dados, fixas=1, cab_altura=34)
    hoje = _dt.date.today().strftime("%d/%m/%Y")
    P.pagina(P.aba(wb, "Como ler"), "Vendas ao governo", "Como ler esta planilha", f"Consultado em {hoje}",
             [("kv", "Fonte", f"{FONTE}."),
              ("kv", "O que é", "O valor homologado dos itens que a empresa ganhou em licitações e contratações diretas publicadas "
                                "no PNCP. Indica quanto ela vende ao setor público, mas não é faturamento: atas de registro de "
                                "preço podem não virar compra inteira."),
              ("kv", "O que fica de fora", "Contratos pela lei antiga (8.666), entes que ainda não publicam no PNCP e vendas "
                                           "feitas pelo CNPJ de filiais.")])
    config.ensure_dirs()
    nome = f"Vendas_governo_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    P.salvar(wb, config.OUTPUTS_DIR / nome, marca=False)
    return nome
