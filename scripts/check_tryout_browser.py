"""Run optional browser checks against the public test gate, with no chapter login."""

import argparse
import re
from datetime import date
from urllib.parse import unquote_plus, urlsplit

from playwright.sync_api import expect, sync_playwright


def blank(page):
    expect(page.locator("#try-name")).to_be_visible()
    expect(page.locator("#try-name")).to_have_value("")
    expect(page.locator("#start-test")).to_be_enabled()
    expect(page.locator("iframe")).to_have_count(0)
    assert page.evaluate("localStorage.length + sessionStorage.length") == 0
    assert page.evaluate(
        "async () => !indexedDB.databases || !(await indexedDB.databases()).length"
    )
    assert not page.workers


def end(page):
    # Firefox delivers the worker's close event asynchronously after termination.
    # Wait for that event before checking storage, navigation and a fresh start.
    (worker,) = page.workers
    with worker.expect_event("close", timeout=5000):
        page.locator("#end-test").click()
    blank(page)


def start(page, name):
    page.locator("#try-name").fill(name)
    page.locator("#start-test").click()
    frame = page.frame_locator("iframe")
    expect(frame.locator(".account")).to_contain_text(name, timeout=45000)
    return frame


def operations(page):
    """Run member and officer workflows without touching the hosted database."""
    page.set_viewport_size({"width": 375, "height": 812})
    frame = start(page, "Parker Example")
    page.set_default_timeout(10000)
    requested = []
    page.on("request", lambda req: requested.append(urlsplit(req.url).path))
    expect(frame.locator('head style[data-sheet="hub.css"]')).to_have_count(1)
    expect(frame.locator(".mobilemenu .icon use")).to_have_attribute(
        "href", "#sample-icon-menu"
    )

    def switch(role, expected):
        page.locator("#view-as").select_option(role)
        expect(frame.locator(".account")).to_contain_text(expected)
        expect(page.locator("#trial-error")).to_be_hidden()

    def nav(path):
        link = frame.locator(f'#workspace-nav a[data-hub$="/{path}"]')
        # During frame replacement an unstyled desktop link can appear before
        # the phone layout and menu handler have loaded.
        menu = frame.locator(".mobilemenu")
        expect(menu).to_be_visible()
        page.wait_for_function(
            """() => document.querySelector('#trial-screen iframe')
               ?.contentDocument?.readyState === 'complete'"""
        )
        if menu.get_attribute("aria-expanded") == "false":
            menu.click()
        expect(menu).to_have_attribute("aria-expanded", "true")
        link.click()
        expect(
            frame.locator(f'#workspace-nav a.active[data-hub$="/{path}"]')
        ).to_have_count(1)

    def shortcut(path):
        frame.locator(f'.mobile-shortcuts a[data-hub$="/{path}"]').click()
        expect(
            frame.locator(f'.mobile-shortcuts a[aria-current][data-hub$="/{path}"]')
        ).to_have_count(1)

    shortcut("updates")
    frame.locator("button[value=all]").click()
    expect(frame.get_by_text("Marked the displayed updates as read.")).to_be_visible()
    expect(frame.locator(".inbox-row.is-new")).to_have_count(0)
    nav("service")
    frame.locator("input[name=title]").fill("Practice service")
    frame.locator("input[name=hours]").fill("1.5")
    frame.locator("textarea[name=details]").fill("Private volunteer work")
    frame.get_by_text("Submit hours").click()
    expect(frame.locator("main")).to_contain_text("Service entry submitted")
    switch("service", "Sam Rivera")
    nav("service")
    frame.locator("article").filter(has_text="Practice service").locator(
        "button[value=Approved]"
    ).click()
    expect(frame.locator("main")).to_contain_text("Practice service")
    frame.locator('a[data-hub$="/service/summary"]').click()
    expect(frame.locator("h1")).to_have_text("Service totals")
    expect(frame.locator(".summary-table")).to_contain_text("Parker Example")
    switch("member", "Parker Example")
    shortcut("updates")
    frame.locator(".inbox-open").filter(has_text="Practice service").click()
    expect(frame.locator("main")).to_contain_text("Sam Rivera reviewed")
    print("Phone shortcuts, member service, officer approval, totals and inbox passed.")

    switch("president", "Jordan Ellis")
    frame.locator("#publish summary").click()
    editor = frame.locator("#publish form")
    editor.locator("input[name=title]").fill("Practice gathering")
    editor.locator("input[name=place]").fill("West lawn")
    editor.locator("input[name=starts]").fill(f"{date.today().year + 1}-06-05T14:00")
    editor.locator("select[name=attendance_category]").select_option("optional")
    editor.locator("select[name=frequency]").select_option("weekly")
    editor.locator("input[name=count]").fill("3")
    editor.get_by_text("Publish meeting", exact=True).click()
    expect(frame.locator("h1")).to_have_text("Practice gathering")
    frame.locator("#edit-event summary").click()
    edit = frame.locator("#edit-event form")
    edit.locator("input[name=place]").fill("South lawn")
    edit.locator("input[name=reason]").fill("Field reserved")
    edit.locator("button").click()
    expect(frame.locator("main")).to_contain_text("Field reserved")
    switch("member", "Parker Example")
    shortcut("calendar")
    expect(
        frame.locator(".eventrow").filter(has_text="Practice gathering")
    ).to_have_count(3)
    expect(frame.locator(".eventrow").filter(has_text="South lawn")).to_have_count(1)
    print("Recurring events and isolated edits passed.")

    switch("secretary", "Maya Chen")
    shortcut("qr-attendance")
    frame.locator('a[data-hub$="/meeting/1/qr"]').first.click()
    frame.locator("button[value=open]").click()
    frame.locator("#display-code").click()
    dialog = frame.get_by_role("dialog")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("separate practice session")
    expect(dialog).not_to_contain_text("Maya Chen")
    expect(dialog.locator("#room-code")).to_be_visible()
    frame.locator("#exit-room").click()
    frame.locator("#member-scan-link").click()
    expect(page.locator("#view-as")).to_have_value("member")
    expect(frame.locator("input[name=code]")).to_have_value(re.compile(r"[0-9A-F]{12}"))
    frame.get_by_text("Confirm check-in").click()
    expect(frame.locator("main")).to_contain_text("Present")
    switch("secretary", "Maya Chen")
    shortcut("qr-attendance")
    frame.locator('a[data-hub$="/meeting/1/qr"]').first.click()
    expect(frame.locator("#arrival-list")).to_contain_text("Parker Example")
    frame.locator("#close-check-in").click()
    expect(frame.locator("#close-check-in")).to_have_count(0)
    nav("attendance-roster")
    frame.locator("details.editor > summary").first.click()
    frame.locator("select[name=event]").first.select_option("4")
    frame.get_by_text("Open meeting roll").click()
    batch = frame.locator("#batch-roll")
    frame.locator("input[form=batch-roll][value=secretary]").check()
    batch.locator("select[name=value]").select_option("Present")
    batch.locator("input[name=reason]").fill("Manual review")
    batch.locator("button").click()
    expect(frame.locator("main")).to_contain_text("1 marked Present.")
    with page.expect_download() as download:
        frame.get_by_text("Export CSV").click()
    assert "Maya Chen" in download.value.path().read_text()
    switch("warning", "Jamie Park")
    for severity in ("Limit exceeded", "At the limit", "One absence left"):
        expect(frame.locator(".attendance-warning")).to_contain_text(severity)
    end(page)
    assert not any(path.endswith((".css", "/icons.svg")) for path in requested)
    print("Secretary and member QR, group roll, CSV export and warning account passed.")
    print("Switching views made no further stylesheet or icon requests.")


def shared_entry_points(context, url):
    """Open a share link in a fresh tab with no name or records from its sender."""
    sender = context.new_page()
    # Exercise the copy fallback without modifying a user's system clipboard.
    sender.add_init_script(
        "Object.defineProperty(navigator, 'clipboard', {value: undefined})"
    )
    sender.goto(url)
    sender.locator("#try-name").fill("Private Example")
    sender.locator("#try-start").select_option("attendance")
    sender.locator("#copy-try").click()
    expect(sender.locator("#share-try")).to_have_value(url + "#attendance")
    sender.locator("#try-start").select_option("committee")
    expect(sender.locator("#share-try")).to_be_hidden()
    sender.locator("#copy-try").click()
    expect(sender.locator("#share-try")).to_have_value(url + "#committee")
    sender.goto(url + "#secretary")
    expect(sender.locator("#try-start")).to_have_value("secretary")
    expect(sender.locator("#share-try")).to_be_hidden()
    sender.close()

    routes = [
        ("attendance", "warning", "My attendance"),
        ("secretary", "secretary", "Run check-in"),
        ("check-in", "member", "Confirm attendance"),
        ("events", "president", "Chapter calendar"),
        ("committee", "service", "Meeting obligations"),
        ("service", "service", "Service hours"),
        ("alumni", "alumni", "Alumni workspace"),
        ("unknown", "member", "This week"),
    ]
    for fragment, person, heading in routes:
        page = context.new_page()
        page.set_viewport_size({"width": 320, "height": 710})
        page.goto(url + "#" + fragment)
        blank(page)
        expect(page.locator("#try-start")).to_have_value(
            fragment if fragment != "unknown" else ""
        )
        assert page.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth"
        )
        page.locator("#try-name").fill("New Example")
        page.locator("#start-test").click()
        frame = page.frame_locator("iframe")
        expect(frame.locator("h1")).to_have_text(heading, timeout=45000)
        expect(page.locator("#view-as")).to_have_value(person)
        expect(frame.locator("body")).not_to_contain_text("Private Example")
        assert page.url == url
        if fragment == "attendance":
            expect(
                frame.locator(".attendance-warning article .absence-events")
            ).to_have_count(3)
            frame.locator(
                ".attendance-warning article .absence-events summary"
            ).first.click()
            expect(
                frame.locator(".attendance-warning article .absence-events a").first
            ).to_be_visible()
        elif fragment == "committee":
            report = frame.locator("#committee-7")
            expect(report).to_contain_text("Report overdue")
            report.locator("textarea").fill("Private roll example")
            report.get_by_text("Send report to Secretary").click()
            expect(report).to_contain_text("Delivered to Secretary")
            page.locator("#view-as").select_option("secretary")
            expect(frame.locator(".account")).to_contain_text("Maya Chen")
            frame.locator('.mobile-shortcuts a[data-hub$="/updates"]').click()
            notice = frame.locator(".inbox-open").filter(
                has_text="Review committee attendance"
            )
            expect(notice).not_to_contain_text("Private roll example")
            notice.click()
            expect(report).to_contain_text("Private roll example")
            report.get_by_text("Acknowledge receipt").click()
            expect(report).to_contain_text("Receipt acknowledged")
            page.locator("#view-as").select_option("service")
            expect(frame.locator(".account")).to_contain_text("Sam Rivera")
            frame.locator('.mobile-shortcuts a[data-hub$="/updates"]').click()
            expect(frame.locator("main")).to_contain_text(
                "Secretary acknowledged attendance"
            )
        elif fragment == "check-in":
            expect(frame.locator("input[name=code]")).to_have_value(
                re.compile("[0-9A-F]{12}")
            )
        elif fragment == "events":
            expect(frame.locator("#publish form")).to_be_visible()
        end(page)
        expect(page.locator("#try-start")).to_have_value("")
        page.close()
    print("Shared starts, warning details, committee submission and receipt passed.")


def check(context, origin):
    url = origin + "/try"
    requests = []
    context.on("request", lambda r: requests.append((r.method, r.url)))
    first = context.new_page()
    first.goto(url, wait_until="domcontentloaded")
    blank(first)
    member = start(first, "Rory Example")
    member.get_by_text("View event & RSVP").click()
    going = member.locator("button[value=Going]")
    going.click()
    expect(going).to_have_attribute("aria-pressed", "true")
    first.go_back()
    expect(member.locator("h1")).to_have_text("This week")
    first.go_forward()
    expect(going).to_have_attribute("aria-pressed", "true")

    second = context.new_page()
    second.goto(url)
    blank(second)
    other = start(second, "Quinn Example")
    other.get_by_text("View event & RSVP").click()
    expect(other.locator("button[value=Going]")).to_have_attribute(
        "aria-pressed", "false"
    )
    other.locator('nav a[data-hub$="/directory"]').click()
    expect(other.locator("main")).to_contain_text("Quinn Example")
    expect(other.locator("main")).not_to_contain_text("Rory Example")
    second.close()
    expect(going).to_have_attribute("aria-pressed", "true")
    print("Internal navigation and independent tabs passed.")

    first.goto("data:text/html,<title>Outside the Hub</title>")
    first.go_back(wait_until="domcontentloaded")
    blank(first)
    start(first, "Rory Example")
    first.reload(wait_until="domcontentloaded")
    blank(first)
    start(first, "Rory Example")
    end(first)
    first.go_back()
    blank(first)
    first.go_forward()
    blank(first)
    print("Leaving the site, reload, End test and history restoration passed.")

    operations(first)
    shared_entry_points(context, url)
    assert not context.cookies()
    for method, resource in requests:
        assert method == "GET"
        assert resource == url or resource.startswith((origin + "/static/", "data:"))
        assert not any(
            marker in unquote_plus(resource)
            for marker in (
                "Example",
                "Private volunteer",
                "Private roll",
                "Practice gathering",
                "West lawn",
                "Manual review",
                "Practice service",
            )
        )
    print("No test accounts or form data were sent to the server.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", nargs="?", default="http://127.0.0.1:4178")
    parser.add_argument(
        "--browser", choices=("chromium", "firefox", "webkit"), default="chromium"
    )
    parser.add_argument(
        "--executable", help="Path to a local Playwright browser executable"
    )
    options = parser.parse_args()
    target = urlsplit(options.origin.rstrip("/"))
    if (
        target.path
        or target.query
        or target.fragment
        or not target.hostname
        or not (
            target.scheme == "https"
            or (
                target.scheme == "http"
                and target.hostname in ("localhost", "127.0.0.1")
            )
        )
    ):
        parser.error("Use the Hub origin without a path.")
    with sync_playwright() as pw:
        launch_options = (
            {"ignore_default_args": ["--disable-back-forward-cache"]}
            if options.browser == "chromium"
            else {}
        )
        browser = getattr(pw, options.browser).launch(
            executable_path=options.executable, **launch_options
        )
        try:
            check(browser.new_context(), target.geturl())
        finally:
            browser.close()
