"""Backup da versão web: contas e relatórios, cifrados antes de sair do servidor.

    python web/backup.py gerar-chave <arquivo_da_chave_privada>      no SEU computador, uma vez
    python web/backup.py criar                                       no servidor, todo dia (web/vps/docker-compose.yml)
    python web/backup.py listar                                      o que há no destino
    python web/backup.py restaurar <backup> <chave_privada> <pasta>  em caso de desastre ou para o teste de restauração

Só a chave pública fica no servidor: quem invadir o servidor não consegue ler os backups antigos, e quem invadir o destino
não lê nada. Sem a chave privada, os backups não abrem: guarde duas cópias dela fora do servidor.

Ficam de fora os documentos enviados (a política promete apagá-los em 24 horas), registros técnicos, caches e as bases
públicas, que se baixam de novo. Cada arquivo é lido inteiro antes de entrar no pacote, para um relatório sendo gravado não
corromper o resto. Retenção: todos dos últimos 7 dias, um por semana até 30 dias; os 3 mais novos nunca são apagados.
Variáveis: web/vps/backup.env.exemplo.
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import os
import re
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import traceback
import urllib.request
from pathlib import Path, PurePosixPath

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIA = b"MERGEBK1"
PEDACO = 1 << 20
NOME_RX = re.compile(r"^mergedesk-web-(\d{8})-(\d{6})\.mergebk$")
FORA_DA_CONTA = {"uploads", "pubcache", "rfb", "investidores", "shell"}
ARQUIVOS_FORA = {"ia_em_uso.lock", "_last_run.log", "processo.log", "geocode_cache.json"}
DIAS_TODOS, DIAS_SEMANAL, SEMPRE = 7, 30, 3


class ErroBackup(Exception):
    pass


# ------------------------------------------------------------------------------------------------ cifra
def _chave(segredo: bytes, publica: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=MAGIA + publica).derive(segredo)


def _nonce(i: int, final: bool) -> bytes:
    return b"\0\0\0" + struct.pack(">Q", i) + (b"\1" if final else b"\0")


class Cifrador(io.RawIOBase):
    """Recebe o pacote aos pedaços e escreve cifrado. O último pedaço leva uma marca: backup cortado no meio não abre."""

    def __init__(self, destino, publica_b64: str):
        super().__init__()
        pub = base64.b64decode(publica_b64)
        if len(pub) != 32:
            raise ErroBackup("BACKUP_CHAVE_PUBLICA inválida.")
        efemera = X25519PrivateKey.generate()
        ef_pub = efemera.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.aes = AESGCM(_chave(efemera.exchange(X25519PublicKey.from_public_bytes(pub)), ef_pub))
        self.destino, self.buf, self.i = destino, bytearray(), 0
        self.destino.write(MAGIA + ef_pub)

    def writable(self):
        return True

    def write(self, b) -> int:
        self.buf += b
        while len(self.buf) > PEDACO:
            self._saida(bytes(self.buf[:PEDACO]), False)
            del self.buf[:PEDACO]
        return len(b)

    def _saida(self, dados: bytes, final: bool) -> None:
        c = self.aes.encrypt(_nonce(self.i, final), dados, MAGIA)
        self.destino.write(struct.pack(">I", len(c)) + c)
        self.i += 1

    def terminar(self) -> None:
        self._saida(bytes(self.buf), True)
        self.buf.clear()


class Decifrador(io.RawIOBase):
    def __init__(self, origem, privada_b64: str):
        super().__init__()
        if origem.read(len(MAGIA)) != MAGIA:
            raise ErroBackup("Este arquivo não é um backup do MergeDesk.")
        ef_pub = origem.read(32)
        priv = X25519PrivateKey.from_private_bytes(base64.b64decode(privada_b64))
        self.aes = AESGCM(_chave(priv.exchange(X25519PublicKey.from_public_bytes(ef_pub)), ef_pub))
        self.origem, self.buf, self.i, self.fim = origem, b"", 0, False

    def readable(self):
        return True

    def _proximo(self) -> None:
        cab = self.origem.read(4)
        if len(cab) != 4:
            raise ErroBackup("O backup está cortado: falta o final do arquivo.")
        n = struct.unpack(">I", cab)[0]
        c = self.origem.read(n)
        if len(c) != n:
            raise ErroBackup("O backup está cortado: falta o final do arquivo.")
        prox_final = self.origem.read(1) == b""
        if not prox_final:
            self.origem.seek(-1, os.SEEK_CUR)
        try:
            self.buf += self.aes.decrypt(_nonce(self.i, prox_final), c, MAGIA)
        except Exception as e:  # noqa: BLE001
            raise ErroBackup("Backup alterado, cortado ou chave errada.") from e
        self.i += 1
        self.fim = prox_final

    def read(self, n=-1) -> bytes:
        while not self.fim and (n < 0 or len(self.buf) < n):
            self._proximo()
        if n < 0:
            out, self.buf = self.buf, b""
        else:
            out, self.buf = self.buf[:n], self.buf[n:]
        return out


def gerar_chave(arquivo: Path) -> str:
    if arquivo.exists():
        raise ErroBackup(f"{arquivo} já existe: não vou sobrescrever uma chave.")
    priv = X25519PrivateKey.generate()
    arquivo.write_text(base64.b64encode(priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())).decode() + "\n", encoding="ascii")
    return base64.b64encode(priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


# ------------------------------------------------------------------------------------------------ o que entra
def _entra(rel: Path) -> bool:
    """rel a partir de contas/<id>/dados."""
    partes = rel.parts
    if partes[0] in FORA_DA_CONTA or rel.name in ARQUIVOS_FORA:
        return False
    return not rel.name.endswith((".lock", ".tmp", ".partial"))


def _copia_do_banco(raiz: Path, pasta: Path) -> Path | None:
    origem = raiz / "web.sqlite3"
    if not origem.exists():
        return None
    destino = pasta / "web.sqlite3"
    a = sqlite3.connect(f"file:{origem}?mode=ro", uri=True, timeout=30)
    b = sqlite3.connect(destino)
    try:
        a.backup(b)            # cópia consistente, mesmo com o servidor gravando
    finally:
        b.close()
        a.close()
    return destino


def _adicionar(tar: tarfile.TarFile, nome: str, dados: bytes, mtime: float = 0) -> None:
    info = tarfile.TarInfo(nome)
    info.size, info.mtime, info.mode = len(dados), int(mtime or dt.datetime.now().timestamp()), 0o600
    tar.addfile(info, io.BytesIO(dados))


def empacotar(raiz: Path, saida, publica_b64: str) -> dict:
    cif = Cifrador(saida, publica_b64)
    resumo = {"contas": 0, "arquivos": 0, "bytes": 0, "pulados": 0, "criado": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    with tempfile.TemporaryDirectory(prefix="bk_") as tmp:
        with tarfile.open(fileobj=cif, mode="w|gz", format=tarfile.PAX_FORMAT) as tar:
            copia = _copia_do_banco(raiz, Path(tmp))
            if copia:
                _adicionar(tar, "web.sqlite3", copia.read_bytes())
                resumo["arquivos"] += 1
            contas = raiz / "contas"
            for conta in sorted(contas.iterdir()) if contas.is_dir() else []:
                dados = conta / "dados"
                if not dados.is_dir():
                    continue
                resumo["contas"] += 1
                for atual, pastas, arquivos in os.walk(dados, followlinks=False):
                    pastas[:] = [p for p in pastas if not (Path(atual) / p).is_symlink()]
                    for a in arquivos:
                        f = Path(atual) / a
                        rel = f.relative_to(dados)
                        if f.is_symlink() or not _entra(rel):
                            continue
                        try:
                            conteudo, mt = f.read_bytes(), f.stat().st_mtime
                        except OSError:
                            resumo["pulados"] += 1      # apagado enquanto o backup rodava
                            continue
                        _adicionar(tar, f"contas/{conta.name}/dados/{rel.as_posix()}", conteudo, mt)
                        resumo["arquivos"] += 1
                        resumo["bytes"] += len(conteudo)
            _adicionar(tar, "manifesto.json", json.dumps(resumo, ensure_ascii=False).encode())
    cif.terminar()
    return resumo


def restaurar(arquivo: Path, privada_b64: str, destino: Path) -> dict:
    """Abre o backup numa pasta. Só grava arquivos comuns, sempre dentro da pasta, e confere o manifesto no fim."""
    destino.mkdir(parents=True, exist_ok=True)
    base = destino.resolve()
    manifesto, n = None, 0
    with open(arquivo, "rb") as fh:
        try:
            with tarfile.open(fileobj=Decifrador(fh, privada_b64), mode="r|gz") as tar:
                for m in tar:
                    nome = PurePosixPath(m.name)
                    if not m.isfile() or nome.is_absolute() or ".." in nome.parts:
                        raise ErroBackup(f"Item recusado no backup: {m.name}")
                    alvo = (base / nome).resolve()
                    if base not in alvo.parents:
                        raise ErroBackup(f"Item recusado no backup: {m.name}")
                    dados = tar.extractfile(m).read()
                    if m.name == "manifesto.json":
                        manifesto = json.loads(dados)
                        continue
                    alvo.parent.mkdir(parents=True, exist_ok=True)
                    alvo.write_bytes(dados)
                    os.utime(alvo, (m.mtime, m.mtime))
                    n += 1
        except (tarfile.TarError, EOFError) as e:
            raise ErroBackup(f"Pacote inválido: {e}") from e
    if not manifesto or manifesto.get("arquivos") != n:
        raise ErroBackup(f"Backup incompleto: abri {n} arquivos, o manifesto diz {manifesto and manifesto.get('arquivos')}.")
    return manifesto


# ------------------------------------------------------------------------------------------------ destino e retenção
class Pasta:
    """Destino numa pasta local: BACKUP_PASTA."""

    def __init__(self, pasta: str):
        self.p = Path(pasta)
        self.p.mkdir(parents=True, exist_ok=True)

    def gravar(self, nome: str, escrever) -> dict:
        tmp = self.p / (nome + ".parcial")
        try:
            with open(tmp, "wb") as fh:
                r = escrever(fh)
            tmp.replace(self.p / nome)
        finally:
            tmp.unlink(missing_ok=True)
        return r

    def listar(self) -> list[str]:
        return sorted(f.name for f in self.p.iterdir() if NOME_RX.match(f.name))

    def apagar(self, nome: str) -> None:
        (self.p / nome).unlink(missing_ok=True)


class Rclone:
    """Destino remoto pelo rclone: BACKUP_REMOTO (ex.: r2:mergedesk-backup-web). O envio vai direto, sem arquivo no disco do servidor."""

    def __init__(self, remoto: str, binario: str = "rclone"):
        self.r, self.b = remoto.rstrip("/"), binario

    def gravar(self, nome: str, escrever) -> dict:
        with tempfile.TemporaryFile() as erros:          # em arquivo: um pipe cheio travaria o envio
            pr = subprocess.Popen([self.b, "rcat", f"{self.r}/{nome}"], stdin=subprocess.PIPE, stderr=erros)
            try:
                r = escrever(pr.stdin)
                pr.stdin.close()
            except Exception:
                pr.kill()
                pr.wait()
                raise
            if pr.wait() != 0:
                erros.seek(0)
                raise ErroBackup(f"rclone falhou ao enviar: {erros.read().decode('utf-8', 'replace')[-400:]}")
        return r

    def listar(self) -> list[str]:
        r = subprocess.run([self.b, "lsjson", self.r], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise ErroBackup(f"rclone falhou ao listar: {r.stderr[-400:]}")
        return sorted(x["Name"] for x in json.loads(r.stdout or "[]") if NOME_RX.match(x.get("Name", "")))

    def apagar(self, nome: str) -> None:
        r = subprocess.run([self.b, "deletefile", f"{self.r}/{nome}"], capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise ErroBackup(f"rclone falhou ao apagar: {r.stderr[-400:]}")


def _data_do_nome(nome: str) -> dt.datetime:
    m = NOME_RX.match(nome)
    return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc)


def para_apagar(nomes: list[str], agora: dt.datetime) -> list[str]:
    """Todos dos últimos 7 dias, o último de cada semana até 30 dias. Os 3 mais novos ficam sempre, mesmo se o backup parou há meses."""
    ordem = sorted(nomes, key=_data_do_nome, reverse=True)
    semanas, apagar = set(), []
    for i, nome in enumerate(ordem):
        d = _data_do_nome(nome)
        idade = (agora - d).total_seconds() / 86400
        semana = d.isocalendar()[:2]
        if i < SEMPRE or idade <= DIAS_TODOS:
            semanas.add(semana)
        elif idade <= DIAS_SEMANAL and semana not in semanas:
            semanas.add(semana)
        else:
            apagar.append(nome)
    return apagar


def destino_do_ambiente():
    if os.environ.get("BACKUP_PASTA"):
        return Pasta(os.environ["BACKUP_PASTA"])
    if os.environ.get("BACKUP_REMOTO"):
        return Rclone(os.environ["BACKUP_REMOTO"], os.environ.get("BACKUP_RCLONE", "rclone"))
    raise ErroBackup("Falta o destino: BACKUP_REMOTO (ou BACKUP_PASTA).")


def avisar_falha(msg: str) -> bool:
    """E-mail ao dono se o backup falhar: backup quebrado em silêncio é o pior caso."""
    chave, para = os.environ.get("BACKUP_RESEND_KEY", ""), os.environ.get("BACKUP_AVISO_PARA", "")
    if not (chave and para):
        return False
    corpo = json.dumps({"from": "MergeDesk <" + os.environ.get("BACKUP_AVISO_DE", "avisos@mergedesk.com.br") + ">", "to": [para],
                        "subject": "MergeDesk: o backup da versão web falhou", "text": "O backup de hoje não terminou.\n\n" + msg[-1500:]}).encode()
    req = urllib.request.Request(os.environ.get("BACKUP_RESEND_URL", "https://api.resend.com/emails"), data=corpo, method="POST",
                                 headers={"Authorization": "Bearer " + chave, "content-type": "application/json", "User-Agent": "mergedesk-backup"})
    try:
        with urllib.request.urlopen(req, timeout=30):
            return True
    except Exception:  # noqa: BLE001
        return False


def criar(agora: dt.datetime | None = None) -> dict:
    raiz = Path(os.environ.get("SFA_DATA_ROOT", "/data"))
    pub = os.environ.get("BACKUP_CHAVE_PUBLICA", "").strip()
    if not pub:
        raise ErroBackup("Falta BACKUP_CHAVE_PUBLICA.")
    if not raiz.is_dir():
        raise ErroBackup(f"Pasta de dados não encontrada: {raiz}")
    agora = agora or dt.datetime.now(dt.timezone.utc)
    nome = agora.strftime("mergedesk-web-%Y%m%d-%H%M%S.mergebk")
    dest = destino_do_ambiente()
    resumo = dest.gravar(nome, lambda fh: empacotar(raiz, fh, pub))
    nomes = dest.listar()
    if nome not in nomes:
        raise ErroBackup("O backup não apareceu no destino depois de enviado.")
    apagados = para_apagar(nomes, agora)
    for n in apagados:
        dest.apagar(n)
    return {**resumo, "nome": nome, "apagados": apagados}


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    try:
        if cmd == "gerar-chave" and len(argv) == 2:
            print("Chave pública (vai em BACKUP_CHAVE_PUBLICA):", gerar_chave(Path(argv[1])))
            print("Guarde a chave privada em dois lugares fora do servidor. Sem ela, os backups não abrem.")
        elif cmd == "criar":
            r = criar()
            print(f"backup {r['nome']}: {r['contas']} contas, {r['arquivos']} arquivos, {r['bytes'] / 1e6:.1f} MB; {len(r['apagados'])} antigos apagados")
        elif cmd == "listar":
            print("\n".join(destino_do_ambiente().listar()))
        elif cmd == "restaurar" and len(argv) == 4:
            priv = Path(argv[2]).read_text(encoding="ascii").strip()
            m = restaurar(Path(argv[1]), priv, Path(argv[3]))
            print(f"restaurado: {m['contas']} contas, {m['arquivos']} arquivos, criado em {m['criado']}")
        else:
            print(__doc__)
            return 2
    except Exception as e:  # noqa: BLE001
        msg = f"{e}\n{traceback.format_exc()}" if not isinstance(e, ErroBackup) else str(e)
        print("ERRO:", str(e), file=sys.stderr)
        if cmd == "criar":
            avisar_falha(msg)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
