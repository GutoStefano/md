# -*- coding: utf-8 -*-
"""Gera assets/ibge_receita_po.json: RECEITA POR PESSOA OCUPADA por atividade (CNAE), com fonte oficial.

Fontes (IBGE, pesquisas estruturais anuais, ano-base mais recente publicado — hoje 2024):
- Indústria:   PIA-Empresa, tabela 10474 (empresas com 5+ pessoas ocupadas) · Receita total / Pessoal ocupado em 31/12
- Comércio:    PAC, tabela 10645 · Receita operacional líquida / Pessoal ocupado em 31/12
- Serviços:    PAS, tabela 10758 · Receita operacional líquida / Pessoal ocupado em 31/12
               (as atividades da PAS são mapeadas para as divisões/grupos CNAE abaixo)
- Construção:  PAIC, tabela 10463 (empresas com 30+ pessoas ocupadas) · Receita líquida / Pessoal ocupado em 31/12

Chaves do JSON: só dígitos da CNAE em níveis crescentes de detalhe — divisão "46", grupo "464", classe "4644".
O app procura do mais específico para o mais geral (classe → grupo → divisão).
Uso:  python scripts/gerar_benchmark_ibge.py
"""
import gzip
import json
import re
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "assets" / "ibge_receita_po.json"
API = "https://servicodados.ibge.gov.br/api/v3/agregados/{t}/periodos/{ano}/variaveis/{v}?localidades=N1[all]&classificacao={c}[all]"
SPEC = {   # tabela: (variável pessoal ocupado | variável receita, classificação, rótulo da fonte)
    10474: ("631|863", 12762, "IBGE · PIA-Empresa (tabela 10474, empresas com 5+ pessoas ocupadas)"),
    10645: ("631|643", 11070, "IBGE · Pesquisa Anual de Comércio (tabela 10645)"),
    10758: ("631|643", 12355, "IBGE · Pesquisa Anual de Serviços (tabela 10758)"),
    10463: ("631|1240", 12296, "IBGE · PAIC (tabela 10463, empresas com 30+ pessoas ocupadas)"),
}
# PAS: atividade -> códigos CNAE (divisão/grupo, só dígitos)
PAS_MAP = {
    "2.1": ["55"], "2.2": ["56"], "2.3": ["90", "93"], "2.4": ["96"], "2.5": ["859"],
    "3.1": ["61"], "3.2": ["62", "631"], "3.3": ["59", "60"], "3.4": ["58"], "3.5": ["639"],
    "4.1": ["69", "70", "71", "72", "73", "74", "75"], "4.2": ["77"], "4.3": ["78"], "4.4": ["79"],
    "4.5": ["80"], "4.6": ["81"], "4.7": ["82"],
    "5.1.1": ["491"], "5.1.2.1": ["492"], "5.1.2.2": ["493"], "5.1.3": ["494"], "5.1.4": ["50"],
    "5.1.5": ["51"], "5.1.6": ["52"], "5.2": ["53"],
    "6.1": ["681"], "6.2": ["682"],
    "7.1": ["452"], "7.2": ["951"], "7.3": ["952"],
    "8.1": ["016", "023"], "8.2": ["66"], "8.3": ["37", "38", "39"],
}


def get(url):
    raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"}), timeout=120).read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def rows(t, vars_, cl, ano):
    d = get(API.format(t=t, ano=ano, v=vars_, c=cl))
    out = {}
    for var in d:
        for r in var["resultados"]:
            cat = list(r["classificacoes"][0]["categoria"].values())[0]
            out.setdefault(cat, []).append(r["series"][0]["serie"].get(str(ano)))
    return out


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None          # "X" (sigilo), "-" etc.


def main():
    ano = 2024
    table = {}

    def put(keys, po, rec, desc, fonte):
        po, rec = num(po), num(rec)
        if not po or not rec or po < 200:     # amostra muito pequena: não usa
            return
        rpo = rec * 1000.0 / po               # mil R$ -> R$
        for k in keys:
            if k not in table:                # o 1º (mais confiável) vence
                table[k] = {"rpo": round(rpo), "desc": desc, "fonte": f"{fonte}, {ano}",
                            "pessoal_ocupado": int(po), "receita_mil": int(rec)}

    for t, (vars_, cl, fonte) in SPEC.items():
        rs = rows(t, vars_, cl, ano)
        for cat, (po, rec) in rs.items():
            if t == 10758:                                     # PAS: mapa próprio
                code = cat.split(" ", 1)[0].rstrip(".")
                if code in PAS_MAP:
                    put(PAS_MAP[code], po, rec, cat.split(" ", 1)[1], fonte)
                continue
            if t == 10463:                                     # PAIC: só a faixa 30+ PO
                if "30 ou mais" not in cat:
                    continue
                m = re.match(r"^(\d{2})(?:\.(\d{1,2}))?\s", cat)
                if not m:
                    continue
                desc = cat.split(" - ", 1)[-1]
                key = m.group(1) + (m.group(2) or "")
                put([key], po, rec, desc, fonte)
                continue
            m = re.match(r"^([\d.\s+]+)\s+(\D.*)$", cat)
            if not m:
                continue
            desc = m.group(2).strip()
            for part in m.group(1).split("+"):
                k = re.sub(r"\D", "", part)
                if k:
                    put([k], po, rec, desc, fonte)
    OUT.write_text(json.dumps({"ano": ano, "itens": table}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"ok: {len(table)} atividades em {OUT}")


if __name__ == "__main__":
    main()
