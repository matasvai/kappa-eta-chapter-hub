"""Run the chapter absence warning walkthrough with isolated demo data."""

import argparse
import json
import os
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]


def switch(page, person):
    page.locator(".account summary").click()
    page.locator(f'.account button[value="{person}"]').click()


def change_mark(page, url, mark):
    page.goto(url)
    record = page.locator("details.roster").filter(has_text="Alex Morgan")
    record.locator("summary").click()
    record.get_by_label("Attendance mark").select_option(mark)
    record.get_by_label("Reason").fill("Browser verification with fictional records.")
    record.get_by_role("button", name="Save mark").click()
    expect(page.get_by_text("Attendance saved.", exact=True)).to_be_visible()


def check_warning(page, url, stage):
    page.goto(url)
    warning = page.locator(".attendance-warning")
    expect(
        warning.get_by_text(f"{stage} · Chapter meetings", exact=True)
    ).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def run(url, output, webkit_path):
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        chromium = pw.chromium.launch()
        webkit = pw.webkit.launch(executable_path=webkit_path)
        desk = chromium.new_page(viewport={"width": 1360, "height": 900})
        member = webkit.new_page(**pw.devices["iPhone 13"])
        secretary = webkit.new_page(**pw.devices["iPhone 13"])
        errors = []
        for page in (desk, member, secretary):
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url)

        switch(desk, "jordan")
        switch(secretary, "maya")
        member.get_by_role("button", name="Menu").click()
        member.get_by_role("link", name="My attendance", exact=True).click()
        expect(member.get_by_role("heading", name="My attendance")).to_be_visible()
        expect(member.locator(".attendance-warning")).to_have_count(0)

        meetings = []
        now = datetime.now(ZoneInfo("America/New_York"))
        for i, stage in enumerate(
            ("One absence left", "At the limit", "Limit exceeded")
        ):
            desk.goto(url + "/calendar")
            desk.locator("#publish summary").click()
            form = desk.locator("#publish form")
            form.get_by_label("Meeting name").fill(f"Attendance test meeting {i + 1}")
            form.get_by_label("Location", exact=True).fill("Chapter room")
            form.locator('input[name="starts"]').fill(
                (now - timedelta(minutes=4 - i)).strftime("%Y-%m-%dT%H:%M")
            )
            form.locator('[name="attendance_category"]').select_option("chapter")
            form.get_by_role("button", name="Publish meeting").click()
            expect(desk.get_by_role("heading", level=1)).to_have_text(
                f"Attendance test meeting {i + 1}"
            )
            meetings.append(desk.url)
            change_mark(secretary, desk.url, "Absent")
            check_warning(member, url + "/attendance", stage)
            check_warning(member, url + "/", stage)

        for width in (320, 390):
            member.set_viewport_size({"width": width, "height": 844})
            check_warning(member, url + "/attendance", "Limit exceeded")
            expect(
                member.get_by_text("3 unexcused absences recorded.", exact=False)
            ).to_be_visible()
            assert member.evaluate("document.documentElement.clientWidth") == width
            warning = member.locator(".attendance-warning")
            warning.get_by_text("Show counted events").click()
            for index in range(3):
                expect(
                    warning.get_by_role(
                        "link", name=f"Attendance test meeting {index + 1}"
                    )
                ).to_be_visible()
            warning.get_by_text("Show counted events").click()
            warning.screenshot(path=str(output / f"warning-{width}.png"))
        switch(desk, "sam")
        desk.goto(url + "/attendance")
        expect(desk.locator(".attendance-warning")).to_have_count(0)
        switch(desk, "alex")
        check_warning(desk, url + "/attendance", "Limit exceeded")
        for index, meeting in enumerate(meetings):
            change_mark(secretary, meeting, "Present")
            if index < 2:
                check_warning(
                    member,
                    url + "/attendance",
                    ("At the limit", "One absence left")[index],
                )
        for path in ("/attendance", "/"):
            member.goto(url + path)
            expect(member.locator(".attendance-warning")).to_have_count(0)

        assert not errors, errors
        results = {
            "run_at": now.isoformat(),
            "store": "isolated fictional SQLite database",
            "desktop": f"Chromium {chromium.version} at 1360x900",
            "phone": f"iPhone 13 emulation using WebKit {webkit.version}",
            "phone_widths_css_px": [320, 390],
            "passed": [
                "Member opened My attendance from the mobile menu.",
                "President published three chapter meetings. Secretary recorded each mark on a phone.",
                "Member saw one absence left, at limit, and exceeded on both This week and My attendance.",
                "Warning and page fit at 320 and 390 CSS pixels.",
                "Another member saw no private warnings.",
                "All three recorded corrections recalculated the warning until it cleared on both views.",
            ],
            "browser_errors": errors,
        }
        (output / "mobile-warning-results.json").write_text(
            json.dumps(results, indent=2) + "\n"
        )
        print(json.dumps(results, indent=2))
        webkit.close()
        chromium.close()


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--webkit-executable")
    args.add_argument("--output", type=Path, default=ROOT / "evidence" / "attendance")
    options = args.parse_args()
    with tempfile.TemporaryDirectory() as data:
        os.environ["HUB_DATA"] = data
        sys.path.insert(0, str(ROOT))
        from app import app

        server = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            run(
                f"http://127.0.0.1:{server.server_port}",
                options.output,
                options.webkit_executable,
            )
        finally:
            server.shutdown()
