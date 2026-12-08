"""Origem de cada informação do relatório da Análise.

Todo item termina com a fonte entre colchetes:
  [CIM, p. 12]  [Planilha, aba DRE]  documento enviado
  [F1]          página da web registrada em `fontes_web`
  [Análise]     conclusão do analista, sem dado publicado por trás

Pedir no prompt não basta (só 41% dos itens traziam alguma indicação), então aqui o app confere:
- guarda os endereços que a busca devolveu de verdade e marca como confirmada só a fonte que veio deles;
- item sem fonte válida ganha "[Fonte não indicada]": a lacuna aparece no relatório, nunca fica escondida.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

SEM_FONTE = "Fonte não indicada"
MAX_RESULTADOS = 80

_RX_TAG = re.compile(r"\[([^\[\]\n]{1,80})\]")
_RX_ID = re.compile(r"^F\d{1,3}$", re.I)
_RX_SEM_DADO = re.compile(r"informa[cç][aã]o insuficiente|n[aã]o informad", re.I)
_GENERICAS = {"fonte externa", "fontes externas", "fonte", "fontes", "web", "internet", "mercado",
              "pesquisa", "pesquisa web", "fonte não indicada", "fonte nao indicada", "sic"}


def _g(o, nome, padrao=None):
    return o.get(nome, padrao) if isinstance(o, dict) else getattr(o, nome, padrao)


def chave_url(url: str) -> str:
    """Endereço sem protocolo, www, parâmetros e barra final: a IA às vezes limpa esses detalhes do link."""
    try:
        p = urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return (host + p.path.rstrip("/")) if host else ""


def coletar_busca(mensagens) -> list[dict]:
    """Endereços que a busca na web devolveu nas respostas da IA (é a prova de que a página existe)."""
    saida, vistos = [], set()
    for msg in mensagens or []:
        for bloco in (_g(msg, "content") or []):
            if _g(bloco, "type") != "web_search_tool_result":
                continue
            resultados = _g(bloco, "content")
            if not isinstance(resultados, (list, tuple)):       # busca que falhou devolve um objeto de erro
                continue
            for r in resultados:
                url = str(_g(r, "url") or "").strip()
                k = chave_url(url)
                if not k or k in vistos:
                    continue
                vistos.add(k)
                saida.append({"url": url, "titulo": " ".join(str(_g(r, "title") or "").split())[:200],
                              "data": str(_g(r, "page_age") or "")[:40]})
    return saida[:MAX_RESULTADOS]


def limpar_web(lista, resultados, capturou: bool = True) -> list[dict]:
    """Normaliza `fontes_web` e marca como confirmada só a que veio da busca registrada."""
    chaves = {chave_url(r.get("url")) for r in (resultados or []) if isinstance(r, dict)}
    saida, vistos = [], set()
    for i, f in enumerate(lista if isinstance(lista, list) else []):
        if not isinstance(f, dict):
            continue
        fid = str(f.get("id") or f"F{i + 1}").strip().upper()
        if not _RX_ID.match(fid) or fid in vistos:
            continue
        vistos.add(fid)
        url = str(f.get("url") or "").strip()
        if not re.match(r"^https?://[^\s\"'<>]+$", url, re.I):
            url = ""
        nome = " ".join(str(f.get("nome") or "").split())[:60]
        if not nome:
            nome = (urlsplit(url).hostname or "").removeprefix("www.") if url else "Fonte sem nome"
        saida.append({"id": fid, "nome": nome, "titulo": " ".join(str(f.get("titulo") or "").split())[:200],
                      "url": url, "ano": " ".join(str(f.get("ano") or "").split())[:12],
                      "confirmada": bool(url and capturou and chave_url(url) in chaves)})
    return saida


def _tag_valida(tag: str, ids: set[str]) -> bool:
    t = tag.strip()
    if _RX_ID.match(t):
        return t.upper() in ids
    low = t.lower()
    if low in _GENERICAS or len(t) < 3:
        return False
    return bool(re.match(r"[A-Za-zÀ-ÿ]", t))


def conferir_item(txt: str, ids: set[str]) -> tuple[str, str]:
    """Devolve (texto, situação): "ok", "sem_dado" (o item diz que falta informação) ou "sem_fonte"."""
    valida = False

    def trocar(m):
        nonlocal valida
        t = m.group(1).strip()
        if _tag_valida(t, ids):
            valida = True
            return m.group(0)
        if _RX_ID.match(t) or t.lower() in _GENERICAS:         # id que não existe ou termo genérico: não é fonte
            return ""
        return m.group(0)

    novo = " ".join(_RX_TAG.sub(trocar, str(txt or "")).split())
    if valida:
        return novo, "ok"
    if _RX_SEM_DADO.search(novo):
        return novo, "sem_dado"
    return (f"{novo} [{SEM_FONTE}]" if novo else novo), "sem_fonte"


def _campos(a: dict):
    """Lugares do relatório que precisam de fonte. As perguntas (slide2.questions) são a única exceção."""
    if isinstance(a.get("business_description"), str):
        yield a, "business_description"
    fm = a.get("financial_metrics")
    if isinstance(fm, dict):
        for k in fm:
            yield fm, k

    def lista(lst):
        if isinstance(lst, list):
            for i, v in enumerate(lst):
                if isinstance(v, str):
                    yield lst, i

    sc = a.get("scorecard")                        # todos os critérios: a justificativa aparece em "Scorecard Rationale"
    if isinstance(sc, dict):
        for v in sc.values():
            if isinstance(v, dict) and isinstance(v.get("justification"), str) and v["justification"].strip():
                yield v, "justification"           # vazia vira "Não informado no material." no PDF: não conta

    s2, s3, pim = a.get("slide2"), a.get("slide3"), a.get("pim")
    if isinstance(s2, dict):
        yield from lista(s2.get("key_considerations"))
    if isinstance(s3, dict):
        yield from lista(s3.get("bullets"))
    if isinstance(pim, dict):
        for k, v in pim.items():
            if isinstance(v, list):
                yield from lista(v)
            elif isinstance(v, dict):
                for s, sv in v.items():
                    if s == "profiles" and isinstance(sv, list):
                        for p in sv:
                            if isinstance(p, dict):
                                yield from lista(p.get("points"))
                    else:
                        yield from lista(sv)


def aplicar(analysis: dict, capturou: bool = True) -> dict:
    """Confere as fontes da análise e grava o resumo em `_meta.fontes`. Devolve o resumo."""
    meta = analysis.setdefault("_meta", {})
    if not isinstance(meta, dict):
        meta = analysis["_meta"] = {}
    web = limpar_web(analysis.get("fontes_web"), meta.get("web_resultados"), capturou)
    analysis["fontes_web"] = web
    ids = {f["id"] for f in web}
    itens = sem_fonte = sem_dado = 0
    citadas: set[str] = set()
    for cont, k in list(_campos(analysis)):
        novo, situacao = conferir_item(cont[k], ids)
        cont[k] = novo
        itens += 1
        sem_fonte += situacao == "sem_fonte"
        sem_dado += situacao == "sem_dado"
        citadas.update(t.strip().upper() for t in _RX_TAG.findall(novo) if _RX_ID.match(t.strip()))
    resumo = {"v": 1, "itens": itens, "sem_fonte": sem_fonte, "sem_dado": sem_dado, "web": len(web),
              "web_confirmadas": sum(1 for f in web if f["confirmada"]),
              "web_citadas": len(citadas & ids), "busca_registrada": bool(capturou)}
    meta["fontes"] = resumo
    return resumo


def resumo_curto(resumo: dict | None) -> str:
    """Trecho para a linha de detalhe da tarefa: só aparece quando há algo para o usuário conferir."""
    r = resumo or {}
    partes = []
    if r.get("sem_fonte"):
        partes.append(f"{r['sem_fonte']} {'item' if r['sem_fonte'] == 1 else 'itens'} sem fonte")
    nao = (r.get("web") or 0) - (r.get("web_confirmadas") or 0)
    if nao > 0 and r.get("busca_registrada"):
        partes.append(f"{nao} {'link não confirmado' if nao == 1 else 'links não confirmados'}")
    return " · ".join(partes)
