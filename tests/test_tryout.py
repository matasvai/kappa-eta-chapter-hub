"""The shared link is a private, in-memory test with no live account powers."""

import re

import pytest

from scripts.build_tryout import (
    APP_FILES,
    TEMPLATES,
    workspace_schema,
    workspace_template,
)
from tryout.guest import build_chapter


def visitor(name="Avery Pilot"):
    return build_chapter(
        name, "test-nonce", "https://example.test", workspace_schema()
    ).test_client()


def as_person(person):
    return {"X-Sample-Person": person}


def test_public_entry_does_not_use_live_session_or_database(chapter, monkeypatch):
    import hub_db

    admin = chapter.login("admin")
    with monkeypatch.context() as m:

        def unexpected_connection():
            pytest.fail("A guest requested the real database.")

        m.setattr(hub_db, "connect", unexpected_connection)
        m.delenv("HUB_DATABASE_URL", raising=False)
        for client in (chapter.app.test_client(), admin.client):
            r = client.get("/try")
            assert r.status_code == 200 and "Create test account" in r.text
            assert "Admin User" not in r.text and "admin@example.test" not in r.text
            assert "Set-Cookie" not in r.headers
            assert "no-store" in r.headers["Cache-Control"]
            csp = r.headers["Content-Security-Policy"]
            assert "form-action 'none'" in csp and "connect-src 'none'" in csp
            assert "unsafe-eval" not in csp
    admin.get("/settings/access")
    guest = chapter.app.test_client()
    assert (
        guest.get("/settings/access", headers=as_person("president")).location
        == "/login"
    )
    assert guest.get("/directory", headers=as_person("member")).location == "/login"
    assert guest.post("/try", data={"name": "Sample"}).status_code == 405
    assert 'href="/try"' in guest.get("/login").text
    assert 'href="/try"' not in guest.get("/login?next=/meeting/1/qr-check-in").text


def test_sample_account_separation_and_fresh_visit():
    a = visitor("Rory & Sam")
    b = visitor("Quinn Pilot")
    assert "Rory &amp; Sam" in a.get("/").text
    assert "Rory" not in b.get("/directory").text
    assert "Quinn Pilot" not in a.get("/directory").text
    a.post("/meeting/1/rsvp", data={"value": "Going"})
    going = 'value="Going" aria-pressed="true"'
    assert going in a.get("/meeting/1").text
    assert going not in b.get("/meeting/1").text
    assert going not in visitor("Rory & Sam").get("/meeting/1").text
    assert "Attendance warning" not in a.get("/").text
    assert "Attendance warning" in a.get("/", headers=as_person("warning")).text
    assert a.get("/attendance-roster").status_code == 403
    assert (
        a.get("/attendance-roster", headers=as_person("secretary")).status_code == 200
    )
    assert a.get("/directory", headers=as_person("alumni")).status_code == 403
    assert a.get("/directory", headers=as_person("admin")).status_code == 403
    assert a.get("/alumni", headers=as_person("alumni")).status_code == 200
    for endpoint in ("/settings/access", "/activate", "/login", "/health"):
        assert a.get(endpoint).status_code == 404
    assert "Change password" not in a.get("/settings").text
    assert "Access" not in a.get("/settings", headers=as_person("president")).text


def test_in_memory_check_in_and_approval_are_local():
    c = visitor()
    qr = c.post("/practice-check-in")
    code = qr.location.split("#code=")[1]
    assert re.fullmatch("[A-F0-9]{12}", code)
    c.post("/meeting/1/qr-check-in", data={"code": code})
    assert "Avery Pilot" in c.get("/meeting/1/qr", headers=as_person("secretary")).text
    arrivals = c.get("/meeting/1/qr/arrivals", headers=as_person("secretary")).json
    assert arrivals["total"] == 1
    assert (
        not visitor()
        .get("/meeting/1/qr/arrivals", headers=as_person("secretary"))
        .json.get("total")
    )
    submit = c.post(
        "/service",
        data={
            "title": "Volunteer day",
            "service_date": "2026-01-01",
            "hours": "1.5",
            "details": "Sorted food",
            "submission_key": "f" * 32,
        },
    )
    assert submit.status_code == 302
    officer = as_person("service")
    queue = c.get("/service", headers=officer).text
    assert "Volunteer day" in queue
    path = re.search(r'action="(/service/\d+/review)"', queue).group(1)
    assert (
        c.post(path, headers=officer, data={"decision": "Approved"}).status_code == 302
    )
    assert "Sam Rivera reviewed" in c.get("/service").text
    assert "Volunteer day" not in visitor().get("/service", headers=officer).text


def test_sample_templates_do_not_revalidate_styles_or_icon_sprites():
    from jinja2 import Environment

    env = Environment()
    for name in TEMPLATES:
        rendered = workspace_template(name).decode()
        env.parse(rendered)
        assert 'rel="stylesheet"' not in rendered
        assert "/static/icons.svg" not in rendered
        if name in ("base", "public_site"):
            assert 'data-sheet="hub.css"' in rendered
            assert 'url("/static/fonts/dm-sans.ttf")' in rendered
            assert 'id="sample-icon-clock"' in rendered
        if name == "base":
            assert 'data-sheet="operations.css"' in rendered
        if name == "components":
            assert 'href="#sample-icon-' in rendered


def test_bundle_contains_no_hosted_authentication_modules():
    assert not set(APP_FILES) & {
        "app.py",
        "chapter_access.py",
        "hub_db.py",
        "hosted_calendar.py",
        "hosted_links.py",
        "chapter_imports.py",
        "manage.py",
    }
    assert not set(TEMPLATES) & {
        "activate",
        "access",
        "login",
        "subscription",
        "import_roster",
    }
    assert "calendar_feeds" not in workspace_schema()
    assert "chapter_links" not in workspace_schema()
    assert "password_hash" not in workspace_schema()


@pytest.mark.parametrize("name", ["  ", "a" * 61, "\n", "!@#"])
def test_without_a_name_cannot_start(name):
    with pytest.raises(ValueError):
        visitor(name)


def test_budget_stays_unconfigured_in_temporary_workspace():
    guest = visitor()
    for profile in ["treasurer", "president", "member"]:
        view = guest.get("/budget", headers=as_person(profile)).text
        assert "Coming soon" in view
        assert "Set the chapter link" not in view
        assert "https://portal.ato.org/" in view
        assert (
            guest.post("/settings/moneyminder", headers=as_person(profile)).status_code
            == 404
        )


def test_trial_warning_examples_follow_corrections_and_do_not_change_member():
    demo = visitor("Casey Demo")
    warning = as_person("warning")
    secretary = as_person("secretary")
    screen = demo.get("/attendance", headers=warning).text
    for label in ("Limit exceeded", "At the limit", "One absence left"):
        assert label in screen
    for meeting in (
        "Chapter planning meeting",
        "Food drive shift",
        "Formal chapter meeting",
    ):
        assert meeting in screen
    assert "Attendance warning" not in demo.get("/").text
    change = demo.post(
        "/meeting/6/roll",
        headers=secretary,
        data={
            "person": "warning",
            "reason": "Verified sign-in sheet",
            "previous": "Absent",
            "value": "Present",
        },
    )
    assert change.status_code == 302
    revised = demo.get("/attendance", headers=warning).text
    assert "Limit exceeded" not in revised and "Verified sign-in sheet" in revised
    assert "At the limit" in revised and "One absence left" in revised
    assert "Verified sign-in sheet" not in demo.get("/updates").text
    assert (
        "Limit exceeded" in visitor("New test").get("/attendance", headers=warning).text
    )
