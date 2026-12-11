"""Run directly using the project Python. All records live in a temporary directory."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
store = tempfile.TemporaryDirectory()
os.environ["HUB_DATA"] = store.name
from app import app, db


class ChapterTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.as_person("alex")

    def as_person(self, person):
        with self.client.session_transaction() as session:
            session.update(person=person, csrf="test-token")

    def post(self, path, **fields):
        return self.client.post(path, data={"csrf": "test-token", **fields})

    def test_dues_payment_and_reversal(self):
        def record(kind, description, **fields):
            return self.post(
                "/dues", person="alex", kind=kind, memo=description, **fields
            )

        key = str(uuid4())
        self.assertEqual(
            record("Charge", "Semester dues", amount="20", submission=key).status_code,
            403,
        )
        self.as_person("lee")
        for _ in range(2):
            self.assertEqual(
                record(
                    "Charge", "Semester dues", amount="20", submission=key
                ).status_code,
                302,
            )
        self.assertEqual(
            record(
                "Payment", "Receipt 07", amount="4.50", submission=str(uuid4())
            ).status_code,
            302,
        )
        self.assertIn(b"$15.50 due", self.client.get("/dues?member=alex").data)
        with app.app_context():
            payment = (
                db()
                .execute("SELECT id FROM dues_entries WHERE kind='Payment'")
                .fetchone()[0]
            )
        for _ in range(2):
            self.assertEqual(
                record(
                    "Correction",
                    "Receipt recorded twice",
                    reverses=str(payment),
                    submission=str(uuid4()),
                ).status_code,
                302,
            )
        self.as_person("alex")
        self.assertIn(b"$20.00 due", self.client.get("/dues").data)
        self.as_person("sam")
        self.assertNotIn(b"Receipt 07", self.client.get("/dues?member=alex").data)

    def test_cancel_and_reminder(self):
        self.as_person("jordan")
        detail = self.post(
            "/publish",
            title="Service, planning",
            place="Room B",
            starts="2027-02-01T19:00",
        ).location
        reminder = self.client.get(detail + "/calendar.ics")
        self.assertIn(b"DTSTART:20270202T000000Z", reminder.data)
        self.assertIn(b"TRIGGER:-PT30M", reminder.data)
        self.assertIn(b"Service\\, planning", reminder.data)
        self.as_person("sam")
        self.assertEqual(
            self.post(detail + "/cancel", reason="Room closed").status_code, 403
        )
        self.post(detail + "/rsvp", value="Going")
        self.as_person("jordan")
        self.post(detail + "/cancel", reason="Room closed")
        self.assertIn(b"Event cancelled", self.client.get(detail).data)
        self.assertIn(
            b"STATUS:CANCELLED", self.client.get(detail + "/calendar.ics").data
        )
        self.as_person("sam")
        self.post(detail + "/check-in")
        with app.app_context():
            event = int(detail.rsplit("/", 1)[1])
            self.assertFalse(
                db().execute("SELECT 1 FROM marks WHERE event=?", (event,)).fetchone()
            )
            self.assertTrue(
                db()
                .execute("SELECT 1 FROM responses WHERE event=?", (event,))
                .fetchone()
            )

    def test_all_member_pages(self):
        for path in (
            "/",
            "/calendar",
            "/attendance",
            "/board",
            "/votes",
            "/dues",
            "/service",
            "/excuses",
            "/minutes",
            "/directory",
            "/resources",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        for path in ("/officers", "/progress"):
            self.assertEqual(self.client.get(path).status_code, 403)


if __name__ == "__main__":
    unittest.main()
