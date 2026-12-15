"""The administrator can set a member-facing link once MoneyMinder is ready."""

import re
from urllib.parse import urlsplit

from flask import abort, flash, g, redirect, request, url_for

from chapter_access import history
from chapter_board import valid_https
from hub_db import db


def is_moneyminder(url):
    return valid_https(url) and re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)*moneyminder\.com",
        urlsplit(url).netloc.lower(),
    )


def register_links(app):
    @app.context_processor
    def budget_settings():
        if request.endpoint != "budget" or not g.get("person"):
            return {}
        current = (
            db()
            .execute("select url, revision from chapter_links where name='moneyminder'")
            .fetchone()
        )
        return {"budget_link": current or {"url": None, "revision": 0}}

    @app.post("/settings/moneyminder")
    def change_moneyminder():
        if not g.admin:
            abort(403)
        con = db()
        action = request.form.get("action")
        if action not in ("save", "remove") or request.form.get("confirm") != "yes":
            abort(400)
        value = request.form.get("url", "").strip() if action == "save" else None
        if value is not None and not is_moneyminder(value):
            flash("Use the chapter’s HTTPS link on moneyminder.com.", "error")
            return redirect(url_for("budget"))
        # The signed-in POST already holds the same chapter lock used for role changes.
        current = con.execute(
            "select url,revision from chapter_links where name='moneyminder'"
        ).fetchone()
        if request.form.get("revision", type=int) != (
            current["revision"] if current else 0
        ):
            flash(
                "The link changed while this page was open. Check it before saving again.",
                "error",
            )
            return redirect(url_for("budget"))
        if value != (current["url"] if current else None):
            con.execute(
                """insert into chapter_links(name,url,revision) values ('moneyminder',%s,1)
                   on conflict (name) do update set url=excluded.url,revision=chapter_links.revision+1""",
                (value,),
            )
            # Record the change without copying a member-facing URL into access history.
            history(
                g.person,
                "MoneyMinder link updated" if value else "MoneyMinder link removed",
            )
        flash(
            "MoneyMinder link saved for chapter members."
            if value
            else "MoneyMinder link removed."
        )
        return redirect(url_for("budget"))
