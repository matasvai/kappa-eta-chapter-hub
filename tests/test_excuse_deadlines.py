"""Excusal cutoffs and timestamped member-to-Secretary workflow."""

from datetime import datetime, timedelta, timezone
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
from chapter_requests import EASTERN, excuse_window, receipt_timing


class ExcuseDeadlineTest(unittest.TestCase):
    def test_standard_is_exactly_24_hours_across_dst_changes(self):
        for starts, due in [
            ("2026-03-08T15:00", "2026-03-07T14:00-05:00"),
            ("2026-11-01T15:00", "2026-10-31T16:00-04:00"),
        ]:
            with self.subTest(starts=starts):
                event = {"starts": starts, "excuse_event_type": "standard"}
                deadline = datetime.fromisoformat(due)
                self.assertEqual(excuse_window(event)["deadline"], deadline)
                self.assertFalse(excuse_window(event, deadline)["late"])
                self.assertTrue(excuse_window(event, deadline + timedelta(microseconds=1))["late"])

    def test_weekly_cutoff_is_same_weekday_and_chapter_time(self):
        for kind in ("retreat", "signature_philanthropy"):
            event = {"starts": "2026-03-11T19:00", "excuse_event_type": kind}
            due = datetime(2026, 3, 4, 19, tzinfo=EASTERN)
            self.assertEqual(excuse_window(event)["deadline"], due)
            self.assertFalse(excuse_window(event, due)["late"])
            self.assertTrue(excuse_window(event, due + timedelta(microseconds=1))["late"])

    def test_repeated_clock_hour_compares_instants(self):
        # Monday at 1:30 EST minus 24 hours lands in Sunday's second 1:30.
        event = {"starts": "2026-11-02T01:30", "excuse_event_type": "standard"}
        before = datetime(2026, 11, 1, 1, 45, tzinfo=EASTERN, fold=0)
        after = before.replace(fold=1)
        due = excuse_window(event, before)["deadline"]
        self.assertEqual(due.astimezone(timezone.utc).hour, 6)
        self.assertFalse(excuse_window(event, before)["late"])
        self.assertTrue(excuse_window(event, after)["late"])
        self.assertEqual(receipt_timing({
            "submitted_at": before.isoformat(), "excuse_due_at": due.isoformat()
        }), "Submitted on time")
        self.assertEqual(receipt_timing({"excuse_due_at": None}), "Deadline unavailable for this earlier request")

    def test_late_submission_remains_reviewable_and_preserves_original_deadline(self):
        client = app.test_client()

        def switch(person):
            with client.session_transaction() as session:
                session.update(person=person, csrf="test")

        def post(path, **fields):
            return client.post(path, data={"csrf": "test", **fields})

        switch("jordan")
        path = post("/publish", title="Winter retreat", place="Lodge", starts="2020-12-16T16:00",
                    excuse_event_type="retreat").location
        event = int(path.rsplit("/", 1)[1])
        # Older clients changing the attendance roster omit the notice period.
        post(path + "/classification", attendance_category="optional")
        switch("alex")
        self.assertIn(b"Dec 9, 2020 at 4:00 PM EST (one week before)", client.get(f"/excuses?event={event}").data)
        key = uuid4().hex
        self.assertEqual(post("/excuses", event=event, details="Conflicting event", submission_key=key).status_code, 302)
        self.assertIn(b"Submitted late", client.get("/excuses").data)

        switch("jordan")
        post(path + "/classification", attendance_category="optional", excuse_event_type="standard")
        switch("maya")
        queue = client.get("/excuses").data
        self.assertIn(b"Submitted late", queue)
        self.assertIn(b"Due Dec 9, 2020", queue)
        with app.app_context():
            row = db().execute("SELECT id, status FROM chapter_requests WHERE submission_key=?", (key,)).fetchone()
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(post(f"/excuses/{row['id']}/review", decision="Approved").status_code, 302)
        with app.app_context():
            mark = db().execute("SELECT value FROM marks WHERE event=? AND person='alex'", (event,)).fetchone()
        self.assertEqual(mark["value"], "Excused")


if __name__ == "__main__":
    unittest.main()
