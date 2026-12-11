"""Verify versioned attachments and attendance sorting against isolated data."""

from base64 import b64encode
from datetime import datetime, timedelta
from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
store = tempfile.TemporaryDirectory()
os.environ["HUB_DATA"] = store.name
from app import app, db, zone
from chapter_minutes import PDF_LIMIT


PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


class SecretaryToolsTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.person("maya")
        with app.app_context(), db() as con:
            self.start = datetime.now(zone) - timedelta(minutes=5)
            self.event = con.execute(
                """INSERT INTO events(title, place, starts, author, attendance_category)
                   VALUES ('Practice service committee','Chapter room',?,'jordan','committee')""",
                (self.start.strftime("%Y-%m-%dT%H:%M"),),
            ).lastrowid

    def person(self, person):
        with self.client.session_transaction() as session:
            session.update(person=person, csrf="test-token")

    def minutes(self, revision, body="", state="Draft", **data):
        response = self.client.post(
            f"/minutes/{self.event}",
            data=dict(
                revision=revision, body=body, state=state, csrf="test-token", **data
            ),
        )
        response.request.environ["wsgi.input"].close()
        return response

    def test_pdf_upload_publish_and_history(self):
        result = self.minutes(0, pdf=(BytesIO(PDF), "../../Draft winter minutes.pdf"))
        self.assertEqual(result.status_code, 302)
        first = f"/minutes/{self.event}/1.pdf"
        self.assertEqual(self.client.get(first).data, PDF)
        self.person("alex")
        self.assertEqual(self.client.get(first).status_code, 404)
        self.assertEqual(self.minutes(1, body="Unauthorized").status_code, 403)
        self.person("maya")
        self.assertEqual(self.minutes(1, state="Published").status_code, 302)
        self.person("alex")
        page = self.client.get(f"/minutes?event={self.event}").text
        self.assertIn("Draft_winter_minutes.pdf", page)
        self.assertNotIn(first, page)
        second = f"/minutes/{self.event}/2.pdf"
        download = self.client.get(second)
        self.assertEqual(download.data, PDF)
        self.assertEqual(download.headers["Content-Type"], "application/pdf")
        self.assertEqual(
            download.headers["Content-Disposition"],
            "attachment; filename=Draft_winter_minutes.pdf",
        )
        self.assertEqual(download.headers["Cache-Control"], "private, no-store")
        self.person("maya")
        self.assertEqual(
            self.minutes(
                2, body="Published summary", state="Published", remove_pdf="yes"
            ).status_code,
            302,
        )
        self.assertEqual(
            self.client.get(f"/minutes/{self.event}/3.pdf").status_code, 404
        )
        self.assertEqual(self.client.get(second).data, PDF)

    def test_encoded_form_validation_and_size(self):
        body = b"%PDF-1.7\n" + b"\x00" * (PDF_LIMIT - 15) + b"\n%%EOF"
        self.assertEqual(len(body), PDF_LIMIT)
        response = self.minutes(
            0, pdf_data=b64encode(body).decode(), pdf_name="Minutes.pdf"
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(f"/minutes/{self.event}/1.pdf").data, body)
        response = self.minutes(1, pdf=(BytesIO(body + b"\n"), "too-big.pdf"))
        self.assertEqual(response.status_code, 422)
        self.assertIn("1 MB or less", response.text)
        response = self.minutes(1, pdf=(BytesIO(b"not a PDF"), "wrong.pdf"))
        self.assertEqual(response.status_code, 422)
        self.assertIn("Choose a valid PDF", response.text)
        response = self.minutes(1, pdf_data="bad base64", pdf_name="minutes.pdf")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            self.client.get(f"/minutes/{self.event}/2.pdf").status_code, 404
        )

    def test_roster_sort_filter_scope_and_audit(self):
        # Distinct marks exercise both sort orders and absent vs. unmarked behavior.
        with app.app_context(), db() as con:
            con.executemany(
                "INSERT INTO event_required(event, person) VALUES (?,?)",
                [(self.event, "alex"), (self.event, "sam")],
            )
            con.executemany(
                "INSERT INTO marks(event,person,value) VALUES (?,?,?)",
                [(self.event, "alex", "Absent"), (self.event, "jamie", "Present")],
            )
            for person, mark, reason, at in [
                ("alex", "Present", "Member QR check-in", self.start),
                (
                    "alex",
                    "Absent",
                    "Secretary verified the roll",
                    self.start + timedelta(minutes=1),
                ),
                ("jamie", "Present", "Member QR check-in", self.start),
            ]:
                con.execute(
                    """INSERT INTO changes(event,person,actor,previous,value,reason,at)
                               VALUES (?,?,'maya','Unmarked',?,?,?)""",
                    (self.event, person, mark, reason, at.isoformat()),
                )
        roster = f"/attendance-roster?event={self.event}"
        response = self.client.get(roster + "&sort=recent").text.split("<tbody", 1)[1]
        self.assertLess(response.index("Alex Morgan"), response.index("Jamie Parker"))
        self.assertIn("Outside assigned roster", response)
        self.assertIn("Secretary verified the roll", response)
        chooser = self.client.get(roster + "&mark=Absent&q=Alex").text.split(
            "<tbody", 1
        )[1]
        self.assertNotIn("Jamie Parker", chooser)
        self.assertNotIn("Member QR check-in", chooser)
        self.assertIn("Absent", chooser)
        member = self.client.get("/attendance-roster?member=alex").text
        self.assertIn("Practice service committee", member)
        self.assertIn("Secretary verified the roll", member)
        self.person("alex")
        self.assertEqual(self.client.get(roster).status_code, 403)


if __name__ == "__main__":
    with store:
        unittest.main()
