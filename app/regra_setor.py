"""Faturamento e EBITDA das empresas achadas na busca por setor, pela REGRA DO SETOR.

Na mesma pesquisa da busca de peers (1 análise), a IA traz como o setor fatura: R$ por funcionário (ou por unidade) por
ano, com mínimo, típico e máximo, a margem EBITDA típica e as fontes (app/nicho_ia.py). Aqui, sem IA e de graça:

  1. CONFERE a regra com balanços de verdade (CVM e Central de Balanços) de empresas que também têm tamanho no LinkedIn,
     por Bayes empírico (encolhimento de James-Stein / Efron-Morris): o faturamento por funcionário do ramo é a média
     ponderada pela precisão de cada fonte. Cada balanço da própria lista vale 1, um do mesmo CNAE vale meio, e a
     pesquisa vale como um ponto de partida que erra cerca de 1,6 vez. Com poucos balanços, manda a pesquisa; com
     muitos, mandam os balanços.
  2. AJUSTA pelo tamanho: faturamento ∝ funcionários^β, com β estimado nos balanços de cada classe quando há
     variedade de tamanho (OCDE: as PMEs produzem cerca de 65% do que as grandes por pessoa ocupada, o que daria
     β ≈ 1,1). Nos balanços brasileiros, um β médio de 1,1 errou mais que nenhum ajuste; por isso o ponto de partida
     é β = 1 e só a própria classe, com dados, o afasta disso.
  3. APLICA em cada empresa: funcionários na faixa do LinkedIn (com a incerteza de o LinkedIn não ser o quadro real)
     × faturamento por funcionário = curva de faturamento. A forma dentro da faixa tem o expoente de Zipf (Axtell, 2001)
     como parâmetro; nos balanços reais, 0 (sem puxar para o piso) acertou mais.
  4. COMBINA essa curva com a do modelo do app (app/receita.py: capital, idade, filiais, sócios, Simples, BNDES,
     registros do setor…) por pooling logarítmico (Genest e Zidek, 1986), com peso fixo para a regra. Assim duas empresas
     na mesma faixa do LinkedIn não saem mais iguais, e a lei (teto do Simples e do MEI) continua valendo.
     Quem publica balanço mantém o número real; quem não tem LinkedIn fica com a estimativa do modelo. EBITDA = faixa ×
     margem.
"""
from __future__ import annotations

import math
import re

import numpy as np

from . import receita

LIM = {"funcionario": (20e3, 20e6), "unidade": (30e3, 5e9)}      # R$ por ano; fora disso a regra é descartada
NOME_MEDIDA = {"funcionario": "funcionário", "unidade": "unidade"}
MIN_LISTA, MIN_CNAE = 3, 5
_ANCORAS: dict = {}

# Parâmetros estatísticos (log10). Conferidos com scripts/validar_regra_setor.py nas empresas com balanço e LinkedIn.
ALFA_ZIPF = 0.0          # Zipf (Axtell, 2001: P(tamanho > s) ∝ s^-1,06) puxaria para o piso da faixa; nos balanços reais
                         # (05/12/2026) α = 0 acertou mais: o LinkedIn conta menos gente que o quadro real e isso compensa
BORDA_LI = 0.35          # o quadro real x a faixa do LinkedIn (declarada, às vezes velha, nem todo mundo tem perfil): ~2,2 vezes
BETA0, BETA_SD = 1.0, 0.15    # faturamento ∝ funcionários^β; 1,1 (OCDE) testado e pior nos balanços reais (05/12/2026)
SIGMA0, SIGMA_N0 = 0.60, 4.0  # dispersão do faturamento por funcionário entre empresas do mesmo ramo (0,60 = 4 vezes) e o
                              # peso dela (em empresas) quando há poucos balanços para medir a dispersão
TAU_PESQ = 0.20          # quanto o "típico" da pesquisa pode errar o do ramo (0,20 = 1,6 vez)
PESO_CNAE = 0.5          # balanço de empresa do mesmo CNAE (fora da lista) vale meia empresa da lista
# peso da regra no pooling com o modelo (o resto é do modelo). Medido em 05/12/2026 (scripts/validar_regra_setor.py, 392
# empresas com balanço, régua das outras do mesmo CNAE): o melhor ficou entre 0,3 e 0,5; com "1-10" no LinkedIn (muitas são
# holdings ou páginas pequenas de empresas grandes) a regra erra mais e o melhor foi ~0,25.
PESO_REGRA = {"lista": 0.55, "cnae": 0.45, "pesquisa": 0.3}
FATOR_PESO_1_10 = 0.55
LARGA = 0.02             # parte da curva da regra que fica larga (a faixa do LinkedIn pode estar errada)


def _f(v) -> float | None:
    try:
        x = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _gm(a: float, b: float) -> float:
    return math.sqrt(max(a, 1e-9) * max(b, 1e-9))


def validar(d) -> dict | None:
    """Regra que a IA devolveu, conferida (função pura). None quando não dá para usar."""
    if not isinstance(d, dict):
        return None
    m = str(d.get("medida") or "funcionario").lower()
    medida = "unidade" if "func" not in m and re.search(r"unid|loja|filia|ponto|estabelec|clinica", m) else "funcionario"
    lo, tip, hi = _f(d.get("min")), _f(d.get("tipico")), _f(d.get("max"))
    vals = [v for v in (lo, tip, hi) if v and v > 0]
    if not vals:
        return None
    tip = tip if tip and tip > 0 else (_gm(lo, hi) if lo and hi else vals[0])
    lo = lo if lo and lo > 0 else tip / 1.5
    hi = hi if hi and hi > 0 else tip * 1.5
    lo, tip, hi = sorted((lo, tip, hi))
    a, b = LIM[medida]
    if not (a <= tip <= b):
        return None
    lo, hi = max(lo, a), min(hi, b)

    def pct(v):
        x = _f(v)
        if x is None:
            return None
        x = x / 100 if abs(x) > 1 else x                     # aceita 15 ou 0,15
        return min(max(x, 0.0), 0.8)
    m0, m1 = pct(d.get("margem_ebitda_min")), pct(d.get("margem_ebitda_max"))
    if m0 is None and m1 is None:
        m0 = m1 = None
    else:
        m0 = m1 if m0 is None else m0
        m1 = m0 if m1 is None else m1
        m0, m1 = sorted((m0, m1))
    fontes = []
    for x in d.get("fontes") or []:
        if isinstance(x, str):
            x = {"url": x}
        if not isinstance(x, dict):
            continue
        u = str(x.get("url") or "").strip()
        if re.match(r"https?://[^\s/]+\.[^\s]+$", u) and len(u) < 400:
            fontes.append({"titulo": " ".join(str(x.get("titulo") or "").split())[:120], "url": u})
    return {"medida": medida, "min": lo, "tipico": tip, "max": hi, "margem_min": m0, "margem_max": m1,
            "fontes": fontes[:4], "obs": " ".join(str(d.get("obs") or "").split())[:300]}


def motorista(r: dict, medida: str) -> tuple[float, float] | None:
    """Quantos funcionários (faixa do LinkedIn) ou unidades (matriz + filiais) a empresa tem."""
    if medida == "unidade":
        try:
            n = int(float(r.get("n_filiais") or 0))
        except (TypeError, ValueError):
            return None
        return (n + 1.0, n + 1.0)
    li = str(r.get("li_size") or "").strip()
    return tuple(float(x) for x in receita.LI_FAIXAS[li]) if li in receita.LI_FAIXAS else None


def receita_publicada(r: dict, alvo: int | None = None) -> tuple[float, int, str] | None:
    """Receita de balanço publicado (CVM ou Central de Balanços), corrigida pelo IPCA até o último ano fechado.
    Balanço com mais de 6 anos não vale como régua."""
    alvo = alvo or receita.ano_alvo()
    for v, a, fonte in ((r.get("rx_cvm_receita"), r.get("rx_cvm_ano"), "CVM"), (r.get("rx_cb_receita"), r.get("rx_cb_ano"), "Central de Balanços")):
        v, a = _f(v), int(_f(a) or 0)
        if v and v > 0 and a and alvo - a <= 6:
            inf = sum(math.log10(1 + receita.IPCA.get(x, 4.0) / 100) for x in range(a + 1, alvo + 1))
            return v * 10 ** inf, a, fonte
    return None


def _pontos(drv: tuple[float, float], medida: str = "funcionario", n: int = 24) -> tuple[np.ndarray, np.ndarray]:
    """Tamanho da empresa (log10) dentro da faixa: pontos e pesos. Funcionários do LinkedIn: Pareto truncada de expoente
    ALFA_ZIPF (0 = igual em toda a faixa, em escala log); unidades (matriz + filiais): número exato."""
    a, b = drv
    if medida != "funcionario" or b <= a:
        return np.array([math.log10(max(a, 1.0))]), np.array([1.0])
    x = np.linspace(math.log10(max(a, 1.0)), math.log10(b), n)
    w = 10 ** (-ALFA_ZIPF * (x - x[0]))
    return x, w / w.sum()


def x_centro(drv: tuple[float, float], medida: str = "funcionario") -> float:
    """Tamanho típico (log10) dentro da faixa (com ALFA_ZIPF = 0, o meio geométrico)."""
    x, w = _pontos(drv, medida)
    return float((x * w).sum())


def por_unidade(r: dict, medida: str, alvo: int | None = None) -> float | None:
    """Faturamento real por funcionário (ou por unidade) de quem tem balanço e tamanho."""
    rp, drv = receita_publicada(r, alvo), motorista(r, medida)
    if not rp or not drv:
        return None
    v = rp[0] / 10 ** x_centro(drv, medida)
    a, b = LIM[medida]
    return v if a <= v <= b else None


def ancoras_cnae(parquet_path, core: list[str], medida: str) -> list[tuple[float, float]]:
    """(faturamento por funcionário ou unidade, tamanho em log10) das empresas com balanço e tamanho, nos CNAEs do ramo.
    A tabela das empresas com balanço é lida uma vez por base e fica na memória."""
    from pathlib import Path
    from . import screening
    core = [re.sub(r"\D", "", c) for c in core or [] if len(re.sub(r"\D", "", c)) >= 4]
    if not core or not parquet_path:
        return []
    p = Path(str(parquet_path))
    rx, st = screening.receita_extra_path(p), screening.setores_extra_path(p)
    if not rx or not p.is_file():
        return []
    chave = (str(p), p.stat().st_mtime, rx.stat().st_mtime)
    if _ANCORAS.get("chave") != chave:
        import duckdb
        q = lambda x: str(x).replace("'", "''")            # noqa: E731
        con = duckdb.connect()
        try:
            cols = {c[0] for c in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{q(rx)}')").fetchall()}
            cb = "r.rx_cb_receita, r.rx_cb_ano" if "rx_cb_receita" in cols else "NULL AS rx_cb_receita, NULL AS rx_cb_ano"
            cond = "r.rx_cvm_receita > 0" + (" OR r.rx_cb_receita > 0" if "rx_cb_receita" in cols else "")
            li = f"LEFT JOIN read_parquet('{q(st)}') s ON s.cnpj_basico = r.cnpj_basico" if st else ""
            li_col = "s.li_size" if st else "NULL AS li_size"
            df = con.execute(f"""
                WITH r AS (SELECT * FROM read_parquet('{q(rx)}') r WHERE {cond})
                SELECT r.cnpj_basico, r.rx_cvm_receita, r.rx_cvm_ano, {cb}, {li_col}, b.cnae_prin, b.n_filiais
                FROM r {li}
                JOIN (SELECT substr(cnpj, 1, 8) AS cnpj_basico, cnae_prin, n_filiais FROM read_parquet('{q(p)}')
                      WHERE matriz = 1) b ON b.cnpj_basico = r.cnpj_basico""").fetchdf()
        finally:
            con.close()
        _ANCORAS.clear()
        _ANCORAS.update(chave=chave, linhas=df.astype(object).where(df.notnull(), None).to_dict("records"))
    out = []
    for r in _ANCORAS.get("linhas") or []:
        if any(str(r.get("cnae_prin") or "").startswith(c) for c in core):
            v = por_unidade(r, medida)
            if v:
                out.append((v, x_centro(motorista(r, medida), medida)))
    return out


def faixa(centro: float, *meias: float) -> tuple[float, float]:
    """Faixa provável (80%) em torno do centro, juntando incertezas independentes (meias-larguras em log natural):
    os dois extremos não acontecem juntos, então as larguras somam em quadratura, não em linha."""
    h = math.sqrt(sum(x * x for x in meias))
    return centro / math.exp(h), centro * math.exp(h)


def _meia(a: float, b: float, uniforme: bool = False) -> float:
    """Meia-largura (log natural) de [a, b]; para uma faixa em que tudo é igualmente provável, 80% dela."""
    if not a or not b or b <= a:
        return 0.0
    return math.log(b / a) / 2 * (0.8 if uniforme else 1.0)


def _pares(vals) -> list[tuple[float, float | None]]:
    """Âncoras como (faturamento por unidade, tamanho log10 ou None); aceita também só o número."""
    out = []
    for v in vals or []:
        rpe, x = (v if isinstance(v, (tuple, list)) else (v, None))
        rpe = _f(rpe)
        if rpe and rpe > 0:
            out.append((rpe, _f(x)))
    return out


def _elasticidade(pts: list[tuple[float, float, float]]) -> float:
    """β de faturamento ∝ funcionários^β pelos balanços (y = log10 do faturamento por funcionário, x = log10 do tamanho,
    peso w), encolhido para β0 = 1 (regressão em log com priori; sem variedade de tamanho, fica o β0)."""
    if len(pts) < 5:
        return BETA0
    w = np.array([p[2] for p in pts])
    x = np.array([p[1] for p in pts])
    y = np.array([p[0] for p in pts])
    xm, ym = (w * x).sum() / w.sum(), (w * y).sum() / w.sum()
    sxx = (w * (x - xm) ** 2).sum()
    if sxx < 1e-6:
        return BETA0
    inc = (w * (x - xm) * (y - ym)).sum() / sxx                 # inclinação do faturamento POR funcionário
    res = y - ym - inc * (x - xm)
    s2 = max((w * res ** 2).sum() / max(w.sum() - 2, 1.0), 0.02)
    v = s2 / sxx                                                # variância da inclinação
    b = 1 + inc
    beta = (b / v + BETA0 / BETA_SD ** 2) / (1 / v + 1 / BETA_SD ** 2)
    return float(min(max(beta, 0.9), 1.35))


def calibrar(regra: dict | None, lista: list[dict], ancoras: list, medida: str | None = None) -> dict | None:
    """A regra conferida com balanços reais (Bayes empírico). Devolve {medida, mu, sd, beta, x_ref, min, tipico, max,
    margens, fontes, base, n, n_lista, n_cnae, nomes}: mu e sd em log10 do faturamento por unidade (empresa no tamanho x_ref;
    sd já soma a dispersão entre empresas e a incerteza do próprio ramo); min e max = metade das empresas."""
    medida = (regra or {}).get("medida") or medida or "funcionario"
    reais = []
    for r in lista:
        v, drv = por_unidade(r, medida), motorista(r, medida)
        if v and drv:
            reais.append((r, v, x_centro(drv, medida)))
    anc = _pares(ancoras)
    n_lista, n_cnae = len(reais), len(anc)
    if regra is None and n_lista < MIN_LISTA and n_cnae < MIN_CNAE:
        return None
    # pontos: (log10 do faturamento por unidade, tamanho log10, peso)
    pts = [(math.log10(v), x, 1.0) for _r, v, x in reais] + [(math.log10(v), x, PESO_CNAE) for v, x in anc]
    com_x = [p for p in pts if p[1] is not None]
    beta, x_ref = 1.0, None
    if medida == "funcionario" and com_x:
        beta = _elasticidade(com_x)
        wx = sum(p[2] for p in com_x)
        x_ref = sum(p[1] * p[2] for p in com_x) / wx
    # leva cada balanço para o tamanho de referência (tira o efeito tamanho antes de medir o nível e a dispersão)
    ys = [(y - (beta - 1) * (x - x_ref) if (x is not None and x_ref is not None) else y, w) for y, x, w in pts]
    n_ef = sum(w for _y, w in ys)
    if regra:
        s_pesq = max(math.log10(regra["max"] / regra["min"]) / (2 * 1.2816), 0.12) if regra["max"] > regra["min"] else SIGMA0
    else:
        s_pesq = SIGMA0
    if n_ef > 0:
        m_anc = sum(y * w for y, w in ys) / n_ef
        s2_anc = sum(w * (y - m_anc) ** 2 for y, w in ys) / n_ef if n_ef >= 2 else s_pesq ** 2
        s2 = (n_ef * s2_anc + SIGMA_N0 * s_pesq ** 2) / (n_ef + SIGMA_N0)    # dispersão encolhida
    else:
        m_anc, s2 = None, s_pesq ** 2
    prec, soma = 0.0, 0.0
    if regra:
        prec += 1 / TAU_PESQ ** 2
        soma += math.log10(regra["tipico"]) / TAU_PESQ ** 2
    if m_anc is not None:
        prec += n_ef / s2
        soma += n_ef * m_anc / s2
    mu = soma / prec
    sd = math.sqrt(s2 + 1 / prec)
    out = dict(regra or {"medida": medida, "margem_min": None, "margem_max": None, "fontes": [], "obs": ""})
    base = "lista" if n_lista >= MIN_LISTA else ("cnae" if n_cnae >= MIN_CNAE else "pesquisa")
    nomes = [str(r.get("nome_fantasia") or r.get("razao_social") or "").strip() for r, _v, _x in reais][:6] if base == "lista" else []
    z = 0.6745
    out.update(medida=medida, mu=mu, sd=sd, beta=beta, x_ref=x_ref, tipico=10 ** mu, min=10 ** (mu - z * sd),
               max=10 ** (mu + z * sd), base=base, n=n_lista if base == "lista" else n_cnae if base == "cnae" else n_lista + n_cnae,
               n_lista=n_lista, n_cnae=n_cnae, nomes=nomes)
    return out


def texto_regra(rg: dict) -> str:
    """Uma frase com a regra e de onde ela veio (vai no "como estimamos" e no topo da lista)."""
    un = NOME_MEDIDA.get(rg.get("medida"), "funcionário")
    txt = f"{receita.faixa_txt(rg['min'], rg['max'])} por {un} por ano (típico {receita.brl(rg['tipico'])}"
    if rg.get("x_ref") is not None and rg.get("medida") == "funcionario":
        txt += f" numa empresa de {receita._fmt_int(round(10 ** rg['x_ref']))} funcionários"
    txt += ")"
    if rg.get("base") == "lista":
        txt += f", conferido com o balanço de {rg['n']} empresas da lista"
        if rg.get("n_cnae"):
            txt += f" e de {rg['n_cnae']} do mesmo CNAE"
    elif rg.get("base") == "cnae":
        txt += f", pesquisa ajustada pelo balanço de {rg['n']} empresas do mesmo CNAE" if rg.get("fontes") or rg.get("obs") else \
            f", pelo balanço de {rg['n']} empresas do mesmo CNAE"
    else:
        txt += ", pela pesquisa do setor"
        if rg.get("n"):
            txt += f" com ajuste pelo balanço de {rg['n']} empresa(s)"
    return txt


def _mu_sd(rg: dict) -> tuple[float, float]:
    """Nível e dispersão (log10) da regra; regras antigas sem mu/sd saem do típico e da faixa."""
    if rg.get("mu") is not None and rg.get("sd"):
        return float(rg["mu"]), float(rg["sd"])
    lo, tip, hi = rg["min"], rg["tipico"], rg["max"]
    return math.log10(tip), max(math.log10(hi / lo) / (2 * 0.6745), 0.05) if hi > lo else SIGMA0


def curva_regra(rg: dict, drv: tuple[float, float], medida: str) -> np.ndarray:
    """Densidade (na grade log10 de receita.GRID) do faturamento pela regra: tamanho na faixa × faturamento por
    unidade (lognormal), com o ajuste de tamanho β."""
    G = receita.GRID
    x, w = _pontos(drv, medida)
    mu, sd = _mu_sd(rg)
    beta = float(rg.get("beta") or 1.0) if medida == "funcionario" else 1.0
    x_ref = rg.get("x_ref") if medida == "funcionario" else None
    centro = x + mu + ((beta - 1) * (x - x_ref) if x_ref is not None else 0.0)
    s = math.sqrt(sd ** 2 + (beta * BORDA_LI if medida == "funcionario" else 0.0) ** 2)
    dens = (w[:, None] * np.exp(-0.5 * ((G[None, :] - centro[:, None]) / s) ** 2)).sum(0)
    dens /= max(dens.sum(), 1e-300)
    c = float((w * centro).sum())
    larga = np.exp(-0.5 * ((G - c) / 1.0) ** 2)
    return (1 - LARGA) * dens + LARGA * larga / larga.sum()


def curva_de_q(q) -> np.ndarray | None:
    """Densidade na grade a partir dos percentis guardados (rx_q) da estimativa do modelo."""
    try:
        q = np.asarray([float(v) for v in q], float)
    except (TypeError, ValueError):
        return None
    if len(q) != len(receita.QS) or not np.isfinite(q).all() or q[-1] - q[0] < 1e-6:
        return None
    G = receita.GRID
    step = G[1] - G[0]
    xs = np.concatenate([[q[0] - 0.6], q, [q[-1] + 0.6]])
    ps = np.concatenate([[0.0], receita.QS, [1.0]])
    bordas = np.concatenate([G - step / 2, [G[-1] + step / 2]])
    d = np.maximum(np.diff(np.interp(bordas, xs, ps)), 1e-12)
    return d / d.sum()


def combinar(p_modelo: np.ndarray | None, p_regra: np.ndarray, peso: float) -> np.ndarray:
    """Pooling logarítmico (Genest e Zidek, 1986): p ∝ p_modelo^(1-peso) × p_regra^peso. Com pesos que somam 1, o que as
    duas curvas já sabem em comum (a faixa do LinkedIn entra no modelo também) não conta duas vezes."""
    if p_modelo is None:
        return p_regra
    lp = (1 - peso) * np.log(np.maximum(p_modelo, 1e-300)) + peso * np.log(np.maximum(p_regra, 1e-300))
    p = np.exp(lp - lp.max())
    return p / p.sum()


def _tirar_centro(como: str) -> str:
    """Tira do "como estimamos" do modelo a linha da estimativa central (a combinada entra no lugar)."""
    como = str(como or "")
    return re.sub(r"^estimativa central [^;]*; (?:metade das chances entre|50% de chance de ficar na faixa) [^;]*?(?:; |$)", "",
                  como).strip()


def aplicar(df, rg: dict, faixa_filtro: tuple[float, float] = (0, 0)) -> None:
    """Combina a regra com a estimativa do modelo em quem não publica balanço e tem tamanho; põe o EBITDA em todas."""
    if rg is None or not len(df):
        return
    medida = rg.get("medida") or "funcionario"
    m0, m1 = rg.get("margem_min"), rg.get("margem_max")
    peso = PESO_REGRA.get(rg.get("base"), PESO_REGRA["pesquisa"])
    regra_txt = "regra do setor: " + texto_regra(rg)
    novos = {k: list(df[k]) if k in df.columns else [None] * len(df)
             for k in ("rx_min", "rx_max", "rx_p50", "rx_q", "rx_conf", "rx_txt", "rx_como", "rx_chance")}
    eb_min, eb_max, eb_txt = [], [], []
    QS = receita.QS
    i10, i25, i50, i75, i90 = (QS.index(v) for v in (0.1, 0.25, 0.5, 0.75, 0.9))
    for i, r in enumerate(df.to_dict("records")):
        exato = receita.exato(r) is not None or bool(r.get("rx_ia"))
        drv = None if exato else motorista(r, medida)
        if drv:
            p_reg = curva_regra(rg, drv, medida)
            peso_i = peso * (FATOR_PESO_1_10 if medida == "funcionario" and drv[1] <= 10 else 1.0)
            q0 = novos["rx_q"][i]
            p_mod = curva_de_q(q0) if q0 is not None and not (isinstance(q0, float) and q0 != q0) else None
            post = combinar(p_mod, p_reg, peso_i)
            q = receita._quantis(post[None, :])[0]
            lo, md, hi = 10 ** q[i25], 10 ** q[i50], 10 ** q[i75]
            un = NOME_MEDIDA[medida] + ("s" if drv[1] > 1 else "")
            qtd = (f"{receita._fmt_int(drv[0])} a {receita._fmt_int(drv[1])}" if drv[0] != drv[1]
                   else receita._fmt_int(drv[0]))
            de_onde = "no LinkedIn (People Data Labs, CC BY 4.0)" if medida == "funcionario" else "na Receita (matriz e filiais)"
            larg = hi / lo
            novos["rx_min"][i], novos["rx_max"][i], novos["rx_p50"][i] = lo, hi, md
            novos["rx_q"][i] = [round(float(v), 4) for v in q]
            novos["rx_conf"][i] = "alta" if larg <= 1.7 else ("média" if larg <= 3 else "baixa")
            novos["rx_txt"][i] = receita.faixa_txt(lo, hi)
            topo = (f"estimativa central {receita.brl(md)}; 50% de chance de ficar na faixa {receita.faixa_txt(lo, hi)} e 80% de "
                    f"chance na faixa {receita.faixa_txt(10 ** q[i10], 10 ** q[i90])}, mais larga, que já contém a primeira")
            ajuste = ""
            if medida == "funcionario" and rg.get("x_ref") is not None and abs((rg.get("beta") or 1) - 1) > 0.005:
                ajuste = (f"; o faturamento por funcionário foi ajustado ao tamanho (faturamento ∝ funcionários^"
                          f"{rg['beta']:.2f}: empresa menor fatura menos por pessoa)")
            linha_regra = (f"combinada ({round(peso_i * 100)}% do peso) com {qtd} {un} {de_onde} (o quadro real pode ser "
                           f"cerca de 2 vezes maior ou menor) × {regra_txt}{ajuste}" if medida == "funcionario"
                           else f"combinada ({round(peso_i * 100)}% do peso) com {qtd} {un} {de_onde} × {regra_txt}")
            resto = _tirar_centro(novos["rx_como"][i]) if p_mod is not None else ""
            novos["rx_como"][i] = "; ".join(x for x in (topo, resto, linha_regra) if x)
            a, b = faixa_filtro
            ch = receita.chance({"q": novos["rx_q"][i]}, a, b) if (a or b) else None
            novos["rx_chance"][i] = None if ch is None else round(ch * 100)
        lo, hi = _f(novos["rx_min"][i]), _f(novos["rx_max"][i])
        if m0 is not None and lo and hi and m1 > 0:
            c = (_f(novos["rx_p50"][i]) or _gm(lo, hi)) * _gm(max(m0, 0.01), m1)
            e0, e1 = faixa(c, _meia(lo, hi), _meia(max(m0, 0.01), m1))
            eb_min.append(e0)
            eb_max.append(e1)
            eb_txt.append(receita.faixa_txt(e0, e1) if e1 > 0 else "R$ 0")
        else:
            eb_min.append(None)
            eb_max.append(None)
            eb_txt.append("")
    for k, v in novos.items():
        df[k] = v
    df["eb_min"], df["eb_max"], df["eb_txt"] = eb_min, eb_max, eb_txt


def resumo(rg: dict | None) -> dict | None:
    """O que a tela mostra no topo da lista: a regra, de onde veio, a margem e as fontes."""
    if not rg:
        return None
    m0, m1 = rg.get("margem_min"), rg.get("margem_max")
    marg = "" if m0 is None else (f"{round(m0 * 100)}%" if abs(m1 - m0) < 1e-9 else f"{round(m0 * 100)}% a {round(m1 * 100)}%")
    return {"texto": texto_regra(rg), "margem": marg, "base": rg.get("base"), "n": rg.get("n", 0), "nomes": rg.get("nomes") or [],
            "fontes": rg.get("fontes") or [], "obs": rg.get("obs") or "", "medida": rg.get("medida")}
