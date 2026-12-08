"""Gera as sugestões do campo Setor (Estudo setorial e Investidas PE). Não usa internet nem IA.

Saídas:
- static/data/setores_cnae.json: os 4 níveis da CNAE do IBGE, do mais largo ao mais fino:
  setor (divisão, 87), subsetor (grupo, 285), atividade (classe, 673) e atividade detalhada (subclasse, 1.332).
  Cada atividade detalhada leva o que ela "compreende" segundo o IBGE (cerca de 17 mil descrições) e os
  apelidos de mercado, para a busca achar "laboratório de análise de alimentos" mesmo sem estar no nome.
  Nome repetido entre níveis aparece uma vez só (fica a classe; depois a subclasse, o grupo e a divisão).
- static/data/setores_nicho.json: os nichos escritos à mão (como o mercado chama o negócio).
- assets/cnae_classes.json, chave "nichos": nicho -> código CNAE (classe de 5 dígitos ou subclasse de 7),
  para o Estudo puxar os números do IBGE e da RAIS do nicho escolhido.

Fontes (já no app): assets/cnae_classes.json (classes, grupos e divisões, IBGE/CONCLA) e
static/data/cnae_busca.json (subclasses e atividades, gerado por scripts/gerar_cnae_busca.py).

Para acrescentar um nicho: pôr em NOVOS (nome sem "no Brasil", código conferido na lista do IBGE) e rodar.
O script recusa código que não existe. Nicho que já existe não muda de código.

Uso: python scripts/gerar_setores.py [--conferir]   (--conferir só lista cada nicho novo com o nome oficial do código)
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CLASSES = RAIZ / "assets" / "cnae_classes.json"
BUSCA = RAIZ / "static" / "data" / "cnae_busca.json"
SAIDA_CNAE = RAIZ / "static" / "data" / "setores_cnae.json"
SAIDA_NICHO = RAIZ / "static" / "data" / "setores_nicho.json"

# Nichos novos (04/12/2026). Só nomes de negócio, nunca de empresas.
NOVOS = [
    # saúde
    ("Laboratórios de anatomia patológica", "8640201"),
    ("Clínicas de hemodiálise e nefrologia", "8640203"),
    ("Clínicas de radioterapia", "8640211"),
    ("Clínicas de quimioterapia e infusão", "8640210"),
    ("Endoscopia e exames por métodos ópticos", "8640209"),
    ("Bancos de sangue e hemoterapia", "8640212"),
    ("Clínicas de ultrassonografia", "8640207"),
    ("Clínicas de ressonância magnética", "8640206"),
    ("Clínicas médicas especializadas", "8630503"),
    ("Clínicas populares e consultas a preço acessível", "8630503"),
    ("Telemedicina e consultas online", "8630503"),
    ("Clínicas de oftalmologia e cirurgia ambulatorial", "8630501"),
    ("Clínicas de vacinação", "8630506"),
    ("Clínicas de reprodução assistida", "8630507"),
    ("Clínicas de psicologia e saúde mental", "8650003"),
    ("Clínicas de fonoaudiologia", "8650006"),
    ("Clínicas de nutrição", "8650002"),
    ("Terapia ocupacional e terapias para autismo", "8650005"),
    ("Clínicas de dependência química", "87204"),
    ("Remoção de pacientes e ambulâncias", "8622400"),
    ("UTI móvel e atendimento de urgência", "8621601"),
    ("Planos de saúde regionais", "6550200"),
    ("Planos odontológicos", "6550200"),
    ("Corretoras de planos de saúde e benefícios", "6622300"),
    ("Óticas", "4774100"),
    ("Laboratórios ópticos (lentes)", "3250709"),
    ("Laboratórios de prótese dentária", "3250706"),
    ("Centros auditivos e aparelhos auditivos", "4773300"),
    ("Distribuição de produtos odontológicos", "4645103"),
    ("Distribuição de OPME (órteses, próteses e materiais especiais)", "4645102"),
    ("Manutenção de equipamentos médico-hospitalares", "3312103"),
    ("Locação de equipamentos médicos e hospitalares", "7729203"),
    ("Coleta e tratamento de resíduos de saúde", "3812200"),
    ("Farmácias e drogarias independentes", "4771701"),
    ("Medicamentos genéricos e similares", "2121101"),
    ("Medicamentos fitoterápicos", "2121103"),
    ("Medicamentos e vacinas veterinárias", "2122000"),
    ("Hospitais e clínicas veterinárias", "7500100"),
    ("Pet shops", "4789004"),
    ("Banho e tosa", "9609208"),
    ("Hotéis e creches para cães", "9609207"),
    ("Rações e petiscos para pets", "1066000"),
    # educação
    ("Creches particulares", "8511200"),
    ("Pré-escolas e educação infantil privada", "8512100"),
    ("Escolas particulares de ensino fundamental", "8513900"),
    ("Escolas particulares de ensino médio", "8520100"),
    ("Escolas bilíngues", "8513900"),
    ("Faculdades e centros universitários privados", "8531700"),
    ("Pós-graduação e MBA", "8533300"),
    ("Educação a distância (EAD) de nível superior", "8532500"),
    ("Cursos preparatórios para concursos", "8599605"),
    ("Cursos de informática e programação", "8599603"),
    ("Treinamento corporativo e desenvolvimento de líderes", "8599604"),
    ("Escolas de música", "8592903"),
    ("Escolas de natação e esportes", "8591100"),
    ("Escolas de dança", "8592901"),
    ("Escolas de aviação e pilotagem", "8599602"),
    ("Editoras de livros didáticos e sistemas de ensino", "5811500"),
    # serviços para empresas
    ("Terceirização de mão de obra", "7830200"),
    ("Trabalho temporário", "7820500"),
    ("Recrutamento e seleção (headhunting)", "7810800"),
    ("Portaria e recepção terceirizadas", "8111700"),
    ("Administração de condomínios", "6822600"),
    ("Jardinagem e paisagismo", "8130300"),
    ("Desentupidoras e limpeza técnica", "8129000"),
    ("Call center e atendimento terceirizado", "8220200"),
    ("BPO administrativo e de RH", "8211300"),
    ("Coworking e escritórios compartilhados", "8211300"),
    ("Guarda de documentos e arquivos", "5211702"),
    ("Digitalização e gestão eletrônica de documentos", "6311900"),
    ("Tradução e interpretação", "7490101"),
    ("Pesquisa de mercado e opinião", "7320300"),
    ("Agências de publicidade e marketing digital", "7311400"),
    ("Consultoria de gestão empresarial", "7020400"),
    ("Consultoria tributária e auditoria", "6920602"),
    ("Escritórios de advocacia empresarial", "6911701"),
    ("Engenharia consultiva e projetos", "7112000"),
    ("Topografia e georreferenciamento", "7119701"),
    ("Sondagens e perfurações geotécnicas", "4312600"),
    ("Laboratórios de análises ambientais (água, solo e ar)", "7120100"),
    ("Laboratórios de análise de alimentos", "7120100"),
    ("Laboratórios de ensaios de materiais e controle de qualidade", "7120100"),
    ("Inspeção veicular", "7120100"),
    ("Outsourcing de impressão", "7733100"),
    ("Locação de computadores e notebooks", "7733100"),
    ("Organização de feiras e congressos", "8230001"),
    ("Locação de palcos, tendas e estruturas para eventos", "7739003"),
    ("Locação de banheiros químicos", "7739003"),
    ("Locação de andaimes", "7732202"),
    ("Locação de veículos e terceirização de frotas", "7711000"),
    ("Locação de guindastes e içamento de cargas", "4399104"),
    ("Uniformes profissionais", "1413401"),
    ("Distribuição de EPIs e uniformes de segurança", "4642702"),
    ("Fabricação de EPIs", "3292202"),
    ("Sistemas de prevenção e combate a incêndio", "4322303"),
    ("Monitoramento de alarmes e câmeras", "8020001"),
    ("Transporte de valores", "8012900"),
    # construção e infraestrutura
    ("Impermeabilização", "4330401"),
    ("Pintura predial", "4330404"),
    ("Drywall, gesso e forros", "4330403"),
    ("Marmorarias", "2391503"),
    ("Pré-moldados de concreto", "2330301"),
    ("Blocos e artefatos de cimento", "2330302"),
    ("Concreteiras (concreto usinado)", "2330305"),
    ("Estruturas metálicas", "2511000"),
    ("Obras de saneamento (redes de água e esgoto)", "4222701"),
    ("Pavimentação e obras rodoviárias", "4211101"),
    ("Construção de redes de fibra óptica e telecom", "4221904"),
    ("Construção de redes de energia e subestações", "4221902"),
    ("Manutenção de redes de energia elétrica", "4221903"),
    ("Terraplenagem", "4313400"),
    ("Fundações e estaqueamento", "4391600"),
    ("Poços artesianos", "4399105"),
    ("Instalações elétricas e carregadores para veículos elétricos", "4321500"),
    ("Usinas solares e pequenas centrais hidrelétricas", "3511501"),
    ("Comercializadoras de energia (mercado livre)", "3513100"),
    # indústria
    ("Injeção de peças plásticas técnicas", "2229302"),
    ("Embalagens plásticas rígidas (PET e sopro)", "2222600"),
    ("Embalagens de papel-cartão (cartuchos)", "1732000"),
    ("Sacolas e embalagens de papel", "1731100"),
    ("Pallets e embalagens de madeira", "1623400"),
    ("Fundição de ferro e aço", "2451200"),
    ("Fundição de alumínio e metais não ferrosos", "2452100"),
    ("Estamparia de metais", "2532201"),
    ("Tratamento térmico e galvanoplastia", "2539002"),
    ("Ferramentas, moldes e matrizes", "2543800"),
    ("Válvulas e conexões industriais", "2813500"),
    ("Equipamentos hidráulicos e pneumáticos", "2812700"),
    ("Compressores de ar industriais", "2814301"),
    ("Refrigeração comercial e industrial (equipamentos)", "2823200"),
    ("Máquinas para a indústria de alimentos e bebidas", "2862300"),
    ("Transformadores e reatores", "2710402"),
    ("Motores elétricos", "2710403"),
    ("Luminárias e iluminação LED", "2740602"),
    ("Fios e cabos elétricos", "2733300"),
    ("Montagem de placas eletrônicas (EMS)", "2610800"),
    ("Instrumentos de medição e controle", "2651500"),
    ("Carrocerias e implementos rodoviários", "2930101"),
    ("Fabricação de autopeças", "2949299"),
    ("Retífica e recondicionamento de motores", "2950600"),
    ("Reforma de pneus (recapagem)", "2212900"),
    ("Artefatos técnicos de borracha", "2219600"),
    ("Especialidades químicas e química fina", "2099199"),
    ("Adesivos e selantes", "2091600"),
    ("Fabricação de produtos de limpeza", "2062200"),
    ("Gases industriais e medicinais", "2014200"),
    ("Fertilizantes organominerais e especiais", "2013401"),
    ("Defensivos agrícolas e bioinsumos", "2051700"),
    ("Vidros temperados e laminados", "2311700"),
    ("Embalagens de vidro", "2312500"),
    ("Embalagens metálicas e latas", "2591800"),
    ("Móveis para escritório", "3102100"),
    ("Colchões", "3104700"),
    ("Confecção de roupas e moda", "1412601"),
    ("Moda íntima e moda praia", "1411801"),
    ("Calçados de couro", "1531901"),
    ("Cama, mesa e banho", "1351100"),
    ("Semijoias e bijuterias", "3212400"),
    ("Brinquedos e jogos", "3240099"),
    ("Artigos esportivos e equipamentos de ginástica", "3230200"),
    ("Instrumentos musicais", "3220500"),
    ("Letreiros e placas (comunicação visual)", "3299003"),
    # alimentos e bebidas
    ("Torrefação de café e cafés especiais", "1081302"),
    ("Chocolates e derivados de cacau", "1093701"),
    ("Sorvetes e gelados", "1053800"),
    ("Biscoitos e bolachas", "1092900"),
    ("Massas alimentícias", "1094500"),
    ("Temperos, molhos e condimentos", "1095300"),
    ("Alimentos congelados e pratos prontos", "1096100"),
    ("Produção de ovos", "0155505"),
    ("Avicultura de corte", "0155501"),
    ("Suinocultura", "0154700"),
    ("Piscicultura (tilápia e peixes de água doce)", "0322101"),
    ("Abatedouros de aves", "1012101"),
    ("Embutidos e defumados", "1013901"),
    ("Processamento de pescados", "1020101"),
    ("Beneficiamento de arroz", "1061901"),
    ("Moinhos de trigo e farinhas", "1062700"),
    ("Usinas de açúcar e etanol", "1071600"),
    ("Cachaças e destilados artesanais", "1111901"),
    ("Vinícolas", "1112700"),
    ("Refrigerantes regionais", "1122401"),
    ("Águas minerais envasadas", "1121600"),
    ("Sucos e polpas de frutas", "1033302"),
    ("Restaurantes e redes de alimentação", "5611201"),
    ("Bufês e catering para eventos", "5620102"),
    ("Distribuição de bebidas", "4635402"),
    ("Supermercados regionais", "4711302"),
    ("Hortifrútis", "4724500"),
    ("Açougues e casas de carne", "4722901"),
    ("Padarias e confeitarias", "4721102"),
    ("Distribuição de laticínios", "4631100"),
    ("Atacado de frutas, verduras e legumes", "4633801"),
    ("Distribuição de carnes", "4634601"),
    ("Atacado de alimentos em geral", "4639701"),
    # varejo e serviços ao consumidor
    ("Lojas de material de construção", "4744099"),
    ("Lojas de material elétrico", "4742300"),
    ("Lojas de tintas", "4741500"),
    ("Lojas de móveis e colchões", "4754701"),
    ("Lojas de eletrodomésticos", "4753900"),
    ("Lojas de autopeças", "4530703"),
    ("Revenda de pneus", "4530705"),
    ("Lojas de bicicletas", "4763603"),
    ("Papelarias", "4761003"),
    ("Livrarias", "4761001"),
    ("Lojas de cosméticos e perfumarias", "4772500"),
    ("Lojas de brinquedos", "4763601"),
    ("Lojas de artigos esportivos", "4763602"),
    ("Lojas de roupas", "4781400"),
    ("Lojas de calçados", "4782201"),
    ("Joalherias", "4783101"),
    ("Floriculturas", "4789002"),
    ("Lavanderias de autoatendimento", "9601701"),
    ("Salões de beleza e barbearias", "9602501"),
    ("Clínicas de estética", "9602502"),
    ("Funerárias e planos funerários", "9603304"),
    ("Cemitérios particulares", "9603301"),
    ("Crematórios", "9603302"),
    ("Estacionamentos", "5223100"),
    ("Lava-rápidos e estética automotiva", "4520005"),
    ("Autoelétricas", "4520003"),
    ("Revenda de veículos seminovos", "4511102"),
    ("Concessionárias de motos", "4541203"),
    ("Locadoras de veículos", "7711000"),
    ("Parques de diversão e entretenimento", "9321200"),
    ("Clubes e parques aquáticos", "9312300"),
    ("Arenas de beach tennis, padel e quadras esportivas", "9311500"),
    ("Estúdios de pilates e treinamento funcional", "9313100"),
    ("Academias de artes marciais", "8591100"),
    ("Cinemas", "5914600"),
    ("Agências de viagem", "7911200"),
    ("Operadoras de turismo e turismo receptivo", "7912100"),
    ("Hostels e albergues", "5590601"),
    ("Motéis", "5510803"),
    ("Fotografia e estúdios fotográficos", "7420001"),
    ("Assistência técnica de eletrodomésticos", "9521500"),
    ("Assistência técnica de celulares", "9512600"),
    ("Assistência técnica de computadores", "9511800"),
    # logística e transporte
    ("Transporte de cargas perigosas", "4930203"),
    ("Mudanças residenciais e corporativas", "4930204"),
    ("Transporte de funcionários (fretamento)", "4929901"),
    ("Entregas expressas e courier", "5320202"),
    ("Agenciamento de cargas (freight forwarder)", "5250803"),
    ("Despachantes aduaneiros e comércio exterior", "5250802"),
    ("Táxi aéreo e fretamento de aeronaves", "5112901"),
    ("Manutenção de aeronaves", "3316301"),
    ("Navegação de apoio e rebocadores", "5030101"),
    ("Cabotagem e transporte hidroviário de cargas", "5011401"),
    ("Guarda-móveis e self storage", "5211702"),
    ("Guinchos e reboque de veículos", "5229002"),
    # tecnologia e serviços financeiros
    ("Desenvolvimento de software sob encomenda", "6201501"),
    ("Software para varejo e frente de caixa (PDV)", "6203100"),
    ("Software para indústria e gestão da produção", "6203100"),
    ("Software jurídico", "6203100"),
    ("Software para escolas", "6203100"),
    ("Software para o agronegócio", "6203100"),
    ("Software para logística e roteirização", "6203100"),
    ("Consultoria em tecnologia da informação", "6204000"),
    ("Suporte técnico e outsourcing de TI", "6209100"),
    ("Distribuição de equipamentos de informática", "4651601"),
    ("Correspondentes bancários e crédito consignado", "6619302"),
    ("Factoring e fomento mercantil", "6491300"),
    ("Administradoras de consórcio", "6493000"),
    ("Produtoras de vídeo e audiovisual", "5911199"),
    ("Rádios regionais", "6010100"),
    # agro
    ("Pecuária de corte", "0151201"),
    ("Pecuária de leite", "0151202"),
    ("Cafeicultura", "0134200"),
    ("Silvicultura e plantio de eucalipto", "0210101"),
    ("Pulverização e aviação agrícola", "0161001"),
    ("Serviços de plantio e colheita para terceiros", "0161003"),
    ("Genética animal e inseminação artificial", "0162801"),
    ("Beneficiamento e pós-colheita de grãos e café", "0163600"),
    ("Sementes certificadas", "0141501"),
    ("Viveiros e produção de mudas", "0142300"),
    ("Revenda de máquinas agrícolas", "4661300"),
    ("Equipamentos de irrigação", "2832100"),
    ("Queijarias e laticínios artesanais", "1052000"),
    ("Serrarias e madeira beneficiada", "1610203"),
    # meio ambiente
    ("Coleta de resíduos comerciais e industriais", "3811400"),
    ("Aterros sanitários e tratamento de resíduos", "3821100"),
    ("Tratamento e incineração de resíduos perigosos", "3822000"),
    ("Sucata e reciclagem de metais", "4687703"),
    ("Aparas de papel e papelão", "4687701"),
    ("Descontaminação e remediação de solos", "3900500"),
    # imobiliário e manutenção
    ("Administração de imóveis e aluguéis", "6822600"),
    ("Locação de imóveis comerciais e galpões", "6810202"),
    ("Manutenção de geradores, motores e transformadores", "3313901"),
]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def frase(s: str) -> str:
    s = " ".join(str(s or "").split()).lower()
    return s[:1].upper() + s[1:]


def main() -> None:
    cls_data = json.loads(CLASSES.read_text(encoding="utf-8"))
    busca = json.loads(BUSCA.read_text(encoding="utf-8"))
    classes = cls_data["classes"]
    nome_cls = busca.get("cls") or {}
    subs = busca["sub"]                                # [codigo, nome, atividades, apelidos]
    validos = {c["id"] for c in classes} | {s[0] for s in subs}
    oficial = {c["id"]: frase(c["d"]) for c in classes} | {s[0]: s[1] for s in subs}

    if "--conferir" in sys.argv:
        for nome, cod in NOVOS:
            print(f"{cod:8} {nome}  =>  {oficial.get(cod, '??? NÃO EXISTE')}")
        return

    ruins = [(n, c) for n, c in NOVOS if c not in validos]
    if ruins:
        raise SystemExit(f"Código CNAE que não existe: {ruins}")
    repetidos = {n for n, _ in NOVOS if [x for x, _ in NOVOS].count(n) > 1}
    if repetidos:
        raise SystemExit(f"Nicho repetido: {sorted(repetidos)}")

    # ---- nichos (mantém os que já existem, na mesma ordem, e acrescenta os novos)
    nichos = dict(cls_data.get("nichos") or {})
    antes = len(nichos)
    for nome, cod in NOVOS:
        nichos.setdefault(f"{nome} no Brasil", cod)
    cls_data["nichos"] = nichos

    # ---- níveis da CNAE
    por_classe: dict[str, list] = {}
    for s in subs:
        por_classe.setdefault(s[0][:5], []).append(s)
    itens: dict[str, list] = {}                         # nome normalizado -> [nome, nível, código, termos]
    vistos_g, vistos_d = set(), set()

    def por(nome: str, nivel: str, cod: str, termos: list[str]) -> bool:
        k = norm(nome)
        if not k or k in itens:
            return False
        itens[k] = [nome, nivel, cod, termos]
        return True

    def termos_de(s: list) -> list[str]:               # apelidos primeiro (como o mercado chama), depois o que o IBGE lista
        out, vistos = [], set()
        for t in list(s[3]) + list(s[2]):
            t = " ".join(str(t).split())
            if t and norm(t) not in vistos:
                vistos.add(norm(t))
                out.append(t)
        return out

    for c in classes:                                   # 1) classes (com os termos da subclasse quando é uma só com o mesmo nome)
        nome = nome_cls.get(c["id"]) or frase(c["d"])
        sc = por_classe.get(c["id"], [])
        mesmo = [s for s in sc if norm(s[1]) == norm(nome)]
        termos = termos_de(mesmo[0]) if mesmo else []
        por(nome, "c", c["id"], termos)
    for s in subs:                                      # 2) subclasses
        k = norm(s[1])
        if k in itens:                                  # mesmo nome que a classe: os termos já foram com ela
            if itens[k][1] == "c" and not itens[k][3] and s[0][:5] == itens[k][2]:
                itens[k][3] = termos_de(s)
            continue
        por(s[1], "s", s[0], termos_de(s))
    for c in classes:                                   # 3) grupos e 4) divisões
        if c["g"] not in vistos_g:
            vistos_g.add(c["g"])
            por(frase(c["gd"]), "g", c["g"], [])
    divs = busca.get("div") or {}
    for c in classes:
        if c["v"] not in vistos_d:
            vistos_d.add(c["v"])
            por((divs.get(c["v"]) or [None, None])[1] or frase(c["vd"]), "d", c["v"], [])

    ordem = {"d": 0, "g": 1, "c": 2, "s": 3}
    lista = sorted(itens.values(), key=lambda x: (x[2][:5], ordem[x[1]], x[2]))
    div_nomes = {c["v"]: (divs.get(c["v"]) or [None, None])[1] or frase(c["vd"]) for c in classes}
    saida = {"fonte": "IBGE/CONCLA, CNAE 2.3 (divisões, grupos, classes e subclasses, com as atividades que cada "
                      "subclasse compreende); nichos escritos pela MergeDesk",
             "v": 2, "div": div_nomes, "itens": lista}

    SAIDA_CNAE.write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    SAIDA_NICHO.write_text("[\n" + ",\n".join(json.dumps(n, ensure_ascii=False) for n in nichos) + "\n]",
                           encoding="utf-8")
    CLASSES.write_text(json.dumps(cls_data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    conta = {n: sum(1 for x in lista if x[1] == n) for n in "dgcs"}
    print(f"setores_cnae.json: {len(lista)} itens (setores {conta['d']}, subsetores {conta['g']}, atividades {conta['c']}, "
          f"atividades detalhadas {conta['s']}); {sum(len(x[3]) for x in lista)} descrições; "
          f"{SAIDA_CNAE.stat().st_size // 1024} KB")
    print(f"setores_nicho.json: {len(nichos)} nichos ({len(nichos) - antes} acrescentados agora)")


if __name__ == "__main__":
    main()
