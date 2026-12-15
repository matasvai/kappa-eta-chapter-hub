"""Vercel entry point. Only the hosted app has credentials or a database connection."""

import os

from flask import Flask, render_template
from psycopg import ProgrammingError
from psycopg.errors import UniqueViolation
from waitress import serve

from chapter_access import officers, people, register_access
from chapter_imports import register_imports
from chapter_workspace import register_workspace
from hosted_calendar import register_subscriptions
from hosted_links import register_links
from hub_db import configure_database, db

app = Flask(__name__, static_folder="public/static", static_url_path="/static")
configure_database(app)
register_access(app)
register_imports(app)
register_subscriptions(app)
register_links(app)
register_workspace(app, db, people, officers, UniqueViolation)


@app.get("/try")
def tryout():
    return render_template("tryout.html", page="tryout")


@app.get("/health")
def health():
    if not os.getenv("HUB_DATABASE_URL"):
        return {"ready": False}, 503
    # A live connection alone does not mean the workspace schema is ready.
    # Plan the query with runtime permissions without reading member data.
    try:
        db().execute("""
            select (select id from hub.accounts limit 0),
                   (select duration_minutes from hub.events limit 0),
                   (select scope_changed from hub.event_history limit 0),
                   (select digest from hub.calendar_feeds limit 0),
                   (select bio from hub.directory_contacts limit 0),
                   (select read_at from hub.notification_reads limit 0),
                   (select archived_at from hub.announcements limit 0),
                   (select revision from hub.chapter_resources limit 0),
                   (select for_start from hub.responses limit 0),
                   (select url from hub.chapter_links limit 0)
        """)
    except ProgrammingError:
        return {"ready": False}, 503
    return {"ready": True}


if __name__ == "__main__":
    serve(
        app,
        host=os.getenv("HUB_HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "4178")),
    )
