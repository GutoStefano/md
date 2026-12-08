"""Raio-X Jurídico — varredura de passivos e riscos que podem matar um deal.

Input: CNPJ (+ opcional nome). O motor Pro pesquisa a web e faz uma varredura
SISTEMÁTICA do histórico de risco da empresa E DOS SÓCIOS (QSA), por categoria
(fiscal, trabalhista, cível, recuperação judicial, protestos, ambiental, sanções,
criminal/compliance, regulatório, reputação), classificando cada achado por
severidade e com FONTE (URL) obrigatória. O app monta o relatório do MergeDesk.

HONESTIDADE (crítico): é uma varredura por FONTES PÚBLICAS na web — NÃO substitui
certidões oficiais (CND, cartórios, tribunais) nem a DD jurídica formal, e
"nada encontrado" ≠ atestado de inexistência. Isso vai explícito no relatório.
Nada é inventado: achado sem fonte não entra.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import uuid
from pathlib import Path

from . import config, claude_cli, ai
from .report import build_report
from .util import sanitize_company, region_to_uf

LEGAL_TIMEOUT = 2400  # varredura EXAUSTIVA (muitas categorias + sócios + detalhe por processo)

# categorias fixas — o relatório sempre mostra TODAS (mesmo "nada encontrado"),
# pra ser um raio-x completo, não só uma lista de achados.
CATEGORIES = [
    "Fiscal — Dívida Ativa / tributos",
    "Trabalhista — processos e passivos",
    "Reclamações de funcionários (Glassdoor / clima)",
    "Cível — execuções e litígios",
    "Reclamações de clientes (Reclame Aqui / Procon / consumidor)",
    "Recuperação judicial / Falência / Insolvência",
    "Protestos (CENPROT / cartórios)",
    "Ambiental (IBAMA / autos / embargos)",
    "Sanções / Idoneidade (CEIS · CNEP · CEPIM · CADE · CVM)",
    "Criminal / Compliance / Lavagem / Corrupção",
    "Regulatório (agência do setor)",
    "Reputação / Imprensa negativa",
    "Sócios (QSA) — histórico individual",
]

# palavras-chave → categoria (tolera variações no texto que o motor devolve)
_CAT_HINTS = [
    (CATEGORIES[0], ["fiscal", "dívida ativa", "divida ativa", "tribut", "pgfn", "icms", "imposto"]),
    (CATEGORIES[2], ["funcionário", "funcionario", "glassdoor", "clima", "empregado", "colaborador"]),
    (CATEGORIES[4], ["cliente", "reclame aqui", "procon", "consumidor", "consumer"]),
    (CATEGORIES[1], ["trabalhista", "tst", "trt", "passivo trabalh"]),
    (CATEGORIES[5], ["recupera", "falência", "falenc", "insolv", "rj "]),
    (CATEGORIES[6], ["protesto", "cenprot", "cartório", "cartorio"]),
    (CATEGORIES[7], ["ambient", "ibama", "embargo"]),
    (CATEGORIES[8], ["sanç", "sanc", "idonei", "cade", "cvm", "ceis", "cnep", "cepim", "bacen"]),
    (CATEGORIES[9], ["criminal", "lavagem", "corrup", "penal", "polícia", "policia"]),
    (CATEGORIES[10], ["regulat", "anvisa", "aneel", "ans ", "anatel", "agência", "agencia"]),
    (CATEGORIES[11], ["reputa", "imprensa", "escândalo", "escandalo", "notícia", "noticia"]),
    (CATEGORIES[12], ["sócio", "socio", "qsa", "acionista", "controlador"]),
    (CATEGORIES[3], ["cível", "civel", "execução", "execucao", "litígio", "litigio", "cobrança"]),
]

_SEV = {  # normaliza a severidade que o motor devolver
    "alta": "alta", "high": "alta", "grave": "alta", "critica": "alta", "crítica": "alta",
    "media": "media", "média": "media", "medium": "media", "moderada": "media",
    "baixa": "baixa", "low": "baixa", "leve": "baixa",
    "nenhuma": "nenhuma", "none": "nenhuma", "nada": "nenhuma", "": "nenhuma",
}
_SEV_LABEL = {"alta": "Alta", "media": "Média", "baixa": "Baixa",
              "nenhuma": "Nada encontrado"}
_SEV_RANK = {"alta": 3, "media": 2, "baixa": 1, "nenhuma": 0}


def _norm_sev(v) -> str:
    return _SEV.get(re.sub(r"\s+", "", str(v or "").strip().lower()), "baixa")


def _prompt(cnpj_fmt: str, name_hint: str, date: str) -> str:
    name_line = (f"- Nome informado pelo usuário: {name_hint}\n" if name_hint else "")
    cats = "\n".join(f"  - {c}" for c in CATEGORIES)
    example = json.dumps({
        "target": {
            "cnpj": cnpj_fmt, "razao_social": "Razão social (ou null)",
            "nome_fantasia": "Nome fantasia ou null",
            "atividade": "O que a empresa faz", "setor": "Setor",
            "regiao": "UF / cidade", "situacao": "situação cadastral RFB (ativa/baixada/etc.)",
            "socios": ["Nome do Sócio 1", "Nome do Sócio 2"], "found": True,
        },
        "findings": [{
            "categoria": "uma das categorias listadas (texto exato)",
            "sujeito": "empresa  OU  'sócio: Fulano de Tal'",
            "severidade": "alta | media | baixa | nenhuma",
            "achado": "rótulo curto do achado (ex.: 'Ação trabalhista por horas extras')",
            "motivo": "O PORQUÊ — o que se alega / a causa do processo ou da reclamação, específico",
            "parte": "ré | autora | — (a empresa é ré ou autora?)",
            "numero_processo": "nº do processo, se houver, ou null",
            "orgao": "vara/tribunal/órgão (ex.: 2ª Vara do Trabalho de SP; TJSP; CVM) ou null",
            "status_processo": "em andamento | em aberto | encerrado | arquivado | acordo | n/d",
            "valor": "valor da causa/condenação se divulgado (ex.: 'R$ 1,2 mi') ou null",
            "data": "data/ano do fato, se houver, ou null",
            "fonte_url": "URL real que comprova (ou null se não achou nada nesta categoria)",
            "fonte_nome": "ex.: PGFN, TJSP, JusBrasil, Reclame Aqui, Glassdoor, Valor",
        }],
        "resumo_risco": "2-4 frases: há deal-breakers? quais os piores achados e por quê?",
        "confidence": "baixa | media | alta",
    }, ensure_ascii=False, indent=2)

    return f"""Você é um analista de DUE DILIGENCE de um fundo de investimento fazendo \
um RAIO-X JURÍDICO/DE RISCO de uma empresa-alvo — o objetivo é achar "esqueletos no armário" \
que possam MATAR o deal.

EMPRESA-ALVO
- CNPJ: {cnpj_fmt}
{name_line}- Data: {date}

PASSO 1 — Identifique a empresa pelo CNPJ (WebSearch/WebFetch em consultas de CNPJ: \
casadosdados, cnpj.biz, receitaws, etc.): razão social, nome fantasia, atividade, setor, \
UF, situação cadastral e, MUITO IMPORTANTE, os SÓCIOS (QSA) — nomes das pessoas.

PASSO 2 — Faça uma VARREDURA EXAUSTIVA por CADA categoria, pesquisando a empresa E CADA SÓCIO. \
O usuário quer ENCONTRAR TUDO — não pare no primeiro achado; abra as páginas e detalhe.
{cats}

SEJA ESPECÍFICO EM CADA PROCESSO/RECLAMAÇÃO (o mais importante):
- MOTIVO: explique O PORQUÊ — o que exatamente se alega (ex.: "horas extras não pagas", \
"produto com defeito / cobrança indevida", "dano ambiental por descarte", "fraude contábil"). \
Não escreva só "ação trabalhista": diga do que se trata.
- STATUS: diga se o processo está EM ANDAMENTO / EM ABERTO ou já ENCERRADO/arquivado/acordo.
- Preencha numero_processo, orgao (vara/tribunal), parte (a empresa é RÉ ou AUTORA?) e valor quando houver.
- VOLUME: se houver muitos processos numa categoria, quantifique ("~1.200 ações trabalhistas") \
e destaque os mais graves/representativos, cada um com o motivo.

FUNCIONÁRIOS E CLIENTES (não esqueça — o usuário pediu explicitamente):
- FUNCIONÁRIOS: Glassdoor (nota, % que recomenda, e as QUEIXAS recorrentes — gestão, salário, \
assédio, rotatividade); padrões nas ações trabalhistas (o que os empregados mais alegam).
- CLIENTES: Reclame Aqui (nota, índice de solução, reputação, nº de reclamações e a NATUREZA \
delas), Procon, ações de consumidor. Descreva o TIPO de reclamação, não só a nota.

ONDE PROCURAR (fontes públicas reais):
- Fiscal: Lista de Devedores da PGFN / Dívida Ativa; dívida estadual/municipal.
- Trabalhista/Cível/Execuções/RJ/Falência: JusBrasil, Escavador, tribunais (TJ/TRT/TST), imprensa; \
"Lista Suja" do Trabalho Escravo (MTE).
- Protestos: CENPROT. Ambiental: IBAMA. Sanções: Portal da Transparência (CEIS/CNEP/CEPIM), CADE, CVM, BACEN.
- Criminal/Compliance: processos e operações; PEP dos sócios. Regulatório: a agência do setor.
- Reputação: imprensa negativa. Funcionários: Glassdoor. Clientes: Reclame Aqui, Procon.

REGRAS (CRÍTICAS — isto decide um investimento; dado falso destrói o deal ou difama a empresa):
- Só registre achados REAIS, cada um com fonte_url (link que comprova). SEM fonte = NÃO invente \
(nem número de processo, nem valor). Não achou o dado de um campo? Use null nele.
- Se numa categoria não achar NADA, emita UM finding com severidade "nenhuma", achado "Nada \
encontrado em fontes públicas nesta busca" e fonte_url null. (NÃO é atestado de inexistência.)
- Severidade: "alta" = pode MATAR/inviabilizar ou precificar pesado (RJ em curso, dívida vultosa, \
trabalho escravo, fraude/crime do sócio, passivo/condenações sistêmicos, reputação de cliente péssima); \
"media" = risco relevante a mitigar; "baixa" = atenção menor.
- Confirme que o processo/registro é MESMO da empresa/sócio certo (CNPJ/CPF/nome + cidade).
- Seja EXAUSTIVO: use até ~30 buscas/fetches; effort médio; abra as páginas para pegar o motivo e o status.

FORMATO E EXECUÇÃO
- Use Write UMA vez para salvar 'raiox.json' contendo APENAS um JSON válido neste formato:
{example}
- Depois de escrever 'raiox.json', ENCERRE. Não responda em texto solto."""


def _to_str(v):
    return "" if v is None else str(v).strip()


def parse_legal(file_text: str | None, last_result: str, cnpj_fmt: str) -> dict:
    """JSON do motor → estrutura pronta pro relatório. Função pura (testável)."""
    data = None
    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    data = data or {}
    target = data.get("target", {}) or {}
    target.setdefault("cnpj", cnpj_fmt)

    raw = data.get("findings") or []
    findings = []
    for f in raw:
        if not isinstance(f, dict):
            continue
        sev = _norm_sev(f.get("severidade"))
        findings.append({
            "categoria": _to_str(f.get("categoria")) or "Outros",
            "sujeito": _to_str(f.get("sujeito")) or "empresa",
            "severidade": sev,
            "achado": _to_str(f.get("achado")) or "—",
            "motivo": _to_str(f.get("motivo")),
            "parte": _to_str(f.get("parte")),
            "numero_processo": _to_str(f.get("numero_processo")),
            "orgao": _to_str(f.get("orgao")),
            "status_processo": _to_str(f.get("status_processo")),
            "valor": _to_str(f.get("valor")),
            "data": _to_str(f.get("data")),
            "fonte_url": _to_str(f.get("fonte_url")),
            "fonte_nome": _to_str(f.get("fonte_nome")) or ("fonte" if f.get("fonte_url") else ""),
        })

    # garante que TODAS as categorias apareçam (raio-x completo)
    by_cat = {}
    for f in findings:
        by_cat.setdefault(_match_cat(f["categoria"]), []).append(f)
    matrix = []
    for cat in CATEGORIES:
        items = by_cat.get(cat, [])
        real = [i for i in items if i["severidade"] != "nenhuma"]
        worst = max((i["severidade"] for i in real),
                    key=lambda s: _SEV_RANK[s]) if real else "nenhuma"
        matrix.append({"categoria": cat, "severidade": worst,
                       "n_achados": len(real), "itens": items})

    n_alta = sum(1 for f in findings if f["severidade"] == "alta")
    n_media = sum(1 for f in findings if f["severidade"] == "media")
    n_baixa = sum(1 for f in findings if f["severidade"] == "baixa")
    if n_alta:
        veredito, vlabel = "critico", "RISCO ALTO — possíveis deal-breakers"
    elif n_media:
        veredito, vlabel = "atencao", "RISCO MÉDIO — pontos relevantes a mitigar"
    elif n_baixa:
        veredito, vlabel = "leve", "RISCO BAIXO — só pontos de atenção menores"
    else:
        veredito, vlabel = "limpo", "Nada relevante encontrado em fontes públicas"

    return {
        "target": target,
        "findings": findings,
        "matrix": matrix,
        "resumo_risco": _to_str(data.get("resumo_risco")),
        "confidence": _to_str(data.get("confidence")) or "baixa",
        "counts": {"alta": n_alta, "media": n_media, "baixa": n_baixa,
                   "total": n_alta + n_media + n_baixa},
        "veredito": veredito, "veredito_label": vlabel,
    }


def _match_cat(c: str) -> str:
    """Casa a categoria devolvida com uma da lista fixa (tolera variações)."""
    cl = (c or "").lower()
    for cat, kws in _CAT_HINTS:                 # palavras-chave distintivas primeiro
        if any(k in cl for k in kws):           # (evita "clientes" cair em "funcionários")
            return cat
    for cat in CATEGORIES:                       # fallback: nome exato/contido
        if cl and (cl in cat.lower() or cat.lower() in cl):
            return cat
    return CATEGORIES[-1]


# --------------------------------------------------------------------------- #
# relatório markdown → PDF do MergeDesk
# --------------------------------------------------------------------------- #
def _build_md(d: dict, cnpj_fmt: str, date: str) -> str:
    t = d["target"]
    L: list[str] = []

    L.append("## 1. Empresa e sócios\n")
    L.append(f"- **Razão social:** {t.get('razao_social') or 'não identificada'}")
    if t.get("nome_fantasia"):
        L.append(f"- **Nome fantasia:** {t['nome_fantasia']}")
    L.append(f"- **CNPJ:** {t.get('cnpj', cnpj_fmt)}")
    if t.get("atividade"):
        L.append(f"- **Atividade:** {t['atividade']}")
    if t.get("situacao"):
        L.append(f"- **Situação cadastral:** {t['situacao']}")
    if t.get("regiao"):
        L.append(f"- **Região:** {t['regiao']}")
    socios = t.get("socios") or []
    if socios:
        L.append(f"- **Sócios (QSA) verificados:** {', '.join(str(s) for s in socios)}")
    L.append("")

    L.append("## 2. Veredito de risco\n")
    L.append(f"**{d['veredito_label']}**\n")
    c = d["counts"]
    L.append(f"- Alta: **{c['alta']}**  ·  Média: **{c['media']}**  ·  "
             f"Baixa: **{c['baixa']}**  (achados relevantes: {c['total']})")
    L.append(f"- Confiança da varredura: **{d['confidence']}**")
    if d.get("resumo_risco"):
        L.append(f"\n{d['resumo_risco']}")
    L.append("")

    L.append("## 3. Matriz de risco (varredura completa)\n")
    L.append("| Categoria | Severidade | Achados |")
    L.append("|-----------|-----------|--------:|")
    for m in d["matrix"]:
        L.append(f"| {m['categoria']} | {_SEV_LABEL[m['severidade']]} | {m['n_achados']} |")
    L.append("")

    L.append("## 4. Detalhamento dos achados (por categoria)\n")
    any_real = False
    for m in d["matrix"]:
        reais = [i for i in m["itens"] if i["severidade"] != "nenhuma"]
        if not reais:
            continue
        any_real = True
        reais.sort(key=lambda f: _SEV_RANK[f["severidade"]], reverse=True)
        L.append(f"### {m['categoria']}\n")
        for f in reais:
            emoji = _SEV_LABEL[f["severidade"]].split()[0]
            suj = f"" if f["sujeito"] in ("", "empresa") else f" _({f['sujeito']})_"
            parts = [f"**{emoji} {f['achado']}**{suj}"]
            if f.get("motivo"):
                parts.append(f"**Motivo:** {f['motivo'][:320]}")
            proc = []
            if f.get("numero_processo"):
                proc.append(f"proc. {f['numero_processo']}")
            if f.get("orgao"):
                proc.append(f["orgao"])
            if f.get("parte") and f["parte"] not in ("—", "-"):
                proc.append(f"parte: {f['parte']}")
            if f.get("status_processo"):
                proc.append(f"**status: {f['status_processo']}**")
            if f.get("valor"):
                proc.append(f"valor: {f['valor']}")
            if proc:
                parts.append(" · ".join(proc))
            src = (f"[{f['fonte_nome'] or 'link'}]({f['fonte_url']})"
                   if f["fonte_url"] else "sem link")
            parts.append("Fonte: " + src + (f" · {f['data']}" if f.get("data") else ""))
            L.append("- " + " — ".join(parts))
        L.append("")
    if not any_real:
        L.append("_Nenhum achado relevante em fontes públicas nesta varredura._\n")

    L.append("## 5. Limitações (leia antes de decidir)\n")
    L.append(
        "Este é um **raio-x preliminar por fontes públicas na web** — NÃO substitui as "
        "**certidões oficiais** (CND federal/estadual/municipal, certidões cíveis/criminais/"
        "trabalhistas dos cartórios e tribunais, certidão de protesto) nem a **due diligence "
        "jurídica formal** feita por advogado. **\"Nada encontrado\" não é atestado de que o "
        "problema não existe** — apenas que a busca não o localizou publicamente. Todo achado "
        "traz a fonte: **confirme cada um na fonte oficial antes de qualquer decisão.**")
    return "\n".join(L)


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def _gov_brl(v) -> str:
    try:
        v = float(v)
    except Exception:
        return "R$ 0"
    if v >= 1e9:
        return f"R$ {v/1e9:.2f} bi".replace(".", ",")
    if v >= 1e6:
        return f"R$ {v/1e6:.1f} mi".replace(".", ",")
    if v >= 1e3:
        return f"R$ {v/1e3:.0f} mil"
    return f"R$ {v:.0f}"


def _br_date(s) -> str:
    s = str(s or "")
    return f"{s[8:10]}/{s[5:7]}/{s[:4]}" if len(s) >= 10 and s[4] == "-" and s[7] == "-" else s


def _gov_extra_md(gov: dict) -> list:
    """Certidão consolidada do TCU e bases PGFN, IBAMA e MTE no relatório (tabelas factuais, com a posição da base)."""
    from . import govdata
    L = []
    tcu = gov.get("certidoes") or {}
    if tcu.get("ok"):
        L += ["### Certidão consolidada (TCU · CNJ · CGU)", "", "| Cadastro | Emissor | Situação |", "| --- | --- | --- |"]
        for i in tcu.get("itens") or []:
            sit = {"NADA_CONSTA": "Nada consta", "CONSTA": "**CONSTA**", "SISTEMA_INDISPONIVEL": "Sistema indisponível"}.get(i.get("situacao"), i.get("situacao"))
            L.append(f"| {i.get('descricao', '')} | {i.get('emissor', '')} | {sit} |")
        L.append("")
    b = (gov.get("dd") or {}).get("bases") or {}
    pg = b.get("pgfn") or {}
    if pg.get("ver"):
        L.append(f"### Dívida ativa da União (PGFN · posição {govdata.dd_ver(pg['ver'])})")
        r = pg.get("rec")
        if r:
            L.append(f"**{_gov_brl(r.get('v'))}** em **{r.get('n')} inscrições** ({r.get('aj', 0)} ajuizadas), somando matriz e filiais"
                     + (f"; a mais antiga é de {_br_date(r['de'])}" if r.get("de") else "") + ".")
            L += ["", "| Situação | Inscrições | Valor |", "| --- | --- | --- |"]
            for k, lbl in (("cb", "Em cobrança"), ("ng", "Parcelada / negociada"), ("ga", "Garantida"), ("su", "Suspensa por decisão judicial"), ("ou", "Outras")):
                if k in (r.get("s") or {}):
                    n, v = r["s"][k]
                    L.append(f"| {lbl} | {n} | {_gov_brl(v)} |")
            org = [f"{lbl}: {_gov_brl(r['o'][k][1])}" for k, lbl in (("np", "tributária"), ("pv", "previdenciária"), ("fg", "FGTS")) if k in (r.get("o") or {})]
            if org:
                L += ["", "Origem: " + " · ".join(org) + "."]
        else:
            L.append("Nenhuma inscrição em dívida ativa da União para a raiz do CNPJ.")
        L.append("")
    ib = b.get("ibama") or {}
    if ib.get("ver"):
        L.append("### Meio ambiente (IBAMA)")
        r = ib.get("rec")
        if r:
            L.append(f"**{r.get('an', 0)} autos de infração** ({_gov_brl(r.get('av'))} em multas"
                     + (f", o último em {_br_date(r['ad'])}" if r.get("ad") else "") + f") e **{r.get('en', 0)} embargos ativos**"
                     + (f" ({r.get('ea')} ha)" if r.get("en") else "") + ".")
            if r.get("ul"):
                L += ["", "| Data | Infração | Local | Multa |", "| --- | --- | --- | --- |"]
                for a in r["ul"]:
                    L.append(f"| {_br_date(a.get('d')) or '—'} | {a.get('t') or '—'} | {a.get('m') or '—'} | {_gov_brl(a.get('v'))} |")
        else:
            L.append("Nenhum auto de infração nem embargo ativo do IBAMA para a raiz do CNPJ.")
        L.append("")
    mt = b.get("mte") or {}
    if mt.get("ver"):
        L.append(f"### Trabalho escravo (Cadastro de Empregadores do MTE · {govdata.dd_ver(mt['ver'])})")
        r = mt.get("rec")
        if r:
            for it in r.get("it") or []:
                L.append(f"**CONSTA** — {it.get('tr')} trabalhador(es), CNAE {it.get('cnae')}, decisão em {it.get('dec')}"
                         + (f", inclusão no cadastro em {it['inc']}" if it.get("inc") else "") + ".")
        else:
            L.append("Não consta no cadastro.")
        L.append("")
    return L


def _gov_md(gov: dict) -> str:
    """Seção factual (Portal da Transparência/CGU) anexada ao raio-x."""
    if not gov:
        return ""
    sanc = gov.get("sancoes") or {}
    contr = gov.get("contratos") or {}
    peps = gov.get("peps") or []
    ceis, cnep = sanc.get("ceis") or [], sanc.get("cnep") or []
    L = ["## Due Diligence Governamental (CGU · TCU · PGFN · IBAMA · MTE)",
         "*Dados oficiais do governo federal, consultados no dia do relatório.*", ""]
    L += _gov_extra_md(gov)
    if "sancoes" not in gov:                           # CGU indisponível: fica só com TCU/PGFN/IBAMA/MTE
        return "\n".join(L)

    L.append("### Sanções (CEIS / CNEP)")
    if ceis or cnep:
        L.append(f"**{len(ceis)}** em CEIS (inidôneas/suspensas) e **{len(cnep)}** em CNEP (Lei Anticorrupção).")
        L.append("")
        L.append("| Base | Tipo | Órgão | Período |")
        L.append("| --- | --- | --- | --- |")
        for tag, rows in (("CEIS", ceis), ("CNEP", cnep)):
            for s in rows[:8]:
                L.append(f"| {tag} | {s.get('tipo','')} | {s.get('orgao','')} | {s.get('inicio','')}–{s.get('fim','')} |")
    else:
        L.append("Nenhuma sanção encontrada para o CNPJ nas bases CEIS/CNEP.")
    L.append("")

    L.append("### Exposição a contratos públicos federais")
    if contr.get("count"):
        cap = "+" if contr.get("capped") else ""
        L.append(f"**{contr['count']}{cap} contratos** como fornecedor · total **{_gov_brl(contr.get('total'))}**.")
        L.append("")
        L.append("> Atenção: avalie a concentração de receita em contratos públicos "
                 "(dependência de licitação, prazos de pagamento do setor público, risco político/eleitoral).")
        if contr.get("orgaos"):
            L.append("")
            L.append("| Órgão contratante | Valor |")
            L.append("| --- | --- |")
            for o in contr["orgaos"][:6]:
                L.append(f"| {o.get('nome','')} | {_gov_brl(o.get('valor'))} |")
    else:
        L.append("Nenhum contrato federal encontrado para o CNPJ (pode haver contratos "
                 "estaduais/municipais fora desta base).")
    L.append("")

    if peps:
        L.append("### Sócios x PEP (pessoas expostas politicamente)")
        L.append("*Correspondência por nome — confirme por CPF, pode ser homônimo.*")
        L.append("")
        L.append("| Sócio | Função / Órgão | Período |")
        L.append("| --- | --- | --- |")
        for p in peps[:8]:
            L.append(f"| {p.get('socio','')} | {p.get('funcao','')} {p.get('orgao','')} | {p.get('inicio','')}–{p.get('fim','')} |")
        L.append("")
    return "\n".join(L)


def run_legal(cnpj: str, name_hint: str, prog) -> dict:
    digits = re.sub(r"\D", "", cnpj or "")
    if len(digits) != 14:
        raise RuntimeError("Informe um CNPJ válido (14 dígitos).")
    cnpj_fmt = f"{digits[0:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:14]}"

    wd = config.UPLOADS_DIR / ("lex_" + uuid.uuid4().hex[:10])
    wd.mkdir(parents=True, exist_ok=True)
    date = _dt.datetime.now().strftime("%d/%m/%Y")

    prog.stage("Consultando a Receita Federal (empresa + sócios)…", 2, 5)
    from . import pubdata
    rfb = pubdata.cnpj(digits)
    name = (name_hint or "").strip() or (rfb.get("razao_social") if rfb else "")

    # due diligence governamental (Portal da Transparência) — sanções, contratos
    # públicos e PEP dos sócios; só roda se houver chave configurada.
    gov_data = {}
    try:
        from . import govdata
        prog.stage("Consultando bases oficiais (CGU, TCU, PGFN, IBAMA e MTE)…", 3, 8)
        socios = [s.get("nome") for s in (rfb or {}).get("socios", []) if s.get("nome")]
        gov = govdata.dossier(digits, socios)
        gov_data = gov.get("data") or {}
        gov_brief = gov.get("brief") or ""
    except Exception:
        gov_brief = ""

    prog.stage("Varrendo passivos e riscos (empresa + sócios)…", 5, 8)
    prompt = _prompt(cnpj_fmt, name, date)
    if gov_brief:
        prompt = gov_brief + "\n\n" + prompt
    if rfb:
        prompt = pubdata.rfb_brief(rfb) + "\n\n" + prompt
    file_text, last_result, searches = ai.engine_run(
        str(wd), prompt, "raiox.json", prog, timeout=LEGAL_TIMEOUT,
        write_label="Montando o raio-x…", effort="medium")

    d = parse_legal(file_text, last_result, cnpj_fmt)
    if not d["target"].get("razao_social") and not d["findings"]:
        raise RuntimeError("Não consegui montar o raio-x. "
                           f"Detalhe: {(last_result or '')[:200] or 'sem saída'}")

    prog.stage("Montando o relatório…", 95, 99)
    md = _build_md(d, cnpj_fmt, date)
    gmd = _gov_md(gov_data)
    if gmd:
        md = md + "\n\n" + gmd
    title = d["target"].get("razao_social") or d["target"].get("nome_fantasia") or cnpj_fmt
    base = sanitize_company(title) + "_RaioX"
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = build_report(title, date, md, base, stamp,
                       eyebrow="Raio-X Jurídico",
                       subtitle="Due diligence de passivos e riscos · fontes públicas",
                       kind="raiox",
                       extra_meta={"uf": region_to_uf(d["target"].get("regiao", "")),
                                   "setor_alvo": d["target"].get("setor", ""),
                                   "veredito_risco": d["veredito"],
                                   "cnpj": re.sub(r"\D", "", cnpj_fmt)})        # liga à pasta do deal
    out.update({
        "searches": searches,
        "target_name": title,
        "veredito": d["veredito"],
        "data": d,
    })
    return out
