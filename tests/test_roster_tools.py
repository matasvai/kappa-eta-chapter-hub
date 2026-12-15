import csv
from datetime import datetime, timedelta
from io import StringIO
from zoneinfo import ZoneInfo

from scripts.build_tryout import workspace_schema
from tryout.guest import build_chapter


def rows(response):
    assert response.mimetype == "text/csv"
    assert "attachment" in response.headers["Content-Disposition"]
    return list(csv.reader(StringIO(response.text.lstrip("\ufeff"))))


def test_bulk_roll_only_changes_selected_unmarked_people(chapter):
    admin, secretary, member = [
        chapter.login(who) for who in ("admin", "secretary", "member")
    ]
    chapter.event(admin)
    path = "/attendance-roster/1/mark"
    people = [chapter.ids["member"], chapter.ids["other"]]
    values = {"person": people, "value": "Absent", "reason": "Final roll call"}
    for who in [admin, member]:
        assert who.post(path, **values).status_code == 403
        who.get("/attendance-roster?format=csv", 403)
    assert (
        secretary.post(
            path, **(values | {"person": [*people, chapter.ids["alumni"]]})
        ).status_code
        == 400
    )
    assert secretary.post(path, **(values | {"reason": ""})).status_code == 400
    assert 'id="batch-roll"' in secretary.get("/attendance-roster?event=1").text
    secretary.post("/meeting/1/qr", action="open")
    member.post(
        "/meeting/1/qr-check-in",
        code=chapter.one("select code from qr_windows")["code"],
    )
    assert secretary.post(path, **values).status_code == 302
    assert secretary.post(path, **values).status_code == 302
    assert chapter.one("select count(*) n from marks")["n"] == 2
    assert chapter.one("select count(*) n from changes")["n"] == 2
    assert (
        chapter.one("select value from marks where person=%s", (people[0],))["value"]
        == "Present"
    )
    audit = chapter.one("select * from changes where person=%s", (people[1],))
    assert (
        audit["actor"] == chapter.ids["secretary"] and audit["previous"] == "Unmarked"
    )
    assert audit["reason"] == "Final roll call" and audit["value"] == "Absent"
    secretary.post(
        "/meeting/1/roll",
        value="Absent",
        person=people[0],
        reason="Stale page",
        previous="Unmarked",
    )
    assert chapter.one("select count(*) n from changes")["n"] == 2
    assert "Final roll call" not in member.get("/attendance").text
    export = rows(secretary.get("/attendance-roster?event=1&mark=Absent&format=csv"))
    assert len(export) == 2 and export[1][3:5] == ["Other User", "Absent"]
    assert "Final roll call" not in str(export)


def test_scope_calendar_and_cancelled_guards(chapter):
    admin, secretary = chapter.login("admin"), chapter.login("secretary")
    chapter.event(admin, "committee", required_people=[chapter.ids["other"]])
    path = "/attendance-roster/1/mark"
    assert (
        secretary.post(
            path, person=chapter.ids["member"], value="Present", reason="Check"
        ).status_code
        == 400
    )
    assert (
        secretary.post(
            path, person=chapter.ids["other"], value="Present", reason="Check"
        ).status_code
        == 302
    )
    admin.post("/meeting/1/cancel", reason="Entered in error")
    assert (
        secretary.post(
            path, person=chapter.ids["other"], value="Absent", reason="Check"
        ).status_code
        == 400
    )
    assert 'id="batch-roll"' not in secretary.get("/attendance-roster?event=1").text
    tomorrow = datetime.now(ZoneInfo("America/New_York")) + timedelta(days=1)
    chapter.event(admin, starts=tomorrow.strftime("%Y-%m-%dT12:00"))
    assert (
        secretary.post(
            "/attendance-roster/2/mark",
            person=chapter.ids["other"],
            value="Absent",
            reason="Check",
        ).status_code
        == 400
    )
    assert chapter.one("select count(*) n from marks")["n"] == 1


def test_secretary_warnings_match_personal_limits_and_exports(chapter):
    admin, secretary, member = [
        chapter.login(who) for who in ("admin", "secretary", "member")
    ]
    person = chapter.ids["member"]
    chapter.event(admin, "formal", title="=Formal meeting")
    secretary.post("/meeting/1/roll", value="Absent", person=person, reason="Check")
    report = "/attendance-roster?focus=warnings&sort=warning"
    assert "Limit exceeded" in member.get("/attendance").text
    assert "Limit exceeded" in secretary.get(report).text
    assert "Other User" not in secretary.get(report).text
    assert (
        "Formal chapter meetings"
        in secretary.get("/attendance-roster?member=" + person).text
    )
    assert rows(secretary.get(report + "&format=csv"))[1][-1] == "Limit exceeded"
    assert (
        rows(secretary.get("/attendance-roster?format=csv&member=" + person))[1][1]
        == "'=Formal meeting"
    )
    secretary.post(
        "/meeting/1/roll", value="Present", person=person, reason="Correction"
    )
    assert "Limit exceeded" not in secretary.get(report).text
    assert len(rows(secretary.get(report + "&format=csv"))) == 1


def test_roster_trial_and_csv_safety():
    guest = build_chapter(
        "@Sample Name", "nonce", "https://example.test", workspace_schema()
    ).test_client()
    headers = {"X-Sample-Person": "secretary"}
    assert "Limit exceeded" in guest.get("/attendance-roster", headers=headers).text
    profile = guest.get("/attendance-roster?member=warning", headers=headers).text
    assert all(
        level in profile
        for level in ("At the limit", "One absence left", "Limit exceeded")
    )
    data = rows(guest.get("/attendance-roster?format=csv", headers=headers))
    assert "'@Sample Name" in str(data)
    assert (
        guest.post(
            "/attendance-roster/4/mark",
            headers=headers,
            data={
                "person": ["secretary", "treasurer"],
                "value": "Present",
                "reason": "In person",
            },
        ).status_code
        == 302
    )
    assert "In person" in guest.get("/attendance-roster?event=4", headers=headers).text
