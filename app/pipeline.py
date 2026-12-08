"""Pipeline de deals (quadro kanban) + Pasta do deal.

Cada empresa vira um "deal" que junta tudo o que a equipe produziu sobre ela (Scorecard, Raio-X,
Transações, estudos anexados), a etapa no funil, as notas e os próximos passos.

COMO OS DADOS FICAM GUARDADOS (sem conflito entre computadores)
- Nada de banco central: cada computador grava só o PRÓPRIO arquivo de eventos
  (DATA_DIR/pipeline/<computador>.json), uma lista que só cresce: "moveu para NDA", "nota",
  "tarefa concluída"... O quadro é montado juntando os eventos de todos, em ordem de data.
  Dois colegas mexendo ao mesmo tempo nunca sobrescrevem um ao outro.
- Equipe na pasta da empresa: o arquivo é copiado para <pasta>/_pipeline/.
- Equipe na nuvem: vai criptografado de ponta a ponta, como os relatórios (team_cloud).

COMO OS RELATÓRIOS SÃO AGRUPADOS POR EMPRESA
- Chaves: "cnpj:<14 dígitos>" (Raio-X e Transações) e "nome:<nome normalizado>" (todos).
  Um Raio-X traz as duas chaves e une sozinho o Scorecard (só nome) com o CNPJ.
- Eventos referenciam uma chave (ref). Como a chave continua no mesmo grupo, nada se perde
  quando o deal ganha um CNPJ ou é unido a outro.
- Correções manuais: "mover arquivo para outra empresa" (link) e "juntar empresas" (merge).
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import secrets
import threading
import time
import unicodedata
from pathlib import Path

from . import config

STAGES = [("triagem", "Triagem"), ("contato", "Contato"), ("teaser", "Teaser"), ("nda", "NDA"),
          ("cim", "CIM"), ("loi", "LOI"), ("descartado", "Descartado")]
# Lado da venda (sell-side): cada deal é um mandato, com o processo de venda e os compradores abordados.
SELL_STAGES = [("pitch", "Pitch"), ("mandato", "Mandato assinado"), ("preparacao", "Preparação"),
               ("abordagem", "Abordagem de compradores"), ("ofertas", "Ofertas indicativas"), ("dd", "Due diligence"),
               ("vinculante", "Oferta vinculante"), ("closing", "Assinatura e closing"), ("vendida", "Vendida"),
               ("encerrado", "Encerrado")]
LADOS = ("compra", "venda")
_STAGE_IDS = {s for s, _ in STAGES} | {s for s, _ in SELL_STAGES}
_LABELS = dict(STAGES) | dict(SELL_STAGES)
FIRST_STAGE = {"compra": "triagem", "venda": "pitch"}
OFF_STAGE = {"compra": "descartado", "venda": "encerrado"}       # saiu do funil (com motivo)
COMPANY_KINDS = {"scorecard", "diagnostico", "raiox", "transacoes"}
ATTACH_KINDS = {"compradores", "qa"}         # entram na pasta do deal pelo CNPJ, mas sozinhos não criam um deal
KIND_LABEL = {"scorecard": "Scorecard + PIM", "diagnostico": "Diagnóstico de venda", "raiox": "Raio-X Jurídico", "transacoes": "Transações comparáveis",
              "setor": "Estudo Setorial", "prospeccao": "Prospecção", "pedeals": "Investidas PE",
              "compradores": "Lista de compradores", "qa": "Q&A"}
TEAM_SUB = "_pipeline"
DIR = config.DATA_DIR / "pipeline"
CLOUD_CACHE = config.DATA_DIR / "equipe" / "pipeline"     # eventos dos colegas (nuvem), já decifrados
CLOUD_PREFIX = "_pipeline_"                              # nome do objeto na nuvem: _pipeline_<computador>.json

ACTIVE_STAGES = ("contato", "teaser", "nda", "cim", "loi")         # etapas em que "parado" importa
SELL_ACTIVE = ("mandato", "preparacao", "abordagem", "ofertas", "dd", "vinculante", "closing")
STALE_DAYS = 21
ORIGENS = [("broker", "Broker / assessor"), ("prospeccao", "Prospecção própria"), ("indicacao", "Indicação"),
           ("inbound", "O dono nos procurou"), ("outro", "Outra")]
DISCARD_REASONS = [("preco", "Preço / valuation"), ("tamanho", "Tamanho fora da tese"),
                   ("setor", "Setor ou modelo fora da tese"), ("dono", "Dono não quer vender"),
                   ("juridico", "Risco jurídico"), ("financeiro", "Financeiros fracos"),
                   ("concorrencia", "Perdemos para outro comprador"), ("outro", "Outro motivo")]
SELL_ORIGENS = [("indicacao", "Indicação"), ("relacionamento", "Relacionamento"), ("prospeccao", "Prospecção própria"),
                ("inbound", "O cliente nos procurou"), ("outro", "Outra")]
CLOSE_REASONS = [("cliente", "Cliente desistiu de vender"), ("preco", "Ofertas abaixo da expectativa"),
                 ("compradores", "Sem compradores interessados"), ("concorrencia", "Mandato ficou com outro assessor"),
                 ("juridico", "Problema na due diligence"), ("outro", "Outro motivo")]
# compradores de um mandato: a ordem é a do processo (do primeiro contato à oferta vinculante)
BUYER_STATUS = [("lista", "Na lista"), ("abordado", "Abordado"), ("nda", "NDA assinado"), ("teaser", "Recebeu o teaser"),
                ("cim", "Recebeu o CIM"), ("ioi", "Oferta indicativa"), ("bo", "Oferta vinculante"),
                ("desistiu", "Desistiu"), ("descartado", "Descartado")]
BUYER_TIPOS = [("estrategico", "Estratégico"), ("consolidador", "Grupo consolidador"), ("fundo", "Fundo de PE"),
               ("outro", "Outro")]
_BST = [k for k, _ in BUYER_STATUS]
BUYER_ATIVO = ("abordado", "nda", "teaser", "cim", "ioi", "bo")       # em conversa: conta para o follow-up
FOLLOWUP_DIAS = 7                                                     # sem retorno há isso ou mais: avisa na pasta
# checklist do data room (sell-side): o que o comprador vai pedir, por área
DOC_STATUS = [("pendente", "Pendente"), ("recebido", "Recebido"), ("nao_aplica", "Não se aplica")]
DOC_AREAS = ["Societário", "Financeiro", "Fiscal", "Trabalhista", "Comercial", "Jurídico e regulatório", "Operacional", "Outros"]
DOC_PADRAO = [
    ("Societário", "Contrato social e todas as alterações"), ("Societário", "Acordo de sócios e organograma do grupo"),
    ("Financeiro", "Demonstrações financeiras dos 3 últimos anos e balancete do ano"),
    ("Financeiro", "DRE mensal dos últimos 24 meses"), ("Financeiro", "Conciliação do EBITDA gerencial com o contábil"),
    ("Financeiro", "Endividamento: contratos de empréstimo, leasing e garantias"),
    ("Financeiro", "Contas a receber e a pagar por vencimento (aging)"),
    ("Fiscal", "Regime tributário e apurações dos últimos 5 anos"),
    ("Fiscal", "Certidões negativas: federal, estadual, municipal, FGTS e trabalhista"),
    ("Fiscal", "Parcelamentos e autos de infração"),
    ("Trabalhista", "Folha e quadro de funcionários com cargos e salários"),
    ("Trabalhista", "Processos trabalhistas com prognóstico do advogado"), ("Trabalhista", "Acordos e convenções coletivas"),
    ("Comercial", "Receita por cliente (top 20) e contratos principais"),
    ("Comercial", "Contratos com fornecedores principais"),
    ("Comercial", "Cláusulas de mudança de controle e exclusividade"),
    ("Jurídico e regulatório", "Processos cíveis e tributários com prognóstico"),
    ("Jurídico e regulatório", "Licenças, alvarás e registros regulatórios"), ("Jurídico e regulatório", "Marcas e propriedade intelectual"),
    ("Operacional", "Imóveis: escrituras ou contratos de locação"), ("Operacional", "Seguros vigentes"),
]
# imposto sobre ganho de capital na venda (estimativa): pessoa física, faixas da Lei 13.259/2016; holding, 34%
_IR_PF = [(5e6, 0.15), (10e6, 0.175), (30e6, 0.20), (float("inf"), 0.225)]
TRIBUTACAO = [("pf", "Pessoa física (15% a 22,5%)"), ("pj", "Holding PJ (cerca de 34%)"), ("nao", "Não calcular")]
# estrutura da oferta: como cada parte paga depois é corrigida, a métrica do earn-out e a base do preço
OFERTA_INDICES = [("sem", "Sem correção"), ("ipca", "IPCA +"), ("cdi", "CDI +"), ("pre", "Prefixado")]
EARNOUT_METRICAS = [("ebitda", "EBITDA"), ("receita", "Receita"), ("lucro", "Lucro líquido"), ("outra", "Outra meta")]
BASES_PRECO = [("ev", "Enterprise value (desconta a dívida líquida)"), ("equity", "Equity value (dívida já descontada)")]
OFERTA_EXTRAS = ("parcelas_n", "parc_indice", "parc_taxa", "earnout_prazo", "earnout_prob", "earnout_metrica", "eo_indice",
                 "eo_taxa", "retencao_prazo", "ret_indice", "ret_taxa", "rollover_pct", "base_preco", "capital_giro")
PREMISSAS_PADRAO = {"taxa_desconto": 15.0, "ipca_aa": 4.5, "cdi_aa": 13.65}

_lock = threading.RLock()
# eventos do módulo Brokers (app/brokers.py): ficam no mesmo arquivo para irem à equipe; os deals não os usam
BK_TYPES = {"bk_add", "bk_field", "bk_contact", "bk_contact_del", "bk_int", "bk_int_del", "bk_reply", "bk_hide", "bk_del"}
# eventos da lista de trabalho da Prospecção (app/prospects.py): o mesmo esquema dos Brokers
PR_TYPES = {"pr_add", "pr_status", "pr_field", "pr_int", "pr_int_del", "pr_hide"}
# decisão humana sobre uma análise (PASS / FURTHER EXPLORE), ref = nome do arquivo da análise; ver app/decisao.py
AN_TYPES = {"an_decisao", "an_ajuste"}          # revisão humana da Análise: decisão (app/decisao.py) e ajustes (app/ajustes.py)
_EVENT_TYPES = {"create", "stage", "note", "note_del", "task", "task_done", "task_del",
                "field", "merge", "link", "hide", "buyer", "buyer_del", "doc", "doc_del", "delete", "datas"}
_FIELDS = {"name", "cnpj", "owner", "uf", "cidade", "setor", "origem", "broker", "projeto",
           "lado", "valor_ref", "retainer", "success_fee", "mandato_data", "previsao_closing",
           "divida_liquida", "custo_base", "tributacao", "taxa_desconto", "ipca_aa", "cdi_aa"}


def money_digits(val) -> str:
    """Valor em reais digitado de qualquer jeito ("38.000.000", "R$ 38 mi", "38,5 mi", "1,2 bi", "25 mil") -> "38000000"."""
    v = str(val or "").strip().lower()
    if not v:
        return ""
    num = re.sub(r"[^\d,.]", "", v)
    m = re.search(r"\d\s*(bilh|bi\b|bn\b|milh|mi\b|mm\b|mil\b|k\b)", v)
    mult = 1.0
    if m:
        u = m.group(1)
        mult = 1e9 if u.startswith("b") else 1e3 if u in ("mil", "k") else 1e6
        num = num.replace(".", "") if "," in num else num        # "38,5 mi" / "1.5 mi"
        num = num.replace(",", ".")
    else:
        num = num.replace(".", "").replace(",", ".")              # sem unidade: ponto é milhar, vírgula é decimal
    try:
        x = float(num) * mult if num.strip(".") else None
    except ValueError:
        x = None
    return str(int(round(x)))[:15] if x else ""


# ------------------------------------------------------------------ identidade e chaves
def machine() -> str:
    try:
        from . import license as lic
        return lic.machine_id()[:16]
    except Exception:
        import socket
        return re.sub(r"[^a-z0-9]", "", (socket.gethostname() or "pc").lower())[:16] or "pc"


def who() -> str:
    import socket
    return config.user_name() or (socket.gethostname() or "")[:60]


_SUFFIX = re.compile(r"\b(ltda|limitada|s ?a|s/a|eireli|epp|me|ss|cia|companhia|sociedade anonima)\b")


def norm_name(s: str) -> str:
    t = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9/ ]+", " ", t)
    t = _SUFFIX.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def key_name(s: str) -> str:
    n = norm_name(s)
    return "nome:" + n if len(n) >= 2 else ""


def key_cnpj(s: str) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    return "cnpj:" + d if len(d) == 14 else ""


def fmt_cnpj(d: str) -> str:
    d = re.sub(r"\D", "", d or "")
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else d


def _valid_ref(ref: str) -> bool:
    return bool(re.fullmatch(r"(cnpj:\d{14}|nome:[a-z0-9/ ]{2,120}|deal:[a-z0-9]{8,24})", str(ref or "")))


# ------------------------------------------------------------------ armazenamento dos eventos
def own_path() -> Path:
    return DIR / f"{machine()}.json"


def _read_file(p: Path) -> list[dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        ev = d.get("events") if isinstance(d, dict) else None
        return [e for e in (ev or []) if isinstance(e, dict) and (e.get("type") in _EVENT_TYPES or e.get("type") in BK_TYPES
                                                                 or e.get("type") in PR_TYPES or e.get("type") in AN_TYPES)]
    except Exception:
        return []


def _write_own(events: list[dict]) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"v": 1, "machine": machine(), "events": events}, ensure_ascii=False)
    p = own_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(data, encoding="utf-8")
    tmp.replace(p)
    td = config.team_dir()                                   # equipe na pasta da empresa
    if td:
        try:
            if td.exists():
                (td / TEAM_SUB).mkdir(exist_ok=True)
                t2 = td / TEAM_SUB / (p.name + ".tmp")
                t2.write_text(data, encoding="utf-8")
                t2.replace(td / TEAM_SUB / p.name)
        except Exception:
            pass
    try:                                                     # equipe na nuvem (criptografada)
        from . import team_cloud
        team_cloud.sync_soon()
    except Exception:
        pass


def all_events() -> list[dict]:
    """Eventos deste PC + dos colegas (pasta e/ou nuvem), sem repetidos, em ordem de data."""
    mine = own_path()
    files = [mine]
    td = config.team_dir()
    if td:
        try:
            files += [f for f in (td / TEAM_SUB).glob("*.json") if f.name != mine.name]
        except Exception:
            pass
    try:
        files += [f for f in CLOUD_CACHE.glob(CLOUD_PREFIX + "*.json")
                  if f.name != CLOUD_PREFIX + mine.name]
    except Exception:
        pass
    seen, out = set(), []
    for f in files:
        for i, e in enumerate(_read_file(f)):
            if e.get("id") in seen:
                continue
            seen.add(e.get("id"))
            e["_seq"] = i                                    # ordem de gravação no arquivo de cada PC
            out.append(e)
    out.sort(key=lambda e: (_epoch(e.get("t")), e["_seq"]))
    return out


def _epoch(t) -> float:
    try:
        return _dt.datetime.fromisoformat(str(t)).timestamp()
    except Exception:
        return 0.0


def add_event(ev: dict) -> dict:
    """Valida e grava um evento deste PC. Devolve o evento gravado."""
    return add_events([ev])[0]


def add_events(evs: list[dict]) -> list[dict]:
    """Vários eventos numa gravação só (ex.: empresas vindas da Prospecção)."""
    clean = [clean_event(e) for e in evs]
    with _lock:
        events = _read_file(own_path())
        events.extend(clean)
        _write_own(events)
    return clean


def clean_event(ev: dict) -> dict:
    t = str(ev.get("type") or "")
    if t in PR_TYPES:                                    # lista de trabalho da Prospecção: validação própria
        from . import prospects
        return prospects.clean_event(ev, {"id": secrets.token_hex(8), "t": _dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
                                          "by": who(), "m": machine(), "type": t})
    if t in AN_TYPES:                                    # decisão ou ajuste do comitê numa análise: validação própria
        from . import ajustes, decisao
        return (decisao if t == "an_decisao" else ajustes).clean_event(
            ev, {"id": secrets.token_hex(8), "t": _dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
                 "by": who(), "m": machine(), "type": t})
    if t in BK_TYPES:                                    # módulo Brokers: validação própria
        from . import brokers
        return brokers.clean_event(ev, {"id": secrets.token_hex(8), "t": _dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
                                        "by": who(), "m": machine(), "type": t})
    if t not in _EVENT_TYPES:
        raise ValueError("Ação desconhecida.")
    ref = str(ev.get("ref") or "")
    if not _valid_ref(ref):
        raise ValueError("Empresa inválida.")
    out = {"id": secrets.token_hex(8), "t": _dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
           "by": who(), "m": machine(), "type": t, "ref": ref}

    def txt(k, n):
        return " ".join(str(ev.get(k) or "").split())[:n] if k != "text" else str(ev.get(k) or "").strip()[:n]

    if t == "create":
        out["name"] = txt("name", 120)
        for k in ("uf", "cidade", "setor", "cnae", "source", "razao"):
            if ev.get(k):
                out[k] = txt(k, 120)
        if ev.get("lado") in LADOS:
            out["lado"] = ev["lado"]
        if not out["name"]:
            raise ValueError("Informe o nome da empresa.")
    elif t == "stage":
        st = str(ev.get("stage") or "")
        if st not in _STAGE_IDS:
            raise ValueError("Etapa inválida.")
        out["stage"] = st
        if st in ("descartado", "encerrado") and ev.get("reason"):           # por que saiu do funil
            r = str(ev.get("reason"))
            if r not in dict(DISCARD_REASONS if st == "descartado" else CLOSE_REASONS):
                raise ValueError("Motivo inválido.")
            out["reason"] = r
            if ev.get("reason_note"):
                out["reason_note"] = txt("reason_note", 300)
    elif t == "datas":                                   # datas corrigidas no calendário da pasta (o evento original fica)
        starts = ev.get("starts") if isinstance(ev.get("starts"), dict) else {}
        hoje, ok = _dt.date.today(), {}
        for k, v in list(starts.items())[:40]:
            k, v = str(k), str(v)
            if not re.fullmatch(r"inicio|[a-f0-9]{16}", k) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ValueError("Data inválida.")
            try:
                d = _dt.date.fromisoformat(v)
            except ValueError:
                raise ValueError("Data inválida.")
            if d > hoje:
                raise ValueError("Uma etapa não pode começar no futuro.")
            if d.year < 1990:
                raise ValueError("Data inválida.")
            ok[k] = v
        if not ok:
            raise ValueError("Nenhuma data para ajustar.")
        out["starts"] = ok
    elif t == "note":
        out["text"] = txt("text", 4000)
        if not out["text"]:
            raise ValueError("A nota está vazia.")
    elif t == "task":
        out["text"] = txt("text", 300)
        if not out["text"]:
            raise ValueError("Descreva o próximo passo.")
        due = str(ev.get("due") or "")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            out["due"] = due
    elif t in ("note_del", "task_del", "task_done"):
        tid = str(ev.get("target") or "")
        if not re.fullmatch(r"[a-f0-9]{16}", tid):
            raise ValueError("Item inválido.")
        out["target"] = tid
        if t == "task_done":
            out["done"] = bool(ev.get("done", True))
    elif t == "field":
        f = str(ev.get("field") or "")
        if f not in _FIELDS:
            raise ValueError("Campo inválido.")
        out["field"] = f
        val = txt("value", 120)
        if f == "cnpj":
            val = re.sub(r"\D", "", val)
            if val and len(val) != 14:
                raise ValueError("CNPJ precisa ter 14 dígitos.")
        if f == "origem" and val and val not in dict(ORIGENS) and val not in dict(SELL_ORIGENS):
            raise ValueError("Origem inválida.")
        if f == "lado" and val not in LADOS:
            raise ValueError("Lado inválido.")
        if f in ("valor_ref", "retainer", "custo_base") and val:
            val = money_digits(val)
        if f == "divida_liquida" and val:                       # pode ser negativa (caixa líquido)
            neg = val.strip().startswith("-")
            d = money_digits(val.lstrip("- "))
            val = ("-" + d if neg and d else d)
        if f == "tributacao" and val and val not in dict(TRIBUTACAO):
            raise ValueError("Tributação inválida.")
        if f in ("taxa_desconto", "ipca_aa", "cdi_aa") and val:      # premissas do comparador de ofertas (% ao ano)
            try:
                x = float(val.replace("%", "").replace(",", ".").strip())
            except ValueError:
                raise ValueError("Use um percentual ao ano, ex.: 15 ou 4,5.")
            if not 0 <= x <= 60:
                raise ValueError("O percentual precisa estar entre 0% e 60% ao ano.")
            val = f"{x:g}"
        if f == "success_fee" and val:
            try:
                x = float(val.replace("%", "").replace(",", ".").strip())
            except ValueError:
                raise ValueError("Success fee: use um percentual, ex.: 3 ou 2,5.")
            if not 0 <= x <= 30:
                raise ValueError("Success fee precisa estar entre 0% e 30%.")
            val = f"{x:g}"
        if f == "mandato_data" and val and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
            raise ValueError("Data inválida.")
        if f == "previsao_closing" and val and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", val):
            raise ValueError("Previsão de closing: use o mês, ex.: 2027-03.")
        out["value"] = val
    elif t == "merge":
        other = str(ev.get("other") or "")
        if not _valid_ref(other) or other == ref:
            raise ValueError("Empresa inválida.")
        out["other"] = other
    elif t == "link":
        f = Path(str(ev.get("file") or "")).name
        if not f or f.startswith("."):
            raise ValueError("Arquivo inválido.")
        out["file"] = f
    elif t in ("hide", "delete"):
        out["on"] = bool(ev.get("on", True))
    elif t in ("buyer", "buyer_del"):
        bid = buyer_id(ev.get("bid") or "", ev.get("cnpj") or "", ev.get("name") or "")
        if not bid:
            raise ValueError("Informe o comprador.")
        out["bid"] = bid
        if t == "buyer":
            for k, n in (("name", 120), ("nota", 400), ("motivo", 300)):
                if ev.get(k) is not None:
                    out[k] = txt(k, n)
            if ev.get("cnpj"):
                c = re.sub(r"\D", "", str(ev["cnpj"]))
                if len(c) == 14:
                    out["cnpj"] = c
            if ev.get("status") is not None:
                if ev["status"] not in _BST:
                    raise ValueError("Status do comprador inválido.")
                out["status"] = ev["status"]
            if ev.get("tipo") is not None:
                if ev["tipo"] not in dict(BUYER_TIPOS):
                    raise ValueError("Tipo de comprador inválido.")
                out["tipo"] = ev["tipo"]
            if ev.get("valor") is not None:
                out["valor"] = money_digits(ev["valor"])
            if ev.get("score") is not None:
                try:
                    out["score"] = max(0, min(100, int(ev["score"])))
                except (TypeError, ValueError):
                    pass
            # estrutura da oferta (comparador de ofertas): earn-out e parcelas em R$, retenção em %, prazos em meses/dias
            for k in ("earnout", "parcelado"):
                if ev.get(k) is not None:
                    out[k] = money_digits(ev[k])
            for k, opts in (("parc_indice", OFERTA_INDICES), ("eo_indice", OFERTA_INDICES), ("ret_indice", OFERTA_INDICES),
                            ("earnout_metrica", EARNOUT_METRICAS), ("base_preco", BASES_PRECO), ("capital_giro", (("sim", ""), ("nao", "")))):
                if ev.get(k) is not None:
                    v = str(ev[k]).strip()
                    if v and v not in dict(opts):
                        raise ValueError("Opção inválida na estrutura da oferta.")
                    out[k] = v
            for k, lo, hi in (("retencao_pct", 0, 50), ("prazo_parcelado", 0, 120), ("exclusividade", 0, 365),
                              ("parcelas_n", 1, 120), ("earnout_prazo", 0, 120), ("earnout_prob", 0, 100),
                              ("retencao_prazo", 0, 120), ("rollover_pct", 0, 90),
                              ("parc_taxa", -10, 40), ("eo_taxa", -10, 40), ("ret_taxa", -10, 40)):
                if ev.get(k) is not None:
                    v = str(ev[k]).replace("%", "").replace(",", ".").strip()
                    if v:
                        try:
                            x = float(v)
                        except ValueError:
                            raise ValueError("Use um número no campo da oferta.")
                        if not lo <= x <= hi:
                            raise ValueError(f"Valor fora do intervalo ({lo} a {hi}).")
                        v = f"{x:g}"
                    out[k] = v
            if ev.get("condicoes") is not None:
                out["condicoes"] = txt("condicoes", 300)
    elif t in ("doc", "doc_del"):
        did = str(ev.get("did") or "")
        if t == "doc_del" or did:
            if not re.fullmatch(r"[a-f0-9]{16}", did):
                raise ValueError("Documento inválido.")
        out["did"] = did or out["id"]
        if t == "doc":
            if ev.get("text") is not None:
                out["text"] = " ".join(str(ev.get("text") or "").split())[:200]
                if not out["text"]:
                    raise ValueError("Descreva o documento.")
            if ev.get("area") is not None:
                out["area"] = ev["area"] if ev["area"] in DOC_AREAS else "Outros"
            if ev.get("status") is not None:
                if ev["status"] not in dict(DOC_STATUS):
                    raise ValueError("Status do documento inválido.")
                out["status"] = ev["status"]
            if not did and "text" not in out:
                raise ValueError("Descreva o documento.")
    return out


def buyer_id(bid: str, cnpj: str = "", name: str = "") -> str:
    """Chave de um comprador dentro do mandato: o CNPJ (14 dígitos) ou o nome normalizado."""
    b = str(bid or "").strip()
    if re.fullmatch(r"(c\d{14}|n[a-z0-9 /]{2,80})", b):
        return b
    d = re.sub(r"\D", "", str(cnpj or ""))
    if len(d) == 14:
        return "c" + d
    n = norm_name(name)[:80]
    return "n" + n if len(n) >= 2 else ""


# ------------------------------------------------------------------ montagem dos deals
class _UF:
    def __init__(self):
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


_GENERIC = set("grupo industria comercio servicos servico brasil projeto companhia empresa holding sistemas "
               "solucoes solutions tecnologia tecnologias distribuidora transportes logistica consultoria clinica "
               "industrial comercial de do da dos das e the".split())


def _join_name_variants(uf: _UF) -> None:
    """Une variações do mesmo nome: 'Argus Solutions' e 'Argus Solutions Comércio e Serviços',
    'Loglife' e 'Loglife (Sure Logística)'. Só quando o começo do nome é distintivo."""
    names = sorted({k for k in uf.p if k.startswith("nome:")}, key=len)
    toks = {k: k[5:].replace("/", " ").split() for k in names}
    for i, a in enumerate(names):
        s = toks[a]
        if not s or (len(s) < 2 and (s[0] in _GENERIC or len(s[0]) < 4)):
            continue
        for b in names[i + 1:]:
            if toks[b][:len(s)] == s:
                uf.union(a, b)


def _ago(dt: _dt.datetime | None) -> str:
    if not dt:
        return ""
    s = (_dt.datetime.now() - dt).total_seconds()
    if s < 90:
        return "agora"
    if s < 3600:
        return f"há {int(s // 60)} min"
    if s < 86400:
        return f"há {int(s // 3600)} h"
    d = int(s // 86400)
    return "ontem" if d == 1 else (f"há {d} dias" if d < 30 else dt.strftime("%d/%m/%Y"))


def _parse_t(t: str) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromisoformat(t).astimezone().replace(tzinfo=None)
    except Exception:
        return None


def build() -> list[dict]:
    """Todos os deals (completos), do mais recente para o mais antigo."""
    from . import home
    items = home._collect()
    events = [e for e in all_events() if e["type"] not in BK_TYPES and e["type"] not in PR_TYPES and e["type"] not in AN_TYPES]
    uf = _UF()
    links: dict[str, str] = {}
    for e in events:
        if e["type"] == "link":
            links[e["file"]] = e["ref"]                      # o último "mover para" vale
    outs = []
    for it in items:
        f = it.get("file") or ""
        if f in links:
            keys = [links[f]]
        elif it.get("kind") in COMPANY_KINDS or it.get("kind") in ATTACH_KINDS:
            keys = [k for k in (key_cnpj(it.get("cnpj")), key_name(it.get("company"))) if k]
        else:
            continue
        if not keys:
            continue
        node = "file:" + f
        for k in keys:
            uf.union(node, k)
        outs.append((node, it))
    for e in events:
        uf.find(e["ref"])
        if e["type"] == "create":
            for nm_ in (e.get("name"), e.get("razao")):     # nome fantasia e razão social
                kn = key_name(nm_)
                if kn and kn != e["ref"]:
                    uf.union(e["ref"], kn)
        elif e["type"] == "field" and e.get("field") == "cnpj" and e.get("value"):
            uf.union(e["ref"], "cnpj:" + e["value"])
        elif e["type"] == "merge":
            uf.union(e["ref"], e["other"])

    _join_name_variants(uf)

    groups: dict[str, dict] = {}
    for node in list(uf.p):
        r = uf.find(node)
        g = groups.setdefault(r, {"keys": [], "outs": [], "events": []})
        if not node.startswith("file:"):
            g["keys"].append(node)
    for node, it in outs:
        groups[uf.find(node)]["outs"].append(it)
    for e in events:
        groups[uf.find(e["ref"])]["events"].append(e)

    deals = []
    for g in groups.values():
        if not any(o["kind"] not in ATTACH_KINDS for o in g["outs"]) and not any(e["type"] == "create" for e in g["events"]):
            continue                                         # só eventos soltos (ex.: arquivo apagado)
        if _deleted(g):
            continue
        deals.append(_deal(g))
    deals.sort(key=lambda d: d["last_ts"], reverse=True)
    return deals


def _deleted(g: dict) -> bool:
    """Excluída do quadro: o último "excluir" é mais novo que qualquer cadastro ou relatório da empresa.
    Os relatórios continuam no Histórico; um relatório novo da mesma empresa a traz de volta."""
    dels = [_parse_t(e["t"]) for e in g["events"] if e["type"] == "delete" and e.get("on", True)]
    dels = [t for t in dels if t]
    if not dels:
        return False
    last = max(dels)
    undo = [_parse_t(e["t"]) for e in g["events"] if e["type"] == "create" or (e["type"] == "delete" and not e.get("on", True))]
    newer = [t for t in undo if t and t > last] + [o["mtime"] for o in g["outs"] if o["mtime"] > last]
    return not newer


def _deal(g: dict) -> dict:
    keys, outs, evs = g["keys"], sorted(g["outs"], key=lambda i: i["mtime"], reverse=True), g["events"]
    cnpjs = sorted(k for k in keys if k.startswith("cnpj:"))
    names = sorted(k for k in keys if k.startswith("nome:"))
    did = (cnpjs or names or sorted(keys) or ["deal:" + secrets.token_hex(6)])[0]

    fields: dict[str, str] = {}
    created = None
    # o lado vem antes de tudo: define a etapa inicial e o funil (compra ou venda)
    lado = "compra"
    for e in evs:
        if e["type"] == "create" and e.get("lado") in LADOS and lado == "compra" and not created:
            lado = e["lado"]
        elif e["type"] == "field" and e.get("field") == "lado" and e.get("value") in LADOS:
            lado = e["value"]
    stages = STAGES if lado == "compra" else SELL_STAGES
    labels = dict(stages)
    stage, stage_t, stage_by = FIRST_STAGE[lado], None, ""
    buyers: dict[str, dict] = {}
    buyer_log: list[dict] = []                                  # mudanças de status/oferta (relatório ao cliente)
    hidden = False
    notes: dict[str, dict] = {}
    tasks: dict[str, dict] = {}
    docs: dict[str, dict] = {}
    activity = []
    transitions: list[tuple[str, _dt.datetime | None]] = []     # (etapa, quando entrou)
    trans_keys: list[str] = []                                  # id do evento de cada transição (o calendário ajusta por ele)
    ajustes: dict[str, str] = {}                                # datas corrigidas no calendário: id (ou "inicio") -> AAAA-MM-DD
    discard: dict = {}
    for e in evs:                                            # já em ordem de data
        t = e["type"]
        if t == "create":
            created = created or e
            for k in ("uf", "cidade", "setor", "cnae"):
                if e.get(k):
                    fields.setdefault(k, e[k])
            activity.append({"t": e["t"], "by": e["by"], "what": "adicionou a empresa ao pipeline"})
        elif t == "stage":
            if e["stage"] not in labels:                     # etapa do outro lado (o deal trocou de lado): ignora
                continue
            if e["stage"] == stage:                          # mesma etapa: no máximo corrige o motivo do descarte
                if stage == OFF_STAGE[lado] and e.get("reason"):
                    discard.update(reason=e["reason"], note=e.get("reason_note", ""), by=e["by"])
                continue
            what = f"moveu para {labels[e['stage']]}"
            if e["stage"] == OFF_STAGE[lado]:
                discard = {"reason": e.get("reason", ""), "note": e.get("reason_note", ""), "t": e["t"],
                           "by": e["by"], "from": stage}
                if e.get("reason"):
                    what += f" ({dict(DISCARD_REASONS if lado == 'compra' else CLOSE_REASONS).get(e['reason'], '')})"
            activity.append({"t": e["t"], "by": e["by"], "what": what})
            transitions.append((e["stage"], _parse_t(e["t"])))
            trans_keys.append(e.get("id", ""))
            stage, stage_t, stage_by = e["stage"], e["t"], e["by"]
        elif t == "datas":
            ajustes.update(e.get("starts") or {})
            activity.append({"t": e["t"], "by": e["by"], "what": "ajustou as datas do calendário"})
        elif t == "field":
            fields[e["field"]] = e["value"]
            if e["field"] == "owner":
                activity.append({"t": e["t"], "by": e["by"],
                                 "what": f"definiu {e['value']} como responsável" if e["value"] else "removeu o responsável"})
        elif t == "note":
            notes[e["id"]] = {"id": e["id"], "text": e["text"], "by": e["by"], "t": e["t"], "m": e["m"]}
            activity.append({"t": e["t"], "by": e["by"], "what": "escreveu uma nota"})
        elif t == "note_del":
            notes.pop(e["target"], None)
        elif t == "task":
            tasks[e["id"]] = {"id": e["id"], "text": e["text"], "due": e.get("due", ""), "by": e["by"],
                              "t": e["t"], "done": False, "done_by": ""}
        elif t == "task_done":
            if e["target"] in tasks:
                tasks[e["target"]].update(done=e.get("done", True), done_by=e["by"] if e.get("done", True) else "")
                if e.get("done", True):
                    activity.append({"t": e["t"], "by": e["by"], "what": f"concluiu: {tasks[e['target']]['text']}"})
        elif t == "task_del":
            tasks.pop(e["target"], None)
        elif t == "hide":
            hidden = e.get("on", True)
        elif t == "merge":
            activity.append({"t": e["t"], "by": e["by"], "what": "juntou duas empresas nesta pasta"})
        elif t == "buyer":
            b = buyers.setdefault(e["bid"], {"id": e["bid"], "name": "", "cnpj": "", "tipo": "outro", "status": "lista",
                                             "valor": "", "nota": "", "motivo": "", "score": None, "added": e["t"]})
            before = b["status"]
            for k in ("name", "cnpj", "tipo", "status", "valor", "nota", "motivo", "score", "earnout", "parcelado",
                      "prazo_parcelado", "retencao_pct", "exclusividade", "condicoes") + OFERTA_EXTRAS:
                if k in e:
                    b[k] = e[k]
            b.update(t=e["t"], by=e["by"])
            if (e.get("status") and e["status"] != before) or (e.get("valor") and b["status"] in ("ioi", "bo")):
                buyer_log.append({"t": e["t"], "bid": e["bid"], "status": b["status"], "valor": b.get("valor") or "",
                                  "novo": before == "lista" and e.get("status") not in (None, "lista")})
            if e.get("status") and e["status"] != before and b["name"]:
                activity.append({"t": e["t"], "by": e["by"],
                                 "what": f"{b['name']}: {dict(BUYER_STATUS)[e['status']].lower()}"})
        elif t == "buyer_del":
            buyers.pop(e["bid"], None)
        elif t == "doc":
            dc = docs.setdefault(e["did"], {"id": e["did"], "text": "", "area": "Outros", "status": "pendente", "t": e["t"]})
            before = dc["status"]
            for k in ("text", "area", "status"):
                if k in e:
                    dc[k] = e[k]
            dc.update(by=e["by"], at=e["t"])
            if e.get("status") == "recebido" and before != "recebido" and dc["text"]:
                activity.append({"t": e["t"], "by": e["by"], "what": f"recebeu: {dc['text']}"})
        elif t == "doc_del":
            docs.pop(e["did"], None)

    sc = next((o for o in outs if o["kind"] == "scorecard"), None)
    rx = next((o for o in outs if o["kind"] == "raiox"), None)
    tx = next((o for o in outs if o["kind"] == "transacoes"), None)
    company_outs = [o for o in outs if o["kind"] in COMPANY_KINDS]
    name = (fields.get("name") or (created or {}).get("name")
            or (rx or tx or {}).get("company") or (sc or {}).get("company")
            or (company_outs[0]["company"] if company_outs else "") or did.split(":", 1)[1])
    cnpj = fields.get("cnpj") or next((o["cnpj"] for o in outs if o.get("cnpj")), "") or \
        (cnpjs[0].split(":", 1)[1] if cnpjs else "")
    # codinome do projeto (vem da Análise; dá para definir/editar na pasta)
    project = " ".join(str(fields["projeto"] if "projeto" in fields else
                           next((o.get("project") for o in outs if o.get("project")), "")).split())
    if project and not project.lower().startswith("projeto"):
        project = "Projeto " + project
    if project and norm_name(project) == norm_name(name):     # o nome já é o próprio codinome
        project = ""

    def first(k):
        # o "setor" de relatórios antigos às vezes é só o nome da empresa: esse não serve
        return fields.get(k) or next((o.get(k) for o in outs if o.get(k) and
                                      not (k == "setor" and norm_name(o[k]) == norm_name(o.get("company")))), "")
    fin_src = sc or tx
    fin = {"receita": (fin_src or {}).get("receita"), "ebitda": (fin_src or {}).get("ebitda"),
           "margem": (sc or {}).get("margem"), "ev5x": (fin_src or {}).get("ev5x"),
           # múltiplo da tese da análise (cada tese tem o seu), para o rótulo "EV a 6x EBITDA" da pasta
           "ev_mult_txt": config.fmt_multiple((fin_src or {}).get("ev_mult")) if (fin_src or {}).get("ev_mult") else ""}

    for o in outs:
        activity.append({"t": o["mtime"].astimezone().isoformat(timespec="seconds"),
                         "by": o.get("author") or o.get("host") or "",
                         "what": f"gerou {KIND_LABEL.get(o['kind'], 'um relatório')}"})
    activity.sort(key=lambda a: _epoch(a["t"]), reverse=True)

    ts = [_parse_t(e["t"]) for e in evs] + [o["mtime"] for o in outs]
    last = max([t for t in ts if t] or [_dt.datetime(2000, 1, 1)])
    now = _dt.datetime.now()
    first_seen = min([t for t in ts if t] or [now])
    if ajustes:                                   # datas corrigidas no calendário; a ordem das etapas nunca se inverte
        def dia(v: str) -> _dt.datetime:
            return min(_dt.datetime.fromisoformat(v + "T12:00:00"), now)
        if "inicio" in ajustes:
            first_seen = dia(ajustes["inicio"])
        novas, antes = [], first_seen
        for (s_, t_), k in zip(transitions, trans_keys):
            if t_ and k in ajustes:
                t_ = dia(ajustes[k])
            if t_:
                t_ = max(t_, antes)
                antes = t_
            novas.append((s_, t_))
        transitions = novas
        if transitions and transitions[-1][1] and trans_keys[-1] in ajustes:
            stage_t = transitions[-1][1].isoformat(timespec="seconds")
    # quanto tempo em cada etapa (uma empresa pode voltar a uma etapa: soma)
    seq = [(FIRST_STAGE[lado], first_seen)] + [(s_, t_) for s_, t_ in transitions if t_]
    seq_keys = ["inicio"] + [k for (_s, t_), k in zip(transitions, trans_keys) if t_]
    durs: dict[str, float] = {}
    for i, (s_, t0) in enumerate(seq):
        t1 = seq[i + 1][1] if i + 1 < len(seq) else now
        durs[s_] = durs.get(s_, 0.0) + max(0.0, (t1 - t0).total_seconds())
    stage_days = [{"stage": s_, "label": l_, "days": round(durs[s_] / 86400, 1), "current": s_ == stage}
                  for s_, l_ in stages if s_ in durs]
    # linha do tempo (gráfico de Gantt na pasta do deal): cada passagem por uma etapa, com início e fim
    timeline = [{"stage": s_, "label": labels.get(s_, s_), "start": t0.isoformat(timespec="seconds"),
                 "end": (seq[i + 1][1] if i + 1 < len(seq) else now).isoformat(timespec="seconds"),
                 "current": i + 1 == len(seq), "key": seq_keys[i], "ajustada": seq_keys[i] in ajustes}
                for i, (s_, t0) in enumerate(seq)]
    in_stage_days = round(max(0.0, (now - seq[-1][1]).total_seconds()) / 86400, 1)
    # quando chegou a cada etapa do funil (pular etapas conta as anteriores) — usado no relatório
    order = [s_ for s_, _ in stages if s_ != OFF_STAGE[lado]]
    reach = {FIRST_STAGE[lado]: first_seen}
    for s_, t_ in seq[1:]:
        if s_ in order:
            for s2 in order[1:order.index(s_) + 1]:
                reach.setdefault(s2, t_)
    idle_days = max(0, (now - last).days)
    origem = fields.get("origem") or ("prospeccao" if (created or {}).get("source") == "prospeccao" else "")
    now_ = _dt.datetime.now()
    blist = sorted(buyers.values(), key=lambda b: (_BST.index(b["status"]) if b["status"] in ("desistiu", "descartado") else -_BST.index(b["status"]),
                                                   -(b["score"] or 0), b["name"].lower()))
    n_by = {k: sum(1 for b in blist if b["status"] == k) for k in _BST}
    past = lambda k: sum(1 for b in blist if b["status"] not in ("desistiu", "descartado") and _BST.index(b["status"]) >= _BST.index(k))
    ofertas = [int(b["valor"]) for b in blist if b["status"] in ("ioi", "bo") and b.get("valor")]
    valor_ref = int(fields["valor_ref"]) if fields.get("valor_ref") else None
    fee_pct = float(fields["success_fee"]) if fields.get("success_fee") else None
    base_fee = max(ofertas) if ofertas else valor_ref
    mandato = {"valor_ref": valor_ref, "retainer": int(fields["retainer"]) if fields.get("retainer") else None,
               "success_fee": fee_pct, "mandato_data": fields.get("mandato_data", ""),
               "fee_estimado": round(base_fee * fee_pct / 100) if base_fee and fee_pct else None,
               "melhor_oferta": max(ofertas) if ofertas else None,
               "previsao_closing": fields.get("previsao_closing", ""),
               "divida_liquida": int(fields["divida_liquida"]) if fields.get("divida_liquida") else None,
               "custo_base": int(fields["custo_base"]) if fields.get("custo_base") else None,
               "tributacao": fields.get("tributacao") or "pf", "premissas": premissas_ofertas(fields)}
    for b in blist:                                           # follow-up: dias sem novidade de quem está em conversa
        tb = _parse_t(b.get("t") or "")
        b["dias"] = max(0, (now_ - tb).days) if tb else None
        b["parado"] = bool(b["status"] in BUYER_ATIVO and b["dias"] is not None and b["dias"] >= FOLLOWUP_DIAS)
    bcounts = {"total": len(blist), "abordados": past("abordado"), "nda": past("nda"), "ofertas": past("ioi"),
               "vinculantes": past("bo"), "saiu": n_by["desistiu"] + n_by["descartado"],
               "parados": sum(1 for b in blist if b["parado"])}
    ofertas_cmp = compare_offers(blist, fields)
    dlist = sorted(docs.values(), key=lambda x: (DOC_AREAS.index(x["area"]) if x["area"] in DOC_AREAS else 99, x["t"]))
    dcount = {"total": sum(1 for x in dlist if x["status"] != "nao_aplica"),
              "recebidos": sum(1 for x in dlist if x["status"] == "recebido")}
    open_tasks = sorted((t for t in tasks.values() if not t["done"]), key=lambda t: (t["due"] or "9999", _epoch(t["t"])))
    files = [{"file": o["file"], "kind": o["kind"], "label": KIND_LABEL.get(o["kind"], o["kind"]),
              "when": o["mtime"].strftime("%d/%m/%Y %H:%M"), "ago": _ago(o["mtime"]),
              "verdict": o.get("verdict") or "", "risco": o.get("risco") or "",
              "decisao": o.get("decisao") if o["kind"] == "scorecard" else None,
              "by": o.get("author") or o.get("host") or "", "mine": bool(o.get("mine")),
              "company": o.get("company") or ""} for o in outs]
    return {
        "id": did, "refs": sorted(keys), "name": name, "cnpj": cnpj, "cnpj_fmt": fmt_cnpj(cnpj),
        "stage": stage, "stage_at": stage_t or "", "stage_by": stage_by, "hidden": hidden,
        "owner": fields.get("owner", ""), "uf": first("uf"), "cidade": first("cidade"), "setor": first("setor"),
        "verdict": (sc or {}).get("verdict") or "", "risco": (rx or {}).get("risco") or "",
        "sc_file": (sc or {}).get("file") or "", "decisao": (sc or {}).get("decisao"),
        "fin": fin, "kinds": sorted({o["kind"] for o in outs}),
        "files": files, "notes": sorted(notes.values(), key=lambda n: _epoch(n["t"]), reverse=True),
        "tasks": open_tasks + sorted((t for t in tasks.values() if t["done"]), key=lambda t: _epoch(t["t"]), reverse=True),
        "next_task": open_tasks[0] if open_tasks else None, "n_open": len(open_tasks),
        "activity": activity[:60], "last_ts": last.isoformat(timespec="seconds"), "last_ago": _ago(last),
        "source": (created or {}).get("source", ""), "project": project,
        "first_seen": first_seen.isoformat(timespec="seconds"), "stage_days": stage_days, "timeline": timeline,
        "in_stage_days": in_stage_days, "idle_days": idle_days,
        "stale": stage in (ACTIVE_STAGES if lado == "compra" else SELL_ACTIVE) and idle_days >= STALE_DAYS,
        "lado": lado, "mandato": mandato, "buyers": blist, "buyer_counts": bcounts, "buyer_log": buyer_log,
        "ofertas": ofertas_cmp, "docs": dlist, "doc_counts": dcount,
        "stage_log": [{"stage": s_, "label": labels.get(s_, s_), "t": t_.isoformat(timespec="seconds")}
                      for s_, t_ in transitions if t_],
        "reach": {k: v.isoformat(timespec="seconds") for k, v in reach.items()},
        "discard": ({**discard, "label": dict(DISCARD_REASONS if lado == "compra" else CLOSE_REASONS).get(discard.get("reason"), "")}
                    if stage == OFF_STAGE[lado] else {}),
        "origem": origem, "origem_label": dict(ORIGENS if lado == "compra" else SELL_ORIGENS).get(origem, "")
                                          or dict(ORIGENS + SELL_ORIGENS).get(origem, ""),
        "broker": fields.get("broker", ""),
        "sc_json": (sc or {}).get("json_path", ""),
    }


def _ir_ganho(ganho: float, trib: str) -> float:
    if ganho <= 0 or trib == "nao":
        return 0.0
    if trib == "pj":
        return ganho * 0.34
    imposto, base = 0.0, 0.0
    for teto, aliq in _IR_PF:
        faixa = min(ganho, teto) - base
        if faixa <= 0:
            break
        imposto += faixa * aliq
        base = teto
    return imposto


def premissas_ofertas(fields: dict | None = None) -> dict:
    """Taxa de desconto, IPCA e CDI (% ao ano) da comparação de ofertas. O que o mandato definiu vale; o resto vem da
    última leitura do Banco Central que o app guardou (Selic menos 0,10 para o CDI) ou do padrão, sem buscar nada agora."""
    fields = fields or {}
    out, fonte = dict(PREMISSAS_PADRAO), {k: "padrão" for k in PREMISSAS_PADRAO}
    try:
        from . import pubdata
        m = pubdata._cache_get("macro", 120 * 86400) or {}
        if m.get("ipca_12m") is not None:
            out["ipca_aa"] = float(m["ipca_12m"])
            fonte["ipca_aa"] = "Banco Central, IPCA 12 meses" + (" de " + m["ipca_12m_data"] if m.get("ipca_12m_data") else "")
        if m.get("selic") is not None:
            out["cdi_aa"] = round(float(m["selic"]) - 0.10, 2)
            fonte["cdi_aa"] = "Banco Central, Selic menos 0,10" + (" em " + m["selic_data"] if m.get("selic_data") else "")
    except Exception:
        pass
    for k in PREMISSAS_PADRAO:
        if fields.get(k) not in (None, ""):
            try:
                out[k] = float(fields[k])
                fonte[k] = "definido no mandato"
            except (TypeError, ValueError):
                pass
    return {**out, "fonte": fonte}


def _fator(indice: str, taxa_pct: float, meses: float, prem: dict) -> float:
    """Quanto um valor nominal cresce até ser pago, pelo índice da oferta (IPCA + taxa, CDI + taxa ou prefixado)."""
    if not meses or indice in ("", "sem", None):
        return 1.0
    t, s_ = meses / 12, (taxa_pct or 0) / 100
    if indice == "ipca":
        return ((1 + prem["ipca_aa"] / 100) * (1 + s_)) ** t
    if indice == "cdi":
        return (1 + prem["cdi_aa"] / 100 + s_) ** t
    if indice == "pre":
        return (1 + s_) ** t
    return 1.0


def _vp(valor: float, meses: float, indice: str, taxa_pct: float, prem: dict, n: int = 1) -> float:
    """Valor de hoje de um pagamento futuro (ou de n parcelas iguais até `meses`), corrigido e descontado."""
    if not valor:
        return 0.0
    if not meses:
        return float(valor)
    n = max(1, int(n or 1))
    d = 1 + prem["taxa_desconto"] / 100
    tot = 0.0
    for i in range(1, n + 1):
        m = meses * i / n
        tot += valor / n * _fator(indice, taxa_pct, m, prem) / d ** (m / 12)
    return tot


def offer_calc(valor: float, earnout: float = 0, parcelado: float = 0, prazo_meses: float = 0, retencao_pct: float = 0,
               fee_pct: float | None = None, divida: float = 0, custo_base: float = 0, trib: str = "pf",
               prob_earnout: float = 0.5, taxa_aa: float = 0.15, estrutura: dict | None = None,
               premissas: dict | None = None) -> dict:
    """Uma oferta em números comparáveis.
    Valor ajustado = o que é pago no closing + o valor de hoje do que é pago depois (parcelas, retenção em garantia e
    earn-out, este pela chance de ser pago), cada um corrigido pelo seu índice e descontado pela taxa do mandato,
    + o rollover. Líquido ao vendedor = ajustado − dívida líquida (se o preço for enterprise value) − success fee −
    imposto sobre o ganho de capital (estimativa). Sem estrutura nem premissas, é a conta antiga (15% a.a., earn-out a 50%)."""
    E = estrutura or {}

    def num(k, d=0.0):
        v = str(E.get(k, "")).strip()
        try:
            return float(v) if v else d
        except ValueError:
            return d
    prem = {**PREMISSAS_PADRAO, "taxa_desconto": taxa_aa * 100}
    prem.update({k: float(v) for k, v in (premissas or {}).items() if k in PREMISSAS_PADRAO and v is not None})
    earnout = min(max(earnout, 0), valor)
    parcelado = min(max(parcelado, 0), valor - earnout)
    rollover = min(valor * min(max(num("rollover_pct"), 0), 90) / 100, valor - earnout - parcelado)
    avista = valor - earnout - parcelado - rollover
    retido = min(valor * min(max(retencao_pct, 0), 50) / 100, avista)
    vp_parc = _vp(parcelado, prazo_meses, E.get("parc_indice", ""), num("parc_taxa"), prem, int(num("parcelas_n", 1)))
    prob = min(max(num("earnout_prob", prob_earnout * 100), 0), 100) / 100
    vp_eo = _vp(earnout, num("earnout_prazo"), E.get("eo_indice", ""), num("eo_taxa"), prem)
    vp_ret = _vp(retido, num("retencao_prazo"), E.get("ret_indice", ""), num("ret_taxa"), prem)
    ajustado = (avista - retido) + vp_ret + vp_parc + vp_eo * prob + rollover
    fee = valor * fee_pct / 100 if fee_pct else 0.0
    equity = ajustado - (0 if E.get("base_preco") == "equity" else (divida or 0))
    imposto = _ir_ganho(equity - (custo_base or 0), trib)
    return {"valor": round(valor), "avista": round(avista), "earnout": round(earnout), "parcelado": round(parcelado),
            "retido": round(retido), "no_closing": round(max(avista - retido, 0)), "ajustado": round(ajustado),
            "fee": round(fee), "imposto": round(imposto), "liquido": round(equity - fee - imposto),
            "rollover": round(rollover), "vp_parcelado": round(vp_parc), "vp_earnout": round(vp_eo * prob),
            "vp_retido": round(vp_ret), "earnout_prob": round(prob * 100), "base_preco": E.get("base_preco") or "ev"}


def compare_offers(blist: list[dict], fields: dict) -> list[dict]:
    """Ofertas (indicativas e vinculantes) lado a lado, da melhor para a pior pelo valor ajustado ao risco."""
    num = lambda v: float(v) if str(v or "").replace(".", "", 1).lstrip("-").isdigit() else 0.0
    fee = float(fields["success_fee"]) if fields.get("success_fee") else None
    prem = premissas_ofertas(fields)
    out = []
    for b in blist:
        if b["status"] not in ("ioi", "bo") or not b.get("valor"):
            continue
        c = offer_calc(num(b["valor"]), num(b.get("earnout")), num(b.get("parcelado")), num(b.get("prazo_parcelado")),
                       num(b.get("retencao_pct")), fee, num(fields.get("divida_liquida")), num(fields.get("custo_base")),
                       fields.get("tributacao") or "pf", estrutura={k: b.get(k, "") for k in OFERTA_EXTRAS}, premissas=prem)
        out.append({"bid": b["id"], "name": b["name"], "tipo": b.get("tipo") or "outro", "status": b["status"],
                    "exclusividade": b.get("exclusividade") or "", "condicoes": b.get("condicoes") or "",
                    "prazo_parcelado": b.get("prazo_parcelado") or "", "retencao_pct": b.get("retencao_pct") or "",
                    **{k: b.get(k) or "" for k in OFERTA_EXTRAS if k != "base_preco"}, **c})
    out.sort(key=lambda o: -o["ajustado"])
    if out:
        out[0]["melhor"] = True
    return out


def doc_template_events(ref: str, have: list[dict], extra: list[str] | None = None) -> list[dict]:
    """Eventos para criar a lista padrão do data room (e os documentos que o Diagnóstico apontou), sem repetir."""
    seen = {norm_name(x["text"]) for x in have}
    evs = []
    for area, text in DOC_PADRAO + [("Outros", x) for x in (extra or [])]:
        k = norm_name(text)
        if k and k not in seen:
            seen.add(k)
            evs.append({"type": "doc", "ref": ref, "text": text, "area": area, "status": "pendente"})
    return evs


def diag_docs(d: dict) -> list[str]:
    """Documentos que o Diagnóstico de venda mais recente do mandato disse que os compradores vão pedir."""
    for f in d.get("files") or []:                          # mais recente primeiro
        if f.get("kind") != "diagnostico":
            continue
        for base in config.output_dirs():
            jp = base / (f["file"].rsplit(".", 1)[0] + ".json")
            if jp.exists():
                try:
                    dg = json.loads(jp.read_text(encoding="utf-8")).get("diagnostico") or {}
                    return [str(x).strip()[:200] for x in dg.get("documentos_faltando") or [] if str(x).strip()]
                except Exception:
                    return []
    return []


def add_doc_template(ref: str) -> dict:
    d = find(ref)
    if not d:
        raise ValueError("Mandato não encontrado.")
    evs = doc_template_events(d["id"], d.get("docs") or [], diag_docs(d))
    if evs:
        add_events(evs)
    return {"added": len(evs), "id": d["id"]}


def board() -> dict:
    deals = build()
    summ = []
    for d in deals:
        summ.append({k: d[k] for k in ("id", "name", "cnpj_fmt", "stage", "hidden", "owner", "uf", "cidade", "setor",
                                       "verdict", "decisao", "risco", "kinds", "next_task", "n_open", "last_ago", "last_ts",
                                       "stale", "idle_days", "in_stage_days", "origem", "origem_label", "broker", "project",
                                       "lado", "buyer_counts")}
                    | {"n_notes": len(d["notes"]), "n_files": len(d["files"]),
                       "fee": d["mandato"]["fee_estimado"], "valor_ref": d["mandato"]["valor_ref"],
                       "melhor_oferta": d["mandato"]["melhor_oferta"], "retainer": d["mandato"]["retainer"],
                       "doc_counts": d["doc_counts"],
                       "previsao_closing": d["mandato"]["previsao_closing"],
                       "last_by": (d["activity"][0]["by"] if d["activity"] else ""),
                       "discard_label": d["discard"].get("label", "")})
    lst = lambda xs: [{"id": k, "label": v} for k, v in xs]
    return {"stages": lst(STAGES), "stages_sell": lst(SELL_STAGES), "deals": summ, "me": who(),
            "lado": config.lado(), "origens": lst(ORIGENS), "origens_sell": lst(SELL_ORIGENS),
            "reasons": lst(DISCARD_REASONS), "reasons_sell": lst(CLOSE_REASONS),
            "buyer_status": lst(BUYER_STATUS), "buyer_tipos": lst(BUYER_TIPOS), "stale_days": STALE_DAYS,
            "doc_status": lst(DOC_STATUS), "doc_areas": DOC_AREAS, "tributacao": lst(TRIBUTACAO), "followup_dias": FOLLOWUP_DIAS,
            "oferta_indices": lst(OFERTA_INDICES), "earnout_metricas": lst(EARNOUT_METRICAS), "bases_preco": lst(BASES_PRECO),
            "ev_mult_txt": config.fmt_multiple(), "fees": fees(summ), "broker_nomes": _broker_nomes()}


def _broker_nomes() -> list[str]:
    """Nomes das boutiques do módulo Brokers, para o campo "broker" da pasta do deal sugerir (sem montar a lista inteira)."""
    try:
        from . import brokers
        return brokers.nomes()
    except Exception:
        return []


# ------------------------------------------------------------------ previsão de honorários (sell-side)
# chance de o mandato chegar ao closing em cada etapa e meses típicos até lá (o assessor pode informar o mês)
FEE_PROB = {"pitch": 0.05, "mandato": 0.15, "preparacao": 0.25, "abordagem": 0.35, "ofertas": 0.5,
            "dd": 0.65, "vinculante": 0.8, "closing": 0.92}
FEE_MESES = {"pitch": 9, "mandato": 8, "preparacao": 7, "abordagem": 5, "ofertas": 4, "dd": 3, "vinculante": 2, "closing": 1}
_MES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def _add_months(y: int, m: int, n: int) -> tuple[int, int]:
    k = y * 12 + (m - 1) + n
    return k // 12, k % 12 + 1


def fees(deals: list[dict], today: _dt.date | None = None) -> dict:
    """Success fee esperado dos mandatos de venda: total, ponderado pela chance de fechar em cada etapa,
    por etapa e mês a mês (próximos 12 meses, com os retainers mensais até o closing previsto)."""
    today = today or _dt.date.today()
    mand = [d for d in deals if d.get("lado") == "venda" and not d.get("hidden")]
    ativos = [d for d in mand if d["stage"] in FEE_PROB]
    rows = []
    for d in ativos:
        fee, prob = d.get("fee") or 0, FEE_PROB[d["stage"]]
        prev = d.get("previsao_closing") or ""
        if prev:
            y, m = int(prev[:4]), int(prev[5:7])
            if (y, m) < (today.year, today.month):             # previsão vencida: conta no mês atual
                y, m = today.year, today.month
        else:
            y, m = _add_months(today.year, today.month, FEE_MESES[d["stage"]])
        rows.append({"id": d["id"], "name": d["name"], "project": d.get("project") or "", "stage": d["stage"],
                     "fee": fee or None, "prob": prob, "ponderado": round(fee * prob), "retainer": d.get("retainer") or 0,
                     "mes": f"{y:04d}-{m:02d}", "mes_informado": bool(prev)})
    rows.sort(key=lambda r: -r["ponderado"])
    meses = []
    for i in range(12):
        y, m = _add_months(today.year, today.month, i)
        k = f"{y:04d}-{m:02d}"
        meses.append({"mes": k, "label": f"{_MES[m - 1]}/{str(y)[2:]}",
                      "success": sum(r["ponderado"] for r in rows if r["mes"] == k),
                      "retainer": sum(r["retainer"] for r in rows if r["stage"] != "pitch" and r["mes"] >= k)})
    por_etapa = []
    for st, _lbl in SELL_STAGES:
        if st in FEE_PROB:
            rs = [r for r in rows if r["stage"] == st]
            por_etapa.append({"stage": st, "n": len(rs), "fee": sum(r["fee"] or 0 for r in rs),
                              "prob": FEE_PROB[st], "ponderado": sum(r["ponderado"] for r in rs)})
    vendidas = [d for d in mand if d["stage"] == "vendida"]
    return {"n": len(rows), "sem_fee": sum(1 for r in rows if not r["fee"]),
            "total": sum(r["fee"] or 0 for r in rows), "ponderado": sum(r["ponderado"] for r in rows),
            "retainer_mes": sum(r["retainer"] for r in rows if r["stage"] != "pitch"),
            "proximos_12m": sum(x["success"] + x["retainer"] for x in meses),
            "vendidas": len(vendidas), "fee_vendidas": sum(d.get("fee") or 0 for d in vendidas),
            "por_etapa": por_etapa, "meses": meses, "mandatos": rows}


def find(ref: str) -> dict | None:
    """Deal que contém a chave/arquivo (as chaves de um deal podem mudar: procura em todas)."""
    for d in build():
        if ref == d["id"] or ref in d["refs"] or any(ref == "file:" + f["file"] for f in d["files"]):
            return d
    return None


def default_lado() -> str:
    return "venda" if config.lado() == "venda" else "compra"


def bulk_add(companies: list[dict], stage: str = "triagem") -> dict:
    """Empresas aprovadas na Prospecção → pipeline (origem: prospecção). Não duplica quem já está lá.
    No modo sell-side, as empresas da Prospecção são potenciais clientes: entram como mandato em Pitch."""
    lado = default_lado()
    ok = {s for s, _ in (STAGES if lado == "compra" else SELL_STAGES)} - {OFF_STAGE[lado]}
    if stage not in ok:
        stage = FIRST_STAGE[lado]
    have = set()
    for d in build():
        have.update(d["refs"])
    evs, added, existing = [], 0, 0
    for c in (companies or [])[:500]:
        ref = key_cnpj(c.get("cnpj"))
        if not ref:
            continue
        name = " ".join(str(c.get("nome_fantasia") or c.get("razao_social") or "").split()) or fmt_cnpj(ref[5:])
        kn = key_name(c.get("razao_social") or name)
        if ref in have or (kn and kn in have):
            existing += 1
            continue
        have.update({ref, kn})
        evs.append({"type": "create", "ref": ref, "name": name, "uf": c.get("uf"), "setor": c.get("setor"),
                    "cnae": c.get("cnae"), "source": "prospeccao", "razao": c.get("razao_social"), "lado": lado})
        if stage != FIRST_STAGE[lado]:
            evs.append({"type": "stage", "ref": ref, "stage": stage})
        added += 1
    if evs:
        add_events(evs)
    return {"added": added, "existing": existing}


def new_deal(name: str, cnpj: str = "", stage: str = "triagem", extra: dict | None = None) -> dict:
    """Empresa adicionada à mão (ou pela Prospecção). Se o CNPJ já tem pasta, só reaproveita."""
    ref = key_cnpj(cnpj) or key_name(name)
    if not ref:
        raise ValueError("Informe o nome ou o CNPJ da empresa.")
    extra = dict(extra or {})
    lado = extra.get("lado") if extra.get("lado") in LADOS else default_lado()
    extra["lado"] = lado
    if not stage or stage not in dict(STAGES if lado == "compra" else SELL_STAGES):
        stage = FIRST_STAGE[lado]
    existing = find(ref) or (find(key_name(name)) if key_name(name) else None)
    if existing:                                             # já tem pasta: só leva para a etapa pedida
        if existing.get("lado") != lado:
            add_event({"type": "field", "ref": existing["id"], "field": "lado", "value": lado})
        if stage != existing["stage"] and stage != FIRST_STAGE[lado]:
            add_event({"type": "stage", "ref": existing["id"], "stage": stage})
        return find(existing["id"]) or existing
    add_event({"type": "create", "ref": ref, "name": name or fmt_cnpj(cnpj), **extra})
    if stage != FIRST_STAGE[lado]:
        add_event({"type": "stage", "ref": ref, "stage": stage})
    return find(ref) or {}


def add_buyers(name: str, cnpj: str, buyers: list[dict], ref: str = "") -> dict:
    """Leva compradores (da Lista de compradores) para o mandato da empresa à venda. Cria o mandato se preciso
    e não repete quem já está na lista (só completa o que faltava)."""
    d = find(ref) if ref else None
    if not d:
        d = new_deal(name, cnpj, "", {"lado": "venda", "source": "compradores"})
    if not d or not d.get("id"):
        raise ValueError("Não consegui abrir o mandato dessa empresa.")
    if d.get("lado") != "venda":
        add_event({"type": "field", "ref": d["id"], "field": "lado", "value": "venda"})
        d = find(d["id"]) or d
    have = {b["id"] for b in d.get("buyers") or []}
    evs, added = [], 0
    for b in (buyers or [])[:200]:
        bid = buyer_id("", b.get("cnpj") or "", b.get("name") or "")
        if not bid or bid in have:
            continue
        have.add(bid)
        evs.append({"type": "buyer", "ref": d["id"], "bid": bid, "name": b.get("name"), "cnpj": b.get("cnpj"),
                    "tipo": b.get("tipo") if b.get("tipo") in dict(BUYER_TIPOS) else "outro", "status": "lista",
                    "motivo": b.get("motivo") or "", "score": b.get("score")})
        added += 1
    if evs:
        add_events(evs)
    return {"id": d["id"], "added": added, "existing": len(buyers or []) - added}
