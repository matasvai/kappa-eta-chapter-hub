"""Package only the shared workspace and offline sample data for /try."""

import hashlib
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
CDN = "https://cdn.jsdelivr.net/pyodide/v0.29.3/full/"
CORE = {
    "pyodide.js": "718d40f1c015dd25ec724cc8fc4e2325d6a45a92ae225121ff6953f224a16f72",
    "pyodide-lock.json": "3256ffc76388de0e37f4b34d42ab484268d1afc675179ff97b2a5bb14f84ccac",
    "pyodide.asm.js": "1263f02b5b26099b96112378156f242dd98b39a8201ba7765e5fe3d455c5ce91",
    "pyodide.asm.wasm": "e2f4ee75b325e35eb31bfb8c613d4dd5098f5502c156a97847686875b5025480",
    "python_stdlib.zip": "4298b6ee445cb724c3973437da47789752b9e6ff4e26619026b283ec801fc46b",
}
RUNTIME_LICENSES = {
    "Pyodide-LICENSE.txt": (
        "https://raw.githubusercontent.com/pyodide/pyodide/0.29.3/LICENSE",
        "1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5",
    ),
    "CPython-LICENSE.txt": (
        "https://raw.githubusercontent.com/python/cpython/v3.13.2/LICENSE",
        "78b12c3a81360b357002334f0e70ea0e92eebf7a9b358805c03c48484945f3bb",
    ),
}
WHEELS = {
    "flask": (
        "3.1.3",
        "f4bcbefc124291925f1a26446da31a5178f9483862233b23c0c96a20701f670c",
    ),
    "werkzeug": (
        "3.1.9",
        "6392e50c78460ba618e5b21f08a71f59c99ce99cdc6cf6e3dd7e6ccca8754fab",
    ),
    "jinja2": (
        "3.1.6",
        "85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67",
    ),
    "itsdangerous": (
        "2.2.0",
        "c6242fc49e35958c8b15141343aa660db5fc54d4f13a1db01a3f5891b98700ef",
    ),
    "blinker": (
        "1.9.0",
        "ba0efaa9080b619ff2f3459d1d500c57bddea4a6b424b60a91141db6fd2f08bc",
    ),
    "click": (
        "8.5.1",
        "8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37",
    ),
    "qrcode": (
        "8.2",
        "16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f",
    ),
}
APP_FILES = (
    "chapter_workspace.py",
    "chapter_events.py",
    "chapter_service.py",
    "chapter_exports.py",
    "chapter_updates.py",
    "officers.py",
    "transitions.py",
    "chapter_minutes.py",
    "chapter_ballots.py",
    "chapter_dues.py",
    "chapter_board.py",
    "chapter_calendar.py",
    "chapter_requests.py",
    "attendance_policy.py",
    "bylaw_agenda.py",
    "chapter_settings.py",
    "chapter_roster.py",
    "chapter_qr.py",
    "chapter_community.py",
    "tryout/guest.py",
    "tryout/sample.py",
)
TEMPLATES = (
    "alumni_workspace",
    "appearance_script",
    "arrival_rows",
    "attendance_classification",
    "attendance_guidance",
    "attendance_roster",
    "ballots",
    "base",
    "board",
    "budget",
    "bylaw_agenda",
    "components",
    "dues",
    "hub",
    "event_forms",
    "updates",
    "minutes",
    "officers",
    "problem",
    "public_site",
    "publications",
    "qr_attendance",
    "requests",
    "settings",
    "service_summary",
    "transitions",
)
CACHE = ROOT / ".tryout-cache"
DEST = ROOT / "public" / "static" / "tryout-runtime" / "0.29.3"


def pinned(url, digest):
    path = CACHE / digest
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return path
    with urlopen(url, timeout=75) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA256 for {url}")
    path.write_bytes(data)
    return path


def fetch_wheel(package):
    name, (version, digest) = package
    cached = CACHE / digest
    if cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == digest:
        return cached
    with urlopen(
        f"https://pypi.org/pypi/{name}/{version}/json", timeout=30
    ) as response:
        files = json.load(response)["urls"]
    wheel = next(
        item
        for item in files
        if item["filename"].endswith("none-any.whl")
        and item["digests"]["sha256"] == digest
    )
    return pinned(wheel["url"], digest)


def workspace_schema():
    # Copy the workflow tables from the initial migration. Never ship live
    # account, password, session, access-control or database connection code.
    migration = (ROOT / "supabase/migrations/20261213170515_hub_beta.sql").read_text()
    tables = migration[
        migration.index("create table events (") : migration.index(
            "-- Only the server role"
        )
    ]
    operations = (
        ROOT / "supabase/migrations/20261215193822_chapter_operations.sql"
    ).read_text()
    tables += operations[
        operations.index("-- Shared chapter tables") : operations.index(
            "-- Hosted calendar subscriptions"
        )
    ]
    tables = (
        tables.replace("bigint generated always as identity", "integer")
        .replace("integer generated always as identity", "integer")
        .replace("bytea", "blob")
        .replace("octet_length(data)", "length(data)")
    )
    return (
        """pragma foreign_keys=on;
      create table accounts (
          id text primary key, name text not null, role text not null,
          active integer default 1, activated_at text default 'sample',
          reminder_minutes integer not null default 30);
    """
        + tables
    )


def dependencies():
    DEST.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(exist_ok=True)

    def save(item):
        name, digest = item
        src = pinned(CDN + name, digest)
        dest = DEST / name
        if (
            not dest.is_file()
            or hashlib.sha256(dest.read_bytes()).hexdigest() != digest
        ):
            shutil.copyfile(src, dest)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(save, CORE.items()))
        for name, (url, digest) in RUNTIME_LICENSES.items():
            shutil.copyfile(pinned(url, digest), DEST / name)
        lock = json.loads((DEST / "pyodide-lock.json").read_bytes())["packages"]
        needed = {}

        def include(name):
            package = lock[name]
            if package["file_name"] not in needed:
                needed[package["file_name"]] = package["sha256"]
                for dependency in package["depends"]:
                    include(dependency)

        for name in ("sqlite3", "markupsafe", "tzdata", "ssl", "hashlib"):
            include(name)
        list(pool.map(save, needed.items()))
        return list(pool.map(fetch_wheel, WHEELS.items()))


def workspace_template(name):
    """Keep each sample screen styled even when the previous frame is discarded.

    A rapid transition between srcdoc frames can cancel a shared stylesheet
    revalidation in Firefox. Pack the trusted CSS and symbol set into the
    offline templates. Hosted chapter pages still use their normal assets.
    """
    source = (ROOT / "templates" / f"{name}.html").read_text()
    assets = ROOT / "public" / "static"
    for sheet in ("hub.css", "beta.css", "operations.css", "community.css"):
        tag = f'<link rel="stylesheet" href="/static/{sheet}">'
        if tag in source:
            css = (
                (assets / sheet)
                .read_text()
                .replace('url("./fonts/', 'url("/static/fonts/')
            )
            if "</style" in css.lower() or "{% endraw" in css:
                raise ValueError(f"Cannot inline {sheet}")
            source = source.replace(
                tag,
                f'<style data-sheet="{sheet}">'
                + "{% raw %}"
                + css
                + "{% endraw %}</style>",
            )
    if 'rel="stylesheet"' in source:
        raise ValueError(f"Unbundled sample stylesheet in {name}")
    if name in ("base", "public_site"):
        sprite = (assets / "icons.svg").read_text()
        sprite = sprite.replace('<symbol id="', '<symbol id="sample-icon-')
        sprite = sprite.replace(
            "<svg ",
            '<svg width="0" height="0" aria-hidden="true" style="position:absolute" ',
            1,
        )
        source = re.sub(r"<body[^>]*>", lambda m: m.group() + sprite, source, count=1)
    if name == "components":
        source = source.replace("/static/icons.svg#", "#sample-icon-")
    return source.encode()


def build():
    wheels = dependencies()
    staging = CACHE / "workspace.zip"
    with ZipFile(staging, "w", compression=ZIP_DEFLATED) as archive:

        def store(name, data):
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)

        for name in APP_FILES:
            store(f"hub/{name}", (ROOT / name).read_bytes())
        for name in TEMPLATES:
            store(
                f"hub/templates/{name}.html",
                workspace_template(name),
            )
        store("hub/tryout/__init__.py", b"")
        store("hub/tryout/schema.sql", workspace_schema())
        for content in wheels:
            with ZipFile(content) as wheel:
                for name in wheel.namelist():
                    if not name.endswith("/"):
                        store(f"vendor/{name}", wheel.read(name))
    staging.replace(DEST.parent / "workspace.zip")
    print("Prepared the temporary Chapter Hub workspace.")


if __name__ == "__main__":
    build()
