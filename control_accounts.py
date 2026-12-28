"""Additive local account-session storage; no raw bearer secrets in SQLite."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing

SESSION_TTL = 7 * 24 * 60 * 60
MAX_SESSIONS = 20
MAX_LOGINS = 50
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_PUBLIC_ID = re.compile(r"[A-Za-z0-9_-]{22}\Z")


def connect(path):
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path):
    with closing(connect(path)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, digest TEXT, prefs TEXT)")
        conn.execute("""CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            public_id TEXT NOT NULL UNIQUE,
            user TEXT NOT NULL REFERENCES users(name) ON DELETE CASCADE,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS sessions_user_expiry ON sessions(user, expires_at)")
        conn.execute("""CREATE TABLE IF NOT EXISTS login_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user TEXT NOT NULL REFERENCES users(name) ON DELETE CASCADE,
            created_at INTEGER NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS activity_user_id ON login_activity(user, id)")


def token_digest(token):
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def csrf_token(token, secret):
    if token_digest(token) is None:
        return None
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    return hmac.new(key, b"milin-control-csrf:v1:" + token.encode("ascii"), hashlib.sha256).hexdigest()


def find_session(conn, token, now=None):
    digest = token_digest(token)
    if digest is None:
        return None
    now = int(time.time()) if now is None else int(now)
    return conn.execute(
        """SELECT sessions.public_id, sessions.user, sessions.created_at, sessions.expires_at
           FROM sessions JOIN users ON users.name=sessions.user
           WHERE sessions.token_hash=? AND sessions.expires_at>?""",
        (digest, now),
    ).fetchone()


def revoke_token(conn, token):
    digest = token_digest(token)
    if digest is not None:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (digest,))


def create_session(conn, user, now=None):
    """Issue a random cookie bearer; store only its hash and unrelated public ID."""
    now = int(time.time()) if now is None else int(now)
    conn.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
    # Preserve the latest nineteen, then add the new session.
    conn.execute("""DELETE FROM sessions WHERE user=? AND public_id NOT IN (
        SELECT public_id FROM sessions WHERE user=?
        ORDER BY created_at DESC, public_id DESC LIMIT ?
    )""", (user, user, MAX_SESSIONS - 1))
    token = secrets.token_urlsafe(32)
    public_id = secrets.token_urlsafe(16)
    conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                 (token_digest(token), public_id, user, now, now + SESSION_TTL))
    return token


def sessions_for(conn, user, current_id, now=None):
    now = int(time.time()) if now is None else int(now)
    rows = conn.execute("""SELECT public_id, created_at, expires_at FROM sessions
        WHERE user=? AND expires_at>? ORDER BY created_at DESC, public_id DESC LIMIT ?""",
        (user, now, MAX_SESSIONS)).fetchall()
    return [{"id":row["public_id"], "created_at":row["created_at"],
             "expires_at":row["expires_at"], "current":row["public_id"]==current_id} for row in rows]


def revoke_public(conn, user, public_id):
    if not isinstance(public_id, str) or not _PUBLIC_ID.fullmatch(public_id):
        return False
    return conn.execute("DELETE FROM sessions WHERE user=? AND public_id=?", (user, public_id)).rowcount == 1


def add_login(conn, user, now=None):
    now = int(time.time()) if now is None else int(now)
    conn.execute("INSERT INTO login_activity(user,created_at) VALUES (?,?)", (user, now))
    conn.execute("""DELETE FROM login_activity WHERE user=? AND id NOT IN (
        SELECT id FROM login_activity WHERE user=? ORDER BY id DESC LIMIT ?
    )""", (user, user, MAX_LOGINS))


def logins_for(conn, user):
    rows = conn.execute("""SELECT created_at FROM login_activity WHERE user=?
        ORDER BY id DESC LIMIT ?""", (user, MAX_LOGINS)).fetchall()
    return [{"created_at":row["created_at"]} for row in rows]


def resolve_operator(conn, configured):
    """A missing configured account never acquires operator privileges later."""
    if not isinstance(configured, str) or not re.fullmatch(r"[a-zA-Z0-9_]{3,32}", configured):
        return None
    return configured if conn.execute("SELECT 1 FROM users WHERE name=?", (configured,)).fetchone() else None
