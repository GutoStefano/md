"""Tamanho do setor pela RAIS (Ministério do Trabalho): estabelecimentos por faixa de empregados, empregos e salário.

A base (assets/rais_base.json.gz, gerada por scripts/gerar_base_rais.py) vem dos microdados públicos da RAIS,
que não têm CNPJ nem nomes. Serve para medir o setor (atividade CNAE x UF), nunca para marcar uma empresa.

Usada em dois lugares:
- Prospecção (screening.run_screening): o universo do setor com os mesmos CNAEs, UFs, natureza jurídica e Simples
  dos filtros, na tela e na aba "Setor (RAIS)" do Excel;
- Estudo setorial (sector.run_study): bloco factual no prompt e anexo fixo "Mercado de trabalho do setor".

Grupos de natureza jurídica: S = Ltda e S.A. · E = outras empresas privadas · N = sem fins lucrativos ·
P = setor público · X = outros.
"""
from __future__ import annotations

import gzip
import json
import os
import re
from pathlib import Path

from . import config

# SFA_RAIS_BASE: outra base (testes); sem ela, a que vem com o app
BASE_PATH = Path(os.environ["SFA_RAIS_BASE"]) if os.environ.get("SFA_RAIS_BASE") else config.ASSETS_DIR / "rais_base.json.gz"
PRIVADAS = ("S", "E")
_CACHE: dict = {}


def _base() -> dict:
    p = str(BASE_PATH)
    if p not in _CACHE:
        try:
            with gzip.open(p, "rb") as f:
                b = json.loads(f.read().decode("utf-8"))
            idx: dict = {}                                    # subclasse -> [(uf, linhas)]
            for k, rows in (b.get("e") or {}).items():
                sub, uf = k.split("|")
                idx.setdefault(sub, []).append((uf, rows))
            b["_idx"] = idx
            _CACHE.clear()
            _CACHE[p] = b
        except Exception:
            _CACHE[p] = {}
    return _CACHE[p]


def disponivel() -> bool:
    return bool(_base().get("e"))


def _nomes() -> dict:
    if "_nomes" not in _CACHE:
        n = dict(_base().get("sub") or {})
        try:
            n.update(json.loads((config.ASSETS_DIR / "cnae_subclasses.json").read_text(encoding="utf-8")).get("sub") or {})
        except Exception:
            pass
        _CACHE["_nomes"] = n
    return _CACHE["_nomes"]


def _digitos(c) -> str:
    return re.sub(r"\D", "", str(c or ""))


def subclasses(cnaes) -> list[str]:
    """Códigos digitados (subclasse de 7 dígitos, classe de 5, grupo de 3 ou 4, divisão de 2) -> subclasses da base."""
    idx = _base().get("_idx") or {}
    prefixos = [d for d in (_digitos(c) for c in (cnaes or [])) if len(d) >= 2]
    if not prefixos:
        return sorted(idx)
    return sorted(s for s in idx if any(s.startswith(p[:7]) for p in prefixos))


def fmt_sub(s: str) -> str:
    """'4520001' -> '4520-0/01'."""
    s = _digitos(s)
    return f"{s[:4]}-{s[4]}/{s[5:7]}" if len(s) == 7 else s


def resumo(cnaes=None, ufs=None, nj=PRIVADAS, simples: int | None = None) -> dict | None:
    """Soma o setor. cnaes vazio = todos os setores; ufs vazio = Brasil inteiro; nj = grupos de natureza jurídica;
    simples = 0 (fora do Simples), 1 (só Simples) ou None (todos). None se a base não estiver disponível ou não
    houver estabelecimento com empregado nesse recorte."""
    b = _base()
    if not b.get("e"):
        return None
    idx = b["_idx"]
    subs = subclasses(cnaes)
    if cnaes and not subs:
        return None
    ufs_ok = {u.upper() for u in (ufs or [])}
    nj_ok = set(nj or ())
    faixas = [0] * 9
    emp = 0
    tem_250 = (b.get("v") or 1) >= 2
    emp_250 = 0
    por_uf: dict = {}
    por_sub: dict = {}
    for s in subs:
        for uf, rows in idx.get(s, ()):
            if ufs_ok and uf not in ufs_ok:
                continue
            for r in rows:
                if nj_ok and r[0] not in nj_ok:
                    continue
                if simples is not None and r[1] != simples:
                    continue
                n = r[2:11]
                for i in range(9):
                    faixas[i] += n[i]
                emp += r[11]
                if tem_250 and len(r) > 12:
                    emp_250 += r[12]
                u = por_uf.setdefault(uf, [0, 0])
                u[0] += sum(n)
                u[1] += r[11]
                x = por_sub.setdefault(s, [0, 0])
                x[0] += sum(n)
                x[1] += r[11]
    total = sum(faixas)
    if not total:
        return None

    # salário médio de dezembro (vínculos ativos com remuneração), ponderado pelo nº de vínculos
    w = b.get("w") or {}
    soma = qtd = 0.0
    sal_uf: dict = {}
    for s in subs:
        for uf, _rows in idx.get(s, ()):
            if ufs_ok and uf not in ufs_ok:
                continue
            for g, media, n in w.get(f"{s}|{uf}", ()):
                if nj_ok and g not in nj_ok:
                    continue
                soma += media * n
                qtd += n
                su = sal_uf.setdefault(uf, [0.0, 0])
                su[0] += media * n
                su[1] += n

    # variação contra o ano anterior (mesmo recorte, sem o filtro do Simples, que não existe nessa série)
    ant = b.get("ant") or {}
    a_est = a_emp = 0
    for s in subs:
        for uf, _rows in idx.get(s, ()):
            if ufs_ok and uf not in ufs_ok:
                continue
            for g, e, m in (ant.get("e") or {}).get(f"{s}|{uf}", ()):
                if nj_ok and g not in nj_ok:
                    continue
                a_est += e
                a_emp += m
    if simples is None:
        cmp_est, cmp_emp = total, emp
    else:                                                 # para comparar igual com igual, soma sem o filtro do Simples
        cmp = resumo(cnaes, ufs, nj, None) or {}
        cmp_est, cmp_emp = cmp.get("estabelecimentos", 0), cmp.get("empregos", 0)

    nomes = _nomes()
    lista_uf = sorted(({"uf": u, "estabelecimentos": v[0], "empregos": v[1],
                        "salario_medio": round(sal_uf[u][0] / sal_uf[u][1], 2) if sal_uf.get(u, [0, 0])[1] else None}
                       for u, v in por_uf.items()), key=lambda d: -d["empregos"])
    lista_sub = sorted(({"cnae": fmt_sub(s), "atividade": nomes.get(s, ""), "estabelecimentos": v[0], "empregos": v[1]}
                        for s, v in por_sub.items()), key=lambda d: -d["empregos"])
    return {
        "ano": b.get("ano"), "fonte": b.get("fonte", "RAIS"),
        "faixas": [{"faixa": f, "estabelecimentos": n, "pct": round(n / total * 100, 1)}
                   for f, n in zip(b.get("faixas") or [], faixas)],
        "estabelecimentos": total, "empregos": emp,
        "empregos_250": emp_250 if tem_250 else None,
        "empregos_por_estab": round(emp / total, 1),
        "de_20_a_99": faixas[3] + faixas[4], "de_100_ou_mais": sum(faixas[5:]),
        "salario_medio": round(soma / qtd, 2) if qtd else None,
        "por_uf": lista_uf, "por_atividade": lista_sub,
        "anterior": ({"ano": ant.get("ano"), "estabelecimentos": a_est, "empregos": a_emp,
                      "var_estab_pct": round((cmp_est / a_est - 1) * 100, 1),
                      "var_emp_pct": round((cmp_emp / a_emp - 1) * 100, 1) if a_emp else None}
                     if a_est else None),
        "recorte": {"cnaes": [fmt_sub(s) for s in subs] if cnaes else [], "ufs": sorted(ufs_ok),
                    "nj": sorted(nj_ok), "simples": simples},
    }


# ponto médio de cada faixa abaixo de 250 (1 a 4 … 100 a 249) e das três de cima (sem a base nova)
_MEIO = (2.5, 7, 14.5, 34.5, 74.5, 174.5, 375, 750, 1500)
GRUPOS = (("até 9", (0, 1)), ("10 a 49", (2, 3)), ("50 a 249", (4, 5)), ("250 ou mais", (6, 7, 8)))


def grupos_porte(faixas: list, emp: int, emp_250: int | None) -> list:
    """Unidades e empregos em 4 grupos de porte. Os empregos de 250+ são o número real da RAIS (base nova); abaixo
    de 250, o ponto médio de cada faixa, ajustado para somar o total real de empregos dessas unidades."""
    n = [int(x or 0) for x in (list(faixas) + [0] * 9)[:9]]
    est = [n[i] * _MEIO[i] for i in range(9)]
    if emp_250 is not None and emp:
        baixo = sum(est[:6])
        f = (emp - emp_250) / baixo if baixo else 0
        e = [v * f for v in est[:6]] + [emp_250 * (est[i] / (sum(est[6:]) or 1)) for i in range(6, 9)]
    else:
        tot = sum(est)
        e = [v * emp / tot for v in est] if tot and emp else [0.0] * 9
    un, em = sum(n) or 1, sum(e) or 1
    return [{"grupo": g, "unidades": sum(n[i] for i in ix), "pct_unidades": round(sum(n[i] for i in ix) / un * 100, 1),
             "empregos": round(sum(e[i] for i in ix)), "pct_empregos": round(sum(e[i] for i in ix) / em * 100, 1)}
            for g, ix in GRUPOS]


def metade_dos_empregos(faixas: list, emp: int, emp_250: int | None) -> float | None:
    """Que parte das unidades (as maiores primeiro) soma metade dos empregos. Dentro de uma faixa, divide por igual."""
    n = [int(x or 0) for x in (list(faixas) + [0] * 9)[:9]]
    est = [n[i] * _MEIO[i] for i in range(9)]
    if emp_250 is not None and emp:
        baixo, alto = sum(est[:6]), sum(est[6:])
        e = [v * ((emp - emp_250) / baixo if baixo else 0) for v in est[:6]] + [emp_250 * v / (alto or 1) for v in est[6:]]
    else:
        e = est
    tot_e, tot_u = sum(e), sum(n)
    if not tot_e or not tot_u:
        return None
    falta, unid = tot_e / 2, 0.0
    for i in range(8, -1, -1):
        if e[i] >= falta:
            return round((unid + n[i] * falta / e[i]) / tot_u * 100, 1)
        falta -= e[i]
        unid += n[i]
    return 100.0


def por_subclasse(ufs=None, nj=("S",), simples: int | None = None) -> dict:
    """Uma linha por subclasse CNAE, somando as UFs pedidas (vazio = Brasil inteiro). Usado pela busca de CNAE e
    pelo Explorador de nichos. Cada valor: {faixas: [9], emp, emp_250 (None na base antiga), emp_ant, sal: [soma, n]}.
    O ano anterior e o salário não têm o corte do Simples (essas séries não trazem essa informação)."""
    b = _base()
    if not b.get("e"):
        return {}
    ufs_ok = {u.upper() for u in (ufs or [])}
    nj_ok = set(nj or ())
    chave = (tuple(sorted(ufs_ok)), tuple(sorted(nj_ok)), simples, id(b))
    cache = _CACHE.setdefault("_por_sub", {})
    if chave in cache:
        return cache[chave]
    tem_250 = (b.get("v") or 1) >= 2
    ant = (b.get("ant") or {}).get("e") or {}
    w = b.get("w") or {}
    out: dict = {}
    for s, lista in b["_idx"].items():
        x = {"faixas": [0] * 9, "emp": 0, "emp_250": 0 if tem_250 else None, "emp_ant": 0, "sal": [0.0, 0]}
        achou = False
        for uf, rows in lista:
            if ufs_ok and uf not in ufs_ok:
                continue
            k = f"{s}|{uf}"
            for r in rows:
                if nj_ok and r[0] not in nj_ok:
                    continue
                if simples is not None and r[1] != simples:
                    continue
                achou = True
                for i in range(9):
                    x["faixas"][i] += r[2 + i]
                x["emp"] += r[11]
                if tem_250 and len(r) > 12:
                    x["emp_250"] += r[12]
            for g, _e, m in ant.get(k, ()):
                if not nj_ok or g in nj_ok:
                    x["emp_ant"] += m
            for g, media, n in w.get(k, ()):
                if not nj_ok or g in nj_ok:
                    x["sal"][0] += media * n
                    x["sal"][1] += n
        if achou:
            out[s] = x
    if len(cache) > 24:
        cache.clear()
    cache[chave] = out
    return out


def ano_anterior() -> int | None:
    return ((_base().get("ant") or {}).get("ano")) or None


# ------------------------------------------------------------------ textos (tela, Excel, Estudo)
def _int(v) -> str:
    return f"{int(v):,}".replace(",", ".") if v is not None else "n/d"


def _brl(v) -> str:
    return ("R$ " + f"{v:,.0f}".replace(",", ".")) if v else "n/d"


def _pct(v) -> str:
    return (("+" if v > 0 else "") + f"{v:.1f}".replace(".", ",") + "%") if v is not None else "n/d"


def descricao_recorte(r: dict) -> str:
    rc = r.get("recorte") or {}
    nj = set(rc.get("nj") or [])
    quem = ("Ltda e S.A." if nj == {"S"} else "empresas privadas" if nj == {"S", "E"} else "todos os empregadores")
    if rc.get("simples") == 0:
        quem += " fora do Simples"
    elif rc.get("simples") == 1:
        quem += " do Simples"
    onde = ", ".join(rc.get("ufs") or []) or "Brasil"
    return f"{quem}; {onde}"


NOTA = ("Estabelecimentos são unidades (matriz e cada filial contam separado) com pelo menos 1 empregado em 31/12. "
        "A RAIS pública não traz CNPJ: os números medem o setor, não identificam empresas.")


def _do_nivel(c) -> str:
    """'da subclasse', 'da classe', 'do grupo' ou 'da divisão', pelo número de dígitos do código."""
    return {7: "da subclasse", 5: "da classe", 4: "da classe", 3: "do grupo", 2: "da divisão"}.get(len(_digitos(c)), "da atividade")


def _fmt(c) -> str:
    d = _digitos(c)
    return fmt_sub(d) if len(d) == 7 else f"{d[:4]}-{d[4]}" if len(d) == 5 else d


def prompt_block(cnae_classe: str | None) -> tuple[str, dict | None]:
    """Bloco factual para o prompt do Estudo setorial (código CNAE de qualquer nível: subclasse, classe, grupo ou divisão)."""
    if not cnae_classe:
        return "", None
    r = resumo([cnae_classe], None, PRIVADAS, None)
    if not r:
        return "", None
    a = r.get("anterior") or {}
    top = "; ".join(f"{u['uf']} {_int(u['empregos'])} empregos ({u['empregos'] / r['empregos'] * 100:.0f}%)"
                    for u in r["por_uf"][:6])
    L = [f"DADOS OFICIAIS DA RAIS {r['ano']} (Ministério do Trabalho; empresas privadas {_do_nivel(cnae_classe)} CNAE "
         f"{_fmt(cnae_classe)}; "
         "use como base factual):",
         f"- Estabelecimentos com empregado: {_int(r['estabelecimentos'])}; empregos formais em 31/12: {_int(r['empregos'])} "
         f"(média de {str(r['empregos_por_estab']).replace('.', ',')} por estabelecimento).",
         "- Por faixa de empregados: " + "; ".join(f"{f['faixa']}: {_int(f['estabelecimentos'])} ({str(f['pct']).replace('.', ',')}%)"
                                                   for f in r["faixas"]) + ".",
         f"- Remuneração média de dezembro: {_brl(r['salario_medio'])}." if r.get("salario_medio") else "",
         f"- Variação contra {a.get('ano')}: estabelecimentos {_pct(a.get('var_estab_pct'))}, empregos {_pct(a.get('var_emp_pct'))}." if a else "",
         f"- Estados com mais empregos: {top}.",
         "COMO USAR: (a) na seção 5, use a distribuição por faixa para mostrar se o setor é pulverizado (muitos "
         "estabelecimentos pequenos) ou concentrado; (b) na seção 7, use a remuneração média como referência de custo "
         "de pessoal; (c) na seção 10, use a distribuição por estado; (d) cite a RAIS na bibliografia. São "
         "estabelecimentos (filiais contam separado), não empresas. Não invente outros números da RAIS."]
    return "\n".join(x for x in L if x), r


def appendix_md(r: dict | None, cnae_classe: str | None = None) -> str:
    """Anexo fixo do Estudo setorial (números direto da base, independente do texto da IA)."""
    if not r:
        return ""
    a = r.get("anterior") or {}
    L = [f"## Anexo: Mercado de trabalho do setor (RAIS {r['ano']})", "",
         f"Empresas privadas {_do_nivel(cnae_classe)} CNAE **{cnae_classe}**, Brasil. {NOTA}" if cnae_classe else NOTA, "",
         "| Indicador | Valor |", "|---|---|",
         f"| Estabelecimentos com empregado | {_int(r['estabelecimentos'])} |",
         f"| Empregos formais em 31/12 | {_int(r['empregos'])} |",
         f"| Empregos por estabelecimento (média) | {str(r['empregos_por_estab']).replace('.', ',')} |",
         f"| Remuneração média de dezembro | {_brl(r.get('salario_medio'))} |"]
    if a:
        L += [f"| Variação de estabelecimentos contra {a['ano']} | {_pct(a.get('var_estab_pct'))} |",
              f"| Variação de empregos contra {a['ano']} | {_pct(a.get('var_emp_pct'))} |"]
    L += ["", "**Estabelecimentos por faixa de empregados**", "",
          "| Faixa de empregados | Estabelecimentos | % |", "|---|---|---|"]
    L += [f"| {f['faixa']} | {_int(f['estabelecimentos'])} | {str(f['pct']).replace('.', ',')}% |" for f in r["faixas"]]
    L += ["", "**Estados com mais empregos no setor**", "",
          "| UF | Estabelecimentos | Empregos | % dos empregos | Remuneração média |", "|---|---|---|---|---|"]
    for u in r["por_uf"][:10]:
        parte = str(round(u["empregos"] / r["empregos"] * 100, 1)).replace(".", ",")
        L.append(f"| {u['uf']} | {_int(u['estabelecimentos'])} | {_int(u['empregos'])} | {parte}% | "
                 f"{_brl(u.get('salario_medio'))} |")
    L += ["", f"*Fonte:* {r['fonte']}. Remuneração em R$ nominais de dezembro, vínculos ativos em 31/12."]
    return "\n".join(L)
