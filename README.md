# BatisAnalyser

Aplicativo da **Batis Capital** para análise de empresas-alvo de Search Fund.
Você abre o app, anexa os arquivos do broker (teaser / CIM / modelo financeiro) e
ele devolve o **Scorecard + Preliminary Investment Memorandum (PIM)** preenchido
no template oficial da Batis (17 slides).

O "cérebro" roda pelo **motor do Claude Code** que vem com o app do Claude Desktop
— ou seja, usa a sua assinatura **Claude (Pro/Max)**, **sem API paga**.

---

## Instalar (uma vez por computador)

Pré-requisito: ter o **app do Claude Desktop** instalado e logado (o mesmo que
você já usa). Não precisa de Python, nem de admin.

1. Coloque o **`BatisAnalyser.exe`** onde quiser (ex.: Área de Trabalho).
2. Dê **duplo-clique**. Abre uma janela do aplicativo (BatisAnalyser).
   - Se o Windows mostrar "Windows protegeu o computador" (SmartScreen), clique
     em **Mais informações → Executar assim mesmo** (é só porque o app não é
     assinado).

## Conectar a sua conta do Claude (uma única vez)

Como o app usa o Claude em segundo plano, o motor precisa de um login próprio,
**uma vez**:

1. No app, vá em **Config**.
2. Clique em **Abrir login do Claude** → abre uma janela e o navegador.
3. Faça login com sua conta Claude e **copie o token** que aparecer.
4. **Cole o token** no campo indicado e clique **Salvar**.

A bolinha de status no topo fica **verde / "Claude conectado"**. Pronto — não
precisa repetir.

> Como usa o seu plano Claude, análises muito pesadas podem consumir o limite de
> uso do plano (sem cobrança extra).

## Usar

1. Aba **Análise** → arraste os arquivos do broker (PDF, Excel, PPTX, imagem…).
2. Clique **Analisar empresa**. Acompanhe o progresso (leitura, pesquisa de
   mercado, geração).
3. Ao terminar, clique **Baixar .pptx** (veredito PASS / FURTHER EXPLORE no topo).
   Tudo fica também na aba **Histórico**.

---

## Onde ficam os arquivos

```
%LOCALAPPDATA%\BatisAnalyser\data\
  config.json   -> token de conexão, iniciais do analista
  outputs\      -> .pptx gerados + .json da análise
  uploads\      -> cópias dos arquivos enviados
```

## Distribuir para os outros analistas

Mande só o **`BatisAnalyser.exe`** (está também em `dist\`). A pessoa dá
duplo-clique, faz o login único em **Config**, e usa. Cada um usa o próprio
Claude (Pro/Max).

---

## Solução de problemas

- **Pill vermelha "Conectar Claude"**: faça o login único em **Config** (acima).
- **"Claude não encontrado"**: instale/abra o app do Claude Desktop e tente de novo.
- **SmartScreen** na 1ª execução: Mais informações → Executar assim mesmo.
- **A análise falhou**: a mensagem aparece na tela; verifique internet, se o
  Claude está conectado (Config) e o limite do seu plano.
- **Reinstalar do zero**: apague `%LOCALAPPDATA%\BatisAnalyser` e rode o exe de novo.

---

## Para manutenção (desenvolvedor)

```
batis_exe.py             entry do .exe: duplo-clique = app; "serve" = conector MCP
app/
  main.py                rotas FastAPI (upload, status, download, engine, settings)
  claude_cli.py          dirige o claude.exe headless (assinatura, sem API paga)
  jobs.py                fila de jobs em background
  pptx_filler.py         encaixa o JSON no template (preserva formatação)
  template_map.py        mapa estável do template (critérios, slides, cores)
  prompts.py             prompt do analista + schema JSON
  config.py              caminhos e configuração
assets/Scorecard_Template.pptx   template fixo da Batis
templates/ + static/     interface (dark/futurista, PT-BR)
scripts/build_exe.bat    reempacota o .exe (precisa do runtime dev + pyinstaller)
```

Rodar a partir do código (dev): `install.bat` (runtime portátil) e depois
`run.bat` (abre em `http://127.0.0.1:8765`). Rebuild do exe: `scripts\build_exe.bat`.

Stack: Python 3.12 · FastAPI · python-pptx · motor do Claude Code (subscription).
