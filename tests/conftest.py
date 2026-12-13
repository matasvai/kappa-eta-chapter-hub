"""Exercise the same migration and restricted role as the deployed app."""

import os
import secrets
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row


@pytest.fixture(scope="session")
def database():
    dsn = os.environ.get("HUB_TEST_ADMIN_URL", "")
    if not dsn:
        pytest.fail(
            "Use scripts/check to run the PostgreSQL suite in a fresh container."
        )
    target = urlsplit(dsn)
    if (
        target.hostname != "127.0.0.1"
        or target.path != "/hub_test"
        or target.query
        or not target.port
    ):
        pytest.fail("Integration tests require the disposable loopback database.")
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as con:
        con.execute("set search_path = pg_catalog, hub")
        assert (
            con.execute("select current_user as owner").fetchone()["owner"]
            == "postgres"
        )
        assert con.execute("select count(*) as n from accounts").fetchone()["n"] == 0
        assert (
            urlsplit(os.environ["HUB_DATABASE_URL"]).netloc.split("@")[-1]
            == target.netloc.split("@")[-1]
        )
        yield con


@pytest.fixture
def chapter(database):
    from uuid import uuid4

    from app import app
    from chapter_access import PASSWORDS

    assert database.info.dbname == "hub_test" and database.info.host == "127.0.0.1"
    tables = database.execute(
        "select tablename from pg_tables where schemaname='hub'"
    ).fetchall()
    database.execute(
        sql.SQL("truncate {} restart identity").format(
            sql.SQL(",").join(sql.Identifier("hub", row["tablename"]) for row in tables)
        )
    )
    app.config.update(TESTING=True)
    secret = secrets.token_urlsafe(24)
    hashed = PASSWORDS.hash(secret)
    roles = {
        "admin": "President",
        "secretary": "Secretary",
        "officer": "Social Service Officer",
        "member": "Member",
        "other": "Member",
        "alumni": "Alumni",
        "president": "President",
    }
    ids = {}
    for who, role in roles.items():
        uid = uuid4().hex
        ids[who] = uid
        database.execute(
            """insert into accounts(id,email,name,role,is_admin,activated_at,password_hash)
               values(%s,%s,%s,%s,%s,now(),%s)""",
            (
                uid,
                who + "@example.test",
                who.title() + " User",
                role,
                who == "admin",
                hashed,
            ),
        )
    return Chapter(app, database, ids, secret)


class Chapter:
    def __init__(self, app, database, ids, password):
        self.app = app
        self.db = database
        self.ids = ids
        self.password = password

    def guest(self):
        return Browser(self.app.test_client())

    def login(self, who):
        browser = self.guest()
        assert (
            browser.post(
                "/login", email=who + "@example.test", password=self.password
            ).status_code
            == 302
        )
        return browser

    def one(self, statement, params=()):
        return self.db.execute(statement, params).fetchone()

    def event(self, admin, category="chapter", **kwargs):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        values = {
            "title": "Weekly meeting",
            "place": "Campus center",
            "attendance_category": category,
            "starts": (
                datetime.now(ZoneInfo("America/New_York")) - timedelta(hours=3)
            ).strftime("%Y-%m-%dT%H:%M"),
        }
        values.update(kwargs)
        response = admin.post("/publish", **values)
        assert response.status_code == 302
        return int(response.location.split("/")[-1])


class Browser:
    def __init__(self, client):
        self.client = client
        self.get("/login")

    def get(self, path, code=200, **opts):
        response = self.client.get(path, **opts)
        assert response.status_code == code, (path, response.status_code)
        return response

    def post(self, path, **values):
        with self.client.session_transaction() as s:
            values.setdefault("csrf", s.get("csrf", ""))
        return self.client.post(path, data=values)
