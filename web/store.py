"""Contas e sessões (SQLite no disco do servidor). A sessão é um código aleatório no cookie; aqui fica só o hash dele."""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import threading
import time
import uuid

from . import settings

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        settings.DATA_ROOT.mkdir(parents=True, exist_ok=True)
        settings.DB_PATH.touch(mode=0o600, exist_ok=True)      # e-mails de todas as contas: fechado para os processos das contas
        os.chmod(settings.DB_PATH, 0o600)
        _conn = sqlite3.connect(str(settings.DB_PATH), check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS users (n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL, created REAL NOT NULL, last_login REAL);
            CREATE TABLE IF NOT EXISTS sessions (h TEXT PRIMARY KEY, user_id TEXT NOT NULL, created REAL NOT NULL,
                expires REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
        """)
    return _conn


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def user_for_email(email: str) -> dict:
    email = email.strip().lower()
    with _lock:
        db = _db()
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not row:
            db.execute("INSERT INTO users (id, email, created) VALUES (?,?,?)", (uuid.uuid4().hex, email, time.time()))
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        db.execute("UPDATE users SET last_login=? WHERE id=?", (time.time(), row["id"]))
        return dict(row)


def user(user_id: str) -> dict | None:
    with _lock:
        row = _db().execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(row) if row else None


def all_users() -> list[dict]:
    with _lock:
        return [dict(r) for r in _db().execute("SELECT * FROM users")]


def new_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _lock:
        db = _db()
        db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (_h(token), user_id, now, now + settings.SESSION_DAYS * 86400))
        db.execute("DELETE FROM sessions WHERE expires < ?", (now,))
    return token


def session_user(token: str) -> dict | None:
    if not token or len(token) > 100:
        return None
    with _lock:
        row = _db().execute("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.h=? AND s.expires > ?",
                            (_h(token), time.time())).fetchone()
        return dict(row) if row else None


def delete_user(user_id: str) -> None:
    """A conta e as sessões dela. O número da conta (e o usuário do sistema que vem dele) nunca se repete."""
    with _lock:
        db = _db()
        db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM users WHERE id=?", (user_id,))


def end_session(token: str) -> None:
    with _lock:
        _db().execute("DELETE FROM sessions WHERE h=?", (_h(token or ""),))
