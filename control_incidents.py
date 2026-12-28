"""Owner-scoped manual incident journal with revision-checked atomic saves."""
from contextlib import closing
from datetime import datetime
import json
import re
import sqlite3

from flask import abort, request


MAX_INCIDENTS = 100
MAX_BODY = 128 * 1024
MAX_REVISION = 2**53 - 1
SEVERITIES = frozenset(("low", "medium", "high", "critical"))
FIELDS = frozenset(("id", "title", "severity", "status", "start", "end", "notes"))
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_BAD_TITLE = re.compile(r"[\x00-\x1f\x7f]")
_BAD_NOTES = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class InvalidIncidents(ValueError):
    """Invalid incident journal schema."""


def parse_utc(value):
    """Accept only a canonical UTC timestamp at second precision."""
    if not isinstance(value, str) or not _UTC.fullmatch(value):
        raise InvalidIncidents("invalid_utc")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise InvalidIncidents("invalid_utc") from exc
    if parsed.isoformat(timespec="seconds").replace("+00:00", "Z") != value:
        raise InvalidIncidents("invalid_utc")
    return parsed


def duration_seconds(incident):
    """Recorded duration only; an open incident has no recorded endpoint."""
    if incident.get("status") != "resolved":
        return None
    return int((parse_utc(incident["end"]) - parse_utc(incident["start"])).total_seconds())


def validate_incidents(value):
    if not isinstance(value, list) or len(value) > MAX_INCIDENTS:
        raise InvalidIncidents("invalid_incident_count")
    result = []
    ids = set()
    for row in value:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise InvalidIncidents("invalid_incident_fields")
        incident_id, title, notes = row["id"], row["title"], row["notes"]
        if not isinstance(incident_id, str) or not _ID.fullmatch(incident_id) or incident_id in ids:
            raise InvalidIncidents("invalid_incident_id")
        if (not isinstance(title, str) or not title.strip() or len(title) > 100
                or _BAD_TITLE.search(title)):
            raise InvalidIncidents("invalid_incident_title")
        if not isinstance(notes, str) or len(notes) > 800 or _BAD_NOTES.search(notes):
            raise InvalidIncidents("invalid_incident_notes")
        if not isinstance(row["severity"], str) or row["severity"] not in SEVERITIES:
            raise InvalidIncidents("invalid_incident_severity")
        if row["status"] not in ("open", "resolved"):
            raise InvalidIncidents("invalid_incident_status")
        start = parse_utc(row["start"])
        if row["status"] == "open":
            if row["end"] is not None:
                raise InvalidIncidents("open_incident_has_end")
        elif parse_utc(row["end"]) < start:
            raise InvalidIncidents("end_before_start")
        ids.add(incident_id)
        result.append({
            "id": incident_id, "title": title.strip(), "severity": row["severity"],
            "status": row["status"], "start": row["start"], "end": row["end"],
            "notes": notes,
        })
    # Check UTF-8 rather than character count; rejects unpaired surrogates.
    try:
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > MAX_BODY:
            raise InvalidIncidents("incident_snapshot_too_large")
    except UnicodeEncodeError as exc:
        raise InvalidIncidents("invalid_incident_text") from exc
    return result


def _snapshot(row):
    if row is None:
        return 0, []
    revision, payload = row
    if type(revision) is not int or not 1 <= revision <= MAX_REVISION:
        raise InvalidIncidents("stored_revision_invalid")
    return revision, validate_incidents(json.loads(payload))


def register_incidents(app, db, require_user, require_control_csrf):
    """Add authenticated GET and CSRF-protected POST routes to the existing app."""
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS control_incident_snapshots (
                owner TEXT PRIMARY KEY NOT NULL,
                revision INTEGER NOT NULL CHECK(revision > 0),
                payload TEXT NOT NULL
            )
        """)

    @app.get("/api/control/incidents")
    def control_incidents_get():
        owner = require_user()
        if not isinstance(owner, str) or not owner:
            abort(401)
        try:
            with closing(sqlite3.connect(db, timeout=5)) as conn:
                revision, incidents = _snapshot(conn.execute(
                    "SELECT revision, payload FROM control_incident_snapshots WHERE owner=?",
                    (owner,),
                ).fetchone())
            return {"revision": revision, "incidents": incidents}, 200, {"Cache-Control": "no-store"}
        except (sqlite3.Error, InvalidIncidents, json.JSONDecodeError):
            return {"error": "incident_store_unavailable"}, 503

    @app.post("/api/control/incidents")
    def control_incidents_post():
        owner = require_user()
        if not isinstance(owner, str) or not owner:
            abort(401)
        if require_control_csrf() != owner:
            abort(403)
        if request.content_length is not None and request.content_length > MAX_BODY:
            return {"error": "incident_snapshot_too_large"}, 413
        raw = request.get_data(cache=True)
        if len(raw) > MAX_BODY:
            return {"error": "incident_snapshot_too_large"}, 413
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) != {"revision", "incidents"}:
            return {"error": "invalid_incident_snapshot"}, 400
        expected = data["revision"]
        if type(expected) is not int or not 0 <= expected < MAX_REVISION:
            return {"error": "invalid_revision"}, 400
        try:
            incidents = validate_incidents(data["incidents"])
            payload = json.dumps(incidents, ensure_ascii=False, separators=(",", ":"))
        except InvalidIncidents as exc:
            code = str(exc)
            return {"error": code}, 413 if code == "incident_snapshot_too_large" else 400

        try:
            # SQLite's immediate transaction serializes competing writers before
            # reading the revision. No stale snapshot can overwrite a newer one.
            with closing(sqlite3.connect(db, timeout=5)) as conn:
                conn.execute("BEGIN IMMEDIATE")
                # The account/session tables share this SQLite database. Recheck
                # after the write lock so a revocation that committed before
                # this transaction cannot authorize a journal mutation.
                if require_control_csrf() != owner:
                    abort(403)
                row = conn.execute(
                    "SELECT revision,payload FROM control_incident_snapshots WHERE owner=?",
                    (owner,),
                ).fetchone()
                revision, _ = _snapshot(row)
                if expected != revision:
                    conn.rollback()
                    return {"error": "revision_conflict", "revision": revision}, 409
                next_revision = revision + 1
                if row is None:
                    conn.execute(
                        "INSERT INTO control_incident_snapshots(owner,revision,payload) VALUES(?,?,?)",
                        (owner, next_revision, payload),
                    )
                else:
                    updated = conn.execute(
                        "UPDATE control_incident_snapshots SET revision=?,payload=? WHERE owner=? AND revision=?",
                        (next_revision, payload, owner, expected),
                    )
                    if updated.rowcount != 1:
                        conn.rollback()
                        return {"error": "revision_conflict", "revision": revision}, 409
                conn.commit()
            return {"revision": next_revision, "incidents": incidents}, 200, {"Cache-Control": "no-store"}
        except (sqlite3.Error, InvalidIncidents, json.JSONDecodeError):
            return {"error": "incident_store_unavailable"}, 503
