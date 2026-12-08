"""Gera assets/ciclos_ibge.json: como cada setor se saiu nas crises de 2015-16 e de 2020, pelas séries do IBGE.

Fontes (API pública do IBGE, servicodados.ibge.gov.br):
- Contas Nacionais Trimestrais, tabela 6612 (valores encadeados a preços de 1995, volume) por setor do PIB;
- PIM-PF, tabela 8888 (índice de volume da produção industrial, 2022=100) por atividade industrial (divisão CNAE).

Para cada série: média anual de 2014, 2016, 2019 e 2020 e a variação 2016 x 2014 (recessão de 2015-16) e 2020 x
2019 (pandemia), em volume. O app liga a CNAE da empresa à série mais fina que houver (divisão industrial na PIM;
senão o setor do PIB) e compara com o PIB. Rodar de novo só se o IBGE revisar as séries (raro).

Uso:  python scripts/gerar_base_ciclos.py
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DESTINO = RAIZ / "assets" / "ciclos_ibge.json"
API = "https://servicodados.ibge.gov.br/api/v3/agregados"
ANOS = (2014, 2016, 2019, 2020)

# setor do PIB (tabela 6612, classificação 11255) para cada divisão CNAE que não tem série industrial própria
PIB_SETOR = {
    "agro": 90687, "extrativa": 90692, "transformacao": 90693, "utilidades": 90695, "construcao": 90694,
    "comercio": 90697, "transporte": 90698, "informacao": 90699, "financeiro": 90700, "imobiliario": 90702,
    "outros_servicos": 90701, "publico": 90703, "pib": 90707,
}
NOME_SETOR = {
    "agro": "Agropecuária", "extrativa": "Indústrias extrativas", "transformacao": "Indústrias de transformação",
    "utilidades": "Eletricidade, gás, água, esgoto e resíduos", "construcao": "Construção", "comercio": "Comércio",
    "transporte": "Transporte, armazenagem e correio", "informacao": "Informação e comunicação",
    "financeiro": "Atividades financeiras e de seguros", "imobiliario": "Atividades imobiliárias",
    "outros_servicos": "Outras atividades de serviços", "publico": "Administração, saúde e educação públicas",
    "pib": "PIB",
}


def setor_da_divisao(div: int) -> str:
    if div <= 3:
        return "agro"
    if div <= 9:
        return "extrativa"
    if div <= 33:
        return "transformacao"
    if div <= 39:
        return "utilidades"
    if div <= 43:
        return "construcao"
    if div <= 47:
        return "comercio"
    if div <= 53:
        return "transporte"
    if div <= 56:
        return "outros_servicos"            # alojamento e alimentação entram em "outras atividades de serviços"
    if div <= 63:
        return "informacao"
    if div <= 66:
        return "financeiro"
    if div == 68:
        return "imobiliario"
    if div == 84:
        return "publico"
    return "outros_servicos"                 # 69-82, 85-99 (educação e saúde privadas, serviços às famílias etc.)


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "MergeDesk-dados/1.0"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))


def _series(dados) -> dict:
    """{categoria_id: {"nome": ..., "valores": {periodo: float}}}"""
    out = {}
    for var in dados:
        for res in var.get("resultados", []):
            cat = next(iter(res["classificacoes"][0]["categoria"].items()))
            for s in res.get("series", []):
                vals = {p: float(v) for p, v in s["serie"].items() if v not in ("-", "...", "X", "", None)}
                out[str(cat[0])] = {"nome": cat[1], "valores": vals}
    return out


def _medias(valores: dict) -> dict:
    anos = {}
    for p, v in valores.items():
        anos.setdefault(int(p[:4]), []).append(v)
    return {a: sum(v) / len(v) for a, v in anos.items() if a in ANOS and v}


def _var(m: dict, a: int, b: int) -> float | None:
    return round((m[b] / m[a] - 1) * 100, 1) if m.get(a) and m.get(b) else None


def main() -> None:
    trimestres = "|".join(f"{a}{q:02d}" for a in range(2014, 2021) for q in range(1, 5))
    pib = _series(_get(f"{API}/6612/periodos/{trimestres}/variaveis/9318?localidades=N1[all]&classificacao=11255[all]"))
    meses = "|".join(f"{a}{m:02d}" for a in range(2014, 2021) for m in range(1, 13))
    pim = _series(_get(f"{API}/8888/periodos/{meses}/variaveis/12606?localidades=N1[all]&classificacao=544[all]"))

    setores = {}
    for chave, cid in PIB_SETOR.items():
        s = pib.get(str(cid))
        if not s:
            sys.exit(f"setor do PIB sem dados: {chave} ({cid})")
        m = _medias(s["valores"])
        setores[chave] = {"nome": NOME_SETOR[chave], "crise_2015_16": _var(m, 2014, 2016), "crise_2020": _var(m, 2019, 2020),
                          "fonte": "IBGE, Contas Nacionais Trimestrais (tabela 6612, volume)"}
    industria = {}
    for cid, s in pim.items():
        nome = s["nome"]
        cod = nome.split(" ", 1)[0]                     # "3.10" -> divisão 10
        if not cod.startswith("3.") or not cod[2:].isdigit():
            continue
        m = _medias(s["valores"])
        industria[cod[2:].zfill(2)] = {"nome": nome.split(" ", 1)[1], "crise_2015_16": _var(m, 2014, 2016),
                                       "crise_2020": _var(m, 2019, 2020),
                                       "fonte": "IBGE, Pesquisa Industrial Mensal (PIM-PF, tabela 8888, volume)"}
    base = {"gerado": __import__("datetime").date.today().isoformat(),
            "periodos": {"crise_2015_16": "média de 2016 contra a de 2014", "crise_2020": "média de 2020 contra a de 2019"},
            "setores": setores, "industria_por_divisao": industria,
            "divisao_para_setor": {f"{d:02d}": setor_da_divisao(d) for d in range(1, 100)}}
    DESTINO.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ok: {len(setores)} setores, {len(industria)} divisões industriais -> {DESTINO}")
    print("PIB:", setores["pib"]["crise_2015_16"], "% em 2015-16 |", setores["pib"]["crise_2020"], "% em 2020")


if __name__ == "__main__":
    main()
