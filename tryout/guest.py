"""Run the shared chapter routes inside one dedicated browser worker.

The Flask client here dispatches directly to local Python functions. No network,
hosted login, external database driver or persistent browser store is involved.
"""

import json
import re
import secrets
import sqlite3
from base64 import b64decode, b64encode
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from flask import Flask, abort, g, redirect, request, session
from werkzeug.datastructures import MultiDict
from werkzeug.local import LocalProxy

from chapter_minutes import PDF_LIMIT
from chapter_qr import WINDOW
from chapter_workspace import register_workspace
from tryout.sample import PERSONAS, seed

HERE = Path(__file__).resolve().parent


def query(statement):
    """Translate the small set of PostgreSQL expressions used by chapter views."""
    adapted = statement.replace(
        "extract(epoch from (e.starts::timestamp - %s::timestamp))",
        "unixepoch(e.starts) - unixepoch(%s)",
    ).replace(
        "r.ended::timestamptz + interval '48 hours' < now()",
        "julianday(r.ended) + 2 < julianday('now')",
    )
    return re.sub(r"%s(?:::(?:text|integer))?", "?", adapted)


class Cursor(sqlite3.Cursor):
    def executemany(self, statement, rows):
        return super().executemany(query(statement), rows)


class Chapter(sqlite3.Connection):
    def execute(self, statement, params=()):
        return super().execute(query(statement), params)

    def cursor(self):
        return super().cursor(factory=Cursor)

    def transaction(self):
        return self


def build_chapter(name, nonce, origin, schema=None):
    name = " ".join(name.split())
    if not 1 <= len(name) <= 60 or not any(c.isalnum() for c in name):
        raise ValueError("Enter your name or a nickname.")
    profiles = {"member": (name, "Member"), **PERSONAS}
    con = sqlite3.connect(":memory:", factory=Chapter)
    con.row_factory = lambda cur, row: {
        desc[0]: value for desc, value in zip(cur.description, row, strict=True)
    }
    con.executescript(schema or (HERE / "schema.sql").read_text())
    seed(con, profiles)
    app = Flask(
        __name__, static_folder=None, template_folder=str(HERE.parent / "templates")
    )
    app.config.update(
        TESTING=True,
        SECRET_KEY=secrets.token_urlsafe(32),
        HUB_ORIGIN=origin,
        MAX_CONTENT_LENGTH=64000,
    )

    @app.before_request
    def identify_sample():
        g.tryout = True
        g.script_nonce = nonce
        g.admin = False
        g.accounts = profiles
        g.person = request.headers.get("X-Sample-Person", "member")
        g.people = {key: p for key, p in profiles.items() if p[1] != "Alumni"}
        g.officers = {key: p for key, p in g.people.items() if p[1] != "Member"}
        if g.person not in profiles:
            g.person = "member"
            g.role = "Member"
            abort(403)
        g.role = profiles[g.person][1]
        g.reminder = con.execute(
            "select reminder_minutes from accounts where id=?", (g.person,)
        ).fetchone()["reminder_minutes"]
        session.setdefault("csrf", secrets.token_urlsafe(24))
        if g.role == "Alumni" and request.endpoint not in (
            "alumni_workspace",
            "settings",
            "public_site",
            "public_calendar_download",
        ):
            if request.endpoint == "home":
                return redirect("/alumni")
            abort(403)

    @app.post("/practice-check-in")
    def practice():
        code = secrets.token_hex(6).upper()
        con.execute(
            "insert or replace into qr_windows values(1,?,?)",
            (code, (datetime.now(UTC) + WINDOW).isoformat()),
        )
        return redirect("/meeting/1/qr-check-in#code=" + code)

    @app.after_request
    def finish(response):
        if response.status_code < 400:
            con.commit()
        else:
            con.rollback()
        return response

    register_workspace(
        app,
        lambda: con,
        LocalProxy(lambda: g.people),
        LocalProxy(lambda: g.officers),
        sqlite3.IntegrityError,
    )
    return app


def start(name, nonce, origin):
    """The closure, its client and the single database all die with the worker."""
    client = build_chapter(name, nonce, origin).test_client()

    def dispatch(packet):
        data = json.loads(packet)
        path = data["path"]
        url = urlsplit(path)
        method = data["method"]
        if (
            method not in ("GET", "POST")
            or url.scheme
            or url.netloc
            or not path.startswith("/")
            or path.startswith("//")
        ):
            raise ValueError("Invalid page.")
        fields = MultiDict(parse_qsl(data["body"], keep_blank_values=True))
        if upload := data.get("pdf"):
            content = (
                b"x" * (PDF_LIMIT + 1)
                if upload["oversize"]
                else b64decode(upload["content"], validate=True)
            )
            fields.add("pdf", (BytesIO(content), upload["name"], "application/pdf"))
        response = client.open(
            path,
            method=method,
            data=fields if method == "POST" else None,
            headers={"X-Sample-Person": data["person"]},
        )
        return json.dumps(
            {
                "status": response.status_code,
                "type": response.mimetype,
                "location": response.headers.get("Location"),
                "filename": response.headers.get("Content-Disposition", ""),
                "body": b64encode(response.data).decode("ascii")
                if response.mimetype == "application/pdf"
                else response.get_data(as_text=True),
            }
        )

    return dispatch
