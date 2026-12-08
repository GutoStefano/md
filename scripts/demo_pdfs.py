"""Gera o relatório em PDF das análises FICTÍCIAS de uma pasta de demonstração. Não usa IA nem cota.

Uso:  python scripts/demo_pdfs.py demo_site        (só as pastas demo_site e demo_apresentacao são aceitas)

A pasta entra em BATIS_DATA_DIR antes de importar o app, para o PDF não levar a marca d'água da licença de quem roda.
A Bremmen ganha 3 limites próprios, um para cada resultado: CAC sem o dado (?), churn acima (N) e maior cliente dentro (Y).
A decisão e os ajustes do comitê registrados no pipeline da demo (scripts/demo_decisoes.py) entram no PDF, como no app.
"""
import json
import os
import shutil
import sys
from pathlib import Path

PASTAS = ("demo_site", "demo_apresentacao")
if len(sys.argv) != 2 or sys.argv[1] not in PASTAS:
    raise SystemExit(f"Uso: demo_pdfs.py {' | '.join(PASTAS)}")
L = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser"
BASE = L / sys.argv[1]
os.environ["BATIS_DATA_DIR"] = str(BASE)
RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ), str(RAIZ / "scripts")]

import demo_fontes  # noqa: E402
from app import ajustes, deck_pdf, fontes, scoring, tese  # noqa: E402

LIMITES = [
    {"id": "cl_cac", "nome": "CAC", "op": "max", "valor": 500, "unidade": "R$",
     "como": "Custo comercial e de marketing dividido pelos clientes novos do ano"},
    {"id": "cl_churn", "nome": "Churn anual", "op": "max", "valor": 8, "unidade": "%"},
    {"id": "cl_maior", "nome": "Maior cliente", "op": "max", "valor": 10, "unidade": "%"},
]
VALORES = {
    "cl_cac": {"valor": None, "justification": "O CIM não informa o gasto comercial nem os clientes novos por ano. [CIM]"},
    "cl_churn": {"valor": 9, "justification": "Churn anual estimado em 9% em 2025. [CIM, p. 3]"},
    "cl_maior": {"valor": 6, "justification": "Maior cliente representa 6% da receita de 2025. [CIM, p. 3] [Planilha, aba Clientes]"},
}


def preparar(a: dict, irmao: dict | None) -> dict:
    for k, v in (irmao or {}).items():                      # demo do site: as análises antigas têm só o scorecard
        if k != "_meta" and not a.get(k):
            a[k] = v
    demo_fontes.marcar(a)
    (a.get("slide3") or {}).pop("verdict_line", None)       # veredito automático das versões antigas: não vale mais
    meta = a["_meta"]
    nome = (meta.get("project") or "Projeto").replace(" ", "_")
    if "Bremmen" in nome:
        meta["src_files"] = ["CIM_Projeto_Bremmen.pdf", "Teaser_Projeto_Bremmen.pdf", "Modelo_Financeiro_Bremmen.xlsx"]
        t = tese.clean({"custom_limits": LIMITES})
        sc = a.setdefault("scorecard", {})
        sc.update({k: dict(v) for k, v in VALORES.items()})
        scoring._avaliar_proprios(sc, {}, t)
        meta["tese"] = t
        meta["tese_resumo"] = tese.summary(t)
    else:
        meta["src_files"] = [f"CIM_{nome}.pdf", f"Modelo_Financeiro_{nome}.xlsx"]
    fontes.aplicar(a)
    return a


saida = BASE / "outputs"
copia = BASE / "_antes_dos_pdfs"
copia.mkdir(exist_ok=True)
irmaos = L / "demo_apresentacao" / "outputs"
feitos = falhas = sem_fonte = 0
for j in sorted(saida.glob("Projeto_*.json")):
    a = json.loads(j.read_text(encoding="utf-8"))
    if (a.get("_meta") or {}).get("kind") not in (None, "scorecard") or not a.get("scorecard"):
        continue
    if not (copia / j.name).exists():
        shutil.copy2(j, copia / j.name)
    a = json.loads((copia / j.name).read_text(encoding="utf-8"))       # sempre a partir do original: rodar de novo dá o mesmo
    irmao = None
    if not a.get("pim") and (irmaos / j.name).exists():
        irmao = json.loads((irmaos / j.name).read_text(encoding="utf-8"))
    preparar(a, irmao)
    ajustes.sobrepor(a, j.stem)                             # decisão (ou pendente) e ajustes da equipe fictícia
    j.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    r = deck_pdf.fill(a, j.with_suffix(".pdf"))
    data = (copia / j.name).stat().st_mtime                 # o Histórico, o painel e o pipeline usam a data do arquivo: mantém a original
    for arq in (j, j.with_suffix(".pdf")):
        if arq.exists():
            os.utime(arq, (data, data))
    feitos += 1
    falhas += not r.get("pdf_ok")
    sem_fonte += a["_meta"]["fontes"]["sem_fonte"]
    print(f"{j.stem[:40]:40} pdf={r.get('pdf_ok')} itens={a['_meta']['fontes']['itens']} sem_fonte={a['_meta']['fontes']['sem_fonte']}", flush=True)
print(f"{sys.argv[1]}: {feitos} PDFs, {falhas} falhas, {sem_fonte} itens sem fonte")
sys.exit(1 if falhas or not feitos else 0)
