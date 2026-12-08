# -*- coding: utf-8 -*-
"""Relatórios completos para o modo DEMONSTRAÇÃO (Histórico e análises simuladas), sem IA e sem rede.

Refaz, com o gerador de verdade do app (mesmo PDF que o cliente recebe), os relatórios do Histórico da demonstração
que eram curtos: Raio-X (Bremmen, Atena, Hermes, Zeus), Transações (Bremmen e Atena) e o Q&A da Bremmen. Empresas,
números, processos e transações são FICTÍCIOS (nomes com "fictícia" ou "exemplo"); os links apontam só para os
portais públicos onde esse tipo de dado é consultado. Também atualiza o _demo_sim.json, que as análises simuladas
mostram na tela. Os arquivos mantêm o nome e a data de antes (o Histórico continua na mesma ordem).

Uso: python scripts/demo_relatorios.py   (rodar de novo dá o mesmo resultado)
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import random
import re
import sys
from pathlib import Path

DATA = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser" / "demo_apresentacao"
os.environ["BATIS_DATA_DIR"] = str(DATA)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from app import legal, peers, qa  # noqa: E402
from app.report import build_report  # noqa: E402

OUT = DATA / "outputs"
SIM_PATH = DATA / "_demo_sim.json"

# portais públicos onde cada tipo de dado é consultado (os achados são fictícios; o link mostra onde se confere)
PORTAL = {
    "pgfn": ("PGFN — Lista de Devedores", "https://www.listadevedores.pgfn.gov.br/"),
    "sefaz": ("SEFAZ-SP — Dívida Ativa e débitos", "https://www.dividaativa.pge.sp.gov.br/"),
    "prefeitura": ("Prefeitura — Certidão de tributos mobiliários", "https://www.gov.br/pt-br/servicos-estaduais"),
    "trt": ("TRT-15 — Consulta processual (PJe)", "https://pje.trt15.jus.br/consultaprocessual/"),
    "trt2": ("TRT-2 — Consulta processual (PJe)", "https://pje.trt2.jus.br/consultaprocessual/"),
    "mpt": ("MPT — Procedimentos e TACs", "https://mpt.mp.br/"),
    "tjsp": ("TJSP — Consulta de processos (e-SAJ)", "https://esaj.tjsp.jus.br/cpopg/open.do"),
    "reclameaqui": ("Reclame Aqui", "https://www.reclameaqui.com.br/"),
    "procon": ("Procon-SP — Cadastro de reclamações fundamentadas", "https://www.procon.sp.gov.br/"),
    "glassdoor": ("Glassdoor", "https://www.glassdoor.com.br/"),
    "cenprot": ("CENPROT — Consulta de protestos", "https://www.pesquisaprotesto.com.br/"),
    "cetesb": ("CETESB — Licenciamento ambiental", "https://cetesb.sp.gov.br/licenciamento/"),
    "ibama": ("IBAMA — Cadastro Técnico Federal", "https://servicos.ibama.gov.br/ctf/"),
    "anvisa": ("ANVISA — Regulação", "https://www.gov.br/anvisa/pt-br"),
    "pf": ("Polícia Federal — Segurança privada", "https://www.gov.br/pf/pt-br/assuntos/seguranca-privada"),
    "anatel": ("ANATEL — Homologação", "https://www.gov.br/anatel/pt-br"),
    "crea": ("CREA-SP — Consulta de profissionais e empresas", "https://www.creasp.org.br/"),
    "jucesp": ("JUCESP — Ficha cadastral", "https://www.jucesponline.sp.gov.br/"),
    "imprensa": ("Imprensa regional (exemplo)", ""),
    "cade": ("CADE — Pesquisa processual", "https://sei.cade.gov.br/"),
    "mte": ("Ministério do Trabalho — autos de infração", ""),
    "caixa": ("Caixa — Regularidade do FGTS (CRF)", ""),
    "google": ("Avaliações no Google", ""),
    "bombeiros": ("Corpo de Bombeiros — AVCB", ""),
}


# ------------------------------------------------------------------ Raio-X
def _f(cat, sev, achado, motivo, fonte, **kw):
    # o achado é fictício: o link é de exemplo (exemplo.invalid), como no resto da demonstração; o nome diz o tipo de fonte
    nome, _url = PORTAL[fonte]
    return {"categoria": cat, "severidade": sev, "achado": achado, "motivo": motivo, "fonte_nome": nome,
            "fonte_url": f"https://exemplo.invalid/{fonte}", **kw}


def _achados(e: dict) -> list[dict]:
    """Os achados de uma empresa fictícia, com o que é específico do setor."""
    C = legal.CATEGORIES
    s = e["s"]                                       # textos do setor
    r = random.Random(e["seed"])
    reg = "02" if s["trt_nome"] == "TRT-2" else "15"                # região do TRT/MPT nos números de exemplo
    nota_google, n_google = ["4,3", "4,4", "4,5", "4,6"][r.randint(0, 3)], r.randint(180, 620)
    k = e["escala"]
    v = lambda base: f"R$ {base * k:,.0f}".replace(",", ".")             # noqa: E731
    out = [
        _f(C[0], "media", "Inscrições em dívida ativa da União (IRPJ/CSLL e contribuições previdenciárias) em parcelamento",
           "Débitos de 2019 a 2021 incluídos em transação tributária; a empresa paga as parcelas em dia, mas o saldo é passivo "
           "a ser descontado do preço ou coberto por escrow.", "pgfn", orgao="PGFN", numero_processo="80.2.21.0145xx-x (exemplo)",
           status_processo="transação ativa · 31 de 60 parcelas pagas", valor=v(486_000), data="03/2024"),
        _f(C[0], "baixa", "Débito de ICMS em discussão administrativa (substituição tributária de insumos)",
           "Auto de infração sobre crédito de ICMS-ST na compra de insumos; defesa administrativa com boa chance segundo o parecer da "
           "contabilidade.", "sefaz", orgao="SEFAZ-SP / TIT", numero_processo="AIIM 4.123.xxx-x (exemplo)",
           status_processo="impugnado, aguardando julgamento em 1ª instância", valor=v(92_000), data="08/2025"),
        _f(C[0], "baixa", f"ISS de {e['cidade']}: autuação por enquadramento do serviço em alíquota maior",
           "Diferença de alíquota entre códigos de serviço; a empresa aderiu ao programa municipal de parcelamento.", "prefeitura",
           orgao=f"Prefeitura de {e['cidade']}", status_processo="quitado com desconto (programa municipal)", valor=v(38_000), data="11/2024"),
        _f(C[1], e["trab_sev"], f"Reclamações trabalhistas de {s['prof']} ({s['trab_pedidos']})",
           f"{e['n_trab']} processos ativos no {s['trt_nome']}; os pedidos se repetem (padrão de passivo, não caso isolado). "
           "Vale provisionar e revisar a política de jornada antes do fechamento.", s["trt"], orgao=s["trt_nome"],
           status_processo=f"{e['n_trab'] // 3} em execução · {e['n_trab'] - e['n_trab'] // 3} em instrução",
           valor=f"{v(1_900_000)} (estimativa dos pedidos)", data="2022–2026"),
        _f(C[1], "media", f"Inquérito do MPT sobre jornada de {s['prof']}",
           "Termo de Ajustamento de Conduta assinado: controle eletrônico de ponto e limite de horas extras. Descumprir gera multa "
           "por trabalhador.", "mpt", orgao="Ministério Público do Trabalho", numero_processo=f"IC 000412.2023.{reg}.xxx/x (exemplo)",
           status_processo="TAC em cumprimento até 2027", data="05/2024"),
        _f(C[1], "baixa", f"Autuação da fiscalização do trabalho por {s['epi']}",
           "Auto de infração pago; a empresa trocou o fornecedor e passou a controlar a validade em sistema.", "mte",
           orgao="Superintendência Regional do Trabalho", status_processo="pago", valor=v(24_000), data="02/2025"),
        _f(C[1], "media", f"Acidente de trabalho com afastamento de um dos {s['prof']} e ação de indenização",
           "CAT emitida; o funcionário ficou 4 meses afastado e pede danos morais e pensão. O seguro de acidentes pessoais da "
           "empresa cobre parte do valor.", s["trt"], orgao=s["trt_nome"], numero_processo=f"0010xxx-xx.2025.5.{reg}.0001 (exemplo)",
           status_processo="em instrução · perícia marcada", valor=v(280_000), data="03/2025"),
        _f(C[0], "baixa", "FGTS de 2022 recolhido com atraso, já parcelado na Caixa",
           "Parcelamento em dia e Certificado de Regularidade do FGTS emitido; conferir o saldo no fechamento.", "caixa",
           orgao="Caixa Econômica Federal", status_processo="parcelado · CRF regular", valor=v(57_000), data="2022"),
        _f(C[3], "baixa", "Busca e apreensão de veículo da frota (leasing), já quitado",
           "Atraso de 3 parcelas em 2023; o contrato foi quitado e o processo extinto.", "tjsp",
           orgao="TJSP — Vara Cível", status_processo="extinto após pagamento", valor=v(84_000), data="2023"),
        _f(C[4], "baixa", f"Avaliações no Google: nota {nota_google} ({n_google} avaliações nas unidades)",
           "Elogios ao atendimento técnico; as queixas são sobre agendamento e retorno de chamados.", "google", data="12 meses"),
        _f(C[10], "baixa", "AVCB (Corpo de Bombeiros) da sede vence em 08/2027",
           "Auto de vistoria regular; sistema de combate a incêndio do depósito conferido na última vistoria.", "bombeiros",
           orgao="Corpo de Bombeiros", status_processo="regular", data="2025"),
        _f(C[12], "baixa", f"{e['socios'][1]} tem 40% das quotas e não tem função executiva",
           "A venda depende da assinatura dos dois sócios; vale alinhar desde o início o papel de cada um na transição.",
           "jucesp", sujeito=f"QSA — {e['socios'][1]}", data="2026"),
        _f(C[2], "baixa", f"Avaliações de funcionários: nota {e['nota_glass']} de 5 ({e['n_glass']} avaliações)",
           f"Queixas recorrentes: {s['clima']}. Pontos positivos citados: estabilidade e treinamento técnico.", "glassdoor",
           data="últimos 24 meses"),
        _f(C[3], "media", f"Execução de título por fornecedor de {s['insumo']}",
           "Atraso de pagamento em 2023, em renegociação de fornecedores; acordo homologado em juízo.", "tjsp",
           orgao="TJSP — Vara Cível", numero_processo="1004xxx-xx.2023.8.26.0114 (exemplo)",
           status_processo="acordo homologado · 4 parcelas restantes", valor=v(310_000), data="09/2023"),
        _f(C[3], "baixa", f"Ação indenizatória de cliente ({s['cliente_caso']})",
           "Pedido de danos materiais e morais; sentença de improcedência, com recurso do autor.", "tjsp",
           orgao="TJSP — Juizado Especial Cível", numero_processo="0012xxx-xx.2024.8.26.0114 (exemplo)",
           status_processo="improcedente em 1ª instância · recurso do autor", valor=v(45_000), data="04/2024"),
        _f(C[3], "baixa", "Cobrança de aluguel de filial encerrada",
           "Disputa sobre multa rescisória de imóvel; depósito judicial do valor controverso.", "tjsp",
           orgao="TJSP — Vara Cível", status_processo="em instrução · valor depositado", valor=v(67_000), data="06/2025"),
        _f(C[4], "baixa", f"Reclame Aqui: {e['n_ra']} reclamações em 12 meses, nota {e['nota_ra']}",
           f"{e['resp_ra']}% respondidas; principais temas: {s['ra_temas']}. Reputação \"Bom\".", "reclameaqui", data="12 meses"),
        _f(C[4], "baixa", "Procon-SP: 3 registros em 2025, todos atendidos",
           "Sem reclamação fundamentada em aberto no cadastro do Procon.", "procon", data="2025"),
        _f(C[6], "baixa", f"{e['n_prot']} protestos de duplicatas em cartório de {e['cidade']}, já cancelados",
           "Títulos de fornecedores protestados em 2023 e quitados; nenhum protesto ativo na consulta.", "cenprot",
           orgao=f"Tabelionato de Protesto de {e['cidade']}", status_processo="cancelados após pagamento", valor=v(18_000), data="2023"),
        _f(C[7], e["amb_sev"], s["amb_achado"], s["amb_motivo"], "cetesb", orgao="CETESB",
           status_processo=s["amb_status"], data="2026"),
        _f(C[7], "baixa", "Cadastro Técnico Federal (IBAMA) ativo; relatório anual de atividades entregue com atraso em 2024",
           "Pendência regularizada; sem auto de infração nem embargo.", "ibama", orgao="IBAMA", status_processo="regular", data="2024"),
        _f(C[9], "baixa", f"Inquérito sobre licitação municipal ({e['ano_inq']}) cita {e['socios'][0]} como testemunha",
           "Sem indiciamento nem denúncia; caso arquivado para a empresa e os sócios. Registrar no questionário de compliance.",
           "tjsp", sujeito=f"QSA — {e['socios'][0]}", status_processo="arquivado", data=str(e["ano_inq"])),
        _f(C[10], "media", s["reg_achado"], s["reg_motivo"], s["reg_fonte"], orgao=s["reg_org"],
           status_processo=s["reg_status"], data="2026"),
        _f(C[10], "baixa", s["reg2_achado"], s["reg2_motivo"], s["reg_fonte"], orgao=s["reg_org"], status_processo="regular", data="2026"),
        _f(C[11], "baixa", s["rep_achado"], s["rep_motivo"], "imprensa", data=s["rep_ano"]),
        _f(C[12], "baixa", f"{e['socios'][0]}, fundador(a) ({e['idade_fund']} anos), tem outras 2 empresas ativas no mesmo endereço",
           "Uma holding patrimonial (dona do imóvel da sede) e uma administradora de bens. Contratos entre partes relacionadas "
           "(aluguel da sede) precisam ser revistos a preço de mercado.", "jucesp", sujeito=f"QSA — {e['socios'][0]}", data="2026"),
    ]
    if e.get("extra_alta"):
        out.append(_f(C[3], "alta", e["extra_alta"][0], e["extra_alta"][1], "tjsp", orgao="TJSP — Vara Empresarial",
                      numero_processo="1021xxx-xx.2025.8.26.0100 (exemplo)", status_processo="liminar negada · em instrução",
                      valor=v(2_400_000), data="10/2025"))
    r.shuffle(out)
    return out


def _gov(e: dict) -> dict:
    k = e["escala"]
    return {
        "certidoes": {"ok": True, "itens": [
            {"descricao": "Licitantes Inidôneos", "emissor": "TCU", "situacao": "NADA_CONSTA"},
            {"descricao": "Contas julgadas irregulares para fins eleitorais", "emissor": "TCU", "situacao": "NADA_CONSTA"},
            {"descricao": "Condenações cíveis por ato de improbidade administrativa", "emissor": "CNJ", "situacao": "NADA_CONSTA"},
            {"descricao": "Cadastro de Empresas Inidôneas e Suspensas (CEIS)", "emissor": "CGU", "situacao": "NADA_CONSTA"},
            {"descricao": "Cadastro Nacional de Empresas Punidas (CNEP)", "emissor": "CGU", "situacao": "NADA_CONSTA"}]},
        "dd": {"bases": {
            "pgfn": {"ver": "20261006", "rec": {"v": round(486_000 * k), "n": 4, "aj": 1, "de": "2019-05-14",
                                                "s": {"ng": [3, round(452_000 * k)], "cb": [1, round(34_000 * k)]},
                                                "o": {"np": [2, round(301_000 * k)], "pv": [2, round(185_000 * k)]}}},
            "ibama": {"ver": "20261006", "rec": None},
            "mte": {"ver": "2026T2", "rec": None}}},
        "sancoes": {"ceis": [], "cnep": []},
        "contratos": {"count": e["n_contr"], "total": e["contr_total"], "orgaos": e["contr_orgaos"]},
        "peps": [],
    }


SETORES = {
    "pragas": {"prof": "técnicos de aplicação", "trab_pedidos": "horas extras e adicional de insalubridade", "trt": "trt", "trt_nome": "TRT-15",
               "epi": "EPIs (máscaras e luvas) com validade vencida", "clima": "rotas longas, metas de visitas e escala de sábado",
               "insumo": "inseticidas e saneantes", "cliente_caso": "condomínio alega dano em jardim após aplicação",
               "ra_temas": "atraso de visita, reaplicação e cobrança de contrato", "amb_achado": "Licença da CETESB para armazenar saneantes vence em 03/2027, com condicionante pendente",
               "amb_motivo": "Falta concluir a bacia de contenção no depósito de produtos; sem isso a renovação pode atrasar e a operação da filial ficar irregular.",
               "amb_status": "regular com condicionante", "reg_achado": "Vigilância Sanitária: licença de 2 das 5 filiais em renovação",
               "reg_motivo": "Empresas de controle de pragas precisam de licença sanitária e responsável técnico (RDC 622/2022 da ANVISA). Protocolos feitos; acompanhar até a emissão.",
               "reg_fonte": "anvisa", "reg_org": "Vigilância Sanitária municipal / ANVISA", "reg_status": "protocolada, aguardando vistoria",
               "reg2_achado": "Responsável técnico (biólogo) cadastrado no conselho e ART vigente", "reg2_motivo": "Exigência da RDC 622/2022 cumprida nas 5 unidades.",
               "rep_achado": "Matéria regional sobre intoxicação de pets após aplicação em condomínio", "rep_motivo": "Laudo veterinário descartou relação com o produto; a empresa publicou nota e não houve processo.", "rep_ano": "2023"},
    "elevadores": {"prof": "técnicos de manutenção", "trab_pedidos": "periculosidade, sobreaviso e horas de plantão", "trt": "trt2", "trt_nome": "TRT-2",
                   "epi": "cinto de segurança sem inspeção registrada (NR-35)", "clima": "plantões de fim de semana e chamados noturnos",
                   "insumo": "peças e cabos de aço", "cliente_caso": "condomínio cobra danos por elevador parado 9 dias",
                   "ra_temas": "demora no atendimento de chamado e reajuste de contrato",
                   "amb_achado": "Descarte de óleo hidráulico e baterias sem o comprovante de destinação de 2025",
                   "amb_motivo": "A empresa troca óleo e baterias nas manutenções; precisa guardar os manifestos de transporte de resíduos (MTR) para provar o descarte correto.",
                   "amb_status": "regularizando os MTRs do período", "reg_achado": "Relatórios de Inspeção Anual (RIA) de 41 elevadores entregues fora do prazo à Prefeitura",
                   "reg_motivo": "A lei municipal exige o RIA assinado por engenheiro todo ano; atraso gera multa ao condomínio e risco de perder o contrato.",
                   "reg_fonte": "crea", "reg_org": "Prefeitura / CREA-SP", "reg_status": "entregues em atraso, sem multa aplicada",
                   "reg2_achado": "Registro da empresa e de 3 engenheiros no CREA-SP ativo", "reg2_motivo": "ARTs de manutenção emitidas para os contratos ativos.",
                   "rep_achado": "Notícia de acidente em elevador de condomínio atendido pela empresa", "rep_motivo": "O laudo do Instituto de Criminalística apontou uso indevido pelo usuário; sem processo contra a empresa.", "rep_ano": "2022"},
    "seguranca": {"prof": "operadores de monitoramento e técnicos de instalação", "trab_pedidos": "escala 12x36, intervalo e horas extras", "trt": "trt", "trt_nome": "TRT-15",
                  "epi": "falta de pausas registradas para operadores de monitoramento", "clima": "turnos noturnos, metas de instalação e rotatividade",
                  "insumo": "câmeras, alarmes e centrais", "cliente_caso": "empresa cliente cobra prejuízo de furto não detectado",
                  "ra_temas": "fidelidade de contrato, cancelamento e visita técnica",
                  "amb_achado": "Logística reversa de baterias e eletrônicos sem acordo com recicladora homologada",
                  "amb_motivo": "Baterias de alarmes e equipamentos trocados precisam de destinação comprovada; hoje vão para um único sucateiro sem licença conferida.",
                  "amb_status": "contrato com recicladora em negociação", "reg_achado": "Autorização da Polícia Federal para vigilância patrimonial vence em 04/2027",
                  "reg_motivo": "A parte de vigilância depende da autorização da PF (Lei 7.102/83); a renovação exige certidões em dia e curso dos vigilantes.",
                  "reg_fonte": "pf", "reg_org": "Polícia Federal", "reg_status": "vigente, renovação a iniciar",
                  "reg2_achado": "Rádios e transmissores homologados na ANATEL", "reg2_motivo": "Equipamentos de comunicação com selo e licença de estação vigentes.",
                  "rep_achado": "Reportagem sobre falha de monitoramento em furto a loja cliente", "rep_motivo": "A central registrou o alarme; o atraso foi da viatura terceirizada. Caso encerrado com acordo.", "rep_ano": "2024"},
    "laboratorio": {"prof": "técnicos de coleta e de laboratório", "trab_pedidos": "insalubridade em grau máximo e horas extras", "trt": "trt", "trt_nome": "TRT-15",
                    "epi": "falta de registro de entrega de EPIs na coleta domiciliar", "clima": "volume de coletas, plantões e sábados",
                    "insumo": "reagentes e kits diagnósticos", "cliente_caso": "paciente alega erro de resultado de exame",
                    "ra_temas": "atraso de laudo, coleta domiciliar e cobrança de convênio",
                    "amb_achado": "Plano de gerenciamento de resíduos de saúde (PGRSS) desatualizado em 2 unidades de coleta",
                    "amb_motivo": "Resíduos infectantes exigem plano atualizado e contrato de coleta com empresa licenciada; a atualização está em andamento.",
                    "amb_status": "plano em revisão", "reg_achado": "Vigilância Sanitária: notificação por armazenamento de amostras fora da temperatura",
                    "reg_motivo": "Um posto de coleta foi notificado na inspeção de 2025 (RDC 786/2023); a empresa trocou o equipamento e pediu reinspeção.",
                    "reg_fonte": "anvisa", "reg_org": "Vigilância Sanitária municipal / ANVISA", "reg_status": "reinspeção pedida",
                    "reg2_achado": "Acreditação de qualidade laboratorial vigente", "reg2_motivo": "Programa de acreditação renovado em 2025, com controle de qualidade externo em dia.",
                    "rep_achado": "Notícia sobre troca de laudo entre pacientes", "rep_motivo": "Falha de etiquetagem em 2021; a empresa adotou código de barras na coleta. Sem processo em aberto.", "rep_ano": "2021"},
}

EMPRESAS = [
    {"arquivo": "Bremmen_RaioX_20261018_141200", "nome": "Bremmen Serviços Ambientais Ltda. (fictícia)", "cnpj": "12345678000195",
     "atividade": "Controle de pragas urbanas", "setor": "Serviços ambientais", "regiao": "Campinas / SP", "cidade": "Campinas", "seed": 7, "escala": 1.0,
     "socios": ["Ricardo Bremmen (fictício)", "Helena Bremmen (fictícia)"], "s": SETORES["pragas"], "trab_sev": "alta", "amb_sev": "media",
     "n_trab": 23, "nota_glass": "3,4", "n_glass": 112, "n_ra": 61, "nota_ra": "7,8", "resp_ra": 89, "n_prot": 2, "ano_inq": 2019, "idade_fund": 64,
     "n_contr": 7, "contr_total": 2_840_000, "contr_orgaos": [
         {"nome": "Instituto Federal de São Paulo — Campus Campinas (exemplo)", "valor": 1_120_000},
         {"nome": "Embrapa Informática Agropecuária (exemplo)", "valor": 860_000},
         {"nome": "Correios — Diretoria Regional SP Interior (exemplo)", "valor": 540_000},
         {"nome": "Exército — 11ª Brigada (exemplo)", "valor": 320_000}]},
    {"arquivo": "Atena_RaioX_20261016_141200", "nome": "Projeto Atena — Elevadores Atena Ltda. (fictícia)", "cnpj": "23456789000106",
     "atividade": "Manutenção e modernização de elevadores", "setor": "Manutenção predial", "regiao": "São Paulo / SP", "cidade": "São Paulo", "seed": 11, "escala": 1.6,
     "socios": ["Marcos Atena (fictício)", "Paulo Atena (fictício)"], "s": SETORES["elevadores"], "trab_sev": "media", "amb_sev": "baixa",
     "n_trab": 14, "nota_glass": "3,7", "n_glass": 64, "n_ra": 38, "nota_ra": "8,1", "resp_ra": 94, "n_prot": 1, "ano_inq": 2018, "idade_fund": 67,
     "n_contr": 4, "contr_total": 1_960_000, "contr_orgaos": [
         {"nome": "Tribunal Regional Federal da 3ª Região (exemplo)", "valor": 1_240_000},
         {"nome": "Receita Federal — Superintendência SP (exemplo)", "valor": 720_000}]},
    {"arquivo": "Hermes_RaioX_20261003_141200", "nome": "Projeto Hermes — Hermes Segurança Eletrônica Ltda. (fictícia)", "cnpj": "34567890000117",
     "atividade": "Segurança eletrônica, monitoramento e vigilância", "setor": "Segurança", "regiao": "Sorocaba / SP", "cidade": "Sorocaba", "seed": 5, "escala": 1.3,
     "socios": ["André Hermes (fictício)", "Luíza Hermes (fictícia)"], "s": SETORES["seguranca"], "trab_sev": "alta", "amb_sev": "baixa",
     "n_trab": 31, "nota_glass": "3,1", "n_glass": 158, "n_ra": 94, "nota_ra": "7,2", "resp_ra": 86, "n_prot": 3, "ano_inq": 2020, "idade_fund": 61,
     "n_contr": 9, "contr_total": 4_380_000, "contr_orgaos": [
         {"nome": "Universidade Federal de São Carlos — Campus Sorocaba (exemplo)", "valor": 1_980_000},
         {"nome": "INSS — Gerência Executiva Sorocaba (exemplo)", "valor": 1_210_000},
         {"nome": "Justiça Federal — Subseção Sorocaba (exemplo)", "valor": 790_000},
         {"nome": "Banco do Brasil — agências regionais (exemplo)", "valor": 400_000}],
     "extra_alta": ("Ação de ex-sócio minoritário pedindo apuração de haveres",
                    "Ex-sócio que saiu em 2024 contesta o valor pago pelas cotas; o pedido pode virar passivo relevante e travar a "
                    "assinatura se não houver acordo ou garantia no contrato de compra.")},
    {"arquivo": "Zeus_RaioX_20261014_141200", "nome": "Projeto Zeus — Laboratório Zeus de Análises Clínicas Ltda. (fictícia)", "cnpj": "45678901000128",
     "atividade": "Laboratório de análises clínicas", "setor": "Saúde", "regiao": "Ribeirão Preto / SP", "cidade": "Ribeirão Preto", "seed": 3, "escala": 1.8,
     "socios": ["Dra. Cecília Zeus (fictícia)", "Dr. Roberto Zeus (fictício)"], "s": SETORES["laboratorio"], "trab_sev": "media", "amb_sev": "media",
     "n_trab": 12, "nota_glass": "3,9", "n_glass": 87, "n_ra": 72, "nota_ra": "8,4", "resp_ra": 97, "n_prot": 1, "ano_inq": 2017, "idade_fund": 69,
     "n_contr": 3, "contr_total": 1_150_000, "contr_orgaos": [
         {"nome": "Hospital das Clínicas — convênio de exames (exemplo)", "valor": 820_000},
         {"nome": "Universidade de São Paulo — Campus Ribeirão Preto (exemplo)", "valor": 330_000}]},
]


def _manter_data(arquivo_base: str):
    """Data dos arquivos de antes (o Histórico usa a data do arquivo para ordenar)."""
    for p in (DATA / "_antes_relatorios_completos" / (arquivo_base + ".pdf"), OUT / (arquivo_base + ".pdf"),
              OUT / (arquivo_base + ".json")):
        if p.exists():
            return p.stat().st_mtime
    return None


def _aplicar_data(arquivo_base: str, mt) -> None:
    if mt is None:
        return
    for p in OUT.glob(arquivo_base + ".*"):
        os.utime(p, (mt, mt))


def raiox(e: dict) -> dict:
    cnpj_fmt = peers.format_cnpj(e["cnpj"])
    raw = {"target": {"razao_social": e["nome"], "cnpj": cnpj_fmt, "atividade": e["atividade"], "situacao": "Ativa",
                      "regiao": e["regiao"], "setor": e["setor"], "socios": e["socios"]},
           "resumo_risco": None, "confidence": "alta", "findings": _achados(e)}
    d = legal.parse_legal(json.dumps(raw, ensure_ascii=False), "", cnpj_fmt)
    alta = d["counts"]["alta"]
    d["resumo_risco"] = (("Há um ponto de risco alto que precisa estar resolvido ou coberto no contrato antes da assinatura. " if alta else
                          "Nenhum achado crítico (sanções, recuperação judicial ou processo criminal). ")
                         + "Os passivos trabalhista e fiscal são recorrentes e devem ser provisionados, com escrow ou retenção de parte do "
                           "preço até a due diligence jurídica formal confirmar os valores. As pendências regulatórias e ambientais são "
                           "operacionais e têm prazo para resolver.")
    data_rel = e["arquivo"].split("_")[-2]
    date = f"{data_rel[6:]}/{data_rel[4:6]}/{data_rel[:4]}"
    md = legal._build_md(d, cnpj_fmt, date) + "\n\n" + legal._gov_md(_gov(e))
    base, stamp = e["arquivo"].rsplit("_", 2)[0], "_".join(e["arquivo"].rsplit("_", 2)[1:])
    mt = _manter_data(e["arquivo"])
    build_report(e["nome"], date, md, base, stamp, eyebrow="Raio-X Jurídico",
                 subtitle="Due diligence de passivos e riscos · fontes públicas", kind="raiox",
                 extra_meta={"uf": "SP", "setor_alvo": e["setor"], "veredito_risco": d["veredito"], "cnpj": e["cnpj"]})
    _aplicar_data(e["arquivo"], mt)
    return d


# ------------------------------------------------------------------ Transações
# país de cada empresa-exemplo de fora do Brasil (as demais são brasileiras)
PAIS_DE = {
    "Pest Control Norte": "Estados Unidos", "Plagas Sur": "Chile", "Guardian Pests": "Estados Unidos",
    "Control de Plagas Andes": "Peru", "Pacific Pest": "Estados Unidos", "Exterminio Mex": "México", "Bugs Away": "Canadá",
    "Rocky Pest": "Estados Unidos", "Sanidad Ambiental": "Colômbia", "Great Lakes Pest": "Canadá", "Prairie Hygiene": "Estados Unidos",
    "Hygiene Euro": "Alemanha", "Nuisibles Ouest": "França", "PestAway UK": "Reino Unido", "Plagas Ibérica": "Espanha",
    "Disinfestazione Nord": "Itália", "Ongedierte Holland": "Holanda", "Pragas Lusas": "Portugal", "Schädling Süd": "Alemanha",
    "Nordic Pest": "Suécia", "Hygiène Plus": "França", "Pest Shield Europe": "Reino Unido",
    "Upward Elevators": "Estados Unidos", "Ascensores Andinos": "Chile", "Maple Lift": "Canadá", "Elevadores del Pacífico": "Peru",
    "Lone Star Elevator": "Estados Unidos", "Ascensores Mexicanos": "México", "Great Plains Lift": "Estados Unidos",
    "Ascensores Río": "Argentina", "Skyline Elevator": "Estados Unidos", "Coastal Lift": "Estados Unidos",
    "Elevator Midwest": "Estados Unidos", "Aufzug Nord": "Alemanha", "Ascenseurs Lyon": "França", "Lift Britannia": "Reino Unido",
    "Ascensores Ibéricos": "Espanha", "Ascensori Milano": "Itália", "Liften Benelux": "Holanda", "Elevadores Lusos": "Portugal",
    "Hiss Norden": "Suécia", "Aufzug Bayern": "Alemanha", "Ascenseurs Paris": "França", "Euro Lift Services": "Reino Unido",
}
ASSESSORES = ["Assessoria Alfa (exemplo)", "Banco Beta (exemplo)", "Boutique Gama (exemplo)", "Consultoria Delta (exemplo)",
              "Banco Épsilon (exemplo)", "Assessoria Zeta (exemplo)"]
COMPRADORES = ["Consolidador A (exemplo)", "Fundo B (exemplo)", "Grupo C (exemplo)", "Estratégico Internacional D (exemplo)",
               "Plataforma E (exemplo)", "Fundo F (exemplo)", "Grupo G (exemplo)", "Family office H (exemplo)"]
FONTES = ["Imprensa", "Release do comprador", "Fato relevante", "Relatório anual"]


def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower().replace(" (exemplo)", "")).strip("-")


def _transacoes(nomes: list[str], atividade: str, seed: int, faixa_eb: dict, ate: tuple[int, int]) -> list[dict]:
    """Transações fictícias; `ate` = (ano, mês) do relatório (nenhuma depois dele)."""
    r = random.Random(seed)
    out = []
    for nome in nomes:
        pais = PAIS_DE.get(nome.replace(" (exemplo)", ""), "Brasil")
        grupo = peers._region(pais)
        lo, hi = faixa_eb[grupo]
        mult_eb = round(r.uniform(lo, hi), 1)
        eb = r.choice([2, 3, 4, 5, 6, 8, 11, 15, 22, 35] if grupo == "Brasil" else [3, 4, 6, 8, 11, 15, 22, 35, 60, 90]) * 1e6
        margem = r.uniform(0.11, 0.24)
        rev = eb / margem
        ev = eb * mult_eb
        moeda, cot = {"Brasil": ("R$", 1.0), "Américas": ("US$", 5.4)}.get(grupo, ("€", 5.9))
        if pais == "Reino Unido":
            moeda, cot = "£", 6.9
        orig = ev / cot
        orig_txt = f"{moeda} {orig / 1e6:,.0f} mi".replace(",", ".") if orig < 1e9 else f"{moeda} {orig / 1e9:,.2f} bi".replace(".", ",")
        tem_mult = r.random() > 0.12                      # nem toda transação divulga o múltiplo
        ano = r.choice([2021, 2022, 2023, 2023, 2024, 2024, 2025, 2025, 2026])
        mes = r.randint(1, ate[1] - 1 if ano == ate[0] else 12)
        vend = r.choice(ASSESSORES) if r.random() > 0.25 else ""
        comp = r.choice([a for a in ASSESSORES if a != vend]) if r.random() > 0.5 else ""
        out.append({"date": f"{mes:02d}/{ano}", "target_name": nome, "activity": atividade, "acquirer": r.choice(COMPRADORES),
                    "country": pais, "stake_pct": r.choice([100, 100, 100, 80, 70, 60, 51]),
                    "ev_brl": round(ev), "ev_original": orig_txt if grupo != "Brasil" else "",
                    "revenue_brl": round(rev) if tem_mult else None, "ebitda_brl": round(eb) if tem_mult else None,
                    "ev_revenue": None, "ev_ebitda": None, "advisor_sell": vend, "advisor_buy": comp,
                    "source_name": r.choice(FONTES), "source_url": f"https://exemplo.invalid/{_slug(nome)}"})
    out.sort(key=lambda t: (t["date"][3:], t["date"][:2]), reverse=True)
    return out


TX = [
    {"arquivo": "Transacoes_Bremmen_20261017_141200", "sim": True, "seed": 21,
     "target": {"razao_social": "Bremmen Serviços Ambientais Ltda. (fictícia)", "atividade": "Controle de pragas urbanas", "setor": "Serviços",
                "regiao": "Campinas / SP", "cnpj": "12.345.678/0001-95"},
     "receita": 38_400_000, "ebitda": 7_200_000, "atividade": "Controle de pragas e higienização",
     "nomes": ["Dedetiza Sul (exemplo)", "Controle Verde (exemplo)", "Protege Pragas (exemplo)", "Sanear Interior (exemplo)",
               "Higiene Total (exemplo)", "Pragas Zero (exemplo)", "Imuniza Norte (exemplo)", "Ambiental Serra (exemplo)",
               "Expurgo Litoral (exemplo)", "Bio Controle (exemplo)", "Saúde Ambiental Centro (exemplo)", "Desinset Minas (exemplo)",
               "Limpa Praga Nordeste (exemplo)", "Proteção Urbana (exemplo)", "Pest Control Norte (exemplo)", "Plagas Sur (exemplo)",
               "Guardian Pests (exemplo)", "Control de Plagas Andes (exemplo)", "Pacific Pest (exemplo)", "Exterminio Mex (exemplo)",
               "Bugs Away (exemplo)", "Rocky Pest (exemplo)", "Sanidad Ambiental (exemplo)", "Great Lakes Pest (exemplo)",
               "Prairie Hygiene (exemplo)", "Hygiene Euro (exemplo)", "Nuisibles Ouest (exemplo)", "PestAway UK (exemplo)",
               "Plagas Ibérica (exemplo)", "Disinfestazione Nord (exemplo)", "Ongedierte Holland (exemplo)", "Pragas Lusas (exemplo)",
               "Schädling Süd (exemplo)", "Nordic Pest (exemplo)", "Hygiène Plus (exemplo)", "Pest Shield Europe (exemplo)"],
     "faixa": {"Brasil": (4.2, 8.1), "Américas": (8.2, 12.6), "Europa": (7.4, 11.2)},
     "market": None},
    {"arquivo": "Transacoes_fictícia_20261018_141200", "sim": False, "seed": 22, "mesmo_de": 0,
     "target": {"razao_social": "Bremmen Serviços (fictícia)", "atividade": "Controle de pragas urbanas", "setor": "Serviços",
                "regiao": "Campinas / SP", "cnpj": "12.345.678/0001-95"},
     "receita": 38_400_000, "ebitda": 7_200_000},
    {"arquivo": "Transacoes_Atena_20261015_141200", "sim": False, "seed": 31,
     "target": {"razao_social": "Projeto Atena — Elevadores Atena Ltda. (fictícia)", "atividade": "Manutenção e modernização de elevadores",
                "setor": "Manutenção predial", "regiao": "São Paulo / SP", "cnpj": "23.456.789/0001-06"},
     "receita": 64_000_000, "ebitda": 12_800_000, "atividade": "Manutenção e modernização de elevadores",
     "nomes": ["Elevar Serviços (exemplo)", "Vertical Manutenção (exemplo)", "Ascensor Paulista (exemplo)", "Lift Sul (exemplo)",
               "Elevadores Centro-Oeste (exemplo)", "Sobe e Desce Técnica (exemplo)", "Moderniza Elevadores (exemplo)", "Torre Manutenção (exemplo)",
               "Elevadores Minas (exemplo)", "Escada Rolante Brasil (exemplo)", "Atlântico Elevadores (exemplo)", "Prime Lift (exemplo)",
               "Elevadores Nordeste (exemplo)", "Vertical Rio (exemplo)", "Upward Elevators (exemplo)", "Ascensores Andinos (exemplo)",
               "Maple Lift (exemplo)", "Elevadores del Pacífico (exemplo)", "Lone Star Elevator (exemplo)", "Ascensores Mexicanos (exemplo)",
               "Great Plains Lift (exemplo)", "Ascensores Río (exemplo)", "Skyline Elevator (exemplo)", "Coastal Lift (exemplo)",
               "Elevator Midwest (exemplo)", "Aufzug Nord (exemplo)", "Ascenseurs Lyon (exemplo)", "Lift Britannia (exemplo)",
               "Ascensores Ibéricos (exemplo)", "Ascensori Milano (exemplo)", "Liften Benelux (exemplo)", "Elevadores Lusos (exemplo)",
               "Hiss Norden (exemplo)", "Aufzug Bayern (exemplo)", "Ascenseurs Paris (exemplo)", "Euro Lift Services (exemplo)"],
     "faixa": {"Brasil": (5.0, 8.6), "Américas": (9.0, 13.4), "Europa": (8.6, 12.8)},
     "market": {"rows": [
         {"nome": "Elevadores Listada A (exemplo)", "tickers": ["EXLA3"], "ano": 2025, "receita": 3_100_000_000.0, "ebitda": 520_000_000.0,
          "mcap": 4_300_000_000.0, "ev": 5_100_000_000.0, "ev_ebitda": 9.8, "ev_receita": 1.6},
         {"nome": "Facilities Listada B (exemplo)", "tickers": ["EXMB3"], "ano": 2025, "receita": 1_800_000_000.0, "ebitda": 250_000_000.0,
          "mcap": 1_700_000_000.0, "ev": 2_150_000_000.0, "ev_ebitda": 8.6, "ev_receita": 1.2},
         {"nome": "Engenharia de Manutenção Listada C (exemplo)", "tickers": ["EXMC3"], "ano": 2025, "receita": 2_600_000_000.0,
          "ebitda": 330_000_000.0, "mcap": 2_400_000_000.0, "ev": 3_050_000_000.0, "ev_ebitda": 9.2, "ev_receita": 1.2}],
         "ev_ebitda": {"median": 9.2}, "ev_receita": {"median": 1.2}, "cotacao": "24/10/2026",
         "damodaran": {"name": "Machinery", "data": "2026-01", "ev_ebitda_em": 10.4, "ev_receita_em": 1.5, "ev_ebitda_us": 15.1,
                       "ev_receita_us": 2.6, "ev_ebitda_eu": 12.2, "ev_receita_eu": 1.8}}},
]


def transacoes(t: dict, sim: dict, base_tx: dict | None = None) -> dict:
    if base_tx is not None:                                 # mesma pesquisa da Bremmen, outro nome no Histórico
        txs_raw, market = base_tx["raw"], base_tx["market"]
    else:
        d8 = t["arquivo"].split("_")[-2]
        txs_raw = _transacoes(t["nomes"], t["atividade"], t["seed"], t["faixa"], (int(d8[:4]), int(d8[4:6])))
        market = t["market"] if t["market"] is not None else sim["peers"].get("market")
    txs = [peers._enrich(x) for x in txs_raw]
    summ = peers._summarize(txs, t["receita"], t["ebitda"])
    data_rel = t["arquivo"].split("_")[-2]
    date = f"{data_rel[6:]}/{data_rel[4:6]}/{data_rel[:4]}"
    notas = ("Transações e empresas são fictícias (demonstração). Na versão real, cada linha vem com o link da fonte; os múltiplos "
             "não divulgados ficam em branco e não entram nas medianas.")
    md = peers._build_md(t["target"], txs, summ, date, t["receita"], t["ebitda"], "alta", notas, market)
    base, stamp = t["arquivo"].rsplit("_", 2)[0], "_".join(t["arquivo"].rsplit("_", 2)[1:])
    mt = _manter_data(t["arquivo"])
    build_report(t["target"]["razao_social"], date, md, base, stamp, eyebrow="Transações Comparáveis",
                 subtitle="Valuation por múltiplos precedentes · BRL", kind="transacoes",
                 extra_meta={"uf": "SP", "setor_alvo": t["target"].get("setor", ""), "receita_alvo": t["receita"],
                             "ebitda_alvo": t["ebitda"], "cnpj": re.sub(r"\D", "", t["target"]["cnpj"])})
    _aplicar_data(t["arquivo"], mt)
    return {"raw": txs_raw, "market": market, "txs": txs, "summ": summ}


# ------------------------------------------------------------------ Q&A
QA_ITENS = {
    "Transação": [
        "Qual é o perímetro exato da venda: as 5 filiais e a marca entram, e o imóvel da sede (da holding dos sócios) fica fora?",
        "Os sócios aceitam parte do preço em earn-out ligado ao EBITDA de 2027 e 2028? Qual a expectativa de valor de cada um?",
        "Existe alguma proposta ou conversa em andamento com outro comprador ou fundo nos últimos 12 meses?",
        "Os dois sócios pretendem ficar na operação depois da venda? Por quanto tempo e em que função?",
        "Há acordo de sócios, opção de compra ou direito de preferência que precise ser renunciado para a venda?"],
    "Estratégia e posicionamento": [
        "Quais são os 3 principais concorrentes em Campinas e região e onde a empresa ganha e perde contratos para eles?",
        "Qual o plano para as cidades onde ainda não há filial (Piracicaba, Jundiaí, Sorocaba)? Há estudo de abertura?",
        "Por que a receita de contratos residenciais caiu 6% em 2025 enquanto a de condomínios cresceu 18%?"],
    "Comercial": [
        "Enviar a carteira de contratos ativos com cliente, início, vencimento, valor mensal, reajuste e cláusula de saída.",
        "Qual a taxa de renovação de contratos recorrentes em 2024 e 2025, por segmento (condomínio, indústria, varejo, residencial)?",
        "Os 10 maiores clientes somam quanto da receita? Algum deles tem contrato vencendo nos próximos 12 meses?",
        "Como é formado o preço de um contrato de condomínio (visitas por mês, área, produto)? Enviar a tabela vigente.",
        "Qual o custo de aquisição de um cliente novo e quanto tempo leva para ele se pagar?",
        "Quanto da receita vem de licitações públicas e quais contratos públicos vencem até 2027?"],
    "Operacional": [
        "Quantos técnicos de campo há por filial e qual a média de visitas por técnico por dia?",
        "Enviar o histórico de consumo de inseticidas e saneantes por ano e os 5 maiores fornecedores com prazo e preço.",
        "Como é feito o roteamento das visitas? Existe sistema de roteirização ou é manual por supervisor?",
        "Qual a taxa de reaplicação (retorno sem custo ao cliente) em 2025 e como ela evoluiu?",
        "A frota é própria ou alugada? Enviar a lista de veículos com ano, quilometragem e contratos de locação."],
    "Pessoas e gestão": [
        "Enviar o organograma com nomes, cargos, salário e tempo de casa da liderança e dos supervisores.",
        "Qual a rotatividade anual de técnicos de campo em 2024 e 2025? Quais as causas mais comuns de saída?",
        "Quem cuida hoje do comercial, financeiro e operação além dos sócios? Há pessoas-chave sem substituto?",
        "Existe plano de bônus, participação nos lucros ou promessa de participação societária a algum funcionário?"],
    "Financeiro": [
        "Enviar DRE mensal de 2023 a 2026 (até o último mês fechado) e o orçamento de 2026.",
        "Abrir o EBITDA de 2025 por filial e por segmento de cliente.",
        "Quais ajustes de EBITDA o vendedor propõe (despesas pessoais, não recorrentes) e com quais comprovantes?",
        "Enviar o aging de contas a receber e a inadimplência por segmento nos últimos 24 meses.",
        "Qual o capital de giro normal do negócio (média de 12 meses) e como ele varia no ano?",
        "Enviar a posição de dívida bancária, leasing e parcelamentos com taxa, prazo e garantias.",
        "Quanto foi investido em frota, equipamentos e sistemas nos últimos 3 anos e qual o plano para os próximos 2?"],
    "Fiscal e tributário": [
        "Enviar o detalhe das inscrições em dívida ativa da União e do parcelamento (saldo, parcelas, garantias).",
        "Qual o regime tributário de cada empresa do grupo e houve mudança nos últimos 5 anos?",
        "Há autos de infração de ICMS ou ISS em discussão? Enviar as defesas e o parecer do assessor tributário.",
        "Existe planejamento tributário ou uso de créditos que possa ser questionado pelo fisco?"],
    "Jurídico e regulatório": [
        "Enviar a lista de processos trabalhistas com pedido, valor, fase e chance de perda segundo o advogado.",
        "Enviar o TAC assinado com o MPT e as evidências de cumprimento até agora.",
        "Enviar as licenças sanitárias das 5 filiais, a licença da CETESB e os protocolos de renovação.",
        "Há contratos com partes relacionadas (aluguel da sede, prestação de serviços entre empresas dos sócios)? Enviar os contratos.",
        "Os contratos com clientes têm cláusula de mudança de controle que permita rescisão em caso de venda?"],
    "Tecnologia e sistemas": [
        "Quais sistemas a empresa usa para ERP, agenda de visitas, ordens de serviço e CRM? São licenciados ou próprios?",
        "Os relatórios de visita e os certificados de execução são digitais? Há histórico consultável por cliente?",
        "Existe política de backup e de proteção de dados pessoais de clientes (LGPD)? Quem é o encarregado?"],
    "ESG": [
        "Como é feita a destinação de embalagens de produtos químicos? Enviar os comprovantes de 2025.",
        "Houve acidente de trabalho com afastamento nos últimos 3 anos? Enviar a CAT e as ações tomadas.",
        "A empresa usa produtos de menor toxicidade ou métodos de controle integrado como diferencial comercial?"],
}


def qa_bremmen() -> int:
    alvo = next(iter(sorted(OUT.glob("QA_Projeto_Bremmen_*.xlsx"))), None)
    if not alvo:
        return 0
    itens = [{"topico": t, "item": q} for t, qs in QA_ITENS.items() for q in qs]
    itens = qa.clean_items(itens)
    mt = alvo.stat().st_mtime
    qa.write_xlsx(itens, "Projeto Bremmen", str(alvo), _dt.date.fromtimestamp(mt))   # "emitido em" = data do arquivo
    os.utime(alvo, (mt, mt))
    return len(itens)


# ------------------------------------------------------------------ main
def main() -> None:
    sim = json.loads(SIM_PATH.read_text(encoding="utf-8"))
    sim["legal_todos"], sim["peers_todos"] = {}, {}
    for e in EMPRESAS:
        d = raiox(e)
        print(f"Raio-X {e['arquivo']}: {d['counts']['total']} achados ({d['counts']['alta']} alta, {d['counts']['media']} média)")
        leve = {"target": d["target"], "veredito_label": d["veredito_label"], "resumo_risco": d["resumo_risco"],
                "counts": d["counts"], "matrix": d["matrix"], "findings": d["findings"], "veredito": d["veredito"],
                "confidence": d["confidence"]}
        sim["legal_todos"][e["cnpj"]] = {"data": leve, "arquivo": e["arquivo"] + ".pdf"}
        if e["arquivo"].startswith("Bremmen"):
            sim["legal"] = leve
    feitos = []
    for t in TX:
        base_tx = feitos[t["mesmo_de"]] if "mesmo_de" in t else None
        r = transacoes(t, sim, base_tx)
        feitos.append(r)
        print(f"Transações {t['arquivo']}: {len(r['txs'])} transações")
        dados = {"confidence": "alta", "target": t["target"], "summary": r["summ"], "transactions": r["txs"],
                 "market": r["market"], "advisors": peers._advisors(r["txs"])}
        if "mesmo_de" not in t:
            sim["peers_todos"][re.sub(r"\D", "", t["target"]["cnpj"])] = {"data": dados, "arquivo": t["arquivo"] + ".pdf"}
        if t.get("sim"):
            sim["peers"] = dados
    sim["qa_n"] = qa_bremmen()
    print(f"Q&A da Bremmen: {sim['qa_n']} perguntas")
    SIM_PATH.write_text(json.dumps(sim, ensure_ascii=False, indent=1), encoding="utf-8")
    print("Pronto.")


if __name__ == "__main__":
    main()
