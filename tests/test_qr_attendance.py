"""Exercise Secretary and member QR routes with two independent sessions."""

import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
store = tempfile.TemporaryDirectory()
os.environ["HUB_DATA"] = store.name
from app import app, db
from chapter_qr import QR_RECORD, WINDOW


class QRAttendanceTests(unittest.TestCase):
    def setUp(self):
        self.secretary = self.client("maya")
        self.member = self.client("alex")
        self.other = self.client("sam")
        clock = patch("chapter_qr.now_utc", autospec=True)
        self.now = clock.start()
        self.addCleanup(clock.stop)
        self.now.return_value = datetime(2026, 12, 11, 22, tzinfo=UTC)
        with app.app_context(), db() as con:
            self.event = con.execute("""INSERT INTO events(title,place,starts,author,attendance_category,academic_term)
                    VALUES('Test roll call','Chapter room','2026-12-11T17:00','jordan','chapter','Fall 2026')""").lastrowid
        self.desk = f"/meeting/{self.event}/qr"
        self.check_in = f"/meeting/{self.event}/qr-check-in"

    def client(self, person):
        client = app.test_client()
        with client.session_transaction() as session:
            session.update(csrf="test", person=person)
        return client

    def post(self, client, path, **fields):
        return client.post(path, data={"csrf": "test", **fields}, follow_redirects=True)

    def open_window(self):
        page = self.post(self.secretary, self.desk, action="open")
        self.assertEqual(page.status_code, 200)
        self.assertIn("data:image/svg+xml;base64,", page.text)
        with app.app_context():
            return (
                db()
                .execute("SELECT code FROM qr_windows WHERE event=?", (self.event,))
                .fetchone()[0]
            )

    def mark(self, person):
        with app.app_context():
            return (
                db()
                .execute(
                    "SELECT value FROM marks WHERE event=? AND person=?",
                    (self.event, person),
                )
                .fetchone()
            )

    def test_shared_roll_with_audit_and_correction(self):
        self.assertEqual(self.member.get(self.desk).status_code, 403)
        self.assertEqual(
            self.post(self.member, self.desk, action="open").status_code, 403
        )
        code = self.open_window()
        scan = self.member.get(self.check_in + "?code=" + code)
        self.assertIn("Alex Morgan", scan.text)
        self.assertIn(code, scan.text)
        self.assertIsNone(self.mark("alex"))
        self.post(self.member, self.check_in, code=code)
        self.post(self.member, self.check_in, code=code)
        self.assertEqual(self.mark("alex")[0], "Present")
        other_view = self.other.get(self.check_in)
        self.assertNotIn("Checking in as <strong>Alex Morgan", other_view.text)
        self.assertIn("1 checked in", self.secretary.get(self.desk).text)
        with app.app_context():
            records = (
                db()
                .execute(
                    "SELECT actor,reason FROM changes WHERE event=?", (self.event,)
                )
                .fetchall()
            )
            self.assertEqual([tuple(row) for row in records], [("alex", QR_RECORD)])
        self.post(
            self.secretary,
            f"/meeting/{self.event}/roll",
            person="alex",
            value="Late",
            reason="Arrived after roll",
        )
        self.post(self.member, self.check_in, code=code)
        self.assertEqual(self.mark("alex")[0], "Late")
        receipt = self.secretary.get(self.desk).text
        self.assertIn("1 checked in", receipt)
        self.assertIn(">Late</span>", receipt)

    def test_invalidated_code_never_uses_legacy_check_in(self):
        old = self.open_window()
        code = self.open_window()
        self.assertNotEqual(old, code)
        self.post(self.member, self.check_in, code=old)
        self.assertIsNone(self.mark("alex"))
        self.now.return_value += WINDOW
        self.post(self.member, self.check_in, code=code)
        self.post(self.member, f"/meeting/{self.event}/check-in")
        self.assertIsNone(self.mark("alex"))
        code = self.open_window()
        self.post(self.secretary, self.desk, action="close")
        self.post(self.member, self.check_in, code=code)
        self.assertIsNone(self.mark("alex"))
        code = self.open_window()
        with app.app_context(), db() as con:
            con.execute(
                "UPDATE events SET cancelled_at=? WHERE id=?",
                (self.now.return_value.isoformat(), self.event),
            )
        self.post(self.member, self.check_in, code=code)
        self.assertIsNone(self.mark("alex"))

    def test_restricted_roster_and_paste_code(self):
        with app.app_context(), db() as con:
            con.execute(
                "UPDATE events SET attendance_category='committee' WHERE id=?",
                (self.event,),
            )
            con.execute("INSERT INTO event_required VALUES(?,'alex')", (self.event,))
        code = self.open_window()
        self.post(self.other, self.check_in, code=code)
        self.assertIsNone(self.mark("sam"))
        code = f"{code[:4]}-{code[4:8]}-{code[8:]}".lower()
        self.post(self.member, self.check_in, code=code)
        self.assertEqual(self.mark("alex")[0], "Present")

    def test_practice_role_switch_and_arrival(self):
        client = self.member
        page = self.post(client, "/qr-attendance/try")
        desk = page.request.path
        event = desk.split("/")[2]
        self.assertIn("QR practice meeting", page.text)
        self.post(client, desk, action="open")
        page = self.post(client, f"/meeting/{event}/qr-practice/member")
        self.assertRegex(page.request.query_string.decode(), r"^code=[0-9A-F]{12}$")
        self.post(client, page.request.path, code=page.request.args["code"])
        page = self.post(client, f"/meeting/{event}/qr-practice/secretary")
        self.assertIn("1 checked in", page.text)
        self.assertIn("Alex Morgan", page.text)


if __name__ == "__main__":
    unittest.main()
