"""Role separation and complete event lifecycles, under the runtime database role."""

import re
from datetime import UTC, datetime, timedelta
from html import unescape
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from scripts.build_tryout import workspace_schema
from tryout.guest import build_chapter

EASTERN = ZoneInfo("America/New_York")


def future(days=2):
    return (datetime.now(EASTERN) + timedelta(days=days)).strftime("%Y-%m-%dT18:30")


def event_values(**override):
    return {
        "title": "Community cleanup",
        "place": "North entrance",
        "starts": future(),
        "details": "Bring closed-toe shoes.",
        "duration": 85,
        "attendance_category": "chapter",
        **override,
    }


def test_repeat_publish_is_atomic_idempotent_and_wall_time_based(chapter):
    admin = chapter.login("admin")
    values = event_values(
        starts="2031-03-02T19:00", frequency="weekly", count=3, publish_key="c" * 32
    )
    assert chapter.login("secretary").post("/publish", **values).status_code == 403
    assert admin.post("/publish", **values).location == "/meeting/1"
    assert admin.post("/publish", **values).location == "/meeting/1"
    events = chapter.db.execute("select * from events order by id").fetchall()
    assert [r["starts"] for r in events] == [
        "2031-03-02T19:00",
        "2031-03-09T19:00",
        "2031-03-16T19:00",
    ]
    assert all(r["duration_minutes"] == 85 for r in events)
    assert "DTSTART:20310303T000000Z" in admin.get("/meeting/1/calendar.ics").text
    assert "DTSTART:20310309T230000Z" in admin.get("/meeting/2/calendar.ics").text
    assert "DTEND:20310310T002500Z" in admin.get("/meeting/2/calendar.ics").text
    assert admin.post("/publish", **(values | {"count": "200"})).status_code == 400
    for change in [
        {"starts": "2031-03-02T02:30"},
        {"starts": "2031-11-02T01:30"},
        {"duration": "no"},
        {"duration": 4},
        {"duration": 1441},
        {"frequency": "monthly"},
        {"count": 0},
        {"attendance_category": "committee"},
    ]:
        assert (
            admin.post(
                "/publish", **(values | {"publish_key": "d" * 32} | change)
            ).status_code
            == 400
        )
    assert chapter.one("select count(*) n from events")["n"] == 3
    assert (
        admin.post(
            "/publish",
            **event_values(starts="2031-12-31T16:00", frequency="fortnightly", count=2),
        ).status_code
        == 302
    )
    assert (
        chapter.one("select academic_term from events where id=5")["academic_term"]
        == "Spring 2032"
    )


def test_move_event_preserves_record_and_prevents_stale_forms(chapter):
    admin, member, secretary = [
        chapter.login(who) for who in ("admin", "member", "secretary")
    ]
    first = future()
    chapter.event(admin, **event_values(starts=first))
    member.post("/meeting/1/rsvp", value="Going")
    values = event_values(starts=future(4), revision=0, reason="Room unavailable")
    assert member.post("/meeting/1/edit", **values).status_code == 403
    assert admin.post("/meeting/1/edit", **values).status_code == 302
    assert admin.post("/meeting/1/edit", **values).status_code == 400
    assert (
        admin.post("/meeting/1/cancel", revision=0, reason="Late edit").status_code
        == 400
    )
    assert "Room unavailable" in member.get("/meeting/1").text
    assert "Confirm new time" in member.get("/").text
    assert "Event updated" in member.get("/updates").text
    assert "Reconfirm" in secretary.get("/meeting/1").text
    assert "SEQUENCE:1" in member.get("/meeting/1/calendar.ics").text
    old = chapter.one("select * from event_history")
    assert old["actor"] == chapter.ids["admin"] and old["starts"] == first
    member.post("/meeting/1/rsvp", value="Can't go", for_start=first)
    assert chapter.one("select value from responses")["value"] == "Going"
    member.post("/meeting/1/rsvp", value="Can't go", for_start=future(4))
    assert "Confirm new time" not in member.get("/meeting/1").text
    secretary.post("/meeting/1/qr", action="open")
    assert "Enter check-in code" in member.get("/").text
    assert (
        admin.post(
            "/meeting/1/edit", **(values | {"revision": 1, "place": "New room"})
        ).status_code
        == 400
    )
    secretary.post("/meeting/1/qr", action="close")
    secretary.post(
        "/meeting/1/roll",
        value="Present",
        person=chapter.ids["member"],
        reason="Roll call",
    )
    assert (
        admin.post(
            "/meeting/1/edit", **(values | {"revision": 1, "place": "New room"})
        ).status_code
        == 400
    )
    assert chapter.one("select count(*) n from event_history")["n"] == 1


def test_past_and_scoped_meetings_do_not_solicit_responses(chapter):
    admin, member = chapter.login("admin"), chapter.login("member")
    chapter.event(admin, title="Expired meeting")
    chapter.event(
        admin,
        "committee",
        title="Staff assignments",
        starts=future(1),
        required_people=[chapter.ids["secretary"]],
    )
    chapter.event(admin, starts=future(46), title="Later meeting")
    assert "Expired meeting" not in member.get("/calendar").text
    history = member.get("/calendar?view=past").text
    assert "Expired meeting" in history and "RSVP needed" not in history
    assert "Later meeting" not in member.get("/calendar?month=" + future(1)[:7]).text
    assert "Later meeting" in member.get("/calendar?day=" + future(46)[:10]).text
    assert "This event has ended" in member.get("/meeting/1").text
    assert "Not required" in member.get("/meeting/2").text
    assert "Staff assignments" not in member.get("/updates").text
    assert member.post("/meeting/2/rsvp", value="Going").status_code == 403
    member.post("/meeting/1/rsvp", value="Going")
    assert not chapter.one("select 1 from responses")
    assert "Staff assignments" not in member.get("/calendar.ics").text


def private_link(browser):
    response = browser.post("/settings/calendar", action="create", consent="yes")
    assert response.status_code == 200
    parsed = urlsplit(
        unescape(re.search(r'id="feed-url"[^>]+value="([^"]+)"', response.text)[1])
    )
    return parsed.path + "?" + parsed.query


def test_calendar_link_is_minimal_read_only_and_revocable(chapter):
    admin, member, other, guest, alumni = (
        chapter.login("admin"),
        chapter.login("member"),
        chapter.login("other"),
        chapter.guest(),
        chapter.login("alumni"),
    )
    chapter.event(admin, **event_values())
    chapter.event(
        admin,
        "committee",
        title="Officers only",
        starts=future(),
        required_people=[chapter.ids["secretary"]],
    )
    assert member.post("/settings/calendar", action="create").status_code == 400
    guest.get("/settings/calendar", 302)
    alumni.get("/settings/calendar", 403)
    path = private_link(member)
    assert (
        member.post("/settings/calendar", action="create", consent="yes").status_code
        == 302
    )
    assert "feed-url" not in member.get("/settings/calendar").text
    assert "feed-url" not in other.get("/settings/calendar").text
    response = guest.get(path)
    assert (
        "Set-Cookie" not in response.headers
        and "no-store" in response.headers["Cache-Control"]
    )
    assert response.mimetype == "text/calendar" and "Community cleanup" in response.text
    assert "TRIGGER:-PT30M" in response.text
    assert "DTEND:" in response.text
    for private in [
        "Officers only",
        "Bring closed-toe",
        "Member User",
        "@example.test",
        "RSVP",
        chapter.ids["member"],
    ]:
        assert private not in response.text
    guest.get(path + "1", 404)
    guest.get("/calendar/subscribe.ics", 404)
    member.post("/settings/reminders", minutes="15")
    assert "TRIGGER:-PT15M" in guest.get(path).text
    admin.post(
        "/meeting/1/edit", **event_values(place="South end", revision=0, reason="Moved")
    )
    updated = guest.get(path).text
    assert "South end" in updated and "SEQUENCE:1" in updated
    assert re.search("UID:.*", updated)[0] == re.search("UID:.*", response.text)[0]
    admin.post("/meeting/1/cancel", reason="Weather")
    cancelled = guest.get(path).text
    assert (
        "STATUS:CANCELLED" in cancelled
        and "VALARM" not in cancelled
        and "Weather" not in cancelled
    )
    version = re.search(
        'name="version" value="([^"]+)"', member.get("/settings/calendar").text
    )[1]
    member.post("/settings/calendar", action="revoke", version=version)
    guest.get(path, 404)
    fresh = private_link(member)
    assert fresh != path
    admin.post("/settings/access", action="disable", person=chapter.ids["member"])
    guest.get(fresh, 404)
    admin.post("/settings/access", action="enable", person=chapter.ids["member"])
    guest.get(fresh, 404)


def test_inbox_visibility_and_read_versions(chapter):
    admin, member, other, secretary, officer, alumni = [
        chapter.login(who)
        for who in ("admin", "member", "other", "secretary", "officer", "alumni")
    ]
    chapter.guest().get("/updates", 302)
    alumni.get("/updates", 403)
    chapter.event(admin, title="Council meeting")
    secretary.post(
        "/meeting/1/roll",
        person=chapter.ids["member"],
        value="Present",
        reason="Private roll correction",
    )
    member.post(
        "/service",
        title="Volunteer shift",
        details="Private detail",
        hours=1,
        service_date="2026-01-01",
        submission_key="2" * 32,
    )
    assert "Volunteer shift" in officer.get("/updates").text
    assert "Private detail" not in officer.get("/updates").text
    assert "Volunteer shift" not in secretary.get("/updates").text
    assert "Attendance · Present" not in other.get("/updates").text
    assert "Attendance · Present" in member.get("/updates").text
    officer.post("/service/1/review", decision="Approved", note="Private review")
    admin.post("/board", title="Notice", body="Welcome")
    path = "/updates?view=unread"
    text = member.get(path).text
    assert (
        "Volunteer shift" in text
        and "Private review" not in text
        and "Private roll correction" not in text
    )
    assert "Volunteer shift" not in other.get("/updates").text
    keys = re.findall(r'name="notice" value="([0-9a-f]{32})"', text)
    assert len(set(keys)) >= 3
    admin.post("/board", title="Newer announcement", body="Welcome again")
    member.post("/updates", action="all", notice=keys)
    assert "Newer announcement" in member.get(path).text
    assert "Volunteer shift" not in member.get(path).text
    assert "Notice" in other.get(path).text
    other.post("/updates", action="all", notice=keys)
    assert (
        chapter.one(
            "select count(*) n from notification_reads where person=%s",
            (chapter.ids["other"],),
        )["n"]
        == 1
    )
    opened = member.post("/updates", action="open", notice=keys[0])
    assert opened.location.startswith(("/board#", "/meeting/", "/service#"))
    member.post("/updates", action="unread", notice=keys[0])
    assert (
        len(
            set(
                re.findall(
                    r'name="notice" value="([0-9a-f]{32})"', member.get(path).text
                )
            )
        )
        == 2
    )
    secretary.post(
        "/meeting/1/roll", person=chapter.ids["member"], value="Late", reason="Update"
    )
    assert "Attendance · Late" in member.get(path).text
    assert "Attendance · Present" not in member.get("/updates").text


def test_reminders_and_officer_role_changes(chapter):
    admin, member, other = (
        chapter.login("admin"),
        chapter.login("member"),
        chapter.login("other"),
    )
    soon = (
        (datetime.now(UTC) + timedelta(minutes=10)).astimezone(EASTERN).isoformat()[:16]
    )
    chapter.event(admin, starts=soon)
    assert "Starting soon" in member.get("/updates").text
    member.post("/settings/reminders", minutes=0)
    assert "Starting soon" not in member.get("/updates").text
    other.post("/meeting/1/rsvp", value="Can't go")
    assert "Starting soon" not in other.get("/updates").text
    member.post("/excuses", event=1, details="Conflicting lab", submission_key="a" * 32)
    assert (
        "Excuse · Review requested" in chapter.login("secretary").get("/updates").text
    )
    admin.post(
        "/settings/access",
        action="role",
        person=chapter.ids["secretary"],
        role="Member",
    )
    assert (
        "Excuse · Review requested"
        not in chapter.login("secretary").get("/updates").text
    )


def test_sample_calendar_and_updates_stay_in_memory():
    guest = build_chapter(
        "Test User", "nonce", "https://example.test", workspace_schema()
    ).test_client()
    admin = {"X-Sample-Person": "president"}
    assert "Campus cleanup" in guest.get("/updates").text
    assert guest.get("/settings/calendar").status_code == 404
    assert guest.get("/calendar/subscribe.ics").status_code == 404
    created = guest.post(
        "/publish", headers=admin, data=event_values(count=4, frequency="weekly")
    )
    assert created.status_code == 302
    assert re.fullmatch(r"/meeting/[0-9]+", created.location)
    assert guest.get("/calendar").text.count("Community cleanup") == 4
    assert "New event" in guest.get("/updates").text
    assert (
        guest.post(
            created.location + "/edit",
            headers=admin,
            data=event_values(place="Athletics", reason="Rain", revision=0),
        ).status_code
        == 302
    )
    assert "Rain" in guest.get(created.location).text


def test_reclassification_has_an_audit_trail_and_a_single_revision(chapter):
    import json

    admin = chapter.login("admin")
    member = chapter.login("member")
    other = chapter.ids["other"]
    chapter.event(admin, "committee", required_people=[other], starts=future())
    values = {
        "revision": 0,
        "attendance_category": "executive",
        "required_people": [chapter.ids["member"]],
        "reason": "Updated committee assignments",
    }
    path = "/meeting/1/classification"
    assert member.post(path, **values).status_code == 403
    assert admin.post(path, **(values | {"reason": ""})).status_code == 400
    assert admin.post(path, **values).status_code == 302
    assert admin.post(path, **values).status_code == 400
    assert (
        admin.post(
            "/meeting/1/edit", **event_values(revision=0, reason="Old schedule")
        ).status_code
        == 400
    )
    old = chapter.one("select * from event_history")
    assert old["actor"] == chapter.ids["admin"] and old["scope_changed"]
    assert json.loads(old["required_people"]) == [other]
    screen = member.get("/meeting/1").text
    assert "Updated committee assignments" in screen and other not in screen
    assert "Event updated" in member.get("/updates").text
    assert chapter.one("select count(*) n from event_history")["n"] == 1


def test_event_links_survive_sign_in_and_live_rooms_do_not_publish_codes(chapter):
    admin = chapter.login("admin")
    secretary = chapter.login("secretary")
    guest = chapter.guest()
    guest.get("/meeting/1", 302)
    chapter.event(
        admin, "committee", starts=future(), required_people=[chapter.ids["member"]]
    )
    assert "event-link" in admin.get("/meeting/1").text
    assert guest.get("/meeting/1", 302).location == "/login?next=/meeting/1"
    assert (
        guest.post(
            "/login",
            email="member@example.test",
            password=chapter.password,
            next="/meeting/1",
        ).location
        == "/meeting/1"
    )
    secretary.post("/meeting/1/qr", action="open")
    code = chapter.one("select code from qr_windows")["code"]
    guide = guest.get("/qr-attendance").text
    assert "Check-in open now" in guide and "/meeting/1/qr-check-in" in guide
    assert code not in guide and code not in guest.get("/").text
    assert "Check-in open now" not in chapter.login("other").get("/qr-attendance").text
    secretary.post("/meeting/1/qr", action="close")
    assert "Check-in open now" not in guest.get("/qr-attendance").text


def test_changing_a_role_revokes_calendar_links_for_members_and_admin(chapter):
    admin, member, guest = (
        chapter.login("admin"),
        chapter.login("member"),
        chapter.guest(),
    )
    member_url = private_link(member)
    admin_url = private_link(admin)
    assert (
        admin.post(
            "/settings/access",
            action="role",
            role="Secretary",
            person=chapter.ids["member"],
        ).status_code
        == 302
    )
    guest.get(member_url, 404)
    guest.get(admin_url)
    assert (
        admin.post(
            "/settings/administrator",
            action="office",
            role="Treasurer",
            current=chapter.password,
        ).status_code
        == 302
    )
    guest.get(admin_url, 404)
    admin.get("/settings/access")


def test_committee_notifications_follow_assignment_and_receipt(chapter, monkeypatch):
    import chapter_updates

    president, secretary, head, other = (
        chapter.login(who) for who in ("admin", "secretary", "member", "other")
    )
    now = datetime.now(EASTERN)
    uid = chapter.ids["member"]
    event = chapter.event(
        president,
        "committee",
        required_people=[uid, chapter.ids["other"]],
        title="Outreach planning",
        starts=(now - timedelta(days=4)).strftime("%Y-%m-%dT14:00"),
    )
    route = f"/committee-reports/{event}"
    target = f"/meeting-obligations#committee-{event}"
    assert president.post(route + "/assign", head=uid).status_code == 302
    for page in ("/", "/updates"):
        assert "Record the committee end time" in head.get(page).text
        assert "Record the committee end time" not in other.get(page).text
    # A reassignment removes the task immediately, including from the previous head's inbox.
    president.post(route + "/assign", head=chapter.ids["other"])
    assert "Record the committee end time" not in head.get("/updates").text
    assert "Record the committee end time" in other.get("/updates").text
    president.post(route + "/assign", head=uid)
    ended = (now - timedelta(days=3)).strftime("%Y-%m-%dT16:00")
    assert head.post(route + "/ended", ended=ended).status_code == 302
    assert "Committee report overdue" in head.get("/").text
    with monkeypatch.context() as m:

        class BeforeDeadline(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromisoformat(ended).replace(tzinfo=EASTERN).astimezone(
                    tz
                ) + timedelta(hours=12)

        m.setattr(chapter_updates, "datetime", BeforeDeadline)
        inbox = head.get("/updates").text
        assert "Committee attendance due" in inbox
        keys = re.findall(r'name="notice" value="([0-9a-f]{32})"', inbox)
        head.post("/updates", action="all", notice=keys)
        assert "Committee attendance due" not in head.get("/updates?view=unread").text
    assert "Committee report overdue" in head.get("/updates?view=unread").text
    assert (
        head.post(route + "/send", attendance="Test roster details").status_code == 302
    )
    assert "Committee report overdue" not in head.get("/").text
    for person in (president, secretary, head, other):
        inbox = person.get("/updates").text
        assert "Test roster details" not in inbox
        for screen in (inbox, person.get("/").text):
            assert ("Review committee attendance" in screen) == (person == secretary)
    entry = secretary.get("/updates").text
    form = next(
        piece
        for piece in entry.split("</form>")
        if "Review committee attendance" in piece
    )
    key = re.search(r'name="notice" value="([0-9a-f]{32})"', form)[1]
    assert secretary.post("/updates", action="open", notice=key).location == target
    assert "Review committee attendance" in secretary.get("/").text
    assert "Test roster details" in secretary.get(target).text
    assert "Test roster details" not in president.get(target).text
    assert other.post(route + "/acknowledge").status_code == 403
    assert secretary.post(route + "/acknowledge").status_code == 302
    assert "Review committee attendance" not in secretary.get("/updates").text
    assert "Review committee attendance" not in secretary.get("/").text
    assert "Secretary acknowledged attendance" in head.get("/updates").text
    assert "Secretary acknowledged attendance" not in other.get("/updates").text
    assert secretary.post("/updates", action="open", notice=key).location == "/updates"
