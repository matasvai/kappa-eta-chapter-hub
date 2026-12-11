"""Smoke-test a built Pages site with Playwright in a fresh browser profile."""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def verify(url, screenshot=None, engine="chromium"):
    with sync_playwright() as playwright:
        browser = getattr(playwright, engine).launch()
        page = browser.new_page(viewport={"width": 1360, "height": 900})
        page.set_default_timeout(60000)
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.on(
            "response",
            lambda r: (
                failures.append(f"{r.status}: {r.url}")
                if r.status >= 400 and r.url.startswith(url)
                else None
            ),
        )
        page.goto(url)
        hub = page.frame_locator("iframe").first
        expect(hub.get_by_role("heading", level=1, name="This week")).to_be_visible(
            timeout=120000
        )
        if screenshot:
            page.screenshot(path=screenshot)
        hub.get_by_role("link", name="Voting", exact=True).click()
        question = "Which service project should the chapter organize next?"
        motion = hub.locator("section.panel").filter(
            has=hub.get_by_role("heading", name=question)
        )
        motion.get_by_label("Beach cleanup").check()
        motion.get_by_role("button", name="Cast vote").click()
        expect(motion.get_by_role("button", name="Update vote")).to_be_visible()
        page.reload()
        expect(motion.get_by_label("Beach cleanup")).to_be_checked(timeout=120000)

        def switch_to(person):
            hub.locator(".account summary").click()
            hub.get_by_role("button", name=person).click()

        switch_to("Jordan Ellis")
        motion.get_by_text("Close voting", exact=True).click()
        motion.get_by_role("button", name="Close and show results").click()
        expect(motion.get_by_text("Final results · 1 vote", exact=True)).to_be_visible()
        motion.get_by_role("link", name="Assign follow-up").click()
        form = hub.locator("#new-task")
        form.get_by_label("Task name").fill("Reserve supplies for the service project")
        form.get_by_label("Assigned officer").select_option("maya")
        form.get_by_role("button", name="Create task").click()
        expect(hub.get_by_text("Officer task saved.")).to_be_visible()
        switch_to("Maya Chen")
        task = hub.locator("article").filter(
            has_text="Reserve supplies for the service project"
        )
        task.get_by_text("Update or hand off").click()
        task.get_by_label("Assigned officer").select_option("riley")
        task.get_by_label("Update or handoff note").fill("Equipment list is ready.")
        task.get_by_role("button", name="Save update").click()
        expect(hub.get_by_text("Officer task updated.")).to_be_visible()
        switch_to("Riley Brooks")
        task.get_by_text("Task history").click()
        expect(
            task.get_by_role("list").get_by_text("Equipment list is ready.")
        ).to_be_visible()
        task.get_by_role("link", name="Chapter decision").click()
        expect(motion.get_by_text("Final results · 1 vote", exact=True)).to_be_visible()
        assert not failures, failures
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--engine", choices=("chromium", "webkit"), default="chromium")
    args = parser.parse_args()
    verify(args.url, args.screenshot, args.engine)
    print(
        f"Passed {args.engine} Pages vote, reload, close, assign, handoff and decision link."
    )
