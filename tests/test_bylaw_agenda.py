"""Committee and calendar bylaw checks using the actual routes and templates."""

import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g, session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bylaw_agenda import (
    due_time,
    local_time,
    register_bylaw_agenda,
    seed_committee_report_example,
)


class Clock(datetime):
    instant = datetime(2026, 11, 3, 17, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz)


class AgendaTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        self.con.executescript("""
            CREATE TABLE events(id INTEGER PRIMARY KEY, title, place, author, starts, academic_term, attendance_category, cancelled_at);
            CREATE TABLE event_required(event, person, PRIMARY KEY(event, person));
            CREATE TABLE demo_seed_versions(version TEXT PRIMARY KEY, applied_at TEXT);
        """)
        app = Flask(__name__, template_folder=str(ROOT / "templates"))
        app.secret_key = "test"
        app.testing = True
        people = {
            "alex": ("Alex Morgan", "Member"),
            "sam": ("Sam Rivera", "Member"),
            "jordan": ("Jordan Ellis", "President"),
            "maya": ("Maya Chen", "Secretary"),
            "riley": ("Riley Brooks", "Social Service Officer"),
        }

        @app.before_request
        def identity():
            g.person = session.get("person", "alex")

        @app.template_filter("date")
        def date_filter(value, fmt):
            return datetime.fromisoformat(value).strftime(fmt)

        register_bylaw_agenda(app, lambda: self.con, people)
        self.client = app.test_client()
        self.event = self.add_meeting(
            "committee", "Supplies committee", "2026-10-31T13:00"
        )
        patcher = patch("bylaw_agenda.datetime", Clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        Clock.instant = datetime(2026, 11, 3, 17, tzinfo=timezone.utc)

    def add_meeting(self, category, title, starts):
        with self.con:
            return self.con.execute(
                "INSERT INTO events(attendance_category,title,starts) VALUES(?,?,?)",
                (category, title, starts),
            ).lastrowid

    def person(self, member):
        with self.client.session_transaction() as identity:
            identity["person"] = member

    def post(self, action, **data):
        return self.client.post(f"/committee-reports/{self.event}/{action}", data=data)

    def test_head_deadline_and_secretary_receipt(self):
        self.person("riley")
        self.assertEqual(self.post("assign", head="sam").status_code, 403)
        self.assertEqual(self.post("ended", ended="2026-10-31T15:00").status_code, 403)
        self.person("jordan")
        self.assertEqual(self.post("assign", head="sam").status_code, 302)
        self.person("sam")
        self.assertIn(
            b"Awaiting actual meeting end time",
            self.client.get("/meeting-obligations").data,
        )
        self.assertEqual(self.post("send", attendance="Present Sam").status_code, 409)
        for invalid in ("2026-10-31T12:00", "2026-11-10T13:00", "not a date"):
            self.post("ended", ended=invalid)
            self.assertIsNone(
                self.con.execute("SELECT ended FROM committee_reports").fetchone()[0]
            )
        self.post("ended", ended="2026-10-31T15:00")
        # The end of daylight saving time places this 48-hour deadline one clock hour earlier.
        deadline = datetime(2026, 11, 2, 19, tzinfo=timezone.utc)
        self.assertEqual(
            due_time(
                self.con.execute("SELECT ended FROM committee_reports").fetchone()[0]
            ),
            deadline,
        )
        Clock.instant = deadline
        detail = self.client.get("/meeting-obligations").get_data(as_text=True)
        self.assertIn("2:00 PM EST", detail)
        self.assertNotIn("Report overdue", detail)
        Clock.instant += timedelta(seconds=1)
        self.assertIn(b"Report overdue", self.client.get("/meeting-obligations").data)
        self.assertEqual(
            self.post("send", attendance="Present Sam. Excused Alex.").status_code, 302
        )
        original = self.con.execute("SELECT sent FROM committee_reports").fetchone()[0]
        self.post("send", attendance="Duplicate")
        self.assertEqual(self.post("acknowledge").status_code, 403)
        self.person("alex")
        self.assertEqual(self.client.get("/meeting-obligations").status_code, 403)
        self.person("jordan")
        self.assertNotIn(b"Present Sam.", self.client.get("/meeting-obligations").data)
        self.assertEqual(self.post("assign", head="alex").status_code, 409)
        self.person("maya")
        detail = self.client.get("/meeting-obligations").data
        self.assertIn(b"After deadline", detail)
        self.assertIn(b"Present Sam. Excused Alex.", detail)
        self.assertIn(b"Acknowledge receipt", detail)
        self.assertEqual(self.post("acknowledge").status_code, 302)
        acknowledged = self.con.execute(
            "SELECT acknowledged FROM committee_reports"
        ).fetchone()[0]
        Clock.instant += timedelta(minutes=1)
        self.post("acknowledge")
        self.assertEqual(
            tuple(
                self.con.execute(
                    "SELECT sent,acknowledged FROM committee_reports"
                ).fetchone()
            ),
            (original, acknowledged),
        )
        self.assertIn(
            b"Receipt acknowledged", self.client.get("/meeting-obligations").data
        )

    def test_calendar_only_counts_noncancelled_formal_meetings_in_selected_month(self):
        self.person("jordan")
        self.add_meeting("chapter", "Ordinary business", "2026-10-11T12:00")
        formal = self.add_meeting(
            "formal", "October formal chapter", "2026-10-12T12:00"
        )
        self.assertIn(
            b"Formal meeting scheduled",
            self.client.get("/meeting-obligations?month=2026-10").data,
        )
        self.assertIn(
            b"No formal meeting on the calendar",
            self.client.get("/meeting-obligations?month=2026-11").data,
        )
        with self.con:
            self.con.execute(
                "UPDATE events SET cancelled_at='cancelled' WHERE id=?", (formal,)
            )
            self.con.execute(
                "UPDATE events SET attendance_category='chapter' WHERE id=?",
                (self.event,),
            )
        self.assertIn(
            b"No formal meeting on the calendar",
            self.client.get("/meeting-obligations?month=2026-10").data,
        )
        self.assertEqual(self.post("assign", head="alex").status_code, 404)

    def test_seeded_warning_survives_repeated_seed_and_is_limited_to_named_head(self):
        with self.con:
            self.assertTrue(seed_committee_report_example(self.con, Clock.instant))
            self.assertFalse(seed_committee_report_example(self.con, Clock.instant))
        self.assertEqual(
            self.con.execute("SELECT COUNT(*) FROM committee_reports").fetchone()[0], 1
        )
        required = {r[0] for r in self.con.execute("SELECT person FROM event_required")}
        self.assertEqual(required, {"riley", "sam", "alex"})
        self.person("riley")
        detail = self.client.get("/meeting-obligations").data
        self.assertIn(b"Pantry planning committee", detail)
        self.assertNotIn(b"Supplies committee", detail)
        self.assertIn(b"Report overdue", detail)
        self.person("sam")
        self.assertEqual(self.client.get("/meeting-obligations").status_code, 403)
        self.assertIsNone(local_time("2026-11-01T01:30"))
        self.assertIsNone(local_time("2026-03-08T02:30"))


if __name__ == "__main__":
    unittest.main()
