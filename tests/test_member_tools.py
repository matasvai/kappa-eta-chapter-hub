import re


def version(page):
    return re.search('name="version" value="([^"]+)"', page.text)[1]


def test_directory_visibility_and_self_management(chapter):
    admin, member, other, alumni = [
        chapter.login(who) for who in ("admin", "member", "other", "alumni")
    ]
    assert "member@example.test" not in other.get("/directory").text
    contact = {
        "action": "share",
        "email": "member+shared@example.test",
        "phone": "+1 (123) 555-0199",
        "bio": "Mechanical engineering",
        "person": chapter.ids["other"],
    }
    assert member.post("/directory", **contact).status_code == 302
    assert (
        chapter.one("select person from directory_contacts")["person"]
        == chapter.ids["member"]
    )
    directory = other.get("/directory?q=engineering").text
    assert "Member User" in directory and 'href="tel:+11235550199"' in directory
    assert 'href="mailto:member+shared@example.test"' in directory
    assert "Mechanical engineering" not in other.get("/directory?group=officers").text
    assert "member+shared@example.test" not in chapter.guest().get("/public").text
    alumni.get("/directory", 403)
    assert "member+shared@example.test" not in alumni.get("/alumni").text
    for bad in ({"phone": "abc"}, {"email": "a@b.test?body=test"}, {"bio": "X" * 161}):
        assert member.post("/directory", **(contact | bad)).status_code == 422
    assert (
        chapter.one("select email from accounts where id=%s", (chapter.ids["member"],))[
            "email"
        ]
        == "member@example.test"
    )
    assert member.post("/directory", action="remove").status_code == 302
    assert "Mechanical engineering" not in other.get("/directory").text
    member.post("/directory", **contact)
    admin.post(
        "/settings/access", action="role", person=chapter.ids["member"], role="Alumni"
    )
    assert not chapter.one("select 1 from directory_contacts")


def test_board_edit_archives_and_surface_consistency(chapter):
    admin, member = chapter.login("admin"), chapter.login("member")
    assert "No announcements yet" in admin.get("/board").text
    assert (
        admin.post(
            "/board", title="Packing day", body="Bring food", pinned="on"
        ).status_code
        == 302
    )
    old_version = version(admin.get("/board"))
    params = {
        "post": 1,
        "action": "edit",
        "title": "Meeting reminder",
        "body": "Bring supplies",
        "version": old_version,
    }
    assert member.post("/board", **params).status_code == 403
    assert admin.post("/board", **params).status_code == 302
    assert "Meeting reminder" in member.get("/").text
    assert "Packing day" not in member.get("/updates").text
    assert chapter.one("select pinned from announcements")["pinned"] is False
    assert admin.post("/board", **(params | {"action": "archive"})).status_code == 302
    assert "Meeting reminder" in member.get("/board").text
    current = version(admin.get("/board"))
    assert (
        admin.post("/board", post=1, action="archive", version=current).status_code
        == 302
    )
    for location in ("/", "/updates", "/board"):
        assert "Meeting reminder" not in member.get(location).text
    member.get("/board?archive=1", 403)
    archive = admin.get("/board?archive=1")
    assert "Meeting reminder" in archive.text
    assert (
        admin.post(
            "/board", post=1, action="restore", version=version(archive)
        ).status_code
        == 302
    )
    assert "Meeting reminder" in member.get("/board").text


def test_resource_edits_and_recovery(chapter):
    admin, member = chapter.login("admin"), chapter.login("member")
    data = {
        "title": "Campus map",
        "category": "Campus",
        "url": "https://example.test/campus",
    }
    assert admin.post("/resources", **data).status_code == 302
    data.update(resource=1, title="Campus directory")
    assert member.post("/resources", **data).status_code == 403
    assert admin.post("/resources", **(data | {"url": "not-a-link"})).status_code == 400
    assert "Campus map" in member.get("/resources").text
    assert admin.post("/resources", **data).status_code == 302
    assert "Campus directory" in member.get("/resources").text
    admin.post("/resources/1/archive", revision=0)
    assert "Campus directory" in member.get("/resources").text
    admin.post("/resources/1/archive", revision=1)
    member.get("/resources?archive=1", 403)
    assert "Campus directory" not in member.get("/resources").text
    assert "Campus directory" in admin.get("/resources?archive=1").text
    admin.post("/resources/1/archive", action="restore", revision=2)
    assert "Campus directory" in member.get("/resources").text


def test_service_totals_keep_pending_separate_and_filter_by_service_date(chapter):
    import csv
    from io import StringIO

    officer, member, other = [
        chapter.login(who) for who in ("officer", "member", "other")
    ]
    for client in (member, other, chapter.login("admin"), chapter.login("alumni")):
        client.get("/service/summary", 403)
        client.get("/service/summary?format=csv", 403)
    for index, (client, day, hours) in enumerate(
        [
            (member, "2025-10-01", 1.25),
            (member, "2025-10-02", 2),
            (other, "2025-11-01", 3),
            (other, "2025-11-02", 2.5),
            (member, "2026-01-01", 2),
        ]
    ):
        assert (
            client.post(
                "/service",
                title="Private activity",
                service_date=day,
                hours=hours,
                details="Private service note",
                submission_key=str(index) * 32,
            ).status_code
            == 302
        )
    for i in (1, 3, 5):
        assert (
            officer.post(f"/service/{i}/review", decision="Approved").status_code == 302
        )
    assert (
        officer.post(
            "/service/4/review", decision="Declined", note="Private reason"
        ).status_code
        == 302
    )
    url = "/service/summary?term=Fall+2025&sort=hours"
    result = officer.get(url)
    assert "4.25 h approved" in result.text and "2 h pending" in result.text
    assert "Private activity" not in result.text
    data = officer.get(url + "&format=csv").text.lstrip("\ufeff")
    assert "Private" not in data
    rows = list(csv.reader(StringIO(data)))
    assert rows[1][:4] == ["Fall 2025", "Other User", "1", "3"]
    assert rows[2][1:] == ["Member User", "1", "1.25", "2", "75", "120"]
    selected = officer.get(url + "&q=Other").text
    assert "Member User" not in selected and "3 h approved" in selected


def test_raw_feed_tokens_are_not_stored_and_password_change_revokes_them(chapter):
    from urllib.parse import urlsplit

    member = chapter.login("member")
    created = member.post("/settings/calendar", consent="yes", action="create")
    link = re.search(r'id="feed-url"[^>]+value="([^"]+)"', created.text)[1]
    path = urlsplit(link)
    assert path.query.split("=")[1] not in str(
        chapter.one("select * from calendar_feeds")
    )
    member.post(
        "/settings/password",
        current=chapter.password,
        password="Changed" + chapter.password,
        confirm="Changed" + chapter.password,
    )
    chapter.guest().get(path.path + "?" + path.query, 404)


def test_officer_history_limits_records_and_keeps_private_filters(chapter):
    from chapter_requests import HISTORY_SIZE

    officer, member, other = [
        chapter.login(who) for who in ("officer", "member", "other")
    ]
    for index in range(HISTORY_SIZE + 2):
        submitter = member if index <= HISTORY_SIZE else other
        assert (
            submitter.post(
                "/service",
                title=f"Project {index:02d}",
                service_date="2025-10-01",
                hours=1,
                details="A volunteer shift",
                submission_key=f"{index:032x}",
            ).status_code
            == 302
        )
        decision = "Approved" if submitter is member else "Declined"
        assert (
            officer.post(
                f"/service/{index + 1}/review", decision=decision, note="Checked hours"
            ).status_code
            == 302
        )
    first = officer.get("/service").text
    assert first.count('id="history-') == HISTORY_SIZE
    assert "Project 00" not in first and "Older" in first and "Alumni User" not in first
    last = officer.get("/service?p=2").text
    assert "Project 00" in last and "Newer" in last and "Older" not in last
    history = "/service?member=" + chapter.ids["other"]
    filtered = officer.get(history + "&decision=Declined").text
    assert (
        f"Project {HISTORY_SIZE + 1:02d}" in filtered and "Project 00" not in filtered
    )
    assert "No matching reviews" in officer.get(history + "&decision=Approved").text
    assert f"Project {HISTORY_SIZE + 1:02d}" not in member.get(history).text
    assert (
        f"Project {HISTORY_SIZE + 1:02d}"
        not in chapter.login("secretary").get(history).text
    )
    for args in ["p=-1", "member=unknown", "decision=Pending"]:
        officer.get("/service?" + args, 400)


def test_only_administrator_can_set_reimbursement_link(chapter):
    admin, member, secretary, alumni = [
        chapter.login(who) for who in ("admin", "member", "secretary", "alumni")
    ]
    route = "/settings/moneyminder"
    data = {
        "action": "save",
        "confirm": "yes",
        "revision": 0,
        "url": "https://app.moneyminder.com/example/form",
    }
    assert 'href="https://portal.ato.org/"' in member.get("/").text
    assert "Coming soon" in member.get("/budget").text
    assert "Set the chapter link" not in member.get("/budget").text
    assert "Set the chapter link" in admin.get("/budget").text
    for user in [alumni, member, secretary, chapter.login("president")]:
        assert user.post(route, **data).status_code == 403
    alumni.get("/budget", 403)
    assert admin.post(route, **(data | {"confirm": ""})).status_code == 400
    for invalid in [
        "http://moneyminder.com/form",
        "https://moneyminder.com.example.test/path",
        "https://example.test/moneyminder.com",
        "https://app.moneyminder.com@example.test/",
        "https://user@app.moneyminder.com/",
        "javascript:alert(1)",
        "https://app.moneyminder.com:8080/",
    ]:
        admin.post(route, **(data | {"url": invalid}))
        assert not chapter.one("select name from chapter_links")
    assert admin.post(route, **data).location == "/budget"
    assert data["url"] in member.get("/budget").text
    assert data["url"] not in chapter.guest().get("/public").text
    assert data["url"] not in str(
        chapter.one("select * from access_history order by id desc limit 1")
    )
    admin.post(route, action="remove", confirm="yes", revision=0)
    assert data["url"] in member.get("/budget").text
    admin.post(route, action="remove", confirm="yes", revision=1)
    assert data["url"] not in member.get("/budget").text
    assert "Coming soon" in member.get("/budget").text
