# -*- coding: utf-8 -*-
"""Gera as páginas de busca (SEO) do site em MergeDesk Site/<slug>.html.
Cada página mira uma intenção de busca, tem conteúdo próprio, imagens reais do app,
dados estruturados (BreadcrumbList + FAQPage) e links internos. Rode e depois publique o site."""
import html, json
from pathlib import Path

SITE = Path(r"C:\Users\gutos\OneDrive\Desktop\MergeDesk Site")
BASE = "https://mergedesk.com.br"

PAGES = [
  {
    "slug": "search-fund",
    "title": "Software para search fund no Brasil | MergeDesk",
    "desc": "O que é search fund, como funciona a busca por uma empresa para comprar e como o MergeDesk acelera a triagem: CIM, estudo setorial, múltiplos e due diligence.",
    "eyebrow": "Search fund no Brasil",
    "h1": "Software para <em>search fund</em>: mais deals triados, em menos tempo",
    "lead": "O search fund é um modelo em que um empreendedor (o searcher) levanta capital de investidores para encontrar, comprar e administrar uma empresa de médio porte. O MergeDesk foi criado para a etapa que mais consome tempo: avaliar dezenas de oportunidades até achar a certa.",
    "img": ("dashboard.webp", "Painel do deal-flow do MergeDesk com análises, mapa por estado e veredito"),
    "sections": [
      ("O que é um search fund", [
        "No modelo tradicional, o searcher capta um <b>capital de busca</b> com um grupo de investidores para custear de 18 a 24 meses de procura. Quando encontra a empresa, apresenta a aquisição aos mesmos investidores, que têm preferência para financiar a compra. Depois do fechamento, o searcher assume a gestão como CEO.",
        "Também existem variações: o <b>self-funded search</b> (o próprio searcher banca a busca), o <b>search fund acelerado</b> (com apoio de um investidor principal) e a <b>aquisição por empreendedores</b> (ETA, <i>entrepreneurship through acquisition</i>). Em todas, o gargalo é o mesmo: o funil de empresas é enorme e o tempo é curto.",
      ]),
      ("As etapas da busca e onde o tempo se perde", [
        "<b>1. Originação:</b> mapear setores e empresas que cabem na tese (porte, região, margem, recorrência).",
        "<b>2. Triagem:</b> ler o teaser e o CIM enviados pelo broker, entender o negócio e o mercado, e decidir se vale avançar.",
        "<b>3. Avaliação:</b> comparar o preço pedido com transações de mercado e levantar riscos antes de gastar com assessores.",
        "<b>4. Due diligence e fechamento:</b> aprofundar nos poucos deals que sobreviveram às etapas anteriores.",
        "A triagem é repetitiva: ler material extenso, pesquisar o setor, montar o mesmo memorando de sempre. É aí que o MergeDesk entra.",
      ]),
      ("Como o MergeDesk ajuda o searcher", [
        "<b>Análise do CIM:</b> lê o teaser, o CIM e o modelo financeiro e entrega um Scorecard com os critérios da tese do fundo e o PIM (Preliminary Investment Memorandum) no template padrão, com veredito por regra e red team. <a href=\"/analise-de-cim\">Saiba mais</a>.",
        "<b>Estudo setorial:</b> relatório completo do setor em PDF, com tamanho de mercado, concorrência, M&amp;A, cinco forças de Porter e riscos. <a href=\"/estudo-setorial\">Saiba mais</a>.",
        "<b>Múltiplos de transações:</b> transações comparáveis com EV/EBITDA e EV/Receita, com fonte em cada linha. <a href=\"/multiplos-de-transacoes\">Saiba mais</a>.",
        "<b>Raio-X Jurídico:</b> triagem jurídica por CNPJ da empresa e dos sócios. <a href=\"/raio-x-juridico\">Saiba mais</a>.",
        "<b>Prospecção:</b> lista de empresas por CNAE, região e porte para originar deals proprietários. <a href=\"/prospeccao-de-empresas\">Saiba mais</a>.",
        "<b>Prospecção de investidores:</b> quem investe em fundos de PE no Brasil, por setor e tamanho, para captar o capital de busca e da aquisição. <a href=\"/prospeccao-de-investidores\">Saiba mais</a>.",
        "<b>Lista de compradores:</b> na hora de vender a empresa, estratégicos, grupos consolidadores e fundos de PE do setor, com nota e motivo. <a href=\"/lista-de-compradores\">Saiba mais</a>.",
      ]),
    ],
    "faq": [
      ("O MergeDesk substitui a due diligence?", "Não. Ele acelera a triagem e organiza as evidências para você decidir quais deals merecem aprofundamento. A due diligence com assessores continua necessária nos deals que avançam."),
      ("Serve para self-funded search e ETA?", "Sim. Qualquer pessoa ou equipe que avalia empresas para aquisição usa as mesmas ferramentas: análise do CIM, estudo setorial, múltiplos, Raio-X e prospecção."),
      ("Funciona com empresas brasileiras?", "Sim. A pesquisa, os relatórios e a interface são em português, com foco no mercado brasileiro e em todas as bases públicas disponíveis."),
    ],
  },
  {
    "slug": "analisador-de-search-fund",
    "title": "Analisador de search fund (search fund analyzer) | MergeDesk",
    "desc": "Analisador de search fund com IA: receita, EBITDA, margem, crescimento, recorrência e concentração de clientes de cada empresa, em minutos, no Brasil.",
    "eyebrow": "Analisador de search fund",
    "h1": "Analisador de <em>search fund</em>: o que é, o que avalia e como usar",
    "lead": "Um analisador de search fund (em inglês, <i>search fund analyzer</i>) é uma ferramenta usada por searchers, investidores de search fund e equipes de M&amp;A para avaliar se uma empresa-alvo se encaixa nos critérios de aquisição. O <b>MergeDesk</b> é um analisador de search fund feito para o Brasil: lê o teaser, o CIM e o modelo financeiro, aplica os critérios do fundo e entrega o Scorecard e o PIM (Preliminary Investment Memorandum) em minutos.",
    "img": ("slide-scorecard.webp", "Scorecard do MergeDesk com critérios de setor, financeiros e de negócio de uma empresa-alvo"),
    "img2": ("analise-resultado.webp", "Resultado de uma análise no MergeDesk com veredito e o PDF gerado"),
    "sections": [
      ("O que é um analisador de search fund", [
        "É o conjunto de critérios, e a ferramenta que os aplica, para decidir rapidamente se uma empresa merece avançar no funil de aquisição. Pode ser uma planilha, um framework próprio do fundo ou um software. O objetivo é sempre o mesmo: <b>triar muitas empresas com o mesmo padrão</b> e gastar tempo de análise e dinheiro de due diligence só nas que fazem sentido.",
        "No modelo de search fund, o searcher avalia dezenas ou centenas de oportunidades até encontrar a empresa certa. Sem um analisador consistente, cada deal é julgado de um jeito, e a comparação entre eles fica difícil.",
      ]),
      ("Principais critérios avaliados", [
        "<b>Tamanho e receita:</b> se a empresa está na faixa de porte que o fundo consegue comprar e administrar.",
        "<b>EBITDA e margem EBITDA:</b> geração de caixa para pagar a dívida da aquisição. Margens baixas são um dos sinais de alerta mais comuns.",
        "<b>Crescimento:</b> da empresa e do setor. Crescimento baixo reduz o potencial de valorização até a saída.",
        "<b>Recorrência de receita:</b> contratos, assinaturas e serviços recorrentes dão previsibilidade.",
        "<b>Concentração de clientes e de fornecedores:</b> depender de poucos clientes aumenta o risco do negócio.",
        "<b>Fragmentação do mercado:</b> mercados fragmentados permitem crescer e fazer aquisições complementares.",
        "<b>Necessidade de capital (capex):</b> investimento pesado e recorrente consome a geração de caixa.",
        "<b>Valuation (EV/EBITDA):</b> o preço pedido comparado com <a href=\"/multiplos-de-transacoes\">transações comparáveis</a> do setor.",
        "Cada fundo define os seus limites. No MergeDesk, cinco desses pontos funcionam como deal-breakers e o veredito sai por regra: dois ou mais resultam em PASS.",
      ]),
      ("Planilha ou software?", [
        "<b>Planilha:</b> barata e flexível, mas exige ler o CIM inteiro, digitar os números e pesquisar o setor à mão para cada empresa. O critério tende a variar de analista para analista.",
        "<b>Software com IA, como o MergeDesk:</b> lê o material do broker, extrai os números com a fonte de cada um, pesquisa o mercado, preenche o Scorecard e o PIM no template do fundo e aponta os riscos e as perguntas para o broker. Tudo no mesmo padrão, em minutos.",
      ]),
      ("Como o MergeDesk funciona como analisador", [
        "<b>1.</b> Você arrasta o teaser, o CIM e o modelo financeiro (PDF, Excel, PowerPoint ou imagem).",
        "<b>2.</b> O app extrai os dados financeiros e pesquisa o setor no Brasil.",
        "<b>3.</b> Gera o Scorecard com Sim, Não ou \"a confirmar\" em cada critério, com justificativa.",
        "<b>4.</b> Dá o veredito (PASS ou FURTHER EXPLORE), o red team e as perguntas ao broker, e monta o PIM em PDF, com a fonte de cada item.",
        "Além do analisador, o app traz <a href=\"/estudo-setorial\">estudo setorial</a>, <a href=\"/raio-x-juridico\">triagem jurídica por CNPJ</a> e <a href=\"/prospeccao-de-empresas\">prospecção de empresas</a> para originar novos deals.",
      ]),
    ],
    "faq": [
      ("O que é um analisador de search fund?", "É uma ferramenta, planilha ou framework que aplica os critérios de aquisição de um search fund (porte, margem EBITDA, crescimento, recorrência, concentração de clientes, fragmentação do mercado e capex) para decidir se uma empresa-alvo merece avançar. O MergeDesk é um analisador de search fund com IA, feito para o mercado brasileiro."),
      ("Existe analisador de search fund em português?", "Sim. O MergeDesk funciona em português, com foco em empresas brasileiras e em todas as bases públicas disponíveis, e entrega o Scorecard e o PIM em PDF."),
      ("Qual a diferença entre uma planilha e um software analisador?", "A planilha depende de ler o CIM e digitar os dados à mão em cada deal. Um software como o MergeDesk lê o material automaticamente, aplica sempre os mesmos critérios, mostra a fonte de cada número e gera o memorando pronto."),
      ("Posso testar o MergeDesk de graça?", "Sim. O teste grátis libera até 3 análises completas ou 5 dias, sem cartão. Basta baixar o app em mergedesk.com.br."),
    ],
  },
  {
    "slug": "analise-de-cim",
    "title": "Análise de CIM com IA: do teaser ao Scorecard e PIM | MergeDesk",
    "desc": "Anexe CIM, teaser e modelo financeiro e receba em minutos o Scorecard e o PIM em PDF, com veredito, red team e Q&A para o vendedor.",
    "eyebrow": "Análise de CIM",
    "h1": "Análise de <em>CIM</em> com IA: do material do broker ao PIM em minutos",
    "lead": "O CIM (Confidential Information Memorandum) é o documento em que o vendedor apresenta a empresa. Ler, extrair os números e montar um memorando consome horas por deal. O MergeDesk faz isso em minutos, no padrão do seu fundo.",
    "img": ("analise-resultado.webp", "Resultado da análise de CIM no MergeDesk com veredito e PDF gerado"),
    "img2": ("slide-scorecard.webp", "Página de Scorecard com critérios de setor, financeiros e de negócio"),
    "sections": [
      ("O que você envia", [
        "O teaser, o CIM e o modelo financeiro do broker, em PDF, Excel, PowerPoint, CSV ou imagem. Arraste os arquivos, dê um codinome ao projeto e clique em Analisar.",
      ]),
      ("O que você recebe", [
        "<b>Scorecard:</b> critérios de setor (crescimento, fragmentação, ciclicidade), financeiros (crescimento de receita, recorrência, margem EBITDA, alavancagem, capex, EV) e de negócio (concentração de clientes e fornecedores, vantagem competitiva, custo de troca), marcados como Sim, Não ou a confirmar. Se o seu fundo olha outros números, como CAC ou churn, você cria até 6 limites próprios: a IA traz o número do material, com a fonte, e o app compara com o seu limite.",
        "<b>PIM em PDF:</b> tese de investimento, métricas financeiras-chave, riscos, produtos e serviços, modelo de negócio, mercado, clientes, concorrência, operações, fornecedores, equipe, regulação, crescimento e saída.",
        "<b>Veredito por regra:</b> os deal-breakers são definidos; dois ou mais resultam em PASS. Todos os projetos são julgados do mesmo jeito.",
        "<b>Red team e perguntas ao broker:</b> os pontos fracos do deal e a lista do que precisa ser esclarecido antes de avançar.",
        "<b>Q&amp;A em Excel:</b> com um clique em Gerar Q&amp;A, o app monta de 30 a 45 perguntas ao vendedor, organizadas por tópico (transação, comercial, operacional, financeiro, fiscal, jurídico, tecnologia e outros), com ID e coluna de status, prontas para o data request.",
      ]),
      ("Rastreável e transparente", [
        "Cada item do relatório traz a origem: a página do CIM, a aba da planilha ou o link da página consultada, listado no fim do PDF. Quando o dado não está no material, o app diz que não encontrou, em vez de inventar.",
      ]),
    ],
    "faq": [
      ("Quanto tempo leva uma análise de CIM?", "De 2 a 5 minutos por empresa, com a IA incluída no plano."),
      ("Quais arquivos posso enviar?", "PDF, Excel (.xlsx e .xlsm), CSV, PowerPoint, texto e imagens. Quanto mais completo o material, menos campos ficam como não informados."),
      ("Em que formato sai o relatório?", "Em PDF, com todas as páginas em paisagem. Cada item termina com a fonte: a página do CIM, a aba da planilha ou o link da página consultada, e a última seção lista os documentos e os links usados."),
      ("Posso usar os critérios do meu fundo?", "Sim. Em Config, na Tese do fundo, você ajusta os critérios do Scorecard e cria até 6 limites próprios, como CAC ou churn. A IA traz o número do material, com a fonte; o app compara com o seu limite e marca Sim, Não ou a confirmar. Se o material não trouxer o dado, o item fica a confirmar e vira pergunta ao vendedor."),
      ("O que é o Q&A gerado pelo app?", "Uma planilha de perguntas ao vendedor feita a partir do CIM e da análise: cada pergunta tem ID, tópico e status, para acompanhar as respostas até o fechamento. A planilha sai sem marca, pronta para enviar."),
      ("Meus documentos ficam com vocês?", "Não. Os arquivos e relatórios ficam no seu computador. Para gerar a análise, o conteúdo é enviado, criptografado, à IA do MergeDesk só para processar o pedido, e não fica guardado com a gente."),
    ],
  },
  {
    "slug": "estudo-setorial",
    "title": "Estudo setorial com IA: relatório de mercado em minutos | MergeDesk",
    "desc": "Estudo setorial completo em PDF: tamanho de mercado, crescimento, concorrência, M&A, cinco forças de Porter, regulação, riscos e teses de investimento.",
    "eyebrow": "Estudo setorial",
    "h1": "Estudo <em>setorial</em> completo, em PDF, em poucos minutos",
    "lead": "Antes de originar ou avaliar uma empresa, é preciso entender o setor. O MergeDesk pesquisa o mercado brasileiro e entrega um relatório padronizado, com fonte em cada achado.",
    "img": ("estudo-resultado.webp", "Estudo setorial gerado pelo MergeDesk pronto para abrir em PDF"),
    "img2": ("estudo-autocomplete.webp", "Campo de setor com sugestões automáticas no MergeDesk"),
    "sections": [
      ("O que entra em cada estudo", [
        "Sumário executivo com a conclusão, definição e segmentação do setor, cadeia de valor, tamanho de mercado e crescimento em cenários, contexto macro, cenário competitivo e atividade de M&amp;A, cinco forças de Porter, estrutura de custos e economics, tecnologia e tendências, regulação e ESG, nuances regionais, matriz de riscos e teses acionáveis para investidores.",
      ]),
      ("Para que serve", [
        "<b>Construir teses:</b> escolher em quais setores procurar empresas.",
        "<b>Preparar reuniões:</b> chegar à conversa com o vendedor ou o broker entendendo o mercado.",
        "<b>Comitê de investimento:</b> anexar o contexto setorial ao memorando do deal.",
      ]),
    ],
    "faq": [
      ("De onde vêm os dados do estudo?", "De fontes públicas: órgãos oficiais, associações setoriais, agências reguladoras e imprensa especializada. As fontes são citadas no relatório e estimativas ficam sinalizadas."),
      ("Quanto tempo leva?", "Alguns minutos. O relatório sai em PDF padronizado, pronto para compartilhar."),
      ("Funciona para qualquer setor?", "Sim. Digite o setor (o campo sugere nomes enquanto você escreve) e o app monta o estudo para o mercado brasileiro."),
    ],
  },
  {
    "slug": "multiplos-de-transacoes",
    "title": "Múltiplos de transações (EV/EBITDA e EV/Receita) no Brasil | MergeDesk",
    "desc": "Transações comparáveis de M&A pelo CNPJ: EV/EBITDA, EV/Receita, mediana, mínimo e máximo, fonte por linha e valuation implícito da empresa.",
    "eyebrow": "Múltiplos de transações",
    "h1": "Múltiplos de <em>transações comparáveis</em> para ancorar o valuation",
    "lead": "Quanto o mercado paga por empresas parecidas? O MergeDesk identifica o setor exato pelo CNPJ, busca transações precedentes e monta a tabela de múltiplos com fonte em cada linha.",
    "img": ("transacoes-resultado.webp", "Tabela de transações comparáveis com múltiplos EV/EBITDA e EV/Receita no MergeDesk"),
    "sections": [
      ("Como funciona", [
        "Você informa o CNPJ da empresa-alvo e, se quiser, a receita e o EBITDA. O app identifica a atividade, busca transações de M&amp;A de empresas semelhantes (com foco no Brasil e no exterior quando faltam dados) e calcula os múltiplos.",
      ]),
      ("O que você recebe", [
        "<b>Tabela de transações:</b> data, empresa-alvo, comprador, participação, valor da transação, receita e EBITDA, com link da fonte em cada linha. Valores não divulgados aparecem como n.d.",
        "<b>Resumo dos múltiplos:</b> EV/EBITDA e EV/Receita com mediana, mínimo e máximo.",
        "<b>Valuation implícito:</b> o valor da empresa-alvo calculado pela mediana dos múltiplos.",
      ]),
    ],
    "faq": [
      ("Os múltiplos são confiáveis?", "Cada transação vem com a fonte. Use os múltiplos como referência de mercado e confirme os dados relevantes antes de decidir."),
      ("E se não houver transações no Brasil?", "O app amplia a busca para o exterior quando faltam dados brasileiros e sinaliza a origem de cada transação."),
    ],
  },
  {
    "slug": "raio-x-juridico",
    "title": "Due diligence jurídica por CNPJ: processos, dívidas e sanções | MergeDesk",
    "desc": "Raio-X jurídico pelo CNPJ da empresa e dos sócios: processos, dívida ativa, embargos, certidões e sanções, com a fonte de cada achado.",
    "eyebrow": "Raio-X Jurídico",
    "h1": "Triagem <em>jurídica por CNPJ</em> antes de gastar com due diligence",
    "lead": "Descobrir tarde um passivo trabalhista ou uma sanção custa caro. O Raio-X Jurídico varre o histórico de passivos e riscos da empresa e dos sócios e organiza tudo em uma matriz de risco.",
    "img": ("raiox-resultado.webp", "Matriz de risco jurídico por categoria no Raio-X do MergeDesk"),
    "sections": [
      ("O que é verificado", [
        "Fiscal, trabalhista, cível, recuperação judicial, protestos, ambiental, sanções, criminal e reputação, para a empresa e para os sócios.",
        "<b>Todas as bases públicas disponíveis já incluídas, sem chave:</b> certidões, dívida ativa (matriz e filiais), autos de infração e embargos ambientais, cadastro do trabalho escravo, sanções, contratos públicos e sócios expostos politicamente (PEP).",
      ]),
      ("O que você recebe", [
        "<b>Matriz de risco:</b> severidade por categoria (alta, média, baixa ou nenhuma).",
        "<b>Achados detalhados:</b> descrição, número do processo, órgão, valor, status e link da fonte.",
        "<b>Checagem rápida grátis:</b> em segundos, pelo CNPJ: certidões, dívida ativa, embargos ambientais, trabalho escravo, sanções, contratos públicos e PEP.",
      ]),
    ],
    "faq": [
      ("O Raio-X substitui a due diligence jurídica?", "Não. É uma triagem inicial para priorizar deals e antecipar riscos. A due diligence com advogados continua necessária nos deals que avançam."),
      ("Ausência de achados significa que não há passivos?", "Não necessariamente. O app consulta fontes públicas; ausência de achado não é prova de inexistência."),
    ],
  },
  {
    "slug": "prospeccao-de-empresas",
    "title": "Prospecção de empresas por CNAE para aquisição | MergeDesk",
    "desc": "Encontre empresas para comprar: filtre por CNAE, região, porte, idade e os critérios da sua tese e exporte a lista para Excel.",
    "eyebrow": "Prospecção de empresas",
    "h1": "Prospecção de empresas por <em>CNAE</em> para originar deals proprietários",
    "lead": "Nem todo bom deal chega pelo broker. A Prospecção filtra as empresas de todas as bases públicas disponíveis pelos critérios da sua tese e entrega uma lista pronta para o contato.",
    "img": ("prospeccao.webp", "Tela de prospecção de empresas por CNAE no MergeDesk"),
    "sections": [
      ("Como funciona", [
        "Escolha as atividades (CNAE), os estados e as cidades, o porte, o tempo de empresa e outros critérios. O app aplica os critérios da sua tese e separa as empresas em aprovadas, a avaliar e excluídas.",
        "A busca roda no seu computador, sobre todas as bases públicas disponíveis, sem custo de IA. Depois, é possível enriquecer a lista com pesquisa na web.",
      ]),
      ("Para que serve", [
        "<b>Originação proprietária:</b> abordar empresas antes que estejam à venda.",
        "<b>Buy-and-build:</b> mapear operadores regionais para aquisições complementares.",
        "<b>Dimensionar o mercado:</b> saber quantas empresas existem por atividade, porte e região.",
      ]),
    ],
    "faq": [
      ("De onde vem a base de empresas?", "De todas as bases públicas disponíveis de empresas."),
      ("A prospecção usa IA?", "O filtro roda localmente, sem custo de IA. O enriquecimento opcional da lista usa pesquisa na web."),
    ],
  },
  {
    "slug": "prospeccao-de-investidores",
    "title": "Prospecção de investidores para fundos de PE e search funds | MergeDesk",
    "desc": "Quem investe em fundos de private equity e venture no Brasil: family offices, bancos, gestoras e fundos de pensão, com histórico por setor e cheque médio.",
    "eyebrow": "Prospecção de investidores",
    "h1": "Prospecção de <em>investidores</em> para fundos de PE e search funds",
    "lead": "Captar um fundo, um search fund ou um coinvestimento começa por uma pergunta: quem já investe em fundos como o seu? A Prospecção de investidores cruza todas as bases públicas disponíveis e mostra quem aplica em fundos de private equity e venture no Brasil, em quais setores, com que tamanho de cheque e se está investindo agora.",
    "img": ("investidores.webp", "Prospecção de investidores no MergeDesk: investidores com histórico em agro e os fundos de PE em que cada um aplica"),
    "sections": [
      ("Quem você encontra", [
        "<b>Investidores (LPs):</b> family offices e multi-family offices, bancos e private banks, gestoras com fundos de fundos, fundos de pensão e seguradoras que aplicam em fundos de PE.",
        "<b>Gestoras de PE:</b> quem levanta fundos de participações (FIPs e Fiagros), com o tamanho dos fundos, o ano do último fundo e o perfil dos cotistas: pessoas físicas, fundos de pensão, previdência de servidores, investidores estrangeiros, seguradoras e outros fundos. Servem como coinvestidores, parceiros ou compradores.",
      ]),
      ("Os filtros que importam na captação", [
        "<b>Setor:</b> histórico em agro, infraestrutura, energia, tecnologia e venture, saúde, educação, imobiliário, serviços financeiros, indústria, logística, varejo e mineração. Dá para pedir só quem tem o setor como foco.",
        "<b>Estratégia:</b> venture e capital semente, growth e buyout, infraestrutura, Fiagro de participações, ESG e impacto, fundo de fundos e search fund.",
        "<b>Tamanho:</b> quanto o investidor tem hoje em fundos de PE e o ticket médio por fundo.",
        "<b>Atividade e perfil:</b> quem entrou em fundo novo nos últimos 12 meses, quem já apoiou gestora estreante e o tipo de investidor.",
      ]),
      ("De onde vêm os dados", [
        "De todas as bases públicas disponíveis: o cadastro de fundos, o informe dos fundos de investimento em participações (capital comprometido e cotistas por tipo) e a carteira mensal de todos os fundos do Brasil, que mostra quais fundos aplicam em cotas de fundos de PE. O histórico cobre os últimos três anos.",
        "A base é baixada uma vez para o seu computador e a busca é instantânea. A Prospecção de investidores não usa análises do plano.",
        "O setor de cada fundo é indicado pelo nome e pelo tipo do fundo (por exemplo, Fiagro, Agro ou Infraestrutura). Só aparecem empresas: gestores pessoa física ficam de fora.",
      ]),
      ("Para que serve", [
        "<b>Captar o primeiro fundo ou o próximo:</b> montar a lista de LPs com histórico no seu setor e no seu tamanho.",
        "<b>Search fund:</b> encontrar family offices e gestoras que já investem em fundos de participações para o capital de busca e a aquisição.",
        "<b>Coinvestimento e venda:</b> achar gestoras ativas no setor do deal, que podem coinvestir ou comprar.",
      ]),
    ],
    "faq": [
      ("De onde vêm os dados dos investidores?", "De todas as bases públicas disponíveis: cadastro de fundos, informe dos fundos de investimento em participações e composição da carteira dos fundos, que mostra quem aplica em cotas de fundos de PE."),
      ("A prospecção de investidores usa análises do plano?", "Não. A base é baixada para o seu computador e a busca roda localmente, sem custo de IA."),
      ("Dá para ver quem já investiu em agro?", "Sim. Escolha o setor Agro e o app lista os investidores que aplicam ou aplicaram nos últimos três anos em fundos de participações e Fiagros de agro, com o valor em reais e os fundos de cada um."),
      ("Aparecem os nomes dos cotistas pessoa física?", "Não. As bases públicas trazem o número de cotistas por tipo, não os nomes. O app mostra apenas empresas: gestoras, family offices, bancos, fundos de pensão e seguradoras."),
    ],
  },
  {
    "slug": "lista-de-compradores",
    "title": "Lista de compradores para venda de empresas (sell-side M&A) | MergeDesk",
    "desc": "Lista de compradores para um mandato de venda pelo CNPJ: estratégicos, grupos consolidadores e fundos de PE, com nota de 0 a 100 e o motivo de cada um.",
    "eyebrow": "Lista de compradores",
    "h1": "Lista de <em>compradores</em> para o seu mandato de venda, em minutos",
    "lead": "Num processo de venda, a lista de compradores define o resultado: quem não é chamado não faz oferta. O MergeDesk cruza todas as bases públicas disponíveis e mostra quem tem motivo para comprar a empresa, do estratégico do mesmo setor ao fundo de private equity que já investe nele.",
    "img": ("compradores.webp", "Lista de compradores no MergeDesk com estratégicos, grupos consolidadores e fundos de PE, nota e motivo"),
    "img2": ("compradores-grupos.webp", "Grupos consolidadores que já controlam várias empresas do setor, na Lista de compradores do MergeDesk"),
    "sections": [
      ("Como funciona", [
        "Informe o CNPJ da empresa à venda. Num mandato confidencial, basta escolher o setor (CNAE), a região e o porte. O app identifica a atividade, procura quem atua no mesmo mercado ou em mercados vizinhos e monta a lista em segundos.",
        "A busca roda no seu computador, sobre todas as bases públicas disponíveis. Não usa IA e não conta análises do plano.",
      ]),
      ("Quem aparece na lista", [
        "<b>Compradores estratégicos:</b> empresas que se parecem de verdade com a que está à venda. O app compara o perfil de atividades inteiro (CNAE principal e secundários), dá peso menor aos CNAEs genéricos, que empresas de qualquer ramo declaram, e encontra as atividades que costumam andar junto com a da empresa. Entram quem faz a mesma coisa, quem faz algo vizinho e compraria para complementar o próprio negócio, e cada um vem com o percentual de semelhança.",
        "<b>Grupos consolidadores:</b> holdings e empresas que já são sócias de várias empresas do setor, o sinal mais claro de quem compra para consolidar.",
        "<b>Fundos de private equity:</b> gestoras com investida no setor, de forma direta ou por meio de uma holding, a partir da carteira pública dos fundos de participações.",
      ]),
      ("Nota de 0 a 100, com o motivo", [
        "Cada comprador recebe uma nota de aderência e os motivos que a explicam: mesmo setor, porte maior, presença na mesma região, número de empresas do setor no grupo, investidas do fundo. Assim fica fácil priorizar quem chamar primeiro.",
        "A lista sai em Excel e é guardada na pasta do deal, junto com a análise, o Raio-X e o Q&amp;A.",
      ]),
      ("Para quem é", [
        "<b>Boutiques de M&amp;A e assessores:</b> montar a long list do mandato de venda e justificar cada nome para o cliente.",
        "<b>Fundos de PE e search funds:</b> preparar a saída de uma empresa do portfólio, ou entender quem disputa os mesmos ativos.",
        "<b>Empresários:</b> saber quem são os compradores naturais do próprio negócio antes de contratar um assessor.",
      ]),
    ],
    "faq": [
      ("De onde vêm os dados dos compradores?", "De todas as bases públicas disponíveis: atividade, porte, região e quadro societário de pessoas jurídicas, fundos de participações e as carteiras dos fundos."),
      ("A lista de compradores usa análises do plano?", "Não. A busca roda no seu computador, sem IA e sem custo por uso."),
      ("Dá para usar sem revelar a empresa à venda?", "Sim. Num mandato confidencial, escolha só o setor, a região e o porte, sem informar o CNPJ."),
      ("Aparecem nomes de pessoas físicas?", "Não. O app mostra apenas empresas: estratégicos, holdings e gestoras de fundos."),
    ],
  },
]

# página geral do mercado: vem primeiro no rodapé e nas listas de páginas relacionadas
PE = {
    "slug": "private-equity-e-ma",
    "title": "Software para private equity e M&A no Brasil | MergeDesk",
    "desc": "IA para private equity, boutiques de M&A, family offices, corporate development e search funds: análise de CIM, estudo setorial, múltiplos e due diligence.",
    "eyebrow": "Private equity e M&A",
    "h1": "Software para <em>private equity e M&amp;A</em>: mais deals avaliados, com a tese do seu fundo",
    "lead": "Gestoras de private equity, boutiques de M&amp;A, family offices, times de corporate development e search funds fazem o mesmo trabalho de fundo: entender uma empresa, o setor dela, quanto o mercado paga e quais riscos ela carrega. O MergeDesk faz esse trabalho em minutos, com IA integrada e bases públicas brasileiras, seguindo os critérios do seu fundo.",
    "img": ("dashboard.webp", "Painel do deal-flow do MergeDesk com análises, mapa por estado e veredito"),
    "img2": ("slide-scorecard.webp", "Scorecard do MergeDesk com os critérios da tese do fundo"),
    "sections": [
      ("Para quem é", [
        "<b>Gestoras de private equity:</b> triar o deal-flow, montar o memorando para o comitê e levantar riscos antes de contratar a diligência.",
        "<b>Boutiques de M&amp;A:</b> preparar o material do mandato, achar compradores estratégicos, grupos consolidadores e fundos, e embasar o valuation com transações comparáveis.",
        "<b>Family offices e corporate development:</b> avaliar aquisições e coinvestimentos com o mesmo rigor de um fundo, sem montar uma equipe para isso.",
        "<b>Search funds:</b> avaliar dezenas de empresas até achar a certa e captar investidores para a busca e a aquisição.",
      ]),
      ("A tese do seu fundo, não um padrão genérico", [
        "Você define os critérios: teto de Enterprise Value, margem EBITDA mínima, crescimento, alavancagem, concentração de clientes, CapEx, receita recorrente, faixa de porte, setores e região. Há perfis prontos de private equity, growth e search fund, e tudo pode ser ajustado.",
        "Você também escolhe quais pontos derrubam um deal e quantos bastam para descartá-lo. Toda análise segue esses critérios, e cada relatório guarda a tese que usou.",
      ]),
      ("O que o MergeDesk faz", [
        "<b>Análise do CIM:</b> lê o teaser, o CIM e o modelo financeiro e entrega o Scorecard e o PIM (Preliminary Investment Memorandum) em PDF, com veredito por regra, red team e o Q&amp;A para o vendedor. <a href=\"/analise-de-cim\">Saiba mais</a>.",
        "<b>Estudo setorial:</b> relatório completo do setor em PDF, com mercado, concorrência, M&amp;A, cinco forças e riscos. <a href=\"/estudo-setorial\">Saiba mais</a>.",
        "<b>Múltiplos de transações:</b> transações comparáveis com EV/EBITDA e EV/Receita e o valuation implícito. <a href=\"/multiplos-de-transacoes\">Saiba mais</a>.",
        "<b>Raio-X Jurídico:</b> passivos e sanções em todas as bases públicas disponíveis, pelo CNPJ, antes da due diligence completa. <a href=\"/raio-x-juridico\">Saiba mais</a>.",
        "<b>Prospecção de empresas e de investidores:</b> alvos e investidores de fundos de PE em todas as bases públicas disponíveis. <a href=\"/prospeccao-de-empresas\">Empresas</a> · <a href=\"/prospeccao-de-investidores\">Investidores</a>.",
        "<b>Lista de compradores:</b> no sell-side, estratégicos parecidos com a empresa, grupos consolidadores e fundos de PE do setor. <a href=\"/lista-de-compradores\">Saiba mais</a>.",
        "<b>Pipeline de deals:</b> de Triagem a LOI, com a pasta de cada empresa, notas da equipe e o relatório para investidores.",
      ]),
    ],
    "faq": [
      ("Serve para fundos que não são search fund?", "Sim. O app é usado por gestoras de private equity, boutiques de M&amp;A, family offices, corporate development e search funds. Os critérios do Scorecard seguem a tese do seu fundo, com perfis prontos e ajuste fino de cada limite."),
      ("Os critérios de análise são configuráveis?", "Sim. Em Configurações › Tese do fundo você define os limites de cada critério, quais deal-breakers derrubam um deal, quantos bastam para o descarte, a faixa de porte, os setores e a região."),
      ("Funciona com empresas brasileiras?", "Sim. A pesquisa, os relatórios e a interface são em português, com foco no mercado brasileiro e em todas as bases públicas disponíveis."),
    ],
}
_SF = ("search-fund", "analisador-de-search-fund")      # search fund é um dos públicos: as páginas dele vêm por último
PAGES = [PE] + [p for p in PAGES if p["slug"] not in _SF] + [p for p in PAGES if p["slug"] in _SF]

ALL = [(p["slug"], p["eyebrow"]) for p in PAGES]

CSS = """
:root{--ink:#0B0D12;--ink-2:#0E1119;--line:rgba(242,239,234,.13);--line-2:rgba(242,239,234,.24);--fg:#F2EFEA;--mut:rgba(242,239,234,.68);--dim:rgba(242,239,234,.45);--gold:#D6B27C;--sans:'Poppins',system-ui,-apple-system,'Segoe UI',Arial,sans-serif}
*{box-sizing:border-box} html{-webkit-text-size-adjust:100%} body{margin:0;background:var(--ink);color:var(--fg);font:300 17px/1.75 var(--sans);-webkit-font-smoothing:antialiased;overflow-x:hidden}
a{color:var(--gold)} img{max-width:100%;height:auto;display:block}
.top{position:sticky;top:0;z-index:50;display:flex;align-items:center;justify-content:space-between;gap:14px;padding:16px clamp(16px,4vw,40px);border-bottom:1px solid var(--line);background:rgba(11,13,18,.9);backdrop-filter:blur(12px)}
.brand{color:var(--fg);text-decoration:none;font-weight:500;letter-spacing:.3em;font-size:13px}
.top nav{display:flex;gap:18px;align-items:center;flex-wrap:wrap} .top nav a{color:var(--mut);text-decoration:none;font-size:14px} .top nav a:hover{color:var(--fg)}
.btn{display:inline-flex;align-items:center;gap:8px;padding:12px 20px;border-radius:999px;border:1px solid var(--line-2);color:var(--fg);text-decoration:none;font:500 15px/1 var(--sans)}
.btn.pri{background:var(--gold);border-color:var(--gold);color:#1B1407}
.wrap{max-width:1040px;margin:0 auto;padding:0 clamp(16px,4vw,40px)}
.crumbs{font-size:13px;color:var(--dim);margin:26px 0 0} .crumbs a{color:var(--dim)}
.hero{padding:clamp(24px,5vw,56px) 0 20px}
.eyebrow{font:500 12px/1.4 var(--sans);letter-spacing:.2em;text-transform:uppercase;color:var(--gold)}
h1{font:300 clamp(32px,4.6vw,54px)/1.1 var(--sans);margin:14px 0 16px;letter-spacing:-.01em} h1 em{font-style:normal;color:var(--gold)}
.lead{color:var(--mut);font-size:clamp(17px,1.7vw,20px);max-width:820px;margin:0}
.cta{display:flex;gap:12px;flex-wrap:wrap;margin:26px 0 0}
figure{margin:34px 0} figure img{border-radius:14px;border:1px solid var(--line-2);background:#F6F4EE} figcaption{font-size:13.5px;color:var(--dim);margin-top:8px}
h2{font:400 clamp(24px,2.6vw,32px)/1.25 var(--sans);margin:44px 0 12px}
section p{color:var(--mut);margin:0 0 12px} section p b{color:var(--fg);font-weight:500}
.faq details{border-bottom:1px solid var(--line)} .faq summary{cursor:pointer;list-style:none;padding:14px 0;display:flex;justify-content:space-between;gap:14px}
.faq summary::-webkit-details-marker{display:none} .faq summary::after{content:"+";color:var(--gold);font-size:20px;line-height:1} .faq details[open] summary::after{content:"–"}
.faq p{color:var(--mut);margin:0 0 16px}
.more{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:18px 0 0}
.more a{display:block;padding:16px 18px;border:1px solid var(--line);border-radius:14px;color:var(--fg);text-decoration:none;background:var(--ink-2)} .more a:hover{border-color:var(--gold)}
.more span{display:block;font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--gold);margin-bottom:4px}
.end{margin:56px 0 0;padding:34px 24px;text-align:center;border:1px solid rgba(214,178,124,.35);border-radius:18px;background:linear-gradient(180deg,rgba(214,178,124,.08),transparent 60%),var(--ink-2)}
.end h2{margin:0 0 8px} .end p{color:var(--mut);margin:0} .end .cta{justify-content:center}
footer{text-align:center;color:var(--dim);font-size:13px;padding:30px 16px 44px;border-top:1px solid var(--line);margin-top:60px} footer a{color:inherit}
@media(max-width:640px){.top nav a.hide-s{display:none}}
"""


def page(p):
    url = f"{BASE}/{p['slug']}"
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage",
              "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in p["faq"]]}
    crumbs_ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "MergeDesk", "item": BASE + "/"},
        {"@type": "ListItem", "position": 2, "name": p["eyebrow"], "item": url}]}
    secs = "".join(f"<section><h2>{t}</h2>" + "".join(f"<p>{x}</p>" for x in ps) + "</section>" for t, ps in p["sections"])
    img2 = (f'<figure><img src="/assets/img/{p["img2"][0]}" alt="{html.escape(p["img2"][1])}" loading="lazy" width="1600" height="900" />'
            f'<figcaption>{html.escape(p["img2"][1])}.</figcaption></figure>') if p.get("img2") else ""
    faq = "".join(f"<details><summary>{html.escape(q)}</summary><p>{html.escape(a)}</p></details>" for q, a in p["faq"])
    more = "".join(f'<a href="/{s}"><span>{html.escape(e)}</span>Ver página</a>' for s, e in ALL if s != p["slug"])
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(p['title'])}</title>
<meta name="description" content="{html.escape(p['desc'])}" />
<link rel="canonical" href="{url}" />
<meta name="robots" content="index,follow,max-image-preview:large" />
<meta property="og:type" content="website" />
<meta property="og:locale" content="pt_BR" />
<meta property="og:site_name" content="MergeDesk" />
<meta property="og:title" content="{html.escape(p['title'])}" />
<meta property="og:description" content="{html.escape(p['desc'])}" />
<meta property="og:url" content="{url}" />
<meta property="og:image" content="{BASE}/assets/og-image.png?v=3" />
<meta name="twitter:card" content="summary_large_image" />
<meta name="theme-color" content="#0B0D12" />
<link rel="icon" href="/favicon.ico" sizes="any" />
<link rel="icon" type="image/svg+xml" href="/assets/favicon.svg" />
<link rel="icon" type="image/png" sizes="96x96" href="/assets/favicon-96.png" />
<link rel="icon" type="image/png" sizes="48x48" href="/assets/favicon-48.png" />
<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@300;400;500&display=swap" rel="stylesheet" />
<script type="application/ld+json">{json.dumps(crumbs_ld, ensure_ascii=False)}</script>
<script type="application/ld+json">{json.dumps(faq_ld, ensure_ascii=False)}</script>
<style>{CSS}</style>
</head>
<body>
<header class="top"><a class="brand" href="/">MERGEDESK</a>
<nav><a class="hide-s" href="/#ferramentas">Ferramentas</a><a class="hide-s" href="/#planos">Planos</a><a class="hide-s" href="/tutorial">Tutorial</a><a class="btn pri" href="/#acesso">Testar grátis</a></nav></header>
<main class="wrap">
<nav class="crumbs" aria-label="Você está em"><a href="/">MergeDesk</a> › {html.escape(p['eyebrow'])}</nav>
<div class="hero"><span class="eyebrow">{html.escape(p['eyebrow'])}</span><h1>{p['h1']}</h1><p class="lead">{p['lead']}</p>
<div class="cta"><a class="btn pri" href="/#acesso">Testar grátis: 3 análises</a><a class="btn" href="/#planos">Ver planos</a></div></div>
<figure><img src="/assets/img/{p['img'][0]}" alt="{html.escape(p['img'][1])}" width="1600" height="900" /><figcaption>{html.escape(p['img'][1])}.</figcaption></figure>
{secs}
{img2}
<section class="faq"><h2>Perguntas frequentes</h2>{faq}</section>
<section><h2>Outras ferramentas do MergeDesk</h2><div class="more">{more}</div></section>
<div class="end"><h2>Teste com os seus deals</h2><p>3 análises completas ou 5 dias, sem cartão de crédito.</p>
<div class="cta"><a class="btn pri" href="/#acesso">Baixar e testar grátis</a><a class="btn" href="/tutorial">Ver o tutorial</a></div></div>
</main>
<footer>MergeDesk · CNPJ 67.715.244/0001-21 · <a href="/">Início</a> · <a href="/tutorial">Tutorial</a> · <a href="/privacidade">Privacidade</a> · <a href="https://www.linkedin.com/company/mergedesk/" target="_blank" rel="noopener">LinkedIn</a></footer>
</body>
</html>
"""


for p in PAGES:
    (SITE / f"{p['slug']}.html").write_text(page(p), encoding="utf-8")
    print("ok", p["slug"])
