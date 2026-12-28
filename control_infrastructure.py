"""Owner-scoped manual infrastructure diagrams. Never connects to depicted nodes."""
from __future__ import annotations

import ipaddress
import json
import math
import re
import sqlite3
from contextlib import closing

from flask import abort, request

MAX_NODES = 24
MAX_EDGES = 60
MAX_BYTES = 32768
MAX_REVISION = 2_147_483_647
ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
TYPES = frozenset(("compute", "database", "storage", "network", "service", "other"))
STATUSES = frozenset(("unknown", "planned", "online", "degraded", "offline"))
TABLE = "control_infrastructure"
_URL = re.compile(r"(?:[a-z][a-z0-9+.-]*://|www\.)", re.I)
_IP4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_IP6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{0,4}:){2,}[0-9a-f:]{0,39}(?![\w:])", re.I)
_SECRET = re.compile(r"(?:\b(?:password|passwd|token|api[_ -]?key|secret|пароль|токен)\s*[:=]|-----BEGIN [^-]+PRIVATE KEY-----)", re.I)


class InfrastructureError(ValueError):
    """Invalid manual diagram data."""


def _identifier(value):
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise InfrastructureError("invalid_id")
    return value


def _sensitive(text):
    if _URL.search(text) or _SECRET.search(text):
        return True
    for pattern in (_IP4, _IP6):
        for match in pattern.finditer(text):
            try:
                ipaddress.ip_address(match.group(0))
            except ValueError:
                continue
            return True
    return False


def _label(value, limit, required=True):
    if not isinstance(value, str) or len(value) > limit or any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise InfrastructureError("invalid_text")
    clean = value.strip()
    if required and not clean:
        raise InfrastructureError("invalid_text")
    if _sensitive(clean):
        raise InfrastructureError("sensitive_label")
    return clean


def _coord(value):
    if type(value) not in (int, float) or not 0 <= value <= 100 or not math.isfinite(value):
        raise InfrastructureError("invalid_coordinate")
    return round(value, 2)


def validate_snapshot(raw):
    """Strictly validate the complete diagram; no arbitrary host/URL/secret fields."""
    if not isinstance(raw, dict) or set(raw) != {"revision", "nodes", "edges"}:
        raise InfrastructureError("invalid_snapshot")
    revision = raw["revision"]
    if type(revision) is not int or not 0 <= revision <= MAX_REVISION:
        raise InfrastructureError("invalid_revision")
    if not isinstance(raw["nodes"], list) or len(raw["nodes"]) > MAX_NODES:
        raise InfrastructureError("node_limit")
    if not isinstance(raw["edges"], list) or len(raw["edges"]) > MAX_EDGES:
        raise InfrastructureError("edge_limit")
    nodes = []
    known = set()
    for raw_node in raw["nodes"]:
        if not isinstance(raw_node, dict) or set(raw_node) != {"id", "name", "region", "type", "status", "x", "y", "notes"}:
            raise InfrastructureError("invalid_node")
        identity = _identifier(raw_node["id"])
        if identity in known:
            raise InfrastructureError("duplicate_node")
        known.add(identity)
        kind, status = raw_node["type"], raw_node["status"]
        if not isinstance(kind, str) or kind not in TYPES or not isinstance(status, str) or status not in STATUSES:
            raise InfrastructureError("invalid_kind")
        nodes.append({
            "id": identity, "name": _label(raw_node["name"], 60),
            "region": _label(raw_node["region"], 40, False),
            "type": kind, "status": status, "x": _coord(raw_node["x"]), "y": _coord(raw_node["y"]),
            "notes": _label(raw_node["notes"], 300, False),
        })
    edges = []
    seen = set()
    for raw_edge in raw["edges"]:
        if not isinstance(raw_edge, dict) or set(raw_edge) != {"from", "to"}:
            raise InfrastructureError("invalid_edge")
        origin, target = _identifier(raw_edge["from"]), _identifier(raw_edge["to"])
        if origin == target or origin not in known or target not in known:
            raise InfrastructureError("invalid_edge_endpoint")
        pair = tuple(sorted((origin, target)))
        if pair in seen:
            raise InfrastructureError("duplicate_edge")
        seen.add(pair)
        edges.append({"from": origin, "to": target})
    snapshot = {"revision": revision, "nodes": nodes, "edges": edges}
    if len(json.dumps(snapshot, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")) > MAX_BYTES:
        raise InfrastructureError("snapshot_too_large")
    return snapshot


def register_infrastructure(app, db, require_user, require_control_csrf):
    """Install manual owner-scoped diagram endpoints in the existing Flask app."""
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS control_infrastructure ("
            "owner TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL, snapshot TEXT NOT NULL)"
        )

    def read_row(conn, owner):
        row = conn.execute("SELECT revision, snapshot FROM control_infrastructure WHERE owner=?", (owner,)).fetchone()
        if row is None:
            return {"revision": 0, "nodes": [], "edges": []}
        payload = json.loads(row[1])
        if not isinstance(payload, dict) or payload.get("revision") != row[0]:
            raise InfrastructureError("stored_snapshot_invalid")
        return validate_snapshot(payload)

    @app.get("/api/control/infrastructure")
    def infrastructure_get():
        owner = require_user()
        try:
            with closing(sqlite3.connect(db, timeout=3)) as conn:
                return read_row(conn, owner)
        except (sqlite3.Error, InfrastructureError, ValueError, UnicodeError, RecursionError):
            return {"error": "storage_unavailable"}, 503

    @app.post("/api/control/infrastructure")
    def infrastructure_save():
        owner = require_user()
        if require_control_csrf() != owner:
            abort(403)
        # The host also configures the route's request body limit.
        if request.content_length is not None and request.content_length > MAX_BYTES:
            return {"error": "snapshot_too_large"}, 413
        try:
            if len(request.get_data(cache=True)) > MAX_BYTES:
                return {"error": "snapshot_too_large"}, 413
            candidate = validate_snapshot(request.get_json(silent=True))
        except (InfrastructureError, ValueError, RecursionError) as error:
            return {"error": str(error) if isinstance(error, InfrastructureError) else "invalid_snapshot"}, 400
        try:
            with closing(sqlite3.connect(db, timeout=3)) as conn:
                conn.execute("BEGIN IMMEDIATE")
                # Revalidate the live authenticated session under the write lock.
                # A concurrent revocation cannot commit before this mutation.
                if require_control_csrf() != owner:
                    abort(403)
                current = read_row(conn, owner)
                if candidate["revision"] != current["revision"]:
                    conn.rollback()
                    return {"error": "revision_conflict", "revision": current["revision"]}, 409
                if current["revision"] >= MAX_REVISION:
                    conn.rollback()
                    return {"error": "revision_limit"}, 409
                try:
                    updated = validate_snapshot({**candidate, "revision": current["revision"] + 1})
                except InfrastructureError:
                    conn.rollback()
                    return {"error": "snapshot_too_large"}, 413
                payload = json.dumps(updated, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                conn.execute(
                    "INSERT INTO control_infrastructure(owner,revision,snapshot) VALUES(?,?,?) "
                    "ON CONFLICT(owner) DO UPDATE SET revision=excluded.revision,snapshot=excluded.snapshot",
                    (owner, updated["revision"], payload),
                )
                conn.commit()
                return updated
        except (sqlite3.Error, InfrastructureError, ValueError, UnicodeError, RecursionError):
            return {"error": "storage_unavailable"}, 503
