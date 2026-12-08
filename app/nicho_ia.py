"""Busca de peers por SUBSETOR descrito em palavras (botão principal da Prospecção; usa 1 análise do plano).

O usuário escreve o setor com as PRÓPRIAS palavras (ex.: "squad as a service — aluguel de equipes de tecnologia") e,
se quiser, uma empresa do setor como exemplo. O CNAE não separa isso (squad as a service e software médico dividem o
6201-5/01) e a Receita não descreve o negócio; então a IA faz a parte que só ela sabe: dizer QUAIS empresas fazem
exatamente essa atividade (conhecimento + buscas na web), com site, razão social e UF da sede quando souber, e
como o setor fatura (R$ por funcionário e margem EBITDA, com fontes) para o app estimar cada empresa (app/regra_setor.py).

Achar cada uma na base da Receita é local e de graça (app/busca_peers.py). Poucos tokens: uma chamada, resposta curta
em JSON. Nada é inventado: CNPJ só se a IA tiver certeza (e ainda assim o nome tem de conferir), CNAE fora da lista
oficial é descartado.
"""
from __future__ import annotations

import json
import re
import uuid

from . import ai, claude_cli, config

TIMEOUT = 300


def _sub_oficiais() -> dict:
    """{subclasse de 7 dígitos: nome} da lista oficial CNAE (IBGE/CONCLA)."""
    try:
        return json.loads((config.ASSETS_DIR / "cnae_subclasses.json").read_text(encoding="utf-8")).get("sub") or {}
    except Exception:
        return {}


def _digitos(c) -> str:
    return re.sub(r"\D", "", str(c or ""))


def validar_cnaes(codes, sub: dict | None = None) -> list[dict]:
    """Mantém só os códigos que existem na lista oficial (subclasse exata ou prefixo de classe/grupo/divisão).
    Devolve [{codigo, nome}] já formatado, sem repetir."""
    sub = _sub_oficiais() if sub is None else sub
    vistos, out = set(), []
    for c in codes or []:
        d = _digitos(c)
        if len(d) < 2 or d in vistos:
            continue
        if len(d) >= 7:
            d = d[:7]
            nome = sub.get(d)
            if not nome:
                continue
            vistos.add(d)
            out.append({"codigo": d, "nome": nome})
        else:                                   # prefixo: casa alguma subclasse oficial
            filhos = sorted(k for k in sub if k.startswith(d))
            if not filhos:
                continue
            vistos.add(d)
            out.append({"codigo": d, "nome": sub.get(filhos[0], "") + (" (e afins)" if len(filhos) > 1 else "")})
    return out[:40]


def _prompt(setor: str, exemplo: str = "", exemplo_base: dict | None = None) -> str:
    modelo = json.dumps({
        "resumo": "1 frase: o que é o subsetor.",
        "fora": "1 frase: o que parece, mas NÃO é.",
        "empresas": [{"nome": "Nome como o mercado conhece", "razao_social": "", "site": "dominio.com.br", "uf": "SP",
                      "cnpj": "", "exemplo": False}],
        "termos_nome": [],
        "cnaes": ["0000-0/00"],
        "excluir": ["termo"],
        "receita": {"medida": "funcionario", "min": 0, "tipico": 0, "max": 0, "margem_ebitda_min": 0,
                    "margem_ebitda_max": 0, "fontes": [{"titulo": "", "url": "https://..."}], "obs": ""},
    }, ensure_ascii=False)
    ex = ""
    if exemplo_base:
        ex = (f'\nEMPRESA EXEMPLO dada pelo usuário (é do subsetor; use-a para entender exatamente o que ele procura): '
              f'"{exemplo_base.get("nome_fantasia") or exemplo_base.get("razao_social")}", razão social '
              f'"{exemplo_base.get("razao_social")}", CNAE {exemplo_base.get("cnae_prin")}, {exemplo_base.get("uf")}.\n')
    elif exemplo:
        ex = (f'\nEMPRESA EXEMPLO dada pelo usuário (é do subsetor; use-a para entender exatamente o que ele procura e '
              f'inclua-a em "empresas" com "exemplo": true): "{exemplo}"\n')
    return f"""Você ajuda um search fund no Brasil a mapear os PEERS de um subsetor: as empresas que fazem EXATAMENTE a
atividade descrita (mesmo produto ou serviço e mesmo modelo de negócio), não o setor amplo.

SUBSETOR, nas palavras do usuário: "{setor}"
{ex}
DEVOLVA:
1. "resumo": 1 frase definindo o subsetor. "fora": 1 frase com o que parece, mas NÃO é (setores vizinhos).
2. "empresas": de 25 a 60 empresas REAIS que operam no Brasil e são peers diretos. Inclua grandes, médias e pequenas
   (as pequenas e médias interessam muito). Para cada uma: "nome" (como o mercado conhece); "site" (domínio próprio);
   "uf" da sede; "razao_social" se souber; "cnpj" SÓ se tiver certeza (senão ""). Deixe vazio o que não souber.
   Não inclua empresa cujo negócio principal é outro. Não invente empresas.
3. "termos_nome": de 0 a 6 termos MUITO específicos do ramo que aparecem no NOME das empresas (ex.: "vending",
   "bodyshop"). Nunca genéricos (tecnologia, software, sistemas, digital, soluções, consultoria, serviços, gestão).
   Se o ramo não tem termo próprio, devolva [].
4. "cnaes": de 2 a 8 subclasses CNAE (formato 0000-0/00) em que essas empresas costumam estar registradas.
5. "excluir": termos de NOME que indicam outra atividade dentro desses CNAEs (ex.: saude, clinica, escola).
6. "receita": como estimar o FATURAMENTO ANUAL de uma empresa desse subsetor no Brasil, em R$ de hoje.
   "medida": "funcionario" (o normal; o app sabe quantos funcionários cada empresa tem no LinkedIn) ou "unidade"
   (só quando o ramo fatura por loja/clínica/unidade e o número de funcionários engana). "min", "tipico" e "max":
   faturamento anual por funcionário (ou por unidade), em reais. "margem_ebitda_min" e "margem_ebitda_max": margem
   EBITDA típica, em %. "fontes": 1 a 3 links que sustentam os números (balanços de empresas do ramo, estudos de
   associação, relatórios, reportagens). "obs": 1 frase sobre o que mais pesa no faturamento.
   Prefira números de empresas brasileiras do ramo; se usar referência de fora, converta e diga em "obs".

Use as buscas na web (no máximo 6): a maioria para achar listas, rankings e reportagens com empresas do ramo no
Brasil, e 1 ou 2 para a régua de faturamento e margem. Seja breve: nada de texto fora do JSON.
Use a ferramenta Write UMA vez para salvar 'peers.json' com APENAS um JSON neste formato:
{modelo}
Depois de escrever 'peers.json', ENCERRE."""


def parse(file_text: str | None, last_result: str = "", setor: str = "", exemplo: str = "") -> dict:
    """Valida o JSON da IA (função pura, testável sem IA e sem rede)."""
    data = None
    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    d = data if isinstance(data, dict) else {}

    def _termos(v, n):
        out, vistos = [], set()
        for x in (v or []):
            t = " ".join(str(x or "").split())
            chave = re.sub(r"[^a-z0-9]", "", t.lower())
            if len(chave) >= 3 and chave not in vistos:
                vistos.add(chave)
                out.append(t[:40])
        return out[:n]

    empresas = [e for e in (d.get("empresas") or []) if isinstance(e, dict) and str(e.get("nome") or "").strip()]
    if exemplo and not any(e.get("exemplo") for e in empresas):
        alvo = re.sub(r"[^a-z0-9]", "", exemplo.lower())
        achou = next((e for e in empresas if re.sub(r"[^a-z0-9]", "", str(e.get("nome")).lower()) == alvo), None)
        if achou:
            achou["exemplo"] = True
        elif not re.fullmatch(r"[\d./\- ]+", exemplo):      # CNPJ é tratado à parte
            empresas.insert(0, {"nome": exemplo, "exemplo": True})
    cnaes = validar_cnaes(d.get("cnaes"))
    from . import regra_setor
    return {"setor": " ".join(str(setor or "").split())[:300], "exemplo": exemplo,
            "receita": regra_setor.validar(d.get("receita")),
            "resumo": " ".join(str(d.get("resumo") or "").split())[:400],
            "nao_e": " ".join(str(d.get("fora") or "").split())[:300],     # "fora" (lista) é das não achadas
            "empresas": empresas[:80], "termos": _termos(d.get("termos_nome"), 6),
            "excluir": _termos(d.get("excluir"), 12), "cnaes": cnaes}


def run(setor: str, exemplo: str, prog, exemplo_base: dict | None = None) -> dict:
    """Pede à IA a lista de peers (chamada pelo job "nicho", dentro de ai.session)."""
    setor = " ".join(str(setor or "").split())
    if len(setor) < 3:
        raise RuntimeError("Escreva o setor ou subsetor que você procura.")
    wd = config.UPLOADS_DIR / ("peers_" + uuid.uuid4().hex[:10])
    wd.mkdir(parents=True, exist_ok=True)
    prog.stage("Listando as empresas do setor…", 8, 60)
    file_text, last_result, buscas = ai.engine_run(
        str(wd), _prompt(setor, exemplo, exemplo_base), "peers.json", prog, timeout=TIMEOUT,
        write_label="Organizando a lista de empresas…", effort="low")
    res = parse(file_text, last_result, setor, exemplo)
    res["buscas"] = buscas
    if not res["empresas"] and not res["termos"]:
        raise RuntimeError("A IA não encontrou empresas para esse setor. Descreva com outras palavras (o que a empresa "
                           "vende e para quem) ou informe uma empresa de exemplo.")
    return res
