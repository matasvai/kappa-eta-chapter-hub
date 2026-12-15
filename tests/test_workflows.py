"""Chapter workflows against PostgreSQL with independent signed-in clients."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")


def test_qr_rotation_scope_duplicate_scans_and_corrections(chapter):
    owner, secretary, member, other, alumni = [
        chapter.login(x) for x in ("admin", "secretary", "member", "other", "alumni")
    ]
    person = chapter.ids["member"]
    event = chapter.event(owner, "executive", required_people=person)
    url = f"/meeting/{event}"
    assert member.post(url + "/check-in").status_code == 400
    assert (
        member.post(
            url + "/roll", person=person, reason="No", value="Present"
        ).status_code
        == 403
    )
    member.get(url + "/qr", 403)
    member.get(url + "/qr/arrivals", 403)
    alumni.get(url + "/qr-check-in", 403)
    for _ in range(2):
        assert secretary.post(url + "/qr", action="open").status_code == 302
        code = chapter.one("select code from qr_windows")["code"]
        if _ == 0:
            first = code
    assert code != first
    assert member.post(url + "/qr-check-in", code=first).status_code == 302
    assert other.post(url + "/qr-check-in", code=code).status_code == 302
    assert not chapter.one("select * from marks")
    clients = [member] + [chapter.login("member") for _ in range(4)]
    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        results = list(
            pool.map(
                lambda c: c.post(url + "/qr-check-in", code=code).status_code, clients
            )
        )
    assert set(results) == {302}
    assert chapter.one("select count(*) as hits from changes")["hits"] == 1
    assert chapter.one("select person,value from marks") == {
        "person": person,
        "value": "Present",
    }
    assert secretary.get(url + "/qr/arrivals").json["total"] == 1
    assert (
        secretary.post(
            url + "/roll", person=person, reason="Late arrival", value="Late"
        ).status_code
        == 302
    )
    member.post(url + "/qr-check-in", code=code)
    assert chapter.one("select value from marks")["value"] == "Late"
    assert chapter.one("select count(*) as hits from changes")["hits"] == 2
    assert "Late arrival" not in other.get(url).text
    assert (
        "Late arrival"
        in secretary.get("/attendance-roster?event=1&sort=recent&mark=Late").text
    )
    assert "Late arrival" in secretary.get("/attendance-roster?member=" + person).text
    assert secretary.post(url + "/qr", action="close").status_code == 302
    assert secretary.get(url + "/qr/arrivals").json["expiry"] is None


def test_expiry_and_cancelled_meetings(chapter, monkeypatch):
    import chapter_qr

    owner, secretary, member = [
        chapter.login(x) for x in ("president", "secretary", "member")
    ]
    start = (datetime.now(EASTERN) + timedelta(days=1)).isoformat()[:16]
    url = f"/meeting/{chapter.event(owner, starts=start)}"
    assert member.post(url + "/rsvp", value="Can't go").status_code == 302
    assert member.post(url + "/rsvp", value="Going").status_code == 302
    assert chapter.one("select value from responses")["value"] == "Going"
    assert "TRIGGER:-PT30M" in member.get(url + "/calendar.ics").text
    initial = datetime.now(UTC)
    monkeypatch.setattr(chapter_qr, "now_utc", lambda: initial)
    secretary.post(url + "/qr", action="open")
    code = chapter.one("select code from qr_windows")["code"]
    monkeypatch.setattr(chapter_qr, "now_utc", lambda: initial + timedelta(minutes=10))
    assert member.post(url + "/qr-check-in", code=code).status_code == 302
    assert not chapter.one("select * from marks")
    secretary.post(url + "/qr", action="open")
    code = chapter.one("select code from qr_windows")["code"]
    assert owner.post(url + "/cancel", reason="Weather").status_code == 302
    assert "STATUS:CANCELLED" in member.get(url + "/calendar.ics").text
    member.post(url + "/qr-check-in", code=code)
    assert not chapter.one("select * from marks")


def test_meeting_minutes_versions_and_file_access(chapter):
    owner, secretary, member, alumni = [
        chapter.login(x) for x in ("admin", "secretary", "member", "alumni")
    ]
    event = chapter.event(owner)
    route = f"/minutes/{event}"
    pdf = b"%PDF-1.4\nTest document\n%%EOF\n"
    assert (
        member.post(route, state="Published", revision=0, body="No").status_code == 403
    )
    assert (
        secretary.post(
            route, state="Draft", revision=0, pdf=(BytesIO(b"not real"), "test.pdf")
        ).status_code
        == 422
    )
    assert (
        secretary.post(
            route, state="Draft", revision=0, pdf=(BytesIO(b"x" * 1048577), "big.pdf")
        ).status_code
        == 422
    )
    assert (
        secretary.post(
            route,
            state="Draft",
            revision=0,
            body="Private draft",
            pdf=(BytesIO(pdf), "../minutes.pdf"),
        ).status_code
        == 302
    )
    member.get(route + "/1.pdf", 404)
    assert "Private draft" not in member.get("/minutes?event=1").text
    assert (
        secretary.post(
            route, state="Published", revision=0, body="Wrong version"
        ).status_code
        == 409
    )
    assert (
        secretary.post(
            route, state="Published", revision=1, body="Chapter version"
        ).status_code
        == 302
    )
    download = member.get(route + "/2.pdf")
    assert (
        download.data == pdf and "attachment" in download.headers["Content-Disposition"]
    )
    assert "no-store" in download.headers["Cache-Control"]
    alumni.get(route + "/2.pdf", 403)
    assert (
        secretary.post(
            route,
            state="Draft",
            revision=2,
            body="Unpublished update",
            remove_pdf="yes",
        ).status_code
        == 302
    )
    text = member.get("/minutes?event=1").text
    assert "Chapter version" in text and "Unpublished update" not in text
    assert chapter.one("select count(*) as total from minutes_pdfs")["total"] == 1


def test_excuses_warnings_and_service(chapter):
    admin, secretary, member, other, officer = [
        chapter.login(x) for x in ("admin", "secretary", "member", "other", "officer")
    ]
    uid = chapter.ids["member"]
    now = datetime.now(EASTERN)
    event = chapter.event(
        admin,
        "formal",
        academic_term=(
            "Spring" if now.month <= 5 else "Summer" if now.month <= 7 else "Fall"
        )
        + f" {now.year}",
    )
    secretary.post(
        f"/meeting/{event}/roll", person=uid, reason="Roll taken", value="Absent"
    )
    assert "Limit exceeded" in member.get("/attendance").text
    assert "Limit exceeded" not in other.get("/").text
    data = {
        "submission_key": uuid4().hex,
        "details": "Private conflict",
        "event": event,
    }
    for _ in range(2):
        assert member.post("/excuses", **data).status_code == 302
    assert "Private conflict" not in other.get("/excuses").text
    assert "Private conflict" in secretary.get("/excuses").text
    assert officer.post("/excuses/1/review", decision="Approved").status_code == 403
    assert secretary.post("/excuses/1/review", decision="Approved").status_code == 302
    assert chapter.one("select value from marks")["value"] == "Excused"
    assert "At the limit" in member.get("/attendance").text
    assert "Limit exceeded" not in member.get("/attendance").text
    service = {
        "hours": "1.25",
        "submission_key": uuid4().hex,
        "details": "Helped sort books",
        "title": "Library",
        "service_date": now.date().isoformat(),
    }
    assert member.post("/service", **service).status_code == 302
    assert "Helped sort books" in officer.get("/service").text
    assert "Helped sort books" not in secretary.get("/service").text
    assert officer.post("/service/3/review", decision="Declined").status_code == 422
    assert officer.post("/service/3/review", decision="Approved").status_code == 302
    assert "1.25 hours" in member.get("/service").text
    assert officer.post("/service", **service).status_code == 302
    assert officer.post("/service/4/review", decision="Approved").status_code == 403


def test_formal_ballot_clock_and_officer_work(chapter, monkeypatch):
    import chapter_ballots

    admin, secretary, member, other = [
        chapter.login(x) for x in ("admin", "secretary", "member", "other")
    ]
    member_id = chapter.ids["member"]
    start = datetime.now(UTC)
    monkeypatch.setattr(chapter_ballots, "current_instant", lambda: start)
    motion = {
        "title": "Approve the plan",
        "mode": "formal",
        "form_id": uuid4().hex,
        "eligible": member_id,
        "confirmed": "yes",
    }
    assert member.post("/votes", **motion).status_code == 403
    for _ in range(2):
        assert admin.post("/votes", **motion).status_code == 302
    assert chapter.one("select count(*) as hits from motions")["hits"] == 1
    assert "Approve the plan" in member.get("/").text
    member.post("/votes/1/cast", option=1)
    assert not chapter.one("select * from motion_votes")
    monkeypatch.setattr(
        chapter_ballots, "current_instant", lambda: start + timedelta(hours=24)
    )
    assert other.post("/votes/1/cast", option=1).status_code == 403
    assert member.post("/votes/1/cast", option=1).status_code == 302
    assert member.post("/votes/1/cast", option=2).status_code == 302
    assert chapter.one("select position from motion_votes")["position"] == 2
    admin.post("/votes/1/close")
    assert not chapter.one("select closed from motions")["closed"]
    monkeypatch.setattr(
        chapter_ballots, "current_instant", lambda: start + timedelta(hours=48)
    )
    admin.post("/votes/1/close")
    assert chapter.one("select closed from motions")["closed"]
    assert "Approve the plan" in admin.get("/votes").text
    task = {
        "title": "Send the decision",
        "assigned": chapter.ids["secretary"],
        "due": "2027-09-01",
        "submission_key": uuid4().hex,
        "source_motion": 1,
    }
    assert admin.post("/officers/tasks", **task).status_code == 302
    assert "Send the decision" in secretary.get("/officers").text
    update = {
        "status": "Complete",
        "version": 1,
        "due": "2027-09-01",
        "assigned": chapter.ids["secretary"],
    }
    assert secretary.post("/officers/tasks/1", **update).status_code == 302
    assert secretary.post("/officers/tasks/1", **update).status_code == 409
    assert chapter.one("select count(*) as hits from officer_task_history")["hits"] == 2
    handoff = {
        "submission_key": uuid4().hex,
        "recipient": member_id,
        "term": "Summer",
        "priorities": "Items",
        "resources": "Folder",
        "next_steps": "Recall",
    }
    assert secretary.post("/handoffs", **handoff).status_code == 302
    assert other.post("/handoffs/1/acknowledge").status_code == 403
    assert "Folder" not in other.get("/handoffs").text
    assert "Folder" in member.get("/handoffs").text
    assert member.post("/handoffs/1/acknowledge").status_code == 302


def test_committee_assignment_and_receipt(chapter):
    admin, secretary, member, other = [
        chapter.login(x) for x in ("admin", "secretary", "member", "other")
    ]
    uid = chapter.ids["member"]
    event = chapter.event(admin, "committee", required_people=uid)
    path = f"/committee-reports/{event}"
    assert admin.post(path + "/assign", head=uid).status_code == 302
    assert "Weekly meeting" in member.get("/meeting-obligations").text
    other.get("/meeting-obligations", 403)
    ended = (datetime.now(EASTERN) - timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M")
    assert member.post(path + "/ended", ended=ended).status_code == 302
    assert member.post(path + "/send", attendance="Committee list").status_code == 302
    assert "Committee list" in secretary.get("/meeting-obligations").text
    assert "Committee list" not in admin.get("/meeting-obligations").text
    assert secretary.post(path + "/acknowledge").status_code == 302
    assert chapter.one("select acknowledged from committee_reports")["acknowledged"]


def test_public_and_alumni_boundary_and_directory(chapter):
    admin, secretary, member, alumni = [
        chapter.login(x) for x in ("admin", "secretary", "member", "alumni")
    ]
    guest = chapter.guest()
    assert (
        admin.post(
            "/board", title="Internal board", body="Keep within chapter", pinned="yes"
        ).status_code
        == 302
    )
    assert "Internal board" in member.get("/").text
    assert member.post("/board", title="Ignore", body="Anything").status_code == 403
    assert (
        admin.post(
            "/resources", category="Chapter", title="Forms", url="javascript:alert(1)"
        ).status_code
        == 400
    )
    assert (
        admin.post(
            "/resources",
            category="Chapter",
            title="Forms",
            url="https://example.org/forms",
        ).status_code
        == 302
    )
    assert "https://example.org/forms" in member.get("/resources").text
    assert admin.post("/resources/1/archive").status_code == 302
    assert "https://example.org/forms" not in member.get("/resources").text
    assert "Alumni User" not in member.get("/directory").text
    alumni.get("/directory", 403)
    assert "Secretary User" in member.get("/directory?q=sec").text
    for kind in ["event", "newsletter"]:
        for audience in ["public", "alumni"]:
            title = f"{audience} {kind} entry"
            data = {
                "kind": kind,
                "title": title,
                "body": "Information",
                "place": "Quad",
                "confirmed": "yes",
                "audience": audience,
                "starts": (datetime.now(EASTERN) + timedelta(days=2)).strftime(
                    "%Y-%m-%dT15:00"
                ),
                "form_key": uuid4().hex,
            }
            assert member.post("/publications", **data).status_code == 403
            assert secretary.post("/publications", **data).status_code == 302
    public = guest.get("/public").text
    assert "public newsletter entry" in public and "public event entry" in public
    assert (
        "alumni newsletter entry" not in public
        and "alumni event entry" not in public
        and "Internal board" not in public
    )
    calendar = guest.get("/public/calendar.ics").text
    assert "public event entry" in calendar and "alumni event entry" not in calendar
    assert "alumni newsletter entry" in alumni.get("/alumni").text
    assert (
        alumni.post(
            "/alumni", action="interests", interests=["career", "mentoring"]
        ).status_code
        == 302
    )
    assert (
        alumni.post("/alumni", action="rsvp", event=2, response="Going").status_code
        == 302
    )
    assert "Alumni User" in secretary.get("/publications").text
    assert secretary.post("/publications/event/1/remove").status_code == 302
    assert "public event entry" not in guest.get("/public/calendar.ics").text
    assert (
        member.post(
            "/settings", preset="vaporwave", primary="#dedede", secondary="#aa0000"
        ).status_code
        == 302
    )
    assert "#dedede" in chapter.login("member").get("/settings").text
    assert (
        member.post(
            "/settings", preset="vaporwave", primary="url(data:)", secondary="#aa0000"
        ).status_code
        == 400
    )


def test_calendar_reminders_are_personal_and_downloads_are_private(chapter):
    admin, member, alumni = [chapter.login(x) for x in ("admin", "member", "alumni")]
    assert member.get("/calendar.ics", 302).location == "/calendar"
    future = (datetime.now(EASTERN) + timedelta(days=8)).strftime("%Y-%m-%dT16:05")
    event = chapter.event(
        admin, title="Summer, networking · " + ("Ω" * 55), starts=future
    )
    chapter.event(admin, title="Past event")
    cancelled = chapter.event(admin, title="Cancelled event", starts=future)
    admin.post(f"/meeting/{cancelled}/cancel", reason="Rain")
    assert member.post("/settings/reminders", minutes="5").status_code == 400
    assert member.post("/settings/reminders", minutes="1440").status_code == 302
    assert chapter.guest().get("/calendar.ics", 302).location == "/login"
    alumni.get("/calendar.ics", 403)
    assert alumni.post("/settings/reminders", minutes="60").status_code == 403
    roll = chapter.login("member").get("/calendar.ics")
    assert "no-store" in roll.headers["Cache-Control"]
    assert (
        "TRIGGER:-P1D" in roll.text
        and "TRIGGER:-PT30M" in admin.get("/calendar.ics").text
    )
    assert "Past event" not in roll.text and "Cancelled event" not in roll.text
    assert max(len(line) for line in roll.data.split(b"\r\n")) <= 75
    assert roll.text.count("BEGIN:VEVENT") == 1 and "Member User" not in roll.text
    member.post("/settings/reminders", minutes="0")
    assert "BEGIN:VALARM" not in member.get(f"/meeting/{event}/calendar.ics").text


def test_archived_members_keep_past_roll_and_lose_live_access(chapter):
    admin, secretary, member = [
        chapter.login(role) for role in ("admin", "secretary", "member")
    ]
    event = chapter.event(admin)
    uid = chapter.ids["member"]
    secretary.post(
        f"/meeting/{event}/roll", person=uid, reason="Check", value="Present"
    )
    admin.post("/settings/access", action="role", person=uid, role="Alumni")
    member.get("/calendar", 302)
    chapter.login("member").get("/calendar", 403)
    assert "Member User (archived)" in secretary.get("/attendance-roster").text
    assert "Member User (archived)" in secretary.get("/attendance-roster?event=1").text
    assert "Weekly meeting" in secretary.get("/attendance-roster?member=" + uid).text
    assert "Member User" not in secretary.get("/directory").text
    assert (
        secretary.post(
            f"/meeting/{event}/roll", person=uid, reason="Change", value="Absent"
        ).status_code
        == 400
    )


def test_concurrent_meeting_arrivals(chapter):
    """Burst of independent members, including repeat attempts from the same devices."""
    import secrets

    from chapter_access import digest

    admin, secretary = [chapter.login(who) for who in ("admin", "secretary")]
    event = chapter.event(admin)
    secretary.post(f"/meeting/{event}/qr", action="open")
    code = chapter.one("select code from qr_windows")["code"]
    clients = []
    for idx in range(48):
        person = uuid4().hex
        token = secrets.token_urlsafe(32)
        chapter.db.execute(
            """insert into accounts(id,email,name,role,activated_at,password_hash)
            select %s,%s,%s,'Member',now(),password_hash from accounts where id=%s""",
            (person, f"test{idx}@example.test", f"Member {idx}", chapter.ids["member"]),
        )
        chapter.db.execute(
            "insert into sessions (digest,person,expires_at) values (%s,%s,now()+interval '1 hour')",
            (digest(token), person),
        )
        individual = chapter.guest()
        with individual.client.session_transaction() as session:
            session["sid"] = token
        clients.append(individual)

    def check_in(client):
        assert (
            client.post(f"/meeting/{event}/qr-check-in", code=code).status_code == 302
        )

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(check_in, clients))
        list(pool.map(check_in, clients[:10]))
    assert chapter.one("select count(*) as n from marks")["n"] == 48
    assert chapter.one("select count(*) as n from changes")["n"] == 48
    assert secretary.get(f"/meeting/{event}/qr/arrivals").json["total"] == 48
