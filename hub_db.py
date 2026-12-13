"""One short PostgreSQL transaction per Flask request, via Supavisor."""

import os
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from flask import g, render_template, request
from psycopg.rows import dict_row

# Transaction-scoped lock on this chapter. Scans share it, while officer
# changes (including closing a check-in window) take an exclusive lock.
CHAPTER_LOCK = 1701532011


def connect():
    dsn = os.environ["HUB_DATABASE_URL"]
    parsed = urlparse(dsn)
    if parsed.username is None or parsed.username.split(".")[0] != "hub_runtime":
        raise RuntimeError("Use the dedicated Hub runtime role.")
    if os.getenv("VERCEL") and not (
        parsed.hostname
        and parsed.hostname.endswith(".pooler.supabase.com")
        and parsed.port == 6543
        and parsed.username == f"hub_runtime.{os.environ['HUB_PROJECT_REF']}"
    ):
        raise RuntimeError("The database does not match the Hub beta project.")
    tls = {}
    if parsed.hostname and parsed.hostname.endswith(".pooler.supabase.com"):
        # Public production trust anchors distributed with the Supabase CLI.
        tls = {
            "sslmode": "verify-full",
            "sslrootcert": str(
                Path(__file__).resolve().parent / "certificates" / "supabase-ca.crt"
            ),
        }
    con = psycopg.connect(
        dsn, row_factory=dict_row, prepare_threshold=None, connect_timeout=7, **tls
    )
    try:
        con.execute("set local search_path = pg_catalog, hub")
        con.execute("set local statement_timeout = '8s'")
    except Exception:
        con.close()
        raise
    return con


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


def configure_database(app):
    @app.errorhandler(psycopg.OperationalError)
    def offline(_error):
        con = g.pop("db", None)
        if con:
            con.close()
        if request.endpoint == "health":
            return {"ready": False}, 503
        g.person = g.role = None
        return render_template(
            "problem.html",
            page="problem",
            heading="Cannot reach the chapter database",
            explanation="Reopen the page and check your last change before submitting again.",
        ), 503

    @app.after_request
    def finish_transaction(response):
        con = g.get("db")
        if con and not con.closed:
            if request.method == "POST" and (
                response.status_code < 400
                or (g.get("auth_attempt") and response.status_code in (401, 422, 429))
            ):
                con.commit()
            else:
                con.rollback()
        return response

    @app.teardown_appcontext
    def close_connection(_error):
        con = g.pop("db", None)
        if con:
            con.close()
