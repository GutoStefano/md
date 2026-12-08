"""Explorador de nichos: ranking de setores (CNAE) pelo encaixe em search fund, para decidir ONDE procurar
antes de buscar QUEM (a Prospecção de empresas).

Junta bases públicas que o app já tem, sem IA e sem inventar número:
- RAIS (Ministério do Trabalho, assets/rais_base.json.gz, via app/rais.py), só Ltda e S.A.:
  estabelecimentos de 20 a 249 empregados (as empresas-alvo), empregos, empregos em estabelecimentos com 250+
  (pulverização), variação de empregos contra o ano anterior e salário médio de dezembro;
- Receita Federal (o mesmo parquet da Prospecção): matrizes ativas Ltda/S.A. fora do Simples, quantas têm sócio
  com 60 anos ou mais (sucessão) e quanto das unidades está nas 10 maiores redes (concentração). Na primeira vez
  o cálculo leva alguns segundos e fica guardado em <dados>/nichos até a base mudar;
- IBGE (assets/ibge_receita_po.json): receita por pessoa ocupada, para traduzir 20 a 249 empregados em faturamento.

A nota (0 a 100) é relativa: compara os setores entre si no recorte escolhido. Para cada critério ligado, o setor
recebe a posição dele entre todos (0 = o pior, 1 = o melhor); a nota é a média dessas posições. Setores com menos
de MIN_ALVOS empresas-alvo ficam sem nota (amostra pequena demais para comparar).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import threading
from pathlib import Path

from . import config, rais

MIN_ALVOS = 10                      # abaixo disso o setor aparece, mas sem nota
MIN_EMP_ANT = 300                   # variação de empregos só com pelo menos 300 empregos no ano anterior
# Concentração: cada sinal tem o seu limite (a partir dele o setor é "concentrado"); vale o pior dos dois.
LIM_EMP_250 = 40.0                  # % dos empregos em estabelecimentos com 250+ (RAIS)
LIM_REDES = 15.0                    # % das unidades nas 10 maiores redes (Receita)
MIN_RF = 10                         # % com sócio 60+ só com pelo menos 10 matrizes na Receita
TOP_REDES = 10
CRITERIOS = ("alvos", "pulv", "cresc", "suc")
FAIXA_ALVO = (3, 4, 5)              # 20 a 49, 50 a 99, 100 a 249 (índices das 9 faixas da RAIS)

SECOES = {
    "A": "Agro", "B": "Extração mineral", "C": "Indústria", "D": "Energia e gás", "E": "Água, esgoto e resíduos",
    "F": "Construção", "G": "Comércio", "H": "Transporte e logística", "I": "Alojamento e alimentação",
    "J": "Tecnologia e comunicação", "K": "Financeiro e seguros", "L": "Imobiliário",
    "M": "Serviços profissionais e técnicos", "N": "Serviços administrativos", "O": "Administração pública",
    "P": "Educação", "Q": "Saúde", "R": "Cultura, esporte e lazer", "S": "Outros serviços",
    "T": "Serviços domésticos", "U": "Organismos internacionais",
}
_DIV_SECAO = [("A", 1, 3), ("B", 5, 9), ("C", 10, 33), ("D", 35, 35), ("E", 36, 39), ("F", 41, 43), ("G", 45, 47),
              ("H", 49, 53), ("I", 55, 56), ("J", 58, 63), ("K", 64, 66), ("L", 68, 68), ("M", 69, 75), ("N", 77, 82),
              ("O", 84, 84), ("P", 85, 85), ("Q", 86, 88), ("R", 90, 93), ("S", 94, 96), ("T", 97, 97), ("U", 99, 99)]


def secao(cnae: str) -> str:
    try:
        d = int(str(cnae)[:2])
    except ValueError:
        return ""
    return next((s for s, a, b in _DIV_SECAO if a <= d <= b), "")


def _frase(s: str) -> str:
    s = " ".join(str(s or "").split()).lower()
    return s[:1].upper() + s[1:]


_NOMES: dict = {}


def _nomes_classe() -> dict:
    if "cls" not in _NOMES:
        from .ibge import _load
        _NOMES["cls"] = {c["id"]: _frase(c["d"]) for c in (_load("cnae_classes.json").get("classes") or [])}
    return _NOMES["cls"]


def _rpo(classe: str) -> dict | None:
    """Receita por pessoa ocupada do IBGE no nível mais detalhado que existir (classe, grupo ou divisão)."""
    cache = _NOMES.setdefault("rpo", {})
    if classe not in cache:
        from . import ibge
        ind = ibge.indicators({"id": classe, "d": "", "gd": "", "vd": ""})
        cache[classe] = ({"rpo": ind[0]["rpo"], "nivel": ind[0]["nivel"].lower(), "cnae": ind[0]["cnae"],
                          "atividade": ind[0]["atividade"], "fonte": ind[0]["fonte"]} if ind else None)
    return cache[classe]


# ------------------------------------------------------------------ Receita Federal: cálculo em segundo plano
_RFB: dict = {"estado": "", "chave": "", "dados": None, "erro": ""}
_LOCK = threading.Lock()


def _chave(p: Path) -> str:
    st = p.stat()
    return f"{p.name}|{st.st_size}|{int(st.st_mtime)}"


def _arquivo_cache(chave: str) -> Path:
    return config.DATA_DIR / "nichos" / f"rfb_{hashlib.sha1(chave.encode('utf-8')).hexdigest()[:16]}.json"


def _calcular(p: Path) -> dict:
    """Três agregações na base da Receita (cerca de 3 s na base completa de 50 milhões de linhas)."""
    import duckdb
    from .screening import NAT_LTDA_SA
    con = duckdb.connect()
    try:
        safe = str(p).replace("'", "''")
        src = f"read_parquet('{safe}')"
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}
        nat = ",".join(f"'{c}'" for c in NAT_LTDA_SA)
        ativa = [f"nat_jur_cod IN ({nat})"] + (["situacao = '02'"] if "situacao" in cols else [])
        w_ativa = " AND ".join(ativa)
        alvo = [*ativa]
        if "matriz" in cols:
            alvo.append("matriz = 1")
        if "simples" in cols:
            alvo.append("COALESCE(simples, 0) = 0")
        if "mei" in cols:
            alvo.append("COALESCE(mei, 0) = 0")
        s60 = "SUM(CASE WHEN COALESCE(socio_60mais, 0) = 1 THEN 1 ELSE 0 END)" if "socio_60mais" in cols else "NULL"
        r_alvo = con.execute(f"SELECT cnae_prin, uf, COUNT(*), {s60} FROM {src} WHERE {' AND '.join(alvo)} "
                             "GROUP BY 1, 2").fetchall()
        r_estab = con.execute(f"SELECT cnae_prin, uf, COUNT(*) FROM {src} WHERE {w_ativa} GROUP BY 1, 2").fetchall()
        # redes: mesma raiz de CNPJ (8 dígitos) com 3 ou mais unidades ativas na atividade
        r_redes = con.execute(
            f"WITH x AS (SELECT cnae_prin c, substr(regexp_replace(cnpj, '\\D', '', 'g'), 1, 8) b, uf, COUNT(*) n "
            f"FROM {src} WHERE {w_ativa} GROUP BY 1, 2, 3) "
            "SELECT c, b, uf, n FROM x QUALIFY SUM(n) OVER (PARTITION BY c, b) >= 3").fetchall()
    finally:
        con.close()
    redes: dict = {}
    for c, b, uf, n in r_redes:
        if c:
            redes.setdefault(str(c), []).append([str(b), str(uf), int(n)])
    ufs = sorted({str(u) for _c, u, _n in r_estab if u})
    return {"gerado": _dt.datetime.now().isoformat(timespec="seconds"), "base": p.name, "ufs": ufs,
            "s60": s60 != "NULL",
            "alvo": {f"{c}|{u}": [int(n), (int(n60) if n60 is not None else None)] for c, u, n, n60 in r_alvo if c and u},
            "estab": {f"{c}|{u}": int(n) for c, u, n in r_estab if c and u},
            "redes": redes}


def _rodar(p: Path, chave: str) -> None:
    try:
        dados = _calcular(p)
        dados["chave"] = chave
        arq = _arquivo_cache(chave)
        arq.parent.mkdir(parents=True, exist_ok=True)
        tmp = arq.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(arq)
        for velho in arq.parent.glob("rfb_*.json"):          # caches de bases antigas
            if velho != arq:
                try:
                    velho.unlink()
                except OSError:
                    pass
        with _LOCK:
            _RFB.update(estado="pronto", chave=chave, dados=dados, erro="")
    except Exception as e:  # noqa: BLE001
        with _LOCK:
            _RFB.update(estado="erro", chave=chave, dados=None, erro=str(e)[:300])


def rfb_dados(base: Path | None, esperar: bool = False) -> tuple[str, dict | None]:
    """('pronto', dados) | ('calculando', None) | ('sem_base', None) | ('erro', None). Na primeira vez dispara o
    cálculo em segundo plano (ou espera por ele, com esperar=True, usado nos testes e no Excel)."""
    if not base or not Path(base).is_file():
        return "sem_base", None
    p = Path(base)
    chave = _chave(p)
    with _LOCK:
        if _RFB["chave"] == chave and _RFB["estado"] == "pronto":
            return "pronto", _RFB["dados"]
        if _RFB["chave"] == chave and _RFB["estado"] == "calculando" and not esperar:
            return "calculando", None
        if _RFB["chave"] == chave and _RFB["estado"] == "erro" and not esperar:
            return "erro", None
    arq = _arquivo_cache(chave)
    if arq.is_file():
        try:
            dados = json.loads(arq.read_text(encoding="utf-8"))
            if dados.get("chave") == chave:
                with _LOCK:
                    _RFB.update(estado="pronto", chave=chave, dados=dados, erro="")
                return "pronto", dados
        except Exception:
            pass
    with _LOCK:
        _RFB.update(estado="calculando", chave=chave, dados=None, erro="")
    if esperar:
        _rodar(p, chave)
        with _LOCK:
            return _RFB["estado"], _RFB["dados"]
    threading.Thread(target=_rodar, args=(p, chave), daemon=True, name="nichos-rfb").start()
    return "calculando", None


# ------------------------------------------------------------------ fragmentação de um recorte (Prospecção)
def fragmentacao(r: dict | None, cnaes, ufs=None, base: Path | None = None) -> dict | None:
    """O setor é fragmentado? Mesma régua do Explorador de nichos, sobre o recorte da Prospecção:
    (1) parte dos empregos em unidades com 250+ empregados (RAIS) e (2) parte das unidades ativas nas 10 maiores redes
    (mesma raiz de CNPJ, Receita); vale o sinal mais forte. Junta os grupos de porte (unidades x empregos), a parte
    das unidades que soma metade dos empregos e as empresas-alvo (20 a 249 empregados)."""
    if not r or not r.get("estabelecimentos"):
        return None
    fx = [f.get("estabelecimentos", 0) for f in r.get("faixas") or []]
    emp, e250 = int(r.get("empregos") or 0), r.get("empregos_250")
    conc_emp = (e250 / emp * 100) if (e250 is not None and emp >= 50) else None
    out = {"grupos": rais.grupos_porte(fx, emp, e250), "conc_emp": None if conc_emp is None else round(conc_emp, 1),
           "lim_emp": LIM_EMP_250, "lim_redes": LIM_REDES, "alvos": sum(fx[i] for i in FAIXA_ALVO if i < len(fx)),
           "empregos_estimados": e250 is None, "redes": None,
           "metade_unidades_pct": rais.metade_dos_empregos(fx, emp, e250)}
    # Receita: redes e unidades ativas das mesmas atividades e UFs
    try:
        base = base or config.screening_base_path()
        estado, dados = rfb_dados(base, esperar=True)
    except Exception:  # noqa: BLE001
        estado, dados = "erro", None
    if dados:
        subs = set(rais.subclasses(cnaes))
        sel = {str(u).upper() for u in (ufs or []) if u}
        total = sum(n for k, n in (dados.get("estab") or {}).items()
                    if k.split("|")[0] in subs and (not sel or k.split("|")[1] in sel))
        porb: dict = {}
        for s_ in subs:
            for b, uf, n in (dados.get("redes") or {}).get(s_, ()):
                if not sel or uf in sel:
                    porb[b] = porb.get(b, 0) + n
        if total >= 20:
            tam = sorted(porb.items(), key=lambda kv: -kv[1])
            top = sum(n for _b, n in tam[:TOP_REDES])
            out["redes"] = {"unidades": total, "pct_top10": round(top / total * 100, 1),
                            "maiores": [{"basico": b, "unidades": n} for b, n in tam[:3]]}
            nomes = _nomes_redes(base, [b for b, _n in tam[:3]])
            for m in out["redes"]["maiores"]:
                m["nome"] = nomes.get(m["basico"], "")
    partes = [v / lim for v, lim in ((conc_emp, LIM_EMP_250),
                                     ((out["redes"] or {}).get("pct_top10"), LIM_REDES)) if v is not None]
    if not partes:
        return None
    c = max(partes)
    out["indice"] = round(c, 3)
    out["sinal"] = "concentrado" if c >= 1 else "pulverizado" if c < 0.4 else "intermediário"
    nivel = lambda v: "concentrado" if v >= 1 else "pulverizado" if v < 0.4 else "intermediário"   # noqa: E731
    out["sinal_emp"] = None if conc_emp is None else nivel(conc_emp / LIM_EMP_250)
    out["sinal_redes"] = None if not out["redes"] else nivel(out["redes"]["pct_top10"] / LIM_REDES)
    se, sr = out["sinal_emp"], out["sinal_redes"]
    if se and sr and se != sr:                             # começa pelo sinal mais forte, que decide
        forte_emp = conc_emp / LIM_EMP_250 >= out["redes"]["pct_top10"] / LIM_REDES
        a1, a2 = (("pelo porte das unidades", se), ("pelas redes", sr)) if forte_emp else (("pelas redes", sr), ("pelo porte das unidades", se))
        out["texto"] = f"{a1[1].capitalize()} {a1[0]}, mas {a2[1]} {a2[0]}. Vale o sinal mais forte."
    elif se and sr:
        out["texto"] = f"{out['sinal'].capitalize()} pelo porte das unidades e pelas redes."
    else:
        out["texto"] = f"{out['sinal'].capitalize()} pelo {'porte das unidades' if se else 'peso das redes'}."
    return out


def _nomes_redes(base: Path, basicos: list) -> dict:
    """Nome das maiores redes (nome fantasia da matriz, senão a razão social). Uma consulta rápida (~0,2 s)."""
    ok = [b for b in basicos if b and b.isdigit() and len(b) == 8]
    if not ok:
        return {}
    try:
        import duckdb
        con = duckdb.connect()
        try:
            safe = str(base).replace("'", "''")
            lista = ",".join(f"'{b}'" for b in ok)
            rows = con.execute(f"SELECT substr(regexp_replace(cnpj, '\\D', '', 'g'), 1, 8) b, any_value(nome_fantasia), "
                               f"any_value(razao_social) FROM read_parquet('{safe}') WHERE matriz = 1 AND "
                               f"substr(regexp_replace(cnpj, '\\D', '', 'g'), 1, 8) IN ({lista}) GROUP BY 1").fetchall()
        finally:
            con.close()
        return {str(b): (str(f or "").strip() or str(rz or "").strip()) for b, f, rz in rows}
    except Exception:  # noqa: BLE001
        return {}


# ------------------------------------------------------------------ ranking
def _posicoes(valores: dict) -> dict:
    """código -> posição entre 0 (menor valor) e 1 (maior), com empate na média das posições."""
    itens = sorted(valores.items(), key=lambda kv: kv[1])
    n = len(itens)
    if n == 0:
        return {}
    if n == 1:
        return {itens[0][0]: 0.5}
    out, i = {}, 0
    while i < n:
        j = i
        while j + 1 < n and itens[j + 1][1] == itens[i][1]:
            j += 1
        p = ((i + j) / 2) / (n - 1)
        for k in range(i, j + 1):
            out[itens[k][0]] = p
        i = j + 1
    return out


def nota(p: dict, criterios=CRITERIOS) -> int | None:
    """Média das posições dos critérios ligados (0 a 100). Precisa de pelo menos 2 critérios com dado
    (ou do único ligado)."""
    vals = [p[c] for c in criterios if p.get(c) is not None]
    if not vals or (len(criterios) > 1 and len(vals) < 2):
        return None
    return round(sum(vals) / len(vals) * 100)


def ranking(ufs=None, nivel: str = "subclasse", criterios=CRITERIOS, esperar: bool = False) -> dict:
    nivel = "classe" if nivel == "classe" else "subclasse"
    criterios = tuple(c for c in (criterios or CRITERIOS) if c in CRITERIOS) or CRITERIOS
    ufs = sorted({str(u).upper() for u in (ufs or []) if u})
    sel = set(ufs)
    cod = (lambda s: s[:5]) if nivel == "classe" else (lambda s: s)

    G: dict = {}

    def g(c: str) -> dict:
        x = G.get(c)
        if x is None:
            x = G[c] = {"subs": set(), "faixas": [0] * 9, "emp": 0, "emp_250": None, "emp_ant": 0, "sal": [0.0, 0],
                        "rf_n": 0, "rf_60": 0, "rf_60_ok": False, "rf_estab": 0, "redes": {}, "ufs": {}}
        return x

    # RAIS, só Ltda e S.A. (o mesmo universo da Prospecção)
    for s, r in rais.por_subclasse(ufs, ("S",), None).items():
        x = g(cod(s))
        x["subs"].add(s)
        for i in range(9):
            x["faixas"][i] += r["faixas"][i]
        x["emp"] += r["emp"]
        if r["emp_250"] is not None:
            x["emp_250"] = (x["emp_250"] or 0) + r["emp_250"]
        x["emp_ant"] += r["emp_ant"]
        x["sal"][0] += r["sal"][0]
        x["sal"][1] += r["sal"][1]
    # alvos por UF (para o detalhe), sem o corte de UF quando a pessoa escolhe o Brasil inteiro
    for s, lista in (rais._base().get("_idx") or {}).items():
        c = cod(s)
        if c not in G:
            continue
        for uf, rows in lista:
            if sel and uf not in sel:
                continue
            n = sum(sum(r[2 + i] for i in FAIXA_ALVO) for r in rows if r[0] == "S")
            if n:
                G[c]["ufs"][uf] = G[c]["ufs"].get(uf, 0) + n

    base = config.screening_base_path()
    estado, dados = rfb_dados(base, esperar=esperar)
    ufs_rfb: list = []
    if dados:
        ufs_rfb = [u for u in dados.get("ufs", []) if not sel or u in sel]
        ok = set(ufs_rfb)
        for k, (n, n60) in (dados.get("alvo") or {}).items():
            s, uf = k.split("|")
            if uf in ok:
                x = g(cod(s))
                x["subs"].add(s)
                x["rf_n"] += n
                if n60 is not None:
                    x["rf_60"] += n60
                    x["rf_60_ok"] = True
        for k, n in (dados.get("estab") or {}).items():
            s, uf = k.split("|")
            if uf in ok and cod(s) in G:
                G[cod(s)]["rf_estab"] += n
        for s, lista in (dados.get("redes") or {}).items():
            c = cod(s)
            if c not in G:
                continue
            red = G[c]["redes"]
            for b, uf, n in lista:
                if uf in ok:
                    red[b] = red.get(b, 0) + n

    nomes_sub = rais._nomes()
    nomes_cls = _nomes_classe()
    linhas = []
    for c, x in G.items():
        fx = x["faixas"]
        alvos = sum(fx[i] for i in FAIXA_ALVO)
        estab = sum(fx)
        conc_emp = (x["emp_250"] / x["emp"] * 100) if (x["emp_250"] is not None and x["emp"] >= 50) else None
        top = sum(sorted(x["redes"].values(), reverse=True)[:TOP_REDES]) if x["redes"] else 0
        conc_redes = (top / x["rf_estab"] * 100) if x["rf_estab"] >= 20 else None
        # índice de concentração: 1,0 = no limite de "concentrado" pelo sinal mais forte
        partes = [v / lim for v, lim in ((conc_emp, LIM_EMP_250), (conc_redes, LIM_REDES)) if v is not None]
        conc = max(partes) if partes else None
        var = ((x["emp"] / x["emp_ant"] - 1) * 100) if (x["emp_ant"] >= MIN_EMP_ANT and x["emp"] > 0) else None
        pct60 = (x["rf_60"] / x["rf_n"] * 100) if (x["rf_60_ok"] and x["rf_n"] >= MIN_RF) else None
        classe = c[:5]
        rp = _rpo(classe)
        linhas.append({
            "cnae": c, "nome": (nomes_sub.get(c) if nivel == "subclasse" else nomes_cls.get(c)) or nomes_cls.get(classe, ""),
            "classe": classe, "classe_nome": nomes_cls.get(classe, ""), "secao": secao(c),
            "subs": sorted(x["subs"]) if nivel == "classe" else [],
            "alvos": alvos, "estab": estab, "grandes": sum(fx[6:]), "empregos": x["emp"], "empregos_ant": x["emp_ant"],
            "faixas": fx,
            "conc_emp": None if conc_emp is None else round(conc_emp, 1),
            "conc_redes": None if conc_redes is None else round(conc_redes, 1),
            "conc": None if conc is None else round(conc, 3),
            "pulv": (None if conc is None else "Pulverizado" if conc < 0.4 else "Intermediário" if conc < 1 else "Concentrado"),
            "var_emp": None if var is None else round(var, 1),
            "salario": round(x["sal"][0] / x["sal"][1], 2) if x["sal"][1] else None,
            "rf_n": x["rf_n"] if dados else None, "rf_60": None if pct60 is None else round(pct60, 1),
            "rpo": rp["rpo"] if rp else None, "rpo_ref": (f"{rp['nivel']} {rp['cnae']}" if rp else ""),
            "ufs_top": sorted(x["ufs"].items(), key=lambda kv: -kv[1])[:5],
        })

    # posições (0 a 1) entre os setores com empresas-alvo suficientes
    eleg = [r for r in linhas if r["alvos"] >= MIN_ALVOS]
    pos = {
        "alvos": _posicoes({r["cnae"]: math.log1p(r["alvos"]) for r in eleg}),
        "pulv": {k: 1 - v for k, v in _posicoes({r["cnae"]: r["conc"] for r in eleg if r["conc"] is not None}).items()},
        "cresc": _posicoes({r["cnae"]: r["var_emp"] for r in eleg if r["var_emp"] is not None}),
        "suc": _posicoes({r["cnae"]: r["rf_60"] for r in eleg if r["rf_60"] is not None}),
    }
    for r in linhas:
        r["p"] = {k: (round(pos[k][r["cnae"]], 4) if r["cnae"] in pos[k] else None) for k in CRITERIOS}
        r["nota"] = nota(r["p"], criterios) if r["alvos"] >= MIN_ALVOS else None
    linhas.sort(key=lambda r: (r["nota"] is None, -(r["nota"] or 0), -r["alvos"]))

    b = rais._base()
    return {
        "nivel": nivel, "ufs": ufs, "criterios": list(criterios), "linhas": linhas,
        "secoes": SECOES,
        "rais": {"ano": b.get("ano"), "ano_anterior": rais.ano_anterior(), "fonte": b.get("fonte", "RAIS"),
                 "faixas": b.get("faixas") or [], "tem_250": (b.get("v") or 1) >= 2},
        "rfb": {"estado": estado, "base": (dados or {}).get("base") or (Path(base).name if base else ""),
                "ufs": ufs_rfb, "ufs_base": (dados or {}).get("ufs", []), "erro": _RFB.get("erro", "") if estado == "erro" else ""},
        "min_alvos": MIN_ALVOS,
    }


def rais_contagens(ufs=None, nj=("S",), simples: int | None = None) -> dict:
    """Para a busca de CNAE: subclasse -> [estabelecimentos de 20 a 249 empregados, com 250 ou mais]."""
    out = {}
    for s, r in rais.por_subclasse(ufs, nj, simples).items():
        fx = r["faixas"]
        out[s] = [sum(fx[i] for i in FAIXA_ALVO), sum(fx[6:])]
    return out


# ------------------------------------------------------------------ Excel
_COLS = [
    ("pos", "Posição", 9, "int"), ("cnae", "CNAE", 12, "txt"), ("nome", "Atividade", 58, "txt"),
    ("setor", "Grande setor", 24, "txt"), ("nota", "Nota (0 a 100)", 11, "int"),
    ("alvos", "Empresas-alvo: estabelecimentos de 20 a 249 empregados", 18, "int"),
    ("estab", "Estabelecimentos com empregado", 16, "int"), ("grandes", "Estabelecimentos com 250+ empregados", 16, "int"),
    ("pulv", "Pulverização", 15, "txt"), ("conc_emp", "Empregos em estabelecimentos com 250+ (%)", 17, "pct"),
    ("conc_redes", "Unidades nas 10 maiores redes (%)", 16, "pct"),
    ("empregos_ant", "Empregos no ano anterior", 15, "int"), ("empregos", "Empregos", 13, "int"),
    ("var_emp", "Variação de empregos (%)", 14, "pct"), ("salario", "Salário médio de dezembro (R$)", 16, "dinheiro"),
    ("rf_n", "Matrizes ativas fora do Simples (Receita)", 17, "int"), ("rf_60", "Com sócio de 60+ (%)", 13, "pct"),
    ("rpo", "Receita por pessoa ocupada, IBGE (R$)", 18, "dinheiro"), ("rpo_ref", "Nível do IBGE", 14, "txt"),
]


def excel(out_path, ufs=None, nivel: str = "subclasse", criterios=CRITERIOS, codigos=None) -> dict:
    """Escreve o ranking no Excel (abas Nichos e Como ler), na ordem dos códigos que a tela mostra."""
    from . import planilha as P
    r = ranking(ufs, nivel, criterios, esperar=True)
    por = {x["cnae"]: x for x in r["linhas"]}
    linhas = [por[c] for c in (codigos or []) if c in por] if codigos else r["linhas"]

    wb = P.livro()
    dados = []
    for i, x in enumerate(linhas, 1):
        cn = x["cnae"]
        cod = (f"{cn[:4]}-{cn[4]}/{cn[5:7]}" if len(cn) == 7 else f"{cn[:4]}-{cn[4:]}")
        vals = {**x, "pos": i, "cnae": cod, "setor": SECOES.get(x["secao"], "")}
        dados.append([vals.get(k) for k, _t, _w, _f in _COLS])
    P.tabela(P.aba(wb, "Nichos"), [(tt, w, f) for _k, tt, w, f in _COLS], dados, fixas=3, cab_altura=46)

    ra = r["rais"]
    rf = r["rfb"]
    onde = ", ".join(r["ufs"]) if r["ufs"] else "Brasil inteiro"
    nomes_crit = {"alvos": "número de empresas-alvo", "pulv": "pulverização", "cresc": "crescimento de empregos",
                  "suc": "sócios com 60+"}
    sub = (f"Recorte: {onde} · nível {'classe CNAE' if r['nivel'] == 'classe' else 'subclasse CNAE'} · "
           f"gerado em {_dt.date.today().strftime('%d/%m/%Y')}")
    texto = [
        ("Como ler cada coluna", "h"),
        (f"Empresas-alvo: estabelecimentos de Ltda e S.A. com 20 a 249 empregados em 31/12 (RAIS {ra['ano']}). "
         "Matriz e cada filial contam separado; a RAIS pública não traz CNPJ, então mede o setor, não identifica empresas.", None),
        ("Pulverização: vale o mais forte de dois sinais de concentração. (1) A parte dos empregos que está em "
         f"estabelecimentos com 250 ou mais empregados (RAIS): concentrado a partir de {LIM_EMP_250:.0f}%. (2) A parte das "
         "unidades ativas que pertence às 10 maiores redes, empresas com a mesma raiz de CNPJ (Receita): concentrado a partir "
         f"de {LIM_REDES:.0f}%. Abaixo de 40% desses limites nos dois sinais, o setor é pulverizado; entre um e outro, "
         "intermediário.", None),
        (f"Variação de empregos: empregos de Ltda e S.A. em {ra['ano']} contra {ra.get('ano_anterior') or 'o ano anterior'} "
         f"(só setores com {MIN_EMP_ANT} empregos ou mais no ano anterior).", None),
        ("Salário médio: remuneração média de dezembro dos vínculos ativos (R$ nominais).", None),
        ("Sócio de 60+: parte das matrizes ativas Ltda e S.A. fora do Simples (Receita Federal) com pelo menos um sócio "
         f"na faixa de 61 anos ou mais. Só com {MIN_RF} matrizes ou mais.", None),
        ("Receita por pessoa ocupada: IBGE, pesquisas anuais (PAS, PIA e PAC), no nível mais detalhado disponível. "
         "Multiplique pelo número de empregados para ter uma ordem de grandeza do faturamento de uma empresa-alvo.", None),
        ("Como a nota é calculada", "h"),
        ("A nota compara os setores entre si neste recorte. Para cada critério ligado, o setor recebe a posição dele entre "
         "todos (0 = o pior, 100 = o melhor); a nota é a média dessas posições. Critérios ligados: "
         + ", ".join(nomes_crit[c] for c in r["criterios"]) + f". Setores com menos de {MIN_ALVOS} empresas-alvo ficam sem nota.", None),
        ("Fontes", "h"),
        (f"{ra.get('fonte', 'RAIS')}.", None),
        ((f"Receita Federal, Dados Abertos do CNPJ (base {rf.get('base')}; UFs na base: {', '.join(rf.get('ufs_base') or []) or 'n/d'})."
          if rf.get("estado") == "pronto" else "Receita Federal: base não disponível neste computador; sucessão e redes ficaram sem dado."), None),
        ("IBGE, receita por pessoa ocupada (PAS, PIA-Empresa e PAC).", None),
    ]
    P.pagina(P.aba(wb, "Como ler"), "Explorador de nichos", "Como ler esta planilha", sub,
             [("h", tx) if f == "h" else ("p", tx) for tx, f in texto], larguras=(120,))
    P.salvar(wb, out_path, marca=False)
    return {"linhas": len(linhas)}
