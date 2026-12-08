# -*- coding: utf-8 -*-
"""Base de apoio da aba Transações → R2 (tx/atual.json), lida pelo app antes de cada busca.

Três fontes públicas, sem chave:
- CVM · fatos relevantes de aquisição/venda/incorporação dos últimos anos (IPE). Listadas que compram ou vendem
  empresas são obrigadas a divulgar, e muitas vezes trazem preço, receita, EBITDA e o assessor da operação.
- CVM (DFP: DRE, DFC, BP e composição do capital) + B3 (cotação do último pregão, COTAHIST) · múltiplos das
  empresas listadas: valor de mercado, dívida líquida, EV, EV/EBITDA e EV/Receita. Bancos e seguradoras ficam fora.
- Damodaran (NYU) · EV/EBITDA e EV/Receita médios por setor: mercados emergentes, EUA, Europa e global.

Todo o cálculo é feito aqui, em Python; o app e a IA só escolhem quais linhas usar.

Uso:  python scripts/publicar_base_transacoes.py [--sem-enviar]
Requer o wrangler logado (o mesmo de publicar_base_rfb.py) e o pacote xlrd (planilhas .xls do Damodaran):
      python -m pip install --target %LOCALAPPDATA%\\BatisAnalyser\\_toolchain\\xlrdlib xlrd==2.0.1"""
from __future__ import annotations

import csv
import datetime as _dt
import gzip
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "sf-analyser-dados"
SRC = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser" / "tx_src"
WRANGLER = os.environ.get("WRANGLER") or str(Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "_toolchain" / "wr" / "node_modules" / ".bin" / "wrangler.cmd")
NODE_DIR = os.environ.get("NODE_DIR", r"C:\nodert\node-v22.14.0-win-x64")
ENV = {**os.environ, "PATH": NODE_DIR + os.pathsep + os.environ.get("PATH", "")}
UA = {"User-Agent": "Mozilla/5.0 (MergeDesk; +https://mergedesk.com.br)"}
XLRD = Path(os.environ.get("LOCALAPPDATA", "")) / "BatisAnalyser" / "_toolchain" / "xlrdlib"

CVM = "https://dados.cvm.gov.br/dados/CIA_ABERTA"
DAMODARAN = "https://pages.stern.nyu.edu/~adamodar/pc/datasets/"
ANOS_FATOS = 6
# setores em que EV/EBITDA não faz sentido (balanço de banco/seguradora)
FINANCEIRO = re.compile(r"bancos|seguradora|intermedia|securitiza|arrendamento|bolsas|cr[eé]dito imobili", re.I)


def log(*a):
    print(*a, flush=True)


def fetch(url: str, dest: Path, max_age_days: float = 6) -> Path | None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and time.time() - dest.stat().st_mtime < max_age_days * 86400:
        return dest
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
            data = r.read()
    except Exception as e:
        log("  falhou:", url, e)
        return dest if dest.exists() else None
    dest.write_bytes(data)
    return dest


def csv_zip(path: Path, member_like: str):
    z = zipfile.ZipFile(path)
    names = [n for n in z.namelist() if member_like in n]
    if not names:
        return []
    return csv.DictReader(io.TextIOWrapper(z.open(names[0]), encoding="latin-1"), delimiter=";")


def num(s) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- cadastro
def cadastro() -> dict:
    p = fetch(f"{CVM}/CAD/DADOS/cad_cia_aberta.csv", SRC / "cad_cia_aberta.csv")
    out = {}
    for r in csv.DictReader(open(p, encoding="latin-1"), delimiter=";"):
        if r.get("SIT") != "ATIVO":
            continue
        out[r["CNPJ_CIA"]] = {"nome": (r.get("DENOM_COMERC") or r.get("DENOM_SOCIAL") or "").strip(),
                              "razao": (r.get("DENOM_SOCIAL") or "").strip(),
                              "setor": (r.get("SETOR_ATIV") or "").strip(), "uf": r.get("UF") or ""}
    return out


# --------------------------------------------------------------------------- fatos relevantes
AQ = re.compile(r"aquisi|adquir|compra e venda|incorpora[çc][ãa]o d[ae] (?!a[çc][õo]es de emiss[ãa]o d[ae] pr[óo]pria)|"
                r"combina[çc][ãa]o de neg|fus[ãa]o|aliena[çc][ãa]o d|venda d[aeo]|desinvest|closing|fechamento da opera", re.I)
NAO = re.compile(r"recompra|pr[óo]pri[ao]s? (companhia|a[çc][õo]es)|emiss[ãa]o da pr[óo]pria|\bOPA\b|oferta p[úu]blica|"
                 r"\bILP\b|incentivo de longo|deb[êe]nture|aumento de capital|bonifica|desdobramento|grupamento|"
                 r"tesouraria|juros sobre|dividend|cr[ée]ditos? de carbono|energia el[ée]trica no ambiente|leil[ãa]o de energia", re.I)


def fatos(cad: dict) -> list[dict]:
    ano = _dt.date.today().year
    out, seen = [], set()
    for y in range(ano - ANOS_FATOS + 1, ano + 1):
        p = fetch(f"{CVM}/DOC/IPE/DADOS/ipe_cia_aberta_{y}.zip", SRC / f"ipe_{y}.zip", 3 if y == ano else 60)
        if not p:
            continue
        for r in csv_zip(p, "ipe_cia_aberta"):
            if r.get("Categoria") != "Fato Relevante":
                continue
            a = re.sub(r"\s+", " ", r.get("Assunto") or "").strip()
            if not a or not AQ.search(a) or NAO.search(a) or not r.get("Link_Download"):
                continue
            k = (r["CNPJ_Companhia"], a.lower()[:120])
            if k in seen:
                continue
            seen.add(k)
            c = cad.get(r["CNPJ_Companhia"], {})
            out.append({"d": (r.get("Data_Entrega") or r.get("Data_Referencia") or "")[:10],
                        "empresa": (c.get("nome") or r.get("Nome_Companhia") or "").strip()[:60],
                        "setor": c.get("setor", ""), "assunto": a[:220], "url": r["Link_Download"]})
    out.sort(key=lambda x: x["d"], reverse=True)
    log(f"fatos relevantes de M&A: {len(out)}")
    return out


# --------------------------------------------------------------------------- múltiplos das listadas
def _last_cotahist() -> tuple[str, dict]:
    """Preço de fechamento por ticker no último pregão disponível (mercado à vista)."""
    d = _dt.date.today()
    for _ in range(10):
        d -= _dt.timedelta(days=1)
        if d.weekday() >= 5:
            continue
        name = f"COTAHIST_D{d:%d%m%Y}.ZIP"
        p = fetch(f"https://bvmf.bmfbovespa.com.br/InstDados/SerHist/{name}", SRC / name, 30)
        if not p or p.stat().st_size < 10000:
            continue
        z = zipfile.ZipFile(p)
        px = {}
        for raw in z.open(z.namelist()[0]):
            ln = raw.decode("latin-1")
            if ln[:2] != "01" or ln[24:27] != "010":
                continue
            px[ln[12:24].strip()] = int(ln[108:121]) / 100
        if px:
            return d.isoformat(), px
    return "", {}


def _dfp_year(year: int) -> dict:
    """Valores do último exercício por CNPJ: receita, EBIT, D&A, dívida, caixa, ações (consolidado; individual se faltar)."""
    p = fetch(f"{CVM}/DOC/DFP/DADOS/dfp_cia_aberta_{year}.zip", SRC / f"dfp_{year}.zip", 20)
    if not p:
        return {}
    data: dict[str, dict] = {}

    def acc(tipo: str, keep):
        for kind in ("con", "ind"):
            for r in csv_zip(p, f"_{tipo}_{kind}_{year}"):
                if not r.get("ORDEM_EXERC", "").upper().startswith("\u00daLTIMO"):
                    continue
                cn = r["CNPJ_CIA"]
                d = data.setdefault(cn, {"_src": {}})
                if d["_src"].get(tipo) not in (None, kind):     # já tem consolidado: ignora o individual
                    continue
                d["_src"][tipo] = kind
                v = num(r.get("VL_CONTA"))
                if v is None:
                    continue
                if (r.get("ESCALA_MOEDA") or "").upper() == "MIL":
                    v *= 1000
                d["_ano"] = r.get("DT_FIM_EXERC", "")[:4]
                keep(d, r.get("CD_CONTA", ""), r.get("DS_CONTA", ""), v)

    def k_dre(d, cd, ds, v):
        if cd == "3.01": d["receita"] = v
        elif cd == "3.05": d["ebit"] = v

    def k_dfc(d, cd, ds, v):
        if cd.startswith("6.01.01.") and cd.count(".") == 3 and re.search(r"deprecia|amortiza|exaust", ds, re.I) \
                and not re.search(r"empr[ée]stimo|financiamento|custo de capta", ds, re.I):
            d["da"] = d.get("da", 0.0) + abs(v)

    def k_bpp(d, cd, ds, v):
        if cd in ("2.01.04", "2.02.01"): d["divida"] = d.get("divida", 0.0) + v
        elif cd == "2.03": d["pl"] = v

    def k_bpa(d, cd, ds, v):
        if cd in ("1.01.01", "1.01.02"): d["caixa"] = d.get("caixa", 0.0) + v

    acc("DRE", k_dre); acc("DFC_MI", k_dfc); acc("BPP", k_bpp); acc("BPA", k_bpa)
    for r in csv_zip(p, f"composicao_capital_{year}"):
        d = data.setdefault(r["CNPJ_CIA"], {"_src": {}})
        on = (num(r.get("QT_ACAO_ORDIN_CAP_INTEGR")) or 0) - (num(r.get("QT_ACAO_ORDIN_TESOURO")) or 0)
        pn = (num(r.get("QT_ACAO_PREF_CAP_INTEGR")) or 0) - (num(r.get("QT_ACAO_PREF_TESOURO")) or 0)
        d["on"], d["pn"] = max(on, 0), max(pn, 0)
    return data


def _tickers() -> dict:
    ano = _dt.date.today().year
    p = fetch(f"{CVM}/DOC/FCA/DADOS/fca_cia_aberta_{ano}.zip", SRC / f"fca_{ano}.zip", 20) \
        or fetch(f"{CVM}/DOC/FCA/DADOS/fca_cia_aberta_{ano - 1}.zip", SRC / f"fca_{ano - 1}.zip", 60)
    out: dict[str, dict] = {}
    for r in csv_zip(p, "valor_mobiliario"):
        t = (r.get("Codigo_Negociacao") or "").strip().upper()
        if not t or r.get("Mercado") != "Bolsa" or r.get("Data_Fim_Negociacao"):
            continue
        vm = (r.get("Valor_Mobiliario") or "").lower()
        kind = "on" if "ordin" in vm else "pn" if "prefer" in vm else None
        if kind:
            out.setdefault(r["CNPJ_Companhia"], {"on": [], "pn": []})[kind].append(t)
    return out


def listadas(cad: dict) -> tuple[str, list[dict]]:
    dia, px = _last_cotahist()
    log(f"cotações: {len(px)} tickers ({dia})")
    tk = _tickers()
    ano = _dt.date.today().year
    dfp = _dfp_year(ano - 1)
    for cn, d in _dfp_year(ano - 2).items():                 # quem ainda não entregou o último ano
        dfp.setdefault(cn, d)
    out = []
    for cn, c in cad.items():
        if FINANCEIRO.search(c["setor"]) or cn not in tk or cn not in dfp:
            continue
        d, t = dfp[cn], tk[cn]
        p_on = next((px[x] for x in t["on"] if x in px), None)
        p_pn = next((px[x] for x in t["pn"] if x in px), None)
        if p_on is None and p_pn is None:
            continue
        on, pn = d.get("on") or 0, d.get("pn") or 0
        mcap = on * (p_on if p_on is not None else p_pn) + pn * (p_pn if p_pn is not None else p_on)
        pl = d.get("pl") or 0
        # há empresas que informam a quantidade de ações em milhares: valor de mercado < 3% do patrimônio é sinal disso
        if pl > 0 and mcap / pl < 0.03:
            mcap *= 1000
        rec, ebit = d.get("receita"), d.get("ebit")
        if not mcap or rec is None or ebit is None:
            continue
        ebitda = ebit + (d.get("da") or 0)
        nd = (d.get("divida") or 0) - (d.get("caixa") or 0)
        ev = mcap + nd
        evx = ev / ebitda if ebitda > 0 else None
        evr = ev / rec if rec > 0 else None
        out.append({"cnpj": cn, "nome": c["nome"], "setor": c["setor"],
                    "tickers": [x for x in t["on"] + t["pn"] if x in px][:3], "ano": d.get("_ano", ""),
                    "receita": round(rec), "ebitda": round(ebitda), "divida_liq": round(nd), "mcap": round(mcap),
                    "ev": round(ev), "ev_ebitda": round(evx, 1) if evx is not None and 0 < evx < 80 else None,
                    "ev_receita": round(evr, 2) if evr is not None and 0 < evr < 40 else None})
    out.sort(key=lambda x: (x["setor"], x["nome"]))
    log(f"listadas com múltiplos: {len(out)}")
    return dia, out


# --------------------------------------------------------------------------- Damodaran
def damodaran() -> dict:
    sys.path.insert(0, str(XLRD))
    import xlrd

    def table(fname: str, col_name: str) -> tuple[str, dict]:
        p = fetch(DAMODARAN + fname, SRC / fname, 60)
        b = xlrd.open_workbook(str(p))
        s = b.sheet_by_name("Industry Averages")
        hdr_row = next(i for i in range(s.nrows) if str(s.cell_value(i, 0)).strip() == "Industry Name")
        hdr = [str(v).strip() for v in s.row_values(hdr_row)]
        ci = hdr.index(col_name)                              # 1ª ocorrência: no EV/EBITDA, "só EBITDA positivo"
        try:
            dt = xlrd.xldate_as_datetime(float(s.cell_value(0, 1)), b.datemode).date().isoformat()
        except Exception:
            dt = ""
        out = {}
        for i in range(hdr_row + 1, s.nrows):
            name = str(s.cell_value(i, 0)).strip()
            v = s.cell_value(i, ci)
            if not name or name.lower().startswith("total"):
                continue
            out[name] = {"n": int(s.cell_value(i, 1) or 0), "v": round(float(v), 2) if isinstance(v, float) else None}
        return dt, out

    dt, eb_em = table("vebitdaemerg.xls", "EV/EBITDA")
    _, eb_gl = table("vebitdaGlobal.xls", "EV/EBITDA")
    _, rv_em = table("psemerg.xls", "EV/Sales")
    _, rv_gl = table("psGlobal.xls", "EV/Sales")
    _, eb_us = table("vebitda.xls", "EV/EBITDA")
    _, rv_us = table("psdata.xls", "EV/Sales")
    _, eb_eu = table("vebitdaEurope.xls", "EV/EBITDA")
    _, rv_eu = table("psEurope.xls", "EV/Sales")
    v = lambda t, k: (t.get(k) or {}).get("v")
    ind = []
    for name in sorted(eb_em):
        ind.append({"name": name, "n_em": eb_em[name]["n"], "ev_ebitda_em": eb_em[name]["v"], "ev_receita_em": v(rv_em, name),
                    "ev_ebitda_gl": v(eb_gl, name), "ev_receita_gl": v(rv_gl, name),
                    "ev_ebitda_us": v(eb_us, name), "ev_receita_us": v(rv_us, name),
                    "ev_ebitda_eu": v(eb_eu, name), "ev_receita_eu": v(rv_eu, name)})
    log(f"Damodaran: {len(ind)} setores ({dt})")
    return {"data": dt, "setores": ind}


# --------------------------------------------------------------------------- publicação
def main() -> None:
    enviar = "--sem-enviar" not in sys.argv
    cad = cadastro()
    dia, lst = listadas(cad)
    base = {"ver": _dt.date.today().strftime("%Y%m%d"), "gerado": _dt.datetime.now().isoformat(timespec="seconds"),
            "cotacao": dia, "fatos": fatos(cad), "listadas": lst, "damodaran": damodaran()}
    out = SRC / "tx_atual.json.gz"
    raw = json.dumps(base, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out.write_bytes(gzip.compress(raw, 9))
    log(f"base: {len(raw) / 1024:.0f} KB ({out.stat().st_size / 1024:.0f} KB comprimida) em {out}")
    if enviar:
        subprocess.run([WRANGLER, "r2", "object", "put", f"{BUCKET}/tx/atual.json.gz", "--file", str(out),
                        "--content-type", "application/gzip", "--remote"],
                       check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       cwd=str(ROOT / "server" / "license-worker"), env=ENV)
        log("enviada para o R2: tx/atual.json.gz")


if __name__ == "__main__":
    main()
