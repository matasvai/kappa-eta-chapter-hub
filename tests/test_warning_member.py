"""Check Jamie's share link, sample roll and editable attendance history."""

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
store = tempfile.TemporaryDirectory()
os.environ["HUB_DATA"] = store.name
from app import app, db, zone
from attendance_policy import current_term
from seed_demo import seed_warning_member


class WarningMemberTest(unittest.TestCase):
    def test_walkthrough_reuses_correctable_private_marks(self):
        client = app.test_client()
        landing = client.get("/attendance-example")
        self.assertIn("Open Jamie’s attendance", landing.text)
        with client.session_transaction() as session:
            token = session["csrf"]

        def switch(person):
            return client.post(
                "/switch",
                data={"csrf": token, "person": person, "page": "attendance"},
                follow_redirects=True,
            )

        member = switch("jamie")
        self.assertEqual(member.request.path, "/attendance")
        for label in ("One absence left", "At the limit", "Limit exceeded"):
            self.assertIn(label, member.text)
        self.assertEqual(member.text.count("Show counted events"), 3)
        self.assertIn("Required pantry service day", member.text)
        self.assertIn("account=jamie", member.text)
        self.assertNotIn("Show counted events", switch("alex").text)
        switch("maya")
        with app.app_context():
            event = (
                db()
                .execute(
                    """SELECT e.id FROM events e JOIN marks m ON m.event=e.id
                WHERE e.attendance_category='mandatory_service' AND m.person='jamie' AND e.academic_term=?""",
                    (current_term(datetime.now(zone)),),
                )
                .fetchone()[0]
            )
        corrected = client.post(
            f"/meeting/{event}/roll",
            data={
                "csrf": token,
                "person": "jamie",
                "value": "Present",
                "reason": "Verified sign-in sheet",
            },
        )
        self.assertEqual(corrected.status_code, 302)
        member = switch("jamie")
        self.assertEqual(member.text.count("Show counted events"), 2)
        self.assertNotIn("Limit exceeded", member.text)
        self.assertIn("Verified sign-in sheet", member.text)

    def test_first_minute_of_new_semester(self):
        with app.app_context(), db() as con:
            when = datetime(2090, 1, 1, tzinfo=zone)
            seed_warning_member(con, when)
            seed_warning_member(con, when)
            rows = con.execute("""SELECT starts FROM events JOIN marks ON events.id=marks.event
                WHERE person='jamie' AND academic_term='Spring 2090'""").fetchall()
            self.assertEqual(len(rows), 3)
            self.assertTrue(all(row[0] == "2090-01-01T00:00" for row in rows))


if __name__ == "__main__":
    unittest.main()
