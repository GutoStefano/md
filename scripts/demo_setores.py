# -*- coding: utf-8 -*-
"""Setores prontos para a busca por setor da Prospecção no modo DEMONSTRAÇÃO (sem IA).

No app de verdade, a IA lista as empresas do ramo e o app acha cada uma na base da Receita. Na demonstração, esta lista
faz o papel da IA para alguns setores; o resto (achar cada empresa na base, nota de encaixe, faturamento estimado) roda
igual ao app. São empresas que atuam de fato nesses ramos; a régua de faturamento é uma referência da demonstração
(sem pesquisa e sem fonte), e a tela diz isso.
Setor que não está aqui: a busca usa só as palavras digitadas e os CNAEs que batem com elas.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

OBS = ("Régua de referência montada para a demonstração. No app, a IA pesquisa a régua do setor, mostra as fontes e "
       "o app confere com os balanços publicados.")

SETORES = [
    {"id": "squads", "chaves": ["squad", "squads", "aluguel de equipes", "outsourcing", "alocacao", "fabrica de software",
                               "desenvolvimento de software sob demanda", "consultoria de ti", "body shop", "nearshore"],
     "resumo": "Empresas que alugam equipes de tecnologia (squads) ou desenvolvem software sob encomenda para outras empresas, "
               "cobrando por equipe ou por projeto.",
     "nao_e": "software de prateleira (SaaS próprio), revenda de licenças e suporte de informática para pessoas.",
     "empresas": [{"nome": "FCamara", "site": "fcamara.com.br", "uf": "SP"}, {"nome": "Opah IT", "site": "opah.com.br", "uf": "SP"},
                  {"nome": "UDS Tecnologia", "site": "uds.com.br", "uf": "SP"}, {"nome": "Jaya Tech", "site": "jaya.tech", "uf": "SP"},
                  {"nome": "MB Labs", "site": "mblabs.com.br", "uf": "SP"}, {"nome": "Zup Innovation", "site": "zup.com.br", "uf": "MG"},
                  {"nome": "CI&T", "razao_social": "CI&T Software S.A.", "site": "ciandt.com", "uf": "SP"},
                  {"nome": "Ilegra", "site": "ilegra.com", "uf": "RS"}, {"nome": "DBServer", "site": "db.tec.br", "uf": "RS"},
                  {"nome": "Cheesecake Labs", "site": "cheesecakelabs.com", "uf": "SC"},
                  {"nome": "Objective Solutions", "site": "objective.com.br", "uf": "PR"},
                  {"nome": "FitBank", "site": "fitbank.com.br", "uf": "SP"}, {"nome": "Dock", "site": "dock.tech", "uf": "SP"}],
     "termos_nome": ["SQUAD", "SOFTWARE HOUSE", "FABRICA DE SOFTWARE"], "excluir": ["INFORMATICA E PAPELARIA"],
     "cnaes": ["6201501", "6201502", "6204000", "6209100"],
     "receita": {"medida": "funcionario", "min": 220e3, "tipico": 320e3, "max": 460e3, "margem_ebitda_min": 12, "margem_ebitda_max": 22}},

    {"id": "pragas", "chaves": ["praga", "pragas", "dedetiz", "desinset", "desratiz", "imunizacao", "controle de vetores",
                               "higienizacao de reservatorio", "cupim"],
     "resumo": "Empresas de controle de pragas urbanas (dedetização, desratização, descupinização) e higienização de "
               "caixas d'água, com contratos recorrentes para condomínios, indústria e varejo.",
     "nao_e": "fabricantes de inseticidas, lojas de produtos agrícolas e limpeza predial comum.",
     "empresas": [{"nome": "Rentokil Initial", "razao_social": "Rentokil Initial do Brasil Ltda", "site": "rentokil.com.br", "uf": "SP"},
                  {"nome": "Truly Nolen", "site": "trulynolen.com.br", "uf": "SP"}],
     "termos_nome": ["DEDETIZADORA", "DEDETIZACAO", "DESINSETIZADORA", "CONTROLE DE PRAGAS", "DESINSETIZACAO", "IMUNIZADORA"],
     "excluir": ["AGRICOLA", "AGROPECUARIA"],
     "cnaes": ["8122200"],
     "receita": {"medida": "funcionario", "min": 110e3, "tipico": 160e3, "max": 230e3, "margem_ebitda_min": 14, "margem_ebitda_max": 22}},

    {"id": "elevadores", "chaves": ["elevador", "elevadores", "escada rolante", "escadas rolantes", "plataforma de acessibilidade"],
     "resumo": "Empresas que instalam, mantêm e modernizam elevadores e escadas rolantes, com contratos mensais de "
               "manutenção (receita recorrente) e obras de modernização.",
     "nao_e": "construtoras, fabricantes de peças sem serviço e manutenção predial geral.",
     "empresas": [{"nome": "Otis", "razao_social": "Elevadores Otis Ltda", "site": "otis.com", "uf": "SP"},
                  {"nome": "Atlas Schindler", "razao_social": "Elevadores Atlas Schindler Ltda", "site": "schindler.com", "uf": "SP"},
                  {"nome": "TK Elevator", "razao_social": "TK Elevadores Brasil Ltda", "site": "tkelevator.com", "uf": "RS"},
                  {"nome": "Kone", "razao_social": "Kone Elevadores Ltda", "site": "kone.com.br", "uf": "SP"},
                  {"nome": "Elevadores Villarta", "site": "villarta.com.br", "uf": "SP"},
                  {"nome": "Elevadores Sûr", "site": "elevadoressur.com.br", "uf": "RS"}],
     "termos_nome": ["ELEVADORES", "ELEVADOR"], "excluir": ["CONSTRUTORA", "INCORPORADORA"],
     "cnaes": ["4329103", "3322205"],
     "receita": {"medida": "funcionario", "min": 200e3, "tipico": 290e3, "max": 420e3, "margem_ebitda_min": 15, "margem_ebitda_max": 24}},

    {"id": "laboratorios", "chaves": ["laboratorio", "laboratorios", "analises clinicas", "exames", "medicina diagnostica",
                                     "diagnostico", "patologia"],
     "resumo": "Laboratórios de análises clínicas e redes de medicina diagnóstica, com postos de coleta e atendimento a "
               "convênios e particulares.",
     "nao_e": "clínicas médicas sem laboratório, farmácias e fabricantes de reagentes.",
     "empresas": [{"nome": "Fleury", "razao_social": "Fleury S.A.", "site": "fleury.com.br", "uf": "SP"},
                  {"nome": "Dasa", "razao_social": "Diagnósticos da América S.A.", "site": "dasa.com.br", "uf": "SP"},
                  {"nome": "Hermes Pardini", "razao_social": "Instituto Hermes Pardini S.A.", "site": "hermespardini.com.br", "uf": "MG"},
                  {"nome": "DB Diagnósticos", "razao_social": "Diagnósticos do Brasil", "site": "diagnosticosdobrasil.com.br", "uf": "PR"},
                  {"nome": "Frischmann Aisengart", "site": "frischmann.com.br", "uf": "PR"}],
     "termos_nome": ["ANALISES CLINICAS", "LABORATORIO DE ANALISES", "PATOLOGIA CLINICA"], "excluir": ["ODONTO", "VETERINAR"],
     "cnaes": ["8640202"],
     "receita": {"medida": "funcionario", "min": 160e3, "tipico": 240e3, "max": 340e3, "margem_ebitda_min": 16, "margem_ebitda_max": 26}},

    {"id": "erp", "chaves": ["erp", "software de gestao", "sistema de gestao", "sistemas de gestao", "saas b2b",
                            "software para empresas", "gestao empresarial"],
     "resumo": "Empresas de software de gestão (ERP) para pequenas e médias empresas, vendido como assinatura (SaaS) "
               "ou licença com manutenção.",
     "nao_e": "consultorias de implantação sem produto próprio e revenda de software de terceiros.",
     "empresas": [{"nome": "TOTVS", "razao_social": "TOTVS S.A.", "site": "totvs.com", "uf": "SP"},
                  {"nome": "Senior Sistemas", "site": "senior.com.br", "uf": "SC"}, {"nome": "Sankhya", "site": "sankhya.com.br", "uf": "MG"},
                  {"nome": "Omie", "site": "omie.com.br", "uf": "SP"}, {"nome": "Conta Azul", "site": "contaazul.com", "uf": "SC"},
                  {"nome": "Nomus", "site": "nomus.com.br", "uf": "MG"}, {"nome": "Alterdata", "site": "alterdata.com.br", "uf": "RJ"},
                  {"nome": "WK Sistemas", "site": "wk.com.br", "uf": "SC"}, {"nome": "Questor Sistemas", "site": "questor.com.br", "uf": "SC"}],
     "termos_nome": ["SISTEMAS DE GESTAO", "SOFTWARE DE GESTAO"], "excluir": [],
     "cnaes": ["6202300", "6203100"],
     "receita": {"medida": "funcionario", "min": 260e3, "tipico": 380e3, "max": 560e3, "margem_ebitda_min": 18, "margem_ebitda_max": 32}},

    {"id": "seguranca", "chaves": ["seguranca eletronica", "monitoramento", "alarme", "alarmes", "cftv", "cameras",
                                  "vigilancia", "controle de acesso"],
     "resumo": "Empresas de segurança eletrônica: monitoramento 24 h de alarmes e câmeras, controle de acesso e "
               "instalação, com mensalidade recorrente.",
     "nao_e": "lojas de eletrônicos, fabricantes de câmeras e serviços de portaria sem monitoramento.",
     "empresas": [{"nome": "Verisure", "razao_social": "Verisure Brasil Monitoramento de Alarmes", "site": "verisure.com.br", "uf": "SP"},
                  {"nome": "Prosegur", "site": "prosegur.com.br", "uf": "SP"}, {"nome": "Haganá", "site": "hagana.com.br", "uf": "SP"},
                  {"nome": "Graber", "site": "graber.com.br", "uf": "SP"}, {"nome": "Gocil", "site": "gocil.com.br", "uf": "SP"},
                  {"nome": "Protege", "site": "protege.com.br", "uf": "SP"}],
     "termos_nome": ["MONITORAMENTO DE ALARMES", "SEGURANCA ELETRONICA", "ALARMES E MONITORAMENTO"], "excluir": [],
     "cnaes": ["8020001", "8020002", "4321500"],
     "receita": {"medida": "funcionario", "min": 120e3, "tipico": 180e3, "max": 260e3, "margem_ebitda_min": 12, "margem_ebitda_max": 22}},
]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).replace("&", " ").split())


def escolher(texto: str) -> dict | None:
    """O setor pronto mais parecido com o que a pessoa escreveu (None se nenhum bate)."""
    t = " " + re.sub(r"[^a-z0-9 ]", " ", _norm(texto)) + " "
    melhor, pontos = None, 0
    for s in SETORES:
        p = sum(len(k) for k in s["chaves"] if (" " + k) in t)
        if p > pontos:
            melhor, pontos = s, p
    return melhor


_PARADAS = {"de", "da", "do", "das", "dos", "e", "em", "para", "com", "por", "a", "o", "as", "os", "no", "na", "nos", "nas",
            "empresa", "empresas", "servico", "servicos", "brasil", "setor", "mercado", "ou", "um", "uma", "tipo"}


def generico(texto: str, cnae_json: Path) -> dict:
    """Setor que não está no catálogo: os CNAEs cujo nome ou descrição tem as palavras digitadas e as palavras como termo."""
    palavras = [w for w in re.sub(r"[^a-z0-9 ]", " ", _norm(texto)).split() if len(w) >= 4 and w not in _PARADAS]
    cnaes = []
    try:
        sub = json.loads(cnae_json.read_text(encoding="utf-8"))["sub"]
        pts = []
        for cod, nome, compreende, *_ in sub:
            n = _norm(nome)
            c = _norm(" ".join(compreende or []))
            p = sum(3 for w in palavras if w[:-1] in n) + sum(1 for w in palavras if w[:-1] in c)
            if p:
                pts.append((p, cod))
        pts.sort(reverse=True)
        cnaes = [c for p, c in pts[:4] if p >= max(3, pts[0][0] - 2)] if pts else []
    except Exception:
        cnaes = []
    termos = [w.upper() for w in palavras if len(w) >= 6][:3]
    return {"id": "generico", "resumo": "", "nao_e": "", "empresas": [], "termos_nome": termos, "excluir": [], "cnaes": cnaes,
            "receita": None}
