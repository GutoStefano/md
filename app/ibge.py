"""Indicadores oficiais do IBGE para o Estudo Setorial: receita por pessoa ocupada do setor.

- Liga o setor digitado a um código CNAE (lista oficial do IBGE/CONCLA): nicho curado (mapa em
  assets/cnae_classes.json, classe ou subclasse), nome exato de uma atividade em qualquer nível
  (classe, subclasse, grupo ou divisão, os mesmos das sugestões do campo Setor) ou, por último,
  palavras em comum com o nome da classe (só aceita quando o casamento é claro).
- Para o código encontrado, devolve os níveis disponíveis na tabela das pesquisas anuais do IBGE
  (classe → grupo → divisão): pessoal ocupado, receita e receita por pessoa ocupada, com a fonte.
  O IBGE não publica por subclasse: para ela vale a classe que a contém.

Arquivos (vão no pacote do app): assets/cnae_classes.json, assets/cnae_subclasses.json e
assets/ibge_receita_po.json (gerado por scripts/gerar_benchmark_ibge.py).
"""
from __future__ import annotations

import json
import re
import unicodedata

from . import config

_DATA: dict = {}
_STOP = set("de da do das dos e em a o as os no na nos nas para com ou por um uma brasil "
            "servico servicos atividade atividades comercio exceto outros outras geral".split())


def _load(name: str) -> dict:
    if name not in _DATA:
        try:
            _DATA[name] = json.loads((config.ASSETS_DIR / name).read_text(encoding="utf-8"))
        except Exception:
            _DATA[name] = {}
    return _DATA[name]


def _norm(s: str) -> str:
    return unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower().strip()


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", _norm(s)) if w not in _STOP}


_NIVEIS = {7: "subclasse", 5: "classe", 3: "grupo", 2: "divisão"}


def fmt_cnae(cid: str) -> str:
    """'96017' -> '9601-7'; '8640202' -> '8640-2/02'; grupo e divisão ficam como estão."""
    d = re.sub(r"\D", "", cid or "")
    if len(d) == 7:
        return f"{d[:4]}-{d[4]}/{d[5:]}"
    return f"{d[:4]}-{d[4:]}" if len(d) == 5 else d


def nivel_cnae(cid: str) -> str:
    """Nível do código pelo número de dígitos: subclasse, classe, grupo ou divisão."""
    return _NIVEIS.get(len(re.sub(r"\D", "", cid or "")), "classe")


def _indice() -> dict:
    """Códigos de cada nível -> {id, d, g, gd, v, vd} (subclasse leva também classe e classe_d) e nomes normalizados."""
    if "_idx" in _DATA:
        return _DATA["_idx"]
    classes = _load("cnae_classes.json").get("classes") or []
    niv: dict = {"classe": {}, "subclasse": {}, "grupo": {}, "divisão": {}}
    for c in classes:
        niv["classe"][c["id"]] = c
        niv["grupo"].setdefault(c["g"], {**c, "id": c["g"], "d": c["gd"]})
        niv["divisão"].setdefault(c["v"], {**c, "id": c["v"], "d": c["vd"], "g": "", "gd": ""})
    for k, nome in ((_load("cnae_subclasses.json") or {}).get("sub") or {}).items():
        c = niv["classe"].get(k[:5])
        if c:
            niv["subclasse"][k] = {**c, "id": k, "d": nome, "classe": c["id"], "classe_d": c["d"]}
    nomes: dict = {}
    for nivel in ("classe", "subclasse", "grupo", "divisão"):      # nome repetido: vale o primeiro nível (como nas sugestões)
        for c in niv[nivel].values():
            nomes.setdefault(_norm(c["d"]), (nivel, c))
    _DATA["_idx"] = {"niv": niv, "nomes": nomes}
    return _DATA["_idx"]


def resolve_cnae(sector: str) -> dict | None:
    """Setor (texto livre) -> código CNAE {id, d, g, gd, v, vd, nivel, via}. None se não houver casamento claro."""
    data = _load("cnae_classes.json")
    classes = data.get("classes") or []
    if not classes or not (sector or "").strip():
        return None
    idx = _indice()
    raw = sector.strip()
    nicho = re.sub(r"\D", "", (data.get("nichos") or {}).get(raw) or "")
    if nicho:
        nivel = nivel_cnae(nicho)
        c = idx["niv"].get(nivel, {}).get(nicho)
        if c:
            return {**c, "nivel": nivel, "via": "nicho"}
    key = _norm(re.sub(r"\s+no brasil\s*$", "", raw, flags=re.I))
    achou = idx["nomes"].get(key)
    if achou:
        return {**achou[1], "nivel": achou[0], "via": "nome"}
    t = _tokens(key)
    if not t:
        return None
    best, score = None, 0.0
    for c in classes:
        ct = _tokens(c["d"])
        inter = len(t & ct)
        if not inter:
            continue
        s = inter / len(t) + inter / max(len(ct), 1) * 0.5
        if s > score:
            best, score = c, s
    if best and score >= 0.9:                 # casamento claro (quase todas as palavras batem)
        return {**best, "nivel": "classe", "via": "palavras"}
    return None


def indicators(cnae: dict | None) -> list[dict]:
    """Níveis disponíveis (classe, grupo, divisão) com receita por pessoa ocupada do IBGE."""
    if not cnae:
        return []
    items = (_load("ibge_receita_po.json") or {}).get("itens") or {}
    digits = re.sub(r"\D", "", cnae.get("id", ""))
    levels = []
    if len(digits) >= 5:                       # subclasse: o IBGE só publica a classe que a contém
        levels.append(("Classe", digits[:4], cnae.get("classe_d") or cnae.get("d")))
    if len(digits) >= 3:
        levels.append(("Grupo", digits[:3], cnae.get("gd")))
    levels.append(("Divisão", digits[:2], cnae.get("vd")))
    out, seen = [], set()
    for nivel, k, desc in levels:
        it = items.get(k)
        if not it or it["rpo"] in seen:
            continue
        seen.add(it["rpo"])
        out.append({"nivel": nivel, "cnae": k, "atividade": it.get("desc") or (desc or "").capitalize(),
                    "rpo": it["rpo"], "pessoal_ocupado": it.get("pessoal_ocupado"),
                    "receita_mil": it.get("receita_mil"), "fonte": it.get("fonte", "")})
    return out


def _brl(v: float) -> str:
    if v >= 1e9:
        return f"R$ {v / 1e9:,.1f} bi".replace(",", "X").replace(".", ",").replace("X", ".")
    if v >= 1e6:
        return f"R$ {v / 1e6:,.1f} mi".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {v / 1e3:,.0f} mil".replace(",", ".")


def _int(v) -> str:
    return f"{int(v):,}".replace(",", ".") if v else "—"


def prompt_block(sector: str) -> tuple[str, dict | None, list[dict]]:
    """Bloco factual para o prompt do estudo + (classe, indicadores) para o anexo."""
    cnae = resolve_cnae(sector)
    ind = indicators(cnae)
    if not ind:
        return "", cnae, []
    nivel = cnae.get("nivel") or nivel_cnae(cnae["id"])
    onde = []
    if nivel == "subclasse":
        onde.append(f"classe {fmt_cnae(cnae.get('classe', ''))} {str(cnae.get('classe_d') or '').capitalize()}")
    if nivel in ("subclasse", "classe"):
        onde.append(f"grupo {cnae['g']}")
    if nivel != "divisão":
        onde.append(f"divisão {cnae['v']} {cnae['vd'].capitalize()}")
    L = ["DADOS OFICIAIS DO IBGE (pesquisas estruturais anuais; use como base factual):",
         f"- Atividade CNAE correspondente ao setor ({nivel}): {fmt_cnae(cnae['id'])} {cnae['d'].capitalize()}"
         + (f" ({', '.join(onde)})." if onde else ".")]
    for r in ind:
        L.append(f"- {r['nivel']} {r['cnae']} ({r['atividade']}): receita por pessoa ocupada "
                 f"R$ {_int(r['rpo'])}; pessoal ocupado {_int(r['pessoal_ocupado'])}; "
                 f"receita {_brl((r['receita_mil'] or 0) * 1000)}. Fonte: {r['fonte']}.")
    L += ["COMO USAR: (a) na seção 3, use a receita total do IBGE como checagem de ordem de grandeza do "
          "tamanho de mercado (deixe claro se a atividade do IBGE é mais ampla que o nicho estudado); "
          "(b) na seção 7, cite a receita por pessoa ocupada como referência de produtividade do setor e "
          "mostre como dimensionar uma empresa (nº de funcionários × receita por pessoa ocupada), lembrando "
          "que é média nacional; (c) liste a fonte do IBGE na bibliografia. Não invente outros números do IBGE."]
    return "\n".join(L), cnae, ind


def appendix_md(cnae: dict | None, ind: list[dict]) -> str:
    """Anexo determinístico (sempre com os números oficiais, independente do texto da IA)."""
    if not ind:
        return ""
    via = {"nicho": "mapeamento do nicho para a CNAE", "nome": "nome da atividade CNAE",
           "palavras": "correspondência pelo nome do setor"}.get(cnae.get("via"), "")
    L = ["## Anexo: Indicadores oficiais do IBGE", "",
         f"Atividade CNAE considerada: **{fmt_cnae(cnae['id'])} {cnae['d'].capitalize()}**"
         f" ({cnae.get('nivel') or nivel_cnae(cnae['id'])}, identificada por {via}).", "",
         "| Nível | Atividade (CNAE) | Pessoal ocupado | Receita | Receita por pessoa ocupada | Fonte |",
         "|---|---|---|---|---|---|"]
    for r in ind:
        L.append(f"| {r['nivel']} | {r['cnae']} {r['atividade']} | {_int(r['pessoal_ocupado'])} | "
                 f"{_brl((r['receita_mil'] or 0) * 1000)} | R$ {_int(r['rpo'])} | {r['fonte']} |")
    L += ["", "*Como usar:* para dimensionar uma empresa do setor, multiplique o número de funcionários pela "
          "receita por pessoa ocupada. É uma média nacional da atividade: empresas mais automatizadas ou com "
          "mais revenda tendem a ficar acima, e as mais intensivas em mão de obra, abaixo. Pessoal ocupado em "
          "31/12; receita em R$ correntes do ano-base."]
    return "\n".join(L)
