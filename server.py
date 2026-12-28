"""Optional MilinCloud accounts, revocable sessions and restricted load metrics."""
import json
import hmac
import os
import re
import secrets
import sqlite3
import time
from collections import OrderedDict
from threading import Lock
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, request, session, send_from_directory
from werkzeug.security import check_password_hash, generate_password_hash

import control_accounts as accounts
from control_metrics import register_metrics
from control_infrastructure import register_infrastructure
from control_monitor import register_monitor
from control_incidents import register_incidents

app = Flask(__name__, static_folder="assets")
_AUTH_WINDOW = 60
_AUTH_MAX = 8
_AUTH_BUCKETS = OrderedDict()
_AUTH_LOCK = Lock()


def auth_throttled(address, action, clock=time.monotonic):
    now = clock()
    key = (address or "", action)
    with _AUTH_LOCK:
        for old_key, (_, until) in list(_AUTH_BUCKETS.items()):
            if until <= now:
                _AUTH_BUCKETS.pop(old_key, None)
        count, until = _AUTH_BUCKETS.get(key, (0, now + _AUTH_WINDOW))
        if count >= _AUTH_MAX:
            return True
        _AUTH_BUCKETS[key] = (count + 1, until)
        _AUTH_BUCKETS.move_to_end(key)
        while len(_AUTH_BUCKETS) > 2048:
            _AUTH_BUCKETS.popitem(last=False)
        return False


app.config.update(
    SECRET_KEY=os.getenv("MILIN_SECRET") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=4096,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.getenv("MILIN_HTTPS") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(seconds=accounts.SESSION_TTL),
    SESSION_REFRESH_EACH_REQUEST=False,
    # Local-only defaults prevent a DNS-rebound Host from reaching private data.
    # A reverse proxy must explicitly configure its intended public host name(s).
    TRUSTED_HOSTS=[host.strip() for host in os.getenv(
        "MILIN_TRUSTED_HOSTS", "localhost,127.0.0.1,[::1]"
    ).split(",") if host.strip()] or ["localhost", "127.0.0.1", "[::1]"],
)
directory = Path(os.getenv("MILIN_DATA", Path.home() / ".milincloud")).resolve()
if directory.is_relative_to(Path(app.root_path)):
    raise RuntimeError("Keep MILIN_DATA outside the web root")
directory.mkdir(mode=0o700, parents=True, exist_ok=True)
db = directory / "accounts.sqlite3"
accounts.init_db(db)
OPERATOR_RESERVED = os.getenv("MILIN_OPERATOR") or ""
with closing(accounts.connect(db)) as conn:
    OPERATOR_NAME = accounts.resolve_operator(conn, OPERATOR_RESERVED)


def _same_origin_json():
    # A missing Fetch Metadata header is allowed for older same-origin clients.
    # An explicit cross-origin header or Origin mismatch is always rejected.
    if request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
        abort(403)
    origin = request.headers.get("Origin")
    expected = request.host_url.rstrip("/")
    if app.config["SESSION_COOKIE_SECURE"]:
        # TLS may terminate on the configured HTTPS reverse proxy. Do not trust
        # arbitrary incoming forwarded headers.
        expected = "https://" + request.host
    if origin is not None and origin != expected:
        abort(403)
    if not request.is_json:
        abort(415)
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    return data


def _authenticated(conn=None):
    token = session.get("sid")
    if conn is None:
        with closing(accounts.connect(db)) as local:
            row = accounts.find_session(local, token)
    else:
        row = accounts.find_session(conn, token)
    if row is None:
        # Signed-cookie-only sessions from older versions do not authenticate.
        if session:
            session.clear()
        return None
    return row


def require_user():
    row = _authenticated()
    if row is None:
        abort(401)
    return row["user"]


def require_operator():
    row = _authenticated()
    if row is None or OPERATOR_NAME is None or row["user"] != OPERATOR_NAME:
        abort(403)
    return row["user"]


def require_control_csrf():
    """Verify a live authenticated session, same-origin JSON and its CSRF."""
    row = _authenticated()
    if row is None:
        abort(401)
    _same_origin_json()
    supplied = request.headers.get("X-CSRF-Token", "")
    expected = accounts.csrf_token(session.get("sid"), app.secret_key)
    if not expected or len(supplied) != len(expected) or not hmac.compare_digest(
        supplied.encode("utf-8"), expected.encode("ascii")
    ):
        abort(403)
    return row["user"]


def _session_response(row=None):
    if row is None:
        row = _authenticated()
    if row is None:
        return {"user": "", "csrf": "", "operator": False}
    return {"user":row["user"],
            "csrf":accounts.csrf_token(session.get("sid"), app.secret_key),
            "operator":OPERATOR_NAME is not None and row["user"] == OPERATOR_NAME}


def _install_cookie(token):
    session.clear()
    session["sid"] = token
    session.permanent = True


def _live_for_mutation(conn, user):
    row = _authenticated(conn)
    if row is None or row["user"] != user:
        abort(401)
    return row


@app.get("/")
@app.get("/index.html")
def index():
    return public("index.html")


@app.get("/<filename>")
def public(filename):
    if filename not in {
        "index.html", "style.css", "script.js", "control.html",
        "control-shell.mjs", "control-shell.css",
        "control-metrics.mjs", "control-metrics.css",
        "control-infrastructure.mjs", "control-infrastructure.css",
        "control-monitor.mjs", "control-monitor.css",
        "control-incidents.mjs", "control-incidents.css",
        "control-account.mjs", "control-account.css"
    }:
        abort(404)
    return send_from_directory(app.root_path, filename)

@app.before_request
def control_body_limits():
    # Allow bounded owner snapshots without relaxing credential endpoint limits.
    if request.method == "POST":
        limits = {"/api/control/infrastructure": 32 * 1024,
                  "/api/control/incidents": 128 * 1024}
        if request.path in limits:
            request.max_content_length = limits[request.path]

@app.after_request
def headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/api/lab/status")
def lab_status():
    return {"status": "ok", "service": "MilinCloud demo"}


@app.post("/api/lab/echo")
def lab_echo():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("message"), str) or len(data["message"]) > 300:
        return {"error": "message_required_max_300"}, 400
    return {"message": data["message"], "length": len(data["message"])}


@app.get("/api/load")
def load():
    row = _authenticated()
    allowed = row is not None and OPERATOR_NAME is not None and row["user"] == OPERATOR_NAME
    return {"load": round(os.getloadavg()[0], 2) if allowed and hasattr(os, "getloadavg") else None}


@app.get("/api/session")
def current():
    return _session_response()


def preferences(data):
    prefs = data.get("settings")
    if not isinstance(prefs, dict) or set(prefs) != {"node", "lang", "light"}:
        abort(400)
    if (prefs["lang"] not in ("ru", "en") or type(prefs["light"]) is not bool
            or type(prefs["node"]) is not int or prefs["node"] not in range(6)):
        abort(400)
    return json.dumps(prefs)


def _valid_password(password):
    return isinstance(password, str) and 12 <= len(password) <= 128


@app.post("/api/<action>")
def account(action):
    data = _same_origin_json()
    if action in ("register", "login") and auth_throttled(request.remote_addr, action):
        return {"error": "too_many_requests"}, 429, {"Retry-After": str(_AUTH_WINDOW)}
    if action == "logout":
        with closing(accounts.connect(db)) as conn, conn:
            accounts.revoke_token(conn, session.get("sid"))
        session.clear()
        return {"user":"", "csrf":"", "operator":False}
    if action == "save":
        with closing(accounts.connect(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = _authenticated(conn)
            if row is None:
                abort(401)
            conn.execute("UPDATE users SET prefs=? WHERE name=?", (preferences(data), row["user"]))
        return _session_response()
    if action not in ("register", "login"):
        abort(404)
    name, password = data.get("username"), data.get("password")
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_]{3,32}", name) or not _valid_password(password):
        abort(400)
    if action == "register":
        if OPERATOR_RESERVED and name.casefold() == OPERATOR_RESERVED.casefold():
            abort(409)
        prefs = preferences(data)
        digest = generate_password_hash(password)
        with closing(accounts.connect(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("INSERT INTO users VALUES (?, ?, ?)", (name, digest, prefs))
            except sqlite3.IntegrityError:
                abort(409)
            accounts.revoke_token(conn, session.get("sid"))
            token = accounts.create_session(conn, name)
    else:
        # Verify the expensive hash outside a write transaction. Recheck that
        # the password digest is unchanged before issuing a session.
        with closing(accounts.connect(db)) as conn:
            row = conn.execute("SELECT digest, prefs FROM users WHERE name=?", (name,)).fetchone()
        if not row or not check_password_hash(row["digest"], password):
            abort(401)
        digest, prefs = row["digest"], row["prefs"]
        with closing(accounts.connect(db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            latest = conn.execute("SELECT digest, prefs FROM users WHERE name=?", (name,)).fetchone()
            if not latest or latest["digest"] != digest:
                abort(401)
            prefs = latest["prefs"]
            accounts.revoke_token(conn, session.get("sid"))
            token = accounts.create_session(conn, name)
            accounts.add_login(conn, name)
    _install_cookie(token)
    return {**_session_response(), "settings":json.loads(prefs)}


@app.get("/api/control/account/sessions")
def control_sessions():
    with closing(accounts.connect(db)) as conn:
        row = _authenticated(conn)
        if row is None:
            abort(401)
        return {"sessions":accounts.sessions_for(conn, row["user"], row["public_id"]),
                "ttl_seconds":accounts.SESSION_TTL}


@app.get("/api/control/account/logins")
def control_logins():
    with closing(accounts.connect(db)) as conn:
        row = _authenticated(conn)
        if row is None:
            abort(401)
        return {"logins":accounts.logins_for(conn, row["user"])}


@app.post("/api/control/account/revoke")
def control_revoke():
    user = require_control_csrf()
    data = request.get_json()
    if set(data) != {"id"} or not isinstance(data["id"], str):
        abort(400)
    with closing(accounts.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _live_for_mutation(conn, user)
        current_id = data["id"] == row["public_id"]
        # The public ID is only useful within the current authenticated account.
        if not accounts.revoke_public(conn, user, data["id"]):
            abort(404)
    if current_id:
        session.clear()
    return _session_response()


@app.post("/api/control/account/password")
def control_password():
    user = require_control_csrf()
    if (auth_throttled(request.remote_addr, "password-change-address")
            or auth_throttled(user, "password-change-user")):
        return {"error":"too_many_requests"}, 429, {"Retry-After":str(_AUTH_WINDOW)}
    data = request.get_json()
    if set(data) != {"old_password", "new_password"}:
        abort(400)
    old, new = data["old_password"], data["new_password"]
    if not _valid_password(old) or not _valid_password(new) or old == new:
        abort(400)
    with closing(accounts.connect(db)) as conn:
        row = conn.execute("SELECT digest FROM users WHERE name=?", (user,)).fetchone()
    if not row or not check_password_hash(row["digest"], old):
        abort(401)
    digest = row["digest"]
    new_digest = generate_password_hash(new)
    with closing(accounts.connect(db)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _live_for_mutation(conn, user)
        latest = conn.execute("SELECT digest FROM users WHERE name=?", (user,)).fetchone()
        if not latest or latest["digest"] != digest:
            abort(401)
        conn.execute("UPDATE users SET digest=? WHERE name=?", (new_digest, user))
        conn.execute("DELETE FROM sessions WHERE user=?", (user,))
        token = accounts.create_session(conn, user)
    _install_cookie(token)
    return _session_response()

# Each new data source independently authorizes access before reading or writing.
register_metrics(app, require_operator, directory)
register_infrastructure(app, db, require_user, require_control_csrf)
register_monitor(app, require_operator, directory)
register_incidents(app, db, require_user, require_control_csrf)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080)
