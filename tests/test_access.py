import re
import secrets

import psycopg
import pytest


def get_ticket(response):
    assert response.status_code == 200
    return re.search(r"/activate#([_A-Za-z0-9.\-]+)", response.text).group(1)


def test_private_schema_and_no_demo_backdoors(chapter):
    from hub_db import connect

    with connect() as con:
        row = con.execute("""
            select current_user as username,
              has_schema_privilege('hub','create') as can_create,
              has_table_privilege('access_history','delete') as can_delete_audit,
              has_table_privilege('changes','update') as can_change_history,
              has_table_privilege('meeting_minutes','delete') as can_delete_minutes,
              has_table_privilege('event_history','delete') as can_delete_events,
              has_table_privilege('event_history','update') as can_rewrite_events
        """).fetchone()
        assert row == {
            "username": "hub_runtime",
            "can_create": False,
            "can_delete_audit": False,
            "can_change_history": False,
            "can_delete_minutes": False,
            "can_delete_events": False,
            "can_rewrite_events": False,
        }
        with pytest.raises(psycopg.errors.InsufficientPrivilege), con.transaction():
            con.execute("delete from access_history")
    summary = chapter.one("""select bool_and(rowsecurity) as protected,count(*) as tables
        from pg_tables where schemaname='hub'""")
    assert summary["protected"] and summary["tables"] >= 34
    guest = chapter.guest()
    assert guest.get("/health").json == {"ready": True}
    for url in [
        "/",
        "/minutes",
        "/attendance-roster",
        "/settings/access",
        "/directory",
    ]:
        assert guest.get(url, 302).location == "/login"
    for url in [
        "/switch",
        "/demo/index.html",
        "/attendance-example",
        "/qr-attendance/try",
        "/meeting/1/qr-practice/secretary",
    ]:
        assert guest.post(url, person="secretary").status_code == 404
    assert guest.post("/login", person="secretary").status_code == 401
    assert (
        guest.post(
            "/login",
            email="member@example.test",
            password=chapter.password,
            csrf="invalid",
        ).status_code
        == 403
    )
    assert (
        guest.post(
            "/login",
            email="member@example.test",
            password=chapter.password,
            next="https://example.test",
            role="President",
        ).location
        == "/"
    )
    guest.get("/settings/access", 403)
    guest.get("/attendance-roster", 403)
    assert guest.post("/publish", title="No").status_code == 403
    guest.get("/officers", 403)
    assert (
        chapter.login("president").post("/settings/access", action="invite").status_code
        == 403
    )


def test_invite_email_binding_rotation_replay_and_pausing(chapter):
    admin = chapter.login("admin")
    user = chapter.guest()
    invitation = {
        "action": "invite",
        "name": "Kai",
        "email": "KAI@example.test",
        "role": "Member",
    }
    token = get_ticket(admin.post("/settings/access", **invitation))
    assert admin.post("/settings/access", **invitation).status_code == 422
    account = chapter.one("select * from accounts where email='kai@example.test'")
    assert not account["password_hash"]
    assert "Kai" not in admin.get("/directory").text
    credentials = {
        "email": "kai@example.test",
        "password": chapter.password,
        "confirm": chapter.password,
        "ticket": token,
        "role": "Secretary",
        "is_admin": "true",
    }
    assert (
        user.post(
            "/activate", **(credentials | {"email": "other@example.test"})
        ).status_code
        == 422
    )
    updated = get_ticket(
        admin.post("/settings/access", action="link", person=account["id"])
    )
    assert user.post("/activate", **credentials).status_code == 422
    credentials["ticket"] = updated
    assert user.post("/activate", **credentials).location == "/"
    assert user.get("/").status_code == 200
    assert "Kai" in admin.get("/directory").text
    user.get("/settings/access", 403)
    user.get("/attendance-roster", 403)
    assert chapter.guest().post("/activate", **credentials).status_code == 422
    assert (
        admin.post(
            "/settings/access", person=account["id"], role="Secretary", action="role"
        ).status_code
        == 302
    )
    user.get("/calendar", 302)
    assert (
        user.post(
            "/login", email="kai@example.test", password=chapter.password
        ).status_code
        == 302
    )
    user.get("/attendance-roster")
    assert (
        admin.post(
            "/settings/access", person=account["id"], action="disable"
        ).status_code
        == 302
    )
    user.get("/calendar", 302)
    assert (
        user.post(
            "/login", email="kai@example.test", password=chapter.password
        ).status_code
        == 401
    )
    admin.get("/settings/access")  # consume the admin confirmation after redirect
    assert "Kai" not in admin.get("/directory").text
    assert (
        admin.post(
            "/settings/access", person=chapter.ids["admin"], action="disable"
        ).status_code
        == 403
    )
    assert (
        admin.post(
            "/settings/access", person=account["id"], action="enable"
        ).status_code
        == 302
    )
    assert (
        user.post(
            "/login", email="kai@example.test", password=chapter.password
        ).status_code
        == 302
    )
    user.get("/attendance-roster")


def test_password_change_reset_expiry_and_revocation(chapter):
    admin = chapter.login("admin")
    a, b = chapter.login("member"), chapter.login("member")
    person = chapter.ids["member"]
    reset = get_ticket(admin.post("/settings/access", action="link", person=person))
    changed = secrets.token_urlsafe(24)
    assert (
        a.post(
            "/settings/password",
            current=chapter.password,
            password=changed,
            confirm=changed,
        ).status_code
        == 302
    )
    b.get("/calendar", 302)
    a.get("/calendar")
    args = {
        "email": "member@example.test",
        "ticket": reset,
        "password": chapter.password,
        "confirm": chapter.password,
    }
    assert b.post("/activate", **args).status_code == 422
    assert (
        b.post("/login", email=args["email"], password=chapter.password).status_code
        == 401
    )
    assert b.post("/login", email=args["email"], password=changed).status_code == 302
    args["ticket"] = get_ticket(
        admin.post("/settings/access", action="link", person=person)
    )
    chapter.db.execute("update access_links set expires_at=now()-interval '30 minutes'")
    new = chapter.guest()
    assert new.post("/activate", **args).status_code == 422
    args["ticket"] = get_ticket(
        admin.post("/settings/access", action="link", person=person)
    )
    assert new.post("/activate", **args).status_code == 302
    for session in (a, b):
        session.get("/calendar", 302)
    old = new.client.get_cookie("hub_local").value
    assert new.post("/sign-out").status_code == 302
    new.client.set_cookie("hub_local", old)
    new.get("/calendar", 302)
    assert (
        chapter.one(
            "select count(*) as count from sessions where person=%s", (person,)
        )["count"]
        == 0
    )


def test_signed_out_return_throttle_and_cookie_headers(chapter):
    browser = chapter.guest()
    path = "/meeting/345/qr-check-in"
    assert browser.get(path, 302).location.startswith("/login?next=")
    for _ in range(12):
        assert (
            browser.post("/login", email="bad@example.test", password="bad").status_code
            == 401
        )
    assert (
        browser.post("/login", email="bad@example.test", password="bad").status_code
        == 429
    )
    login = browser.post(
        "/login", email="member@example.test", password=chapter.password, next=path
    )
    assert login.location == path
    for key in ("HttpOnly", "SameSite=Lax"):
        assert key in login.headers["Set-Cookie"]
    assert login.headers["Cache-Control"] == "private, no-store"
    assert "frame-ancestors 'none'" in login.headers["Content-Security-Policy"]
    assert "Switch demo" not in browser.get("/").text


def test_single_admin_handoff_requires_password_and_an_activated_officer(chapter):
    admin = chapter.login("admin")
    incoming = chapter.login("secretary")
    member = chapter.login("member")
    route = "/settings/administrator"
    data = {
        "action": "transfer",
        "successor": chapter.ids["secretary"],
        "current": chapter.password,
        "confirm": "yes",
    }
    assert member.post(route, **data).status_code == 403
    assert admin.post(route, **(data | {"current": "bad"})).status_code == 302
    assert "did not match" in admin.get("/settings/access").text
    assert (
        admin.post(route, **(data | {"successor": chapter.ids["member"]})).status_code
        == 400
    )
    assert (
        admin.post(route, **(data | {"successor": chapter.ids["alumni"]})).status_code
        == 400
    )
    assert admin.post(route, **(data | {"confirm": "no"})).status_code == 400
    assert (
        admin.post(
            route, action="office", role="Secretary", current=chapter.password
        ).status_code
        == 302
    )
    admin.get("/attendance-roster")
    assert admin.post(route, **data).location == "/login"
    assert (
        chapter.one("select count(*) as total from accounts where is_admin")["total"]
        == 1
    )
    admin.get("/settings/access", 302)
    incoming.get("/settings/access", 302)
    chapter.login("admin").get("/settings/access", 403)
    assert (
        "Administration transferred"
        in chapter.login("secretary").get("/settings/access").text
    )


def test_owner_setup_is_single_use_and_private(chapter, tmp_path):
    from manage import issue_link

    assert chapter.db.info.dbname == "hub_test"
    chapter.db.execute("truncate accounts cascade")
    path = tmp_path / "private.txt"
    issue_link(path)
    assert path.stat().st_mode & 0o777 == 0o600
    ticket = re.search(
        r"/activate#(bootstrap\.[A-Za-z0-9_-]+)", path.read_text()
    ).group(1)
    password = secrets.token_urlsafe(24)
    fields = {
        "email": "owner@example.test",
        "name": "Hub Owner",
        "password": password,
        "confirm": password,
        "ticket": ticket,
    }
    first = chapter.guest()
    assert first.post("/activate", **fields).status_code == 302
    first.get("/settings/access")
    assert chapter.guest().post("/activate", **fields).status_code == 422
    with pytest.raises(SystemExit):
        issue_link(tmp_path / "again.txt")
    issue_link(tmp_path / "recovery.txt", recovery=True)
    assert chapter.one("select count(*) as n from accounts where is_admin")["n"] == 1
    assert chapter.one("select password_hash from accounts")[
        "password_hash"
    ].startswith("$argon2id$")


def test_offline_admin_tool_rejects_other_projects(chapter, tmp_path, monkeypatch):
    import hashlib
    import subprocess

    import manage

    ref_path = tmp_path / "supabase" / ".temp" / "project-ref"
    ref_path.parent.mkdir(parents=True)
    monkeypatch.setattr(manage, "ROOT", tmp_path)
    private_path = tmp_path / "setup.txt"
    ref_path.write_text("a" * 20)
    with pytest.raises(SystemExit, match="Link the Supabase"):
        manage.issue_link(private_path, beta=True)
    assert not private_path.exists()
    fake_ref = "z" * 20
    ref_path.write_text(fake_ref)
    monkeypatch.setattr(
        manage, "BETA_REF_SHA256", hashlib.sha256(fake_ref.encode()).hexdigest()
    )
    calls = []

    def offline(command, **kwargs):
        assert "--remote=" + fake_ref in command
        calls.append(command)
        assert kwargs["check"] and kwargs["capture_output"]
        chapter.db.execute(command[-1])

    monkeypatch.setattr(manage.subprocess, "run", offline)
    manage.issue_link(private_path, recovery=True, beta=True)
    token = private_path.read_text().split("/activate#reset.")[1].splitlines()[0]
    assert token not in str(calls)
    assert (
        chapter.one("select digest from access_links")["digest"]
        == hashlib.sha256(token.encode()).hexdigest()
    )
    with pytest.raises(FileExistsError):
        manage.issue_link(private_path, recovery=True, beta=True)
    assert len(calls) == 1

    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "supabase")

    monkeypatch.setattr(manage.subprocess, "run", fail)
    missing = tmp_path / "failed.txt"
    with pytest.raises(SystemExit, match="Link creation failed"):
        manage.issue_link(missing, recovery=True, beta=True)
    assert not missing.exists()


def test_installed_shortcuts_keep_destination_after_login(chapter):
    from urllib.parse import urljoin

    manifest = chapter.guest().get("/static/manifest.webmanifest")
    paths = [
        urljoin("/static/manifest.webmanifest", v["url"])
        for v in manifest.json["shortcuts"]
    ]
    assert paths == ["/qr-attendance", "/calendar", "/updates"]
    for path in paths:
        guest = chapter.guest()
        location = guest.get(path, 302).location
        assert location == "/login?next=" + path
        assert f'name="next" value="{path}"' in guest.get(location).text
        logged_in = guest.post(
            "/login", email="member@example.test", password=chapter.password, next=path
        )
        assert logged_in.location == path
        guest.get(path)
    guest = chapter.guest()
    for target in [
        "//example.test",
        "/settings/access",
        "/calendar?next=//example.test",
        "/updates/../login",
    ]:
        assert (
            'name="next"' not in guest.get("/login", query_string={"next": target}).text
        )


@pytest.mark.parametrize("who", ["member", "alumni", "admin"])
def test_sign_out_other_sessions_is_limited_to_signed_in_person(chapter, who):
    first, second, other = [chapter.login(x) for x in (who, who, "other")]
    route = "/settings/sessions"
    assert "Other sign-ins · 1" in first.get("/settings").text
    assert first.post(route, action="end-others", csrf="bad").status_code == 403
    second.get("/settings")
    assert (
        first.post(route, action="end-others", person=chapter.ids["other"]).status_code
        == 302
    )
    assert "Other sign-ins" not in first.get("/settings").text
    second.get("/settings", 302)
    other.get("/settings")
