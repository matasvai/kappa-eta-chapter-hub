"""Ensure only explicitly published records cross the guest and alumni boundaries."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
store = TemporaryDirectory()
os.environ["HUB_DATA"] = store.name
from app import app, db


class CommunityTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.choose("alex")

    def choose(self, person):
        with self.client.session_transaction() as session:
            session.clear()
            session.update(person=person, csrf="test-token")

    def post(self, path, **fields):
        return self.client.post(path, data={"csrf": "test-token", **fields})

    def test_public_content_excludes_alumni_and_chapter_records(self):
        visitor = app.test_client()
        response = visitor.get("/public")
        self.assertIn("Kappa Eta Chapter Letter", response.text)
        self.assertIn("Campus pantry volunteer morning", response.text)
        self.assertNotIn("From the alumni desk", response.text)
        self.assertNotIn("Chapter meeting", response.text)
        self.assertNotIn("Alumni coffee and career Q&A", response.text)
        calendar = visitor.get("/public/calendar.ics")
        self.assertEqual(calendar.mimetype, "text/calendar")
        self.assertIn("SUMMARY:Campus pantry volunteer morning", calendar.text)
        self.assertNotIn("SUMMARY:Alumni coffee", calendar.text)
        restricted = visitor.get("/calendar")
        self.assertEqual(restricted.status_code, 302)
        self.assertEqual(restricted.location, "/login")

    def test_publish_requires_officer_and_explicit_clearance(self):
        issue = {
            "kind": "newsletter",
            "audience": "public",
            "title": "Verified community letter",
            "body": "Public issue & follow-up <script>.",
            "form_key": uuid4().hex,
        }
        self.assertEqual(
            self.post("/publications", **issue, confirmed="yes").status_code, 403
        )
        self.choose("maya")
        self.assertEqual(self.post("/publications", **issue).status_code, 400)
        self.assertNotIn(issue["title"], self.client.get("/public").text)
        for _ in range(2):
            self.assertEqual(
                self.post("/publications", **issue, confirmed="yes").status_code, 302
            )
        public = self.client.get("/public")
        self.assertEqual(public.text.count(issue["title"]), 1)
        self.assertIn("&lt;script&gt;", public.text)
        with app.app_context():
            item = (
                db()
                .execute(
                    "SELECT id FROM community_publications WHERE publication_key=?",
                    (issue["form_key"],),
                )
                .fetchone()["id"]
            )
        self.assertEqual(
            self.post(f"/publications/newsletter/{item}/remove").status_code, 302
        )
        self.assertNotIn(issue["title"], self.client.get("/public").text)

    def test_alumni_can_rsvp_and_offer_to_help_without_chapter_access(self):
        self.assertEqual(self.client.get("/alumni").status_code, 302)
        self.choose("avery")
        page = self.client.get("/alumni")
        self.assertIn("From the alumni desk", page.text)
        for path in ("/calendar", "/minutes", "/attendance", "/publications"):
            self.assertEqual(self.client.get(path).status_code, 403)
        with app.app_context():
            event = (
                db()
                .execute(
                    "SELECT id FROM community_publications WHERE publication_key='community-coffee'"
                )
                .fetchone()["id"]
            )
        self.assertEqual(
            self.post(
                "/alumni", action="rsvp", event=event, response="Going"
            ).status_code,
            302,
        )
        self.assertEqual(
            self.post(
                "/alumni", action="interests", interests=["mentoring", "career"]
            ).status_code,
            302,
        )
        self.assertIn('value="mentoring" checked', self.client.get("/alumni").text)
        self.choose("jordan")
        dashboard = self.client.get("/publications")
        self.assertIn("Mentor an active member", dashboard.text)
        self.assertIn("1 alumni going", dashboard.text)
        self.assertNotIn("Mentor an active member", self.client.get("/public").text)


if __name__ == "__main__":
    unittest.main()
