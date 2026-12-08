# -*- coding: utf-8 -*-
"""Gera a lista padrão de brokers do app (assets/brokers_base.json) a partir da planilha da MergeDesk (CSV ou XLSX).

Uso:  python scripts/gerar_brokers_base.py "C:/caminho/Broker List.csv" [--completar "outra.xlsx" ...] [--com-contatos]

- Lê cabeçalhos livres (Nome/Boutique, Site, Cidade, UF, Foco/Setores, Ticket, Tipo, LinkedIn, E-mail, Telefone, Notas,
  Contato, Cargo), junta linhas repetidas da mesma boutique e mantém o mesmo id de cada boutique entre uma versão e
  outra (pelo nome ou pelo site), para o histórico dos clientes continuar ligado a ela.
- --completar (pode repetir): outras planilhas só para preencher o que falta (site, tipo, cidade, UF, setores) das
  boutiques da lista principal, quando o nome bate. Boutiques que só existem nelas não entram.
- Nome com "Advogados" ou "Advocacia" vira tipo "Escritório de advocacia"; sem tipo, o app mostra "Broker / assessor".
- scripts/brokers_ajustes.csv (Nome;Ação;Destino) vale sempre: "juntar" leva um duplicado para o Destino (o nome
  antigo vira apelido e o id antigo continua valendo), "excluir" tira da lista e "renomear" troca o nome.
- Setor de foco não entra na lista padrão (decisão de 12/11: a classificação seria chute).
- Sem --com-contatos, a lista leva só dados da empresa (nome, site, cidade, foco, e-mail e telefone gerais).
  Nomes de pessoas só entram com --com-contatos: é dado pessoal (LGPD), distribuído a todos os clientes.
- Não publica nada: o arquivo vai junto na próxima versão do app (build_protegido.py inclui assets/brokers_base.json).
"""
import csv
import datetime as dt
import hashlib
import io
import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from app import brokers, pipeline  # noqa: E402

SAIDA = RAIZ / "assets" / "brokers_base.json"
AJUSTES = RAIZ / "scripts" / "brokers_ajustes.csv"   # juntar duplicados, excluir e renomear (vale em toda geração)


def dominio(site: str) -> str:
    m = re.match(r"https?://(?:www\.)?([^/]+)", site or "", re.I)
    return m.group(1).lower() if m else ""


def main() -> int:
    argv, args, extras = sys.argv[1:], [], []
    i = 0
    while i < len(argv):
        if argv[i] == "--completar" and i + 1 < len(argv):
            extras.append(Path(argv[i + 1])); i += 2; continue
        if not argv[i].startswith("--"):
            args.append(argv[i])
        i += 1
    if not args:
        print(__doc__)
        return 2
    com_contatos = "--com-contatos" in sys.argv
    arq = Path(args[0])
    linhas = brokers.ler_planilha(arq.read_bytes(), arq.name)
    por_chave = {pipeline.norm_name(l["nome"]): l for l in linhas}
    completados = 0
    for ex in extras:                                       # só preenche o que falta, pelo nome exato (normalizado)
        for l2 in brokers.ler_planilha(ex.read_bytes(), ex.name):
            alvo = por_chave.get(pipeline.norm_name(l2["nome"]))
            if not alvo:
                continue
            novo = False
            for f in ("site", "tipo", "cidade", "uf", "foco", "ticket", "linkedin"):
                if l2.get(f) and not alvo.get(f):
                    alvo[f] = l2[f]; novo = True
            completados += novo
    for l in linhas:
        if not l.get("tipo") and re.search(r"advogad|advocacia", pipeline.norm_name(l["nome"])):
            l["tipo"] = "advocacia"
    antigo = {}
    if SAIDA.exists():
        try:
            antigo = json.loads(SAIDA.read_text(encoding="utf-8"))
        except Exception:
            antigo = {}
    por_nome = {pipeline.norm_name(b["nome"]): b["id"] for b in antigo.get("brokers", [])}
    por_nome.update({pipeline.norm_name(r["nome"]): r["id"] for r in antigo.get("removidas", [])})
    por_site = {dominio(b.get("site", "")): b["id"] for b in antigo.get("brokers", []) if dominio(b.get("site", ""))}
    antigos_por_id = {b["id"]: b for b in antigo.get("brokers", [])}

    # ajustes da MergeDesk (scripts/brokers_ajustes.csv): juntar duplicados, excluir e renomear.
    # Quem juntou ou saiu guarda o id antigo, para o histórico dos clientes não se perder.
    removidas = {r["id"]: r for r in antigo.get("removidas", [])}
    juntados, excluidos = 0, []
    if AJUSTES.exists():
        txt = AJUSTES.read_bytes().decode("utf-8-sig")
        for r in csv.DictReader(io.StringIO(txt), delimiter=";"):
            nome, acao, destino = (r.get("Nome") or "").strip(), pipeline.norm_name(r.get("Ação") or r.get("Acao") or ""), (r.get("Destino") or "").strip()
            k = pipeline.norm_name(nome)
            if acao == "juntar":
                src, dst = por_chave.pop(k, None), por_chave.get(pipeline.norm_name(destino))
                if not dst:
                    if src:
                        por_chave[k] = src
                    continue
                if src:
                    for f in ("site", "tipo", "cidade", "uf", "ticket", "linkedin", "email", "telefone"):
                        if src.get(f) and not dst.get(f):
                            dst[f] = src[f]
                    juntados += 1
                dst.setdefault("aliases", [])
                if nome not in dst["aliases"]:
                    dst["aliases"].append(nome)
                if por_nome.get(k):
                    dst.setdefault("ids_antigos", [])
                    if por_nome[k] not in dst["ids_antigos"]:
                        dst["ids_antigos"].append(por_nome[k])
            elif acao == "excluir":
                if por_chave.pop(k, None) is not None or por_nome.get(k):
                    excluidos.append(nome)
                if por_nome.get(k) and por_nome[k] not in removidas:
                    removidas[por_nome[k]] = {"id": por_nome[k], "nome": nome}
            elif acao == "renomear" and destino and k in por_chave:
                por_chave[k]["nome"] = destino
        linhas = list(por_chave.values())

    usados, saida, sem_site = set(), [], 0
    for l in sorted(linhas, key=lambda x: pipeline.norm_name(x["nome"])):
        bid = por_nome.get(pipeline.norm_name(l["nome"])) or por_site.get(dominio(l.get("site", "")))
        if not bid:
            bid = "p-" + (brokers.slug(l["nome"]) or hashlib.sha1(l["nome"].encode()).hexdigest()[:10])[:50]
        base_id, n = bid, 2
        while bid in usados:
            bid = f"{base_id}-{n}"
            n += 1
        usados.add(bid)
        b = {"id": bid, "nome": l["nome"]}
        for f in ("site", "cidade", "uf", "ticket", "tipo", "linkedin", "email", "telefone", "notas"):   # setor de foco não entra (12/11)
            if l.get(f):
                b[f] = l[f]
        velhos = list(dict.fromkeys((antigos_por_id.get(bid) or {}).get("ids_antigos", []) + l.get("ids_antigos", [])))
        if velhos:
            b["ids_antigos"] = [x for x in velhos if x != bid]
        if l.get("aliases") or (antigos_por_id.get(bid) or {}).get("aliases"):
            b["aliases"] = list(dict.fromkeys((antigos_por_id.get(bid) or {}).get("aliases", []) + l.get("aliases", [])))
        if com_contatos and l.get("contatos"):
            b["contatos"] = [{"cid": hashlib.sha1((bid + "|" + c["nome"].lower()).encode()).hexdigest()[:12], **c}
                             for c in l["contatos"]]
        sem_site += not b.get("site")
        saida.append(b)
    ids_vivos = {b["id"] for b in saida} | {x for b in saida for x in b.get("ids_antigos", [])}
    rem = [r for k, r in sorted(removidas.items()) if k not in ids_vivos]
    SAIDA.write_text(json.dumps({"versao": dt.date.today().isoformat(), "brokers": saida, "removidas": rem}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    pessoas = sum(len(b.get("contatos", [])) for b in saida)
    print(f"ajustes: {juntados} duplicados juntados; excluídos: {excluidos or 'nenhum'}")
    print(f"{len(saida)} boutiques em {SAIDA} ({completados} completadas por outras planilhas; {sem_site} sem site; {pessoas} contatos de pessoas"
          f"{'' if com_contatos else ', porque --com-contatos não foi usado'}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
