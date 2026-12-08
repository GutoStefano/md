"""Due diligence governamental via Portal da Transparência (CGU), incluída no plano.

As consultas passam pelo servidor do MergeDesk, que guarda a chave (chave-api-dados): o cliente
não cria chave nenhuma. Sem licença, ainda dá para usar uma chave própria antiga salva no config.
A mesma chave cobre:
  - CEIS  : empresas inidôneas/suspensas (sanções administrativas)
  - CNEP  : empresas punidas (Lei Anticorrupção)
  - PEPs  : pessoas expostas politicamente (checa os sócios)
  - Contratos por CNPJ: exposição a receita de contratos públicos federais.

Sem licença e sem chave -> tudo devolve vazio e a análise segue sem o bloco de governo.
urllib puro, throttle suave (a API limita por minuto), à prova de erro/offline.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config

_BASE = "https://api.portaldatransparencia.gov.br/api-de-dados"
_UA = "MergeDesk/1.0 (deal-flow desktop)"
_last = [0.0]                      # throttle global entre chamadas


class GovAuthError(Exception):
    """Chave da API inválida/ausente (HTTP 401/403) — distingue de 'sem resultado'."""


class GovUnavailable(Exception):
    """Consulta pelo servidor indisponível agora (sem licença ativa, chave do servidor recusada, CGU fora do ar)."""


class GovBusy(GovUnavailable):
    """Muitas consultas seguidas (limite da CGU ou do servidor): tente de novo em um minuto."""


def _key() -> str:
    return (config.load_config().get("transparencia_api_key") or "").strip()


def _route():
    """Como consultar: pelo servidor do MergeDesk (chave do plano) ou, sem licença, com a chave própria antiga."""
    try:
        from . import license as _lic
        st = _lic._load()
        lk = _lic.norm_key(st.get("key") or _lic._key_from_cfg())
        if lk and _lic.enforced():
            return "sfa", {"x-sfa-key": lk, "x-sfa-machine": _lic.machine_id(), "url": _lic.server_url()}
    except Exception:
        pass
    own = _key()
    return ("own", own) if own else (None, None)


def available() -> bool:
    return _route()[0] is not None


def _ctx(insecure=False):
    c = ssl.create_default_context()
    if insecure:
        c.check_hostname = False
        c.verify_mode = ssl.CERT_NONE
    return c


def _dig(obj, *path):
    """Navega dicts aninhados com segurança; devolve None se algo faltar."""
    for k in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(k)
    return obj


def _via_server(path: str, q: dict, route: dict):
    """Uma página pelo servidor do MergeDesk. Lista, ou erro claro (nunca 'sem resultado' por engano)."""
    url = f"{route['url']}/v1/gov{path}?{urllib.parse.urlencode(q)}"
    headers = {"x-sfa-key": route["x-sfa-key"], "x-sfa-machine": route["x-sfa-machine"],
               "User-Agent": _UA, "Accept": "application/json"}
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=25) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            return data if isinstance(data, list) else []
        except urllib.error.HTTPError as e:
            try:
                msg = (json.loads(e.read().decode("utf-8", "replace")) or {}).get("error") or ""
            except Exception:
                msg = ""
            if e.code == 429:
                if attempt < 2:
                    time.sleep(4 + attempt * 6)       # limite por minuto: espera e tenta de novo
                    continue
                raise GovBusy(msg or "Muitas consultas ao Portal da Transparência agora. Tente de novo em um minuto.")
            raise GovUnavailable(msg or "Consulta ao Portal da Transparência indisponível agora.")
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt < 2:
                time.sleep(2)
                continue
            raise GovUnavailable("Sem conexão com o servidor do MergeDesk. Verifique a internet e tente de novo.")
    return []


def _get(path: str, params: dict, key: str | None = None, max_pages: int = 1) -> list:
    """GET paginado no Portal da Transparência. Lista (possivelmente vazia).
    Sem `key` explícita, vai pelo servidor do MergeDesk (ou pela chave própria, sem licença)."""
    kind, route = ("own", key) if key else _route()
    if kind is None:
        return []
    out = []
    for pg in range(1, max_pages + 1):
        q = dict(params)
        q["pagina"] = pg
        # pela chave própria: ~1,4 consulta/s (folgado p/ o limite da CGU); pelo servidor, ele controla o limite e tem cache
        wait = (0.15 if kind == "sfa" else 0.7) - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        if kind == "sfa":
            arr = _via_server(path, q, route)
            if not arr:
                break
            out.extend(arr)
            if len(arr) < 15:
                break
            continue
        url = f"{_BASE}{path}?{urllib.parse.urlencode(q)}"
        req = urllib.request.Request(url, headers={
            "chave-api-dados": route, "User-Agent": _UA, "Accept": "application/json"})
        arr = None
        for insecure in (False, True):
            try:
                with urllib.request.urlopen(req, timeout=15, context=_ctx(insecure)) as r:
                    arr = json.loads(r.read().decode("utf-8", "replace"))
                break
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):        # chave inválida — não é 'sem resultado'
                    raise GovAuthError(str(e.code))
                # 404/400 e afins: sem dados p/ esse filtro
                arr = []
                break
            except Exception:
                continue
        if not isinstance(arr, list) or not arr:
            break
        out.extend(arr)
        if len(arr) < 15:            # página cheia = 15; menor => última
            break
    return out


def _only_digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _parse_date(s):
    """Aceita 'dd/mm/aaaa' ou 'aaaa-mm-dd'. Devolve date | None."""
    s = (s or "").strip()[:10]
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return None


# --------------------------------------------------------------------------- #
# consultas
# --------------------------------------------------------------------------- #
def sanctions(cnpj: str, key: str | None = None) -> dict:
    """CEIS + CNEP para o CNPJ. {ceis:[...], cnep:[...]} normalizados."""
    cod = _only_digits(cnpj)
    if not (key or available()) or len(cod) < 14:
        return {"ceis": [], "cnep": []}

    def _norm(row):
        return {
            "tipo": _dig(row, "tipoSancao", "descricaoResumida") or _dig(row, "tipoSancao", "descricaoPortal") or "Sanção",
            "orgao": _dig(row, "orgaoSancionador", "nome") or _dig(row, "orgaoSancionador", "siglaUf") or "",
            "inicio": row.get("dataInicioSancao") or "",
            "fim": row.get("dataFimSancao") or "",
            "fundamentacao": (row.get("textoPublicacao") or _dig(row, "fundamentacao", 0, "descricao") or "")[:200],
            "nome": _dig(row, "pessoa", "nome") or "",
        }
    ceis = [_norm(r) for r in _get("/ceis", {"codigoSancionado": cod}, key, max_pages=3)]
    cnep = [_norm(r) for r in _get("/cnep", {"codigoSancionado": cod}, key, max_pages=3)]
    return {"ceis": ceis, "cnep": cnep}


def public_contracts(cnpj: str, key: str | None = None, max_pages: int = 15) -> dict:
    """Contratos públicos federais em que o CNPJ é FORNECEDOR.
    Soma o valor total (exposição a receita pública) + top órgãos + recentes."""
    cod = _only_digits(cnpj)
    if not (key or available()) or len(cod) < 14:
        return {"count": 0, "total": 0.0, "orgaos": [], "recent": [], "capped": False}
    rows = _get("/contratos/cpf-cnpj", {"cpfCnpj": cod}, key, max_pages=max_pages)
    total = 0.0
    annual = 0.0                       # receita pública ANUALIZADA (contratos vigentes ~12m)
    n_active = 0
    orgaos: dict[str, float] = {}
    recent = []
    today = _dt.date.today()
    horizon = today - _dt.timedelta(days=365)
    for r in rows:
        v = r.get("valorFinalCompra") or r.get("valorInicialCompra") or 0
        try:
            v = float(v)
        except Exception:
            v = 0.0
        total += v
        org = (_dig(r, "unidadeGestora", "orgaoVinculado", "nome")
               or _dig(r, "unidadeGestora", "nome") or "Órgão não identificado")
        orgaos[org] = orgaos.get(org, 0.0) + v
        # anualização: prorateia o valor pela duração e conta só contratos que
        # estiveram vigentes nos últimos 12 meses (proxy da receita pública corrente).
        d0, d1 = _parse_date(r.get("dataInicioVigencia") or r.get("dataAssinatura")), _parse_date(r.get("dataFimVigencia"))
        if v and d0 and d1 and d1 >= d0:
            if d1 >= horizon and d0 <= today:       # vigente na janela recente
                dur_days = max((d1 - d0).days, 30)
                annual += v * 365.0 / dur_days
                n_active += 1
        recent.append({
            "objeto": (r.get("objeto") or "")[:140],
            "orgao": org, "valor": v,
            "inicio": r.get("dataInicioVigencia") or r.get("dataAssinatura") or "",
            "fim": r.get("dataFimVigencia") or "",
        })
    recent.sort(key=lambda x: x.get("inicio") or "", reverse=True)
    top = sorted(orgaos.items(), key=lambda kv: kv[1], reverse=True)[:6]
    return {
        "count": len(rows), "total": round(total, 2),
        "annual": round(annual, 2), "n_active": n_active,
        "orgaos": [{"nome": k, "valor": round(v, 2)} for k, v in top],
        "recent": recent[:8],
        "capped": len(rows) >= max_pages * 15,     # pode haver mais além do cap
    }


def pep_check(nomes, key: str | None = None) -> list:
    """Checa cada nome de sócio contra a base de PEP (por nome — pode haver
    homônimos; sinalizado p/ confirmação). Lista de possíveis matches."""
    if not (key or available()):
        return []
    out = []
    seen = set()
    for nome in nomes or []:
        n = (nome or "").strip()
        if len(n) < 5 or n.lower() in seen:
            continue
        seen.add(n.lower())
        rows = _get("/peps", {"nome": n}, key, max_pages=1)
        for r in rows[:3]:
            out.append({
                "socio": n,
                "nome_pep": r.get("nome") or n,
                "funcao": r.get("descricaoFuncao") or r.get("funcao") or "",
                "orgao": r.get("nomeOrgao") or r.get("siglaFuncao") or "",
                "inicio": r.get("dataInicioExercicio") or "",
                "fim": r.get("dataFimExercicio") or "",
            })
    return out


# --------------------------------------------------------------------------- #
# dossiê consolidado + bloco de texto p/ o prompt do motor
# --------------------------------------------------------------------------- #
def _fmt_brl(v) -> str:
    try:
        v = float(v)
    except Exception:
        return "R$ 0"
    if v >= 1e9:
        return f"R$ {v/1e9:.2f} bi".replace(".", ",")
    if v >= 1e6:
        return f"R$ {v/1e6:.1f} mi".replace(".", ",")
    if v >= 1e3:
        return f"R$ {v/1e3:.0f} mil"
    return f"R$ {v:.0f}"


def dependency(annual_public: float, receita: float | None) -> dict | None:
    """% da receita anual que vem de contratos públicos federais + faixa de risco."""
    try:
        receita = float(receita) if receita else 0.0
    except Exception:
        receita = 0.0
    if not receita or receita <= 0 or annual_public is None:
        return None
    pct = round(100.0 * annual_public / receita, 1)
    if pct >= 40:
        band, label = "alto", "ALTO — forte dependência de contratos públicos"
    elif pct >= 15:
        band, label = "medio", "MODERADO — dependência relevante do setor público"
    else:
        band, label = "baixo", "BAIXO — pouca dependência de contratos públicos"
    return {"pct": pct, "band": band, "label": label,
            "annual_public": round(annual_public, 2), "receita": round(receita, 2)}


# --------------------------------------------------------------------------- #
# Raio-X turbinado: certidão consolidada do TCU + dívida ativa (PGFN), IBAMA e MTE
# --------------------------------------------------------------------------- #
_TCU_URL = "https://certidoes-apf.apps.tcu.gov.br/api/rest/publico/certidoes/{}?seEmitirPDF=false"


def tcu_certidoes(cnpj: str) -> dict:
    """Certidão consolidada do TCU (pública, sem chave): inidôneos do TCU, improbidade e inelegibilidade
    (CNJ/CNIA), CEIS e CNEP numa consulta. situacao: NADA_CONSTA | CONSTA | SISTEMA_INDISPONIVEL."""
    d = _only_digits(cnpj)
    if len(d) != 14:
        return {"ok": False}
    req = urllib.request.Request(_TCU_URL.format(d), headers={"User-Agent": _UA, "Accept": "application/json"})
    data = None
    for insecure in (False, True):
        try:
            with urllib.request.urlopen(req, timeout=40, context=_ctx(insecure)) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            break
        except Exception:
            continue
    if not isinstance(data, dict):
        return {"ok": False}
    itens = [{"emissor": c.get("emissor") or "", "descricao": c.get("descricao") or "",
              "situacao": str(c.get("situacao") or "").upper(), "obs": (c.get("observacao") or "")[:240],
              "link": c.get("linkConsultaManual") or "", "data": c.get("dataHoraEmissao") or ""}
             for c in (data.get("certidoes") or []) if isinstance(c, dict)]
    return {"ok": bool(itens), "itens": itens,
            "consta": sum(1 for i in itens if i["situacao"] == "CONSTA"),
            "indisp": sum(1 for i in itens if i["situacao"] not in ("CONSTA", "NADA_CONSTA"))}


def dd_bases(cnpj: str) -> dict:
    """Dívida ativa da União (PGFN), IBAMA (autos e embargos) e cadastro do MTE (trabalho escravo),
    pelas bases do servidor do MergeDesk. Tudo pela RAIZ do CNPJ (soma matriz e filiais)."""
    d = _only_digits(cnpj)
    kind, route = _route()
    if kind != "sfa" or len(d) != 14:
        return {"ok": False, "error": "sem_licenca"}
    url = f"{route['url']}/v1/dd/{d}"
    headers = {"x-sfa-key": route["x-sfa-key"], "x-sfa-machine": route["x-sfa-machine"],
               "User-Agent": _UA, "Accept": "application/json"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return {"ok": False, "error": "offline"}
    bases = data.get("bases") if isinstance(data, dict) else None
    return {"ok": isinstance(bases, dict), "bases": bases or {}}


def _brl_short(v) -> str:
    return _fmt_brl(v)


def dd_ver(v) -> str:
    """Versão da base legível: 20261006 → 06/10/2026; 2026T2 → 2º tri/2026."""
    v = str(v or "")
    if len(v) == 8 and v.isdigit():
        return f"{v[6:]}/{v[4:6]}/{v[:4]}"
    if len(v) == 6 and v[4] == "T":
        return f"{v[5]}º tri/{v[:4]}"
    return v


def dd_lines(tcu: dict, dd: dict) -> list:
    """Linhas factuais (para o prompt do Raio-X) da certidão do TCU e das bases PGFN, IBAMA e MTE."""
    L = []
    if tcu and tcu.get("ok"):
        partes = [f"{i['descricao']} ({i['emissor']}): {i['situacao'].replace('_', ' ').lower()}" for i in tcu["itens"]]
        flag = " RED FLAG — detalhe:" if tcu.get("consta") else ""
        L.append("- CERTIDÃO CONSOLIDADA TCU/CNJ/CGU:" + flag + " " + "; ".join(partes) + ".")
    b = (dd or {}).get("bases") or {}
    pg = (b.get("pgfn") or {})
    if pg.get("ver"):
        r = pg.get("rec")
        if r:
            s, o = r.get("s") or {}, r.get("o") or {}
            sit = []
            for k, lbl in (("cb", "em cobrança"), ("ng", "parcelada/negociada"), ("ga", "garantida"), ("su", "suspensa por decisão judicial"), ("ou", "outras")):
                if k in s:
                    sit.append(f"{lbl} {_fmt_brl(s[k][1])} ({s[k][0]})")
            org = [f"{lbl} {_fmt_brl(o[k][1])}" for k, lbl in (("np", "tributária"), ("pv", "previdenciária"), ("fg", "FGTS")) if k in o]
            red = " RED FLAG (dívida em cobrança)." if "cb" in s and s["cb"][1] > 0 else ""
            L.append(f"- DÍVIDA ATIVA DA UNIÃO (PGFN, posição {dd_ver(pg['ver'])}, matriz e filiais): {_fmt_brl(r.get('v'))} em {r.get('n')} "
                     f"inscrições ({r.get('aj', 0)} ajuizadas); " + "; ".join(sit) + ". Origem: " + ", ".join(org) +
                     (f". Inscrita desde {r['de'][8:10]}/{r['de'][5:7]}/{r['de'][:4]}" if r.get("de") else "") + "." + red)
        else:
            L.append(f"- DÍVIDA ATIVA DA UNIÃO (PGFN, posição {dd_ver(pg['ver'])}): nenhuma inscrição para a raiz do CNPJ.")
    ib = (b.get("ibama") or {})
    if ib.get("ver"):
        r = ib.get("rec")
        if r:
            L.append(f"- IBAMA: {r.get('an', 0)} autos de infração ({_fmt_brl(r.get('av'))} em multas"
                     + (f", último em {r['ad']}" if r.get("ad") else "") + f"); {r.get('en', 0)} embargos ativos"
                     + (f" ({r.get('ea')} ha)" if r.get("en") else "") + ". RISCO AMBIENTAL — avalie passivo e licenças.")
        else:
            L.append("- IBAMA: nenhum auto de infração nem embargo ativo para a raiz do CNPJ.")
    mt = (b.get("mte") or {})
    if mt.get("ver"):
        r = mt.get("rec")
        if r:
            it = (r.get("it") or [{}])[0]
            L.append(f"- TRABALHO ESCRAVO (Cadastro de Empregadores do MTE, atualização {dd_ver(mt['ver'])}): CONSTA — "
                     f"{it.get('tr', '?')} trabalhador(es) em condição análoga à de escravo, CNAE {it.get('cnae', '')}, "
                     f"inclusão {it.get('inc') or it.get('dec', '')}. RED FLAG GRAVE (reputação, crédito e ESG).")
        else:
            L.append(f"- TRABALHO ESCRAVO (Cadastro de Empregadores do MTE, atualização {dd_ver(mt['ver'])}): não consta.")
    return L


def _extras(digits: str) -> tuple[dict, dict]:
    """Certidão do TCU e bases PGFN/IBAMA/MTE em paralelo (rápido e à prova de falha de uma delas)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        f1, f2 = ex.submit(tcu_certidoes, digits), ex.submit(dd_bases, digits)
        try:
            tcu = f1.result(timeout=60)
        except Exception:
            tcu = {"ok": False}
        try:
            dd = f2.result(timeout=60)
        except Exception:
            dd = {"ok": False}
    return tcu, dd


def quick_check(cnpj: str, receita=None, key: str | None = None) -> dict:
    """Triagem instantânea de um CNPJ (sem rodar o Raio-X): identifica a empresa
    (RFB), roda sanções + contratos públicos + PEP dos sócios, e calcula o % de
    dependência de receita pública se a receita anual for informada."""
    digits = _only_digits(cnpj)
    if len(digits) != 14:
        return {"ok": False, "error": "Informe um CNPJ válido (14 dígitos)."}
    if not (key or available()):
        return {"ok": False, "error": "no_key"}
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(1)
    fut = pool.submit(_extras, digits)                  # TCU + PGFN/IBAMA/MTE enquanto a CGU responde
    from . import pubdata
    rfb = None
    try:
        rfb = pubdata.cnpj(digits)
    except Exception:
        rfb = None
    socios = [s.get("nome") for s in (rfb or {}).get("socios", []) if s.get("nome")]
    try:
        sanc = sanctions(digits, key)
        contr = public_contracts(digits, key)
        peps = pep_check(socios, key)
    except GovAuthError:
        pool.shutdown(wait=False)
        return {"ok": False, "error": "invalid_key"}
    except GovUnavailable as e:
        pool.shutdown(wait=False)
        return {"ok": False, "error": str(e)}
    dep = dependency(contr.get("annual", 0.0), receita)
    try:
        tcu, dd = fut.result(timeout=90)
    except Exception:
        tcu, dd = {"ok": False}, {"ok": False}
    pool.shutdown(wait=False)
    return {
        "ok": True,
        "cnpj": f"{digits[0:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:14]}",
        "empresa": {
            "razao_social": (rfb or {}).get("razao_social") or "",
            "nome_fantasia": (rfb or {}).get("nome_fantasia") or "",
            "situacao": (rfb or {}).get("situacao") or "",
            "municipio": (rfb or {}).get("municipio") or "", "uf": (rfb or {}).get("uf") or "",
            "cnae": (rfb or {}).get("cnae") or "", "socios": socios,
        },
        "sancoes": sanc, "contratos": contr, "peps": peps, "dependencia": dep,
        "certidoes": tcu, "dd": dd,
    }


def dossier(cnpj: str, socios=None, key: str | None = None) -> dict:
    """Roda tudo e devolve {data, brief}. `brief` é o bloco factual pro prompt."""
    digits = _only_digits(cnpj)
    tcu, dd = _extras(digits) if len(digits) == 14 else ({"ok": False}, {"ok": False})
    extra = dd_lines(tcu, dd)
    head = ("DUE DILIGENCE GOVERNAMENTAL (CGU, TCU, PGFN, IBAMA e MTE — dados OFICIAIS; "
            "use com prioridade sobre a busca web e cite como fonte):")
    cgu_ok = bool(key or available())
    try:
        if not cgu_ok:
            raise GovUnavailable("sem chave")
        sanc = sanctions(cnpj, key)
        contr = public_contracts(cnpj, key)
        peps = pep_check(socios or [], key)
    except (GovAuthError, GovUnavailable):            # CGU fora: segue com TCU/PGFN/IBAMA/MTE
        data = {"certidoes": tcu, "dd": dd} if extra else {}
        return {"data": data, "brief": "\n".join([head] + extra) if extra else ""}
    data = {"sancoes": sanc, "contratos": contr, "peps": peps, "certidoes": tcu, "dd": dd}

    L = [head] + extra

    nceis, ncnep = len(sanc["ceis"]), len(sanc["cnep"])
    if nceis or ncnep:
        L.append(f"- SANÇÕES: {nceis} em CEIS (inidôneas/suspensas) e {ncnep} em CNEP "
                 f"(Lei Anticorrupção). RED FLAG — detalhe cada uma:")
        for s in (sanc["ceis"] + sanc["cnep"])[:6]:
            L.append(f"    · {s['tipo']} — {s['orgao']} ({s['inicio']}–{s['fim']}). {s['fundamentacao']}")
    else:
        L.append("- SANÇÕES: nenhuma em CEIS/CNEP para o CNPJ (na base da CGU).")

    c = contr
    if c["count"]:
        L.append(f"- CONTRATOS PÚBLICOS FEDERAIS (fornecedor): {c['count']}"
                 f"{'+' if c['capped'] else ''} contratos, total {_fmt_brl(c['total'])}. "
                 "AVALIE A CONCENTRAÇÃO DE RECEITA PÚBLICA (risco material em search fund: "
                 "dependência de licitação, prazos de pagamento, risco político/eleitoral).")
        for o in c["orgaos"][:5]:
            L.append(f"    · {o['nome']}: {_fmt_brl(o['valor'])}")
    else:
        L.append("- CONTRATOS PÚBLICOS FEDERAIS: nenhum contrato federal encontrado para o CNPJ "
                 "(pode haver contratos estaduais/municipais fora desta base).")

    if peps:
        L.append("- SÓCIOS x PEP (pessoas expostas politicamente — CONFIRMAR por CPF, pode ser homônimo):")
        for p in peps[:6]:
            L.append(f"    · {p['socio']} ~ {p['nome_pep']}: {p['funcao']} {p['orgao']} ({p['inicio']}–{p['fim']})")
    elif socios:
        L.append("- SÓCIOS x PEP: nenhum sócio bateu com a base de PEP.")

    return {"data": data, "brief": "\n".join(L)}
