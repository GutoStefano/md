# -*- coding: utf-8 -*-
"""Converte a saída do lista_detalhes.py no formato de cartões do montar_cartoes.py e gera o texto curto para a tradução.

Uso: python -I scripts/pe_coletores/detalhes_para_cartoes.py <detalhes.json> <cartoes.json> <compacto.txt> [opções]

  --rotulos "YEAR OF INVESTMENT=ano,STATUS=status,HEADQUARTERS=sede,INDUSTRY=setor"
        a página traz campos com rótulo numa linha e o valor na seguinte (como Vista e Thoma Bravo). Nomes aceitos:
        ano, status, sede (vira país: "Cidade, Spain", "Austin, TX" → United States) e qualquer outro (vai ao texto curto).
        "regiao" (Europe, Asia...) vai ao cartão e o montar_cartoes a traduz quando conhece; "site_txt" (campo "Company
        Website") substitui o primeiro link externo como site da empresa.
  --desc-apos-titulo
        descrição = linhas logo depois do nome da empresa até o primeiro rótulo ou "Visit ..." (descrições curtas).
  --desc-apos-rotulos
        descrição = linhas depois do valor do último campo rotulado (como KPS: FUND, LOCATION, STATUS, WEBSITE e o texto).
  --status-padrao "Ativo no portfólio"
        quando a página não tem campo de situação (ex.: o site só lista o portfólio atual).
  --sem-ano
        ano só do campo rotulado "ano" (sem ele, fica vazio: o 1º ano da página pode ser o de fundação).

Regras padrão (sem IA): nome = texto do link (ou h1); ano = primeiro ano 19xx/20xx no começo da página; situação pelas
palavras "current/active" ou "former/prior/past/realized/exited"; descrição = linhas longas do texto (as curtas são
rótulos); site = primeiro link externo da página. País só pela sede rotulada ou pela tradução.
"""
import html
import json
import re
import sys

SAIDA = re.compile(r"\b(former|prior|past|realized|realised|exited|divested)\b", re.I)
ATUAL = re.compile(r"\b(current|active)\b", re.I)
IPO = re.compile(r"\bIPO\b")
UF_EUA = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
             "RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
ESTADOS_EUA = {"Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware", "Florida",
               "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
               "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska",
               "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio",
               "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas",
               "Utah", "Vermont", "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming", "D.C."}
PROV_CAN = set("ON QC BC AB MB SK NS NB NL PE".split()) | {"Ontario", "Quebec", "British Columbia", "Alberta", "Manitoba",
                                                            "Nova Scotia", "New Brunswick", "Saskatchewan"}
OUTROS = {"UK": "United Kingdom", "U.K.": "United Kingdom", "England": "United Kingdom", "Scotland": "United Kingdom",
          "Wales": "United Kingdom", "London": "United Kingdom", "USA": "United States", "US": "United States",
          "U.S.": "United States", "U.S.A.": "United States", "The Netherlands": "Netherlands",
          "South Australia": "Australia", "New South Wales": "Australia", "Western Australia": "Australia",
          "Queensland": "Australia"}


def pais_da_sede(sede: str) -> str:
    fim = re.split(r"\s+(?:and|&)\s+|;", sede)[0].split(",")[-1].strip()
    if fim in UF_EUA or fim in ESTADOS_EUA:
        return "United States"
    if fim in PROV_CAN:
        return "Canada"
    return OUTROS.get(fim, fim)


def grafia_da_descricao(nome: str, desc: str) -> str:
    """Nome todo em maiúsculas (título estilizado pelo site): usa a grafia com que a própria descrição escreve o nome."""
    if not nome or nome != nome.upper():
        return nome
    m = re.search(r"\b" + re.escape(nome) + r"\b", desc, re.I)
    if m:
        return m.group(0)
    if " " not in nome:
        return nome

    def palavra(w: re.Match) -> str:
        p = w.group(0)
        achadas = [x.group(0) for x in re.finditer(r"\b" + re.escape(p) + r"\b", desc, re.I) if x.group(0)[0].isupper()]
        return achadas[0] if achadas else (p.title() if len(p) > 3 else p)

    return re.sub(r"[A-Z][A-Z0-9&'.-]*", palavra, nome)


FIM_DESC = re.compile(r"^(visit|website|investment details|related|news|in the news|press|latest|scroll to top|read more|back to)\b", re.I)


def opcoes(args: list[str]) -> dict:
    op = {"rot": {}, "apos": False, "apos_rotulos": False, "padrao": "", "sem_ano": False}
    i = 0
    while i < len(args):
        if args[i] == "--status-padrao":
            op["padrao"], i = args[i + 1], i + 2
        elif args[i] == "--rotulos":
            for par in args[i + 1].split(","):
                k, v = par.split("=")
                op["rot"][k.strip().upper()] = v.strip()
            i += 2
        elif args[i] == "--desc-apos-titulo":
            op["apos"], i = True, i + 1
        elif args[i] == "--desc-apos-rotulos":
            op["apos_rotulos"], i = True, i + 1
        elif args[i] == "--sem-ano":
            op["sem_ano"], i = True, i + 1
        else:
            raise SystemExit(f"opção desconhecida: {args[i]}")
    return op


def main() -> int:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    op = opcoes(sys.argv[4:])
    rot, apos, padrao = op["rot"], op["apos"], op["padrao"]
    cartoes, linhas = [], []
    for i, x in enumerate(d):
        texto = x.get("texto", "")
        ls = [l.strip() for l in texto.split("\n") if l.strip()]
        campos, ult = {}, -1
        for j, l in enumerate(ls):
            if l.upper() in rot and j + 1 < len(ls) and ls[j + 1].upper() not in rot:
                if rot[l.upper()] not in campos:
                    campos[rot[l.upper()]] = ls[j + 1]
                    ult = j + 1
        topo = texto[:400]
        ano = re.search(r"\b(19[6-9]\d|20[0-3]\d)\b", campos.get("ano", "" if op["sem_ano"] else topo))
        sit = campos.get("status", topo)
        status = ("Exited (IPO)" if IPO.search(sit) and SAIDA.search(sit) else "Exited" if SAIDA.search(sit)
                  else "Ativo no portfólio" if ATUAL.search(sit) else "")
        if padrao and "status" not in campos:
            status = padrao
        titulo = x.get("titulo", "").strip()
        if op["apos_rotulos"] and ult >= 0:
            desc_ls = []
            for l in ls[ult + 1:]:
                if l.upper() in rot or FIM_DESC.match(l):
                    break
                desc_ls.append(l)
            desc = " ".join(desc_ls)[:900]
        elif apos and titulo and titulo in ls:
            desc_ls = []
            for l in ls[ls.index(titulo) + 1:]:
                if l.upper() in rot or FIM_DESC.match(l):
                    break
                desc_ls.append(l)
            desc = " ".join(desc_ls)[:900]
        else:
            desc = " ".join(l for l in ls if len(l) >= 70)[:900]
        nome = html.unescape((x.get("link") or "").split("\n")[0].strip() or titulo)
        nome = grafia_da_descricao(nome, desc)
        pais = pais_da_sede(campos["sede"]) if campos.get("sede") else ""
        site = (x.get("externos") or [""])[0]
        if "site_txt" in rot.values():      # a página tem campo "site": vale ele (o 1º link externo pode ser o do criador do site)
            s = campos.get("site_txt", "").strip()
            site = s if not s or s.startswith("http") else "https://" + s
        c = {"nome": nome, "txt": " | ".join(v for v in (ano.group(0) if ano else "", pais, campos.get("regiao", "")) if v),
             "site": site, "status": status, "fonte": x.get("url", ""), "desc": desc}
        if campos.get("sede"):
            c["sede"] = campos["sede"]
        cartoes.append(c)
        if rot:
            curtas = " / ".join(f"{k}: {v}" for k, v in campos.items() if k not in ("ano", "status", "site_txt"))
        else:
            curtas = " / ".join(l for l in texto.split("\n")[1:12] if 0 < len(l.strip()) < 40)
        linhas.append(f"{i} {nome} [{curtas[:120]}] :: {desc[:260]}")
    json.dump(cartoes, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    open(sys.argv[3], "w", encoding="utf-8").write("\n".join(linhas))
    sem = sum(1 for c in cartoes if not c["desc"])
    print(f"{len(cartoes)} cartões; sem descrição: {sem}; situação: "
          f"{sum(1 for c in cartoes if c['status'].startswith('Ativo'))} atuais, {sum(1 for c in cartoes if c['status'].startswith('Exited'))} saídas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
