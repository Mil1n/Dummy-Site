"""Synthetic account migration/session ownership/security regression fixtures."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

# Importing server always uses a temporary test directory in this module.
_startup = tempfile.TemporaryDirectory()
if "server" not in sys.modules:
    os.environ["MILIN_DATA"] = _startup.name
    os.environ.pop("MILIN_OPERATOR", None)
import server
import control_accounts as accounts
from flask import session
from werkzeug.security import generate_password_hash

PREFS = {"node": 1, "lang": "ru", "light": False}
PASSWORD = "fixture-password-123"
NEW_PASSWORD = "another-fixture-password-456"


class SecurityCenterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "accounts.sqlite3"
        accounts.init_db(self.path)
        self.patches = [
            patch.object(server, "db", self.path),
            patch.object(server, "OPERATOR_NAME", None),
            patch.object(server, "OPERATOR_RESERVED", ""),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(self.temp.cleanup)
        for item in self.patches:
            self.addCleanup(item.stop)
        server._AUTH_BUCKETS.clear()
        self.app = server.app

    def data(self, name, password=PASSWORD):
        return {"username":name, "password":password, "settings":PREFS}

    def register(self, name):
        client = self.app.test_client()
        self.assertEqual(client.post("/api/register", json=self.data(name)).status_code, 200)
        return client

    def login(self, name, password=PASSWORD):
        client = self.app.test_client()
        self.assertEqual(client.post("/api/login", json=self.data(name,password)).status_code, 200)
        return client

    def current(self, client):
        return client.get("/api/session").json

    def headers(self, client):
        return {"X-CSRF-Token":self.current(client)["csrf"]}

    def rows(self, client):
        response = client.get("/api/control/account/sessions")
        self.assertEqual(response.status_code, 200)
        return response.json["sessions"]

    def token(self, client):
        with client.session_transaction() as cookie:
            return cookie.get("sid")

    def test_additive_migration_preserves_existing_account_and_old_cookie_invalid(self):
        legacy = Path(self.temp.name) / "legacy.sqlite3"
        with closing(sqlite3.connect(legacy)) as conn, conn:
            conn.execute("CREATE TABLE users(name TEXT PRIMARY KEY,digest TEXT,prefs TEXT)")
            conn.execute("INSERT INTO users VALUES (?,?,?)",("legacy","old-digest",json.dumps(PREFS)))
        accounts.init_db(legacy)
        accounts.init_db(legacy)
        with closing(accounts.connect(legacy)) as conn:
            row=conn.execute("SELECT digest,prefs FROM users WHERE name='legacy'").fetchone()
            self.assertEqual(row["digest"],"old-digest")
            self.assertEqual(json.loads(row["prefs"]),PREFS)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM login_activity").fetchone()[0],0)
        client=self.register("reader")
        with client.session_transaction() as cookie:
            cookie.clear();cookie["user"]="reader"
        self.assertEqual(self.current(client),{"user":"","csrf":"","operator":False})
        self.assertEqual(client.post("/api/save",json={"settings":PREFS}).status_code,401)

    def test_session_hash_and_public_id_unrelated_login_rotation(self):
        client=self.register("reader")
        first=self.token(client); first_public=self.rows(client)[0]["id"]
        result=client.post("/api/login",json=self.data("reader"))
        self.assertEqual(result.status_code,200)
        second=self.token(client)
        self.assertNotEqual(first,second)
        rows=self.rows(client)
        self.assertEqual(len(rows),1)
        self.assertNotEqual(rows[0]["id"],first_public)
        self.assertTrue(rows[0]["current"])
        self.assertEqual(set(rows[0]),{"id","created_at","expires_at","current"})
        self.assertEqual(rows[0]["expires_at"]-rows[0]["created_at"],accounts.SESSION_TTL)
        self.assertNotIn(second,json.dumps(rows))
        with closing(accounts.connect(self.path)) as conn:
            stored=conn.execute("SELECT token_hash,public_id FROM sessions").fetchone()
            self.assertEqual(stored["token_hash"],hashlib.sha256(second.encode()).hexdigest())
            self.assertNotEqual(stored["public_id"],second)
            self.assertNotEqual(stored["public_id"],stored["token_hash"])
            self.assertIsNone(accounts.find_session(conn,first))
        self.assertEqual(len(client.get("/api/control/account/logins").json["logins"]),1)
        self.assertEqual(client.get("/api/session").headers["Cache-Control"],"no-store")

    def test_session_ownership_revoke_and_current_logout(self):
        alice=self.register("alice")
        other=self.login("alice")
        bob=self.register("bob")
        bob_id=self.rows(bob)[0]["id"]
        rows=self.rows(alice)
        self.assertEqual(len(rows),2)
        self.assertNotIn(bob_id,[item["id"] for item in rows])
        foreign=alice.post("/api/control/account/revoke",json={"id":bob_id},headers=self.headers(alice))
        self.assertEqual(foreign.status_code,404)
        self.assertEqual(self.current(bob)["user"],"bob")
        other_id=next(row["id"] for row in rows if not row["current"])
        self.assertEqual(alice.post("/api/control/account/revoke",json={"id":other_id},headers=self.headers(alice)).status_code,200)
        self.assertEqual(self.current(other)["user"],"")
        self.assertEqual(other.get("/api/control/account/sessions").status_code,401)
        current_id=self.rows(alice)[0]["id"]
        result=alice.post("/api/control/account/revoke",json={"id":current_id},headers=self.headers(alice))
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json["user"],"")
        self.assertEqual(alice.get("/api/control/account/logins").status_code,401)

    def test_csrf_origin_and_json_controls(self):
        client=self.register("reader")
        public=self.rows(client)[0]["id"]
        endpoint="/api/control/account/revoke"
        csrf=self.headers(client)
        self.assertEqual(client.post(endpoint,json={"id":public}).status_code,403)
        self.assertEqual(client.post(endpoint,json={"id":public},headers={"X-CSRF-Token":"x"*64}).status_code,403)
        self.assertEqual(client.post(endpoint,json={"id":public},headers={**csrf,"Origin":"https://evil.invalid"}).status_code,403)
        self.assertEqual(client.post(endpoint,json={"id":public},headers={**csrf,"Sec-Fetch-Site":"same-site"}).status_code,403)
        self.assertEqual(client.post(endpoint,data="{}",headers=csrf).status_code,415)
        self.assertEqual(client.post("/api/save",json={"settings":PREFS},headers={"Origin":"https://evil.invalid"}).status_code,403)
        self.assertEqual(client.post(endpoint,json={"id":public},headers={**csrf,"Origin":"http://localhost","Sec-Fetch-Site":"same-origin"}).status_code,200)

    def test_password_change_verifies_old_rotates_and_revokes_others(self):
        client=self.register("reader")
        other=self.login("reader")
        old_token=self.token(client)
        old_csrf=self.current(client)["csrf"]
        endpoint="/api/control/account/password"
        self.assertEqual(client.post(endpoint,json={"old_password":"wrong-fixture-pass","new_password":NEW_PASSWORD},headers=self.headers(client)).status_code,401)
        self.assertEqual(self.current(other)["user"],"reader")
        result=client.post(endpoint,json={"old_password":PASSWORD,"new_password":NEW_PASSWORD},headers=self.headers(client))
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json["user"],"reader")
        self.assertNotEqual(result.json["csrf"],old_csrf)
        self.assertNotEqual(self.token(client),old_token)
        self.assertEqual(len(self.rows(client)),1)
        self.assertEqual(self.current(other)["user"],"")
        with closing(accounts.connect(self.path)) as conn:
            self.assertIsNone(accounts.find_session(conn,old_token))
            self.assertEqual(len(accounts.logins_for(conn,"reader")),1)
        fresh=self.app.test_client()
        self.assertEqual(fresh.post("/api/login",json=self.data("reader")).status_code,401)
        self.assertEqual(fresh.post("/api/login",json=self.data("reader",NEW_PASSWORD)).json["settings"],PREFS)

    def test_password_change_rate_limit_and_expired_session(self):
        c=self.register("reader")
        endpoint="/api/control/account/password"
        for _ in range(server._AUTH_MAX):
            self.assertEqual(c.post(endpoint,json={"old_password":"wrong-fixture-pass","new_password":NEW_PASSWORD},headers=self.headers(c)).status_code,401)
        self.assertEqual(c.post(endpoint,json={"old_password":PASSWORD,"new_password":NEW_PASSWORD},headers=self.headers(c)).status_code,429)
        with closing(accounts.connect(self.path)) as conn, conn:
            conn.execute("UPDATE sessions SET expires_at=? WHERE user='reader'",(int(time.time())-1,))
        self.assertEqual(self.current(c)["user"],"")
        self.assertEqual(c.get("/api/control/account/sessions").status_code,401)

    def test_bounded_login_records_no_ip_and_sessions(self):
        self.register("reader")
        self.register("another")
        with closing(accounts.connect(self.path)) as conn, conn:
            now=int(time.time())
            for i in range(accounts.MAX_LOGINS+8):
                accounts.add_login(conn,"reader",now+i)
            accounts.add_login(conn,"another",now)
            logins=accounts.logins_for(conn,"reader")
            self.assertEqual(len(logins),accounts.MAX_LOGINS)
            self.assertEqual(set(logins[0]),{"created_at"})
            self.assertEqual(len(accounts.logins_for(conn,"another")),1)
            tokens=[accounts.create_session(conn,"reader",now+i) for i in range(accounts.MAX_SESSIONS+2)]
            self.assertEqual(len(accounts.sessions_for(conn,"reader","",now+accounts.MAX_SESSIONS+2)),accounts.MAX_SESSIONS)
            self.assertIsNone(accounts.find_session(conn,tokens[0],now+accounts.MAX_SESSIONS+2))
            self.assertIsNotNone(accounts.find_session(conn,tokens[-1],now+accounts.MAX_SESSIONS+2))

    def test_operator_reserved_and_load_fail_closed(self):
        with patch.object(server,"OPERATOR_RESERVED","operator"):
            c=self.app.test_client()
            self.assertEqual(c.post("/api/register",json=self.data("Operator")).status_code,409)
        regular=self.register("reader")
        self.assertIsNone(regular.get("/api/load").json["load"])
        operator=self.register("operator")
        with closing(accounts.connect(self.path)) as conn:
            self.assertIsNone(accounts.resolve_operator(conn,"missing"))
            selected=accounts.resolve_operator(conn,"operator")
        with patch.object(server,"OPERATOR_NAME",selected),patch.object(server.os,"getloadavg",return_value=(1.25,2,3),create=True):
            self.assertTrue(self.current(operator)["operator"])
            self.assertFalse(self.current(regular)["operator"])
            self.assertEqual(operator.get("/api/load").json["load"],1.25)
            self.assertIsNone(regular.get("/api/load").json["load"])
            self.assertIsNone(self.app.test_client().get("/api/load").json["load"])
            with self.app.test_request_context("/"):
                session["sid"]=self.token(operator)
                self.assertEqual(server.require_operator(),"operator")


if __name__ == "__main__":
    unittest.main()
