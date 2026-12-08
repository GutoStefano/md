"""Confere a estimativa de faturamento nas empresas que publicam balanço (CVM ou Central de Balanços) e têm faixa de
funcionários no LinkedIn. Compara, fora da amostra:

  - sem_modelo:   o cálculo reserva (sem o modelo treinado: posição na RAIS + prova do LinkedIn);
  - modelo:       o modelo treinado (capital, idade, filiais, sócios, Simples, BNDES, registros do setor, LinkedIn…);
  - regra_antiga: a regra do setor como era (funcionários no meio geométrico da faixa × faturamento por funcionário,
                  SUBSTITUINDO o modelo);
  - regra_nova:   a regra do setor nova sozinha (Zipf dentro da faixa, ajuste de tamanho β, Bayes empírico);
  - combinada_w:  pooling logarítmico do modelo com a regra nova, peso w para a regra;
  - como_o_app_faz: o mesmo pooling com o peso que o app usa (PESO_REGRA['cnae'], menor na faixa 1-10).

A regra de cada empresa sai SÓ das outras empresas com balanço da mesma classe CNAE (5 dígitos), como a busca por
setor faz com as âncoras do CNAE; a empresa nunca entra na própria régua. O modelo treinado guarda, para quem tem a
verdade, a curva de um modelo que não viu a empresa (validação cruzada em 5 partes).

Métricas: verossimilhança média (log10 da densidade na verdade; maior é melhor), cobertura das faixas de 50% e 80%
(o certo é 50% e 80%), erro mediano do centro (em vezes) e quantas empresas da mesma classe e da mesma faixa do
LinkedIn saem com o MESMO centro (o defeito da regra antiga).

Uso: python scripts/validar_regra_setor.py [--base ...] [--receita ...] [--setores ...] [--json saida.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app import receita, regra_setor as rs  # noqa: E402

PESOS = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8)


def carregar(base: Path, rx: Path, st: Path) -> list[dict]:
    import duckdb
    q = lambda x: str(x).replace("'", "''")             # noqa: E731
    con = duckdb.connect()
    cr = {c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{q(rx)}')").fetchall()}
    cs = [c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{q(st)}')").fetchall()]
    cs = [c for c in cs if c != "cnpj_basico" and c not in cr]
    faixas = ", ".join(f"'{k}'" for k in receita.LI_FAIXAS)
    cb = "OR r.rx_cb_receita > 0" if "rx_cb_receita" in cr else ""
    df = con.execute(f"""
        SELECT b.*, r.* EXCLUDE (cnpj_basico), {", ".join("s." + c for c in cs)}
        FROM read_parquet('{q(rx)}') r
        JOIN read_parquet('{q(st)}') s ON s.cnpj_basico = r.cnpj_basico
        JOIN read_parquet('{q(base)}') b ON substr(b.cnpj, 1, 8) = r.cnpj_basico AND b.matriz = 1
        WHERE (r.rx_cvm_receita > 0 {cb}) AND s.li_size IN ({faixas})""").fetchdf()
    con.close()
    return df.astype(object).where(df.notnull(), None).to_dict("records")


def curva_normal(mu: float, sd: float) -> np.ndarray:
    d = np.exp(-0.5 * ((receita.GRID - mu) / sd) ** 2)
    return d / d.sum()


def regra_antiga(outros_rpe_gm: list[float], drv) -> np.ndarray:
    """Como era: quartis da régua (meio geométrico), centro = meio geométrico da faixa × típico; faixa de 80% em quadratura."""
    lg = sorted(math.log10(v) for v in outros_rpe_gm)
    q1, q2, q3 = np.percentile(lg, [25, 50, 75])
    lo, tip, hi = min(10 ** q1, 10 ** q2 / 1.2), 10 ** q2, max(10 ** q3, 10 ** q2 * 1.2)
    centro = rs._gm(*drv) * tip
    h = math.sqrt(rs._meia(*drv, uniforme=True) ** 2 + rs._meia(lo, hi) ** 2)      # log natural, 80%
    return curva_normal(math.log10(centro), max(h / math.log(10) / 1.2816, 0.02))


def metricas(curvas: list[np.ndarray], verdade: np.ndarray) -> dict:
    step = receita.GRID[1] - receita.GRID[0]
    P = np.array(curvas)
    q = receita._quantis(P)
    QS = receita.QS
    i10, i25, i50, i75, i90 = (QS.index(v) for v in (0.1, 0.25, 0.5, 0.75, 0.9))
    k = np.clip(np.round((verdade - receita.GRID[0]) / step).astype(int), 0, len(receita.GRID) - 1)
    dens = P[np.arange(len(P)), k] / step
    return {"n": int(len(P)),
            "verossimilhanca": round(float(np.mean(np.log10(np.maximum(dens, 1e-6)))), 3),
            "faixa50_acerta": round(float(np.mean((verdade >= q[:, i25]) & (verdade <= q[:, i75]))), 3),
            "faixa80_acerta": round(float(np.mean((verdade >= q[:, i10]) & (verdade <= q[:, i90]))), 3),
            "erro_mediano_vezes": round(float(10 ** np.median(np.abs(q[:, i50] - verdade))), 2),
            "largura50_mediana_vezes": round(float(10 ** np.median(q[:, i75] - q[:, i25])), 2),
            "centros": q[:, i50]}


def main() -> None:
    from app import config, screening
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="")
    ap.add_argument("--receita", default="")
    ap.add_argument("--setores", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    base = Path(a.base) if a.base else config.screening_base_path()
    rx = Path(a.receita) if a.receita else screening.receita_extra_path(base)
    st = Path(a.setores) if a.setores else screening.setores_extra_path(base)
    linhas = carregar(base, rx, st)
    print(f"{len(linhas)} empresas com balanço publicado e LinkedIn", flush=True)

    alvo = receita.ano_alvo()
    dados = []
    for r in linhas:
        rp = rs.receita_publicada(r, alvo)
        drv = rs.motorista(r, "funcionario")
        if not rp or not drv:
            continue
        sub = "".join(ch for ch in str(r.get("cnae_prin") or "") if ch.isdigit())
        if len(sub) < 5 or sub[:4] in ("6462", "6463", "6470"):        # holdings: faturamento não é da operação
            continue
        rpe_novo = rp[0] / 10 ** rs.x_centro(drv)
        rpe_gm = rp[0] / rs._gm(*drv)
        lo_, hi_ = rs.LIM["funcionario"]
        dados.append({"r": r, "y": math.log10(rp[0]), "drv": drv, "cls": sub[:5], "li": r.get("li_size"),
                      "rpe": rpe_novo if lo_ <= rpe_novo <= hi_ else None,
                      "rpe_gm": rpe_gm if lo_ <= rpe_gm <= hi_ else None, "x": rs.x_centro(drv)})
    por_cls = defaultdict(list)
    for i, d in enumerate(dados):
        if d["rpe"]:
            por_cls[d["cls"]].append(i)

    # só quem tem régua: 5 ou mais OUTRAS empresas com balanço na mesma classe
    sel = [i for i, d in enumerate(dados) if len([j for j in por_cls[d["cls"]] if j != i]) >= rs.MIN_CNAE]
    print(f"{len(sel)} com 5 ou mais outras empresas com balanço na mesma classe CNAE", flush=True)
    if not sel:
        return
    rows = [dict(dados[i]["r"]) for i in sel]
    sem = [dict(r, rx_mu=None, rx_sd=None, rx_g_n=None) for r in rows]
    est_m = receita.estimar_lote(rows, usar_cvm=False)
    est_s = receita.estimar_lote(sem, usar_cvm=False)
    verdade = np.array([dados[i]["y"] for i in sel])
    C = defaultdict(list)
    ok = []
    for k, i in enumerate(sel):
        d = dados[i]
        em, es = est_m[k], est_s[k]
        if not em.get("q") or not es.get("q") or em.get("fonte") == "exata":
            continue
        outros = [j for j in por_cls[d["cls"]] if j != i]
        rg = rs.calibrar(None, [], [(dados[j]["rpe"], dados[j]["x"]) for j in outros], "funcionario")
        p_mod = rs.curva_de_q(em["q"])
        p_sem = rs.curva_de_q(es["q"])
        if rg is None or p_mod is None or p_sem is None:
            continue
        p_reg = rs.curva_regra(rg, d["drv"], "funcionario")
        C["sem_modelo"].append(p_sem)
        C["modelo"].append(p_mod)
        C["regra_antiga"].append(regra_antiga([dados[j]["rpe_gm"] for j in outros if dados[j]["rpe_gm"]], d["drv"]))
        C["regra_nova"].append(p_reg)
        for w in PESOS:
            C[f"combinada_{w}"].append(rs.combinar(p_mod, p_reg, w))
        # como o app faz: peso da régua do CNAE, menor quando o LinkedIn diz 1-10
        w_app = rs.PESO_REGRA["cnae"] * (rs.FATOR_PESO_1_10 if d["drv"][1] <= 10 else 1.0)
        C["como_o_app_faz"].append(rs.combinar(p_mod, p_reg, w_app))
        ok.append(k)
    v = verdade[ok]
    grupo = [dados[sel[k]]["li"] for k in ok]
    cls_li = [(dados[sel[k]]["cls"], dados[sel[k]]["li"]) for k in ok]
    print(f"{len(ok)} avaliadas\n")
    out = {}
    for nome, curvas in C.items():
        m = metricas(curvas, v)
        cen = m.pop("centros")
        vistos = defaultdict(list)
        for g, c in zip(cls_li, cen):
            vistos[g].append(round(float(c), 2))
        rep = sum(len(x) - len(set(x)) for x in vistos.values())
        m["mesmo_centro_na_mesma_classe_e_faixa"] = round(rep / max(len(cen), 1), 3)
        por = {}
        for g in ("1-10", "11-50", "51-200", "201-500"):
            idx = [i for i, x in enumerate(grupo) if x == g]
            if len(idx) >= 20:
                mm = metricas([curvas[i] for i in idx], v[idx])
                mm.pop("centros")
                por[g] = {k: mm[k] for k in ("n", "verossimilhanca", "faixa50_acerta", "erro_mediano_vezes")}
        m["por_faixa"] = por
        out[nome] = m
        print(f"{nome:16s} veross {m['verossimilhanca']:+.3f} | 50%: {m['faixa50_acerta']:.0%} | 80%: {m['faixa80_acerta']:.0%} | "
              f"erro {m['erro_mediano_vezes']}x | largura50 {m['largura50_mediana_vezes']}x | mesmo centro {m['mesmo_centro_na_mesma_classe_e_faixa']:.0%}")
        for g, mm in por.items():
            print(f"    {g:8s} n={mm['n']:5d} veross {mm['verossimilhanca']:+.3f} 50%: {mm['faixa50_acerta']:.0%} erro {mm['erro_mediano_vezes']}x")
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
