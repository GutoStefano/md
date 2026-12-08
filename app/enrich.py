"""Enriquecimento da shortlist do screening — dados que NÃO estão na RFB.

Pega as empresas filtradas (Aprovadas) e pesquisa na web, EMPRESA-A-EMPRESA, numa única
chamada do motor Pro: faixa de funcionários (LinkedIn), status de M&A / fundo, e sinal de
dívida ativa / protesto. TUDO com fonte (URL) obrigatória; nada é inventado — o que não for
encontrado vira null / "não encontrado". Sai um .xlsx com as colunas de enriquecimento.

Custa uso do Pro (é web search por empresa) — por isso roda em LOTE pequeno e com effort baixo.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import uuid
from pathlib import Path

from . import config, claude_cli, ai

ENRICH_TIMEOUT = 1500
MAX_LOTE = 30  # teto de empresas por rodada (orçamento de tokens/buscas do Pro)


def _prompt(companies: list[dict], date: str) -> str:
    def _line(i, c):
        extra = []
        if c.get("socios"):
            extra.append("sócios: " + str(c["socios"])[:120])
        if c.get("telefone"):
            extra.append("tel " + str(c["telefone"]))
        tail = (" — " + " — ".join(extra)) if extra else ""
        uf = f" — {c['uf']}" if c.get("uf") else ""
        return f"{i+1}. {c.get('razao_social','?')} — CNPJ {c.get('cnpj','?')}{uf}{tail}"
    linhas = "\n".join(_line(i, c) for i, c in enumerate(companies))
    example = json.dumps({"empresas": [{
        "cnpj": "00000000000000", "razao_social": "…",
        "funcionarios_faixa": "51-200 (faixa do LinkedIn) ou null se não achar",
        "funcionarios_fonte": "URL do LinkedIn ou null",
        "site": "site oficial da empresa (URL) ou null",
        "decisor": "nome do sócio/administrador que decide (use os 'sócios' informados) ou null",
        "decisor_linkedin": "URL do LinkedIn desse decisor ou null",
        "ma_status": "ex.: 'adquirida pela X em 2023' / 'fundo Y no capital' / 'nenhum sinal encontrado'",
        "ma_fonte": "URL da notícia ou null",
        "divida_status": "ex.: 'consta na Dívida Ativa da União' / 'protesto' / 'nada encontrado'",
        "divida_fonte": "URL ou null",
        "abordagem": "1 frase curta de gancho para abordar o dono (específica da empresa), ou vazio",
    }]}, ensure_ascii=False, indent=2)
    return f"""Você é um analista de um search fund enriquecendo uma shortlist para PROSPECÇÃO
(objetivo: contatar o dono/executivo e explorar aquisição). Data: {date}.

EMPRESAS (pesquise CADA uma — o nome dos sócios já vem da Receita):
{linhas}

PARA CADA EMPRESA, procure na web:
1) FAIXA de funcionários — na página do LinkedIn da empresa (ex.: "51-200"), com a URL.
2) SITE oficial da empresa (URL).
3) DECISOR — dos sócios informados, quem é o administrador/dono; ache o LinkedIn dele (URL).
4) M&A — já foi adquirida / em venda / fundo no capital? Por quem e quando, com o link.
5) Dívida/risco — Dívida Ativa da União (PGFN), protestos ou litígio relevante, com a fonte.
6) ABORDAGEM — 1 frase de gancho específico para iniciar contato (ex.: crescimento, prêmio,
   nota na imprensa). Sem inventar fato: só use o que achou.

REGRAS ANTI-INVENÇÃO (CRÍTICAS):
- Só registre o que REALMENTE encontrou, com fonte (URL). SEM fonte = null.
- NUNCA invente faixa, site, LinkedIn, aquisição ou dívida. Não achou = null / "não encontrado".
- Confirme que a página é da EMPRESA/PESSOA CERTA (mesmo nome/cidade) antes de usar.
- EFICIÊNCIA: no máximo 2 buscas por empresa; effort baixo; sem raciocínio longo.

FORMATO E EXECUÇÃO:
- Use Write UMA vez para salvar 'enriquecimento.json' com APENAS um JSON válido neste formato
  (uma entrada por empresa, na ordem acima):
{example}
- Depois de escrever 'enriquecimento.json', ENCERRE. Não responda em texto solto."""


def _to_str(v):
    return "" if v is None else str(v)


def parse_enrichment(file_text: str | None, last_result: str, companies: list[dict]) -> list[dict]:
    """Faz o merge do JSON do motor com a lista de entrada (casa por CNPJ; senão por ordem).
    Função pura — testável sem motor."""
    data = None
    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    got = (data or {}).get("empresas") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    got = got or []
    by_cnpj = {}
    for e in got:
        k = re.sub(r"\D", "", _to_str(e.get("cnpj")))
        if k:
            by_cnpj[k] = e

    rows = []
    for i, c in enumerate(companies):
        ck = re.sub(r"\D", "", _to_str(c.get("cnpj")))
        e = by_cnpj.get(ck) or (got[i] if i < len(got) and not by_cnpj else {}) or {}
        rows.append({
            "cnpj": c.get("cnpj", ""),
            "razao_social": c.get("razao_social", ""),
            "uf": c.get("uf", ""),
            "socios_rfb": c.get("socios", ""),           # contato/decisor vindo da RFB
            "telefone_rfb": c.get("telefone", ""),
            "email_rfb": c.get("email", ""),
            "decisor": _to_str(e.get("decisor")),
            "decisor_linkedin": _to_str(e.get("decisor_linkedin")),
            "site": _to_str(e.get("site")),
            "funcionarios_faixa": _to_str(e.get("funcionarios_faixa")) or "n/d",
            "funcionarios_fonte": _to_str(e.get("funcionarios_fonte")),
            "ma_status": _to_str(e.get("ma_status")) or "não encontrado",
            "ma_fonte": _to_str(e.get("ma_fonte")),
            "divida_status": _to_str(e.get("divida_status")) or "não encontrado",
            "divida_fonte": _to_str(e.get("divida_fonte")),
            "abordagem": _to_str(e.get("abordagem")),
        })
    return rows


_COLS_XLSX = [("cnpj", "CNPJ", 20), ("razao_social", "Razão social", 40), ("uf", "UF", 6), ("socios_rfb", "Sócios (Receita)", 36),
              ("telefone_rfb", "Telefone (Receita)", 18), ("email_rfb", "E-mail (Receita)", 30), ("decisor", "Decisor", 28),
              ("decisor_linkedin", "LinkedIn do decisor", 34), ("site", "Site", 28), ("funcionarios_faixa", "Funcionários (faixa)", 16),
              ("funcionarios_fonte", "Fonte: funcionários", 34), ("ma_status", "M&A (situação)", 30), ("ma_fonte", "Fonte: M&A", 34),
              ("divida_status", "Dívida (situação)", 30), ("divida_fonte", "Fonte: dívida", 34), ("abordagem", "Abordagem sugerida", 60)]


def write_xlsx(rows: list[dict], out_path: str) -> None:
    from . import planilha as P
    wb = P.livro()
    P.tabela(P.aba(wb, "Enriquecidas"), [(t, w, "centro" if k == "uf" else "txt") for k, t, w in _COLS_XLSX],
             [[r.get(k, "") for k, _t, _w in _COLS_XLSX] for r in rows], fixas=2, quebra=(16,))
    P.pagina(P.aba(wb, "Nota"), "Enriquecimento", "Como ler esta planilha", "",
             [("p", "Enriquecimento via web (IA do MergeDesk). Campo sem fonte = não confirmado."),
              ("p", "\"n/d\" e \"não encontrado\" querem dizer que a busca não achou: nada foi inventado."),
              ("p", "Confirme cada dado na fonte antes de decidir.")], larguras=(120,))
    P.salvar(wb, out_path)


def run_enrichment(companies: list[dict], prog) -> dict:
    companies = (companies or [])[:MAX_LOTE]
    if not companies:
        raise RuntimeError("Nenhuma empresa na shortlist para enriquecer.")
    wd = config.UPLOADS_DIR / ("enr_" + uuid.uuid4().hex[:10])
    wd.mkdir(parents=True, exist_ok=True)
    date = _dt.datetime.now().strftime("%d/%m/%Y")

    prog.stage("Pesquisando as empresas na web…", 4, 10)
    file_text, last_result, searches = ai.engine_run(
        str(wd), _prompt(companies, date), "enriquecimento.json", prog,
        timeout=ENRICH_TIMEOUT, write_label="Consolidando o enriquecimento…", effort="low")

    rows = parse_enrichment(file_text, last_result, companies)
    prog.stage("Montando a planilha…", 95, 99)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = config.OUTPUTS_DIR / f"Enriquecido_{stamp}.xlsx"
    config.ensure_dirs()
    write_xlsx(rows, str(out))
    return {"output": out.name, "rows": rows, "searches": searches, "n": len(rows)}
