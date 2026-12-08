"""End-to-end test: real headless analysis -> filled pptx (needs engine logged in)."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import claude_cli, config
from app.pptx_filler import fill

wd = os.path.join(os.environ["LOCALAPPDATA"], "Temp", "batis_e2e")
os.makedirs(wd, exist_ok=True)
cim = """CIM - Empresa Exemplo: NobreakBR Industria de Nobreaks Ltda.
Sede em Sao Paulo. Fabricante de nobreaks (UPS) e estabilizadores para B2B.
Financeiro (R$ milhoes): Receita liquida 2022: 40 (A); 2023: 46 (A); 2024: 50 (A); 2025: 58 (E).
Margem bruta 2024: 45%. EBITDA 2024: 15 (margem 30%). Lucro liquido 2024: 9.
Divida liquida 2024: -3 (caixa liquido). Capex 2024: 2 (4% da receita).
Clientes: ~600 clientes B2B; top 10 = 35% da receita. Sem contratos recorrentes relevantes.
Fabrica propria em SP, capacidade 50 mil unidades/ano, utilizacao 70%.
Fundador atua como CEO e principal vendedor. ~200 funcionarios (30 PJ).
Concorrentes: APC/Schneider, SMS, Intelbras. Importados chineses pressionam preco.
Riscos: dependencia do fundador, cambio (componentes importados da Asia).
"""
open(os.path.join(wd, "CIM_NobreakBR.txt"), "w", encoding="utf-8").write(cim)

print(">>> Iniciando analise real (modo rapido)...")
from app.util import Progress
t = time.time()
def ev(stage, detail="", pct=None): print(f"  [{int(time.time()-t)}s] {pct}% {stage} {(detail or '')[:55]}")
prog = Progress(cb=ev)
analysis = claude_cli.run_analysis(wd, ["CIM_NobreakBR.txt"], prog)
prog.stop()
analysis["analyst"] = "AS"; analysis["date"] = "18/06/2026"
print(f">>> Analise OK em {int(time.time()-t)}s")
print("    empresa:", analysis.get("company_name"))
print("    veredito:", analysis.get("verdict"))
sc = analysis.get("scorecard", {})
print("    criterios preenchidos:", sum(1 for v in sc.values() if v.get("answer")), "/20")
print("    ex EBITDA margin:", sc.get("ebitda_margin"))

out = os.path.join(config.OUTPUTS_DIR, "TESTE_E2E.pptx")
fill(config.TEMPLATE_PATH, analysis, out)
print(">>> PPTX gerado:", out, "(", os.path.getsize(out)//1024, "KB )")
