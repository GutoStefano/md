# -*- coding: utf-8 -*-
"""Gera os arquivos de EXEMPLO do assistente de primeira execução (empresa fictícia):
  assets/sample/CIM_Projeto_Bremmen_EXEMPLO.pdf      (memorando de informações, ~8 páginas)
  assets/sample/Modelo_Financeiro_Bremmen_EXEMPLO.xlsx (DRE, clientes e capex)
Tudo é fictício e marcado como tal. Rode de novo se mudar o conteúdo."""
import subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "assets" / "sample"
OUT.mkdir(parents=True, exist_ok=True)

YEARS = [2021, 2022, 2023, 2024, 2025]
REV = [22.1, 26.0, 30.4, 34.1, 38.4]
COGS = [13.6, 15.8, 18.4, 20.4, 22.7]
GROSS = [round(r - c, 1) for r, c in zip(REV, COGS)]
OPEX = [4.9, 5.8, 6.6, 7.4, 8.5]          # lucro bruto − EBITDA (o resumo do CIM diz EBITDA de R$ 7,2 mi em 2025)
EBITDA = [round(g - o, 1) for g, o in zip(GROSS, OPEX)]
ADJ = [0.2, 0.2, 0.1, 0.2, 0.0]
DA = [0.5, 0.6, 0.7, 0.8, 0.9]
FIN = [0.3, 0.3, 0.2, 0.2, 0.1]
TAX = [0.7, 0.9, 1.2, 1.3, 1.5]
NI = [round(e - d - f - t, 1) for e, d, f, t in zip(EBITDA, DA, FIN, TAX)]
CAPEX = [0.5, 0.5, 0.6, 0.7, 0.8]

fmt = lambda v: f"{v:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
pct = lambda a, b: f"{100 * a / b:.1f}%".replace(".", ",")

rows = [("Receita líquida", REV), ("Custo dos serviços", COGS), ("Lucro bruto", GROSS), ("Despesas operacionais", OPEX),
        ("EBITDA reportado", EBITDA), ("Ajustes não recorrentes", ADJ),
        ("EBITDA ajustado", [round(e + a, 1) for e, a in zip(EBITDA, ADJ)]), ("Depreciação e amortização", DA),
        ("Resultado financeiro", FIN), ("IR/CSLL", TAX), ("Lucro líquido", NI), ("Capex", CAPEX)]
tbl = "".join(f"<tr><td>{n}</td>" + "".join(f"<td>{fmt(v)}</td>" for v in vals) + "</tr>" for n, vals in rows)
marg = "".join(f"<td>{pct(e, r)}</td>" for e, r in zip(EBITDA, REV))

HTML = f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><style>
@page {{ size:A4; margin:18mm 16mm 18mm 16mm;
  @bottom-left {{ content:"Projeto Bremmen · Memorando de Informações · DOCUMENTO FICTÍCIO PARA DEMONSTRAÇÃO"; font:8pt Segoe UI; color:#8a8a8a; }}
  @bottom-right {{ content:counter(page); font:8pt Segoe UI; color:#8a8a8a; }} }}
body{{ font:10.5pt/1.55 'Segoe UI',Arial,sans-serif; color:#1d2730; }}
h1{{ font-size:26pt; margin:0 0 6px; color:#13322a; }} h2{{ font-size:15pt; color:#13322a; border-bottom:2px solid #2e6b4f; padding-bottom:4px; margin:22px 0 10px; page-break-after:avoid; }}
.cover{{ height:240mm; display:flex; flex-direction:column; justify-content:center; page-break-after:always; }}
.tag{{ display:inline-block; background:#fbe9d0; color:#7a4b10; padding:4px 10px; border-radius:4px; font-weight:600; font-size:9pt; }}
table{{ width:100%; border-collapse:collapse; margin:8px 0 12px; font-size:9.5pt; }} th,td{{ border-bottom:1px solid #d9e1dd; padding:5px 6px; text-align:right; }}
th{{ background:#13322a; color:#fff; }} td:first-child, th:first-child{{ text-align:left; }} .pb{{ page-break-before:always; }}
.box{{ background:#f1f5f3; border-left:3px solid #2e6b4f; padding:8px 12px; margin:10px 0; }}
</style></head><body>
<div class="cover"><span class="tag">DOCUMENTO FICTÍCIO · USO EXCLUSIVO PARA DEMONSTRAÇÃO DO MERGEDESK</span>
<h1>Projeto Bremmen</h1><p style="font-size:14pt;margin:0">Memorando de Informações Confidenciais</p>
<p style="color:#5b6b73">Bremmen Serviços Ambientais Ltda. (empresa fictícia) · Campinas/SP · Outubro de 2026</p>
<p style="margin-top:40px;color:#5b6b73;font-size:9pt">Este memorando foi criado para demonstrar o MergeDesk. Empresa, pessoas, clientes e números são fictícios. Qualquer semelhança com empresas reais é coincidência.</p></div>

<h2>1. Sumário da oportunidade</h2>
<p>A Bremmen é uma empresa de <b>controle integrado de pragas urbanas</b> fundada em 2003 em Campinas/SP, com atuação em 38 municípios do interior paulista. Atende cerca de <b>1.900 clientes ativos</b> — condomínios, indústrias de alimentos, varejo, hotelaria e saúde — por meio de contratos mensais de manutenção preventiva.</p>
<p>Em 2025, a empresa faturou <b>R$ 38,4 milhões</b> de receita líquida, com <b>EBITDA de R$ 7,2 milhões (margem de 18,8%)</b> e crescimento médio de 14,7% ao ano desde 2021. A operação é asset-light (capex de cerca de 2% da receita) e tem caixa líquido positivo.</p>
<div class="box">A fundadora e única sócia busca a venda de 100% das quotas, com disposição para uma transição de 12 a 24 meses.</div>

<h2>2. Histórico</h2>
<p>Fundada por Marta Bremmen (nome fictício), bióloga, a empresa começou atendendo condomínios em Campinas. Em 2011 passou a atender indústrias de alimentos que exigem laudos para auditorias (BRC, FSSC 22000, SIF), segmento que hoje responde por 28% da receita. Em 2019 implantou ERP e um aplicativo de campo com checklist, fotos e assinatura digital.</p>

<h2>3. Serviços</h2>
<table><tr><th>Linha de serviço</th><th>% da receita 2025</th><th>Modelo</th></tr>
<tr><td>Controle integrado de pragas (contratos mensais)</td><td>62%</td><td>Recorrente</td></tr>
<tr><td>Programas para indústria de alimentos (laudos e auditorias)</td><td>21%</td><td>Recorrente</td></tr>
<tr><td>Serviços pontuais (caixas d'água, sanitização, vetores)</td><td>12%</td><td>Pontual</td></tr>
<tr><td>Consultoria e laudos técnicos</td><td>5%</td><td>Pontual</td></tr></table>
<p>Cerca de <b>78% da receita é recorrente</b>, com contratos de 12 a 36 meses, reajuste anual pelo IPCA/IGP-M e multa rescisória em 70% dos contratos.</p>

<h2 class="pb">4. Clientes</h2>
<p>Base de ~1.900 clientes ativos, ticket médio mensal de R$ 1,7 mil e tempo médio de relacionamento de 5,4 anos. Churn anual estimado em 9%.</p>
<table><tr><th>Segmento</th><th>% da receita</th></tr><tr><td>Condomínios</td><td>36%</td></tr><tr><td>Indústria de alimentos</td><td>28%</td></tr><tr><td>Varejo</td><td>22%</td></tr><tr><td>Hotelaria e saúde</td><td>14%</td></tr></table>
<p><b>Concentração:</b> o maior cliente representa 6% da receita; os 10 maiores, 34%; os 50 maiores, 58%. Nenhum cliente acima de 10%.</p>

<h2>5. Operações e equipe</h2>
<p>120 técnicos próprios, 38 veículos (14 em leasing) e central de agendamento com 9 atendentes. Cerca de 14 mil visitas por mês, 6,2 visitas por técnico por dia e retrabalho abaixo de 3%. Quadro total de ~165 colaboradores; turnover de campo de ~22% ao ano.</p>
<p>Liderança: fundadora e CEO (22 anos de empresa), diretor operacional (14 anos), gerente comercial (9 anos) e gerente financeira (6 anos). 4 responsáveis técnicos registrados (CRQ/CRBio).</p>
<p><b>Fornecedores:</b> 3 distribuidores de saneantes respondem por ~70% das compras, com contratos de preço indexado e prazo de 45 dias.</p>

<h2>6. Mercado</h2>
<p>O mercado brasileiro de controle de pragas urbanas é estimado (para fins desta demonstração) entre R$ 10 e R$ 12 bilhões por ano, crescendo 9% a 11% ao ano, com milhares de operadores regionais e três redes nacionais que somam cerca de 25% de participação. A regulação sanitária (licença municipal, responsável técnico, produtos registrados na Anvisa) favorece operadores formais.</p>

<h2 class="pb">7. Informações financeiras (R$ milhões)</h2>
<table><tr><th>R$ mi</th>{"".join(f"<th>{y}</th>" for y in YEARS)}</tr>{tbl}<tr><td>Margem EBITDA</td>{marg}</tr></table>
<p>Ajustes não recorrentes referem-se a rescisões de 2021–2024 e à implantação do ERP. Dívida bruta de R$ 2,0 milhões (leasing de veículos) e caixa de R$ 3,2 milhões ao fim de 2025 (caixa líquido de R$ 1,2 milhão). Prazo médio de recebimento de 28 dias.</p>

<h2>8. Riscos conhecidos</h2>
<ul><li>Concentração dos 10 maiores contratos (34% da receita).</li><li>Dependência da fundadora no relacionamento com grandes contas.</li>
<li>Reclamações trabalhistas típicas de equipes de campo (horas extras, insalubridade).</li><li>Repasse de inflação de insumos com defasagem de 3 a 6 meses.</li></ul>

<h2>9. Processo</h2>
<p>A venda é conduzida por assessor exclusivo (fictício). Propostas indicativas não vinculantes são esperadas em até 30 dias após o recebimento deste memorando.</p>
</body></html>"""

with tempfile.TemporaryDirectory() as td:
    html = Path(td) / "cim.html"
    html.write_text(HTML, encoding="utf-8")
    from app.report import _render_pdf  # mesma rotina de PDF dos relatórios do app (Edge headless)
    pdf = OUT / "CIM_Projeto_Bremmen_EXEMPLO.pdf"
    if not _render_pdf(html, pdf):
        raise SystemExit("falha ao gerar o PDF")
    print("pdf", pdf.stat().st_size)

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
wb = Workbook(); ws = wb.active; ws.title = "DRE"
ws.append(["PROJETO BREMMEN — MODELO FINANCEIRO (FICTÍCIO, PARA DEMONSTRAÇÃO)"]); ws["A1"].font = Font(bold=True)
ws.append([]); ws.append(["R$ milhões"] + YEARS)
for c in ws[3]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="13322A")
for n, vals in rows:
    ws.append([n] + vals)
ws.append(["Margem EBITDA"] + [round(e / r, 3) for e, r in zip(EBITDA, REV)])
ws.column_dimensions["A"].width = 30
c2 = wb.create_sheet("Clientes")
c2.append(["Top 10 clientes (fictícios) — % da receita 2025"]); c2["A1"].font = Font(bold=True)
for i, (nm, p) in enumerate([("Rede Supermercados Alfa", 6.0), ("Indústria Laticínios Beta", 4.8), ("Condomínio Parque Gama", 3.9), ("Frigorífico Delta", 3.5),
                             ("Hotel Épsilon", 3.1), ("Rede Farmácias Zeta", 2.9), ("Indústria Massas Eta", 2.7), ("Shopping Teta", 2.6),
                             ("Hospital Iota", 2.4), ("Condomínio Kappa", 2.1)], 1):
    c2.append([i, nm, p / 100])
c2.column_dimensions["B"].width = 32
c3 = wb.create_sheet("Capex e dívida")
c3.append(["R$ milhões"] + YEARS); c3.append(["Capex"] + CAPEX); c3.append(["Dívida bruta (leasing)", 2.6, 2.5, 2.3, 2.2, 2.0]); c3.append(["Caixa", 1.1, 1.6, 2.0, 2.6, 3.2])
xlsx = OUT / "Modelo_Financeiro_Bremmen_EXEMPLO.xlsx"
wb.save(xlsx); print("xlsx", xlsx.stat().st_size)
