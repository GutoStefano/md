"""Relatório da Análise em PDF, paisagem 16:9, a partir do JSON da análise. Não chama a IA.

Layout em templates/analise.html: o navegador mede o texto de verdade, então o corpo tem um só tamanho em
todas as páginas e o que não cabe segue numa página "(cont.)", em vez de encolher. Impressão pelo Edge ou
Chrome já instalado, como nos estudos setoriais. Se nenhum imprimir, fica o HTML, e os dados continuam salvos:
dá para gerar o PDF depois sem gastar cota.
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import config, report, tese
from .marca import stamp as _marca
from .pim_filler import _D, _L, _normalize
from .pptx_filler import _tese_of
from .template_map import FINANCIAL_METRICS

PIM = "PRELIMINARY INVESTMENT MEMORANDUM"
COLUNAS = [
    ("Industry Criteria", [("industry_growth", "Industry Growth >10%"), ("fragmented_market", "Fragmented Market"),
                           ("decentralized", "Decentralized"), ("acyclical", "Acyclical"),
                           ("defensible", "Defensible"), ("mission_critical", "Mission Critical")]),
    ("Financial Criteria", [("rev_growth", "Rev. Growth > 10%"), ("recurring_revenue", "Recurring Revenue"),
                            ("ebitda_margin", "EBITDA margin > 15%"), ("profitable_l3y", "Profitable (L3Y)"),
                            ("leverage", "Leverage < 2x EBITDA"), ("low_capex", "Low CapEx"),
                            ("enterprise_value", "Enterprise Value <100M (@5x EBITDA)")]),
    ("Business Criteria", [("low_customer_conc", "Low Customer Concentration"), ("low_supplier_reliance", "Low Supplier Reliance"),
                           ("competitive_advantage", "Competitive Advantage"), ("easy_to_operate", "Easy to Operate"),
                           ("high_switching_cost", "High Switching Cost"), ("clear_growth_path", "Clear Growth Path"),
                           ("for_sale", "Is the company for sale?")]),
]
CURTAS = [("3. Risks", "risks"), ("4. Product & Services", "products_services"), ("5. Business Model", "business_model")]
LONGAS = [("9. Operations", "operations"), ("10. Suppliers", "suppliers"), ("11. Team", "team"),
          ("12. Regulatory Landscape", "regulatory"), ("13. Growth Opportunities", "growth"), ("14. Exit Strategies", "exit")]
TOPICOS = {
    "market_definition": "Market Definition", "value_chain": "Value Chain", "industry_dynamics": "Industry Dynamics",
    "market_size": "Market Size", "market_drivers": "Market Drivers", "growth_potential": "Growth Potential",
    "regulatory_landscape": "Regulatory Landscape", "customer_segmentation": "Customer Segmentation",
    "revenue_concentration": "Revenue Concentration", "kyc": "KYC", "churn": "Churn",
    "revenue_recurrence": "Revenue Recurrence", "key_account_profiles": "Key Account Profiles",
    "channel_assessment": "Channel Assessment",
}
FONTES_ARQ = {400: "Archivo-Regular.ttf", 700: "Archivo-Bold.ttf"}


def _texto(i) -> str:
    if isinstance(i, dict):
        i = " — ".join(str(v).strip() for v in i.values() if str(v).strip())
    return " ".join(str(i).split())


def _itens(v, mult: int = 1) -> list[str]:
    return [t for t in (_texto(i) for i in _L(v)) if t for _ in range(mult)]


def _rotulos(a: dict):
    """Rótulos com os números da tese e o múltiplo usados NESTA análise (não os da configuração de hoje)."""
    m = tese.label_map(_tese_of(a))
    ev = _D(a.get("_meta")).get("ev_multiple")
    try:
        ev = float(ev) if ev else 5.0
    except (TypeError, ValueError):
        ev = 5.0

    def rot(s: str) -> str:
        for k, v in m.items():
            s = s.replace(k, v)
        if abs(ev - 5.0) > 1e-9:
            s = s.replace("@5x", "@" + config.fmt_multiple(ev))
        return s
    return rot


def _url_http(u) -> str:
    u = str(u or "").strip()
    return u if re.match(r"^https?://", u, re.I) else ""


def _rotulo_fonte(f: dict) -> str:
    return f"{f.get('nome') or 'Fonte'}, {f['ano']}" if f.get("ano") else (f.get("nome") or "Fonte")


def _secao_fontes(a: dict, topo: list[str], numero: int = 15) -> dict | None:
    web = [f for f in _L(a.get("fontes_web")) if isinstance(f, dict)]
    docs = [str(n) for n in _L(_D(a.get("_meta")).get("src_files")) if str(n).strip()]
    if not web and not docs:
        return None
    linhas = []
    if docs:
        linhas.append({"bloco": "docs", "cab": "Documents Reviewed", "itens": docs})
    for i, f in enumerate(web):
        url = _url_http(f.get("url"))
        linhas.append({"bloco": "fonte", "cab": "Web Sources" if i == 0 else "", "rot": _rotulo_fonte(f),
                       "titulo": str(f.get("titulo") or ""), "url": url,
                       "url_txt": url if len(url) <= 120 else url[:117] + "…", "ok": bool(f.get("confirmada"))})
    linhas.append({"bloco": "nota", "txt": "[Análise] indica conclusão do analista a partir dos dados, não um dado publicado."})
    return {"tipo": "linhas", "titulo": f"{numero}. Sources", "topo": topo, "linhas": linhas}


def _secao_precedentes(a: dict, topo: list[str], numero: int) -> dict | None:
    """Casos de PE do setor tirados da Base de Investidas PE (app/pe_base.py), cada um com a fonte."""
    pp = _D(_D(a.get("_meta")).get("precedentes_pe"))
    itens = [d for d in _L(pp.get("itens")) if isinstance(d, dict) and d.get("investida")]
    if not itens:
        return None
    linhas = []
    for i, d in enumerate(itens):
        url = _url_http(d.get("fonte"))
        quando = " · ".join(x for x in (str(d.get("papel") or ""), str(d.get("data_aquisicao") or "").replace("n/d", ""),
                                        str(d.get("status") or "").replace("n/d", ""),
                                        ("saída " + str(d["data_exit"])) if d.get("data_exit") else "") if x)
        titulo = str(d["investida"]) + (f" ({quando})" if quando else "")
        desc = " · ".join(x for x in (str(d.get("subsetor") or ""), str(d.get("descricao") or "")) if x)
        linhas.append({"bloco": "fonte", "cab": "Private Equity Deals in the Sector" if i == 0 else "",
                       "rot": str(d.get("sponsor") or "Fundo"), "titulo": titulo + (f": {desc}" if desc else ""),
                       "url": url, "url_txt": url if len(url) <= 120 else url[:117] + "…", "ok": bool(url)})
    ver = str(pp.get("versao") or "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", ver)
    ver = f"{m[3]}/{m[2]}/{m[1]}" if m else ver
    linhas.append({"bloco": "nota", "txt": "Base de Investidas PE do MergeDesk" + (f" (versão de {ver})" if ver else "")
                   + ": casos de fundos do mesmo setor da empresa (pelo CNAE), escolhidos pela semelhança com a descrição "
                     "dela. Servem de referência para a tese; confira a fonte de cada linha."})
    return {"tipo": "linhas", "titulo": f"{numero}. PE Precedents", "topo": topo, "linhas": linhas}


def _linhas_proprias(a: dict, sc: dict) -> list[dict]:
    """Limites criados pelo usuário, numa página própria logo depois do scorecard: com o número achado e a fonte.
    Só os avaliados nesta análise: relatório antigo não herda os limites configurados hoje."""
    if not isinstance(_D(a.get("_meta")).get("tese"), dict):
        return []
    linhas = []
    for c in _tese_of(a).get("custom_limits") or []:
        d = sc.get(c["id"])
        if not isinstance(d, dict):
            continue
        v = tese.valor_medido(d.get("valor"), c)
        aj = _D(_D(_D(a.get("_meta")).get("ajustes")).get(c["id"]))
        txt = _texto(d.get("justification")) or "Não informado no material."
        if aj.get("para"):
            txt += " " + _linha_ajuste(aj)
        linhas.append({"bloco": "proprio", "prim": not linhas, "quebra": not linhas, "rot": tese.rotulo_proprio(c),
                       "val": tese.fmt_medido(c, v), "txt": txt, "aj": bool(aj.get("para")),
                       "op": {"Y": 0, "N": 1}.get(str(d.get("answer", "?")).upper().strip(), 2)})
    return linhas


CERTEZA = {"alta": "Alta", "media": "Média", "baixa": "Baixa"}
BARREIRAS = {"regulacao_licenca": "Regulação ou licença", "contratos_longos": "Contratos longos",
             "custo_de_troca": "Custo de troca", "rede_ou_escala": "Rede ou escala",
             "know_how_tecnologia": "Know-how ou tecnologia", "marca_reputacao": "Marca ou reputação",
             "capital_ativos": "Capital ou ativos", "exclusividade_concessao": "Exclusividade ou concessão"}
_INTERNO = re.compile(r"financial_metrics|pass_flags|Coerente|Use o MESMO|Use financial|`")


def _regra_limpa(txt: str) -> str:
    """Regra do critério para o leitor: sem as frases internas (nomes de campos e checagens de coerência)."""
    txt = re.sub(r"\s*\([^()]*`[^()]*\)", "", str(txt or ""))
    frases = [f for f in re.split(r"(?<=\.)\s+", txt) if f and not _INTERNO.search(f)]
    return " ".join(frases).strip()


def _t(v) -> str:
    return _texto(v) if v not in (None, "") else ""


def _secao_justificativas(a: dict, sc: dict, rot, topo: list) -> dict:
    """I. Scorecard Rationale: por que cada critério foi marcado, de onde veio a informação, o que faltou e os dados do MergeDesk.

    A certeza (alta/média/baixa) não vira coluna (tirada em 06/12/2026, a pedido): só decide se "O que falta" e "Mudaria a
    resposta" aparecem. Toda justificativa termina com a fonte entre colchetes; sem fonte válida, "[Fonte não indicada]".
    """
    from . import evidencias
    ids = {str(f.get("id") or "").strip().upper() for f in _L(a.get("fontes_web")) if isinstance(f, dict)}
    ev = _D(_D(a.get("_meta")).get("evidencias"))
    barreiras = [b for b in _L(a.get("barreiras")) if isinstance(b, dict) and b.get("evidencia")]
    crises = _D(a.get("crises"))
    ajustes = _D(_D(a.get("_meta")).get("ajustes"))
    linhas = []
    for grupo, itens in COLUNAS:
        for i, (k, r) in enumerate(itens):
            d = _D(sc.get(k))
            op = str(d.get("answer", "?")).upper().strip()
            op = op if op in ("Y", "N", "?") else "?"
            cert = str(d.get("certeza") or "").lower().strip().replace("é", "e")
            extras = []
            aj = _D(ajustes.get(k))
            if aj.get("para"):
                extras.append({"t": "ajuste", "txt": _linha_ajuste(aj)})
            falta = _t(d.get("falta"))
            if falta and (op == "?" or cert == "baixa"):
                extras.append({"t": "falta", "txt": "O que falta: " + falta})
            if k in ev and isinstance(ev[k], dict) and ev[k].get("texto"):
                extras.append({"t": "dado", "txt": "Dado do MergeDesk: " + ev[k]["texto"] + _fonte_oficial(ev[k])})
                aviso = evidencias.confere(k, op, ev[k])
                if aviso:
                    extras.append({"t": "confira", "txt": aviso})
            if k == "defensible" and barreiras:
                extras.append({"t": "barr", "txt": "Barreiras com prova: " + "; ".join(
                    f"{BARREIRAS.get(b.get('tipo'), 'Outra')}: {_t(b.get('evidencia'))}" for b in barreiras[:6])})
            if k == "acyclical":
                emp = [f"{per} {_t(crises.get(c))}" for per, c in (("2015-16:", "crise_2015_16"), ("2020:", "crise_2020"))
                       if _t(crises.get(c)) and "não informado" not in _t(crises.get(c)).lower()]
                if emp:
                    extras.append({"t": "emp", "txt": "Na empresa: " + " · ".join(emp)})
            mudaria = _t(d.get("mudaria"))
            if mudaria and (cert != "alta" or op == "?" or aj.get("para")):   # na certeza alta, a página fica enxuta
                extras.append({"t": "muda", "txt": "Mudaria a resposta: " + mudaria})
            linhas.append({"bloco": "just", "prim": not linhas, "grupo": grupo if i == 0 else "", "rot": rot(r), "op": op,
                           "ia": aj.get("de") if aj.get("para") else "",
                           "txt": _justificativa(d, ids), "extras": extras})
    return {"tipo": "linhas", "titulo": "I. Scorecard Rationale", "topo": topo, "linhas": linhas}


def _justificativa(d: dict, ids: set[str]) -> str:
    """Texto da IA com a fonte no fim (análises antigas não traziam): fonte válida fica, senão "[Fonte não indicada]"."""
    from . import fontes
    txt = _t(d.get("justification"))
    return fontes.conferir_item(txt, ids)[0] if txt else "Não informado no material."


def _fonte_oficial(ev: dict) -> str:
    """' [RAIS 2025, Ministério do Trabalho e Emprego]': a fonte do dado oficial, sem o detalhe entre parênteses."""
    f = " ".join(re.sub(r"\s*\([^)]*\)", "", str(ev.get("fonte") or "")).split())[:80]
    return f" [{f}]" if f else ""


def _data_br(iso) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else ""


def _linha_ajuste(aj: dict) -> str:
    """'Ajustado pelo comitê: N → Y. Por Ana em 03/12/2026: motivo.' (app/ajustes.py)"""
    quem = f"Por {aj.get('por') or 'alguém da equipe'}" + (f" em {_data_br(aj.get('em'))}" if _data_br(aj.get("em")) else "")
    nota = _t(aj.get("nota"))
    return f"Ajustado pelo comitê: {aj.get('de') or '?'} → {aj.get('para')}. {quem}" + (f": {nota}" if nota else ".")


def _secao_metodologia(a: dict, rot, topo: list, numero: int) -> dict:
    """Metodologia: como o Scorecard é feito e a regra escrita de cada critério (com os números da tese usada)."""
    from .template_map import CRITERIA_RUBRIC
    t = _tese_of(a)
    rub = tese.rubric(CRITERIA_RUBRIC, t)
    como = [
        "A IA do MergeDesk lê o material enviado (CIM, demonstrações, planilhas) e pesquisa fontes públicas; cada "
        "item do relatório traz a fonte entre colchetes.",
        "Cada critério tem uma regra escrita (ao lado). Quando existe número, o número decide: valor contra o limite.",
        "Y = atende à regra; N = não atende; ? = o material não traz base para decidir (vira pergunta ao vendedor).",
        "Os limites numéricos vêm da tese do fundo usada nesta análise: " + re.sub(r"^Tese:\s*", "", tese.summary(t)) + ".",
        "Dados do MergeDesk: RAIS do Ministério do Trabalho (estabelecimentos do setor por porte) e séries de volume "
        "do IBGE (crises de 2015-16 e de 2020) entram ao lado das respostas de mercado fragmentado e acíclico. "
        "Quando apontam para o lado contrário, o relatório pede para conferir.",
        "O Scorecard é uma triagem preliminar: a equipe revisa as respostas no MergeDesk, e cada ajuste fica "
        "registrado (quem, quando e por quê) na página das justificativas.",
        "O MergeDesk não decide o deal: a decisão Pass ou Further explore é do comitê do fundo e aparece na "
        "seção III com o nome de quem decidiu.",
    ]
    notas = ["Fonte no fim de cada justificativa: [CIM, p. 12] e [Planilha, aba DRE] são os arquivos enviados; "
             "[F1] é a página da web listada nas fontes; [Análise] é conclusão sem dado publicado por trás.",
             "[Fonte não indicada]: a origem não foi apontada; confira antes de usar.",
             "O que falta: aparece quando o material não traz base para decidir; é o dado a pedir ao vendedor.",
             "Mudaria a resposta: aparece quando a resposta não vem de um número ou fato do material; é o fato "
             "que trocaria a marcação e vale conferir na diligência."]
    reguas = t.get("reguas") or {}
    regras = [f"{rot(r)}{' (régua do fundo)' if reguas.get(k) else ''}: {_regra_limpa(tese.regua_ou_regra(k, rub, t))}"
              for _g, itens in COLUNAS for k, r in itens]
    meio = (len(regras) + 1) // 2
    return {"tipo": "linhas", "titulo": f"{numero}. Methodology", "topo": topo, "linhas": [
        {"cols": "1.25fr 1fr", "gap": 48, "cel": [{"cab": "Como o Scorecard é feito", "itens": como},
                                                  {"cab": "Como ler as justificativas", "itens": notas}]},
        {"cols": "1fr 1fr", "gap": 48, "cel": [{"cab": "A regra de cada critério", "itens": regras[:meio]},
                                               {"cab": "", "itens": regras[meio:]}]},
    ]}


def _decisao(a: dict) -> tuple[str, str, str]:
    """(rótulo, decisão, quem e quando) da seção III. A decisão é humana (app/decisao.py); análise antiga = automático."""
    dec = _D(_D(a.get("_meta")).get("decisao"))
    v = str(a.get("verdict") or "").upper().strip()
    if dec.get("decisao") in ("PASS", "FURTHER EXPLORE"):
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(dec.get("em") or ""))
        quando = f" em {m.group(3)}/{m.group(2)}/{m.group(1)}" if m else ""
        nota = _t(dec.get("nota"))
        return ("DECISÃO DO COMITÊ", "PASS." if dec["decisao"] == "PASS" else "FURTHER EXPLORE.",
                f"Por {dec.get('por') or 'alguém da equipe'}{quando}" + (f". {nota}" if nota else "."))
    if v in ("PASS", "FURTHER EXPLORE"):
        return ("VEREDITO AUTOMÁTICO", "PASS." if v == "PASS" else "FURTHER EXPLORE.",
                "Calculado por uma versão anterior do app; ninguém registrou a decisão.")
    return ("DECISÃO DO COMITÊ", "PENDENTE.", "Registre a decisão no MergeDesk: Pass ou Further explore.")


def montar_dados(a: dict, mult: int = 1) -> dict:
    """Estrutura das páginas, na ordem do relatório. `mult` repete os itens, só no teste de texto longo."""
    _normalize(a)
    rot = _rotulos(a)
    emp = (a.get("company_name") or "Empresa").strip()
    proj = (_D(a.get("_meta")).get("project") or "").strip()
    data = (a.get("date") or "").strip()
    pim = _D(a.get("pim"))
    cod = re.sub(r"^\s*projeto\s+", "", proj, flags=re.I)
    topo1 = [(f"{emp} – Projeto {cod}" if proj else emp).upper(), data]
    topo2 = [emp.upper(), data]
    topo = [PIM, emp.upper()]

    sc = _D(a.get("scorecard"))
    ajustados = {k for k, v in _D(_D(a.get("_meta")).get("ajustes")).items() if _D(v).get("para")}
    colunas = []
    for nome, itens in COLUNAS:
        linhas = []
        for k, r in itens:
            ans = str(_D(sc.get(k)).get("answer", "?")).upper().strip()
            linhas.append({"rot": rot(r), "op": {"Y": 0, "N": 1}.get(ans, 2), "aj": k in ajustados})
        colunas.append({"nome": nome, "linhas": linhas})
    desc = " ".join(str(a.get("business_description") or "").split())
    legenda = "* Ajustado pelo comitê (veja as justificativas)." if ajustados else ""
    secoes = [{"tipo": "linhas", "titulo": "I. Company Scorecard", "topo": topo1,
               "linhas": [{"bloco": "sc", "colunas": colunas, "legenda": legenda},
                          {"bloco": "desc", "txt": desc or "Não informado no material."},
                          *_linhas_proprias(a, sc)]}]
    secoes.append(_secao_justificativas(a, sc, rot, topo1))

    s2 = _D(a.get("slide2"))
    kc, qs = _itens(s2.get("key_considerations"), mult), _itens(s2.get("questions"), mult)
    lk, lq = sum(map(len, kc)), sum(map(len, qs))
    parte = max(0.40, min(0.60, lk / (lk + lq))) if (lk + lq) else 0.5      # coluna com mais texto ganha mais largura
    secoes.append({"tipo": "linhas", "titulo": "II. Considerations & Questions", "topo": topo2,
                   "linhas": [{"cols": f"{parte:.3f}fr {1 - parte:.3f}fr", "gap": 44, "cel": [
                       {"cab": "Key Considerations", "itens": kc}, {"cab": "Questions to Clarify", "itens": qs}]}]})

    rotulo, ver, por = _decisao(a)
    secoes.append({"tipo": "veredito", "titulo": "III. Investment Perspective", "topo": topo2, "veredito": ver,
                   "rotulo": rotulo, "por": por,
                   "itens": _itens(_D(a.get("slide3")).get("bullets"), mult)})
    secoes.append({"tipo": "capa", "empresa": emp.upper(), "data": data})
    # dez/2026: a tese é a de criação de valor (por que comprar e como crescer a empresa depois da compra);
    # os números ficam na página própria "2. Financials". "negrito": o rótulo antes dos dois-pontos sai em negrito.
    secoes.append({"tipo": "lista", "titulo": "1. Investment Thesis", "topo": topo, "negrito": True,
                   "itens": _itens(pim.get("investment_thesis"), mult)})

    fm = _D(a.get("financial_metrics"))
    mets = [{"rot": rot(l), "val": _texto(fm.get(k) or "não informado no CIM")} for l, k in FINANCIAL_METRICS]
    secoes.append({"tipo": "linhas", "titulo": "2. Financials", "topo": topo,
                   "etiqueta": "MÉTRICAS FINANCEIRAS-CHAVE",
                   "linhas": [{"bloco": "metricas", "met": mets[i:i + 2]} for i in range(0, len(mets), 2)]})
    for t, k in CURTAS:
        secoes.append({"tipo": "lista", "titulo": t, "topo": topo, "itens": _itens(pim.get(k), mult)})

    def estruturado(titulo, campo, chaves, tres=False):
        dados = _D(pim.get(campo))
        cel = [{"cab": TOPICOS[c], "itens": _itens(dados.get(c), mult)} for c in chaves]
        if tres:
            linhas = [{"cols": "1fr 1fr 1fr", "gap": 40, "cel": cel}]
        else:
            linhas = [{"cols": "1fr 1fr", "gap": 48, "cel": cel[i:i + 2]} for i in range(0, len(cel), 2)]
        return {"tipo": "linhas", "titulo": titulo, "topo": topo, "linhas": linhas}

    secoes.append(estruturado("6. Market (1/2)", "market", ["market_definition", "value_chain", "industry_dynamics"], True))
    secoes.append(estruturado("6. Market (2/2)", "market", ["market_size", "market_drivers", "growth_potential", "regulatory_landscape"]))
    secoes.append(estruturado("7. Customers (1/2)", "customers", ["customer_segmentation", "revenue_concentration", "kyc"], True))
    secoes.append(estruturado("7. Customers (2/2)", "customers", ["churn", "revenue_recurrence", "key_account_profiles", "channel_assessment"]))

    comp = _D(pim.get("competition"))
    perfis = [p for p in _L(comp.get("profiles")) if isinstance(p, dict)]
    linhas = [{"cols": "1fr 1fr", "gap": 48, "cel": [
        {"cab": "Competitive Dynamics", "itens": _itens(comp.get("dynamics"), mult)},
        {"cab": "Players' Strategic Positioning", "itens": _itens(comp.get("positioning"), mult)}]}]
    for i in range(0, len(perfis), 3):
        linhas.append({"cols": "1fr 1fr 1fr", "gap": 32, "painel": True, "cel": [
            {"cab": _texto(p.get("name")), "itens": _itens(p.get("points"), mult)} for p in perfis[i:i + 3]]})
    secoes.append({"tipo": "linhas", "titulo": "8. Competition", "topo": topo, "linhas": linhas})

    for t, k in LONGAS:
        secoes.append({"tipo": "lista", "titulo": t, "topo": topo, "itens": _itens(pim.get(k), mult)})
    numero = 15
    prec = _secao_precedentes(a, topo, numero)
    if prec:
        secoes.append(prec)
        numero += 1
    fontes = _secao_fontes(a, topo, numero)
    if fontes:
        secoes.append(fontes)
        numero += 1
    secoes.append(_secao_metodologia(a, rot, topo, numero))

    mapa = {}
    for f in _L(a.get("fontes_web")):
        if isinstance(f, dict) and f.get("id"):
            mapa[str(f["id"]).upper()] = {"rot": _rotulo_fonte(f), "url": _url_http(f.get("url")) if f.get("confirmada") else ""}
    return {"titulo": f"{emp} | Preliminary Investment Memorandum", "secoes": secoes, "fontes": mapa}


def _html(dados: dict, m: dict | None = None) -> str:
    """m: modelo do fundo (app/modelo.py), já aplicado em `dados` por modelo.aplicar_analise; None = padrão MergeDesk."""
    faces = []
    for peso, nome in FONTES_ARQ.items():
        b = base64.b64encode((config.ASSETS_DIR / "fonts" / nome).read_bytes()).decode("ascii")
        faces.append(f'@font-face{{font-family:"ArchivoApp";src:url(data:font/ttf;base64,{b}) format("truetype");'
                     f"font-weight:{peso};font-display:block}}")
    bruto = json.dumps(dados, ensure_ascii=False).replace("<", "\\u003c")   # texto do CIM nunca fecha nem abre tag na página
    bruto = bruto.replace("⇒", "→").replace("⇔", "=")      # símbolos que a Archivo não tem (o PDF puxaria outra fonte)
    pagina = (config.RESOURCE_DIR / "templates" / "analise.html").read_text(encoding="utf-8")
    marca = ""
    if m:
        from . import modelo
        marca = modelo.css_analise(m).replace("</", "<\\/")      # só cores, nomes da lista e base64: nunca fecha o <style>
    return pagina.replace("/*FONTES*/", "\n".join(faces)).replace("/*MARCA*/", marca).replace("/*DADOS*/", bruto)


ESPERA_APOS_SAIR = 6.0     # o Edge/Chrome pode encerrar antes de o arquivo aparecer: não desiste na hora


def _impressao(browser: str, html_path: Path, pdf_path: Path, sufixo: str, limite: float) -> str:
    """Uma tentativa de impressão. Devolve "" se o PDF saiu, ou o motivo da falha."""
    perfil = tempfile.mkdtemp(prefix="mergedesk_pdf_")
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--no-first-run",
           "--disable-extensions", "--no-default-browser-check", "--virtual-time-budget=10000",
           f"--user-data-dir={perfil}", f"--print-to-pdf={pdf_path}", html_path.as_uri() + sufixo]
    pr = None
    try:
        pdf_path.unlink(missing_ok=True)
        pr = subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0, ultimo, estavel, saiu = time.time(), -1, 0.0, None
        while time.time() - t0 < limite:
            tam = pdf_path.stat().st_size if pdf_path.exists() else -1
            if saiu is None and pr.poll() is not None:
                saiu = time.time()
            if tam > 2000 and tam == ultimo:           # o arquivo parou de crescer
                estavel += 0.25
                if estavel >= (0.5 if saiu else 1.5):
                    return ""
            else:
                estavel = 0.0
            ultimo = tam
            if saiu and time.time() - saiu > ESPERA_APOS_SAIR:
                return f"encerrou com código {pr.returncode} sem gerar o arquivo"
            time.sleep(0.25)
        return f"passou de {int(limite)} s"
    except Exception as e:  # noqa: BLE001
        return str(e) or e.__class__.__name__
    finally:
        if pr is not None and pr.poll() is None:
            pr.kill()
            try:
                pr.wait(timeout=10)
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(perfil, ignore_errors=True)


def _imprimir(html_path: Path, pdf_path: Path, sufixo: str = "") -> bool:
    """Imprime com o navegador, com uma segunda tentativa. O layout roda em JavaScript, então espera o tempo virtual."""
    for browser in report._browser_candidates():
        reserva = "webview" in Path(browser).name.lower()
        for _ in range(1 if reserva else 2):
            motivo = _impressao(browser, html_path, pdf_path, sufixo, 25 if reserva else 90)
            if not motivo:
                return True
            try:
                with (config.OUTPUTS_DIR / "_last_run.log").open("a", encoding="utf-8") as fh:
                    fh.write(f"\n[pdf análise] {Path(browser).name}: {motivo}\n")
            except Exception:  # noqa: BLE001
                pass
    return False


def _propriedades(pdf_path: Path, titulo: str, autor: str = "") -> None:
    """Propriedades do arquivo: MergeDesk (ou o nome do fundo, no modelo dele), não o navegador que imprimiu."""
    from pypdf import PdfWriter
    w = PdfWriter(clone_from=str(pdf_path))
    w.add_metadata({"/Title": titulo, "/Author": autor or "MergeDesk", "/Creator": "MergeDesk",
                    "/Producer": "MergeDesk", "/Subject": "Scorecard e PIM"})
    tmp = pdf_path.with_suffix(".tmp")
    with open(tmp, "wb") as fh:
        w.write(fh)
    tmp.replace(pdf_path)


def renderizar(dados: dict, pasta: Path, nome: str, teste: bool = False, m: dict | None = None) -> tuple[Path | None, dict]:
    """Só imprime (sem propriedades nem marca). Com teste=True, devolve as medidas que o layout fez."""
    from pypdf import PdfReader
    pasta.mkdir(parents=True, exist_ok=True)
    hp, pp = pasta / f"{nome}.html", pasta / f"{nome}.pdf"
    hp.write_text(_html(dados, m), encoding="utf-8")
    if not _imprimir(hp, pp, "#teste" if teste else ""):
        return None, {}
    r = PdfReader(str(pp))
    info = {"paginas_pdf": len(r.pages), "tam_pol": (round(float(r.pages[0].mediabox.width) / 72, 3),
                                                     round(float(r.pages[0].mediabox.height) / 72, 3))}
    if teste:
        info.update(json.loads(str((r.metadata or {}).get("/Title") or "{}")))
    return pp, info


def fill(analysis: dict, out_path) -> dict:
    """Gera o PDF em `out_path`. Sem navegador que imprima, salva o HTML ao lado e avisa no retorno."""
    out = Path(out_path)
    analysis = analysis if isinstance(analysis, dict) else {}
    if analysis.get("cnae_principal") and not _D(analysis.get("_meta")).get("evidencias"):
        from . import evidencias                   # análise que não passou pelo job (ex.: conector do Claude): busca agora
        evidencias.aplicar(analysis)
    dados = montar_dados(analysis)
    from . import modelo
    m, _ = modelo.atual()                          # modelo do fundo (Config › Modelo dos relatórios), se houver
    if m:
        modelo.aplicar_analise(dados, m)
    tmp = Path(tempfile.mkdtemp(prefix="mergedesk_analise_"))
    try:
        pp, info = renderizar(dados, tmp, "r", m=m)
        if pp is None:
            hp = out.with_suffix(".html")
            shutil.copyfile(tmp / "r.html", hp)
            _marca(hp)
            return {"pdf": None, "html": hp.name, "output": hp.name, "pdf_ok": False, "paginas": 0}
        _propriedades(pp, dados["titulo"], (m or {}).get("nome", ""))
        shutil.copyfile(pp, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _marca(out)                                    # marca d'água invisível (licença que gerou)
    return {"pdf": out.name, "html": None, "output": out.name, "pdf_ok": True, "paginas": info.get("paginas_pdf", 0)}


def gerar_de_json(json_path) -> dict:
    """PDF de uma análise já feita, a partir dos dados salvos: não usa IA nem cota. Fica na pasta de saídas deste PC."""
    jp = Path(json_path)
    a = json.loads(jp.read_text(encoding="utf-8"))
    meta = a.setdefault("_meta", {})
    meta.setdefault("kind", "scorecard")
    if meta["kind"] == "scorecard":                 # o que a equipe registrou depois: ajustes e decisão (app/ajustes.py)
        from . import ajustes
        ajustes.sobrepor(a, jp.stem)
    config.ensure_dirs()
    res = fill(a, config.OUTPUTS_DIR / f"{jp.stem}.pdf")
    if res.get("pdf_ok"):
        destino = config.OUTPUTS_DIR / jp.name
        destino.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
        m = re.match(r"^(.*)_(\d{8}_\d{6})$", jp.stem)
        if m:
            config.mirror_outputs(m.group(1), m.group(2))
    return res
