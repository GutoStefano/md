# Testes (BatisAnalyser)

Suíte de regressão em **`unittest` (stdlib pura)** — não precisa instalar `pytest`.
Roda com o runtime embeddable do próprio app, em qualquer PC dos parceiros.

## Como rodar

Duplo-clique em `run_tests.bat` (na raiz) ou:

```bat
%LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe -m unittest discover -s tests -t . -v
```

(Se você instalar `pytest` algum dia, `pytest tests/` também funciona — as classes
são `unittest.TestCase`, então são descobertas pelas duas ferramentas.)

## O que está coberto

| Arquivo | Guarda contra |
|---|---|
| `test_peers_math.py` | Aritmética das Transações (múltiplos, mediana, EV implícito) e `to_float` — **o cálculo que vira valuation, nunca confiado ao modelo**. Inclui o parsing de "R$ 2 bilhões", milhares e convenção pt/en. |
| `test_legal_parse.py` | Raio-X: escada do veredito, matriz sempre completa (13 categorias), o bug cliente-vs-funcionário do `_match_cat`, normalização de severidade. |
| `test_util.py` | Nome de arquivo/empresa e fallback pro codinome. |
| `test_claude_cli.py` | `_last_json` (extrai JSON do stream) e `_locate_output` (acha a saída mesmo no scratchpad do Claude Code — gotcha de 13/08). |
| `test_history.py` | Histórico da equipe: "meu" pelo host (não pelas iniciais que colidem) e dedupe do relatório espelhado. |
| `test_report_template.py` | Guarda-corpo estático do CSS do PDF: a faixa do rodapé ancorada no pé (`bottom:0`, sem offset negativo) + tabelas que quebram entre páginas. Pega o bug recorrente do rodapé **sem precisar de browser/fitz**. |

Todos rodam **offline, sem gastar o plano Pro** e sem abrir navegador.
