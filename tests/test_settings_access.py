"""Check demo sign-in boundaries and account-specific appearance."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
storage = tempfile.TemporaryDirectory()
os.environ["HUB_DATA"] = storage.name
from app import app


class SettingsAccessTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def post(self, path, **data):
        with self.client.session_transaction() as session:
            csrf = session["csrf"]
        return self.client.post(path, data={"csrf": csrf, **data})

    def test_public_entry_and_sign_in(self):
        self.assertEqual(self.client.get("/public").status_code, 200)
        self.assertEqual(self.client.get("/calendar").location, "/login")
        self.assertNotIn(
            "Attendance roster",
            self.client.get("/login").text.split("<nav")[1].split("</nav>")[0],
        )
        self.assertEqual(self.post("/login", person="avery").location, "/alumni")
        for path in (
            "/attendance-roster",
            "/minutes",
            "/directory",
            "/publication",
            "/qr-attendance",
        ):
            self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.get("/settings").status_code, 200)
        self.assertEqual(self.post("/sign-out").location, "/public")
        self.assertEqual(self.client.get("/alumni").location, "/login")
        self.client.get("/login")
        self.assertEqual(
            self.post("/login", person="maya").location, "/attendance-roster"
        )
        self.assertEqual(self.client.get("/attendance-roster").status_code, 200)
        self.assertNotIn('href="/handoffs"', self.client.get("/").text)
        self.assertIn('href="/handoffs"', self.client.get("/settings").text)

    def test_theme_save_custom_colors_leave_other_personas_on_default(self):
        self.client.get("/")
        response = self.post(
            "/settings",
            action="save",
            preset="daylight",
            primary="#ffffff",
            secondary="#425c84",
        )
        self.assertEqual(response.location, "/settings")
        html = self.client.get("/settings").text
        self.assertIn('style="color-scheme:light;', html)
        self.assertIn("--ts-on-accent:#000000", html)
        self.assertIn("--theme-secondary:#425c84", html)
        self.assertEqual(
            self.post(
                "/settings",
                action="save",
                preset="daylight",
                primary="invalid",
                secondary="#123456",
            ).status_code,
            400,
        )
        self.post("/switch", person="maya")
        self.assertNotIn('style="color-scheme:', self.client.get("/settings").text)
        self.post("/switch", person="alex")
        self.assertIn("--ts-accent:#ffffff", self.client.get("/settings").text)
        self.assertEqual(self.post("/settings", action="reset").location, "/settings")
        self.assertNotIn('style="color-scheme:', self.client.get("/settings").text)

    def test_qr_deep_link_preserves_destination_after_sign_in(self):
        scan = "/meeting/1/qr-check-in?code=ACAB1234ABCD"
        response = self.client.get(scan, follow_redirects=True)
        self.assertEqual(response.request.path, "/login")
        self.assertIn(scan, response.text)
        self.assertEqual(
            self.post("/login", person="avery", next=scan).status_code, 400
        )
        self.assertEqual(self.post("/login", person="alex", next=scan).location, scan)
        self.client.get("/login")
        self.assertEqual(
            self.post("/login", person="alex", next="//example.com/").location, "/"
        )
        self.client.get("/login")
        self.post("/sign-out")
        guide = self.client.get("/qr-attendance", follow_redirects=True)
        self.assertEqual(guide.request.path, "/login")
        self.assertEqual(
            self.post("/login", person="maya", next="/qr-attendance").location,
            "/qr-attendance",
        )


if __name__ == "__main__":
    unittest.main()
