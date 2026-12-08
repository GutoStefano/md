"""Faturamento estimado de cada empresa da Prospecção (grátis, sem IA, para todas as empresas).

A receita de uma Ltda não é pública. O app calcula uma CURVA DE PROBABILIDADE do faturamento (em escala log) e mostra
a faixa provável (metade das chances: do 25º ao 75º percentil), a de 80% no texto, o valor central e a chance de a
empresa estar na faixa da Tese (a parte mais útil: calibrada, "60%" acerta perto de 60% das vezes).

1. Ponto de partida (o que se espera de empresas assim):
   - modelo treinado (scripts/treinar_receita.py) nas empresas com faturamento conhecido (BNDES e CVM), pelo setor,
     capital, idade, filiais, sócios, contatos e endereço: rx_mu e rx_sd do arquivo de receita;
   - "empresas gêmeas": as empresas mais parecidas com faturamento conhecido (rx_g_*), misturadas ao modelo;
   - sem o modelo, a posição da empresa no setor (capital, filiais e idade) sobre a distribuição de empregados da RAIS
     × a receita por pessoa ocupada do IBGE.
2. Cada prova multiplica a curva pela própria margem de erro (nada é "certeza" além das demonstrações da CVM/ANS):
   regras da lei (MEI, Simples, porte), data de saída do Simples, porte do cliente no BNDES (corrigido pela inflação e
   pelo crescimento desde o contrato), registros do setor (Censo Escolar, CNES, ANTT, Anatel, SUS) e vendas ao governo.
3. Os parâmetros (margens de erro, crescimento) são calibrados por scripts/validar_receita.py --calibrar, para que
   "80% de chance" acerte 80% das vezes nas empresas cuja verdade conhecemos.
"""
from __future__ import annotations

import datetime as _dt
import math

import numpy as np

from . import rais

# porte do cliente no BNDES -> receita operacional bruta (R$) pela régua do ano do contrato.
# Fonte: BNDES, Histórico das classificações de porte. Até 2016, a "média-grande" (R$ 90 a 300 mi) contava como grande.
REGUAS_BNDES = [
    ((2003, 2009), {"MICRO": (0, 1.2e6), "PEQUENA": (1.2e6, 10.5e6), "MÉDIA": (10.5e6, 60e6), "GRANDE": (60e6, None)}),
    ((2010, 2016), {"MICRO": (0, 2.4e6), "PEQUENA": (2.4e6, 16e6), "MÉDIA": (16e6, 90e6), "GRANDE": (90e6, None)}),
    ((2017, 2017), {"MICRO": (0, 360e3), "PEQUENA": (360e3, 3.6e6), "MÉDIA": (3.6e6, 300e6), "GRANDE": (300e6, None)}),
    ((2018, 2100), {"MICRO": (0, 360e3), "PEQUENA": (360e3, 4.8e6), "MÉDIA": (4.8e6, 300e6), "GRANDE": (300e6, None)}),
]
EMPREGADOS = [(1, 4), (5, 9), (10, 19), (20, 49), (50, 99), (100, 249), (250, 499), (500, 999), (1000, None)]   # a última não tem teto
TETO_MEI, TETO_SIMPLES = 81e3, 4.8e6
FOLHA_NA_RECEITA = 0.40     # premissa quando o IBGE não publica a receita por pessoa ocupada do setor
# registros do setor (arquivo rfb_setores_AAAAMM.parquet): premissas declaradas na tela
MENSALIDADE = (500, 3000)   # R$ por mês por aluno, escolas privadas (faixa típica; não há dado oficial por escola)
SAUDE_QUADRO = (0.8, 2.0)   # profissionais de saúde do CNES × 0,8 a 2 = quadro total (administrativo não entra no CNES)
# cada registro só vale para empresas daquele setor (indústria com ambulatório próprio no CNES não é empresa de saúde)
CNAE_ESCOLA, CNAE_SAUDE, CNAE_CARGA = ("85",), ("86", "87"), ("4930",)
RECEITA_VEICULO = 600e3     # R$ por ano por veículo de carga: teto das transportadoras equiparadas a autônomo (até 3)
ENCARGOS = 13.33 * 1.7      # 13 salários + férias, e encargos de cerca de 70%
LI_FAIXAS = {"1-10": (1, 10), "11-50": (11, 50), "51-200": (51, 200), "201-500": (201, 500), "501-1000": (501, 1000),
             "1001-5000": (1001, 5000), "5001-10000": (5001, 10000), "10001+": (10001, 50000)}

# IPCA (IBGE), variação em dezembro de cada ano, em %. 2026: projeção.
IPCA = {2003: 9.30, 2004: 7.60, 2005: 5.69, 2006: 3.14, 2007: 4.46, 2008: 5.90, 2009: 4.31, 2010: 5.91, 2011: 6.50,
        2012: 5.84, 2013: 5.91, 2014: 6.41, 2015: 10.67, 2016: 6.29, 2017: 2.95, 2018: 3.75, 2019: 4.31, 2020: 4.52,
        2021: 10.06, 2022: 5.79, 2023: 4.62, 2024: 4.83, 2025: 4.26, 2026: 4.0}

# Margens de erro e crescimento. Calibrados em 22/11/2026 (modelo com ANVISA, SIF, ANEEL, capital e PGFN) por scripts/validar_receita.py --calibrar (máxima verossimilhança
# nas empresas com faturamento conhecido: BNDES de 2022 em diante, CVM e a passagem do porte de 2010-16 para 2022+).
# "fuga" = quanto a prova vale do lado de fora da faixa dela (0 = impossível; 1 = a prova não diz nada).
PARAM = {
    "sd_pct": 0.15,           # incerteza da posição da empresa no setor (modelo da RAIS)
    "sd_rpo": 0.20,           # receita por empregado da empresa x a média do setor (log10)
    "fuga_mei": 0.03, "fuga_simples": 0.2,   # a calibração pede 0,53 porque o BNDES mede o GRUPO; para a empresa, vale a lei
    "fuga_porte05": 0.25,     # fora do Simples e porte Demais, mas abaixo de R$ 4,8 mi
    "fuga_epp": 0.35, "fuga_me": 0.35,
    "fuga_bndes_baixo": 0.106,  # o porte do BNDES é do grupo: a empresa pode ser menor
    "fuga_bndes_alto": 0.02,
    "cresc_real": 0.04,       # crescimento real médio de quem sobreviveu, por ano (log10; 0,04 = 9,6%)
    "cresc_sd": 0.16,         # dispersão do crescimento (log10 por raiz de ano)
    "peso_saida_simples": 0.95,  # chance de a saída do Simples (com porte Demais) ter sido por faturamento
    "peso_saida_mei": 0.5,
    "fuga_registro": 0.04, "fuga_gov": 0.01,
    "peso_gemeas": 0.13,      # mistura das empresas gêmeas com o modelo treinado
    "mistura_larga": 0.028,   # parte do ponto de partida que fica larga (curva genérica do regime)
    "mistura_larga_rais": 0.15,  # idem, quando não há modelo treinado (ponto de partida pela RAIS, mais frágil)
    "fuga_linkedin": 0.05,    # faixa de funcionários do LinkedIn (declarada, às vezes desatualizada)
    "escala_sd": 1.33,        # multiplica o desvio do modelo treinado
}

GRID = np.round(np.arange(3.5, 10.5001, 0.05), 4)       # log10 do faturamento: de R$ 3,2 mil a R$ 32 bi
_G = GRID[None, :]
QS = (0.01, 0.025, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85,
      0.9, 0.95, 0.975, 0.99)
_I10, _I25, _I50, _I75, _I90 = QS.index(0.1), QS.index(0.25), QS.index(0.5), QS.index(0.75), QS.index(0.9)
INF = 99.0


def faixa_bndes(porte, ano) -> tuple[float, float | None] | None:
    p = str(porte or "").strip().upper().replace("MEDIA", "MÉDIA")
    try:
        a = int(ano)
    except (TypeError, ValueError):
        return None
    for (ini, fim), reg in REGUAS_BNDES:
        if ini <= a <= fim and p in reg:
            return reg[p]
    return None


def teto_simples(ano: int) -> float:
    return 2.4e6 if ano <= 2011 else (3.6e6 if ano <= 2017 else 4.8e6)


def teto_mei(ano: int) -> float:
    return 36e3 if ano <= 2011 else (60e3 if ano <= 2017 else 81e3)


def ano_alvo(hoje: _dt.date | None = None) -> int:
    """O faturamento estimado é o do último ano fechado."""
    return (hoje or _dt.date.today()).year - 1


def fator_tempo(ano_ref: int, ate: int) -> tuple[float, float]:
    """(crescimento esperado, desvio), em log10, da receita do ano_ref até o ano `ate`: IPCA + crescimento real."""
    if not ano_ref or ano_ref >= ate:
        return 0.0, 0.0
    d = ate - ano_ref
    inf = sum(math.log10(1 + IPCA.get(a, 4.0) / 100) for a in range(ano_ref + 1, ate + 1))
    return inf + PARAM["cresc_real"] * d, PARAM["cresc_sd"] * math.sqrt(d)


def brl(v: float | None) -> str:
    if v is None:
        return "—"
    if v >= 1e9:
        return "R$ " + f"{v / 1e9:.1f}".replace(".", ",") + " bi"
    if v >= 1e6:
        s = f"{v / 1e6:.1f}" if v < 1e7 else f"{v / 1e6:.0f}"
        return "R$ " + s.replace(".", ",").replace(",0", "") + " mi"
    return "R$ " + f"{round(v / 1e3):,}".replace(",", ".") + " mil"


def faixa_txt(lo: float | None, hi: float | None) -> str:
    if lo is None and hi is None:
        return ""
    if hi is None:
        return "acima de " + brl(lo)
    if not lo:
        return "até " + brl(hi)
    a, b = brl(lo), brl(hi)
    if a == b or abs(hi - lo) < 1:
        return a
    if a.endswith(" mi") and b.endswith(" mi"):
        return a[:-3] + " a " + b[3:]
    if a.endswith(" mil") and b.endswith(" mil"):
        return a[:-4] + " a " + b[3:]
    return f"{a} a {b}"


# ------------------------------------------------------------------ curva: funções básicas
def _phi(z):
    """Normal padrão acumulada (Abramowitz-Stegun 7.1.26; erro < 2e-7). Vetorizada, sem scipy."""
    z = np.asarray(z, dtype=float)
    x = np.abs(z) / math.sqrt(2)
    t = 1 / (1 + 0.3275911 * x)
    y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-x * x)
    return 0.5 * (1 + np.sign(z) * y)


def _uniforme_suave(a: float, b: float, s: float) -> np.ndarray:
    """Faixa [a, b] (log10) espalhada por uma normal de desvio s: densidade na grade."""
    if b <= a:
        b = a + 0.01
    return (_phi((GRID - a) / s) - _phi((GRID - b) / s)) / (b - a)


def _normal(mu, sd) -> np.ndarray:
    mu, sd = np.asarray(mu, float)[:, None], np.asarray(sd, float)[:, None]
    return np.exp(-0.5 * ((_G - mu) / sd) ** 2) / sd


def _faixa_like(a, b, f_lo, f_hi, s, w):
    """Verossimilhança de uma prova "o faturamento está em [a, b]" (log10; ±INF = sem limite), com chance f_lo de estar
    abaixo e f_hi de estar acima mesmo assim, borda suave s, e peso w (1 = prova inteira; menos = prova incerta)."""
    a, b, f_lo, f_hi, s, w = (np.asarray(x, float)[:, None] for x in (a, b, f_lo, f_hi, s, w))
    lo = np.where(a <= -INF + 1, 1.0, f_lo + (1 - f_lo) * _phi((_G - a) / s))
    hi = np.where(b >= INF - 1, 1.0, f_hi + (1 - f_hi) * _phi((b - _G) / s))
    return (1 - w) + w * lo * hi


def _quantis(post: np.ndarray) -> np.ndarray:
    """Percentis QS (log10) de cada linha da curva."""
    cdf = np.cumsum(post, axis=1)
    cdf /= cdf[:, -1:]
    out = np.empty((post.shape[0], len(QS)))
    step = GRID[1] - GRID[0]
    for j, q in enumerate(QS):
        k = (cdf < q).sum(axis=1)
        k = np.clip(k, 1, len(GRID) - 1)
        c0 = np.take_along_axis(cdf, (k - 1)[:, None], 1)[:, 0]
        c1 = np.take_along_axis(cdf, k[:, None], 1)[:, 0]
        frac = np.where(c1 > c0, (q - c0) / np.maximum(c1 - c0, 1e-12), 0.0)
        out[:, j] = GRID[k - 1] + np.clip(frac, 0, 1) * step
    return out


def chance(est: dict | None, lo: float, hi: float) -> float | None:
    """Chance (0 a 1) de o faturamento estar em [lo, hi] (R$; 0 = sem limite), pela curva da estimativa."""
    if not est or not (lo or hi):
        return None
    q = est.get("q")
    if not q:
        if est.get("min") is None and est.get("max") is None:
            return None
        q = q_de_faixa(est.get("min"), est.get("max"))
    q = np.asarray(q, float)
    if q[-1] - q[0] < 1e-6:                                    # valor exato (CVM, ANS)
        v = q[0]
        return float((not lo or v >= math.log10(lo)) and (not hi or v <= math.log10(hi)))
    xs, ps = np.concatenate([[q[0] - 0.6], q, [q[-1] + 0.6]]), np.concatenate([[0.0], QS, [1.0]])

    def cdf(v):
        return float(np.interp(math.log10(v), xs, ps)) if v else 0.0
    return max(0.0, min(1.0, (cdf(hi) if hi else 1.0) - (cdf(lo) if lo else 0.0)))


def q_de_faixa(lo: float | None, hi: float | None) -> list[float] | None:
    """Percentis de uma faixa simples (ex.: resultado da IA), supondo 80% dentro dela."""
    if not lo and not hi:
        return None
    a = math.log10(lo) if lo else math.log10(hi) - 1.0
    b = math.log10(hi) if hi else a + 1.0
    if b - a < 1e-6:
        return [a] * len(QS)
    mu, sd = (a + b) / 2, max((b - a) / 2 / 1.2816, 0.01)
    z = [math.sqrt(2) * _erfinv(2 * p - 1) for p in QS]
    return [mu + sd * x for x in z]


def _erfinv(y: float) -> float:
    a = 0.147
    ln = math.log(1 - y * y)
    t = 2 / (math.pi * a) + ln / 2
    return math.copysign(math.sqrt(math.sqrt(t * t - ln / a) - t), y)


# ------------------------------------------------------------------ ponto de partida sem o modelo treinado (RAIS)
_CACHE: dict = {}


def distribuicao(sub: str, uf: str, simples: int, escopo: str = "uf") -> tuple[list[int], str]:
    """Estabelecimentos de Ltda e S.A. por faixa de empregados (RAIS), no mesmo CNAE, UF e regime. Com poucos dados,
    sobe para o Brasil inteiro e depois para a classe CNAE. Devolve (9 faixas, descrição do recorte)."""
    k = (sub, uf, simples, escopo)
    if k in _CACHE:
        return _CACHE[k]
    idx = rais._base().get("_idx") or {}

    def soma(subs, ufs):
        fx = [0] * 9
        for s in subs:
            for u, rows in idx.get(s, ()):
                if ufs and u not in ufs:
                    continue
                for r in rows:
                    if r[0] == "S" and r[1] == simples:
                        for i in range(9):
                            fx[i] += r[2 + i]
        return fx

    tentativas = ([("subclasse e UF", [sub], {uf})] if escopo == "uf" else []) + [
        ("subclasse, Brasil", [sub], None), ("classe, Brasil", [s for s in idx if s[:5] == sub[:5]], None)]
    out = ([0] * 9, "")
    for nome, subs, ufs in tentativas:
        fx = soma(subs, ufs)
        if sum(fx) >= 20:
            out = (fx, nome)
            break
        if sum(fx) > sum(out[0]):
            out = (fx, nome)
    if len(_CACHE) > 40000:
        _CACHE.clear()
    _CACHE[k] = out
    return out


def receita_por_empregado(sub: str, simples: int = 0) -> tuple[float | None, str]:
    """IBGE (PAS, PIA, PAC) no nível mais detalhado; sem ele, pela folha do setor (premissa de 40% da receita)."""
    k = ("rpo", sub)
    if k in _CACHE:
        return _CACHE[k]
    from . import nichos
    rp = nichos._rpo(sub[:5])
    if rp:
        out = (float(rp["rpo"]), f"IBGE, {rp['nivel']} {rp['cnae']}")
    else:
        r = rais.por_subclasse([], ("S",), None).get(sub) or {}
        sal = (r.get("sal") or [0, 0])
        if sal[1]:
            out = (sal[0] / sal[1] * ENCARGOS / FOLHA_NA_RECEITA, "folha do setor na RAIS, supondo pessoal = 40% da receita")
        else:
            out = (None, "")
    _CACHE[k] = out
    return out


def prior_setor(sub: str, uf: str, regime: int, pct, peer_n, escopo: str = "uf") -> tuple[np.ndarray, str] | None:
    """Curva pelo setor: a posição da empresa (pct, de 0 a 1) vira chance de cada faixa de empregados da RAIS, e cada
    faixa vira faturamento pela receita por empregado. Devolve (densidade na grade, texto) ou None."""
    try:
        p = float(pct)
        n = int(peer_n or 0)
    except (TypeError, ValueError):
        return None
    if p != p or not sub or n <= 0:
        return None
    k = ("prior", sub, uf, regime, round(p, 2), escopo)
    if k in _CACHE:
        return _CACHE[k]
    fx, recorte = distribuicao(sub, uf, regime, escopo)
    tot = sum(fx)
    rpo, fonte = receita_por_empregado(sub, regime)
    if not tot or not rpo:
        _CACHE[k] = None
        return None
    r = min(1.0, tot / n)                    # parte das empresas do setor que tem empregado registrado na RAIS
    cortes = [0.0, 1 - r] + [(1 - r) + r * sum(fx[:i + 1]) / tot for i in range(9)]
    sd = PARAM["sd_pct"]
    norm = _phi((1 - p) / sd) - _phi((0 - p) / sd)
    dens = np.zeros(len(GRID))
    faixas = [(0.15, 1.0)] + [(e0, (e1 + 1) if e1 else 4000) for e0, e1 in EMPREGADOS]
    for i, (e0, e1) in enumerate(faixas):
        w = (_phi((cortes[i + 1] - p) / sd) - _phi((cortes[i] - p) / sd)) / max(norm, 1e-9)
        if w > 1e-4:
            dens += w * _uniforme_suave(math.log10(e0 * rpo), math.log10(e1 * rpo), PARAM["sd_rpo"])
    txt = (f"ponto de partida: posição entre as empresas da {recorte} pelo capital social, filiais e idade, sobre os empregados "
           f"do setor na RAIS × {brl(rpo)} por empregado ({fonte})")
    _CACHE[k] = (dens, txt)
    return _CACHE[k]


# ------------------------------------------------------------------ provas por empresa
def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _int(v) -> int:
    f = _num(v)
    return int(f) if f is not None else 0


def _fmt_int(n) -> str:
    return f"{int(n):,}".replace(",", ".")


def _lg(v: float) -> float:
    return math.log10(max(v, 1.0))


def registro_do_setor(r: dict, sub: str) -> dict | None:
    """Tamanho da operação no registro público do setor: {lo, hi, txt} (R$ por ano)."""
    mat = _int(r.get("ed_matriculas"))
    if mat > 0 and sub.startswith(CNAE_ESCOLA):
        n = _int(r.get("ed_escolas")) or 1
        return {"lo": mat * MENSALIDADE[0] * 12, "hi": mat * MENSALIDADE[1] * 12,
                "txt": (f"Censo Escolar {r.get('ed_ano') or ''}: {_fmt_int(mat)} matrículas em {n} escola{'s' if n > 1 else ''} privada"
                        f"{'s' if n > 1 else ''} × mensalidade típica de R$ 500 a R$ 3.000 (premissa)")}
    if sub.startswith(CNAE_SAUDE):
        try:
            from . import setores
            eq = setores.equipamentos(r, sub)       # clínica de imagem, diálise, odontologia: o aparelho define o faturamento
        except Exception:
            eq = None
        if eq:
            return eq
    prof, fte = _int(r.get("sd_prof")), _num(r.get("sd_fte")) or 0
    if (prof > 0 or fte > 0) and sub.startswith(CNAE_SAUDE):
        base_emp = fte if fte > 0 else prof * 0.6
        rpo, fonte = receita_por_empregado(sub)
        if not rpo:
            return None
        un, leitos = _int(r.get("sd_unidades")), _int(r.get("sd_leitos"))
        ref = str(r.get("sd_ref") or "")
        ref = f"{ref[4:6]}/{ref[:4]}" if len(ref) == 6 else ref
        return {"lo": base_emp * SAUDE_QUADRO[0] * rpo, "hi": base_emp * SAUDE_QUADRO[1] * rpo,
                "txt": (f"CNES {ref}: {_fmt_int(prof)} profissionais de saúde (cerca de {_fmt_int(round(fte))} em tempo integral) em "
                        f"{un} unidade{'s' if un != 1 else ''}{f', {_fmt_int(leitos)} leitos' if leitos else ''}; quadro total de 0,8 a 2 vezes isso "
                        f"× {brl(rpo)} por pessoa ({fonte})")}
    return None


def _provas(r: dict, sub: str, gov, usar_bndes: bool, alvo: int, treinado: bool) -> tuple[list[tuple], list[str]]:
    """Provas da empresa: [(a, b, fuga_baixo, fuga_alto, borda, peso)] em log10 (±INF = sem limite) + os textos."""
    P = PARAM
    pv: list[tuple] = []
    como: list[str] = []
    mei, simples = _int(r.get("mei")), _int(r.get("simples"))
    porte = str(r.get("porte") or "").strip()

    # regras da lei. Com o modelo treinado, o porte já entrou no ponto de partida (não conta duas vezes).
    if mei:
        pv.append((-INF, _lg(TETO_MEI * 1.2), 0, P["fuga_mei"], 0.04, 1))
        como.append("MEI: fatura até R$ 81 mil por ano")
    elif simples:
        pv.append((-INF, _lg(TETO_SIMPLES * 1.2), 0, P["fuga_simples"], 0.04, 1))
        como.append("no Simples: fatura até R$ 4,8 mi por ano (até 20% acima no ano em que estoura)")
    elif porte == "05":
        if not treinado:
            pv.append((_lg(TETO_SIMPLES), INF, P["fuga_porte05"], 0, 0.05, 1))
        como.append("fora do Simples e porte Demais: em geral fatura acima de R$ 4,8 mi")
    elif porte == "03" and not treinado:
        pv.append((-INF, _lg(TETO_SIMPLES), 0, P["fuga_epp"], 0.05, 1))
    elif porte == "01" and not treinado:
        pv.append((-INF, _lg(360e3), 0, P["fuga_me"], 0.1, 1))

    # data de saída do Simples: com porte Demais, a saída quase sempre foi por estourar o teto daquele ano
    exc = _int(r.get("rx_simp_exc"))
    if exc and not simples and not mei:
        a, m = exc // 100, exc % 100
        t0 = a - 1 if m == 1 else a               # saída em janeiro: estourou no ano anterior
        if 2007 <= t0 <= alvo:
            teto = teto_simples(t0)
            g, sd = fator_tempo(t0, alvo)
            s = math.sqrt(0.06 ** 2 + sd ** 2)
            w = P["peso_saida_simples"] if porte == "05" else P["peso_saida_simples"] * 0.3
            pv.append((_lg(teto) + g, _lg(teto * 2.5) + g, 0.05, 0.05, s, w))
            como.append(f"saiu do Simples em {m:02d}/{a}: faturou acima de {brl(teto)} (o teto da época) por volta de {t0}; "
                        f"corrigido pela inflação e pelo crescimento típico até {alvo}")
    exm = _int(r.get("rx_mei_exc"))
    if exm and not mei:
        a, m = exm // 100, exm % 100
        t0 = a - 1 if m == 1 else a
        if 2009 <= t0 <= alvo and alvo - t0 <= 8:
            teto = teto_mei(t0)
            g, sd = fator_tempo(t0, alvo)
            pv.append((_lg(teto) + g, _lg(teto * 4) + g, 0.1, 0.1, math.sqrt(0.1 ** 2 + sd ** 2), P["peso_saida_mei"]))
            como.append(f"deixou de ser MEI em {m:02d}/{a} (faturava perto de {brl(teto)} na época)")

    # LinkedIn (People Data Labs): faixa de funcionários declarada na página da empresa. Com o modelo treinado ela já
    # entrou no ponto de partida; sem ele, vira prova (funcionários × receita por pessoa do setor).
    li = str(r.get("li_size") or "").strip()
    if li in LI_FAIXAS:
        e0, e1 = LI_FAIXAS[li]
        via = {"domínio": "pelo domínio do site", "nome e cidade": "pelo nome e pela cidade", "nome": "pelo nome"}.get(
            str(r.get("li_via") or ""), "")
        txt = (f"LinkedIn: {'mais de 10 mil' if e0 > 10000 else f'{_fmt_int(e0)} a {_fmt_int(e1)}'} funcionários na página da empresa"
               f"{f' (casada {via})' if via else ''}; fonte People Data Labs, CC BY 4.0")
        rpo, _f = receita_por_empregado(sub)
        if not treinado and rpo:
            pv.append((_lg(e0 * rpo * 0.5), _lg(e1 * rpo * 2), P["fuga_linkedin"], P["fuga_linkedin"], 0.15, 1))
        como.append(txt)

    # registros do setor
    d = registro_do_setor(r, sub)
    if d:
        pv.append((_lg(d["lo"]), _lg(d["hi"]), P["fuga_registro"], P["fuga_registro"], 0.15, 1))
        como.append(d["txt"])
    if _int(r.get("tr_ativo")) and r.get("tr_equiparado") is not None and sub.startswith(CNAE_CARGA):
        if _int(r.get("tr_equiparado")):
            teto = 3 * RECEITA_VEICULO
            pv.append((-INF, _lg(teto), 0, P["fuga_registro"] * 5, 0.1, 1))
            como.append(f"ANTT: transportadora equiparada a autônomo (até 3 veículos): teto de cerca de {brl(teto)} "
                        f"(premissa de {brl(RECEITA_VEICULO)} por veículo por ano)")
        else:
            desde = _int(r.get("tr_desde"))
            como.append(f"ANTT: transportadora de carga com mais de 3 veículos{f', registrada desde {desde}' if desde else ''}")
    for prova, txt in provas_setor_extra(r, sub):
        if prova:                                    # sem prova: linha só informativa (o sinal já está no modelo)
            pv.append(prova)
        como.append(txt)

    # BNDES: porte pela receita do grupo no ano anterior ao contrato, trazido para hoje. Duas réguas, duas provas.
    if usar_bndes:
        vistos = set()
        for pre in ("rx_bndes", "rx_bndes16"):
            porte_b, ano = r.get(pre + "_porte"), _int(r.get(pre + "_ano"))
            fb = faixa_bndes(porte_b, ano)
            if not fb or (porte_b, ano) in vistos:
                continue
            vistos.add((porte_b, ano))
            blo, bhi = fb
            g, sd = fator_tempo(ano - 1, alvo)
            s = math.sqrt(0.05 ** 2 + sd ** 2)
            pv.append((_lg(blo) + g if blo else -INF, _lg(bhi) + g if bhi else INF,
                       P["fuga_bndes_baixo"] if blo else 0, P["fuga_bndes_alto"] if bhi else 0, s, 1))
            hoje_txt = (f"; em valores de {alvo}, cerca de {faixa_txt(blo * 10 ** g if blo else 0, bhi * 10 ** g if bhi else None)}"
                        if g > 0.02 else "")
            como.append(f"BNDES: porte {str(porte_b).lower()} em {ano}, receita do grupo de {faixa_txt(blo, bhi)} na época{hoje_txt}")

    # PNCP: o que vendeu ao governo em 12 meses é piso
    g = _num(gov)
    if g and g > 0:
        pv.append((_lg(g * 0.95), INF, P["fuga_gov"], 0, 0.03, 1))
        como.append(f"vendeu {brl(g)} ao governo nos últimos 12 meses (PNCP)")
    return pv, como


def provas_setor_extra(r: dict, sub: str) -> list[tuple[tuple, str]]:
    """Provas dos registros setoriais do pacote 3 (Anatel, CNES equipamentos e SUS). Ver setores.py."""
    try:
        from . import setores
    except Exception:
        return []
    return setores.provas(r, sub, PARAM)


def exato(r: dict, usar_cvm: bool = True) -> dict | None:
    """Receita publicada da própria empresa (CVM; ANS no pacote 3): vale sozinha."""
    cvm, cvm_ano = _num(r.get("rx_cvm_receita")), _int(r.get("rx_cvm_ano"))
    if usar_cvm and cvm and cvm > 0:
        return _resultado_exato(cvm, f"receita de {brl(cvm)} em {cvm_ano}, nas demonstrações entregues à CVM", cvm_ano)
    cb, cb_ano = _num(r.get("rx_cb_receita")), _int(r.get("rx_cb_ano"))
    if usar_cvm and cb and cb > 0:
        return _resultado_exato(cb, f"receita bruta de {brl(cb)} em {cb_ano}, na DRE publicada na Central de Balanços (SPED)", cb_ano)
    try:
        from . import setores
        e = setores.exato(r)
    except Exception:
        e = None
    if e:
        return _resultado_exato(e[0], e[1], e[2])
    return None


def _resultado_exato(v: float, txt: str, ano: int) -> dict:
    lv = math.log10(v)
    return {"min": v, "max": v, "p50": v, "q": [lv] * len(QS), "conf": "alta", "txt": brl(v) + (f" ({ano})" if ano else ""),
            "como": [txt], "fonte": "exata"}


# ------------------------------------------------------------------ juntando tudo
def _generico(regime: int, mei: int) -> tuple[float, float]:
    if mei:
        return 4.7, 0.3
    return (5.7, 0.5) if regime else (6.4, 0.9)


def estimar_lote(rows: list[dict], govs: list | None = None, usar_bndes: bool = True, usar_cvm: bool = True,
                 hoje: _dt.date | None = None, chunk: int = 6000) -> list[dict]:
    """Curva de faturamento de várias empresas de uma vez (vetorizado). Cada resultado:
    {min, max (faixa provável: metade das chances, do 25º ao 75º percentil), p50, q (percentis QS em log10), conf, txt,
    como: [...]}. min = None se não há estimativa. A chance de qualquer faixa sai de chance(resultado, lo, hi)."""
    alvo = ano_alvo(hoje)
    res: list = [None] * len(rows)
    calc = []
    for i, r in enumerate(rows):
        e = exato(r, usar_cvm)
        if e:
            res[i] = e
        else:
            calc.append(i)
    for c0 in range(0, len(calc), chunk):
        ii = calc[c0:c0 + chunk]
        _calcula([rows[i] for i in ii], [govs[i] if govs else None for i in ii], usar_bndes, alvo, ii, res)
    return res


def _calcula(rows, govs, usar_bndes, alvo, ii, res) -> None:
    m = len(rows)
    P = PARAM
    prior = np.empty((m, len(GRID)))
    largo = np.empty((m, len(GRID)))
    textos: list[list[str]] = []
    tem_base = np.zeros(m, bool)
    linhas, prov = [], []
    mu_t, sd_t, idx_t = [], [], []
    for j, r in enumerate(rows):
        sub = "".join(ch for ch in str(r.get("cnae_prin") or "") if ch.isdigit())
        mei, simples = _int(r.get("mei")), _int(r.get("simples"))
        regime = 1 if (simples or mei) else 0
        mu, sd = _num(r.get("rx_mu")), _num(r.get("rx_sd"))
        como: list[str] = []
        treinado = mu is not None and sd is not None and sd > 0
        l_mu, l_sd = _generico(regime, mei)
        largo[j] = np.exp(-0.5 * ((GRID - l_mu) / (l_sd * 1.4)) ** 2)
        if treinado:
            mu_t.append(mu)
            sd_t.append(sd)
            idx_t.append(j)
            como.append(f"ponto de partida: modelo treinado em empresas com faturamento conhecido (BNDES e CVM), pelo setor, "
                        f"capital, idade, filiais, sócios e contatos: central de {brl(10 ** mu)}")
            gn = _int(r.get("rx_g_n"))
            if gn:
                g10, g50, g90 = (_num(r.get(k)) for k in ("rx_g_p10", "rx_g_p50", "rx_g_p90"))
                if None not in (g10, g50, g90):
                    como.append(f"{_fmt_int(gn)} empresas gêmeas (mesma atividade, regime e faixa de capital, idade e unidades) "
                                f"com faturamento conhecido: metade fatura perto de {brl(10 ** g50)}; 80% entre "
                                f"{faixa_txt(10 ** g10, 10 ** g90)}")
            tem_base[j] = True
        else:
            pr = prior_setor(sub, str(r.get("uf") or ""), regime, r.get("rx_pct"), r.get("rx_peer_n"), str(r.get("rx_escopo") or "uf"))
            if pr:
                prior[j] = pr[0]
                como.append(pr[1])
                tem_base[j] = True
            else:
                prior[j] = np.exp(-0.5 * ((GRID - l_mu) / l_sd) ** 2)
        pv, ct = _provas(r, sub, govs[j], usar_bndes, alvo, treinado)
        como += ct
        for p in pv:
            linhas.append(j)
            prov.append(p)
        textos.append(como)
    if idx_t:
        jt = np.array(idx_t)
        dens = _normal(mu_t, np.asarray(sd_t) * P["escala_sd"])
        # empresas gêmeas: mistura com a curva delas (normal dividida pelos percentis 10, 50 e 90)
        wg = P["peso_gemeas"]
        if wg > 0:
            gm = np.array([[_num(rows[j].get(k)) if _int(rows[j].get("rx_g_n")) else np.nan for k in ("rx_g_p10", "rx_g_p50", "rx_g_p90")]
                           for j in idx_t], float)
            ok = ~np.isnan(gm).any(axis=1)
            if ok.any():
                g10, g50, g90 = gm[ok, 0:1], gm[ok, 1:2], gm[ok, 2:3]
                sl = np.maximum((g50 - g10) / 1.2816, 0.05)
                sr = np.maximum((g90 - g50) / 1.2816, 0.05)
                sdg = np.where(_G < g50, sl, sr)
                dg = np.exp(-0.5 * ((_G - g50) / sdg) ** 2) / ((sl + sr) / 2)
                dens[ok] = (1 - wg) * dens[ok] + wg * dg
        prior[jt] = dens
    # o ponto de partida nunca é certeza: uma parte da curva fica larga, para que provas fortes possam pesar mais
    e = np.full((m, 1), P["mistura_larga_rais"])
    if idx_t:
        e[np.array(idx_t)] = P["mistura_larga"]
    prior = (1 - e) * prior / np.maximum(prior.sum(1, keepdims=True), 1e-300) + e * largo / largo.sum(1, keepdims=True)
    logp = np.log(np.maximum(prior, 1e-300))
    if prov:
        pa = np.array(prov, float)
        like = _faixa_like(pa[:, 0], pa[:, 1], pa[:, 2], pa[:, 3], pa[:, 4], pa[:, 5])
        np.add.at(logp, np.array(linhas), np.log(np.maximum(like, 1e-300)))
    logp -= logp.max(axis=1, keepdims=True)
    post = np.exp(logp)
    qs = _quantis(post)
    tem_prova = np.zeros(m, bool)
    if linhas:
        tem_prova[np.array(linhas)] = True
    for j in range(m):
        q = qs[j]
        lo, md, hi = 10 ** q[_I25], 10 ** q[_I50], 10 ** q[_I75]
        l80, h80 = 10 ** q[_I10], 10 ** q[_I90]
        como = textos[j]
        if not tem_base[j] and not tem_prova[j]:
            res[ii[j]] = {"min": None, "max": None, "p50": None, "q": None, "conf": "", "txt": "", "como": como}
            continue
        larg = hi / lo
        conf = "alta" if larg <= 1.7 else ("média" if larg <= 3 else "baixa")
        txt = faixa_txt(lo, hi)
        como = [f"estimativa central {brl(md)}; 50% de chance de ficar na faixa {txt} e 80% de chance na faixa "
                f"{faixa_txt(l80, h80)}, mais larga, que já contém a primeira"] + como
        res[ii[j]] = {"min": lo, "max": hi, "p50": md, "q": [round(float(x), 4) for x in q], "conf": conf, "txt": txt,
                      "como": como}


def estimar(r: dict, gov: float | None = None, usar_bndes: bool = True, usar_cvm: bool = True,
            hoje: _dt.date | None = None) -> dict:
    """Uma empresa (ver estimar_lote)."""
    return estimar_lote([r], [gov], usar_bndes, usar_cvm, hoje)[0]


def sobrepoe(est: dict, rmin: float, rmax: float) -> bool | None:
    """A faixa estimada toca a faixa [rmin, rmax] (R$; 0 = sem limite)? None se não há estimativa."""
    lo, hi = est.get("min"), est.get("max")
    if lo is None and hi is None:
        return None
    lo = lo or 0.0
    if rmax and lo > rmax:
        return False
    if rmin and hi is not None and hi < rmin:
        return False
    return True


def peso_log(lo, hi) -> float | None:
    """Ponto médio geométrico da faixa (para ordenar)."""
    if not lo:
        return None if hi is None else hi / 3          # "até X": o meio fica mais perto de baixo
    if hi is None:
        return lo * 2
    return math.sqrt(max(lo, 1) * max(hi, 1))
