"""Vercel entry point. Only the hosted app has credentials or a database connection."""

import os

from flask import Flask, render_template
from psycopg.errors import UniqueViolation
from waitress import serve

from chapter_access import officers, people, register_access
from chapter_workspace import register_workspace
from hub_db import configure_database, db

app = Flask(__name__, static_folder="public/static", static_url_path="/static")
configure_database(app)
register_access(app)
register_workspace(app, db, people, officers, UniqueViolation)


@app.get("/try")
def tryout():
    return render_template("tryout.html", page="tryout")


@app.get("/health")
def health():
    if not os.getenv("HUB_DATABASE_URL"):
        return {"ready": False}, 503
    db().execute("select 1 from hub.accounts limit 1")
    return {"ready": True}


if __name__ == "__main__":
    serve(
        app,
        host=os.getenv("HUB_HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "4178")),
    )
