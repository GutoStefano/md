"""Faturamento pesquisado com IA para UMA empresa (botão na Prospecção; usa 1 análise do plano).

Para quando a estimativa pelos dados públicos é larga demais. A IA procura na web, nesta ordem:
1) número de faturamento publicado (notícia, ranking setorial, Valor 1000, release, entrevista, site da empresa);
2) sem número publicado, funcionários e unidades (LinkedIn, site, vagas), e calcula com a receita por pessoa do setor;
3) sem nada disso, diz que não encontrou. Nunca inventa: todo número sai com o link de onde veio.

O resultado fica guardado por CNPJ em <dados>/receita_ia.json e passa a valer como a estimativa da empresa na
Prospecção e na lista de trabalho (com o selo "pesquisado com IA" e as fontes).
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import uuid

from . import ai, claude_cli, config

TIMEOUT = 900
TIPOS = ("informado", "calculado", "nao_encontrado")


def _cache_path():
    return config.DATA_DIR / "receita_ia.json"


def cache() -> dict:
    try:
        return json.loads(_cache_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def guardar(cnpj: str, res: dict) -> None:
    c = cache()
    c[cnpj] = res
    p = _cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def _prompt(e: dict, date: str) -> str:
    exemplo = json.dumps({
        "empresa_confirmada": True,
        "tipo": "informado | calculado | nao_encontrado",
        "faturamento_min": 12000000, "faturamento_max": 15000000, "ano": 2025,
        "confianca": "alta | media | baixa",
        "metodo": "Uma ou duas frases: de onde veio o número ou como foi calculado.",
        "funcionarios": "ex.: '51-200 no LinkedIn' ou null",
        "fontes": [{"url": "https://…", "o_que_diz": "trecho curto que sustenta o número"}],
    }, ensure_ascii=False, indent=2)
    dados = "\n".join(f"- {k}: {v}" for k, v in (
        ("Razão social", e.get("razao_social")), ("Nome fantasia", e.get("nome_fantasia")), ("CNPJ", e.get("cnpj")),
        ("Cidade/UF", " / ".join(x for x in (e.get("cidade"), e.get("uf")) if x)), ("Atividade", e.get("setor")),
        ("Site (pelo e-mail do cadastro)", e.get("site")),
        ("Estimativa pelos dados públicos", f"{e.get('rx_txt')} (confiança {e.get('rx_conf')})" if e.get("rx_txt") else None),
        ("Receita por pessoa ocupada no setor", e.get("rpo_txt"))) if v)
    return f"""Você é analista de um search fund e precisa estimar o FATURAMENTO ANUAL de UMA empresa brasileira de capital
fechado. Data: {date}.

EMPRESA:
{dados}

PROCURE NA WEB, NESTA ORDEM (no máximo 6 buscas):
1) Número de faturamento ou receita PUBLICADO: notícias ("faturou R$ X milhões"), rankings (Valor 1000, Exame Melhores
   e Maiores, rankings de associações do setor), releases, entrevistas de sócios, site da empresa ("faturamento de…").
   Se achar, tipo = "informado", com o ano do número.
2) Se não houver número publicado: funcionários (página da empresa no LinkedIn, site, vagas), número de unidades,
   lojas, leitos, alunos, frota ou clientes. Calcule o faturamento com a receita por pessoa ocupada do setor acima
   (ou com outra referência que você citar) e dê uma FAIXA. tipo = "calculado".
3) Se não achar nada confiável: tipo = "nao_encontrado", faturamento_min e faturamento_max = null.

REGRAS (CRÍTICAS):
- Confirme que cada página é DESTA empresa (mesmo nome, cidade, atividade). Se houver dúvida de homônimo, diga em
  "metodo" e use empresa_confirmada = false.
- Todo número precisa de fonte (URL) em "fontes". Sem fonte, não use o número.
- Nunca invente. Estimativas de sites agregadores de CNPJ ("faturamento presumido") não contam como fonte de número
  informado: no máximo como pista, com confianca = "baixa".
- Valores em reais por ano (ex.: 12000000 para R$ 12 milhões). Faixa coerente: mínimo <= máximo.

FORMATO E EXECUÇÃO:
- Use Write UMA vez para salvar 'receita.json' com APENAS um JSON válido neste formato:
{exemplo}
- Depois de escrever 'receita.json', ENCERRE. Não responda em texto solto."""


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and 0 < f < 1e13 else None


def parse(file_text: str | None, last_result: str = "") -> dict:
    """Valida o JSON da IA (função pura, testável sem IA). Número sem fonte não passa."""
    data = None
    try:
        data = json.loads(file_text) if file_text else claude_cli._last_json(last_result or "")
    except Exception:
        data = claude_cli._last_json(file_text or "") or claude_cli._last_json(last_result or "")
    d = data if isinstance(data, dict) else {}
    fontes = []
    for f in d.get("fontes") or []:
        if isinstance(f, dict) and re.match(r"https?://\S+\.\S+", str(f.get("url") or "")):
            fontes.append({"url": str(f["url"])[:400], "o_que_diz": " ".join(str(f.get("o_que_diz") or "").split())[:300]})
    tipo = str(d.get("tipo") or "nao_encontrado").strip().lower().replace("ã", "a")
    tipo = tipo if tipo in TIPOS else "nao_encontrado"
    lo, hi = _num(d.get("faturamento_min")), _num(d.get("faturamento_max"))
    if lo and hi and lo > hi:
        lo, hi = hi, lo
    if (lo or hi) and not lo:
        lo = hi
    if (lo or hi) and not hi:
        hi = lo
    if tipo == "nao_encontrado" or not fontes or not lo:
        tipo, lo, hi = "nao_encontrado", None, None
    conf = str(d.get("confianca") or "baixa").strip().lower().replace("é", "e")
    conf = {"alta": "alta", "media": "média", "baixa": "baixa"}.get(conf, "baixa")
    if d.get("empresa_confirmada") is False and conf == "alta":
        conf = "média"
    ano = d.get("ano")
    try:
        ano = int(ano) if ano else None
    except (TypeError, ValueError):
        ano = None
    return {"tipo": tipo, "min": lo, "max": hi, "ano": ano, "conf": conf if lo else "",
            "confirmada": d.get("empresa_confirmada") is not False,
            "metodo": " ".join(str(d.get("metodo") or "").split())[:600],
            "funcionarios": " ".join(str(d.get("funcionarios") or "").split())[:120] if d.get("funcionarios") else "",
            "fontes": fontes[:8], "em": _dt.datetime.now().isoformat(timespec="seconds")}


def run(empresa: dict, prog) -> dict:
    """Roda a pesquisa (chamada pelo job "receita", dentro de ai.session) e guarda o resultado."""
    cnpj = re.sub(r"\D", "", str(empresa.get("cnpj") or ""))
    if len(cnpj) != 14:
        raise RuntimeError("CNPJ inválido.")
    wd = config.UPLOADS_DIR / ("rec_" + uuid.uuid4().hex[:10])
    wd.mkdir(parents=True, exist_ok=True)
    prog.stage("Pesquisando o faturamento na web…", 5, 12)
    file_text, last_result, buscas = ai.engine_run(str(wd), _prompt(empresa, _dt.date.today().strftime("%d/%m/%Y")), "receita.json", prog,
                                                    timeout=TIMEOUT, write_label="Conferindo as fontes…", effort="low")
    res = parse(file_text, last_result)
    res["buscas"] = buscas
    guardar(cnpj, res)
    return res


def estimativa(res: dict | None) -> dict | None:
    """O resultado guardado no formato da estimativa (app/receita.py): {min, max, conf, txt, como}."""
    from .receita import faixa_txt
    if not res or not res.get("min"):
        return None
    txt = faixa_txt(res["min"], res["max"]) + (f" ({res['ano']})" if res.get("ano") and res.get("tipo") == "informado" else "")
    como = [("número publicado" if res.get("tipo") == "informado" else "calculado pela IA") + " · " + res.get("metodo", "")]
    como += [f"fonte: {f['url']}" + (f" ({f['o_que_diz']})" if f.get("o_que_diz") else "") for f in res.get("fontes") or []]
    if res.get("funcionarios"):
        como.append("funcionários: " + res["funcionarios"])
    if not res.get("confirmada", True):
        como.append("atenção: a IA não teve certeza de que as fontes são desta empresa")
    return {"min": res["min"], "max": res["max"], "conf": res.get("conf") or "baixa", "txt": txt, "como": como, "ia": True}
