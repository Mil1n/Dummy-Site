"""Optional MilinCloud accounts and load metrics."""
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, abort, request, session, send_from_directory

from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__, static_folder="assets")
app.config.update(
    SECRET_KEY=os.getenv("MILIN_SECRET") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=4096,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=os.getenv("MILIN_HTTPS") == "1",
)
directory = Path(os.getenv("MILIN_DATA", Path.home() / ".milincloud")).resolve()
if directory.is_relative_to(Path(app.root_path)):
    raise RuntimeError("Keep MILIN_DATA outside the web root")
directory.mkdir(mode=0o700, parents=True, exist_ok=True)
db = directory / "accounts.sqlite3"
with closing(sqlite3.connect(db)) as conn:
    conn.execute("CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, digest TEXT, prefs TEXT)")


@app.get("/")
@app.get("/index.html")
def index():
    return public("index.html")


@app.get("/<filename>")
def public(filename):
    if filename not in {"index.html", "style.css", "script.js"}:
        abort(404)
    return send_from_directory(app.root_path, filename)


@app.after_request
def headers(response):
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/api/load")
def load():
    return {"load": round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None}


@app.get("/api/session")
def current():
    return {"user": session.get("user", "")}


def preferences(data):
    prefs = data.get("settings")
    if not isinstance(prefs, dict) or set(prefs) != {"node", "lang", "light"}:
        abort(400)
    if (prefs["lang"] not in ("ru", "en") or type(prefs["light"]) is not bool
            or type(prefs["node"]) is not int or prefs["node"] not in range(6)):
        abort(400)
    return json.dumps(prefs)


@app.post("/api/<action>")
def account(action):
    if request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
        abort(403)
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    if action == "logout":
        session.clear()
        return current()
    with closing(sqlite3.connect(db)) as conn, conn:
        if action == "save":
            if "user" not in session:
                abort(401)
            conn.execute("UPDATE users SET prefs=? WHERE name=?",
                         (preferences(data), session["user"]))
            return current()
        name, password = data.get("username"), data.get("password")
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_]{3,32}", name):
            abort(400)
        if not isinstance(password, str) or not 12 <= len(password) <= 128:
            abort(400)
        if action == "register":
            prefs = preferences(data)
            try:
                conn.execute("INSERT INTO users VALUES (?, ?, ?)",
                             (name, generate_password_hash(password), prefs))
            except sqlite3.IntegrityError:
                abort(409)
        elif action == "login":
            row = conn.execute("SELECT digest, prefs FROM users WHERE name=?", (name,)).fetchone()
            if not row or not check_password_hash(row[0], password):
                abort(401)
            prefs = row[1]
        else:
            abort(404)
        session.clear()
        session["user"] = name
        return {"user": name, "settings": json.loads(prefs)}


if __name__ == "__main__":
    app.run(port=8080)
