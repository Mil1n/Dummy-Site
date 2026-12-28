"""Isolated synthetic tests for the owner-scoped manual incident journal."""
import json
from pathlib import Path
import tempfile
import threading
import unittest

from flask import Flask, abort, request, session

from control_incidents import (
    MAX_BODY, InvalidIncidents, duration_seconds, parse_utc,
    register_incidents, validate_incidents,
)


def incident(**overrides):
    record = {
        "id": "fixture-001", "title": "Synthetic incident", "severity": "medium",
        "status": "open", "start": "2026-12-28T10:00:00Z", "end": None,
        "notes": "Synthetic notes",
    }
    record.update(overrides)
    return record


class ValidationTest(unittest.TestCase):
    def test_canonical_utc_and_recorded_duration(self):
        self.assertEqual(parse_utc("2026-12-28T10:00:00Z").isoformat(), "2026-12-28T10:00:00+00:00")
        for value in ("2026-02-30T10:00:00Z", "2026-12-28T10:00Z",
                      "2026-12-28T10:00:00+00:00", "2026-12-28T10:00:00.000Z",
                      "2026-12-28T25:00:00Z", "2026-12-28", None):
            with self.subTest(value=value), self.assertRaises(InvalidIncidents):
                parse_utc(value)
        self.assertIsNone(duration_seconds(incident()))
        self.assertEqual(duration_seconds(incident(status="resolved", end="2026-12-28T10:00:00Z")), 0)
        self.assertEqual(duration_seconds(incident(status="resolved", end="2026-12-29T11:01:02Z")), 90062)

    def test_strict_fields_status_limits_and_text(self):
        bad = [
            [incident(extra="forbidden")], [incident(id="../bad")], [incident(title=" ")],
            [incident(title="x"*101)], [incident(notes="x"*801)], [incident(notes="a\x00b")],
            [incident(severity="urgent")], [incident(status="unknown")],
            [incident(end="2026-12-28T12:00:00Z")], [incident(status="resolved")],
            [incident(status="resolved", end="2026-12-28T09:00:00Z")],
            [incident(), incident()], [incident(id=f"i{i}") for i in range(101)],
            [incident(notes="\ud800")],
            [incident(id=str(i), notes="🙂"*800) for i in range(100)],
        ]
        for value in bad:
            with self.subTest(size=len(value)), self.assertRaises(InvalidIncidents):
                validate_incidents(value)
        valid = validate_incidents([incident(title="  Example  ", notes="<script>literal text</script>\nline")])
        self.assertEqual(valid[0]["title"], "Example")
        self.assertIn("<script>", valid[0]["notes"])  # remains plain text, never HTML


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, SECRET_KEY="synthetic-test-secret", MAX_CONTENT_LENGTH=MAX_BODY)
        def require_user():
            if not session.get("user"):
                abort(401)
            return session["user"]
        self.csrf_mode = None
        self.csrf_calls = 0
        def require_csrf():
            if request.headers.get("X-CSRF-Token") != "fixture-token":
                abort(403)
            self.csrf_calls += 1
            if self.csrf_mode == 'revoked' and self.csrf_calls == 2:
                abort(401)
            if self.csrf_mode == 'other' and self.csrf_calls == 2:
                return 'different-owner'
            return session.get('user')
        register_incidents(self.app, Path(self.temp.name) / "fixture.sqlite3", require_user, require_csrf)

    def tearDown(self):
        self.temp.cleanup()

    def client(self, owner=None):
        client = self.app.test_client()
        if owner:
            with client.session_transaction() as s:
                s["user"] = owner
        return client

    @staticmethod
    def save(client, revision, records, csrf=True):
        return client.post("/api/control/incidents", json={"revision": revision, "incidents": records},
                           headers={"X-CSRF-Token": "fixture-token"} if csrf else {})

    def test_auth_csrf_owner_isolation_and_revision_cas(self):
        guest, a, b = self.client(), self.client("owner-a"), self.client("owner-b")
        self.assertEqual(guest.get("/api/control/incidents").status_code, 401)
        self.assertEqual(self.save(guest, 0, [incident()]).status_code, 401)
        self.assertEqual(self.save(a, 0, [incident()], csrf=False).status_code, 403)
        self.assertEqual(a.get("/api/control/incidents").json, {"revision": 0, "incidents": []})
        first = self.save(a, 0, [incident()])
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json["revision"], 1)
        self.assertEqual(first.headers["Cache-Control"], "no-store")
        self.assertEqual(b.get("/api/control/incidents").json, {"revision": 0, "incidents": []})
        self.assertEqual(self.save(b, 0, [incident(title="Second owner")]).status_code, 200)
        stale = self.save(a, 0, [incident(title="Stale write")])
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json, {"error": "revision_conflict", "revision": 1})
        self.assertEqual(a.get("/api/control/incidents").json["incidents"][0]["title"], "Synthetic incident")
        closed = self.save(a, 1, [incident(status="resolved", end="2026-12-28T10:05:00Z")])
        self.assertEqual(closed.json["revision"], 2)
        self.assertEqual(duration_seconds(closed.json["incidents"][0]), 300)
        self.assertEqual(self.save(a, 2, []).json, {"revision": 3, "incidents": []})
        self.assertEqual(b.get("/api/control/incidents").json["incidents"][0]["title"], "Second owner")

    def test_invalid_or_oversized_snapshot_does_not_change_revision(self):
        c = self.client("owner-a")
        self.assertEqual(self.save(c, 0, [incident()]).status_code, 200)
        self.assertEqual(self.save(c, True, [incident()]).status_code, 400)
        self.assertEqual(self.save(c, 1, [incident(status="resolved")]).status_code, 400)
        self.assertEqual(self.save(c, 1, [incident(), incident()]).status_code, 400)
        response = c.post("/api/control/incidents", data=json.dumps({"revision": 1, "incidents": [], "extra": "x"*MAX_BODY}),
                          content_type="application/json", headers={"X-CSRF-Token": "fixture-token"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(c.get("/api/control/incidents").json, {"revision": 1, "incidents": [incident()]})

    def test_recheck_session_and_owner_inside_write_transaction(self):
        c = self.client("owner-a")
        self.assertEqual(self.save(c, 0, [incident()]).status_code, 200)
        for mode, status in (("revoked", 401), ("other", 403)):
            self.csrf_mode, self.csrf_calls = mode, 0
            response = self.save(c, 1, [incident(title="Should not write")])
            self.assertEqual(response.status_code, status)
            self.assertEqual(self.csrf_calls, 2)
            self.assertEqual(c.get("/api/control/incidents").json, {"revision": 1, "incidents": [incident()]})
        self.csrf_mode = None
        self.assertEqual(self.save(c, 1, [incident(title="Valid after rollback")]).status_code, 200)

    def test_concurrent_same_owner_writes_only_one_wins(self):
        barrier = threading.Barrier(2)
        outcomes = []
        def write(label):
            c = self.client("owner-race")
            barrier.wait(timeout=5)
            response = self.save(c, 0, [incident(title=label)])
            outcomes.append((response.status_code, label))
        threads = [threading.Thread(target=write, args=(label,)) for label in ("First", "Second")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(sorted(status for status, _ in outcomes), [200, 409])
        expected = next(label for status, label in outcomes if status == 200)
        saved = self.client("owner-race").get("/api/control/incidents").json
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(saved["incidents"][0]["title"], expected)


if __name__ == "__main__":
    unittest.main()
