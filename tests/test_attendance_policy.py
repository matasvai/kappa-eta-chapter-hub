"""Checks the six bylaw limits against independent expectations."""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from attendance_policy import attendance_warnings, current_term


NOW = "2026-12-10T19:00"
TERM = "Fall 2026"


def marked(category="chapter", mark="Absent", **updates):
    return dict(
        {
            "id": 7,
            "title": "Chapter meeting",
            "attendance_category": category,
            "academic_term": TERM,
            "starts": "2026-09-01T19:00",
            "cancelled_at": None,
            "mark": mark,
            "required_for_member": True,
        },
        **updates,
    )


class AttendancePolicyTests(unittest.TestCase):
    def test_numeric_limits_and_first_warning(self):
        for category, excused, unexcused in [
            ("chapter", 3, 2),
            ("formal", 1, 0),
            ("executive", 2, 1),
            ("committee", 2, 2),
            ("mandatory_service", 1, 0),
            ("elections", 0, 0),
        ]:
            for kind, mark, limit in [
                ("excused", "Excused", excused),
                ("unexcused", "Absent", unexcused),
            ]:
                for count in range(limit + 2):
                    with self.subTest(category=category, kind=kind, count=count):
                        warnings = attendance_warnings(
                            [marked(category, mark)] * count, TERM, NOW
                        )
                        if count == 0 or count + 1 < limit:
                            self.assertEqual(warnings, [])
                            continue
                        self.assertEqual(len(warnings), 1)
                        self.assertEqual(
                            (warnings[0]["kind"], warnings[0]["limit"]), (kind, limit)
                        )
                        self.assertEqual(warnings[0]["count"], count)
                        self.assertEqual(
                            warnings[0]["events"],
                            [{"id": 7, "title": "Chapter meeting"}] * count,
                        )
                        expected = (
                            "at"
                            if count == limit
                            else ("near" if count < limit else "over")
                        )
                        self.assertEqual(warnings[0]["level"], expected)

    def test_counts_are_separate_and_sorted(self):
        marks = [marked("chapter", "Excused")] * 2 + [
            marked("formal", "Excused"),
            marked("formal"),
        ]
        warnings = attendance_warnings(marks, TERM, NOW)
        self.assertEqual(
            [(w["category"], w["kind"], w["level"]) for w in warnings],
            [
                ("formal", "unexcused", "over"),
                ("formal", "excused", "at"),
                ("chapter", "excused", "near"),
            ],
        )

    def test_event_and_member_scope(self):
        excluded = [
            marked(academic_term="Fall 2025"),
            marked(academic_term=None),
            marked(cancelled_at=NOW),
            marked(starts="2026-12-10T19:01"),
            marked(None),
            marked("optional"),
            *(marked(mark=mark) for mark in [None, "Unmarked", "Late", "Present"]),
            *(
                marked(cat, required_for_member=False)
                for cat in ["committee", "executive", "elections"]
            ),
        ]
        self.assertEqual(attendance_warnings(excluded, TERM, NOW), [])
        self.assertEqual(
            len(attendance_warnings([marked("elections", starts=NOW)], TERM, NOW)), 1
        )

    def test_current_mark_replaces_prior_result(self):
        row = marked("formal")
        self.assertEqual(attendance_warnings([row], TERM, NOW)[0]["level"], "over")
        row["mark"] = "Excused"
        self.assertEqual(attendance_warnings([row], TERM, NOW)[0]["level"], "at")
        row["mark"] = "Present"
        self.assertEqual(attendance_warnings([row], TERM, NOW), [])

    def test_suggested_semester(self):
        for month, expected in [
            (1, "Spring"),
            (5, "Spring"),
            (6, "Summer"),
            (7, "Summer"),
            (8, "Fall"),
            (12, "Fall"),
        ]:
            self.assertEqual(current_term(date(2026, month, 1)), expected + " 2026")


if __name__ == "__main__":
    unittest.main()
