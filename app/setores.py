"""Provas de tamanho tiradas de registros públicos de cada setor (arquivo rfb_setores_AAAAMM.parquet).

Cada prova é ((a, b, fuga_baixo, fuga_alto, borda, peso), texto), com a e b em log10 do faturamento anual (±99 = sem
limite), no formato de app/receita.py. Cada uma só vale para empresas do próprio setor (pelo CNAE principal): um
hospital com escola, ou uma indústria com ambulatório, não vira escola nem clínica.

Premissas (declaradas na tela, porque nenhum registro publica o preço):
- provedor de internet: mensalidade de R$ 70 a 130 (pessoa física) e de R$ 120 a 400 (pessoa jurídica);
- hotel e pousada: R$ 35 a 180 mil por quarto por ano (diária de R$ 200 a 600, ocupação de 45% a 70%, mais alimentação);
- faculdade: mensalidade de R$ 700 a 1.800 no presencial e de R$ 150 a 400 a distância;
- equipamentos de saúde (faturamento por aparelho por ano): tomógrafo R$ 1,5 a 6 mi, ressonância R$ 2 a 7 mi,
  PET/CT R$ 3 a 10 mi, mamógrafo R$ 0,4 a 1,5 mi, máquina de hemodiálise R$ 150 a 450 mil, cadeira odontológica
  R$ 120 a 450 mil, acelerador linear R$ 4 a 12 mi;
- dívida no mercado (debêntures, notas comerciais): quem emite costuma faturar pelo menos 10% do que emitiu;
- geração de energia: R$ 200 mil a R$ 1,7 mi por MW por ano (fator de capacidade de 15% a 55%, R$ 150 a 350 por MWh).

Linhas só informativas (o sinal já entra no modelo treinado, não conta de novo): produtos ativos na ANVISA, inspeção
federal (SIF) e exportação, usinas de autoprodução e aumento de capital.
"""
from __future__ import annotations

import math

INF = 99.0
ISP_PF, ISP_PJ = (70, 130), (120, 400)
HOTEL_UH = (35e3, 180e3)
FACULDADE = {"pres": (700, 1800), "ead": (150, 400)}
EQUIP = {"tc": ("tomógrafo", "tomógrafos", 1.5e6, 6e6), "rm": ("ressonância", "ressonâncias", 2e6, 7e6),
         "pet": ("PET/CT", "PET/CT", 3e6, 10e6), "mamo": ("mamógrafo", "mamógrafos", 0.4e6, 1.5e6),
         "hemo": ("máquina de hemodiálise", "máquinas de hemodiálise", 150e3, 450e3),
         "odonto": ("cadeira odontológica", "cadeiras odontológicas", 120e3, 450e3),
         "acel": ("acelerador linear", "aceleradores lineares", 4e6, 12e6)}
# subclasses em que o equipamento define o faturamento (diálise, imagem, radioterapia, odontologia)
CNAE_EQUIP = ("8640203", "8640204", "8640205", "8640206", "8640207", "8640211", "8630504", "8630503")
CNAE_ISP, CNAE_HOTEL, CNAE_FACULDADE = ("61",), ("5510", "5590"), ("8531", "8532", "8533")
CNAE_FINANCEIRO = ("64", "65", "66")
CNAE_ENERGIA = ("3511",)
RECEITA_MW = (200e3, 1.7e6)


def _n(v) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if f != f else f


def _fi(n) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def _brl(v: float) -> str:
    from .receita import brl
    return brl(v)


def _faixa(lo: float, hi: float, P: dict, fuga: float | None = None) -> tuple:
    f = P.get("fuga_registro", 0.01) * (fuga or 1)
    return (math.log10(max(lo, 1)), math.log10(max(hi, lo * 1.01, 1)), f, f, 0.15, 1)


def equipamentos(r: dict, sub: str) -> dict | None:
    """Faixa pelo parque de equipamentos do CNES, para clínicas cujo faturamento vem do aparelho. {lo, hi, txt}."""
    if not sub.startswith(CNAE_EQUIP):
        return None
    lo = hi = 0.0
    partes = []
    for k, (um, varios, a, b) in EQUIP.items():
        q = int(_n(r.get("sd_eq_" + k)))
        if q > 0:
            lo += q * a
            hi += q * b
            partes.append(f"{_fi(q)} {um if q == 1 else varios}")
    if not partes:
        return None
    ref = str(r.get("sd_ref") or "")
    ref = f"{ref[4:6]}/{ref[:4]}" if len(ref) == 6 else ref
    return {"lo": lo, "hi": hi, "txt": f"CNES {ref}: {', '.join(partes)} × faturamento típico por aparelho (premissa)"}


def provas(r: dict, sub: str, P: dict) -> list[tuple[tuple, str]]:
    out = []
    pf, pj = _n(r.get("isp_pf")), _n(r.get("isp_pj"))
    if (pf or pj) and sub.startswith(CNAE_ISP):
        lo = (pf * ISP_PF[0] + pj * ISP_PJ[0]) * 12
        hi = (pf * ISP_PF[1] + pj * ISP_PJ[1]) * 12
        ref = str(r.get("isp_ref") or "")
        ref = f"{ref[5:7]}/{ref[:4]}" if len(ref) == 7 else ref
        out.append((_faixa(lo, hi, P), f"Anatel {ref}: {_fi(pf + pj)} acessos de banda larga ({_fi(pf)} de pessoa física) × "
                                        f"mensalidade típica de R$ 70 a 130 (R$ 120 a 400 para empresas) (premissa)"))
    uhs = _n(r.get("ht_uhs"))
    if uhs and sub.startswith(CNAE_HOTEL):
        n = int(_n(r.get("ht_n"))) or 1
        out.append((_faixa(uhs * HOTEL_UH[0], uhs * HOTEL_UH[1], P, 2),
                    ("Cadastur" + (f" ({r.get('ht_ref')})" if r.get("ht_ref") else "") + ": ") +
                    f"{_fi(uhs)} quartos em {n} meio{'s' if n > 1 else ''} de hospedagem × R$ 35 a 180 mil por quarto por ano "
                    f"(diária e ocupação típicas; premissa)"))
    pres, ead = _n(r.get("es_pres")), _n(r.get("es_ead"))
    if (pres or ead) and sub.startswith(CNAE_FACULDADE):
        lo = (pres * FACULDADE["pres"][0] + ead * FACULDADE["ead"][0]) * 12
        hi = (pres * FACULDADE["pres"][1] + ead * FACULDADE["ead"][1]) * 12
        out.append((_faixa(lo, hi, P, 2), f"Censo da Educação Superior {r.get('es_ano') or ''}: {_fi(pres)} matrículas presenciais e "
                                              f"{_fi(ead)} a distância × mensalidade típica (R$ 700 a 1.800 e R$ 150 a 400; premissa)"))
    mw = _n(r.get("ee_mw"))
    if mw > 0:
        n = int(_n(r.get("ee_usinas"))) or 1
        reg = str(r.get("ee_regime") or "")
        desc = f"ANEEL: {_fmt_mw(mw)} em operação em {n} usina{'s' if n > 1 else ''}{f' ({reg})' if reg else ''}"
        if sub.startswith(CNAE_ENERGIA) and reg != "autoprodução":
            out.append((_faixa(mw * RECEITA_MW[0], mw * RECEITA_MW[1], P, 2),
                        desc + " × R$ 200 mil a R$ 1,7 mi por MW por ano (fator de capacidade e preço típicos; premissa)"))
        else:
            out.append((None, desc))
    av = {k: int(_n(r.get("av_" + k))) for k in ("cosm", "med", "saude", "san", "alim")}
    if sum(av.values()):
        nomes = {"cosm": "cosméticos", "med": "medicamentos", "saude": "produtos para saúde", "san": "saneantes", "alim": "alimentos"}
        out.append((None, "ANVISA: produtos ativos (" + ", ".join(f"{_fi(v)} {nomes[k]}" for k, v in av.items() if v) + ")"))
    sn = int(_n(r.get("sif_n")))
    if sn:
        pa = int(_n(r.get("sif_paises")))
        area = str(r.get("sif_area") or "").lower()
        out.append((None, f"inspeção federal (SIF): {sn} estabelecimento{'s' if sn > 1 else ''}{f' de {area}' if area else ''}"
                          + (f", habilitada a exportar para {pa} país{'es' if pa > 1 else ''}" if pa else "")))
    c, c24 = _n(r.get("capital_social")), _n(r.get("rx_cap_24m"))
    if c and c24 and c > c24 * 1.01:
        out.append((None, f"aumentou o capital social de {_brl(c24)} para {_brl(c)} nos últimos 24 meses"))
    of = _n(r.get("of_valor"))
    if of > 0 and not sub.startswith(CNAE_FINANCEIRO):
        ano = int(_n(r.get("of_ano"))) or ""
        out.append(((math.log10(of * 0.1), INF, 0.2, 0, 0.15, 0.7),
                    f"emitiu {_brl(of)} em debêntures ou notas comerciais registradas na CVM nos últimos 5 anos (a última em {ano})"))
    return out


def _fmt_mw(mw: float) -> str:
    return (f"{mw:,.1f}" if mw < 100 else f"{mw:,.0f}").replace(",", "X").replace(".", ",").replace("X", ".") + " MW"


def exato(r: dict):
    """(receita em R$, texto, ano) quando a empresa entrega o balanço a um regulador; senão None."""
    v = _n(r.get("ans_receita"))
    if v > 0:
        ano = int(_n(r.get("ans_ano"))) or 0
        return v, f"receita de {_brl(v)} em {ano} com planos de saúde, no balanço entregue à ANS", ano
    return None
