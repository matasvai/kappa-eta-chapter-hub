"""Run optional browser checks against the public test gate, with no chapter login."""

import argparse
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


def start(page, name):
    page.locator("#try-name").fill(name)
    page.locator("#start-test").click()
    frame = page.frame_locator("iframe")
    expect(frame.locator(".account")).to_contain_text(name, timeout=45000)
    return frame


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
    first.locator("#end-test").click()
    blank(first)
    first.go_back()
    blank(first)
    first.go_forward()
    blank(first)
    print("Leaving the site, reload, End test and history restoration passed.")

    assert not context.cookies()
    for method, resource in requests:
        assert method == "GET"
        assert resource == url or resource.startswith((origin + "/static/", "data:"))
        assert "Example" not in unquote_plus(resource)
    print("No test accounts or form data were sent to the server.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", nargs="?", default="http://127.0.0.1:4178")
    parser.add_argument(
        "--browser", choices=("chromium", "firefox", "webkit"), default="chromium"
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
        browser = getattr(pw, options.browser).launch(**launch_options)
        try:
            check(browser.new_context(), target.geturl())
        finally:
            browser.close()
