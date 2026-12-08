# -*- coding: utf-8 -*-
"""Cartões (sem IA) da Francisco Partners a partir da coleta do lista_detalhes.py.

Coleta: py3127 -I scripts/pe_coletores/lista_detalhes.py fp.json "https://www.franciscopartners.com/investments"
        "franciscopartners\\.com/investments/[a-z0-9-]+$"   (e depois --refazer fp.json para as páginas com ERRO)

Cada página traz: nome, Team, "Status" (Current/Exited), "Detail" seguido de região, setores, tipo de operação
(Private Buy Out, Partnering with Founders, Carve-out, Private Credit, Take Private...), "View Website" e a descrição
até "Back To Investments". O site não informa o ano.

Uso: python -I scripts/pe_coletores/francisco.py <fp.json> <cartoes.json> <compacto.txt>
"""
import json
import re
import sys

URL = "https://www.franciscopartners.com/investments"
REGIOES = {"North America": "", "Europe": "Europe", "APAC": "Asia", "Israel": "Israel", "Global": "", "LatAm": "Latin America"}
# tipo de operação do site → termo do montar_cartoes.py (OPERACAO). "Partnering with Founders" e "Buy-and-Build" não
# dizem se é controle ou minoria: ficam com o papel padrão.
TIPO = [("public to private", "public-to-private"), ("carve", "carve-out"), ("private credit", "private credit"),
        ("minority", "minority investment")]


def main() -> int:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    res, linhas = [], []
    for x in d:
        t = x.get("texto", "")
        if t.startswith("ERRO") or not x.get("titulo"):
            continue
        ls = [l.strip() for l in t.split("\n") if l.strip()]
        try:
            i_st = ls.index("Status")
            i_det = ls.index("Detail", i_st)
        except ValueError:
            continue
        # bloco Detail: linhas curtas (região, setores, tipo) até "View Website" ou até a 1ª linha longa (descrição)
        detalhe, j = [], i_det + 1
        while j < len(ls) and ls[j].lower() != "view website" and len(ls[j]) < 110 and not ls[j].lower().startswith(("back to investments", "press releases")):
            detalhe.append(ls[j])
            j += 1
        if j < len(ls) and ls[j].lower() == "view website":
            j += 2 if j + 1 < len(ls) and ls[j + 1].startswith("(opens") else 1
        status = ls[i_st + 1]
        regiao = detalhe[0] if detalhe and (detalhe[0] in REGIOES or detalhe[0] == "EMEA" or "," in detalhe[0] and
                                            all(p.strip() in REGIOES or p.strip() == "EMEA" for p in detalhe[0].split(","))) else ""
        resto = detalhe[1:] if regiao else detalhe
        tipos = ("buy out", "founders", "carve", "credit", "minority", "pipe", "roll-over", "buy-and-build", "public to private")
        setores = ", ".join(l for l in resto if not any(k in l.lower() for k in tipos))
        tipo = ", ".join(l for l in resto if any(k in l.lower() for k in tipos))
        desc = []
        for l in ls[j:]:
            if l.lower().startswith(("back to investments", "press releases")):
                break
            desc.append(l)
        oper = next((v for k, v in TIPO if k in tipo.lower()), "")
        reg = REGIOES.get(regiao, regiao)
        st = status.lower()
        res.append({"nome": x["titulo"], "txt": " | ".join(v for v in (reg, oper) if v), "site": (x.get("externos") or [""])[0],
                    "status": "Ativo no portfólio" if st.startswith("current") else "Exited" if st.startswith(("exited", "realized")) else "",
                    "fonte": x["url"], "desc": " ".join(desc)[:900], "setor_site": setores, "regiao": regiao, "tipo": tipo})
        linhas.append(f"{len(res) - 1} {x['titulo']} [{regiao} / {setores} / {tipo} / {status}] :: {' '.join(desc)[:280]}")
    json.dump(res, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    open(sys.argv[3], "w", encoding="utf-8").write("\n".join(linhas))
    print(f"{len(res)} cartões de {len(d)} páginas; sem descrição: {sum(1 for r in res if not r['desc'])}; "
          f"atuais {sum(1 for r in res if r['status'].startswith('Ativo'))}, saídas {sum(1 for r in res if r['status'] == 'Exited')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
