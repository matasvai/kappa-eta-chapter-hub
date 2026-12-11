"""Chapter polls and formal electronic motions under Article VI §8."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for


EASTERN = ZoneInfo("America/New_York")
DAY = timedelta(hours=24)


def current_instant():
    return datetime.now(timezone.utc)


def next_motion_notice(con, person):
    """The next formal ballot for which the member is receiving advance notice."""
    return con.execute(
        """SELECT m.id, m.title FROM motion_electorate e
           JOIN formal_motions f ON f.motion=e.motion
           JOIN motions m ON m.id=f.motion
           WHERE e.person=? AND m.closed IS NULL AND f.opens_at>?
           ORDER BY f.opens_at,m.id LIMIT 1""",
        (person, current_instant().isoformat()),
    ).fetchone()


def next_open_vote(con, person):
    """An open poll or an eligible formal motion for the member's home page."""
    return con.execute(
        """SELECT m.id,m.title FROM motions m
           LEFT JOIN formal_motions f ON f.motion=m.id
           WHERE m.closed IS NULL AND NOT EXISTS (
               SELECT 1 FROM motion_votes v WHERE v.motion=m.id AND v.person=?)
             AND (f.motion IS NULL OR (f.opens_at<=? AND EXISTS (
               SELECT 1 FROM motion_electorate e WHERE e.motion=m.id AND e.person=?)))
           ORDER BY m.id DESC LIMIT 1""",
        (person, current_instant().isoformat(), person),
    ).fetchone()


def register_ballots(app, db, people):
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
            CREATE TABLE IF NOT EXISTS formal_motions (
                motion INTEGER PRIMARY KEY REFERENCES motions(id),
                opens_at TEXT NOT NULL, earliest_close TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS motion_electorate (
                motion INTEGER NOT NULL REFERENCES formal_motions(motion), person TEXT NOT NULL,
                PRIMARY KEY (motion, person));
        """)
        with con:
            con.execute("BEGIN IMMEDIATE")
            seeded = con.execute(
                """INSERT OR IGNORE INTO motions
                (title, author, published, form_id) VALUES (?, 'jordan', ?, 'demo-seed')""",
                (
                    "Which service project should the chapter organize next?",
                    current_instant().astimezone(EASTERN).isoformat(),
                ),
            )
            if seeded.rowcount:
                con.executemany(
                    "INSERT INTO motion_options VALUES (?, ?, ?)",
                    [
                        (seeded.lastrowid, i, label)
                        for i, label in enumerate(
                            (
                                "Beach cleanup",
                                "Food pantry shift",
                                "Campus grounds day",
                            ),
                            1,
                        )
                    ],
                )

    def president():
        if people[g.person][1] != "President":
            abort(403)

    def show(error=None):
        rows = (
            db()
            .execute(
                """
            SELECT m.id, m.title, m.closed, m.author, m.published, m.closed_by,
                f.opens_at, f.earliest_close,
                (SELECT COUNT(*) FROM motion_electorate e WHERE e.motion=m.id) AS electorate_size,
                EXISTS(SELECT 1 FROM motion_electorate e WHERE e.motion=m.id AND e.person=?) AS eligible,
                o.position, o.label, mine.position AS choice,
                CASE WHEN m.closed IS NOT NULL THEN
                    (SELECT COUNT(*) FROM motion_votes v
                     WHERE v.motion=m.id AND v.position=o.position) END AS count
            FROM motions m JOIN motion_options o ON o.motion=m.id
            LEFT JOIN formal_motions f ON f.motion=m.id
            LEFT JOIN motion_votes mine ON mine.motion=m.id AND mine.person=?
            ORDER BY m.closed IS NOT NULL, m.id DESC, o.position""",
                (g.person, g.person),
            )
            .fetchall()
        )
        instant = current_instant().isoformat()
        motions = {}
        for row in rows:
            if row["id"] not in motions:
                motions[row["id"]] = {**row, "options": [], "total": 0}
            motion = motions[row["id"]]
            motion["options"].append(row)
            motion["total"] += row["count"] or 0
        for motion in motions.values():
            if motion["opens_at"]:
                motion["in_notice"] = instant < motion["opens_at"]
                motion["can_close"] = instant >= motion["earliest_close"]
                motion["required_yes"] = motion["electorate_size"] // 2 + 1
                for key in ("opens_at", "earliest_close"):
                    motion[key + "_local"] = (
                        datetime.fromisoformat(motion[key])
                        .astimezone(EASTERN)
                        .strftime("%b %-d, %Y · %-I:%M:%S %p %Z")
                    )
            if motion["closed"] and motion["total"]:
                highest = max(item["count"] for item in motion["options"])
                motion["leaders"] = [
                    item["label"]
                    for item in motion["options"]
                    if item["count"] == highest
                ]
        return render_template(
            "ballots.html",
            page="votes",
            people=people,
            motions=motions.values(),
            form_id=uuid4().hex,
            formal_form_id=uuid4().hex,
            error=error,
        ), 400 if error else 200

    @app.route("/votes", methods=["GET", "POST"])
    def votes():
        if request.method == "GET":
            return show()
        president()
        title = request.form.get("title", "").strip()
        if not 1 <= len(title) <= 160:
            return show("Enter a motion of up to 160 characters.")
        mode = request.form.get("mode", "poll")
        if mode not in ("poll", "formal"):
            abort(400)
        if mode == "formal":
            electorate = set(request.form.getlist("eligible"))
            if (
                not electorate
                or not electorate.issubset(people)
                or request.form.get("confirmed") != "yes"
            ):
                return show(
                    "Select every member in good standing and confirm the voting roster."
                )
            options = ["Yes", "No"]
        else:
            options = [
                item.strip()
                for item in request.form.get("options", "").splitlines()
                if item.strip()
            ]
            if not 2 <= len(options) <= 8 or any(
                len(option) > 100 for option in options
            ):
                return show(
                    "Enter 2 to 8 choices, each on its own line and up to 100 characters long."
                )
            if len({option.casefold() for option in options}) != len(options):
                return show("Give each choice a different name.")
        try:
            form_id = UUID(request.form.get("form_id", "")).hex
        except ValueError:
            abort(400)
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            published = current_instant()
            created = con.execute(
                """INSERT OR IGNORE INTO motions
                (title, author, published, form_id) VALUES (?, ?, ?, ?)""",
                (title, g.person, published.astimezone(EASTERN).isoformat(), form_id),
            )
            if created.rowcount:
                motion = created.lastrowid
                con.executemany(
                    "INSERT INTO motion_options VALUES (?, ?, ?)",
                    [(motion, i, label) for i, label in enumerate(options, 1)],
                )
                if mode == "formal":
                    con.execute(
                        "INSERT INTO formal_motions VALUES (?,?,?)",
                        (
                            motion,
                            (published + DAY).isoformat(),
                            (published + DAY * 2).isoformat(),
                        ),
                    )
                    con.executemany(
                        "INSERT INTO motion_electorate VALUES (?,?)",
                        [(motion, person) for person in electorate],
                    )
        if mode == "formal":
            flash(
                "Notice published."
                if created.rowcount
                else "Notice is already published."
            )
        else:
            flash(
                "Poll published."
                if created.rowcount
                else "This poll is already published."
            )
        return redirect(url_for("votes"))

    @app.post("/votes/<int:motion>/cast")
    def cast_vote(motion):
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            item = con.execute(
                """SELECT m.closed, f.opens_at FROM motions m
                LEFT JOIN formal_motions f ON f.motion=m.id WHERE m.id=?""",
                (motion,),
            ).fetchone()
            if not item:
                abort(404)
            if item["closed"]:
                flash("Voting has closed. The final totals are below.")
            elif item["opens_at"] and current_instant().isoformat() < item["opens_at"]:
                flash("Voting opens after the 24-hour notice period.")
            else:
                if (
                    item["opens_at"]
                    and not con.execute(
                        "SELECT 1 FROM motion_electorate WHERE motion=? AND person=?",
                        (motion, g.person),
                    ).fetchone()
                ):
                    abort(403)
                option = request.form.get("option", type=int)
                if not con.execute(
                    "SELECT 1 FROM motion_options WHERE motion=? AND position=?",
                    (motion, option),
                ).fetchone():
                    return show("Choose an option listed for this motion.")
                con.execute(
                    """INSERT INTO motion_votes VALUES (?, ?, ?)
                    ON CONFLICT(motion, person) DO UPDATE SET position=excluded.position""",
                    (motion, g.person, option),
                )
                flash("Vote saved. You can change your choice while voting is open.")
        return redirect(url_for("votes", _anchor=f"motion-{motion}"))

    @app.post("/votes/<int:motion>/close")
    def close_vote(motion):
        president()
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            item = con.execute(
                """SELECT m.closed,f.earliest_close FROM motions m
                LEFT JOIN formal_motions f ON f.motion=m.id WHERE m.id=?""",
                (motion,),
            ).fetchone()
            if not item:
                abort(404)
            instant = current_instant()
            if (
                not item["closed"]
                and item["earliest_close"]
                and instant.isoformat() < item["earliest_close"]
            ):
                flash("Keep voting open for the full 24-hour voting period.")
            else:
                con.execute(
                    "UPDATE motions SET closed=?, closed_by=? WHERE id=? AND closed IS NULL",
                    (instant.astimezone(EASTERN).isoformat(), g.person, motion),
                )
                flash("Voting closed. Final results are available.")
        return redirect(url_for("votes", _anchor=f"motion-{motion}"))
