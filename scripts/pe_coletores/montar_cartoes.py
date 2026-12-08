# -*- coding: utf-8 -*-
"""Monta server/pe_base/organizado/<fundo>.json a partir dos cartões coletados (sem IA) + a tradução que o Claude Code
escreve (um arquivo .tsv por fundo: índice, código do setor, subsetor, descrição em português; "x" no setor = pular).

Uso: python -I montar_cartoes.py <cartoes.json> <traducao.tsv> <saida.json> "<Fundo>" <url do portfólio> [url das saídas] [papel padrão]
"""
import json
import re
import sys
from pathlib import Path

PAPEL = "private equity"
SETOR = {"I": "Indústria", "B": "Serviços B2B", "S": "Saúde", "T": "Tecnologia e software", "C": "Consumo e varejo",
         "F": "Serviços financeiros", "M": "Mídia e telecom", "E": "Energia e utilities", "L": "Logística e transporte",
         "D": "Educação", "A": "Agro e alimentos", "R": "Imobiliário e construção", "O": "Outros"}
REGIAO = {"United States": "Estados Unidos", "EMEA": "Europa, Oriente Médio e África", "India": "Índia", "China": "China",
          "Latin America": "América Latina", "Southeast Asia": "Sudeste Asiático", "Brazil": "Brasil", "Mexico": "México",
          "Argentina": "Argentina", "Australia": "Austrália", "Austria": "Áustria", "Belgium": "Bélgica", "Canada": "Canadá",
          "Chile": "Chile", "Colombia": "Colômbia", "Czech Republic": "República Tcheca", "Denmark": "Dinamarca",
          "Dominican Republic": "República Dominicana", "Finland": "Finlândia", "France": "França", "Germany": "Alemanha",
          "Greater China": "China", "Hungary": "Hungria", "Indonesia": "Indonésia", "Ireland": "Irlanda", "Italy": "Itália",
          "Japan": "Japão", "Luxembourg": "Luxemburgo", "Malaysia": "Malásia", "Netherlands": "Holanda", "Norway": "Noruega",
          "Peru": "Peru", "Philippines": "Filipinas", "Poland": "Polônia", "Puerto Rico": "Porto Rico", "Romania": "Romênia",
          "Singapore": "Singapura", "Slovakia": "Eslováquia", "Spain": "Espanha", "Switzerland": "Suíça", "Thailand": "Tailândia",
          "Turkey": "Turquia", "Ukraine": "Ucrânia", "United Kingdom": "Reino Unido", "Uruguay": "Uruguai", "Sweden": "Suécia",
          "Portugal": "Portugal", "Bulgaria": "Bulgária", "Bermuda": "Bermudas", "Cayman Islands": "Ilhas Cayman", "British Virgin Islands": "Ilhas Virgens Britânicas",
          "South Korea": "Coreia do Sul", "Korea": "Coreia do Sul", "Vietnam": "Vietnã", "Israel": "Israel",
          "Asia": "Ásia", "Europe": "Europa", "New Zealand": "Nova Zelândia", "United Arab Emirates": "Emirados Árabes Unidos",
          "Marshall Islands": "Ilhas Marshall", "Saudi Arabia": "Arábia Saudita", "Egypt": "Egito", "Nigeria": "Nigéria",
          "Kenya": "Quênia", "South Africa": "África do Sul", "Morocco": "Marrocos", "Taiwan": "Taiwan", "Hong Kong": "Hong Kong",
          "Greece": "Grécia", "Estonia": "Estônia", "Lithuania": "Lituânia", "Latvia": "Letônia", "Iceland": "Islândia"}
# tipo de operação escrito no cartão → papel na base
OPERACAO = {"buyout": "buyout", "carve-out": "carve-out", "expansion capital": "capital de expansão",
            "growth buyout": "buyout de crescimento", "growth equity": "growth equity", "leveraged buyout": "buyout alavancado",
            "minority growth": "minoritário (crescimento)", "pipe": "PIPE", "privatization": "privatização",
            "public-to-private": "fechamento de capital", "recapitalization": "recapitalização",
            "secondary buyout": "buyout secundário", "real estate": "imobiliário", "tech growth": "growth equity",
            "health care growth": "growth equity", "infrastructure": "infraestrutura", "global impact": "impacto",
            "private equity": "private equity", "minority investment": "minoritário",
            "single-asset continuation vehicle": "veículo de continuação", "private credit": "crédito privado"}


def main() -> int:
    cartoes = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    fundo, url = sys.argv[4], sys.argv[5]
    url_exit = sys.argv[6] if len(sys.argv) > 6 and sys.argv[6] else url
    global PAPEL
    PAPEL = sys.argv[7] if len(sys.argv) > 7 else "private equity"     # papel quando o cartão não diz o tipo de operação
    trad = {}
    for linha in Path(sys.argv[2]).read_text(encoding="utf-8").splitlines():
        if not linha.strip() or linha.startswith("#"):
            continue
        p = [x.strip() for x in linha.split("|")]
        trad[int(p[0])] = p[1:]
    deals, faltam = [], []
    for i, c in enumerate(cartoes):
        if i not in trad:
            faltam.append(i)
            continue
        cod, sub, desc, *resto = trad[i] + ["", "", ""]
        if cod.strip().lower() == "x":
            continue
        partes = [x.strip() for x in c["txt"].split("|") if x.strip() and x.strip() != "View Site"]
        anos = [m.group(0) for x in partes for m in [re.search(r"\b(19|20)\d\d\b", x)] if m and len(x) <= 20]
        paises = list(dict.fromkeys(REGIAO[x] for x in partes if x in REGIAO))
        reg = ", ".join(paises)
        oper = next((OPERACAO[x.lower()] for x in partes if x.lower() in OPERACAO), "")
        status = c.get("status", "")
        d = {"investida": (c.get("alt") or c.get("nome") or "").strip(), "descricao": desc.strip(),
             "setor": SETOR[cod.strip().upper()], "subsetor": sub.strip(), "pais": (resto[0].strip() if resto and resto[0].strip() else reg),
             "papel": oper or PAPEL, "data_aquisicao": anos[0] if anos else "", "status": status,
             "site": c.get("site", ""), "fonte": c.get("fonte") or (url_exit if status.startswith("Exited") else url)}
        if resto and len(resto) > 1 and resto[1].strip():
            d["papel"] = resto[1].strip()
        deals.append(d)
    Path(sys.argv[3]).write_text(json.dumps({"fundo": fundo, "portfolio_url": url, "coletado_em": "2026-12-08", "deals": deals},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(deals)} investidas gravadas; sem tradução ainda: {len(faltam)}" + (f" (de {faltam[0]} a {faltam[-1]})" if faltam else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
