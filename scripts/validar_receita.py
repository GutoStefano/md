"""Mede (e calibra) a curva de faturamento estimado (app/receita.py) contra o que se sabe de verdade sobre cada empresa.

A estimativa testada NÃO usa o BNDES nem a CVM da própria empresa (eles são a "verdade"); o modelo treinado usa, para
quem tem verdade, a previsão de validação cruzada (de um modelo que não viu a empresa).
- BNDES, contratos de 2022 em diante: porte pela receita do grupo (até R$ 4,8 mi, R$ 4,8 a 300 mi, acima de R$ 300 mi),
  trazido para o ano-alvo pela inflação;
- CVM: receita exata do último ano entregue (R$ 5 a 300 mi, sem holdings);
- tempo: quem tem porte de 2010 a 2016 e de 2022 em diante; a estimativa usa só o antigo (mede a correção pelo tempo).

Números: chance média dada à verdade (e a perda logarítmica), classe certa, largura da faixa de 80%, quantas vezes a
verdade cai na faixa de 80% (deveria ser cerca de 80%) e a tabela "quando o app diz X%, acontece Y%".

Uso: python scripts/validar_receita.py [--base …] [--receita …] [--setores …] [--amostra 30000] [--calibrar] [--saida arquivo]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app import receita, screening  # noqa: E402

CLASSES = [(0, 4.8e6), (4.8e6, 300e6), (300e6, 0)]
ROT = ["até 4,8 mi", "4,8 a 300 mi", "acima de 300 mi"]


def carregar(base, rx, st, extra_where=""):
    import duckdb
    con = duckdb.connect()
    b, r = str(base).replace("'", "''"), str(rx).replace("'", "''")
    sx = (", s.* EXCLUDE (cnpj_basico)", f"LEFT JOIN read_parquet('{str(st).replace(chr(39), chr(39) * 2)}') s ON s.cnpj_basico = x.cnpj_basico") \
        if st and Path(st).is_file() else ("", "")
    df = con.execute(f"""SELECT e.cnae_prin, e.uf, e.simples, e.mei, e.porte, x.*{sx[0]}
        FROM read_parquet('{b}') e JOIN read_parquet('{r}') x ON x.cnpj_basico = substr(e.cnpj, 1, 8) {sx[1]}
        WHERE e.matriz = 1 AND e.situacao = '02' AND e.nat_jur_cod IN ('2062','2240','2054','2046','2038')
          AND (x.rx_bndes_porte IS NOT NULL OR x.rx_bndes16_porte IS NOT NULL OR x.rx_cvm_receita IS NOT NULL
               {"OR x.rx_cb_receita IS NOT NULL" if _tem_cb(r) else ""}) {extra_where}
    """).fetchdf()
    con.close()
    rows = df.to_dict("records")
    for x in rows:
        for k, v in list(x.items()):
            if isinstance(v, float) and v != v:
                x[k] = None
    return rows


def _tem_cb(r: str) -> bool:
    import duckdb
    return "rx_cb_receita" in {c[0] for c in duckdb.sql(f"DESCRIBE SELECT * FROM read_parquet('{r}')").fetchall()}


def _sem_verdade(x: dict, manter16: bool = False) -> dict:
    y = dict(x)
    for k in ("rx_cvm_receita", "rx_cvm_ano", "rx_bndes_porte", "rx_bndes_ano", "rx_cb_receita", "rx_cb_ano"):
        y[k] = None
    if not manter16:
        y["rx_bndes16_porte"] = y["rx_bndes16_ano"] = None
    return y


def verdade_bndes(x, alvo):
    fb = receita.faixa_bndes(x["rx_bndes_porte"], x["rx_bndes_ano"])
    g, _sd = receita.fator_tempo(int(x["rx_bndes_ano"]) - 1, alvo)
    return (fb[0] * 10 ** g if fb[0] else 0), (fb[1] * 10 ** g if fb[1] else 0)


def classe_de(lo, hi):
    meio = math.sqrt(max(lo, 1) * hi) if hi else lo * 1.5
    return next(i for i, (a, b) in enumerate(CLASSES) if (not b or meio <= b) and meio > a - 1)


def medir_bndes(alvos, alvo, ests=None):
    ests = ests or receita.estimar_lote([_sem_verdade(x) for x in alvos], usar_bndes=False, usar_cvm=False)
    n = toca80 = acerto = 0
    perda, larg, conf, l50 = [], [], {}, []
    rel = [[0, 0.0, 0] for _ in range(10)]        # (n, soma das chances, acertos)
    sem = 0
    for x, est in zip(alvos, ests):
        if not est or est.get("min") is None:
            sem += 1
            continue
        t_lo, t_hi = verdade_bndes(x, alvo)
        p = receita.chance(est, t_lo, t_hi)
        if p is None:
            sem += 1
            continue
        n += 1
        perda.append(-math.log(max(p, 1e-4)))
        larg.append(10 ** (est["q"][receita._I90] - est["q"][receita._I10]) if est.get("q") else est["max"] / est["min"])
        if est.get("q"):
            l50.append(10 ** (est["q"][receita._I75] - est["q"][receita._I25]))
        e80 = {"min": 10 ** est["q"][receita._I10], "max": 10 ** est["q"][receita._I90]} if est.get("q") else est
        toca80 += 1 if receita.sobrepoe(e80, t_lo, t_hi) is not False else 0
        ct = classe_de(t_lo, t_hi)
        chances = [receita.chance(est, a or 1, b) or 0 for a, b in CLASSES]
        cp = max(range(3), key=lambda i: chances[i])
        acerto += cp == ct
        conf.setdefault(ROT[ct], {}).setdefault(ROT[cp], 0)
        conf[ROT[ct]][ROT[cp]] += 1
        for i, c in enumerate(chances):
            k = min(9, int(c * 10))
            rel[k][0] += 1
            rel[k][1] += c
            rel[k][2] += i == ct
    if not n:
        return {"testadas": 0}
    return {"testadas": n, "sem_estimativa": sem, "chance_media_dada_a_verdade_%": round(math.exp(-sum(perda) / n) * 100, 1),
            "perda": round(sum(perda) / n, 4), "classe_certa_%": round(acerto / n * 100, 1),
            "faixa_de_80%_toca_a_verdade_%": round(toca80 / n * 100, 1),
            "largura_mediana_da_faixa_de_80%": f"{sorted(larg)[len(larg) // 2]:.1f} vezes",
            "largura_mediana_da_faixa_de_50%": f"{sorted(l50)[len(l50) // 2]:.1f} vezes" if l50 else None,
            "quando_o_app_diz_X%_acontece_Y%": {f"{k * 10}-{k * 10 + 10}%": f"{(r[2] / r[0] * 100):.0f}% (média dita {r[1] / r[0] * 100:.0f}%, n={r[0]})"
                                                for k, r in enumerate(rel) if r[0] >= 30},
            "verdade_x_estimativa": conf}


def medir_cvm(alvos, ests=None):
    ests = ests or receita.estimar_lote([_sem_verdade(x) for x in alvos], usar_bndes=False, usar_cvm=False)
    n = d80 = d50 = 0
    perda, erros = [], []
    for x, est in zip(alvos, ests):
        if not est or est.get("min") is None:
            continue
        v = x["rx_cvm_receita"]
        n += 1
        d80 += (10 ** est["q"][receita._I10] <= v <= 10 ** est["q"][receita._I90]) if est.get("q") else est["min"] <= v <= est["max"]
        q = est.get("q")
        if q:
            d50 += 10 ** q[receita._I25] <= v <= 10 ** q[receita._I75]
        p = receita.chance(est, v / 1.122, v * 1.122) or 0          # ± 0,05 em log10
        perda.append(-math.log(max(p, 1e-4)))
        erros.append(abs(math.log(est["p50"] / v)))
    if not n:
        return {"testadas": 0}
    erros.sort()
    return {"testadas": n, "dentro_da_faixa_de_80%_%": round(d80 / n * 100, 1), "dentro_da_faixa_de_50%_%": round(d50 / n * 100, 1),
            "erro_mediano_do_centro_vezes": round(math.exp(erros[len(erros) // 2]), 2), "perda": round(sum(perda) / n, 4)}


def medir_tempo(alvos, alvo):
    ests = receita.estimar_lote([_sem_verdade(x, manter16=True) for x in alvos], usar_bndes=True, usar_cvm=False)
    perda, n = [], 0
    for x, est in zip(alvos, ests):
        if not est or est.get("min") is None:
            continue
        t_lo, t_hi = verdade_bndes(x, alvo)
        p = receita.chance(est, t_lo, t_hi)
        if p is None:
            continue
        n += 1
        perda.append(-math.log(max(p, 1e-4)))
    return {"testadas": n, "perda": round(sum(perda) / n, 4) if n else None,
            "chance_media_dada_a_verdade_%": round(math.exp(-sum(perda) / n) * 100, 1) if n else None}


CALIBRAR = ["escala_sd", "mistura_larga", "sd_pct", "sd_rpo", "fuga_porte05", "fuga_epp", "fuga_me", "fuga_simples", "peso_saida_simples", "peso_gemeas",
            "fuga_registro", "cresc_real", "cresc_sd", "fuga_bndes_baixo"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="")
    ap.add_argument("--receita", default="")
    ap.add_argument("--amostra", type=int, default=30000)
    ap.add_argument("--setores", default="", help="arquivo rfb_setores, para medir escolas e saúde à parte")
    ap.add_argument("--calibrar", action="store_true", help="procura os parâmetros que maximizam o acerto")
    ap.add_argument("--saida", default="")
    a = ap.parse_args()
    if a.base:
        base = Path(a.base)
    else:
        from app import config
        base = config.screening_base_path()
    rx = Path(a.receita) if a.receita else screening.receita_extra_path(base)
    st = Path(a.setores) if a.setores else screening.setores_extra_path(base)
    if not rx or not Path(rx).is_file():
        raise SystemExit("arquivo de receita não encontrado (rode scripts/rfb_receita_extra.py)")
    rows = carregar(base, rx, st)
    alvo = receita.ano_alvo()
    random.seed(7)
    fora = lambda x: not int(x.get("simples") or 0) and not int(x.get("mei") or 0)  # noqa: E731
    reg = lambda x: any((x.get(k) or 0) > 0 for k in ("ed_matriculas", "sd_prof", "isp_pf", "isp_pj", "ht_uhs", "es_pres", "es_ead"))  # noqa: E731
    b22 = [x for x in rows if (x.get("rx_bndes_ano") or 0) >= 2022 and x.get("rx_bndes_porte") and not x.get("rx_cvm_receita")]
    cvm = [x for x in rows if x.get("rx_cvm_receita") and 5e6 <= x["rx_cvm_receita"] <= 300e6
           and not str(x.get("cnae_prin") or "").startswith(("6462", "6463", "6470"))]
    tempo = [x for x in b22 if x.get("rx_bndes16_porte") and (x.get("rx_bndes16_ano") or 0) >= 2010]

    def amostra(lst, n):
        return random.sample(lst, n) if len(lst) > n else lst

    res = {"empresas_com_verdade": len(rows), "ano_alvo": alvo, "modelo_treinado": any(x.get("rx_mu") is not None for x in rows[:2000])}
    if a.calibrar:
        cb, cc, ct = amostra(b22, 12000), amostra(cvm, 2000), amostra(tempo, 4000)

        def objetivo():
            return (medir_bndes(cb, alvo)["perda"] * 0.6 + medir_cvm(cc)["perda"] * 0.25 + (medir_tempo(ct, alvo)["perda"] or 0) * 0.15)
        melhor = objetivo()
        print(f"  partida: {melhor:.4f}", flush=True)
        for rodada in range(2):
            for k in CALIBRAR:
                v0 = receita.PARAM[k]
                cands = [v0 * f for f in (0.5, 0.75, 1.33, 2.0)] if v0 else [0.005, 0.01, 0.02]
                if k.startswith(("fuga", "peso")):
                    cands = [min(0.95, c) for c in cands]
                for c in cands:
                    receita.PARAM[k] = c
                    receita._CACHE.clear()
                    o = objetivo()
                    if o < melhor - 1e-4:
                        melhor, v0 = o, c
                receita.PARAM[k] = v0
                receita._CACHE.clear()
                print(f"  rodada {rodada + 1} · {k} = {v0:.4g} · perda {melhor:.4f}", flush=True)
        res["parametros_calibrados"] = {k: round(receita.PARAM[k], 4) for k in CALIBRAR}

    res["bndes_2022_em_diante"] = medir_bndes(amostra(b22, a.amostra), alvo)
    res["bndes_2022_fora_do_simples"] = medir_bndes(amostra([x for x in b22 if fora(x)], a.amostra), alvo)
    res["bndes_2022_com_registro_do_setor"] = medir_bndes(amostra([x for x in b22 if reg(x)], a.amostra), alvo)
    res["cvm_5_a_300_mi"] = medir_cvm(cvm)
    cb = [dict(x, rx_cvm_receita=x["rx_cb_receita"]) for x in rows if x.get("rx_cb_receita") and 1e6 <= x["rx_cb_receita"] <= 300e6]
    if cb:
        res["central_de_balancos_1_a_300_mi"] = medir_cvm(amostra(cb, a.amostra))
    res["tempo_porte_de_2010_a_2016_para_2022"] = medir_tempo(amostra(tempo, a.amostra), alvo)
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    print(txt)
    if a.saida:
        Path(a.saida).write_text(txt, encoding="utf-8")


if __name__ == "__main__":
    main()
