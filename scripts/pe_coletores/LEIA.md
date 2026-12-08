# Coletores por fundo (Base de Investidas PE, sem IA)

Fundos grandes escondem a lista de um jeito próprio; aqui fica a regra de cada um. O resultado é sempre uma lista de
cartões (logo, descrição, setor, região, ano, site, situação) que o Claude Code traduz para o português em
`server/pe_base/traducoes/<fundo>.tsv` (índice | setor | subsetor | descrição | país opcional).

Montar o arquivo do fundo e a base:

    py3127 -I scripts/pe_coletores/general_atlantic.py <saida>/ga_cartoes.json
    python -I scripts/pe_coletores/montar_cartoes.py <saida>/ga_cartoes.json server/pe_base/traducoes/general-atlantic.tsv server/pe_base/organizado/general-atlantic.json "General Atlantic" "https://www.generalatlantic.com/investments/?status=Current" "https://www.generalatlantic.com/investments/?status=Past"
    python -I scripts/base_investidas.py --importar=server/pe_base/organizado --sem-enviar

Na atualização do mês, a coleta nova pode mudar a ordem dos cartões: traduzir só os que não estão no .tsv
(comparar pelo site/nome) e remontar.

Regras: só o que a página do fundo mostra (nada de memória); país só se a página disser; nunca contornar bloqueio
de robô (Carlyle); investidas com "Anthropic"/"Claude" ficam de fora (regra do app de não citar o fornecedor da IA).

## Coletores genéricos

- `lista_detalhes.py <saida.json> "<url da lista>" "<regex do link>" [máx.]` — lista com uma página por empresa.
  `{n}` na URL = lista paginada (para quando a página não traz link novo); `--cliques "CURRENT>>ALL"` clica nesses
  textos antes de ler (filtros). Sem isso, rola e clica em "Load more".
- `detalhes_para_cartoes.py <detalhes.json> <cartoes.json> <compacto.txt> [opções]` — transforma o resultado acima em
  cartões. `--rotulos "STATUS=status,SECTOR=subsetor,INVESTMENT YEAR=ano,LOCATION=sede"` lê campos rotulados
  (`ano`, `status`, `sede` → país, `regiao`, `site_txt` têm uso especial; o resto só vai ao compacto);
  `--desc-apos-titulo` / `--desc-apos-rotulos` dizem onde começa a descrição; `--status-padrao`; `--sem-ano` quando o
  primeiro ano da página é o da fundação.
- No .tsv: `x` na 2ª coluna pula a linha (duplicado, sem nada); 5ª coluna = país em português (vale sobre o derivado);
  6ª = papel (`||papel` para papel sem país).

## Coletores próprios (site fora do padrão)

| Fundo | Script | Observação |
|---|---|---|
| General Atlantic | `general_atlantic.py` | `?status=Current` / `Past` |
| Hellman & Friedman | `hellman_friedman.py` | pop-ups `.show-all-sectors`; "minority investment" vira minoritário |
| Leonard Green | `leonard_green.py` | `.custom-content`; Deal Type mapeado (take-private → public-to-private) |
| GTCR | `gtcr.py` | botões por setor + `/past-investments/` (só os com "+"); `--cartoes` converte |
| KPS | `lista_detalhes.py` | `?status=Inactive` para as saídas; `--sem-ano --desc-apos-rotulos` |
| American Securities | `lista_detalhes.py` | `--rotulos "STATUS=status,SUBSECTOR=subsetor,INVESTMENT YEAR=ano" --desc-apos-titulo` |

Pulados por proteção contra robô (não contornar): Carlyle, Warburg Pincus, Blackstone, Berkshire Partners.
Sem lista utilizável (tentar de novo): Apollo, Bain Capital, TPG. Platinum Equity: cartões levam a notícias, adiado.
