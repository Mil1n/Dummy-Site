import json
from pathlib import Path
import tempfile
import unittest

from flask import Flask, abort, request, session

from control_infrastructure import (
    MAX_BYTES, MAX_EDGES, MAX_NODES, InfrastructureError,
    register_infrastructure, validate_snapshot,
)


def node(identity="n1", **changes):
    return {"id": identity, "name": "Example node", "region": "Region A",
            "type": "compute", "status": "planned", "x": 20, "y": 45, "notes": "", **changes}


def snapshot(revision=0, nodes=None, edges=None):
    return {"revision": revision, "nodes": nodes if nodes is not None else [], "edges": edges if edges is not None else []}


class InfrastructureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "fixture.sqlite3"
        self.app = Flask(__name__)
        self.app.secret_key = "synthetic-only"
        self.app.config.update(TESTING=True, MAX_CONTENT_LENGTH=65536)
        self.csrf_calls = 0
        self.revoke_during_write = False

        def require_user():
            if not session.get("user"):
                abort(401)
            return session["user"]

        def require_csrf():
            owner = require_user()
            self.csrf_calls += 1
            if self.revoke_during_write and self.csrf_calls == 2:
                abort(401)
            if request.headers.get("X-CSRF-Token") != "fixture-token":
                abort(403)
            return owner

        register_infrastructure(self.app, self.db, require_user, require_csrf)
        self.a = self.app.test_client()
        self.b = self.app.test_client()
        with self.a.session_transaction() as s:
            s["user"] = "alice"
        with self.b.session_transaction() as s:
            s["user"] = "bob"

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def save(client, data, csrf=True):
        return client.post("/api/control/infrastructure", json=data,
                           headers={"X-CSRF-Token": "fixture-token"} if csrf else {})

    def test_owner_isolation_and_revision_compare_and_swap(self):
        self.assertEqual(self.a.get("/api/control/infrastructure").json, snapshot())
        self.assertEqual(self.b.get("/api/control/infrastructure").json, snapshot())
        a = self.save(self.a, snapshot(nodes=[node("a")]))
        self.assertEqual(a.status_code, 200)
        self.assertEqual(a.json["revision"], 1)
        self.assertEqual(self.b.get("/api/control/infrastructure").json, snapshot())
        b = self.save(self.b, snapshot(nodes=[node("b")]))
        self.assertEqual(b.status_code, 200)
        self.assertEqual(b.json["revision"], 1)
        stale = self.save(self.a, snapshot(nodes=[node("overwrite")]))
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json, {"error": "revision_conflict", "revision": 1})
        self.assertEqual(self.a.get("/api/control/infrastructure").json["nodes"][0]["id"], "a")
        updated = self.save(self.a, snapshot(1, [node("a", name="Renamed")]))
        self.assertEqual(updated.json["revision"], 2)
        self.assertEqual(self.b.get("/api/control/infrastructure").json["nodes"][0]["id"], "b")

    def test_auth_csrf_and_live_session_recheck(self):
        guest = self.app.test_client()
        self.assertEqual(guest.get("/api/control/infrastructure").status_code, 401)
        self.assertEqual(self.save(guest, snapshot()).status_code, 401)
        self.assertEqual(self.save(self.a, snapshot(), csrf=False).status_code, 403)
        self.csrf_calls = 0
        self.revoke_during_write = True
        self.assertEqual(self.save(self.a, snapshot(nodes=[node()])).status_code, 401)
        self.assertEqual(self.a.get("/api/control/infrastructure").json, snapshot())

    def test_strict_bounds_duplicate_and_endpoint_validation(self):
        for bad in (
            snapshot(nodes=[node("a", port=22)]),
            snapshot(nodes=[node("a", x=101)]),
            snapshot(nodes=[node("a", y=True)]),
            snapshot(nodes=[node("a", x=10 ** 500)]),
            snapshot(nodes=[node("a", type="arbitrary")]),
            snapshot(nodes=[node("a", status="scan")]),
            snapshot(nodes=[node("a", notes="x" * 301)]),
            snapshot(nodes=[node("../a")]),
            snapshot(nodes=[node("a"), node("a")]),
            snapshot(nodes=[node(str(i)) for i in range(MAX_NODES + 1)]),
            snapshot(nodes=[node("a")], edges=[{"from": "a", "to": "a"}]),
            snapshot(nodes=[node("a")], edges=[{"from": "a", "to": "other"}]),
            snapshot(nodes=[node("a"), node("b")], edges=[{"from": "a", "to": "b"}, {"from": "b", "to": "a"}]),
            snapshot(nodes=[node("a"), node("b")], edges=[{"from": "a", "to": "b"}] * (MAX_EDGES + 1)),
            {"revision": True, "nodes": [], "edges": []},
        ):
            with self.subTest(bad=str(bad)[:100]):
                with self.assertRaises(InfrastructureError):
                    validate_snapshot(bad)

    def test_disallows_obvious_address_and_credential_labels(self):
        for text in ("https://example.test", "192.0.2.1", "2001:db8::1", "token=abc", "пароль: test"):
            with self.assertRaises(InfrastructureError):
                validate_snapshot(snapshot(nodes=[node(notes=text)]))
        clean = validate_snapshot(snapshot(nodes=[node(name="  Demo A  ", x=12.345)]))
        self.assertEqual(clean["nodes"][0]["name"], "Demo A")
        self.assertEqual(clean["nodes"][0]["x"], 12.35)

    def test_invalid_or_oversized_body_does_not_change_storage(self):
        bad = self.save(self.a, snapshot(nodes=[node("x", name="")]))
        self.assertEqual(bad.status_code, 400)
        oversized = self.a.post("/api/control/infrastructure", data=b"x" * (MAX_BYTES + 1),
                                content_type="application/json", headers={"X-CSRF-Token": "fixture-token"})
        self.assertEqual(oversized.status_code, 413)
        self.assertEqual(self.a.get("/api/control/infrastructure").json, snapshot())

    def test_delete_nodes_requires_server_valid_edge_endpoints(self):
        data = snapshot(nodes=[node("a"), node("b")], edges=[{"from": "a", "to": "b"}])
        self.assertEqual(self.save(self.a, data).status_code, 200)
        invalid = self.save(self.a, snapshot(1, [node("a")], [{"from": "a", "to": "b"}]))
        self.assertEqual(invalid.status_code, 400)
        valid = self.save(self.a, snapshot(1, [node("a")], []))
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(valid.json["edges"], [])


if __name__ == "__main__":
    unittest.main()
