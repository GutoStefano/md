"""Prospecção de investidores: quem investe em fundos de private equity / venture no Brasil.

Base 100% pública e grátis (dados abertos da CVM), montada no computador do cliente:
- Cadastro de fundos (registro_fundo_classe.zip): todos os FIPs e Fiagros, com a gestora.
- Informe quadrimestral de FIP: capital comprometido/integralizado, PL e cotistas por TIPO
  (pessoa física, fundo de pensão, RPPS, estrangeiro, seguradora, outros fundos…).
- Carteira mensal dos fundos (CDA, bloco 2 = cotas de fundos): quais fundos aplicam em cotas de
  FIP/Fiagro. A gestora desses fundos é o INVESTIDOR (LP): multi-family offices, private banks,
  gestoras com fundos de fundos. Usamos 4 fotos (agora, 1, 2 e 3 anos atrás) para o histórico.

Duas visões:
- Investidores (LPs): gestoras cujos fundos aplicam em fundos de PE de terceiros, com o setor,
  o tamanho, o ticket e a atividade recente dessas aplicações.
- Gestoras de PE: quem levanta FIPs (co-investidores, compradores, fundos de fundos), com o
  perfil dos cotistas de cada uma.

O setor de cada fundo vem do nome/tipo do fundo (ex.: "Fiagro", "Agro", "Infraestrutura"):
é uma INDICAÇÃO, marcada como tal na tela. Só empresas: gestores pessoa física ficam de fora.
"""
from __future__ import annotations

import datetime as _dt
import gzip
import io
import json
import re
import threading
import time
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

from . import config

CVM = "https://dados.cvm.gov.br/dados"
DIR = config.DATA_DIR / "investidores"
SRC = DIR / "fontes"
BASE = DIR / "base.json.gz"
BASE_VERSION = 1
UA = {"User-Agent": "Mozilla/5.0 (MergeDesk; +https://mergedesk.com.br)"}

# setor indicado pelo nome do fundo (sem acento, maiúsculas). Fiagro = Agro sempre.
SECTORS = [
    ("agro", "Agro", r"AGRO|AGRI|AGRIC|RURAL|FAZEND|GRAO|SOJA|CANA|ACUCAR|ETANOL|PECUAR|FLOREST|MADEIRA|CAFE\b|"
                     r"ALGODAO|PROTEINA|ALIMENT|FOOD|IRRIGA|FERTILIZ|FIAGRO|CITRUS|LEITE|GADO|BOVIN"),
    ("infra", "Infraestrutura", r"INFRA|SANEAMENT|RODOVI|FERROV|PORTO|PORTUAR|AEROPORT|TRANSMISS|CONCESS|TELECOM|TORRE"),
    ("energia", "Energia", r"ENERG|SOLAR|EOLIC|HIDREL|\bPCH|GERACAO|RENOVAV|BIOGAS|BIOMASS|\bGAS\b|PETROL|OLEO|POWER"),
    ("tech", "Tecnologia / venture", r"TECH|TECNOLOG|INOVAC|INNOVA|VENTURE|STARTUP|DIGITAL|SOFTWARE|CAPITAL SEMENTE|"
                                     r"\bSEED|EMPRESAS EMERGENTES|CORPORATE VENTURE|\bCVC\b|DEEP ?TECH"),
    ("saude", "Saúde", r"SAUDE|HEALTH|HOSPITAL|MEDIC|FARMA|CLINIC|ODONTO|LIFE ?SCIENCE|BIOTEC"),
    ("educacao", "Educação", r"EDUCA|ENSINO|ESCOLA|EDTECH"),
    ("imob", "Imobiliário", r"IMOBILI|REAL ESTATE|SHOPPING|LOTEAMENT|RESIDENC|\bHOTEL|LOGISTICO"),
    ("financeiro", "Serviços financeiros", r"\bCREDITO|FINTECH|PAGAMENT|SEGUR|\bBANK|BANCO DIGITAL"),
    ("industria", "Indústria", r"INDUSTR|MANUFAT|QUIMIC|METALUR|SIDERUR|EMBALAG"),
    ("logistica", "Logística", r"LOGISTIC|TRANSPORT|ARMAZEN"),
    ("consumo", "Varejo e consumo", r"VAREJO|RETAIL|CONSUMO|CONSUMER|FRANQUIA|\bMODA\b"),
    ("mineracao", "Mineração", r"MINERA|MINERIO|MINING"),
]
SECTOR_LABEL = {k: lbl for k, lbl, _ in SECTORS}
_SECTOR_RX = [(k, re.compile(rx)) for k, _l, rx in SECTORS]

STRATS = [
    ("venture", "Venture / capital semente", r"CAPITAL SEMENTE|EMPRESAS EMERGENTES|VENTURE|STARTUP|\bSEED|INOVAC"),
    ("infra", "Infraestrutura (FIP-IE)", r"INFRA|\bIE\b|\bPD ?& ?I\b"),
    ("growth", "Growth / buyout (multiestratégia)", r"MULTIESTRAT|\bMULTI\b|PRIVATE EQUITY|GROWTH|BUYOUT|CAPITAL PARTNERS"),
    ("fof", "Fundo de fundos", r"COTAS DE FUNDOS|\bFIC\b|FUNDO DE FUNDOS|FEEDER"),
    ("search", "Search fund", r"SEARCH"),
]
STRAT_LABEL = {k: lbl for k, lbl, _ in STRATS}
STRAT_LABEL.update({"fiagro": "Fiagro de participações", "agrocred": "Fiagro de crédito ou terras", "esg": "ESG / impacto"})

# tipo do Fiagro: pelo que ele tem na carteira (informe mensal) ou, sem informe, pelo nome
_FIAGRO_EQ = re.compile(r"PARTICIPAC|\bFIP\b")
_FIAGRO_CRED = re.compile(r"CREDITO|CREDITORIO|\bFIDC\b|\bCRA\b|RECEBIVE|\bRENDA\b|IMOBILI|\bFII\b|TERRAS?\b")
_STRAT_RX = [(k, re.compile(rx)) for k, _l, rx in STRATS]

# tipos de cotista do informe de FIP (sufixos NR_COTST_SUBSCR_* / PR_COTA_SUBSCR_*)
COTST = [
    ("pf", "Pessoas físicas", ["PF"]),
    ("efpc", "Fundos de pensão (EFPC)", ["EFPC"]),
    ("rpps", "Previdência de servidores (RPPS)", ["RPPS"]),
    ("invnr", "Investidores estrangeiros", ["INVNR"]),
    ("fundos", "Outros fundos", ["FI", "FII", "CLASSE"]),
    ("segur", "Seguradoras e previdência aberta", ["SEGUR", "CAPITALIZ", "EAPC"]),
    ("financ", "Bancos e instituições financeiras", ["BANCO", "PJ_FINANC", "CORRETORA_DISTRIB", "DISTRIB"]),
    ("corp", "Empresas (corporate)", ["PJ_NAO_FINANC"]),
    ("outro", "Outros", ["OUTRO"]),
]
COTST_LABEL = {k: lbl for k, lbl, _ in COTST}

_BANK_RX = re.compile(r"\bBANCO\b|\bBTG\b|ITAU|BRADESCO|SANTANDER|\bSAFRA\b|\bUBS\b|J\.?P\.? ?MORGAN|CREDIT SUISSE|"
                      r"\bXP\b|\bCAIXA\b|\bBB\b|CITI|JULIUS|PICTET|GOLDMAN|MORGAN STANLEY|SICREDI|SICOOB")

_PREV_RX = re.compile(r"FUNDACAO|PREVIDENCI|\bPREVI\b|FUNCEF|PETROS|\bVALIA\b|FUNDO DE PENS|CAIXA DE ASSIST|SISTEL|REAL GRANDEZA")
_SEGUR_RX = re.compile(r"SEGUR|RESSEGUR|\bIRB\b|MAPFRE|SULAMERICA|BRASILPREV|ICATU|PRUDENTIAL|CAPITALIZ")

_STATE = {"state": "idle", "pct": 0, "msg": "", "error": "", "started": 0.0}
_LOCK = threading.Lock()
_MEM = {"mtime": 0.0, "data": None}


# ---------------------------------------------------------------------------- utilidades
def _digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s or "").upper())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _num(x) -> float:
    try:
        v = float(str(x).replace(",", "."))
        return v if v == v else 0.0          # NaN -> 0
    except (TypeError, ValueError):
        return 0.0


def _year(s) -> int | None:
    m = re.match(r"(\d{4})", str(s or ""))
    return int(m.group(1)) if m else None


def custom_terms(txt: str) -> list[str]:
    """Setor escrito à mão: "saneamento, pet" -> ["SANEAMENTO", "PET"] (mín. 3 letras cada)."""
    return [t for t in (" ".join(_norm(x).split()) for x in re.split(r"[,;/|]", str(txt or ""))) if len(t) >= 3][:8]


def _custom_rx(terms: list[str]):
    # começo de palavra: "SANEAMENT" pega SANEAMENTO; "PET" pega PET e PETSHOP (e também PETROLEO; o usuário vê os fundos)
    return re.compile("|".join(r"(?<![A-Z0-9])" + re.escape(t) for t in terms)) if terms else None


def sector_label(k: str, custom: str = "") -> str:
    return SECTOR_LABEL.get(k) or (custom if k == "custom" else k)


def sectors_of(name: str, tipo: str = "") -> list[str]:
    n = _norm(name)
    out = [k for k, rx in _SECTOR_RX if rx.search(n)]
    if tipo == "FIAGRO" and "agro" not in out:
        out.insert(0, "agro")
    return out


def strats_of(name: str, tipo: str = "", esg: bool = False, fiagro_kind: str = "") -> list[str]:
    n = _norm(name)
    out = [k for k, rx in _STRAT_RX if rx.search(n)]
    if tipo == "FIAGRO":
        kind = fiagro_kind or ("eq" if _FIAGRO_EQ.search(n) else "cred" if _FIAGRO_CRED.search(n) else "")
        out.append("agrocred" if kind == "cred" else "fiagro")
    if esg or re.search(r"\bIS\b|IMPACT|\bESG\b|SUSTENTAV", n):
        out.append("esg")
    return out


def _set(**kw) -> None:
    with _LOCK:
        _STATE.update(kw)


def status() -> dict:
    with _LOCK:
        st = dict(_STATE)
    info = base_info()
    st["base"] = info
    return st


def base_info() -> dict | None:
    if not BASE.exists():
        return None
    try:
        d = _load()
        return {"built_at": d.get("built_at"), "ref_month": d.get("ref_month"), "months": d.get("months"),
                "n_lps": len(d.get("lps") or []), "n_gps": len(d.get("gps") or []), "n_fips": len(d.get("fips") or {}),
                "age_days": max(0, (_dt.date.today() - _dt.date.fromisoformat(str(d.get("built_at"))[:10])).days)}
    except Exception:
        return None


def _load() -> dict:
    mt = BASE.stat().st_mtime
    if _MEM["data"] is None or _MEM["mtime"] != mt:
        with gzip.open(BASE, "rt", encoding="utf-8") as fh:
            _MEM["data"] = json.load(fh)
        _MEM["mtime"] = mt
    return _MEM["data"]


# ---------------------------------------------------------------------------- download
def _fetch(url: str, dest: Path, lo: float, hi: float, label: str, max_age_days: float = 0) -> Path:
    """Baixa `url` para `dest` (com progresso entre lo..hi). Arquivo recente o bastante é reaproveitado."""
    if dest.exists() and max_age_days and time.time() - dest.stat().st_mtime < max_age_days * 86400:
        _set(pct=hi)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    last_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as fh:
                total = int(r.headers.get("Content-Length") or 0)
                got = 0
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    fh.write(chunk)
                    got += len(chunk)
                    if total:
                        _set(pct=round(lo + (hi - lo) * got / total, 1),
                             msg=f"{label} ({got / 1e6:.0f} de {total / 1e6:.0f} MB)")
            tmp.replace(dest)
            return dest
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 + attempt * 3)
    if dest.exists():                       # sem internet: usa a cópia anterior
        return dest
    raise RuntimeError(f"Não consegui baixar {label} da CVM ({last_err}).")


def _cda_months() -> list[str]:
    req = urllib.request.Request(f"{CVM}/FI/DOC/CDA/DADOS/", headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode("utf-8", "replace")
    return sorted(set(re.findall(r"cda_fi_(\d{6})\.zip", html)))


def _shift(month: str, years: int) -> str:
    return f"{int(month[:4]) - years}{month[4:]}"


def _csv(zf: zipfile.ZipFile, contains: str):
    import pandas as pd
    name = next(n for n in zf.namelist() if contains in n)
    return _read(zf.open(name))


def _read(src):
    """CSV da CVM: ';', latin-1 e SEM aspas (um nome com aspas solta não pode quebrar a leitura)."""
    import pandas as pd
    return pd.read_csv(src, sep=";", encoding="latin-1", dtype=str, low_memory=False, quoting=3, on_bad_lines="skip")


# ---------------------------------------------------------------------------- montagem
def build() -> dict:
    """Baixa as fontes da CVM e monta a base (≈ 80 MB de download na primeira vez)."""
    import pandas as pd
    _set(msg="Consultando a CVM…", pct=1)
    months = _cda_months()
    if len(months) < 2:
        raise RuntimeError("A CVM não respondeu com a lista de carteiras dos fundos. Tente de novo mais tarde.")
    ref = months[-2]                                  # o último mês costuma estar incompleto
    snaps = [m for m in (ref, _shift(ref, 1), _shift(ref, 2), _shift(ref, 3)) if m in months]

    # 1) cadastro de fundos e classes
    reg = _fetch(f"{CVM}/FI/CAD/DADOS/registro_fundo_classe.zip", SRC / "registro_fundo_classe.zip", 2, 12,
                 "Cadastro de fundos da CVM", max_age_days=3)
    with zipfile.ZipFile(reg) as z:
        rf = _csv(z, "registro_fundo.csv")
        rc = _csv(z, "registro_classe.csv")
    rf["cnpj"] = rf["CNPJ_Fundo"].map(_digits)
    rc["cnpj"] = rc["CNPJ_Classe"].map(_digits)
    fundo_by_id = {r.ID_Registro_Fundo: r for r in rf.itertuples(index=False)}

    def info_of_fund(r) -> dict:
        pf = str(getattr(r, "Tipo_Pessoa_Gestor", "") or "") == "PF"
        return {"gp": str(r.Gestor or "").strip(), "gp_cnpj": _digits(r.CPF_CNPJ_Gestor), "gp_pf": pf,
                "tipo": str(r.Tipo_Fundo or ""), "nome": str(r.Denominacao_Social or "").strip(),
                "sit": str(r.Situacao or ""), "ano": _year(r.Data_Constituicao) or _year(r.Data_Registro)}

    who: dict[str, dict] = {}                         # CNPJ de fundo OU de classe -> gestora e dados
    for r in rf.itertuples(index=False):
        if r.cnpj:
            who[r.cnpj] = info_of_fund(r)
    excl: dict[str, bool] = {}
    esg: dict[str, bool] = {}
    for r in rc.itertuples(index=False):
        f = fundo_by_id.get(r.ID_Registro_Fundo)
        if f is None or not r.cnpj:
            continue
        d = dict(who.get(f.cnpj) or info_of_fund(f))
        d["nome_classe"] = str(r.Denominacao_Social or "").strip()
        who[r.cnpj] = d
        excl[r.cnpj] = str(r.Exclusivo or "") == "S"
        esg[r.cnpj] = str(r.Classe_ESG or "") == "S"
        excl.setdefault(f.cnpj, excl[r.cnpj])
        esg[f.cnpj] = esg.get(f.cnpj) or esg[r.cnpj]
    pe_ids = {c for c, d in who.items() if d["tipo"] in ("FIP", "FIAGRO")}

    # 2) informe quadrimestral (capital e cotistas por tipo)
    year = _dt.date.today().year
    qframes = []
    for i, y in enumerate((year - 1, year)):
        try:
            p = _fetch(f"{CVM}/FIP/DOC/INF_QUADRIMESTRAL/DADOS/inf_quadrimestral_fip_{y}.csv",
                       SRC / f"inf_quadrimestral_fip_{y}.csv", 12 + 4 * i, 16 + 4 * i, f"Informe dos FIPs {y}", max_age_days=3)
            qframes.append(_read(p))
        except Exception:
            continue
    quad: dict[str, dict] = {}
    if qframes:
        q = pd.concat(qframes, ignore_index=True)
        q["cnpj"] = q["CNPJ_FUNDO_CLASSE"].map(_digits)
        q = q.sort_values("DT_COMPTC").drop_duplicates("cnpj", keep="last")
        for r in q.to_dict("records"):
            cot, pct = {}, {}
            for k, _lbl, sufs in COTST:
                cot[k] = int(sum(_num(r.get(f"NR_COTST_SUBSCR_{s}")) for s in sufs))
                pct[k] = round(sum(_num(r.get(f"PR_COTA_SUBSCR_{s}")) for s in sufs), 2)
            quad[r["cnpj"]] = {"dt": r.get("DT_COMPTC"), "pl": _num(r.get("VL_PATRIM_LIQ")),
                               "comprom": _num(r.get("VL_CAP_COMPROM")), "subscr": _num(r.get("VL_CAP_SUBSCR")),
                               "integr": _num(r.get("VL_CAP_INTEGR")),
                               "n_cot": int(_num(r.get("NR_TOTAL_COTST_SUBSCR")) or sum(cot.values())),
                               "cot": cot, "pct": pct}

    # 2b) Fiagros: participação em empresas x crédito/terras, pela carteira do informe mensal
    fiagro_kind: dict[str, str] = {}
    try:
        req = urllib.request.Request(f"{CVM}/FIAGRO/DOC/INF_MENSAL/DADOS/", headers=UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            fm = sorted(set(re.findall(r"inf_mensal_fiagro_(\d{6})\.zip", r.read().decode("utf-8", "replace"))))
        if fm:
            p = _fetch(f"{CVM}/FIAGRO/DOC/INF_MENSAL/DADOS/inf_mensal_fiagro_{fm[-1]}.zip",
                       SRC / f"inf_mensal_fiagro_{fm[-1]}.zip", 19, 20, "Informe dos Fiagros", max_age_days=10)
            with zipfile.ZipFile(p) as z:
                fa = _read(z.open(next(n for n in z.namelist() if "subclasse" not in n)))
            eq_cols = ["Participacoes_Societarias", "Titulos_Participacoes_Societarias", "FIP", "Acoes_Certificados_Deposito"]
            cr_cols = ["Valor_Titulos_Credito", "CRA", "Direitos_Creditorios_Agronegocio", "Titulos_Divida_Corporativa",
                       "LCA", "Demais_Direitos_Creditorios", "Imoveis_Rurais", "Direitos_Creditorios_Imoveis_Rurais", "FII", "CRI"]
            for r in fa.to_dict("records"):
                eq = sum(_num(r.get(c)) for c in eq_cols)
                cr = sum(_num(r.get(c)) for c in cr_cols)
                if eq or cr:
                    fiagro_kind[_digits(r.get("CNPJ_Classe"))] = "eq" if eq >= cr else "cred"
    except Exception:
        pass

    # 3) carteiras dos fundos: quem aplica em cotas de FIP/Fiagro (4 fotos anuais)
    hold: list[tuple] = []                            # (mês, CNPJ detentor, nome detentor, CNPJ do FIP, valor, aporte)
    span = 78.0 / max(1, len(snaps))
    for i, m in enumerate(snaps):
        lo = 20 + span * i
        p = _fetch(f"{CVM}/FI/DOC/CDA/DADOS/cda_fi_{m}.zip", SRC / f"cda_fi_{m}.zip", lo, lo + span * 0.8,
                   f"Carteiras dos fundos {m[4:]}/{m[:4]}", max_age_days=(5 if m == ref else 3650))
        _set(msg=f"Lendo as carteiras de {m[4:]}/{m[:4]}…", pct=round(lo + span * 0.85, 1))
        with zipfile.ZipFile(p) as z:
            b = _csv(z, "BLC_2")
        hcol = "CNPJ_FUNDO_CLASSE" if "CNPJ_FUNDO_CLASSE" in b.columns else "CNPJ_FUNDO"
        icol = "CNPJ_FUNDO_CLASSE_COTA" if "CNPJ_FUNDO_CLASSE_COTA" in b.columns else "CNPJ_FUNDO_COTA"
        b["inv"] = b[icol].map(_digits)
        b = b[b["inv"].isin(pe_ids)]
        for r in b.itertuples(index=False):
            hold.append((m, _digits(getattr(r, hcol)), str(r.DENOM_SOCIAL or "").strip(), r.inv,
                         _num(r.VL_MERC_POS_FINAL), _num(r.VL_AQUIS_NEGOC)))

    _set(msg="Organizando investidores e gestoras…", pct=98)
    data = _aggregate(who, excl, esg, pe_ids, quad, hold, ref, snaps, fiagro_kind)
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = BASE.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(BASE)
    _MEM["data"] = None
    return data


def _aggregate(who, excl, esg, pe_ids, quad, hold, ref, snaps, fiagro_kind=None) -> dict:
    fiagro_kind = fiagro_kind or {}
    # ---- fundos de PE (um registro por CNPJ do FIP; classe e fundo apontam para o mesmo dado)
    fips: dict[str, dict] = {}
    for c in pe_ids:
        d = who[c]
        nome = d.get("nome_classe") or d["nome"]
        q = quad.get(c) or {}
        fips[c] = {"nome": nome, "tipo": d["tipo"], "gp": d["gp"], "gp_cnpj": d["gp_cnpj"], "gp_pf": d["gp_pf"],
                   "ativo": "Cancel" not in d["sit"], "ano": d["ano"],
                   "set": sectors_of(nome + " " + d["nome"], d["tipo"]),
                   "est": strats_of(nome + " " + d["nome"], d["tipo"], esg.get(c, False), fiagro_kind.get(c, "")),
                   "pl": round(q.get("pl", 0)), "comprom": round(q.get("comprom", 0)),
                   "integr": round(q.get("integr", 0)), "n_cot": q.get("n_cot", 0),
                   "cot": q.get("cot") or {}, "pct": q.get("pct") or {}}

    gp_nfips: dict[str, int] = {}
    for f in fips.values():                           # quantos fundos de PE cada gestora já teve (estreante = até 2)
        if f["gp_cnpj"]:
            gp_nfips[f["gp_cnpj"]] = gp_nfips.get(f["gp_cnpj"], 0) + 1

    # ---- investidores (LPs): gestora do fundo que aplica em cotas de FIP
    lps: dict[str, dict] = {}
    for (m, h, hname, inv, val, aq) in hold:
        hd = who.get(h)
        if not hd or not hd["gp_cnpj"]:
            continue
        if hd["gp_pf"]:                              # gestor pessoa física: fora (só empresas)
            continue
        lp = lps.setdefault(hd["gp_cnpj"], {"id": hd["gp_cnpj"], "nome": hd["gp"], "veic": set(), "excl_v": 0.0,
                                             "tot_v": 0.0, "pos": {}})
        f = fips.get(inv) or {}
        p = lp["pos"].setdefault(inv, {"fip": inv, "own": f.get("gp_cnpj") == hd["gp_cnpj"], "v": 0.0, "aq": 0.0,
                                       "meses": set(), "vm": {}})
        p["meses"].add(m)
        p["vm"][m] = p["vm"].get(m, 0.0) + val
        if m == ref:
            p["v"] += val
            p["aq"] += aq
            lp["veic"].add(h)
            lp["tot_v"] += val
            if excl.get(h):
                lp["excl_v"] += val

    out_lps = []
    for lp in lps.values():
        pos = []
        for p in lp["pos"].values():
            ms = sorted(p["meses"])
            # vmax = maior posição nas fotos (pesa o histórico); novo = só aparece na foto atual
            pos.append({"fip": p["fip"], "own": p["own"], "v": round(p["v"]), "aq": round(p["aq"]),
                        "vmax": round(max(p["vm"].values() or [0])), "atual": ref in p["meses"], "primeiro": ms[0],
                        "novo": ms[0] == ref and len(snaps) > 1})
        nome = lp["nome"]
        pct_excl = round(100 * lp["excl_v"] / lp["tot_v"]) if lp["tot_v"] else 0
        nn = _norm(nome)
        perfil = ("prev" if _PREV_RX.search(nn) else "segur" if _SEGUR_RX.search(nn) else "banco" if _BANK_RX.search(nn)
                  else "family" if pct_excl >= 50 else "gestora")
        out_lps.append({"id": lp["id"], "nome": nome, "perfil": perfil, "pct_excl": pct_excl,
                        "n_veic": len(lp["veic"]), "pos": pos})

    # ---- gestoras de PE: quem levanta FIPs, com o perfil de cotistas
    gps: dict[str, dict] = {}
    for c, f in fips.items():
        if not f["gp_cnpj"] or f["gp_pf"]:
            continue
        g = gps.setdefault(f["gp_cnpj"], {"id": f["gp_cnpj"], "nome": f["gp"], "fips": [], "lps": set()})
        g["fips"].append(c)
    for lp in out_lps:
        for p in lp["pos"]:
            f = fips.get(p["fip"])
            if f and f["gp_cnpj"] in gps and not p["own"] and p["atual"]:
                gps[f["gp_cnpj"]]["lps"].add(lp["id"])
    out_gps = [{"id": g["id"], "nome": g["nome"], "fips": g["fips"], "lps": sorted(g["lps"])} for g in gps.values()]

    return {"v": BASE_VERSION, "built_at": _dt.datetime.now().isoformat(timespec="seconds"), "ref_month": ref,
            "months": snaps, "fips": fips, "lps": out_lps, "gps": out_gps, "gp_nfips": gp_nfips}


# ---------------------------------------------------------------------------- tarefa em segundo plano
def start() -> dict:
    with _LOCK:
        if _STATE["state"] == "running":
            return {"ok": True, "running": True}
        _STATE.update(state="running", pct=0, msg="Começando…", error="", started=time.time())

    def run():
        try:
            build()
            _set(state="done", pct=100, msg="Base de investidores pronta.")
        except Exception as e:  # noqa: BLE001
            _set(state="error", error=str(e) or "Falha ao montar a base.", msg="")
    threading.Thread(target=run, daemon=True, name="investidores-base").start()
    return {"ok": True}


# ---------------------------------------------------------------------------- consulta
def _mi(v) -> float:
    try:
        return float(v or 0) * 1e6
    except (TypeError, ValueError):
        return 0.0


def _lp_view(lp: dict, fips: dict, gp_nfips: dict, f: dict) -> dict | None:
    """Métricas do investidor com as aplicações que valem para os filtros (próprios fundos, período)."""
    own = bool(f.get("own"))
    hist = f.get("period", "3a") == "3a"
    eq_only = f.get("equity_only", True)
    pos = [p for p in lp["pos"] if (own or not p["own"])
           and not (eq_only and "agrocred" in ((fips.get(p["fip"]) or {}).get("est") or []))]
    cur = [p for p in pos if p["atual"] and p["v"] > 0]
    scope = pos if hist else cur
    if not cur and not scope:
        return None
    total = sum(p["v"] for p in cur)
    by_set: dict[str, float] = {}
    by_est: dict[str, int] = {}
    gps_b: dict[str, float] = {}
    emerg = 0
    tot_w = 0.0                                       # base da %: TODA a exposição (com ou sem setor indicado)
    for p in scope:
        fd = fips.get(p["fip"]) or {}
        w = (p.get("vmax") or p["v"]) if hist else p["v"]
        tot_w += w or 1.0
        for s in fd.get("set") or []:
            by_set[s] = by_set.get(s, 0.0) + (w or 1.0)
        for s in fd.get("est") or []:
            by_est[s] = by_est.get(s, 0) + 1
        if fd.get("gp"):
            gps_b[fd["gp"]] = gps_b.get(fd["gp"], 0.0) + w
        if fd.get("gp_cnpj") and gp_nfips.get(fd["gp_cnpj"], 0) <= 2:
            emerg += 1
    set_tot = tot_w or 1.0
    n_cur = len(cur)
    sel = [s for s in (f.get("sectors") or []) if s in by_set]
    sec_v = sum(by_set[s] for s in sel)                # R$ aplicados nos setores escolhidos
    return {"id": lp["id"], "nome": lp["nome"], "perfil": lp["perfil"], "pct_excl": lp["pct_excl"],
            "total": round(total), "n_fips": n_cur, "n_hist": len(scope), "ticket": round(total / n_cur) if n_cur else 0,
            "maior": max((p["v"] for p in cur), default=0),
            "novos": sum(1 for p in pos if p["novo"]), "aportes": round(sum(p["aq"] for p in cur)),
            "setores": sorted(([k, round(100 * v / set_tot)] for k, v in by_set.items()), key=lambda x: -x[1]),
            "estrat": sorted(by_est, key=lambda k: -by_est[k]),
            "gps": [g for g, _v in sorted(gps_b.items(), key=lambda x: -x[1])][:4], "n_gps": len(gps_b),
            "emerg": emerg, "n_veic": lp["n_veic"], "sec_v": round(sec_v), "sec_share": 100 * sec_v / set_tot}


def _gp_view(g: dict, fips: dict, f: dict) -> dict | None:
    eq_only = f.get("equity_only", True)
    fl = [fips[c] for c in g["fips"] if c in fips and not (eq_only and "agrocred" in (fips[c].get("est") or []))]
    act = [x for x in fl if x["ativo"]]
    if not act:
        return None
    comprom = sum(x["comprom"] for x in act)
    pl = sum(x["pl"] for x in act)
    by_set: dict[str, int] = {}
    by_est: dict[str, int] = {}
    for x in fl:
        for s in x["set"]:
            by_set[s] = by_set.get(s, 0) + 1
        for s in x["est"]:
            by_est[s] = by_est.get(s, 0) + 1
    # perfil dos cotistas ponderado pelo capital comprometido de cada fundo
    wsum, mix = 0.0, {}
    cot_tot = {}
    for x in act:
        w = x["comprom"] or x["pl"] or 0
        if x.get("pct"):
            for k, v in x["pct"].items():
                mix[k] = mix.get(k, 0.0) + v * w
            wsum += w
        for k, v in (x.get("cot") or {}).items():
            cot_tot[k] = cot_tot.get(k, 0) + v
    mix = {k: round(v / wsum, 1) for k, v in mix.items() if wsum and v} if wsum else {}
    anos = [x["ano"] for x in act if x.get("ano")]
    nset = len(fl) or 1
    sel = set(f.get("sectors") or [])
    sec_v = sum((x["comprom"] or x["pl"] or 0) for x in act if sel & set(x["set"]))
    return {"id": g["id"], "nome": g["nome"], "n_fips": len(act), "n_total": len(fl), "comprom": round(comprom),
            "pl": round(pl), "primeiro": min(anos) if anos else None, "ultimo": max(anos) if anos else None,
            "setores": sorted(([k, round(100 * v / nset)] for k, v in by_set.items()), key=lambda x: -x[1]),
            "estrat": sorted(by_est, key=lambda k: -by_est[k]), "mix": mix,
            "cotistas": sum(x.get("n_cot") or 0 for x in act), "cot": cot_tot, "n_lps": len(g["lps"]),
            "sec_v": round(sec_v), "n_sec": sum(1 for x in fl if sel & set(x["set"])),
            "sec_share": 100 * sum(1 for x in fl if sel & set(x["set"])) / nset}


def search(filters: dict) -> dict:
    if not BASE.exists():
        raise FileNotFoundError("A base de investidores ainda não foi baixada.")
    d = _load()
    fips, lens = d["fips"], (filters.get("lens") or "lps")
    sectors = [s for s in (filters.get("sectors") or []) if s in SECTOR_LABEL]
    terms = custom_terms(filters.get("sector_txt"))
    n_custom = 0
    if terms:                                         # setor escrito à mão: entra como mais um setor ("custom")
        rx = _custom_rx(terms)
        hit = {c for c, x in fips.items() if rx.search(_norm(x.get("nome") or ""))}
        n_custom = len(hit)
        fips = {c: ({**x, "set": list(x.get("set") or []) + ["custom"]} if c in hit else x) for c, x in fips.items()}
        sectors = sectors + ["custom"]
        filters = {**filters, "sectors": sectors}
    strats = [s for s in (filters.get("strats") or []) if s in STRAT_LABEL]
    focus = bool(filters.get("focus"))
    q = _norm(filters.get("q") or "").strip()
    rows = []
    if lens == "lps":
        for lp in d["lps"]:
            v = _lp_view(lp, fips, d.get("gp_nfips") or {}, filters)
            if not v:
                continue
            sp = dict(v["setores"])
            if sectors and (v["sec_v"] <= 0 and not v.get("n_sec") or (focus and v["sec_share"] < 30)):
                continue                                  # exato (sem arredondar): 0,3% em agro ainda é histórico em agro
            if strats and not any(s in v["estrat"] for s in strats):
                continue
            if v["total"] < _mi(filters.get("min_total")) or (filters.get("max_total") and v["total"] > _mi(filters.get("max_total"))):
                continue
            if filters.get("min_ticket") and v["ticket"] < _mi(filters.get("min_ticket")):
                continue
            if filters.get("min_funds") and v["n_fips"] < int(filters.get("min_funds") or 0):
                continue
            if filters.get("perfil") and v["perfil"] != filters["perfil"]:
                continue
            if filters.get("recent") and not v["novos"]:
                continue
            if filters.get("emerging") and not v["emerg"]:
                continue
            if q and q not in _norm(v["nome"]) and not any(q in _norm(g) for g in v["gps"]):
                continue
            v["fit"] = sum(sp.get(s, 0) for s in sectors) if sectors else None
            rows.append(v)
        key = filters.get("sort") or ("sec_v" if sectors else "total")
    else:
        since = int(filters.get("since") or 0)
        need = [c for c in (filters.get("cotistas") or []) if c in COTST_LABEL]
        for g in d["gps"]:
            v = _gp_view(g, fips, filters)
            if not v:
                continue
            sp = dict(v["setores"])
            if sectors and (v["sec_v"] <= 0 and not v.get("n_sec") or (focus and v["sec_share"] < 30)):
                continue                                  # exato (sem arredondar): 0,3% em agro ainda é histórico em agro
            if strats and not any(s in v["estrat"] for s in strats):
                continue
            if v["comprom"] < _mi(filters.get("min_total")) or (filters.get("max_total") and v["comprom"] > _mi(filters.get("max_total"))):
                continue
            if filters.get("min_funds") and v["n_fips"] < int(filters.get("min_funds") or 0):
                continue
            if since and (v["ultimo"] or 0) < since:
                continue
            if need and not all((v["cot"].get(c) or 0) > 0 for c in need):
                continue
            if filters.get("min_cot") and v["cotistas"] < int(filters.get("min_cot") or 0):
                continue
            if q and q not in _norm(v["nome"]):
                continue
            v["fit"] = sum(sp.get(s, 0) for s in sectors) if sectors else None
            rows.append(v)
        key = filters.get("sort") or ("sec_v" if sectors else "comprom")
    rows.sort(key=lambda r: (-(r.get(key) or 0), -(r.get("total") or r.get("comprom") or 0)))
    total_v = sum((r.get("total") if lens == "lps" else r.get("comprom")) or 0 for r in rows)
    limit = min(1000, int(filters.get("limit") or 300))
    return {"lens": lens, "n": len(rows), "total": round(total_v), "rows": rows[:limit],
            "ref_month": d.get("ref_month"), "months": d.get("months"),
            "custom": ", ".join(t.lower() for t in terms), "n_custom": n_custom}


def detail(lens: str, ident: str, filters: dict | None = None) -> dict:
    d = _load()
    fips = d["fips"]
    f = filters or {}
    terms = custom_terms(f.get("sector_txt"))
    crx = _custom_rx(terms)
    clabel = ", ".join(t.lower() for t in terms).capitalize()

    def _sl(x):                                       # setores do fundo + o setor escrito, se o nome bater
        out = [SECTOR_LABEL[s] for s in x.get("set") or []]
        return out + [clabel] if crx and crx.search(_norm(x.get("nome") or "")) else out
    if lens == "lps":
        lp = next((x for x in d["lps"] if x["id"] == ident), None)
        if not lp:
            raise KeyError(ident)
        own = bool(f.get("own"))
        items = []
        for p in lp["pos"]:
            if p["own"] and not own:
                continue
            fd = fips.get(p["fip"]) or {}
            items.append({"nome": fd.get("nome", p["fip"]), "cnpj": p["fip"], "gp": fd.get("gp", ""), "tipo": fd.get("tipo"),
                          "setores": _sl(fd),
                          "estrat": [STRAT_LABEL[s] for s in fd.get("est") or [] if s in STRAT_LABEL],
                          "v": p["v"], "atual": p["atual"], "novo": p["novo"], "primeiro": p["primeiro"],
                          "ano": fd.get("ano"), "own": p["own"]})
        items.sort(key=lambda x: (not x["atual"], -x["v"]))
        return {"lens": lens, "id": ident, "nome": lp["nome"], "items": items}
    g = next((x for x in d["gps"] if x["id"] == ident), None)
    if not g:
        raise KeyError(ident)
    lp_names = {x["id"]: x["nome"] for x in d["lps"]}
    items = []
    for c in g["fips"]:
        x = fips.get(c)
        if not x:
            continue
        top = sorted(((k, v) for k, v in (x.get("pct") or {}).items() if v), key=lambda kv: -kv[1])[:3]
        items.append({"nome": x["nome"], "cnpj": c, "tipo": x["tipo"], "ativo": x["ativo"], "ano": x["ano"],
                      "comprom": x["comprom"], "pl": x["pl"], "n_cot": x["n_cot"],
                      "setores": _sl(x),
                      "cotistas": [f"{COTST_LABEL[k]} {v:.0f}%" for k, v in top]})
    items.sort(key=lambda x: (not x["ativo"], -(x["comprom"] or x["pl"] or 0)))
    return {"lens": lens, "id": ident, "nome": g["nome"], "items": items,
            "lps": [lp_names.get(i, i) for i in g["lps"]][:30]}


def labels() -> dict:
    return {"sectors": [[k, v] for k, v in SECTOR_LABEL.items()],
            "strats": [[k, STRAT_LABEL[k]] for k in ("venture", "growth", "infra", "fiagro", "agrocred", "esg", "fof", "search")],
            "cotistas": [[k, v] for k, v in COTST_LABEL.items()],
            "perfis": [["family", "Family office / wealth"], ["gestora", "Gestora / fundo de fundos"],
                       ["banco", "Banco / private"], ["prev", "Fundo de pensão / previdência"], ["segur", "Seguradora"]]}


# ---------------------------------------------------------------------------- Excel
def export_xlsx(filters: dict, out_path: str) -> dict:
    from . import planilha as P
    res = search({**filters, "limit": 1000})
    d = _load()
    lens = res["lens"]
    wb = P.livro()
    ref = res.get("ref_month") or ""
    clabel = (res.get("custom") or "").capitalize()
    pl = lambda k: ", ".join(f"{sector_label(s, clabel)} {p}%" for s, p in k[:4])  # noqa: E731
    if lens == "lps":
        perf = dict(labels()["perfis"])
        cols = [("Investidor (gestora)", 42), ("CNPJ", 20), ("Perfil", 24), ("Em fundos de PE (R$ mi)", 16, "num1"),
                ("Fundos de PE", 12, "int"), ("Ticket médio (R$ mi)", 14, "num1"), ("Novos em 12 meses", 12, "int"), ("Setores", 46),
                ("Gestoras apoiadas", 50)]
        data = [[r["nome"], r["id"], perf.get(r["perfil"], r["perfil"]), round(r["total"] / 1e6, 1), r["n_fips"],
                 round(r["ticket"] / 1e6, 1), r["novos"], pl(r["setores"]), ", ".join(r["gps"])] for r in res["rows"]]
    else:
        cols = [("Gestora de PE", 42), ("CNPJ", 20), ("FIPs ativos", 10, "int"), ("Capital comprometido (R$ mi)", 18, "num1"),
                ("Último fundo (ano)", 12, "ano"), ("Cotistas", 10, "int"), ("Setores", 46), ("Perfil dos cotistas", 60)]
        data = [[r["nome"], r["id"], r["n_fips"], round(r["comprom"] / 1e6, 1), r["ultimo"], r["cotistas"], pl(r["setores"]),
                 ", ".join(f"{COTST_LABEL[k]} {v:.0f}%" for k, v in sorted(r["mix"].items(), key=lambda kv: -kv[1])[:4])]
                for r in res["rows"]]
    P.tabela(P.aba(wb, "Investidores" if lens == "lps" else "Gestoras de PE"), cols, data, fixas=1, quebra=(8, 9) if lens == "lps" else (7, 8))
    # aba com as aplicações / fundos de cada um
    if lens == "lps":
        cols2 = [("Investidor", 34), ("Fundo de PE", 34), ("Gestora do fundo", 34), ("Setor (indicado)", 24),
                 ("Posição atual (R$ mi)", 16, "num2"), ("Situação", 18)]
    else:
        cols2 = [("Gestora", 34), ("Fundo", 34), ("Ano", 8, "ano"), ("Capital comprometido (R$ mi)", 18, "num1"), ("Cotistas", 10, "int"),
                 ("Setor (indicado)", 24), ("Perfil dos cotistas", 40)]
    dados2 = []
    for r in res["rows"][:300]:
        det = detail(lens, r["id"], filters)
        for it in det["items"]:
            if lens == "lps":
                dados2.append([r["nome"], it["nome"], it["gp"], ", ".join(it["setores"]), round(it["v"] / 1e6, 2),
                               "Novo em 12 meses" if it["novo"] else ("Na carteira" if it["atual"] else "Saiu (histórico)")])
            else:
                dados2.append([r["nome"], it["nome"], it["ano"], round((it["comprom"] or 0) / 1e6, 1), it["n_cot"],
                               ", ".join(it["setores"]), ", ".join(it["cotistas"])])
    P.tabela(P.aba(wb, "Aplicações" if lens == "lps" else "Fundos"), cols2, dados2, fixas=1)
    notes = [
        "Fontes: dados abertos da CVM (dados.cvm.gov.br): cadastro de fundos e classes, informe quadrimestral de FIP e "
        "composição da carteira dos fundos (CDA, cotas de fundos).",
        f"Fotos das carteiras usadas: {', '.join(m[4:] + '/' + m[:4] for m in d.get('months') or [])}.",
        "Investidor = gestora dos fundos que aplicam em cotas de FIP/Fiagro. Aplicações em fundos da própria gestora "
        "ficam de fora, a menos que o filtro peça o contrário.",
        "Perfil 'Family office / wealth': a maior parte das aplicações em PE é feita por fundos exclusivos.",
        "Setor: indicado pelo nome/tipo do fundo de PE (ex.: Fiagro, Agro, Infraestrutura). Confirme antes de contatar.",
        "Só empresas: gestores pessoa física não aparecem.",
    ]
    P.pagina(P.aba(wb, "Fontes e método"), "Prospecção de investidores",
             "Investidores em fundos de PE" if lens == "lps" else "Gestoras de fundos de PE",
             f"Base pública da CVM · carteiras de {ref[4:]}/{ref[:4]} · setor indicado pelo nome do fundo",
             [("p", x) for x in notes], larguras=(120,))
    P.salvar(wb, out_path)
    return {"n": len(data)}
