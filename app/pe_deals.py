"""Descoberta de deals de PE / Search Funds por fundo × setor → Excel.

O usuário escolhe FUNDOS (de um catálogo filtrável por região/tipo, ou digita os que
quiser) e SETORES. Para cada fundo, o motor Pro pesquisa a web — PRIORIZANDO a página
de portfólio oficial do fundo e press releases, depois imprensa financeira — e lista os
deals (investidas) naqueles setores, com FONTE (URL) por deal.

REGRA DE CONFIABILIDADE (crítica, do pedido do Augusto):
- Dado com fonte confiável  → normal.
- Dado SEM fonte confiável  → melhor estimativa, com sufixo " (est.)", fonte da linha =
  "estimativa", e a LINHA inteira em fonte âmbar no Excel. Nunca apresentar estimativa
  como fato confirmado.

Cada pesquisa cobre até 8 fundos (uma rodada da IA do plano).
"""
from __future__ import annotations

import datetime as _dt
import json
import uuid
from pathlib import Path

from . import config, claude_cli, ai

PE_TIMEOUT = 1800          # deals exigem ler páginas de portfólio → mais folga que o enrich
MAX_FUNDS = 8              # fundos por RODADA (uma pesquisa do motor Pro; cabe com folga no orçamento)
MAX_TOTAL = 8              # teto por pesquisa (out/2026: uma rodada só; o servidor também recusa uma segunda)

REGIONS = ["Global", "América do Norte", "Europa", "Ásia", "LATAM"]

# --------------------------------------------------------------------------- #
# Catálogo de fundos — nomes REAIS (nada inventado). O usuário filtra por região/tipo,
# marca os que quiser, e ainda pode digitar fundos fora da lista (campo livre na UI).
# region = onde o fundo é sediado / tem foco principal; type = PE | Search Fund.
# --------------------------------------------------------------------------- #
def _f(name, typ, region):
    return {"name": name, "type": typ, "region": region}


FUND_CATALOG = [
    # ---- PE — América do Norte ----
    _f("KKR", "PE", "Global"),
    _f("Blackstone", "PE", "Global"),
    _f("The Carlyle Group", "PE", "Global"),
    _f("Apollo Global Management", "PE", "Global"),
    _f("Bain Capital", "PE", "Global"),
    _f("TPG", "PE", "Global"),
    _f("Advent International", "PE", "Global"),
    _f("Warburg Pincus", "PE", "Global"),
    _f("General Atlantic", "PE", "Global"),
    _f("Thoma Bravo", "PE", "América do Norte"),
    _f("Vista Equity Partners", "PE", "América do Norte"),
    _f("Silver Lake", "PE", "Global"),
    _f("Hellman & Friedman", "PE", "América do Norte"),
    _f("Clayton, Dubilier & Rice", "PE", "América do Norte"),
    _f("KPS Capital Partners", "PE", "América do Norte"),
    _f("Leonard Green & Partners", "PE", "América do Norte"),
    _f("GTCR", "PE", "América do Norte"),
    _f("American Securities", "PE", "América do Norte"),
    _f("Platinum Equity", "PE", "América do Norte"),
    _f("Roark Capital", "PE", "América do Norte"),
    _f("New Mountain Capital", "PE", "América do Norte"),
    _f("Genstar Capital", "PE", "América do Norte"),
    _f("Veritas Capital", "PE", "América do Norte"),
    _f("Francisco Partners", "PE", "América do Norte"),
    _f("Insight Partners", "PE", "América do Norte"),
    _f("Berkshire Partners", "PE", "América do Norte"),
    _f("H.I.G. Capital", "PE", "Global"),
    # ---- PE — Europa ----
    _f("EQT", "PE", "Europa"),
    _f("CVC Capital Partners", "PE", "Europa"),
    _f("Permira", "PE", "Europa"),
    _f("Cinven", "PE", "Europa"),
    _f("Apax Partners", "PE", "Europa"),
    _f("Bridgepoint", "PE", "Europa"),
    _f("PAI Partners", "PE", "Europa"),
    _f("Ardian", "PE", "Europa"),
    _f("Triton Partners", "PE", "Europa"),
    _f("Partners Group", "PE", "Europa"),
    _f("BC Partners", "PE", "Europa"),
    _f("Hg", "PE", "Europa"),
    _f("Nordic Capital", "PE", "Europa"),
    _f("IK Partners", "PE", "Europa"),
    _f("Investindustrial", "PE", "Europa"),
    _f("Astorg", "PE", "Europa"),
    _f("Eurazeo", "PE", "Europa"),
    _f("Montagu Private Equity", "PE", "Europa"),
    _f("Waterland Private Equity", "PE", "Europa"),
    _f("TA Associates", "PE", "Global"),
    # ---- PE — Ásia ----
    _f("Hillhouse Investment", "PE", "Ásia"),
    _f("MBK Partners", "PE", "Ásia"),
    _f("PAG", "PE", "Ásia"),
    _f("CDH Investments", "PE", "Ásia"),
    _f("Everstone Group", "PE", "Ásia"),
    _f("ChrysCapital", "PE", "Ásia"),
    _f("Baring Private Equity Asia (BPEA EQT)", "PE", "Ásia"),
    # ---- PE — LATAM ----
    _f("Patria Investments", "PE", "LATAM"),
    _f("Vinci Partners", "PE", "LATAM"),
    _f("Kinea Investimentos", "PE", "LATAM"),
    _f("Crescera Capital", "PE", "LATAM"),
    _f("DNA Capital", "PE", "LATAM"),
    _f("Southern Cross Group", "PE", "LATAM"),
    _f("Victoria Capital Partners", "PE", "LATAM"),
    _f("L Catterton", "PE", "Global"),
    # ---- Search Funds / holdcos ----
    _f("Search Fund Partners", "Search Fund", "América do Norte"),
    _f("Pacific Lake Partners", "Search Fund", "América do Norte"),
    _f("Relay Investments", "Search Fund", "América do Norte"),
    _f("Anacapa Partners", "Search Fund", "América do Norte"),
    _f("WSC & Company", "Search Fund", "América do Norte"),
    _f("Broadtree Partners", "Search Fund", "América do Norte"),
    _f("Trilogy Search Partners", "Search Fund", "América do Norte"),
    _f("Endurance Search Partners", "Search Fund", "América do Norte"),
    _f("NextGen Growth Partners", "Search Fund", "América do Norte"),
    _f("Vonzeo Capital", "Search Fund", "América do Norte"),
    _f("Areté Capital Partners", "Search Fund", "América do Norte"),
    _f("Sofia Fund", "Search Fund", "América do Norte"),
    _f("Novastone Capital Advisors", "Search Fund", "Europa"),
    _f("Istria Capital", "Search Fund", "Europa"),
    _f("Search Fund Club", "Search Fund", "Europa"),
    _f("Marber Capital", "Search Fund", "Europa"),
    _f("Kotai Capital", "Search Fund", "Europa"),
    _f("Rhone Search Partners", "Search Fund", "Europa"),
    _f("Teamshares", "Search Fund", "América do Norte"),
    _f("Alpe Capital", "Search Fund", "LATAM"),
]

# --- expansão do catálogo (nomes REAIS; sem duplicar os acima) ---
FUND_CATALOG += [
    # PE — América do Norte
    _f("Welsh, Carson, Anderson & Stowe", "PE", "América do Norte"),
    _f("Madison Dearborn Partners", "PE", "América do Norte"),
    _f("Thomas H. Lee Partners", "PE", "América do Norte"),
    _f("Providence Equity Partners", "PE", "América do Norte"),
    _f("Golden Gate Capital", "PE", "América do Norte"),
    _f("Court Square Capital Partners", "PE", "América do Norte"),
    _f("Kohlberg & Company", "PE", "América do Norte"),
    _f("One Rock Capital Partners", "PE", "América do Norte"),
    _f("Audax Group", "PE", "América do Norte"),
    _f("HGGC", "PE", "América do Norte"),
    _f("Crestview Partners", "PE", "América do Norte"),
    _f("Lindsay Goldberg", "PE", "América do Norte"),
    _f("Stone Point Capital", "PE", "América do Norte"),
    _f("Sentinel Capital Partners", "PE", "América do Norte"),
    _f("Gryphon Investors", "PE", "América do Norte"),
    _f("Charlesbank Capital Partners", "PE", "América do Norte"),
    _f("Kelso & Company", "PE", "América do Norte"),
    _f("Clearlake Capital Group", "PE", "América do Norte"),
    _f("Centerbridge Partners", "PE", "América do Norte"),
    _f("Marlin Equity Partners", "PE", "América do Norte"),
    _f("Sun Capital Partners", "PE", "América do Norte"),
    _f("Incline Equity Partners", "PE", "América do Norte"),
    _f("Shore Capital Partners", "PE", "América do Norte"),
    _f("Great Hill Partners", "PE", "América do Norte"),
    _f("JMI Equity", "PE", "América do Norte"),
    _f("Spectrum Equity", "PE", "América do Norte"),
    _f("Accel-KKR", "PE", "América do Norte"),
    _f("Symphony Technology Group (STG)", "PE", "América do Norte"),
    _f("Bregal Sagemount", "PE", "América do Norte"),
    _f("Alpine Investors", "PE", "América do Norte"),
    _f("Odyssey Investment Partners", "PE", "América do Norte"),
    _f("Wind Point Partners", "PE", "América do Norte"),
    _f("Aurora Capital Partners", "PE", "América do Norte"),
    _f("Trive Capital", "PE", "América do Norte"),
    _f("Vector Capital", "PE", "América do Norte"),
    _f("Turn/River Capital", "PE", "América do Norte"),
    _f("Serent Capital", "PE", "América do Norte"),
    _f("Bertram Capital", "PE", "América do Norte"),
    # PE — Global
    _f("Ares Management", "PE", "Global"),
    _f("The Riverside Company", "PE", "Global"),
    _f("Summit Partners", "PE", "Global"),
    _f("Searchlight Capital Partners", "PE", "Global"),
    _f("Sixth Street", "PE", "Global"),
    _f("Actis", "PE", "Global"),
    # PE — Europa
    _f("Charterhouse Capital Partners", "PE", "Europa"),
    _f("Equistone Partners Europe", "PE", "Europa"),
    _f("Inflexion Private Equity", "PE", "Europa"),
    _f("Exponent Private Equity", "PE", "Europa"),
    _f("Vitruvian Partners", "PE", "Europa"),
    _f("Oakley Capital", "PE", "Europa"),
    _f("Silverfleet Capital", "PE", "Europa"),
    _f("Rivean Capital", "PE", "Europa"),
    _f("Capvis", "PE", "Europa"),
    _f("Ambienta", "PE", "Europa"),
    _f("Livingbridge", "PE", "Europa"),
    _f("LDC", "PE", "Europa"),
    _f("ECI Partners", "PE", "Europa"),
    _f("August Equity", "PE", "Europa"),
    _f("Verdane", "PE", "Europa"),
    _f("FSN Capital", "PE", "Europa"),
    _f("Adelis Equity Partners", "PE", "Europa"),
    _f("GHO Capital Partners", "PE", "Europa"),
    _f("Duke Street", "PE", "Europa"),
    _f("Cobepa", "PE", "Europa"),
    _f("Main Capital Partners", "PE", "Europa"),
    # PE — Ásia
    _f("Affinity Equity Partners", "PE", "Ásia"),
    _f("Navis Capital Partners", "PE", "Ásia"),
    _f("Kedaara Capital", "PE", "Ásia"),
    _f("Multiples Alternate Asset Management", "PE", "Ásia"),
    _f("True North", "PE", "Ásia"),
    _f("Creador", "PE", "Ásia"),
    _f("Quadria Capital", "PE", "Ásia"),
    _f("Olympus Capital Asia", "PE", "Ásia"),
    _f("Northstar Group", "PE", "Ásia"),
    # PE — LATAM
    _f("Gávea Investimentos", "PE", "LATAM"),
    _f("IG4 Capital", "PE", "LATAM"),
    _f("Aqua Capital", "PE", "LATAM"),
    _f("Treecorp Partners", "PE", "LATAM"),
    _f("Spectra Investments", "PE", "LATAM"),
    _f("HIX Capital", "PE", "LATAM"),
    _f("2bCapital", "PE", "LATAM"),
    _f("Nexxus Capital", "PE", "LATAM"),
    _f("Alta Growth Capital", "PE", "LATAM"),
    _f("Linzor Capital Partners", "PE", "LATAM"),
    _f("Riverwood Capital", "PE", "LATAM"),
    # Search Funds / holdcos
    _f("Permanent Equity", "Search Fund", "América do Norte"),
    _f("Chenmark Capital", "Search Fund", "América do Norte"),
    _f("Enduring Ventures", "Search Fund", "América do Norte"),
    _f("Tiny", "Search Fund", "América do Norte"),
    _f("Search Fund Accelerator", "Search Fund", "América do Norte"),
]


def catalog() -> dict:
    return {"funds": FUND_CATALOG, "regions": REGIONS, "max_funds": MAX_TOTAL, "batch": MAX_FUNDS,
            "sector_suggestions": ["Industrials", "B2B Services", "Health",
                                   "Tech / Software", "Consumer", "Financial Services",
                                   "Mídia", "Telecom", "Energy", "Logistics"]}


# --------------------------------------------------------------------------- #
# prompt do motor
# --------------------------------------------------------------------------- #
MAX_TESES_POR_FUNDO = 2


def _prompt(funds: list[str], sectors: list[str], date: str, conhecidos: list[dict] | None = None) -> str:
    setores_txt = ", ".join(sectors) if sectors else "TODOS os setores relevantes"
    setor_rule = (
        f"No campo \"setor\", use EXATAMENTE um destes rótulos: {', '.join(sectors)}."
        if sectors else
        "No campo \"setor\", use um rótulo curto e consistente (ex.: Industrials, Health, Tech)."
    )
    fundos = "\n".join(f"  {i+1}. {f}" for i, f in enumerate(funds))
    base_txt = ""
    if conhecidos:                         # o que a Base de Investidas PE já tem: a IA não gasta buscas achando de novo
        base_txt = ("\nDEALS JÁ CONHECIDOS (Base de Investidas PE do MergeDesk, com fonte). NÃO pesquise estes de novo: "
                    "eles já entram na planilha. Na PARTE 1 liste só os deals que FALTAREM nesta lista; use o orçamento "
                    "nas TESES.\n" + "\n".join(
                        f"  - {d['sponsor']} · {d['investida']} ({d.get('papel') or 'papel n/d'}; {d.get('data_aquisicao') or 'n/d'}; "
                        f"{d.get('status') or 'n/d'}) · {d.get('subsetor') or d.get('setor') or ''}" for d in conhecidos) + "\n")
    example = json.dumps({
        "deals": [{
            "sponsor": "nome do fundo EXATAMENTE como na lista",
            "deal": "nome comum do deal/empresa",
            "setor": "um dos setores pedidos",
            "subsetor": "o mais específico possível, ex.: 'Unattended Retail Tech — SaaS e pagamentos'",
            "investida": "nome completo/oficial da empresa investida",
            "site": "site oficial da investida (URL) ou null",
            "descricao": "1-2 frases sobre o que a empresa faz",
            "papel": "plataforma | add-on | transformacional | investimento isolado",
            "plataforma": "se for add-on ou transformacional: a investida principal à qual ela foi somada; senão null",
            "data_aquisicao": "MM/AAAA ou AAAA se só o ano; null se não achar",
            "status": "Ativo no portfólio | Exited | IPO",
            "data_exit": "MM/AAAA da saída se houve; senão null",
            "fonte": "URL da fonte. Se NÃO houver fonte confiável, escreva exatamente: estimativa",
            "estimado": "true SOMENTE se você não achou fonte confiável; senão false",
        }],
        "teses": [{
            "sponsor": "nome do fundo EXATAMENTE como na lista",
            "setor": "um dos setores pedidos",
            "plataforma": "a investida principal desta tese",
            "titulo": "uma linha que diga a estratégia, ex.: 'Buy-and-build em tecnologia de autoatendimento nos EUA'",
            "resumo": "3 a 4 frases com o roteiro inteiro, do primeiro cheque à situação de hoje",
            "perfil_gestora": "em que a gestora é especialista, tamanho/fundo usado e por que um fundo assim entrou nesse setor",
            "tese": "por que esse ativo: dores do mercado, drivers estruturais, receita recorrente, fragmentação, barreiras",
            "fases": [{"periodo": "2020", "titulo": "Comprar a plataforma",
                       "itens": [{"texto": "fato concreto (quem, o quê, quanto, quando)", "fonte": "URL ou estimativa"}]}],
            "numeros": [{"rotulo": "ex.: EV da aquisição, múltiplo EV/EBITDA, prêmio sobre a cotação, receita, nº de clientes",
                         "valor": "com a moeda e a data", "fonte": "URL ou estimativa"}],
            "alavancas": ["como o fundo criou valor: M&A, expansão geográfica, novos produtos, preço, margem, gestão"],
            "situacao": {"texto": "situação hoje: ativo, saída (para quem, quando, por quanto) ou IPO", "fonte": "URL ou estimativa"},
            "riscos": ["o que poderia dar errado ou deu errado nesta tese"],
            "brasil": ["como uma tese parecida funcionaria no Brasil: mercado equivalente, quem seriam as plataformas e "
                       "os add-ons, o que muda (tamanho, regulação, juros, fragmentação). É ANÁLISE sua, não fato"],
        }],
    }, ensure_ascii=False, indent=2)
    return f"""Você é o analista sênior de um search fund brasileiro. Data: {date}.
O time quer entender, com profundidade, como fundos de private equity e search funds executaram teses FORA DO BRASIL,
para saber se dá para replicar algo parecido aqui. Escreva TUDO em português do Brasil.

FUNDOS:
{fundos}

SETORES: {setores_txt}
{base_txt}
TAREFA, em duas partes, para CADA fundo:

PARTE 1 · DEALS. Comece pela página de portfólio oficial do fundo e anote TODAS as empresas dele nesses setores, ativas
e vendidas nos últimos 10 anos, antes de pesquisar os detalhes (não pare nas mais famosas). Liste os deals: sponsor, deal, setor, subsetor
(o mais específico possível), investida, site, descrição, papel na tese (plataforma, add-on, transformacional ou
investimento isolado), a plataforma a que pertence (se for add-on), data de aquisição, status, data de saída e FONTE.
{setor_rule}

PARTE 2 · TESES. Escolha as até {MAX_TESES_POR_FUNDO} plataformas mais relevantes do fundo nesses setores, com esta
prioridade: (1) buy-and-build visível: plataforma com add-ons, fusão ou aquisição transformacional; (2) investimentos dos
últimos 8 anos, ainda no portfólio ou com saída recente; (3) as maiores operações do fundo no setor. Só conte um caso com
mais de 10 anos se não houver caso recente com essa história. Conte a história completa de cada uma, como um analista
contaria a um comitê de investimento:
- Resumo: o roteiro inteiro em 3 a 4 frases (ex.: comprou a líder de um nicho, consolidou com aquisições menores,
  fez uma aquisição transformacional e chegou ao tamanho de saída).
- A gestora: em que é especialista, que fundo usou e por que um fundo com esse perfil entrou nesse setor.
- A tese: por que esse ativo e esse setor (drivers estruturais, receita recorrente, fragmentação, barreiras).
- Fases, em ordem de tempo, cada uma com período e título (ex.: "Comprar a plataforma", "Consolidar o nicho",
  "Expansão geográfica", "Aquisição transformacional", "Saída"). Cada item é UM fato concreto: o quê, quando, com quem,
  por quanto, com a fonte.
- Números: valores de cada operação (EV, equity, múltiplos, prêmio sobre a cotação, dívida), tamanho do ativo
  (receita, EBITDA, clientes, países, transações), sempre com moeda e data.
- Alavancas de criação de valor, situação hoje (ativo, saída ou IPO) e riscos.
- Como seria no Brasil: 2 a 4 pontos de ANÁLISE sua sobre como uma tese parecida funcionaria aqui (mercado equivalente,
  quem poderia ser plataforma e add-on, o que muda). Isto é opinião fundamentada, não fato: não precisa de fonte.

ONDE PESQUISAR (nesta ordem):
1) Portfólio oficial do fundo e press releases do fundo e da investida (aquisições, fusões, saídas).
2) Documentos públicos: SEC (8-K, proxy, S-1), comunicados a bolsas, relatórios anuais.
3) Imprensa financeira: Reuters, Bloomberg, Financial Times, WSJ, PE Hub, PitchBook News, Mergermarket.

REGRAS ANTI-INVENÇÃO (CRÍTICAS):
- NÃO responda de memória: abra as páginas com WebFetch antes de usar um fato ou um número.
- Cada fato das fases, cada número e a situação levam a URL da página onde você leu, no campo "fonte".
- Sem fonte confiável: só escreva se for uma estimativa razoável, marque "fonte": "estimativa" e diga no texto que é
  estimativa. Nunca apresente estimativa como fato. Número sem fonte e sem como estimar: deixe de fora.
- Confirme que a empresa realmente pertence ou pertenceu ao portfólio daquele fundo.
- Não invente URLs, nomes de pessoas, datas nem valores.

ORÇAMENTO: até ~10 buscas/aberturas de página por fundo. Use as primeiras para o portfólio e os deals; use o resto para
contar as teses com fatos e números. Prefira poucas teses bem contadas a muitas rasas.

FORMATO E EXECUÇÃO:
- Use Write UMA vez para salvar 'deals.json' com APENAS um JSON válido neste formato:
{example}
- Depois de escrever 'deals.json', ENCERRE. Não responda em texto solto."""


def _to_str(v):
    return "" if v is None else str(v).strip()


def parse_deals(file_text: str | None, last_result: str,
                funds: list[str], sectors: list[str]) -> list[dict]:
    """Converte o JSON do motor em linhas. Função pura — testável sem motor."""
    data = None
    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    got = (data or {}).get("deals") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    got = got or []

    # casa o sponsor devolvido com o nome pedido (evita variações tipo "KKR & Co")
    def _match_sponsor(s):
        s = _to_str(s)
        low = s.lower()
        for f in funds:
            fl = f.lower()
            if fl in low or low in fl or fl.split(" (")[0] in low:
                return f
        return s or (funds[0] if funds else "")

    def _is_est(d):
        est = d.get("estimado")
        if isinstance(est, bool):
            return est
        fonte = _to_str(d.get("fonte")).lower()
        return (est in (None, "")) and (not fonte or fonte == "estimativa" or "estim" in fonte)

    rows = []
    for d in got:
        if not isinstance(d, dict):
            continue
        est = _is_est(d)
        fonte = _to_str(d.get("fonte"))
        if est:
            fonte = "estimativa"
        status = _to_str(d.get("status")) or "n/d"
        rows.append({
            "sponsor": _match_sponsor(d.get("sponsor")),
            "deal": _to_str(d.get("deal")) or _to_str(d.get("investida")),
            "setor": _to_str(d.get("setor")),
            "subsetor": _to_str(d.get("subsetor")),
            "investida": _to_str(d.get("investida")) or _to_str(d.get("deal")),
            "site": _to_str(d.get("site")),
            "descricao": _to_str(d.get("descricao")),
            "papel": _to_str(d.get("papel")),
            "plataforma": _to_str(d.get("plataforma")),
            "data_aquisicao": _to_str(d.get("data_aquisicao")) or "n/d",
            "status": status,
            "data_exit": _to_str(d.get("data_exit")) or "",
            "fonte": fonte,
            "estimado": bool(est),
        })
    # ordena por sponsor (agrupa visualmente) e depois por setor
    order = {f: i for i, f in enumerate(funds)}
    rows.sort(key=lambda r: (order.get(r["sponsor"], 999), r["setor"], r["investida"]))
    return rows


def _fonte(v) -> tuple[str, bool]:
    """(url, estimado) de um campo de fonte do motor: só URL http(s) conta como fonte; o resto é estimativa."""
    t = _to_str(v)
    if t.lower().startswith(("http://", "https://")) and " " not in t:
        return t, False
    return "", True


def parse_teses(file_text: str | None, last_result: str, funds: list[str]) -> list[dict]:
    """As teses contadas pelo motor, limpas: textos curtos, fontes só como URL, estimativas marcadas. Função pura."""
    data = None
    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    got = (data or {}).get("teses") if isinstance(data, dict) else []
    out = []

    def item(x):
        if isinstance(x, str):
            return {"texto": x.strip()[:700], "fonte": "", "estimado": True} if x.strip() else None
        if not isinstance(x, dict) or not _to_str(x.get("texto")):
            return None
        url, est = _fonte(x.get("fonte"))
        return {"texto": _to_str(x.get("texto"))[:700], "fonte": url, "estimado": est}

    def textos(lst, n=8):
        return [_to_str(t)[:500] for t in (lst if isinstance(lst, list) else []) if _to_str(t)][:n]

    for t in (got or [])[: len(funds) * MAX_TESES_POR_FUNDO + 2]:
        if not isinstance(t, dict) or not (_to_str(t.get("plataforma")) or _to_str(t.get("titulo"))):
            continue
        sponsor = _to_str(t.get("sponsor"))
        for f in funds:
            if f.lower() in sponsor.lower() or sponsor.lower() in f.lower():
                sponsor = f
                break
        fases = []
        for fz in (t.get("fases") if isinstance(t.get("fases"), list) else [])[:8]:
            if not isinstance(fz, dict):
                continue
            itens = [x for x in (item(x) for x in (fz.get("itens") if isinstance(fz.get("itens"), list) else [])[:8]) if x]
            if itens:
                fases.append({"periodo": _to_str(fz.get("periodo"))[:40], "titulo": _to_str(fz.get("titulo"))[:120], "itens": itens})
        numeros = []
        for n in (t.get("numeros") if isinstance(t.get("numeros"), list) else [])[:12]:
            if isinstance(n, dict) and _to_str(n.get("rotulo")) and _to_str(n.get("valor")):
                url, est = _fonte(n.get("fonte"))
                numeros.append({"rotulo": _to_str(n.get("rotulo"))[:120], "valor": _to_str(n.get("valor"))[:120],
                                "fonte": url, "estimado": est})
        sit = t.get("situacao")
        situacao = item(sit) if isinstance(sit, (dict, str)) else None
        out.append({
            "sponsor": sponsor, "setor": _to_str(t.get("setor"))[:80], "plataforma": _to_str(t.get("plataforma"))[:120],
            "titulo": _to_str(t.get("titulo"))[:200], "resumo": _to_str(t.get("resumo"))[:1500],
            "perfil_gestora": _to_str(t.get("perfil_gestora"))[:900], "tese": _to_str(t.get("tese"))[:1200],
            "fases": fases, "numeros": numeros, "alavancas": textos(t.get("alavancas")), "situacao": situacao,
            "riscos": textos(t.get("riscos"), 6), "brasil": textos(t.get("brasil"), 6),
        })
    order = {f: i for i, f in enumerate(funds)}
    out.sort(key=lambda t: order.get(t["sponsor"], 999))
    return out


def teses_markdown(teses: list[dict], meta: dict) -> str:
    """O relatório em PDF das teses (mesmo gerador do Estudo Setorial)."""
    def fonte(x):
        return f" ([fonte]({x['fonte']}))" if x.get("fonte") else " *(estimativa)*"
    L = [f"Pesquisa de {meta.get('date', '')} · fundos: {meta.get('funds_txt', '')} · setores: {meta.get('sectors_txt', '')}.",
         "Cada fato traz a fonte; o que não tem fonte confiável aparece como estimativa. "
         "O bloco \"Como seria no Brasil\" é análise, não fato.", ""]
    for t in teses:
        L += [f"## {t['sponsor']} · {t['plataforma'] or t['titulo']}", ""]
        if t["titulo"]:
            L += [f"**{t['titulo']}**", ""]
        if t["resumo"]:
            L += [t["resumo"], ""]
        if t["perfil_gestora"]:
            L += ["### A gestora", "", t["perfil_gestora"], ""]
        if t["tese"]:
            L += ["### A tese", "", t["tese"], ""]
        for fz in t["fases"]:
            L += [f"### {fz['titulo'] or 'Fase'}" + (f" ({fz['periodo']})" if fz["periodo"] else ""), ""]
            L += [f"- {x['texto']}{fonte(x)}" for x in fz["itens"]] + [""]
        if t["numeros"]:
            L += ["### Números", "", "| Indicador | Valor | Fonte |", "| --- | --- | --- |"]
            L += [f"| {n['rotulo']} | {n['valor']} | {('[fonte](' + n['fonte'] + ')') if n['fonte'] else 'estimativa'} |" for n in t["numeros"]]
            L += [""]
        if t["alavancas"]:
            L += ["### Como o fundo criou valor", ""] + [f"- {x}" for x in t["alavancas"]] + [""]
        if t["situacao"]:
            L += ["### Situação hoje", "", t["situacao"]["texto"] + fonte(t["situacao"]), ""]
        if t["riscos"]:
            L += ["### Riscos", ""] + [f"- {x}" for x in t["riscos"]] + [""]
        if t["brasil"]:
            L += ["### Como seria no Brasil (análise)", ""] + [f"- {x}" for x in t["brasil"]] + [""]
    return "\n".join(L)


# --------------------------------------------------------------------------- #
# Excel — template PE_Deals (abas Deals + Resumo + Legenda)
# --------------------------------------------------------------------------- #
COLS = [("sponsor", "Casa (Sponsor)", 22), ("deal", "Deal", 22),
        ("setor", "Setor", 16), ("subsetor", "Subsetor", 30),
        ("investida", "Nome da Investida", 28), ("site", "Site", 26),
        ("descricao", "Descrição", 52), ("data_aquisicao", "Data Aquisição", 14),
        ("status", "Status", 18), ("data_exit", "Data Exit", 12),
        ("fonte", "Fonte", 40)]

def write_xlsx(rows: list[dict], meta: dict, out_path: str, teses: list[dict] | None = None) -> None:
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from . import planilha as P

    wb = P.livro()
    wb.calculation.fullCalcOnLoad = True     # força o Excel a recalcular as fórmulas ao abrir

    # ===================== Deals: um deal por linha, agrupado por fundo (cabeçalho na linha 1)
    ws = P.aba(wb, "Deals")
    ncol = len(COLS)
    dados = []
    for r in rows:
        linha = []
        for key, _label, _w in COLS:
            val = r.get(key, "")
            if r.get("estimado") and key == "investida" and val and "(est.)" not in val:
                val = f"{val} (est.)"
            linha.append(val)
        dados.append(linha)
    quebra = tuple(i for i, (k, *_r) in enumerate(COLS, 1) if k in ("descricao", "subsetor"))
    last_row = P.tabela(ws, [(label, w) for _k, label, w in COLS], dados, quebra=quebra)
    ambar = P.fonte(cor=P.AMBAR)
    sep = Border(top=Side(style="thin", color=P.CINZA), bottom=Side(style="thin", color=P.REGUA))
    prev_sponsor = None
    for ridx, r in enumerate(rows, start=2):
        if r.get("estimado"):                                  # estimativa (sem fonte confiável) em âmbar
            for i in range(1, ncol + 1):
                ws.cell(ridx, i).font = ambar
        if r.get("sponsor") != prev_sponsor and ridx > 2:     # fio mais escuro quando muda o fundo (não quebra o filtro)
            for i in range(1, ncol + 1):
                ws.cell(ridx, i).border = sep
        prev_sponsor = r.get("sponsor")
    if rows:                                                   # cor do Status: Exited verde, Ativo azul, IPO roxo
        sc = get_column_letter([k for k, *_r in COLS].index("status") + 1)
        rng = f"{sc}2:{sc}{last_row}"
        for txt, cor in (("Exited", P.VERDE), ("Ativo", P.AZUL), ("IPO", P.ROXO)):
            ws.conditional_formatting.add(rng, FormulaRule(formula=[f'ISNUMBER(SEARCH("{txt}",{sc}2))'],
                                                           font=P.fonte(cor=cor, negrito=True)))

    # ===================== Teses: uma linha por fato, na ordem da história
    if teses:
        ts = P.aba(wb, "Teses")
        linhas, est = [], []
        for t in teses:
            fatos = [("Resumo", "", t["resumo"], ""), ("A gestora", "", t["perfil_gestora"], ""), ("A tese", "", t["tese"], "")]
            for fz in t["fases"]:
                fatos += [(fz["titulo"] or "Fase", fz["periodo"], x["texto"], x["fonte"] or "estimativa") for x in fz["itens"]]
            fatos += [("Número: " + n["rotulo"], "", n["valor"], n["fonte"] or "estimativa") for n in t["numeros"]]
            fatos += [("Como criou valor", "", x, "") for x in t["alavancas"]]
            if t["situacao"]:
                fatos.append(("Situação hoje", "", t["situacao"]["texto"], t["situacao"]["fonte"] or "estimativa"))
            fatos += [("Risco", "", x, "") for x in t["riscos"]]
            fatos += [("Como seria no Brasil (análise)", "", x, "") for x in t["brasil"]]
            for bloco, per, txt, fonte in fatos:
                if txt:
                    linhas.append([t["sponsor"], t["plataforma"], bloco, per, txt, fonte])
                    est.append(fonte == "estimativa")
            linhas.append([None] * 6)                         # uma linha em branco entre os fundos
            est.append(False)
        P.tabela(ts, [("Fundo", 22), ("Plataforma", 24), ("Bloco", 24), ("Período", 12), ("Texto", 90), ("Fonte", 40)],
                 linhas, quebra=(1, 2, 3, 5, 6), fixas=2, filtro=False)
        for k, e in enumerate(est, start=2):
            if e:
                for i in range(1, 7):
                    ts.cell(k, i).font = ambar

    # ===================== Resumo: deals por fundo e setor (COUNTIFS na aba Deals, recalculados ao abrir)
    rs = P.aba(wb, "Resumo")
    sponsors, setores = [], []
    for r in rows:
        if r["sponsor"] not in sponsors:
            sponsors.append(r["sponsor"])
        s = r["setor"] or "(sem setor)"
        if s not in setores:
            setores.append(s)
    tot_col = len(setores) + 2
    P.cabecalho(rs, ["Sponsor", *setores, "Total"], 1, 34, ["txt", *(["centro"] * (len(setores) + 1))])
    dsp, dst = "Deals!$A:$A", "Deals!$C:$C"    # colunas Casa (Sponsor) e Setor na aba Deals
    centro = Alignment(horizontal="center", vertical="center")
    fio = Border(bottom=Side(style="thin", color=P.REGUA))
    for k, sp in enumerate(sponsors):
        rr = 2 + k
        rs.cell(rr, 1, sp).font = P.fonte()
        for j in range(2, tot_col):
            rs.cell(rr, j, f"=COUNTIFS({dsp},$A{rr},{dst},{get_column_letter(j)}$1)")
        rs.cell(rr, tot_col, f"=COUNTIF({dsp},$A{rr})")
        for j in range(1, tot_col + 1):
            c = rs.cell(rr, j)
            c.border = fio if k < len(sponsors) - 1 else Border(bottom=Side(style="medium", color=P.TINTA))
            if j > 1:
                c.font, c.alignment = P.fonte(negrito=j == tot_col), centro
        rs.row_dimensions[rr].height = 20
    trow = 2 + len(sponsors)
    topo = Border(top=Side(style="medium", color=P.TINTA))
    rs.cell(trow, 1, "Total")
    for j in range(2, tot_col):
        rs.cell(trow, j, f"=COUNTIF({dst},{get_column_letter(j)}$1)")
    rs.cell(trow, tot_col, f"=SUM({get_column_letter(tot_col)}2:{get_column_letter(tot_col)}{trow - 1})")
    for j in range(1, tot_col + 1):
        c = rs.cell(trow, j)
        c.font, c.border = P.fonte(negrito=True), topo
        if j > 1:
            c.alignment = centro
    rs.row_dimensions[trow].height = 22
    for j in range(1, tot_col + 1):
        rs.column_dimensions[get_column_letter(j)].width = 26 if j == 1 else 15
    rs.freeze_panes = "B2"

    # ===================== Como ler: a pesquisa e a legenda
    confirmados = sum(1 for r in rows if not r.get("estimado"))
    estimados = len(rows) - confirmados
    blocos = [("h", "A pesquisa"),
              ("kv", "Pesquisa realizada em", meta.get("date", "")),
              ("kv", "Fundos buscados", meta.get("funds_txt", "")),
              ("kv", "Setores buscados", meta.get("sectors_txt", "")),
              ("kv", "Deals", f"{len(rows)} no total · {confirmados} confirmados por fonte · {estimados} estimados"),
              ("kv", "Buscas na web", str(meta.get("searches", "?"))),
              ("h", "Como ler"),
              ("kv", "Deals", "Um deal por linha, agrupado por fundo (Sponsor). Use o filtro do cabeçalho para ver só um setor, "
                              "subsetor ou status."),
              ("kv", "Cores no Status", "Verde = Exited, azul = Ativo no portfólio, roxo = IPO."),
              ("kv", "Linhas em âmbar", "Estimativas, sem fonte confiável. O nome traz \" (est.)\" e a coluna Fonte diz "
                                        "\"estimativa\". Trate como hipótese, não como fato."),
              ("kv", "Coluna Fonte", "Endereço da fonte primária (portfólio do fundo, press release) ou da imprensa financeira."),
              ("kv", "Resumo", "Deals por fundo e setor, contados por fórmula na aba Deals (o Excel recalcula ao abrir).")]
    if teses:
        blocos.append(("kv", "Teses", "Uma linha por fato, na ordem da história de cada fundo. \"Como seria no Brasil\" é "
                                      "análise, não fato."))
    P.pagina(P.aba(wb, "Legenda"), "Investidas PE", "Como ler esta planilha", "", blocos)
    P.salvar(wb, out_path)


class _Slice:
    """Progresso de uma rodada dentro da barra total (rodada 2 de 3 ocupa o terço do meio)."""

    def __init__(self, prog, lo: float, hi: float, prefix: str):
        self.p, self.lo, self.hi, self.prefix = prog, lo, hi, prefix

    def _map(self, v):
        return self.lo + (self.hi - self.lo) * float(v) / 100.0

    def stage(self, label, pct, cap, detail=""):
        self.p.stage(self.prefix + label, self._map(pct), self._map(cap), detail)

    def __getattr__(self, name):
        return getattr(self.p, name)


def run_pe_deals(funds: list[str], sectors: list[str], prog) -> dict:
    seen, clean = set(), []
    for f in (funds or []):
        f = (f or "").strip()
        if f and f.lower() not in seen:
            seen.add(f.lower())
            clean.append(f)
    funds = clean[:MAX_TOTAL]
    sectors = [s.strip() for s in (sectors or []) if s and s.strip()]
    if not funds:
        raise RuntimeError("Selecione pelo menos um fundo.")
    date = _dt.datetime.now().strftime("%d/%m/%Y")
    batches = [funds[i:i + MAX_FUNDS] for i in range(0, len(funds), MAX_FUNDS)]
    rows, teses, searches, done, aviso = [], [], 0, 0, ""
    for k, batch in enumerate(batches):
        lo, hi = 2 + 92 * k / len(batches), 2 + 92 * (k + 1) / len(batches)
        pre = f"Rodada {k + 1} de {len(batches)} · " if len(batches) > 1 else ""
        sp = _Slice(prog, lo, hi, pre) if len(batches) > 1 else prog
        wd = config.UPLOADS_DIR / ("pe_" + uuid.uuid4().hex[:10])
        wd.mkdir(parents=True, exist_ok=True)
        sp.stage("Pesquisando os portfólios dos fundos…", 4, 10)
        try:
            from . import pe_base
            ja = pe_base.conhecidos(batch, sectors)
        except Exception:  # noqa: BLE001 — sem a base, a pesquisa segue como antes
            ja = []
        try:
            file_text, last_result, n_search = ai.engine_run(
                str(wd), _prompt(batch, sectors, date, ja), "deals.json", sp,
                timeout=PE_TIMEOUT, write_label="Consolidando os deals…", effort="medium")
        except claude_cli.CanceledError:
            raise
        except Exception as e:  # noqa: BLE001 — rodada que falha não perde as anteriores
            if not rows:
                raise
            aviso = f"Rodada {k + 1} de {len(batches)} não concluiu ({e}). Os deals das rodadas anteriores foram mantidos."
            break
        searches += n_search or 0
        novos = parse_deals(file_text, last_result, batch, sectors)
        if ja:                                     # os da base entram na planilha; os achados agora têm prioridade
            vistos = {(str(r.get("sponsor", "")).lower(), str(r.get("investida", "")).lower()) for r in novos}
            novos += [dict(d) for d in ja if (d["sponsor"].lower(), d["investida"].lower()) not in vistos]
        rows += novos
        teses += parse_teses(file_text, last_result, batch)
        done += 1
    if not rows:
        raise RuntimeError("A pesquisa não retornou deals. Tente de novo, com menos fundos "
                           "por rodada.")
    meta = {
        "date": date,
        "funds_txt": ", ".join(funds),
        "sectors_txt": ", ".join(sectors) if sectors else "todos",
        "searches": searches,
    }
    prog.stage("Montando a planilha…", 95, 99)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"PE_Deals_{stamp}.xlsx"
    config.ensure_dirs()
    write_xlsx(rows, meta, str(out), teses)
    pdf = ""
    if teses:                                     # o relatório das teses, no mesmo formato do Estudo Setorial
        prog.stage("Montando o relatório das teses…", 97, 99)
        try:
            from .report import build_report
            titulo = "Teses de PE" + (" · " + ", ".join(sectors) if sectors else "")
            rep = build_report(titulo, date, teses_markdown(teses, meta), "Teses_PE", stamp, eyebrow="Investidas PE",
                               subtitle=f"{len(teses)} tese(s) · {len(funds)} fundo(s) · com a fonte de cada fato",
                               kind="pedeals")
            pdf = rep.get("pdf") or ""
        except Exception:  # noqa: BLE001 — sem o PDF, a tela e o Excel continuam com as teses
            pdf = ""
    confirmados = sum(1 for r in rows if not r.get("estimado"))
    return {"output": out.name, "rows": rows, "teses": teses, "pdf": pdf, "searches": searches, "n": len(rows),
            "confirmados": confirmados, "estimados": len(rows) - confirmados,
            "rodadas": len(batches), "rodadas_ok": done, "aviso": aviso}
