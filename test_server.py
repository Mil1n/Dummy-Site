import os
import tempfile
import unittest

storage = tempfile.TemporaryDirectory()
os.environ["MILIN_DATA"] = storage.name
from server import app


class SiteTests(unittest.TestCase):
    def setUp(self):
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
