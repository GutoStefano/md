# Como colocar o servidor de licenças no ar (Cloudflare, grátis)

Leva uns 15 minutos e é feito só uma vez. Você não precisa instalar nada: é tudo pelo navegador.

Antes de começar, abra o arquivo de segredos (fica só no seu computador):
`C:\Users\gutos\SFAnalyser_Licencas\SEGREDOS_NAO_COMPARTILHE.txt`

---

## 1. Criar a conta
1. Acesse **dash.cloudflare.com** e crie uma conta grátis (e-mail e senha).
2. Não precisa cadastrar domínio nem cartão.

## 2. Criar o banco das licenças (KV)
1. No menu da esquerda: **Storage & Databases → KV** (em algumas contas aparece como *Workers KV*).
2. **Create namespace** → nome: `sfa-licencas` → **Add**.

## 3. Criar o Worker (o servidor)
1. Menu da esquerda: **Compute (Workers) → Workers & Pages → Create**.
2. Escolha **Start with Hello World** → nome: `sf-analyser-licencas` → **Deploy**.
3. Clique em **Edit code**. Apague todo o código que aparece e cole o conteúdo inteiro do arquivo
   `server\license-worker\worker.js` (desta pasta).
4. Clique em **Deploy** (canto superior direito).

## 4. Ligar o banco ao Worker
1. Abra o Worker `sf-analyser-licencas` → aba **Settings → Bindings → Add**.
2. Escolha **KV namespace**.
   - *Variable name*: `LICENSES` (exatamente assim, em maiúsculas)
   - *KV namespace*: `sfa-licencas`
3. **Save / Deploy**.

## 5. Cadastrar os dois segredos
1. Ainda em **Settings → Variables and Secrets → Add**.
2. Tipo **Secret**, nome `SIGNING_KEY`, valor: a linha abaixo de *SIGNING_KEY* no arquivo de segredos.
3. **Add** de novo: tipo **Secret**, nome `ADMIN_TOKEN`, valor: a linha abaixo de *ADMIN_TOKEN*.
4. **Deploy**.

## 5b. Contato de vendas (aparece quando o teste grátis termina)
Em **Settings → Variables and Secrets → Add**, tipo **Text** (não precisa ser secreto):
- `SALES_URL` → a página de assinatura do site: `https://seusite.com.br/assinar.html`
  (o app abre essa página já com plano, nome, fundo e e-mail preenchidos).
- `SALES_EMAIL` → o e-mail de vendas (ex.: `contato@seudominio.com.br`).
Pode mudar quando quiser, sem gerar app novo.

## 5c. Preços e links de pagamento (opcional, sem gerar app novo)
Os planos (Individual R$ 490 e Fundo / Equipe R$ 1.790 por mês, com R$ 790 e R$ 2.290 riscados; anual com 2 meses grátis)
ficam no servidor e aparecem igual no site e no app. Para mudar, crie a variável **Text** `OFFER_JSON` com só o que mudar. Exemplos:
- Acabar com o preço riscado (cobrar o preço cheio): `{"founder":{"active":false}}`
- Colocar os links de pagamento (Asaas/Stripe) de cada plano:
  `{"plans":[{"id":"searcher", ...}]}` — me mande os links que eu monto o JSON completo para você colar.
Sem link de pagamento, o pedido feito no site vira um **Pedido** na aba *Leads do site* do painel
(com plano, ciclo, nome, fundo, e-mail, CNPJ e WhatsApp) e você envia o link de pagamento manualmente.

## 5d. Pagamento online (Asaas)
1. No Worker, **Settings → Variables and Secrets → Add**, tipo **Secret**:
   - `ASAAS_API_KEY` → a chave da API do Asaas (comece com a de testes `$aact_hmlg_...`; na hora de vender de verdade,
     troque pela de produção `$aact_prod_...` — o servidor detecta sozinho qual ambiente usar).
   - `ASAAS_WEBHOOK_TOKEN` → o valor que está no arquivo de segredos.
2. No painel do Asaas (o de testes e, depois, o de produção): **Integrações → Webhooks → Adicionar**:
   - URL: `https://api.mergedesk.com.br/v1/asaas/webhook`
   - Token de autenticação: o mesmo `ASAAS_WEBHOOK_TOKEN`
   - Eventos: **Pagamento confirmado**, **Pagamento recebido**, **Pagamento estornado**, **Chargeback**,
     **Assinatura removida/inativada**. Versão da API: v3. Envio: sequencial.
3. Pronto: no site (Assinar) e no app (cards de planos) o cliente escolhe **Pix** (QR Code na nossa própria tela)
   ou **Cartão de crédito** (página segura do Asaas). Não há boleto.
   Pagou → a licença é criada ou renovada sozinha; no app o acesso destrava sozinho; no site a chave aparece na tela.
   Cada mensalidade paga empurra o vencimento; estorno ou chargeback suspendem a licença automaticamente.

### Proteções do pagamento (já no servidor)
- **Se o webhook falhar ou atrasar**, o servidor confere direto no Asaas: na página do pedido, no app aguardando o
  pagamento, quando a assinatura está perto de vencer e numa rotina a cada 6 h. O cliente nunca fica sem a chave.
- **O mesmo pagamento nunca conta duas vezes** (reenvio do webhook, conciliação e webhook ao mesmo tempo).
- **Valor pago menor que o do pedido não libera** (fica marcado no pedido para revisão).
- **Sem cobrança em dobro:** se a pessoa gera um pedido novo (ex.: troca Pix por cartão), o anterior é cancelado no
  Asaas. Se o CPF/CNPJ já tem assinatura ativa, o site recusa a segunda e pede contato. Assinatura vencida que volta
  a pagar cancela a recorrência antiga e renova as MESMAS chaves.
- **Pedido abandonado** (não pago em 3 dias) é cancelado no Asaas, para o cliente não receber cobranças eternas.
- **Limite de tentativas** por IP no checkout (8 a cada 10 min).

### Ao passar para produção (checklist)
1. Conta Asaas de produção **no CNPJ**, com e-mail/telefone/endereço comerciais (é o que aparece na fatura do cartão).
2. Gerar a chave de API de produção e trocar o Secret: `wrangler secret put ASAAS_API_KEY` (cole `$aact_prod_...`).
3. Criar o webhook **na conta de produção** (URL, token e eventos acima). Sem ele, a conciliação ainda funciona,
   mas com atraso de alguns segundos a minutos.
4. Fazer uma compra real de R$ 5 (plano de teste ou valor ajustado) e conferir a chave na tela e no painel.

## 6. Testar o painel
1. No topo da página do Worker aparece o endereço, algo como
   `https://sf-analyser-licencas.SEU-NOME.workers.dev`
2. Abra esse endereço com **/admin** no final, por exemplo:
   `https://sf-analyser-licencas.SEU-NOME.workers.dev/admin`
3. Entre com o **ADMIN_TOKEN**. Você verá o painel "Licenças e mensalidades".
4. Crie a primeira licença para a sua própria equipe: Plano **Interno**, computadores = quantos PCs a equipe usa,
   **Pago até** = 31/12/2099. Copie a chave.

## 7. Me envie o endereço
Mande o endereço do Worker (só a parte `https://...workers.dev`, **sem** o /admin).
Eu coloco no app e gero o instalador novo. A partir dessa versão:
- quem abrir o app sem chave vê a tela **"Ative o MergeDesk"**;
- cada cliente digita a chave que você mandou;
- você controla tudo pelo painel.

> Importante: instale a versão nova nos computadores da equipe e ative a chave "Interno" em cada um.

---

## Teste grátis (automático)
- Quem baixa o app vê **"Teste o MergeDesk grátis"**: informa nome, e-mail e fundo e o teste é liberado na hora.
- Limite: **3 análises completas ou 5 dias**, o que acabar primeiro. Um teste por computador e por e-mail
  (reinstalar ou trocar de e-mail não gera teste novo).
- No painel, filtre por **Testes grátis** ou **Testes encerrados (leads)**: aparecem nome, e-mail, fundo e quantas
  análises a pessoa usou. Use isso para o follow-up.
- Fechou a venda? Clique em **Converter em assinatura** na linha do teste: a mesma chave vira assinatura
  (1 mês pago) e o cliente nem precisa digitar nada, destrava sozinho.

## Teste grátis na versão web (travas contra abuso)
O teste do app continua como está. As travas abaixo valem só para a versão web, nas rotas `/v1/web/trial`,
`/v1/web/trial/pedido`, que só aceitam o servidor da versão web (segredo `WEB_GATEWAY_SECRET`, o mesmo nos dois lados).
O login da web confirma o e-mail com um código e faz a verificação contra robôs. O registro de quem já testou é o mesmo do app.

- **Só duas recusas por tipo de e-mail:** e-mail pessoal (Gmail, Hotmail e outros, em qualquer país) é orientado a baixar o app. Temporário ou apelido anônimo, inclusive em domínio que recebe e-mail por um serviço temporário (DNS), precisa entrar com outro e-mail. Domínio em CPF ou recém-registrado passa, e o CNPJ não é pedido.
- **Um teste por empresa:** um por domínio. No `.br`, quando o Registro.br mostra o CNPJ do titular, também um por CNPJ, mesmo com outro domínio.
- **Fonte fora do ar não barra ninguém:** o código do login já provou a caixa postal. O histórico da licença anota "servidor de e-mail não conferido".
- **Liberação:** quem já usou o teste ou bateu em um limite pode pedir. O pedido aparece no painel, aba *Leads do site*, com o botão **Liberar teste**. O botão também funciona para e-mail pessoal, se você quiser abrir uma exceção.
- **Rede (IP):** até 3 testes novos em 30 dias. O IP não é gravado, só uma marca embaralhada.
- **Teto do dia, somando os testes da web:** 25 testes novos, 15 análises e US$ 20 de IA. Você recebe um e-mail em 80% e em 100%,
  e o painel mostra os números. Passou do teto, os testes da web param até o dia seguinte. O app e os clientes pagantes não são afetados.

Para mudar qualquer limite sem publicar de novo, crie a variável **Text** `TRIAL_JSON` só com o que mudar. Exemplos:
`{"analyses_per_day":30,"usd_per_day":40}` ou `{"block_domains":["dominio-temporario-novo.com"]}`.

## Download no site
O botão **Baixar o MergeDesk** do site aponta para `https://SEU-WORKER.workers.dev/instalador`, que entrega o
`MergeDesk_Setup.exe` da última versão publicada. Para isso o Worker precisa de `GH_TOKEN` e `GH_REPO`
(repositório privado no GitHub onde ficam os instaladores) — faço essa parte com você quando for publicar o site.

## Uso no dia a dia (painel /admin)

| Situação | O que fazer no painel |
|---|---|
| Cliente novo assinou | **+ Nova licença** → nome, e-mail, plano, valor, computadores, meses pagos → copie a chave e envie |
| Cliente pagou a mensalidade | **+1 mês** na linha dele |
| Cliente atrasou | Nada: passado o vencimento + carência (5 dias), o app trava sozinho |
| Quer travar na hora (calote, cancelamento) | **Suspender** (trava em até ~6 h; na hora, se o cliente clicar em Verificar) |
| Cliente trocou de computador | **Editar → Liberar todos os computadores**, ou o × ao lado do PC antigo |
| Cliente voltou a pagar | **Reativar** e/ou **+1 mês** (destrava sozinho em até 15 min) |

O cartão do topo mostra quantas licenças estão ativas, a receita mensal, quem vence em 7 dias,
quem está em carência e quem está bloqueado. **Exportar CSV** gera uma planilha com todas.

## Segurança
- **Nunca** compartilhe o arquivo de segredos. Quem tiver o `ADMIN_TOKEN` entra no seu painel;
  quem tiver a `SIGNING_KEY` consegue fabricar licenças.
- Se um deles vazar: gere novos (me peça), troque no Cloudflare e gere um instalador novo.
- O plano grátis do Cloudflare aguenta com folga milhares de verificações por dia.

## Base de Investidas PE (dez/2026)
A aba Investidas PE consulta todos os fundos de uma vez num arquivo do R2 (`pe/atual.json.gz`), sem IA para o cliente.
- **Quem monta a base:** crie a variável **Text** `PEBASE_KEYS` com a licença (ou licenças, separadas por vírgula) do computador que roda `scripts/base_investidas.py`. Só essas licenças usam o tipo de IA `pebase` (modelo barato, até US$ 0,80 por fundo, teto de US$ 150 no mês, fora do teto dos clientes) e leem as cópias das pesquisas.
- **Cópias das pesquisas dos clientes:** cada pesquisa com IA concluída manda uma cópia (só dados públicos dos fundos, sem a licença nem o computador) para `pe/contrib/AAAA-MM/`. Para desligar, crie a variável **Text** `PEBASE_CONTRIB` = `off`.
- **Montar e publicar:** `python scripts/base_investidas.py --teste` (confere tudo sem IA), depois `--fundos="KKR,EQT" --sem-enviar` (poucos fundos), `--todos --limite=40`, `--atualizar` (só os que mudaram) e `--juntar-copias`. Sem `--sem-enviar`, o script envia pelo wrangler.
- Teste local das rotas: `node test_pebase.mjs`.
