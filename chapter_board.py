"""Chapter notices, member directory, and resource library for the pilot."""

from datetime import date, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

ZONE = ZoneInfo("America/New_York")
CATEGORIES = ("Chapter", "Campus", "Academic")


def valid_https(link):
    try:
        parsed = urlsplit(link)
        return (
            len(link) <= 2048
            and parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and "\\" not in link
            and all(c.isprintable() and not c.isspace() for c in link)
        )
    except ValueError:
        return False


def register_board(app, db, people):

    def view(page, title, **context):
        return render_template(
            "board.html",
            page=page,
            title=title,
            people=people,
            today=datetime.now(ZONE).date(),
            **context,
        )

    def require_president():
        if people[g.person][1] != "President":
            abort(403)

    @app.route("/board", methods=["GET", "POST"])
    def board():
        error = None
        if request.method == "POST":
            require_president()
            title = request.form.get("title", "").strip()
            body = request.form.get("body", "").strip()
            due = request.form.get("due", "").strip() or None
            pinned = "pinned" in request.form
            if due:
                try:
                    due = date.fromisoformat(due).isoformat()
                except ValueError:
                    error = "Enter a valid due date."
            if not (1 <= len(title) <= 100 and 1 <= len(body) <= 2000):
                error = "Enter a title of up to 100 characters and a message of up to 2,000 characters."
            if not error:
                con = db()
                con.execute(
                    """INSERT INTO announcements(title,body,pinned,due,published,author)
                    VALUES(%s,%s,%s,%s,%s,%s)""",
                    (
                        title,
                        body,
                        pinned,
                        due,
                        datetime.now(ZONE).isoformat(),
                        g.person,
                    ),
                )
                flash("Announcement published.")
                return redirect(url_for("board"))
        notices = (
            db()
            .execute(
                "SELECT * FROM announcements ORDER BY pinned DESC, published DESC, id DESC"
            )
            .fetchall()
        )
        return view(
            "board", "Chapter board", notices=notices, error=error
        ), 400 if error else 200

    @app.get("/directory")
    def directory():
        query = request.args.get("q", "").strip()
        members = sorted(
            (name, role)
            for name, role in people.values()
            if query.casefold() in f"{name} {role}".casefold()
        )
        return view("directory", "Member directory", query=query, members=members)

    @app.route("/resources", methods=["GET", "POST"])
    def resources():
        error = None
        if request.method == "POST":
            require_president()
            category = request.form.get("category")
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            link = request.form.get("url", "").strip()
            if (
                category not in CATEGORIES
                or not 1 <= len(title) <= 100
                or len(description) > 240
            ):
                error = "Choose a category and enter a title of up to 100 characters. Keep the description under 241 characters."
            elif not valid_https(link):
                error = (
                    "Enter an HTTPS web address with a hostname and no sign-in details."
                )
            if not error:
                con = db()
                con.execute(
                    """INSERT INTO chapter_resources(category,title,description,url,author)
                    VALUES(%s,%s,%s,%s,%s)""",
                    (category, title, description, link, g.person),
                )
                flash("Resource added.")
                return redirect(url_for("resources"))
        links = (
            db()
            .execute(
                "SELECT * FROM chapter_resources WHERE archived=0 ORDER BY lower(title)"
            )
            .fetchall()
        )
        return view(
            "resources",
            "Resource library",
            links=links,
            categories=CATEGORIES,
            error=error,
        ), 400 if error else 200

    @app.post("/resources/<int:resource>/archive")
    def archive_resource(resource):
        require_president()
        con = db()
        changed = con.execute(
            "UPDATE chapter_resources SET archived=1 WHERE id=%s", (resource,)
        )
        if not changed.rowcount:
            abort(404)
        flash("Resource archived.")
        return redirect(url_for("resources"))
