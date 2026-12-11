"""Chapter motions for the fictional member pilot."""

from datetime import datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for


def register_ballots(app, db, people):
    def now():
        return datetime.now(ZoneInfo("America/New_York")).isoformat()

    with app.app_context():
        con = db()
        con.executescript("""
            CREATE TABLE IF NOT EXISTS motions (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL,
                published TEXT NOT NULL, form_id TEXT NOT NULL UNIQUE,
                closed TEXT, closed_by TEXT);
            CREATE TABLE IF NOT EXISTS motion_options (
                motion INTEGER NOT NULL, position INTEGER NOT NULL, label TEXT NOT NULL,
                PRIMARY KEY (motion, position));
            CREATE TABLE IF NOT EXISTS motion_votes (
                motion INTEGER NOT NULL, person TEXT NOT NULL, position INTEGER NOT NULL,
                PRIMARY KEY (motion, person));
        """)
        with con:
            con.execute("BEGIN IMMEDIATE")
            seeded = con.execute("""INSERT OR IGNORE INTO motions
                (title, author, published, form_id) VALUES (?, 'jordan', ?, 'demo-seed')""",
                ("Which service project should the chapter organize next?", now()))
            if seeded.rowcount:
                con.executemany("INSERT INTO motion_options VALUES (?, ?, ?)", [
                    (seeded.lastrowid, i, label) for i, label in enumerate(
                        ("Beach cleanup", "Food pantry shift", "Campus grounds day"), 1)
                ])

    def president():
        if people[g.person][1] != "President":
            abort(403)

    def show(error=None):
        # One statement gives a consistent view even when another session closes a vote.
        rows = db().execute("""
            SELECT m.id, m.title, m.closed, m.author, m.published, m.closed_by,
                o.position, o.label, mine.position AS choice,
                CASE WHEN m.closed IS NOT NULL THEN
                    (SELECT COUNT(*) FROM motion_votes v
                     WHERE v.motion=m.id AND v.position=o.position) END AS count
            FROM motions m JOIN motion_options o ON o.motion=m.id
            LEFT JOIN motion_votes mine ON mine.motion=m.id AND mine.person=?
            ORDER BY m.closed IS NOT NULL, m.id DESC, o.position""", (g.person,)).fetchall()
        motions = {}
        for row in rows:
            if row["id"] not in motions:
                motions[row["id"]] = {**row, "options": [], "total": 0}
            motion = motions[row["id"]]
            motion["options"].append(row)
            motion["total"] += row["count"] or 0
        for motion in motions.values():
            if motion["closed"] and motion["total"]:
                highest = max(item["count"] for item in motion["options"])
                motion["leaders"] = [item["label"] for item in motion["options"] if item["count"] == highest]
        return render_template("ballots.html", page="votes", people=people,
                               motions=motions.values(), form_id=uuid4().hex,
                               error=error), 400 if error else 200

    @app.route("/votes", methods=["GET", "POST"])
    def votes():
        if request.method == "GET":
            return show()
        president()
        title = request.form.get("title", "").strip()
        options = [item.strip() for item in request.form.get("options", "").splitlines() if item.strip()]
        if not 1 <= len(title) <= 160:
            return show("Enter a motion of up to 160 characters.")
        if not 2 <= len(options) <= 8 or any(len(option) > 100 for option in options):
            return show("Enter 2 to 8 choices, each on its own line and up to 100 characters long.")
        if len({option.casefold() for option in options}) != len(options):
            return show("Give each choice a different name.")
        try:
            form_id = UUID(request.form.get("form_id", "")).hex
        except ValueError:
            abort(400)
        with db() as con:
            created = con.execute("""INSERT OR IGNORE INTO motions
                (title, author, published, form_id) VALUES (?, ?, ?, ?)""",
                (title, g.person, now(), form_id))
            if created.rowcount:
                con.executemany("INSERT INTO motion_options VALUES (?, ?, ?)",
                    [(created.lastrowid, i, label) for i, label in enumerate(options, 1)])
        flash("Motion published." if created.rowcount else "This motion is already published.")
        return redirect(url_for("votes"))

    @app.post("/votes/<int:motion>/cast")
    def cast_vote(motion):
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            item = con.execute("SELECT closed FROM motions WHERE id=?", (motion,)).fetchone()
            if not item:
                abort(404)
            if item["closed"]:
                flash("Voting has closed. The final totals are below.")
            else:
                option = request.form.get("option", type=int)
                if not con.execute("SELECT 1 FROM motion_options WHERE motion=? AND position=?",
                                   (motion, option)).fetchone():
                    return show("Choose an option listed for this motion.")
                con.execute("""INSERT INTO motion_votes VALUES (?, ?, ?)
                    ON CONFLICT(motion, person) DO UPDATE SET position=excluded.position""",
                    (motion, g.person, option))
                flash("Vote saved. You can change your choice while voting is open.")
        return redirect(url_for("votes", _anchor=f"motion-{motion}"))

    @app.post("/votes/<int:motion>/close")
    def close_vote(motion):
        president()
        with db() as con:
            closed = con.execute("UPDATE motions SET closed=?, closed_by=? WHERE id=? AND closed IS NULL",
                                 (now(), g.person, motion))
            if not closed.rowcount and not con.execute("SELECT 1 FROM motions WHERE id=?", (motion,)).fetchone():
                abort(404)
        flash("Voting closed. Final results are available.")
        return redirect(url_for("votes", _anchor=f"motion-{motion}"))
