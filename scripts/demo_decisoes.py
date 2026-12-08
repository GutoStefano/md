"""Decisões do comitê (fictícias) nas análises de uma pasta de demonstração. Não usa IA nem cota.

Uso:  python scripts/demo_decisoes.py demo_apresentacao      (só as pastas demo_site e demo_apresentacao são aceitas)

Desde a 1.9.36 o app não decide PASS / FURTHER EXPLORE: quem decide é uma pessoa (evento `an_decisao` do pipeline).
As análises da demo foram feitas antes, com veredito automático, e apareceriam como "automático". Este script põe no
pipeline da demo a decisão de alguém da equipe fictícia (a mesma resposta que o arquivo tinha), deixa a Bremmen e a
Atena pendentes (para mostrar "Decidir" na reunião) e registra um ajuste do comitê na Hermes, como exemplo.

Rodar de novo dá o mesmo: tira os eventos que ele mesmo pôs (id "demodec…") antes de pôr de novo. Na primeira vez,
guarda uma cópia do arquivo do pipeline em <pasta>/_antes_decisoes. Depois, rodar scripts/demo_pdfs.py para os PDFs
mostrarem a decisão.
"""
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

PASTAS = ("demo_site", "demo_apresentacao")
if len(sys.argv) != 2 or sys.argv[1] not in PASTAS:
    raise SystemExit(f"Uso: demo_decisoes.py {' | '.join(PASTAS)}")
L = Path(os.environ["LOCALAPPDATA"]) / "BatisAnalyser"
BASE = L / sys.argv[1]
os.environ["BATIS_DATA_DIR"] = str(BASE)
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from app import ajustes, decisao  # noqa: E402

EQUIPE = ["Ana Lima", "Bruno Reis", "Carla Nunes"]
PENDENTES = ("Bremmen", "Atena")
NOTAS = {"PASS": ["Não encaixa na tese do fundo neste momento.", "Fora do que buscamos agora; guardar para revisitar."],
         "FURTHER EXPLORE": ["Seguir: marcar conversa com o dono.", "Seguir: pedir a abertura da receita por cliente.",
                             "Seguir: conferir contratos e churn na diligência."]}
PREFIXO = "demodec"


def quando(arq: Path, dias: int, hora: int) -> str:
    t = dt.datetime.fromtimestamp(arq.stat().st_mtime).astimezone() + dt.timedelta(days=dias)
    return t.replace(hour=hora, minute=30, second=0, microsecond=0).isoformat(timespec="milliseconds")


arqs = sorted(BASE.glob("pipeline/*.json"))
arqs = [p for p in arqs if p.name.count(".") == 1]           # o arquivo de eventos (não as cópias .antes_fill/.cheio)
if len(arqs) != 1:
    raise SystemExit(f"Esperava 1 arquivo de eventos em {BASE / 'pipeline'}, achei {len(arqs)}.")
pfile = arqs[0]
copia = BASE / "_antes_decisoes"
copia.mkdir(exist_ok=True)
if not (copia / pfile.name).exists():
    shutil.copy2(pfile, copia / pfile.name)

dados = json.loads(pfile.read_text(encoding="utf-8"))
eventos = [e for e in dados["events"] if not str(e.get("id", "")).startswith(PREFIXO)]
novos, n = [], 0
originais = BASE / "_antes_dos_pdfs"
for j in sorted(BASE.glob("outputs/Projeto_*.json")):
    orig = originais / j.name if (originais / j.name).exists() else j
    a = json.loads(orig.read_text(encoding="utf-8"))
    if (a.get("_meta") or {}).get("kind") not in (None, "scorecard") or not a.get("scorecard"):
        continue
    ref = j.stem
    quem = EQUIPE[n % len(EQUIPE)]
    base = {"id": f"{PREFIXO}{n:04d}a", "t": quando(j, 2, 10), "by": quem, "m": "demo", "type": "an_decisao"}
    v = str(a.get("verdict") or "").upper().strip()
    if any(p in ref for p in PENDENTES) or v not in NOTAS:
        ev = decisao.clean_event({"ref": ref, "decisao": "", "nota": ""}, base)     # pendente: tira o veredito antigo
    else:
        ev = decisao.clean_event({"ref": ref, "decisao": v, "nota": NOTAS[v][n % len(NOTAS[v])]}, base)
    novos.append(ev)
    if "Hermes" in ref:                                     # um ajuste do comitê, como exemplo
        sc = a.get("scorecard") or {}
        alvo = next((k for k, d in sc.items() if isinstance(d, dict) and str(d.get("answer")).upper() == "?"), None)
        if alvo:
            b2 = {"id": f"{PREFIXO}{n:04d}b", "t": quando(j, 1, 16), "by": EQUIPE[(n + 1) % len(EQUIPE)], "m": "demo",
                  "type": "an_ajuste"}
            novos.append(ajustes.clean_event({"ref": ref, "criterio": alvo, "resposta": "Y",
                                              "nota": "Confirmado na conversa com o dono, com documento enviado depois do CIM."}, b2))
    n += 1

dados["events"] = sorted(eventos + novos, key=lambda e: e.get("t", ""))
pfile.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
dec = sum(1 for e in novos if e["type"] == "an_decisao" and e["decisao"])
print(f"{sys.argv[1]}: {dec} decisões, {sum(1 for e in novos if e['type'] == 'an_decisao' and not e['decisao'])} pendentes, "
      f"{sum(1 for e in novos if e['type'] == 'an_ajuste')} ajuste(s) em {pfile.name}")
