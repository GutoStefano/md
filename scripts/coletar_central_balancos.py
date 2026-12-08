"""Coleta a receita das DREs públicas da Central de Balanços (SPED) para as empresas da nossa base.

A Central de Balanços é pública e gratuita ("acesso rápido, público e gratuito"; transparência para toda a sociedade).
A coleta foi autorizada pelo usuário em 22/11/2026 e segue estas regras:
- só empresas que existem na base da Receita do app (matriz ativa, Ltda ou S.A.);
- um pedido por vez, com pausa (padrão de 1 segundo); retoma de onde parou;
- para na hora se vier bloqueio (403/429), captcha ou muitos erros seguidos;
- só dados da empresa: CNPJ, ano, receita bruta e receita líquida da DRE. Nada de pessoas.

Cada empresa usa o próprio plano de contas na DRE. O leitor procura, nesta ordem: a linha de receita bruta, a de
receita líquida e, sem elas, a soma das receitas de vendas e serviços (sem financeiras, diversas, equivalência etc.).

Saída: %LOCALAPPDATA%/BatisAnalyser/dd_src/cb/cb_dre.jsonl (uma linha por empresa) e cb_receita.parquet (compilado).
Uso: python scripts/coletar_central_balancos.py [--pausa 1.0] [--max N] [--so-compilar]
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

API = "https://centraldebalancos.estaleiro.serpro.gov.br/centralbalancos/servicesapi/api"
UA = {"User-Agent": "MergeDesk/1.0 (+https://mergedesk.com.br)", "Accept": "application/json"}
PASTA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser" / "dd_src" / "cb"
TIPO_DRE = 20
NAT = ("2062", "2240", "2054", "2046", "2038")


class Parar(Exception):
    pass


def _get(url: str, tentativas: int = 3):
    for k in range(tentativas):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                corpo = r.read()
            txt = corpo.decode("utf-8", "replace")
            if "captcha" in txt[:2000].lower():
                raise Parar("a Central de Balanços pediu captcha")
            return json.loads(txt)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise Parar(f"bloqueio HTTP {e.code}")
            if e.code == 404:
                return None
            if k == tentativas - 1:
                raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if k == tentativas - 1:
                raise
        time.sleep(5 * (k + 1))
    return None


# ------------------------------------------------------------------ leitura da DRE (plano de contas de cada empresa)
_NUM = re.compile(r"^\(?-?[\d.]+,\d{2}\)?$")
_EXCLUI = re.compile(r"FINANCEIR|JUROS|RENDIMENT|DIVERSA|OUTRAS RECEITAS|OUTRAS RECEITA|VARIA[CÇ]|EQUIVAL|DIVIDEND|GANHO|ALUGU|"
                     r"RECUPERA|REVERS|DESCONTOS OBTIDOS|NAO OPERACION|NÃO OPERACION|SUBVEN|DOA[CÇ]", re.I)
_BRUTA = re.compile(r"RECEITA[S]? (OPERACIONA(L|IS) )?BRUTA|FATURAMENTO BRUTO|RECEITA BRUTA D[EA]", re.I)
_LIQUIDA = re.compile(r"RECEITA[S]? (OPERACIONA(L|IS) )?L[IÍ]QUIDA", re.I)
_VENDAS = re.compile(r"VENDA|SERVI[CÇ]|RECEITA[S]? D[EAO]S? |RECEITA[S]? COM |FATURAMENTO|MERCADORIA|PRODUTO|REVENDA|LOCA[CÇ]", re.I)


def _valor(s: str) -> float | None:
    s = s.strip()
    if not _NUM.match(s):
        return None
    neg = s.startswith("(") or s.startswith("-")
    v = float(s.strip("()-").replace(".", "").replace(",", "."))
    return -v if neg else v


def linhas_dre(html_xbrl: str) -> list[dict]:
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html_xbrl or "", re.S | re.I):
        cel = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        if len(cel) < 3:
            continue
        vals = [(_valor(c), i) for i, c in enumerate(cel)]
        nums = [(v, i) for v, i in vals if v is not None]
        if not nums:
            continue
        textos = [(c, i) for i, c in enumerate(cel[1:], 1) if c and _valor(c) is None]
        if not textos:
            continue
        rotulo, prof = textos[0]
        out.append({"rotulo": rotulo, "prof": prof, "v1": nums[0][0], "v2": nums[1][0] if len(nums) > 1 else None})
    return out


def receita(linhas: list[dict]) -> dict | None:
    """Receita bruta e líquida do período mais recente (v1) e do anterior (v2)."""
    if not linhas:
        return None
    bruta = next((l for l in linhas if _BRUTA.search(l["rotulo"]) and (l["v1"] or 0) > 0), None)
    liquida = next((l for l in linhas if _LIQUIDA.search(l["rotulo"]) and (l["v1"] or 0) > 0), None)
    como = "linha de receita bruta" if bruta else ""
    if not bruta:
        # sem linha de receita bruta: soma as receitas de vendas e serviços no nível logo abaixo do grupo de receitas
        topo = next((l for l in linhas if re.search(r"RECEITA", l["rotulo"], re.I)), None)
        if topo:
            filhos = [l for l in linhas[linhas.index(topo) + 1:] if l["prof"] > topo["prof"]]
            nivel = min((l["prof"] for l in filhos), default=None)
            soma1 = soma2 = 0.0
            achou = False
            for l in filhos:
                if l["prof"] != nivel:
                    continue
                if re.search(r"CUSTO|DESPESA", l["rotulo"], re.I):
                    break
                if (l["v1"] or 0) > 0 and _VENDAS.search(l["rotulo"]) and not _EXCLUI.search(l["rotulo"]):
                    soma1 += l["v1"] or 0
                    soma2 += l["v2"] or 0
                    achou = True
            if achou:
                bruta = {"v1": soma1, "v2": soma2 or None}
                como = "soma das receitas de vendas e serviços"
    if not bruta and not liquida:
        return None
    return {"bruta": bruta["v1"] if bruta else None, "bruta_ant": bruta.get("v2") if bruta else None,
            "liquida": liquida["v1"] if liquida else None, "como": como or "linha de receita líquida"}


# ------------------------------------------------------------------ coleta
def raizes_da_base() -> set[str]:
    import duckdb
    from app import config
    b = str(config.screening_base_path()).replace("'", "''")
    nat = ",".join(f"'{c}'" for c in NAT)
    return {r[0] for r in duckdb.sql(f"""SELECT DISTINCT substr(cnpj, 1, 8) FROM read_parquet('{b}')
        WHERE matriz = 1 AND situacao = '02' AND nat_jur_cod IN ({nat})""").fetchall()}


def participantes(pausa: float) -> list[dict]:
    arq = PASTA / "participantes.json"
    if arq.exists() and time.time() - arq.stat().st_mtime < 7 * 86400:
        return json.loads(arq.read_text(encoding="utf-8"))
    todos, page = [], 1
    while True:
        d = _get(f"{API}/Participante?page={page}&pageSize=500&orderBy=nome")
        itens = (d or {}).get("items") or []
        todos += [{"id": x["id"], "cnpj": re.sub(r"\D", "", x.get("cnpj") or "")} for x in itens]
        if not itens or len(todos) >= (d or {}).get("totalCount", 0):
            break
        page += 1
        time.sleep(pausa)
    arq.write_text(json.dumps(todos), encoding="utf-8")
    return todos


def coletar(pausa: float, maximo: int | None) -> None:
    PASTA.mkdir(parents=True, exist_ok=True)
    saida = PASTA / "cb_dre.jsonl"
    feitos = set()
    if saida.exists():
        for l in saida.read_text(encoding="utf-8").splitlines():
            try:
                feitos.add(json.loads(l)["cnpj"])
            except Exception:
                pass
    parts = participantes(pausa)
    base = raizes_da_base()
    alvo = [p for p in parts if len(p["cnpj"]) == 14 and p["cnpj"][:8] in base and p["cnpj"] not in feitos]
    print(f"participantes: {len(parts):,} · na nossa base: {len([p for p in parts if p['cnpj'][:8] in base]):,} · "
          f"faltam: {len(alvo):,}", flush=True)
    erros_seguidos = n = 0
    t0 = time.time()
    with open(saida, "a", encoding="utf-8") as out:
        for p in alvo[: maximo or None]:
            try:
                lst = _get(f"{API}/Demonstracao/{p['id']}/0/{TIPO_DRE}?page=1&pageSize=10")
                time.sleep(pausa)
                itens = sorted((lst or {}).get("items") or [], key=lambda x: (x.get("dataFim") or "", not x.get("consolidada")), reverse=True)
                itens = [x for x in itens if x.get("isPublicada") and (x.get("tipoArquivo") or "").upper() == "XBRL"]
                reg = {"cnpj": p["cnpj"], "n_dre": len(itens)}
                if itens:
                    dre = next((x for x in itens if not x.get("consolidada")), itens[0])
                    det = _get(f"{API}/Demonstracao/publicada/{dre['id']}")
                    time.sleep(pausa)
                    r = receita(linhas_dre((det or {}).get("htmlXbrl") or ""))
                    reg.update({"id": dre["id"], "ano": int((dre.get("dataFim") or "0000")[:4]), "consolidada": bool(dre.get("consolidada")),
                                "origem": dre.get("origem"), **(r or {})})
                out.write(json.dumps(reg, ensure_ascii=False) + "\n")
                out.flush()
                erros_seguidos = 0
                n += 1
                if n % 200 == 0:
                    print(f"  {n:,} empresas ({(time.time() - t0) / 60:.0f} min)", flush=True)
            except Parar as e:
                print(f"PARADO: {e}. Nada mais será pedido; o que já veio fica guardado.", flush=True)
                return
            except Exception as e:  # noqa: BLE001
                erros_seguidos += 1
                print(f"  erro em {p['cnpj']}: {e}", flush=True)
                if erros_seguidos >= 8:
                    print("PARADO: muitos erros seguidos.", flush=True)
                    return
                time.sleep(30)
    print(f"ok: {n:,} empresas nesta rodada", flush=True)


def compilar() -> Path | None:
    """cb_dre.jsonl → cb_receita.parquet (raiz, ano, receita bruta e líquida)."""
    import pandas as pd
    arq = PASTA / "cb_dre.jsonl"
    if not arq.exists():
        return None
    regs = [json.loads(l) for l in arq.read_text(encoding="utf-8").splitlines() if l.strip()]
    df = pd.DataFrame([r for r in regs if r.get("bruta") or r.get("liquida")])
    if df.empty:
        return None
    df["cnpj_basico"] = df["cnpj"].str[:8]
    df["cb_receita"] = df["bruta"].where(df["bruta"].notna() & (df["bruta"] > 0), df.get("liquida"))
    df = df[df["cb_receita"] > 0].sort_values(["cnpj_basico", "ano"]).drop_duplicates("cnpj_basico", keep="last")
    out = PASTA / "cb_receita.parquet"
    import duckdb
    sai = df[["cnpj_basico", "cb_receita", "ano", "consolidada", "como"]].rename(columns={"ano": "cb_ano", "consolidada": "cb_consolidada",
                                                                                         "como": "cb_como"})
    con = duckdb.connect()
    con.register("sai", sai)
    con.execute(f"COPY sai TO '{str(out).replace(chr(92), '/')}' (FORMAT PARQUET)")
    con.close()
    print(f"compilado: {len(df):,} empresas com receita → {out}", flush=True)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pausa", type=float, default=1.0)
    ap.add_argument("--max", type=int, default=0)
    ap.add_argument("--so-compilar", action="store_true")
    a = ap.parse_args()
    if not a.so_compilar:
        coletar(max(a.pausa, 0.5), a.max or None)
    compilar()


if __name__ == "__main__":
    main()
