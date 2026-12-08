"""Test the report pipeline (markdown -> branded HTML -> PDF) without the engine."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.report import build_report

MD = """## 1. Sumário Executivo

O setor de **nobreaks (UPS)** no Brasil movimenta cerca de R$ 2,1 bilhões em 2024,
com crescimento puxado por data centers e instabilidade da rede elétrica. A
penetração ainda é baixa no segmento residencial, abrindo espaço de expansão.

- Mercado fragmentado, com players nacionais e multinacionais.
- Drivers: digitalização, data centers, energia instável.
- Bottom line: setor atrativo para consolidação via search fund.

## 2. Definição e Segmentação

Definimos o setor como equipamentos de energia ininterrupta. Sub-segmentos:

| Sub-segmento | Ticket médio | Margem bruta |
|---|---|---|
| Residencial | R$ 300 | 35% |
| Corporativo | R$ 5.000 | 42% |
| Data center | R$ 80.000 | 38% |

### 2.1 Cadeia de valor

Fabricante, distribuidor, revenda e cliente final compõem a cadeia.

## 6. Cinco Forças de Porter

1. Rivalidade: **Alta**
2. Novos entrantes: **Média**
3. Fornecedores: **Alta** (componentes importados)
"""

out = build_report("Nobreaks (UPS) no Brasil", "19/06/2026", MD, "TESTE_Setor", "demo")
print("PDF:", out.get("pdf"), "| pdf_ok:", out.get("pdf_ok"))
print("HTML:", out.get("html"))
import os as _os
from app import config
for k in ("pdf", "html"):
    n = out.get(k)
    if n:
        p = config.OUTPUTS_DIR / n
        print(f"  {k}: {p} ({_os.path.getsize(p)//1024} KB)" if p.exists() else f"  {k}: MISSING")
