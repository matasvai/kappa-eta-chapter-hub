"""Exercise the time, roster and majority boundaries for Article VI §8."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
store = tempfile.TemporaryDirectory()
os.environ["HUB_DATA"] = store.name
from app import app, db
from chapter_ballots import next_motion_notice, next_open_vote


class ElectronicMotionTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.as_person("jordan")
        # Notice starts the day before daylight saving time begins.
        self.start = datetime(2027, 3, 13, 18, tzinfo=timezone.utc)
        clock = patch("chapter_ballots.current_instant", return_value=self.start)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.key = uuid4().hex
        self.fields = dict(
            form_id=self.key,
            mode="formal",
            title="Approve the service budget",
            eligible=["jordan", "alex", "sam", "riley"],
            confirmed="yes",
        )

    def as_person(self, person):
        with self.client.session_transaction() as session:
            session.update(person=person, csrf="voting-test")

    def post(self, path, **fields):
        return self.client.post(path, data={"csrf": "voting-test", **fields})

    def publish(self):
        self.assertEqual(self.post("/votes", **self.fields).status_code, 302)
        with app.app_context():
            self.motion = (
                db()
                .execute("SELECT id FROM motions WHERE form_id=?", (self.key,))
                .fetchone()[0]
            )
        self.url = f"/votes/{self.motion}"

    def tally(self):
        with app.app_context():
            return (
                db()
                .execute(
                    "SELECT count(*) FROM motion_votes WHERE motion=?", (self.motion,)
                )
                .fetchone()[0]
            )

    def test_notice_roster_voting_window_and_majority(self):
        self.publish()
        # A replay with the same submission ID cannot change the electorate.
        self.post("/votes", **{**self.fields, "eligible": ["lee"]})
        page = self.client.get("/votes")
        self.assertIn(b"Notice period", page.data)
        self.assertIn(b"3 yes votes from 4 members", page.data)
        self.assertIn(b"Mar 14, 2027", page.data)
        self.assertIn(b"2:00:00 PM EDT", page.data)
        self.assertNotIn(f'action="{self.url}/cast"'.encode(), page.data)
        self.clock.return_value = (
            self.start + timedelta(hours=24) - timedelta(microseconds=1)
        )
        self.post(self.url + "/cast", option="1")
        self.assertEqual(self.tally(), 0)
        with app.app_context():
            self.assertEqual(next_motion_notice(db(), "jordan")["id"], self.motion)
            self.assertIsNone(next_motion_notice(db(), "lee"))
            actionable = next_open_vote(db(), "jordan")
            self.assertTrue(actionable is None or actionable["id"] != self.motion)
        self.clock.return_value = self.start + timedelta(hours=24)
        with app.app_context():
            self.assertIsNone(next_motion_notice(db(), "alex"))
            self.assertEqual(next_open_vote(db(), "alex")["id"], self.motion)
            actionable = next_open_vote(db(), "lee")
            self.assertTrue(actionable is None or actionable["id"] != self.motion)
        self.as_person("lee")
        self.assertEqual(self.post(self.url + "/cast", option=1).status_code, 403)
        self.assertNotIn(
            f'action="{self.url}/cast"'.encode(), self.client.get("/votes").data
        )
        self.as_person("alex")
        self.assertEqual(self.post(self.url + "/cast", option=4).status_code, 400)
        self.assertEqual(self.post(self.url + "/cast", option=2).status_code, 302)
        self.post(self.url + "/cast", option=1)
        self.assertEqual(self.tally(), 1)
        self.assertEqual(self.post(self.url + "/close").status_code, 403)
        self.clock.return_value = (
            self.start + timedelta(hours=48) - timedelta(microseconds=1)
        )
        self.as_person("jordan")
        self.post(self.url + "/close")
        self.post(self.url + "/cast", option=1)
        self.assertEqual(self.tally(), 2)
        self.clock.return_value = self.start + timedelta(hours=48)
        self.post(self.url + "/close")
        page = self.client.get("/votes")
        self.assertIn(b"Motion did not pass", page.data)
        self.assertIn(b"2 yes of 3 required", page.data)
        self.as_person("sam")
        self.post(self.url + "/cast", option=1)
        self.assertEqual(self.tally(), 2)

    def test_simple_majority_passes(self):
        self.publish()
        self.clock.return_value = self.start + timedelta(hours=36)
        for person in ("jordan", "alex", "riley"):
            self.as_person(person)
            self.post(self.url + "/cast", option=1)
        self.clock.return_value = self.start + timedelta(hours=50)
        self.as_person("jordan")
        self.post(self.url + "/close")
        self.assertIn(b"Motion passed", self.client.get("/votes").data)

    def test_roster_and_publication_controls(self):
        for roster, confirm in (([], "yes"), (["unknown"], "yes"), (["alex"], "")):
            response = self.post(
                "/votes", **{**self.fields, "eligible": roster, "confirmed": confirm}
            )
            self.assertEqual(response.status_code, 400)
        self.as_person("alex")
        self.assertEqual(self.post("/votes", **self.fields).status_code, 403)


if __name__ == "__main__":
    unittest.main()
