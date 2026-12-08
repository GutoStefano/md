"""Gera static/data/cnae_busca.json: as 1.332 subclasses CNAE com as atividades que cada uma cobre (IBGE/CONCLA).

Usado pela busca de CNAE por palavra da Prospecção e pelo Explorador de nichos (static/nichos.js). A lista de
atividades é a mesma da busca oficial do IBGE: "dedetização" leva a 8122-2/00, "patologia clínica" a 8640-2/02.
Só entra o que a subclasse COMPREENDE (o campo "atividades"); as observações com o que ela "não compreende"
ficam de fora, para a busca não sugerir o CNAE errado. Cada subclasse leva também apelidos de mercado (APELIDOS,
mais os nichos curados de assets/cnae_classes.json): "academia", "SaaS", "transportadora".

Fonte: https://servicodados.ibge.gov.br/api/v2/cnae/subclasses (API pública do IBGE, sem chave).
Atualizar quando o IBGE publicar uma versão nova da CNAE (raro; a 2.3 é de 2019).

Uso: python scripts/gerar_cnae_busca.py [--arquivo subclasses.json já baixado] [--saida caminho]
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "static" / "data" / "cnae_busca.json"
URL = "https://servicodados.ibge.gov.br/api/v2/cnae/subclasses"

# Como o mercado chama o negócio (o IBGE usa outro nome, ou espalha a palavra em atividades de construção e aluguel).
# Pesa como o nome da subclasse na busca. Só nomes de negócio, nunca de empresas.
APELIDOS = {
    "9313100": ["academia", "academia de ginástica", "fitness", "crossfit", "studio de pilates"],
    "4930202": ["transportadora", "transportadora de cargas", "cargas fracionadas", "transporte de cargas refrigeradas"],
    "4930201": ["transportadora", "transportadora municipal", "entregas urbanas"],
    "4120400": ["construtora"],
    "4110700": ["incorporadora"],
    "6821801": ["imobiliária", "corretora de imóveis"],
    "6821802": ["imobiliária", "administradora de aluguéis"],
    "4771701": ["farmácia", "drogaria"],
    "4771702": ["farmácia de manipulação"],
    "6201501": ["software house", "fábrica de software", "desenvolvimento de software"],
    "6202300": ["software", "software de gestão", "erp"],
    "6203100": ["saas", "software como serviço", "software de gestão", "erp", "licenciamento de software"],
    "8122200": ["dedetizadora", "controle de pragas"],
    "8711502": ["asilo", "casa de repouso", "residencial para idosos", "ilpi"],
    "8711501": ["casa de repouso", "clínica geriátrica"],
    "8630504": ["dentista", "clínica odontológica", "odontologia"],
    "8599604": ["treinamento corporativo", "treinamento empresarial"],
    "8593700": ["escola de idiomas", "curso de inglês", "curso de idiomas"],
    "8599601": ["autoescola", "centro de formação de condutores"],
    "1813001": ["gráfica", "comunicação visual"],
    "1813099": ["gráfica", "gráfica rápida"],
    "4321500": ["energia solar", "instalação de energia solar", "fotovoltaica"],
    "8610101": ["hospital"],
    "7500100": ["clínica veterinária", "hospital veterinário", "pet care"],
    "9609208": ["pet shop", "banho e tosa"],
    "4789004": ["pet shop"],
    "5250804": ["logística", "operador logístico"],
    "5211799": ["armazenagem", "logística contratual", "centro de distribuição"],
    "8011101": ["segurança patrimonial", "vigilância"],
    "8121400": ["limpeza predial", "facilities", "terceirização de limpeza"],
    "7020400": ["consultoria empresarial", "consultoria de gestão"],
    "8630503": ["clínica médica", "consultório médico"],
    "8513900": ["escola", "colégio", "escola particular"],
    "8512100": ["escola infantil"],
    "8520100": ["colégio", "escola de ensino médio"],
    "8511200": ["berçário"],
    "4744099": ["material de construção", "home center"],
    "4511101": ["concessionária de veículos"],
    "6311900": ["data center", "hospedagem de sites", "nuvem"],
    "6190601": ["provedor de internet", "isp", "fibra óptica"],
    "4639701": ["distribuidora de alimentos", "food service"],
    "4644301": ["distribuidora de medicamentos"],
    "4530701": ["autopeças", "distribuidora de autopeças"],
    "4530703": ["autopeças", "loja de autopeças"],
    "8020001": ["monitoramento de alarmes", "segurança eletrônica"],
    "6920601": ["escritório de contabilidade", "contador"],
}

# siglas que o IBGE escreve em maiúsculas e que devem continuar assim depois de passar para minúsculas
SIGLAS = {"glp", "gnv", "tv", "cd", "dvd", "pvc", "ups", "atm", "cep", "sus", "ti", "gps", "led", "lcd", "cnh", "ipva"}


def frase(s: str) -> str:
    """'LABORATÓRIOS CLÍNICOS' -> 'Laboratórios clínicos' (mantém as siglas conhecidas)."""
    s = re.sub(r"\s+", " ", (s or "").strip()).lower()
    s = re.sub(r"\b[a-zà-ü]+\b", lambda m: m.group(0).upper() if m.group(0) in SIGLAS else m.group(0), s)
    return s[:1].upper() + s[1:]


def atividade(a: str) -> str:
    """'DEDETIZAÇÃO; SERVIÇO DE' -> 'serviço de dedetização' (a ordem natural da frase)."""
    a = re.sub(r"\s+", " ", (a or "").strip())
    if ";" in a:
        antes, depois = a.split(";", 1)
        a = f"{depois.strip()} {antes.strip()}".strip()
    return frase(a).lower() if a else ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arquivo", default="", help="subclasses.json já baixado da API do IBGE")
    ap.add_argument("--saida", default=str(SAIDA))
    a = ap.parse_args()
    if a.arquivo:
        dados = json.loads(Path(a.arquivo).read_text(encoding="utf-8"))
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "MergeDesk/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            dados = json.loads(r.read().decode("utf-8"))

    # nomes das subclasses com a grafia oficial em minúsculas (mesma lista que a RAIS usa), quando houver
    nomes = {}
    try:
        nomes = json.loads((RAIZ / "assets" / "cnae_subclasses.json").read_text(encoding="utf-8")).get("sub") or {}
    except Exception:
        pass
    # nichos curados do Estudo setorial (assets/cnae_classes.json): viram apelido quando a classe tem até 2 subclasses
    # (numa classe maior o nicho não diz qual subclasse é, e a busca sugeriria todas). Nicho com código de subclasse
    # (7 dígitos, de scripts/gerar_setores.py) fica de fora de propósito: muitos são verticais ("Software para escolas")
    # e virariam apelido de palavras de outro setor na busca da Prospecção.
    apelidos = {k: list(v) for k, v in APELIDOS.items()}
    por_classe: dict = {}
    for s in dados:
        por_classe.setdefault(s["id"][:5], []).append(s["id"])
    try:
        nichos = json.loads((RAIZ / "assets" / "cnae_classes.json").read_text(encoding="utf-8")).get("nichos") or {}
    except Exception:
        nichos = {}
    for nome_nicho, classe in nichos.items():
        subs_cl = por_classe.get(classe, [])
        if 1 <= len(subs_cl) <= 2:
            t = re.sub(r"\s+no brasil\s*$", "", nome_nicho, flags=re.I).strip().lower()
            for sc in subs_cl:
                if t not in apelidos.setdefault(sc, []):
                    apelidos[sc].append(t)
    faltam = [c for c in APELIDOS if c not in {s["id"] for s in dados}]
    if faltam:
        print("aviso: apelidos para códigos que não existem:", faltam)

    secoes, divisoes, classes, subs = {}, {}, {}, []
    for s in sorted(dados, key=lambda x: x["id"]):
        cl = s.get("classe") or {}
        gr = cl.get("grupo") or {}
        dv = gr.get("divisao") or {}
        se = dv.get("secao") or {}
        if se.get("id"):
            secoes[se["id"]] = frase(se.get("descricao", ""))
        if dv.get("id"):
            divisoes[dv["id"]] = [se.get("id", ""), frase(dv.get("descricao", ""))]
        if cl.get("id"):
            classes[cl["id"]] = frase(cl.get("descricao", ""))
        nome = nomes.get(s["id"]) or frase(s.get("descricao", ""))
        base = nome.lower()
        ativ, vistos = [], set()
        for x in s.get("atividades") or []:
            t = atividade(x)
            if t and t != base and t not in vistos:
                vistos.add(t)
                ativ.append(t)
        subs.append([s["id"], nome, ativ, apelidos.get(s["id"], [])])

    out = {
        "fonte": "IBGE/CONCLA, CNAE 2.3: subclasses e atividades que cada uma compreende "
                 f"(servicodados.ibge.gov.br/api/v2/cnae/subclasses, baixado em {_dt.date.today().strftime('%d/%m/%Y')})",
        "secoes": dict(sorted(secoes.items())),
        "div": dict(sorted(divisoes.items())),
        "cls": dict(sorted(classes.items())),
        "sub": subs,
    }
    p = Path(a.saida)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n_ativ = sum(len(x[2]) for x in subs)
    n_ap = sum(len(x[3]) for x in subs)
    print(f"ok: {p} ({p.stat().st_size / 1e3:.0f} KB; {len(subs)} subclasses, {len(classes)} classes, "
          f"{len(divisoes)} divisões, {len(secoes)} seções, {n_ativ:,} atividades, {n_ap} apelidos)")


if __name__ == "__main__":
    main()
