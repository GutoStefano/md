"""Importar contatos que o usuário já tem (CSV ou Excel exportado do CRM, da planilha dele…) para reaproveitar na
Prospecção: aparecem na ficha da empresa como "da sua planilha" e ensinam o padrão de e-mail do domínio.

- Fica só neste computador (DATA_DIR/contatos/importados.json); nada vai para o servidor.
- Liga cada contato à empresa pelo CNPJ ou pelo domínio do e-mail/site.
- Ignora e-mail pessoal (Gmail, Hotmail…), como manda o roteiro de contatos: só e-mail da empresa.
- Um registro por pessoa por empresa (nome comparado sem acento e sem maiúscula; o original é mantido).
- Cada contato guarda a origem (nome do arquivo) e a data da importação.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata

from . import contatos_web as C

ARQ = "importados.json"
MAX_LINHAS = 20000
MAX_BYTES = 10 * 1024 * 1024

# cabeçalhos aceitos (comparados sem acento, sem maiúscula e sem pontuação)
_COLS = {
    "cnpj": {"cnpj", "cnpj da empresa"},
    "empresa": {"empresa", "razao social", "razao", "nome da empresa", "company", "company name", "organizacao", "conta", "account"},
    "site": {"site", "website", "dominio", "domain", "url", "site da empresa", "company domain"},
    "nome": {"nome", "contato", "nome do contato", "name", "full name", "pessoa", "socio", "responsavel", "nome completo"},
    "primeiro": {"primeiro nome", "first name", "firstname"},
    "sobrenome": {"sobrenome", "last name", "lastname", "ultimo nome"},
    "cargo": {"cargo", "titulo", "title", "funcao", "position", "job title"},
    "email": {"email", "e mail", "email do contato", "e mail do contato", "email address", "work email", "email corporativo"},
    "telefone": {"telefone", "celular", "fone", "whatsapp", "phone", "mobile", "telefone do contato", "phone number"},
}


def _norm(s) -> str:
    s = "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _mapear(cab: list) -> dict:
    """{campo: índice da coluna} a partir do cabeçalho."""
    out = {}
    for i, h in enumerate(cab):
        n = _norm(h)
        for campo, nomes in _COLS.items():
            if campo not in out and n in nomes:
                out[campo] = i
    return out


def _linhas(dados: bytes, nome_arq: str) -> list[list]:
    if nome_arq.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        out = []
        for row in ws.iter_rows(values_only=True):
            out.append(["" if v is None else str(v) for v in row])
            if len(out) > MAX_LINHAS:
                break
        wb.close()
        return out
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            txt = dados.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    amostra = txt[:5000]
    sep = max((";", ",", "\t"), key=lambda d: amostra.count(d))
    return [r for _i, r in zip(range(MAX_LINHAS + 1), csv.reader(io.StringIO(txt), delimiter=sep))]


def _provedores() -> set:
    try:
        from .screening import PROVEDORES
        return set(PROVEDORES)
    except Exception:
        return {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "uol.com.br", "bol.com.br",
                "terra.com.br", "icloud.com", "live.com", "msn.com", "ig.com.br"}


def ler(dados: bytes, nome_arq: str) -> tuple[list[dict], dict]:
    """Lê a planilha e devolve (contatos, resumo). Função pura (sem gravar), testável."""
    if len(dados) > MAX_BYTES:
        raise ValueError("Arquivo grande demais (máximo 10 MB).")
    linhas = [r for r in _linhas(dados, nome_arq) if any(str(c).strip() for c in r)]
    if not linhas:
        raise ValueError("A planilha está vazia.")
    col = _mapear(linhas[0])
    if "email" not in col and "telefone" not in col:
        raise ValueError("Não achei a coluna de e-mail nem a de telefone. Use um cabeçalho como \"E-mail\" ou \"Telefone\".")
    if "nome" not in col and "primeiro" not in col:
        raise ValueError("Não achei a coluna com o nome da pessoa. Use um cabeçalho como \"Nome\".")
    pega = lambda r, k: str(r[col[k]]).strip() if k in col and col[k] < len(r) else ""   # noqa: E731
    prov = _provedores()
    hoje = C._hoje()
    fonte = "sua planilha: " + str(nome_arq or "planilha")[-80:]
    res = {"lidas": 0, "aceitas": 0, "pessoal": 0, "sem_empresa": 0, "sem_contato": 0, "invalidos": 0}
    out = []
    for r in linhas[1:]:
        res["lidas"] += 1
        nome = " ".join((pega(r, "nome") or f"{pega(r, 'primeiro')} {pega(r, 'sobrenome')}").split())[:80]
        email = pega(r, "email").lower().replace("mailto:", "").strip()
        tel = C.telefone_br(pega(r, "telefone")) if pega(r, "telefone") else None
        if email and not C.email_valido(email):
            res["invalidos"] += 1
            if not tel:
                continue
            email = ""
        dom = C._norm_dom(email.split("@", 1)[1]) if email else ""
        if dom in prov:                                   # e-mail pessoal: fora (só contato da empresa)
            res["pessoal"] += 1
            email, dom = "", ""
            if not tel:
                continue
        if not dom:
            site = pega(r, "site")
            if site:
                dom = C._norm_dom(re.sub(r"^[a-z]+://", "", site.lower()).split("/")[0])
        cnpj = re.sub(r"\D", "", pega(r, "cnpj"))
        cnpj = cnpj if len(cnpj) == 14 else ""
        if not email and not tel:
            res["sem_contato"] += 1
            continue
        if not cnpj and not dom:
            res["sem_empresa"] += 1
            continue
        if len(C._tokens(nome)) < 1:
            res["sem_contato"] += 1
            continue
        c = {"nome": " ".join(w if w.isupper() and len(w) <= 3 else w.capitalize() for w in nome.split()),
             "status": "IMPORTED", "verif": "sua_base", "fonte": fonte, "criterio": "contato que você já tinha", "em": hoje,
             "cnpj": cnpj, "dominio": dom}
        if email:
            c["email"] = email
        if tel:
            c["tel"] = tel
        if pega(r, "cargo"):
            c["cargo"] = pega(r, "cargo")[:60]
        if pega(r, "empresa"):
            c["empresa"] = pega(r, "empresa")[:120]
        out.append(c)
        res["aceitas"] += 1
    return out, res


def _chave(c: dict) -> str:
    return c.get("cnpj") or ("dom:" + c["dominio"])


def guardar(contatos: list[dict], nome_arq: str = "") -> dict:
    """Junta com o que já foi importado: um registro por pessoa por empresa (a importação nova vence)."""
    with C._LOCK:
        base = C._ler(ARQ)
        emp: dict = base.get("empresas") or {}
        for c in contatos:
            k = _chave(c)
            lst = [x for x in emp.get(k, []) if not (C._norm_txt_simples(x.get("nome")) == C._norm_txt_simples(c.get("nome"))
                                                     or (c.get("email") and x.get("email") == c.get("email")))]
            emp[k] = (lst + [c])[-30:]
        arqs = [a for a in base.get("arquivos") or [] if a.get("nome") != nome_arq]
        arqs.append({"nome": nome_arq, "em": C._hoje(), "contatos": len(contatos)})
        C._gravar(ARQ, {"empresas": emp, "arquivos": arqs[-20:]})
    return {"empresas": len({_chave(c) for c in contatos}), "total_empresas": len(emp)}


def importar(dados: bytes, nome_arq: str) -> dict:
    contatos, res = ler(dados, nome_arq)
    if contatos:
        res.update(guardar(contatos, nome_arq))
    return res


def da_empresa(cnpj: str, dominio: str = "") -> list[dict]:
    """Contatos importados desta empresa (pelo CNPJ e pelo domínio), sem repetir pessoa."""
    emp = (C._ler(ARQ).get("empresas") or {})
    if not emp:
        return []
    cnpj = re.sub(r"\D", "", str(cnpj or ""))
    dom = C._norm_dom(dominio)
    lst = list(emp.get(cnpj, []) if cnpj else []) + list(emp.get("dom:" + dom, []) if dom else [])
    vistos, out = set(), []
    for c in lst:
        k = C._norm_txt_simples(c.get("nome")) + "|" + str(c.get("email") or "")
        if k not in vistos:
            vistos.add(k)
            out.append(c)
    return out


def resumo() -> dict:
    b = C._ler(ARQ)
    emp = b.get("empresas") or {}
    return {"empresas": len(emp), "contatos": sum(len(v) for v in emp.values()), "arquivos": b.get("arquivos") or []}


def apagar() -> None:
    """Apaga tudo o que foi importado (o arquivo original do usuário não é tocado)."""
    with C._LOCK:
        C._gravar(ARQ, {"empresas": {}, "arquivos": []})
