"""Excluir uma conta da versão web (pedido de exclusão pela LGPD). Rode no servidor:

    docker compose -f web/vps/docker-compose.yml exec web python web/apagar_conta.py pessoa@empresa.com.br            mostra o que seria apagado
    docker compose -f web/vps/docker-compose.yml exec web python web/apagar_conta.py pessoa@empresa.com.br --confirmar   apaga
    docker compose -f web/vps/docker-compose.yml exec web python web/apagar_conta.py --sem-acesso-ha 365              lista contas paradas

O servidor da web fecha o processo da conta e só então apaga a pasta, a conta e as sessões. Não apaga a licença nem o lead: isso é
no painel (/admin), e os dados fiscais de quem assinou ficam pelo prazo legal. As cópias nos backups somem em até 30 dias.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from web import settings, store  # noqa: E402


def _tamanho(p: Path) -> tuple[int, int]:
    arquivos = [f for f in p.rglob("*") if f.is_file()] if p.exists() else []
    return len(arquivos), sum(f.stat().st_size for f in arquivos)


def main(argv: list[str]) -> int:
    if "--sem-acesso-ha" in argv:
        dias = int(argv[argv.index("--sem-acesso-ha") + 1])
        limite = time.time() - dias * 86400
        for u in store.all_users():
            if (u.get("last_login") or u["created"]) < limite:
                n, b = _tamanho(settings.ACCOUNTS_DIR / u["id"])
                print(f"{u['email']}  último acesso {time.strftime('%d/%m/%Y', time.localtime(u.get('last_login') or u['created']))}  {n} arquivos, {b / 1e6:.1f} MB")
        print("Nada foi apagado. Confira se a pessoa não é assinante antes de excluir.")
        return 0
    emails = [a for a in argv if "@" in a]
    if len(emails) != 1:
        print(__doc__)
        return 2
    email = emails[0].strip().lower()
    u = next((x for x in store.all_users() if x["email"] == email), None)
    if not u:
        print("Conta não encontrada.")
        return 1
    pasta = settings.ACCOUNTS_DIR / u["id"]
    n, b = _tamanho(pasta)
    if "--confirmar" not in argv:
        print(f"Seriam apagados: conta {email}, {n} arquivos, {b / 1e6:.1f} MB. Para apagar, repita com --confirmar.")
        return 0
    pedidos = settings.DATA_ROOT / "exclusoes"
    pedidos.mkdir(parents=True, exist_ok=True)
    (pedidos / u["id"]).write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
    fim = time.time() + 60
    while time.time() < fim:
        if not (pedidos / u["id"]).exists():
            print(f"Conta {email} apagada: {n} arquivos, {b / 1e6:.1f} MB. Falta apagar a licença e o lead no painel, se for o caso; os backups somem em até 30 dias.")
            return 0
        time.sleep(1)
    print("O servidor da web não concluiu em 60 segundos. Confira se ele está no ar; o pedido continua registrado.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
