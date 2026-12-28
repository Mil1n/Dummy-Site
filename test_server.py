import os
import tempfile
import unittest

storage = tempfile.TemporaryDirectory()
os.environ["MILIN_DATA"] = storage.name
from server import app, _AUTH_BUCKETS, _AUTH_MAX, auth_throttled


class SiteTests(unittest.TestCase):
    def setUp(self):
        _AUTH_BUCKETS.clear()
        self.client = app.test_client()
        self.prefs = dict(lang="ru", light=False, node=1)
        self.data = dict(username="reader", password="testing-only-123", settings=self.prefs)

    def test_public_files(self):
        for path in ("/", "/style.css", "/script.js", "/assets/earth.svg", "/assets/logo.svg"):
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.data)
        self.assertEqual(self.client.get("/server.py").status_code, 404)
        self.assertIn("load", self.client.get("/api/load").json)

    def test_accounts(self):
        post = self.client.post
        self.assertEqual(post("/api/save", json=self.data).status_code, 401)
        self.assertEqual(post("/api/register", json=self.data).status_code, 200)
        self.assertEqual(post("/api/register", json=self.data).status_code, 409)
        self.assertEqual(post("/api/save", json={"settings": {}}).status_code, 400)
        self.prefs.update(node=4, lang="en")
        self.assertEqual(post("/api/save", json=self.data).status_code, 200)
        self.assertEqual(post("/api/logout", json={}).json["user"], "")
        wrong = dict(self.data, password="wrong-password")
        self.assertEqual(post("/api/login", json=wrong).status_code, 401)
        self.assertEqual(post("/api/login", json=self.data).json["settings"], self.prefs)

    def test_auth_rate_limit(self):
        for _ in range(_AUTH_MAX):
            self.assertEqual(self.client.post("/api/login", json=dict(self.data, password="testing-wrong-123")).status_code, 401)
        blocked = self.client.post("/api/login", json=self.data)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.headers["Retry-After"], "60")
        self.assertEqual(self.client.get("/api/session").status_code, 200)

    def test_rate_limit_expires(self):
        t = [100]
        for _ in range(_AUTH_MAX):
            self.assertFalse(auth_throttled("fixture", "login", lambda: t[0]))
        self.assertTrue(auth_throttled("fixture", "login", lambda: t[0]))
        t[0] += 60
        self.assertFalse(auth_throttled("fixture", "login", lambda: t[0]))

    def test_control_public_allowlist_and_trusted_host(self):
        for path in ("/control.html", "/control-shell.mjs", "/control-shell.css"):
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, 200)
        for path in ("/control_accounts.py", "/control_monitor.py", "/accounts.sqlite3", "/.git/config"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/api/session", headers={"Host": "untrusted.example"}).status_code, 400)
        self.assertEqual(self.client.get("/api/control/metrics").status_code, 403)

    def test_api_lab(self):
        self.assertEqual(self.client.get("/api/lab/status").json["status"], "ok")
        self.assertEqual(self.client.post("/api/lab/echo", json={"message": "Привет"}).json["length"], 6)
        self.assertEqual(self.client.post("/api/lab/echo", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/lab/echo", json={"message": "x"*301}).status_code, 400)
