"""Chapter notices, member directory, and resource library for the pilot."""
from datetime import date, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

ZONE = ZoneInfo("America/New_York")
CATEGORIES = ("Chapter", "Campus", "Academic")
LINKS = (
    ("Chapter", "ATO chapter resources", "National fraternity guidance and governing documents.", "https://ato.org/alumni/resources/"),
    ("Campus", "Florida Tech events", "Dates and locations for university events.", "https://calendar.fit.edu/"),
    ("Academic", "Evans Library", "Search course reserves, research guides, and library hours.", "https://lib.fit.edu/"),
)


def valid_https(link):
    try:
        parsed = urlsplit(link)
        return (len(link) <= 2048 and parsed.scheme == "https" and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
                and "\\" not in link and all(c.isprintable() and not c.isspace() for c in link))
    except ValueError:
        return False


def register_board(app, db, people):
    with app.app_context():
        con = db()
        con.executescript("""
            CREATE TABLE IF NOT EXISTS announcements (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
                pinned INTEGER NOT NULL DEFAULT 0, due TEXT, published TEXT NOT NULL,
                author TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS chapter_resources (
                id INTEGER PRIMARY KEY, category TEXT NOT NULL, title TEXT NOT NULL,
                description TEXT NOT NULL, url TEXT NOT NULL, author TEXT NOT NULL,
                archived INTEGER NOT NULL DEFAULT 0);
        """)
        with con:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("SELECT 1 FROM announcements LIMIT 1").fetchone():
                con.execute("""INSERT INTO announcements(title, body, pinned, published, author)
                    VALUES(?, ?, 1, ?, 'jordan')""", ("Before the next chapter meeting",
                    "Open the meeting on the chapter calendar and send your RSVP. When you arrive, use the same event page to check in.",
                    datetime.now(ZONE).isoformat()))
            if not con.execute("SELECT 1 FROM chapter_resources LIMIT 1").fetchone():
                con.executemany("""INSERT INTO chapter_resources(category,title,description,url,author)
                    VALUES(?,?,?,?,'jordan')""", LINKS)

    def view(page, title, **context):
        return render_template("board.html", page=page, title=title, people=people,
                               today=datetime.now(ZONE).date(), **context)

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
                with db() as con:
                    con.execute("""INSERT INTO announcements(title,body,pinned,due,published,author)
                        VALUES(?,?,?,?,?,?)""", (title, body, pinned, due, datetime.now(ZONE).isoformat(), g.person))
                flash("Announcement published.")
                return redirect(url_for("board"))
        notices = db().execute("SELECT * FROM announcements ORDER BY pinned DESC, published DESC, id DESC").fetchall()
        return view("board", "Chapter board", notices=notices, error=error), 400 if error else 200

    @app.get("/directory")
    def directory():
        query = request.args.get("q", "").strip()
        members = sorted((name, role) for name, role in people.values()
                         if query.casefold() in f"{name} {role}".casefold())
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
            if category not in CATEGORIES or not 1 <= len(title) <= 100 or len(description) > 240:
                error = "Choose a category and enter a title of up to 100 characters. Keep the description under 241 characters."
            elif not valid_https(link):
                error = "Enter an HTTPS web address with a hostname and no sign-in details."
            if not error:
                with db() as con:
                    con.execute("""INSERT INTO chapter_resources(category,title,description,url,author)
                        VALUES(?,?,?,?,?)""", (category,title,description,link,g.person))
                flash("Resource added.")
                return redirect(url_for("resources"))
        links = db().execute("SELECT * FROM chapter_resources WHERE archived=0 ORDER BY title COLLATE NOCASE").fetchall()
        return view("resources", "Resource library", links=links, categories=CATEGORIES, error=error), 400 if error else 200

    @app.post("/resources/<int:resource>/archive")
    def archive_resource(resource):
        require_president()
        with db() as con:
            changed = con.execute("UPDATE chapter_resources SET archived=1 WHERE id=?", (resource,))
            if not changed.rowcount:
                abort(404)
        flash("Resource archived.")
        return redirect(url_for("resources"))
