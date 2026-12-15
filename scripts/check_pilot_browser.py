"""Run the chapter pilot in separate browser profiles on disposable PostgreSQL.

Use python -m scripts.check_pilot_browser. This script has no hosted mode.
"""

import argparse
import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

from scripts.sandbox import isolated_postgres


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        # Calendar subscription URLs must never appear in the test evidence.
        pass


def sample_pdf():
    """One blank page with a complete cross-reference table for upload tests."""
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources <<>> >>",
    ]
    data = b"%PDF-1.4\n"
    table = "xref\n0 4\n0000000000 65535 f \n"
    for index, part in enumerate(parts, 1):
        table += f"{len(data):010d} 00000 n \n"
        data += f"{index} 0 obj\n".encode() + part + b"\nendobj\n"
    return (
        data
        + (
            table
            + f"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF\n"
        ).encode()
    )


def check_code(image, expected):
    from io import BytesIO

    from PIL import Image
    from zxingcpp import read_barcode

    # Decode the rendered pixels entirely in memory. Never save live codes.
    with Image.open(BytesIO(image.screenshot())) as picture:
        result = read_barcode(picture)
        if not result or result.text != expected:
            raise AssertionError(
                "The displayed QR code did not match the check-in link."
            )


def exercise(browser, origin, first, evidence, decode_qr):
    issues = []
    password = secrets.token_urlsafe(25)

    def new(width=1440, height=950):
        page = browser.new_context(
            viewport={"width": width, "height": height}
        ).new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda err: issues.append(str(err)[:80]))
        page.on(
            "response", lambda r: issues.append(r.status) if r.status >= 500 else None
        )
        return page

    def screen(page, label):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), (
            label
        )
        if evidence:
            page.screenshot(path=evidence / f"{label}.png")

    def open_page(page, path):
        response = page.goto(origin + path)
        assert response.ok, (path, response.status)

    def activate(page, link, email, name=None, heading="This week"):
        assert link.startswith(origin + "/activate#")
        page.goto(link)
        if name:
            page.locator("input[name=name]").fill(name)
        page.locator("input[name=email]").fill(email)
        page.locator("input[name=password]").fill(password)
        page.locator("input[name=confirm]").fill(password)
        page.locator("#activate button").click()
        expect(page.locator("h1")).to_have_text(heading)

    admin = new()
    activate(admin, first, "admin@example.test", "Alex Example")
    screen(admin, "setup")
    admin.get_by_text("Invite people").click()
    admin.get_by_text("Invite a roster").click()
    # Paste spreadsheet columns. A separate enrollment validates CSV upload.
    admin.locator("textarea[name=roster]").fill(
        "Name\tEmail\nPat Sample\tpat@example.test\nRobin Sample\trobin@example.test"
    )
    admin.locator("button[value=preview]").click()
    expect(admin.locator("main")).to_contain_text("2 new")
    screen(admin, "review")
    admin.locator("button[value=confirm]").click()
    member_link = admin.locator("#invite-1").input_value()
    secretary_link = admin.locator("#invite-2").input_value()
    member = new(390, 844)
    secretary = new(1280, 840)
    activate(member, member_link, "pat@example.test")
    activate(secretary, secretary_link, "robin@example.test")
    admin.get_by_text("Done", exact=True).click()
    admin.locator("#find-account").fill("robin")
    entry = admin.locator(".access-entry:visible")
    expect(entry).to_have_count(1)
    entry.locator("summary").first.click()
    entry.locator("select[name=role]").select_option("Secretary")
    entry.locator("button[value=role]").click()
    expect(admin.locator("main")).to_contain_text("Role changed")
    open_page(secretary, "/login")
    secretary.locator("input[name=email]").fill("robin@example.test")
    secretary.locator("input[name=password]").fill(password)
    secretary.locator("form button").click()
    expect(secretary.locator(".account")).to_contain_text("Secretary")
    print(
        "Administrator activation, roster preview, mobile enrollment and officer authorization passed."
    )

    open_page(admin, "/")
    admin.locator("#publish summary").click()
    publish = admin.locator("#publish form")
    publish.locator("input[name=title]").fill("Chapter meeting")
    publish.locator("input[name=place]").fill("North wing")
    tomorrow = (
        datetime.now(ZoneInfo("America/New_York")) + timedelta(days=1)
    ).strftime("%Y-%m-%dT19:00")
    publish.locator("input[name=starts]").fill(tomorrow)
    publish.locator("select[name=frequency]").select_option("weekly")
    publish.locator("input[name=count]").fill("3")
    category = publish.locator("select[name=attendance_category]")
    category.select_option("committee")
    tools = publish.locator(".assignment-tools")
    expect(tools).to_be_visible()
    tools.locator("input").fill("Pat Sample")
    tools.get_by_text("Select shown").click()
    tools.locator("input").fill("Secretary")
    tools.get_by_text("Select shown").click()
    expect(tools.locator("[role=status]")).to_contain_text("2 selected · 1 shown")
    tools.get_by_text("Clear shown").click()
    expect(tools.locator("[role=status]")).to_contain_text("1 selected · 1 shown")
    category.select_option("chapter")
    expect(tools).to_be_hidden()
    screen(admin, "publish")
    publish.get_by_text("Publish meeting", exact=True).click()
    expect(admin.locator("h1")).to_have_text("Chapter meeting")
    open_page(member, "/")
    member.get_by_text("View event & RSVP").click()
    member.locator("button[value=Going]").click()
    expect(member.locator("button[value=Going]")).to_have_attribute(
        "aria-pressed", "true"
    )
    admin.locator("#edit-event summary").click()
    edit = admin.locator("#edit-event form")
    edit.locator("input[name=place]").fill("West hall")
    edit.locator("input[name=starts]").fill(tomorrow[:11] + "20:00")
    edit.locator("input[name=reason]").fill("Room change")
    edit.locator("button").click()
    expect(admin.locator("main")).to_contain_text("Room change")
    open_page(member, "/updates")
    screen(member, "phone-inbox")
    member.locator(".inbox-open").filter(has_text="Event updated").click()
    expect(member.locator("main")).to_contain_text("Your previous response")
    screen(member, "phone-change")
    member.locator("button[value=Going]").click()
    expect(member.locator("main")).not_to_contain_text("Your previous response")
    open_page(secretary, "/meeting/1")
    expect(secretary.locator("main")).to_contain_text("1 going")
    print("Recurring schedule, RSVP, event edit, inbox and reconfirmation passed.")

    secretary.get_by_text("Run QR check-in").click()
    secretary.locator("button[value=open]").click()
    scan = secretary.locator("#member-scan-link").get_attribute("href")
    secretary.locator("#display-code").click()
    projection = secretary.get_by_role("dialog")
    expect(projection).to_be_visible()
    expect(projection).not_to_contain_text("Robin Sample")
    expect(projection.locator("#minutes-left")).to_have_text(re.compile(r"\d+:\d\d"))
    if decode_qr:
        for selector in [".qr-image", "#room-code"]:
            if selector == ".qr-image":
                secretary.locator("#exit-room").click()
            else:
                secretary.locator("#display-code").click()
            check_code(secretary.locator(selector), urljoin(origin, scan))
        print(
            "The regular and room display codes both decoded to the private check-in URL."
        )
    member2 = new(375, 812)
    member2.goto(urljoin(origin, scan))
    member2.locator("input[name=email]").fill("pat@example.test")
    member2.locator("input[name=password]").fill(password)
    member2.locator("form button").click()
    code = member2.locator("input[name=code]")
    expect(code).to_have_value(re.compile(r"[A-F0-9]{12}"))
    member2.get_by_text("Confirm check-in").click()
    expect(member2.locator("main")).to_contain_text("Present")
    expect(projection.locator("#room-arrivals")).to_have_text("1", timeout=18000)
    expect(projection).not_to_contain_text("Pat Sample")
    remote = secretary.context.new_page()
    open_page(remote, "/meeting/1/qr")
    expect(remote.locator("#arrival-list")).to_contain_text("Pat Sample")
    remote.locator("#close-check-in").click()
    await_closed = projection.locator("#room-closed")
    expect(await_closed).to_be_visible(timeout=18000)
    expect(projection.locator("#room-code")).to_be_hidden()
    expect(projection).not_to_contain_text("Pat Sample")
    screen(secretary, "room-closed")
    secretary.locator("#exit-room").click()
    expect(secretary.locator("#display-code")).to_have_count(0)
    remote.close()
    print("Live count, private room display and remote closure passed.")
    secretary.set_viewport_size({"width": 375, "height": 812})
    open_page(secretary, "/attendance-roster?event=1")
    secretary.locator("tr").filter(has_text="Pat Sample").get_by_text(
        "Correct mark"
    ).click()
    person = secretary.locator("#manual-mark form")
    expect(person).to_be_visible()
    expect(person.locator("select[name=person] option:checked")).to_contain_text(
        "Pat Sample · Present"
    )
    expect(person.locator("input[name=previous]")).to_have_value("Present")
    screen(secretary, "secretary-correction")
    person.locator("select[name=value]").select_option("Late")
    person.locator("input[name=reason]").fill("Arrived after roll call")
    person.locator("button").click()
    expect(secretary.locator("h1")).to_have_text("Attendance roster")
    expect(secretary.locator("tr").filter(has_text="Pat Sample")).to_contain_text(
        "Late"
    )
    member.reload()
    expect(member.locator("main")).to_contain_text("Arrived after roll call")
    member2.reload()
    expect(member2.locator("main")).to_contain_text("Late")
    open_page(secretary, "/attendance-roster?event=1")
    screen(secretary, "secretary-roll")
    with secretary.expect_download() as item:
        secretary.get_by_text("Export CSV").click()
    csv = item.value.path().read_text()
    assert (
        "Pat Sample" in csv and "Late" in csv and "Arrived after roll call" not in csv
    )
    print(
        "QR through a new sign-in, Secretary correction, second device and private CSV passed."
    )

    open_page(member, "/settings/calendar")
    member.locator("input[name=consent]").check()
    member.locator("button[value=create]").click()
    link = member.locator("#feed-url").input_value()
    assert link.startswith(origin + "/calendar/subscribe.ics?key=")
    result = new().request.get(link)
    assert (
        result.ok and "West hall" in result.text() and "Pat Sample" not in result.text()
    )
    member.locator(".editor summary").click()
    member.locator("button[value=revoke]").click()
    assert member.request.get(link).status == 404
    screen(member, "phone-calendar-sync")
    print("Private feed creation, read without cookies and revocation passed.")
    open_page(secretary, "/minutes?event=1")
    pdf = sample_pdf()
    secretary.locator("input[name=pdf]").set_input_files(
        {"name": "meeting.pdf", "mimeType": "application/pdf", "buffer": pdf}
    )
    secretary.locator("textarea[name=body]").fill("Private draft of chapter minutes")
    secretary.locator("button[value=Draft]").click()
    expect(secretary.locator("main")).to_contain_text("Draft saved")
    open_page(member, "/minutes?event=1")
    expect(member.locator("main")).not_to_contain_text("Private draft")
    expect(member.get_by_text("Download meeting.pdf")).to_have_count(0)
    secretary.locator("textarea[name=body]").fill("Minutes approved by the chapter")
    secretary.locator("button[value=Published]").click()
    expect(secretary.locator("main")).to_contain_text("Minutes published")
    open_page(member, "/updates")
    member.locator(".inbox-open").filter(has_text="Minutes published").click()
    expect(member.locator("main")).to_contain_text("Minutes approved by the chapter")
    with member.expect_download() as download:
        member.get_by_text("Download meeting.pdf").first.click()
    assert download.value.path().read_bytes() == pdf
    screen(member, "member-minutes")
    print("Draft privacy, member publication, inbox and exact PDF download passed.")

    open_page(admin, "/settings/access/import")
    admin.locator("input#roster-file").set_input_files(
        {
            "name": "alumni.csv",
            "mimeType": "text/csv",
            "buffer": b"Name,Email\r\nMorgan Example,morgan@example.test\r\n",
        }
    )
    expect(admin.locator("textarea[name=roster]")).to_have_value(
        re.compile("Morgan Example")
    )
    admin.locator("select[name=role]").select_option("Alumni")
    admin.locator("button[value=preview]").click()
    expect(admin.locator("main")).to_contain_text("1 new")
    admin.locator("button[value=confirm]").click()
    alumni = new(390, 844)
    activate(
        alumni,
        admin.locator("#invite-1").input_value(),
        "morgan@example.test",
        heading="Alumni workspace",
    )
    alumni.locator("input[value=mentoring]").check()
    alumni.get_by_text("Save interests").click()
    expect(alumni.locator("main")).to_contain_text("Your interests are saved")
    open_page(secretary, "/publications")
    for kind, audience, subject in [
        ("newsletter", "public", "December update"),
        ("event", "alumni", "Alumni mentoring dinner"),
        ("event", "public", "Campus volunteer day"),
    ]:
        panel = secretary.locator("details").filter(
            has=secretary.locator(f"input[name=kind][value={kind}]")
        )
        panel.locator("summary").click()
        form = panel.locator("form")
        form.locator("select[name=audience]").select_option(audience)
        form.locator("input[name=title]").fill(subject)
        if kind == "event":
            form.locator("input[name=starts]").fill(tomorrow)
            form.locator("input[name=place]").fill("Student center")
        form.locator("textarea[name=body]").fill(
            "Example text for the selected audience"
        )
        expect(form.locator(".publication-preview")).to_contain_text(subject)
        form.locator("input[name=confirmed]").check()
        form.locator("textarea[name=body]").fill(
            "Final wording for the selected audience"
        )
        expect(form.locator("input[name=confirmed]")).not_to_be_checked()
        form.locator("input[name=confirmed]").check()
        if audience == "alumni":
            screen(secretary, "phone-publication-preview")
        form.locator("button").click()
        expect(secretary.locator(".community-published-item").first).to_contain_text(
            subject
        )
    alumni.reload()
    alumni.locator("article").filter(has_text="Alumni mentoring dinner").locator(
        "select"
    ).select_option("Going")
    alumni.locator("article").filter(has_text="Alumni mentoring dinner").get_by_text(
        "Save RSVP"
    ).click()
    expect(alumni.locator("main")).to_contain_text("Your RSVP is saved")
    secretary.reload()
    dinner = secretary.locator(".community-published-item").filter(
        has_text="Alumni mentoring dinner"
    )
    dinner.get_by_text("Alumni RSVPs").click()
    expect(dinner).to_contain_text("Morgan Example")
    expect(dinner.locator("[data-public-link]")).to_have_count(0)
    public = new(390, 844)
    public_item = secretary.locator(".community-published-item").filter(
        has_text="Campus volunteer day"
    )
    public_link = public_item.locator("[data-public-link]").get_attribute(
        "data-public-link"
    )
    assert public_link.startswith(origin + "/public?month=")
    public.goto(public_link)
    expect(public.locator("article:target")).to_contain_text("Campus volunteer day")
    expect(public.locator("main")).to_contain_text("December update")
    for hidden in [
        "Morgan Example",
        "Alumni mentoring dinner",
        "Minutes approved by the chapter",
        "West hall",
    ]:
        expect(public.locator("main")).not_to_contain_text(hidden)
    screen(public, "public-event")
    public_item.get_by_text("Withdraw publication").click()
    public_item.get_by_text("Confirm withdrawal").click()
    expect(secretary.locator("main")).to_contain_text("Publication withdrawn")
    public.reload()
    expect(public.locator("main")).not_to_contain_text("Campus volunteer day")
    print(
        "Alumni CSV, enrollment, mentoring, RSVP, officer previews, public links and withdrawal passed."
    )
    open_page(admin, "/settings")
    admin.get_by_text("MoneyMinder link", exact=True).click()
    form = admin.locator("#moneyminder-link form").first
    demo_link = "https://app.moneyminder.com/example-form"
    form.locator("input[name=url]").fill(demo_link)
    form.locator("input[name=confirm]").check()
    form.locator("button").click()
    expect(admin.locator("main")).to_contain_text("MoneyMinder link saved")
    open_page(member, "/budget")
    expect(member.get_by_text("Open MoneyMinder")).to_have_attribute("href", demo_link)
    expect(member.locator("#moneyminder-link")).to_have_count(0)
    admin.get_by_text("Remove link", exact=True).click()
    admin.get_by_text("Confirm removal").click()
    expect(admin.locator("main")).to_contain_text("MoneyMinder link removed")
    member.reload()
    expect(member.locator("main")).to_contain_text("Coming soon")
    open_page(member, "/settings")
    member.locator("#other-sessions summary").click()
    member.get_by_text("Sign out of other sessions").click()
    expect(member.locator("main")).to_contain_text("Signed out of other sessions")
    open_page(member2, "/settings")
    expect(member2.locator("h1")).to_have_text("Sign in")
    open_page(admin, "/calendar#publish")
    expect(admin.locator("#publish form")).to_be_visible()
    print(
        "Administrator-only MoneyMinder setup and removal, sign out elsewhere and calendar deep link passed."
    )
    assert not issues, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser", choices=["chromium", "webkit", "firefox"], default="chromium"
    )
    parser.add_argument(
        "--decode-qr",
        action="store_true",
        help="Decode displayed QR images with Pillow and zxing-cpp.",
    )
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if args.evidence:
        args.evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.environ["PORT"] = "0"
    with isolated_postgres(), TemporaryDirectory(prefix="chapter-browser-") as temp:
        from app import app
        from manage import issue_link

        server = make_server(
            "127.0.0.1", 0, app, threaded=True, request_handler=QuietHandler
        )
        origin = f"http://127.0.0.1:{server.server_port}"
        app.config["HUB_ORIGIN"] = os.environ["HUB_ORIGIN"] = origin
        first = Path(temp) / "setup.txt"
        issue_link(first)
        link = next(
            line for line in first.read_text().splitlines() if line.startswith(origin)
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser = getattr(pw, args.browser).launch(
                    executable_path=args.executable
                )
                try:
                    exercise(browser, origin, link, args.evidence, args.decode_qr)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
