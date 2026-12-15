"""Read-only calendar subscriptions for the hosted Hub only."""

import os
import re
import secrets
from datetime import datetime, timedelta

from flask import Response, abort, flash, g, redirect, render_template, request, url_for

from chapter_access import digest
from chapter_calendar import EASTERN, calendar_file, member_calendar
from hub_db import db


def register_subscriptions(app):
    @app.get("/calendar/subscribe.ics")
    def subscription_feed():
        # Calendar clients don't have a browser session. Ignore cookies entirely.
        key = request.args.get("key", "")
        if not re.fullmatch("[A-Za-z0-9_-]{43}", key) or not os.getenv(
            "HUB_DATABASE_URL"
        ):
            return Response(status=404)
        con = db()
        account = con.execute(
            """select a.id,a.reminder_minutes from calendar_feeds f
               join accounts a on a.id=f.person where f.digest=%s and a.active
               and a.role<>'Alumni' and a.activated_at is not null""",
            (digest(key),),
        ).fetchone()
        if not account:
            return Response(status=404)
        since = (datetime.now(EASTERN) - timedelta(days=30)).date().isoformat()
        rows = member_calendar(con, account["id"], since, include_cancelled=True)
        return calendar_file(
            rows, "chapter-calendar", reminder=account["reminder_minutes"]
        )

    @app.route("/settings/calendar", methods=["GET", "POST"])
    def subscriptions():
        con = db()
        active = con.execute(
            "select created_at from calendar_feeds where person=%s", (g.person,)
        ).fetchone()
        link = None
        if request.method == "POST":
            action = request.form.get("action")
            if action not in ("create", "revoke"):
                abort(400)
            if action == "revoke":
                if (
                    active
                    and request.form.get("version") == active["created_at"].isoformat()
                ):
                    con.execute(
                        "delete from calendar_feeds where person=%s", (g.person,)
                    )
                    flash(
                        "Calendar access revoked. Remove the old subscription in your calendar app."
                    )
                else:
                    flash("The subscription has changed. Check its current status.")
                return redirect(url_for("subscriptions"))
            if active:
                flash(
                    "You already have a subscription. Revoke the old link before creating another."
                )
                return redirect(url_for("subscriptions"))
            if request.form.get("consent") != "yes":
                abort(400)
            key = secrets.token_urlsafe(32)
            active = con.execute(
                "insert into calendar_feeds(person,digest) values(%s,%s) returning created_at",
                (g.person, digest(key)),
            ).fetchone()
            link = app.config["HUB_ORIGIN"] + url_for("subscription_feed", key=key)
        return render_template(
            "subscription.html",
            page="settings",
            link=link,
            active=active["created_at"].astimezone(EASTERN) if active else None,
            version=active["created_at"].isoformat() if active else None,
        )
