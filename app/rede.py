"""Conexão de rede que não trava quando parte dos endereços do servidor está bloqueada.

Problema real (02/12/2026): na internet do usuário, 3 dos 4 endereços da Cloudflare de api.mergedesk.com.br não
respondiam (os 2 IPv6 e um IPv4). O Python tenta um endereço por vez e espera cada um falhar (~21 s no Windows, ou o
limite do pedido), então cada conversa com o servidor levava 45 s ou mais: início e fim de cada análise, licença,
atualização. O navegador não sofre porque testa os endereços em paralelo ("Happy Eyeballs", RFC 8305).

Aqui o `socket.create_connection` passa a fazer o mesmo: começa pelo IPv4, abre uma tentativa nova a cada 250 ms
(alternando IPv4 e IPv6) e fica com a primeira que conectar. Vale para tudo que usa `socket.create_connection`:
urllib/http.client (licença, atualização, bases) e o httpx do SDK da IA. Instalado uma vez, ao importar app.config.
"""
from __future__ import annotations

import errno
import os
import selectors
import socket
import time

ATRASO = 0.25                 # segundos entre o começo de uma tentativa e a próxima
LIMITE_SEM_TIMEOUT = 30.0     # prazo total quando quem chama não deu um (o Windows esperaria ~21 s por endereço)
_EM_ANDAMENTO = {errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, 10035}    # 10035 = WSAEWOULDBLOCK
_original = socket.create_connection


def _ordem(infos: list) -> list:
    """IPv4 primeiro e depois alternando as famílias (rede com IPv6 quebrado é o caso comum)."""
    v4 = [i for i in infos if i[0] == socket.AF_INET]
    v6 = [i for i in infos if i[0] != socket.AF_INET]
    out = []
    while v4 or v6:
        if v4:
            out.append(v4.pop(0))
        if v6:
            out.append(v6.pop(0))
    return out


def create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, *, all_errors=False):
    host, port = address[0], address[1]
    if source_address is not None:
        return _original(address, timeout, source_address, all_errors=all_errors)
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if len(infos) <= 1:
        return _original(address, timeout, source_address, all_errors=all_errors)
    padrao = timeout is socket._GLOBAL_DEFAULT_TIMEOUT
    prazo_total = (socket.getdefaulttimeout() if padrao else timeout) or LIMITE_SEM_TIMEOUT
    ordem = _ordem(infos)
    sel = selectors.DefaultSelector()          # no Windows, falha de conexão aparece como "pronto para escrever"
    abertos: list[socket.socket] = []
    ultimo_erro: OSError | None = None
    t0 = time.monotonic()
    fim = t0 + float(prazo_total)
    prox, prox_t = 0, t0
    try:
        while True:
            agora = time.monotonic()
            if prox < len(ordem) and (agora >= prox_t or not abertos):
                fam, tipo, proto, _, sa = ordem[prox]
                prox, prox_t = prox + 1, agora + ATRASO
                s = None
                try:
                    s = socket.socket(fam, tipo, proto)
                    s.setblocking(False)
                    err = s.connect_ex(sa)
                    if err == 0:
                        return _pronto(s, timeout, padrao)
                    if err not in _EM_ANDAMENTO:
                        raise OSError(err, os.strerror(err))
                    sel.register(s, selectors.EVENT_WRITE)
                    abertos.append(s)
                    s = None
                except OSError as e:
                    ultimo_erro = e
                    if s is not None:
                        s.close()
                    continue
            if not abertos and prox >= len(ordem):
                raise ultimo_erro or OSError("Não foi possível conectar.")
            if agora >= fim:
                raise TimeoutError("timed out")
            ate = min(fim, prox_t) if prox < len(ordem) else fim
            for chave, _ in sel.select(max(0.0, ate - agora)):
                s = chave.fileobj
                sel.unregister(s)
                abertos.remove(s)
                err = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if err == 0:
                    return _pronto(s, timeout, padrao)
                ultimo_erro = OSError(err, os.strerror(err))
                s.close()
    finally:
        for s in abertos:
            try:
                sel.unregister(s)
            except Exception:  # noqa: BLE001
                pass
            s.close()
        sel.close()


def _pronto(s: socket.socket, timeout, padrao: bool) -> socket.socket:
    s.setblocking(True)
    s.settimeout(socket.getdefaulttimeout() if padrao else timeout)
    return s


def instalar() -> None:
    if socket.create_connection is not create_connection:
        socket.create_connection = create_connection
