# Como colocar o MergeDesk web no ar

A versão web roda o mesmo código do app. Cada conta tem um processo próprio e uma pasta própria no servidor.
Quem entra pelo navegador vê as mesmas abas do app. Nada aqui muda o app para PC.

## Opção econômica (recomendada): VPS comum com Docker

Um VPS de 4 CPUs e 8 GB custa cerca de € 8 por mês na Hetzner (CAX21, ARM, Alemanha ou Finlândia). Confira o preço atual no site deles.
O mesmo pacote roda em qualquer VPS Linux com Docker, como Oracle, Magalu ou Contabo.

1. **Criar o servidor:** Ubuntu 24.04 e chave SSH. Instale o Docker com `curl -fsSL https://get.docker.com | sh`.
2. **Copiar o projeto:** só as pastas `app`, `static`, `templates`, `assets` e `web`, **mais o arquivo `.dockerignore`**. Sem ele, a construção da imagem para de propósito se achar um arquivo de segredos.
3. **Segredos:** crie `web/vps/segredos.env`, um `NOME=valor` por linha, com os segredos da seção abaixo. Esse arquivo nunca vai para o Git nem para o site, e fica fora da imagem.
4. **DNS:** aponte `app.mergedesk.com.br` (registro A) para o IP do servidor.
5. **Subir:** rode `docker compose -f web/vps/docker-compose.yml up -d --build`. O Caddy gera o certificado HTTPS sozinho.
6. **Bases do mês:** rode `docker compose -f web/vps/docker-compose.yml exec -e SFA_SERVICE_KEY=<chave> web python web/atualizar_bases.py`.
7. **Conferir o Linux:** rode o teste da seção "Teste no servidor". Só depois disso aponte clientes para a web.
8. **Backup:** configure a seção "Backup" antes do primeiro cliente.

O Fly.io, mais abaixo, continua como alternativa gerenciada, só que mais cara.

## O que você precisa criar (contas e chaves são suas; eu não crio nem digito)

1. **Fly.io** (servidor, região São Paulo): crie a conta em fly.io e instale o `flyctl`.
   - Máquina sugerida: 4 CPUs compartilhadas e 8 GB de RAM, mais um disco de 20 GB.
   - Custo estimado: algo entre US$ 45 e US$ 55 por mês. Confira o preço atual no site da Fly.
2. **Supabase** (login por código no e-mail): crie um projeto.
   - Em *Authentication › Emails*, troque o texto de **dois** modelos para mostrar o código, `{{ .Token }}`, e tirar o link: *Magic link or OTP* e *Confirm sign up*. O primeiro acesso de um cliente pode usar o segundo; sem o código nele, a pessoa não consegue entrar.
   - Em *Authentication › SMTP*, use o Resend, com uma chave própria só de envio: host `smtp.resend.com`, porta 465, usuário `resend`, remetente `contato@mergedesk.com.br`. Sem SMTP próprio, o Supabase só manda 2 e-mails por hora, e só para a equipe do projeto.
   - Em *Authentication › Rate Limits*, aumente os limites de e-mails por hora, de sign-ups e sign-ins e de verificações. Os dois últimos são por IP, e na web todos os clientes saem do mesmo IP.
   - Copie a URL do projeto e a chave publicável, `sb_publishable_...` (*Settings › API Keys*). Ela entra em `SUPABASE_ANON_KEY`. Nunca use a chave secreta.
3. **Turnstile** (opcional, contra robôs no login): Cloudflare › Turnstile › Add widget, com o domínio da web. Copie a Site Key e a Secret Key.
4. **Domínio**: aponte `app.mergedesk.com.br` para o Fly (`fly certs add app.mergedesk.com.br` mostra o registro DNS).

## Segredos (cada um você cola; nunca vão para o código)

```
fly secrets set SFA_MASTER_KEY=<texto aleatório longo>  WEB_GATEWAY_SECRET=<outro texto aleatório longo>
fly secrets set SUPABASE_URL=<Project URL>  SUPABASE_ANON_KEY=<anon key>
fly secrets set TURNSTILE_SITE_KEY=<site key>  TURNSTILE_SECRET=<secret key>
```

- **SFA_MASTER_KEY:** depois de usada, não pode mudar. Ela liga cada conta à própria licença e ao cofre de chaves da equipe.
- **WEB_GATEWAY_SECRET:** é o mesmo valor no servidor de licenças (`wrangler secret put WEB_GATEWAY_SECRET`). Sem ele, o teste grátis da web não abre.

## Publicar

```
fly volumes create sfa_dados --region gru --size 20
fly deploy --config web/fly.toml --dockerfile web/Dockerfile
```

Depois, uma vez por mês, atualize as bases públicas que todas as contas usam (empresas da Receita e investidores da CVM).
Crie no painel uma licença **Interno** só para isso e rode:

```
fly ssh console -C "env SFA_SERVICE_KEY=<chave> python web/atualizar_bases.py"
```

## O que muda em relação ao app

| No app (PC) | Na web |
|---|---|
| Abrir relatório | PDF abre no navegador; PowerPoint e Excel são baixados |
| Salvar em Downloads / abrir a pasta | O arquivo é baixado |
| Pasta da equipe e atualização automática | Não existem: o servidor atualiza para todos |
| Documentos enviados (CIM, planilhas) | Apagados 24 h depois (`SFA_UPLOAD_KEEP_HOURS`); os relatórios ficam |
| Teste grátis | Travas da web: recusa e-mail pessoal (orientado a baixar o app) e temporário; um teste por empresa, limite por rede e teto diário |
| Prospecção de clientes, Enriquecimento, Prospecção de investidores e Lista de compradores | Só no app (decisão de 07/11/2026): cada aba mostra o aviso e o botão de download, e o servidor recusa o pedido. Por isso o servidor da web não precisa das bases da Receita e da CVM |
| JavaScript desligado no navegador | A pessoa cai em `/ligar-javascript`, com o passo a passo do navegador dela |

## Segurança

- **Isolamento:** cada conta roda num processo com usuário próprio do sistema, e a pasta dela fica fechada para as outras.
- **Acesso:** o processo da conta só aceita pedidos do servidor de entrada.
- **Login:** é por código no e-mail. A sessão fica num cookie que o JavaScript da página não lê, e pedidos vindos de outro site são recusados.
- **PDF:** os relatórios em geral saem de um Chromium sem rede, exceto para as fontes (`chromium-pdf.sh`), e uma regra na própria página barra qualquer script (`pdf_seguro.py`). O relatório da Análise quebra as páginas com JavaScript, então usa um Chromium só dele (`chromium-relatorio.sh`), com rede totalmente fechada: o texto do CIM e da IA entra como texto puro e a página proíbe qualquer acesso externo.
- **Sem licença ativa:** a conta só vê a tela de assinatura, o histórico e as preferências. As rotas novas nascem fechadas (`_limites_da_web` em `tenant_main.py`).
- **Limites:** uma tarefa pesada por conta e `SFA_MAX_HEAVY` no servidor (buscas e PDFs); `SFA_UPLOAD_QUOTA_MB` de documentos guardados por conta; Excel e PowerPoint recusados acima de `SFA_ZIP_MAX_MB` depois de abertos.
- **Registros de acesso:** o Caddy grava em `/data/acessos.log` por 6 meses (Marco Civil, art. 15), sem cookies.
- **Teste de invasão interno:** `python web/tests/rodar_teste.py pasta --invasao` ataca o servidor local. Ele não cobre o Linux de verdade, o Supabase real nem a IA real.
- **Antes de aceitar CIMs reais:** faça também um teste de invasão com uma empresa especializada, no servidor de verdade.

## Backup

Só a chave pública fica no servidor. Os backups saem cifrados: quem invadir o servidor ou o destino não lê nada, e sem a chave privada nem você abre. Os documentos enviados ficam de fora, porque a política promete apagá-los em 24 horas. Retenção: todos dos últimos 7 dias e um por semana até 30 dias.

1. **Chave (no seu computador, uma vez):** `python web/backup.py gerar-chave chave_backup_web.txt`. Guarde esse arquivo em dois lugares fora do servidor. Copie a chave pública que aparece.
2. **Destino:** crie no Cloudflare R2 um bucket só para isso (`mergedesk-backup-web`) e um token que acesse apenas esse bucket.
3. **No servidor:** copie `web/vps/backup.env.exemplo` para `web/vps/backup.env` e preencha.
4. **Testar:** `docker compose -f web/vps/docker-compose.yml run --rm backup`, e confira o arquivo no bucket.
5. **Todo dia:** no cron do servidor, `30 5 * * * cd /srv/mergedesk && docker compose -f web/vps/docker-compose.yml run --rm backup`. Se falhar, chega um e-mail em `BACKUP_AVISO_PARA`.
6. **Guarde também** uma cópia de `segredos.env`, principalmente o `SFA_MASTER_KEY`: ele liga cada conta à própria licença.

**Restaurar:** baixe o arquivo do bucket e rode `python web/backup.py restaurar <arquivo> <chave_privada> <pasta>`. A pasta fica no formato de `/data`: copie `web.sqlite3` e `contas` para o volume com o servidor parado. Faça esse ensaio uma vez por trimestre: backup que nunca foi restaurado não é garantia.

## Supabase sem pausa

O plano grátis do Supabase pausa o projeto depois de 7 dias com pouca atividade no banco, e aí o login da web para.
O servidor evita isso com um sinal de vida diário (instalado em 13/11/2026):
1. **No Supabase (uma vez):** rode `web/vps/sinal_supabase.sql` no SQL Editor. Ele cria a tabela `sinal_de_vida` e a função que grava a hora nela.
2. **No servidor:** o cron roda `10 */2 * * * /srv/mergedesk/web/vps/sinal_supabase.sh` (a cada 2 horas, no minuto 10, UTC). Uma vez por dia não bastou: o Supabase avisou da pausa em 25/11 mesmo com o sinal diário funcionando. O script usa as chaves do container da web.
3. **Conferir:** `tail /var/log/mergedesk-supabase.log`. O certo é `banco 200 (...)`. Se aparecer `banco 404`, falta o passo 1 (o script ainda faz a checagem do login, mas isso talvez não conte como atividade no banco). No Supabase, a tabela `sinal_de_vida` mostra a hora do último sinal.

Se mudar de servidor, copie o script e refaça a linha do cron. No plano Pro do Supabase não há pausa e isso pode sair.

## Pedido de exclusão (LGPD)

`docker compose -f web/vps/docker-compose.yml exec web python web/apagar_conta.py pessoa@empresa.com.br --confirmar` fecha o processo da conta e apaga pasta, conta e sessões. Sem `--confirmar`, só mostra o que seria apagado. Depois, apague a licença e o lead no painel; dados fiscais de quem assinou ficam pelo prazo legal.

**Todo mês:** `... python web/apagar_conta.py --sem-acesso-ha 365` lista as contas paradas. A política promete apagar contas sem assinatura e sem teste ativo em até 12 meses. Confira no painel antes de excluir.

## Antes de abrir para clientes

- Confira na política (`web/static/privacidade.html`) o país do servidor, se não for a Hetzner, e atualize a data.
- Ponha um link para ela na política do site (`mergedesk.com.br/privacidade`).
- Ligue o Turnstile, se ainda não estiver ligado.

## Teste local (Windows)

Rode `python web/tests/rodar_teste.py` com o Python do app. Ele usa os outros arquivos de `web/tests`:

- `harness.mjs` sobe um servidor de licenças de teste.
- `e2e.py` percorre login, teste grátis, todas as abas, downloads, relatório em PDF, navegador sem JavaScript e isolamento entre contas.

- `invasao.py` faz o teste de invasão, com `--invasao` só ele.
- `test_web_seguranca.py` testa o backup e as travas, sem servidor.
- `conferir_linux.py` confere daqui o que dá: pacotes para ARM, imports, nomes de arquivo.

No Windows, o gerador de PDF usa o Edge com as opções dos arquivos `chromium-*.sh`. Isso não substitui testar a imagem Linux no servidor.

## Teste no servidor

Depois de subir, na pasta do projeto, no servidor:

```
docker compose -f web/vps/docker-compose.yml exec -T web python - < web/vps/testar_no_servidor.py
docker compose -f web/vps/docker-compose.yml exec caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
```

Ele cria uma conta de teste, confere o isolamento entre usuários do sistema, gera PDFs com os dois Chromium, tenta ler arquivos do servidor pelo PDF, testa OCR e trava de análise, e apaga a conta no fim. Não usa IA nem o Supabase.
