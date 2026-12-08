"""Conexão em paralelo (app/rede.py): endereço bloqueado do servidor não pode travar o app."""
import socket
import threading
import time
import unittest
from unittest import mock

from app import config, rede  # noqa: F401  (config instala a conexão em paralelo)

BLOQUEADO = "10.255.255.1"      # endereço que não responde (o pedido fica parado, como os bloqueados na rede do usuário)


class Servidor:
    def __init__(self):
        self.s = socket.socket()
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(5)
        self.porta = self.s.getsockname()[1]
        threading.Thread(target=self._aceitar, daemon=True).start()

    def _aceitar(self):
        while True:
            try:
                c, _ = self.s.accept()
                c.sendall(b"ok")
                c.close()
            except OSError:
                return


def enderecos(*ips_porta):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ip_porta) for ip_porta in ips_porta]


class Paralela(unittest.TestCase):
    def test_esta_instalada(self):
        self.assertIs(socket.create_connection, rede.create_connection)

    def test_endereco_bloqueado_nao_trava(self):
        srv = Servidor()
        with mock.patch.object(socket, "getaddrinfo", return_value=enderecos((BLOQUEADO, srv.porta), ("127.0.0.1", srv.porta))):
            t = time.monotonic()
            c = socket.create_connection(("api.exemplo", srv.porta), timeout=15)
            gasto = time.monotonic() - t
        self.assertLess(gasto, 2, "o endereço bloqueado não pode segurar a conexão")
        self.assertEqual(c.gettimeout(), 15)
        self.assertEqual(c.recv(2), b"ok")
        c.close()
        srv.s.close()

    def test_ipv4_vem_primeiro_e_alterna(self):
        infos = [(socket.AF_INET6, 1, 6, "", ("::1", 1, 0, 0)), (socket.AF_INET6, 1, 6, "", ("::2", 1, 0, 0)),
                 (socket.AF_INET, 1, 6, "", ("1.1.1.1", 1)), (socket.AF_INET, 1, 6, "", ("1.0.0.1", 1))]
        self.assertEqual([i[4][0] for i in rede._ordem(infos)], ["1.1.1.1", "::1", "1.0.0.1", "::2"])

    def test_todos_recusam_da_erro_sem_esperar(self):
        livre = socket.socket()
        livre.bind(("127.0.0.1", 0))
        porta = livre.getsockname()[1]
        livre.close()                                                   # porta fechada: conexão recusada na hora
        with mock.patch.object(socket, "getaddrinfo", return_value=enderecos(("127.0.0.1", porta), ("127.0.0.1", porta))):
            t = time.monotonic()
            with self.assertRaises(OSError):
                socket.create_connection(("api.exemplo", porta), timeout=10)
        self.assertLess(time.monotonic() - t, 5)

    def test_prazo_vale_para_o_conjunto(self):
        with mock.patch.object(socket, "getaddrinfo", return_value=enderecos((BLOQUEADO, 443), ("10.255.255.2", 443))):
            t = time.monotonic()
            with self.assertRaises(OSError):                            # TimeoutError é OSError
                socket.create_connection(("api.exemplo", 443), timeout=1.0)
        self.assertLess(time.monotonic() - t, 3)

    def test_sem_timeout_continua_bloqueante_depois_de_conectar(self):
        srv = Servidor()
        with mock.patch.object(socket, "getaddrinfo", return_value=enderecos(("127.0.0.1", srv.porta), ("127.0.0.1", srv.porta))):
            c = socket.create_connection(("api.exemplo", srv.porta))
        self.assertIsNone(c.gettimeout())
        c.close()
        srv.s.close()


if __name__ == "__main__":
    unittest.main()
