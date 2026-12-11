"""Manual chapter dues ledger for the fictional pilot."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for


def register_dues(app, db, people):
    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS dues_entries(
                id INTEGER PRIMARY KEY, person TEXT NOT NULL, cents INTEGER NOT NULL,
                kind TEXT NOT NULL, memo TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL,
                submission TEXT NOT NULL, reverses INTEGER UNIQUE REFERENCES dues_entries(id),
                UNIQUE(person, submission)
            );
        """)

    @app.get("/dues")
    def dues():
        treasurer = people[g.person][1] == "Treasurer"
        person = request.args.get("member", g.person) if treasurer else g.person
        if person not in people:
            abort(404)
        entries = (
            db()
            .execute(
                """
            SELECT d.*, EXISTS(SELECT 1 FROM dues_entries r WHERE r.reverses=d.id) reversed
            FROM dues_entries d WHERE person=? ORDER BY id DESC""",
                (person,),
            )
            .fetchall()
        )
        return render_template(
            "dues.html",
            page="dues",
            people=people,
            treasurer=treasurer,
            person=person,
            entries=entries,
            balance=sum(r["cents"] for r in entries),
            submission=str(uuid4()),
        )

    @app.post("/dues")
    def post_dues():
        if people[g.person][1] != "Treasurer":
            abort(403)
        f = request.form
        person, memo = f.get("person"), f.get("memo", "").strip()
        if person not in people or not 1 <= len(memo) <= 200:
            abort(400)
        try:
            submission = str(UUID(f.get("submission", "")))
        except ValueError:
            abort(400)
        kind = f.get("kind")
        target = f.get("reverses", type=int)
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute(
                "SELECT 1 FROM dues_entries WHERE person=? AND submission=?",
                (person, submission),
            ).fetchone():
                flash("This entry is already recorded.")
                return redirect(url_for("dues", member=person))
            if kind == "Correction":
                row = con.execute(
                    "SELECT * FROM dues_entries WHERE id=? AND person=? AND reverses IS NULL",
                    (target, person),
                ).fetchone()
                if not row:
                    abort(400)
                if con.execute(
                    "SELECT 1 FROM dues_entries WHERE reverses=?", (target,)
                ).fetchone():
                    flash("This entry has already been reversed.")
                    return redirect(url_for("dues", member=person))
                cents = -row["cents"]
            elif kind in ("Charge", "Payment"):
                target = None
                try:
                    dollars = Decimal(f.get("amount", ""))
                    if (
                        not dollars.is_finite()
                        or not 0 < dollars <= 100000
                        or dollars != dollars.quantize(Decimal("0.01"))
                    ):
                        raise ValueError
                    cents = int(dollars * 100) * (1 if kind == "Charge" else -1)
                except (InvalidOperation, ValueError):
                    abort(400)
            else:
                abort(400)
            con.execute(
                """INSERT INTO dues_entries(person,cents,kind,memo,actor,at,submission,reverses)
                VALUES(?,?,?,?,?,?,?,?)""",
                (
                    person,
                    cents,
                    kind,
                    memo,
                    g.person,
                    datetime.now(ZoneInfo("America/New_York")).isoformat(),
                    submission,
                    target,
                ),
            )
        flash("Ledger entry saved.")
        return redirect(url_for("dues", member=person))
