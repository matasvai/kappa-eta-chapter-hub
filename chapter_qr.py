"""Secretary-controlled QR check-in and a fictional practice meeting."""

import re
import secrets
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, session, url_for
from qrcode import QRCode

from attendance_policy import RESTRICTED, current_term

EASTERN = ZoneInfo("America/New_York")
WINDOW = timedelta(minutes=10)
PAGES_URL = "https://matasvai.github.io/kappa-eta-chapter-hub/"
QR_RECORD = "Member QR check-in"


def now_utc():
    return datetime.now(UTC)


def qr_enabled(con, event):
    """Once enabled, self check-in for this event requires the Secretary's code."""
    return (
        con.execute("SELECT 1 FROM qr_windows WHERE event=?", (event,)).fetchone()
        is not None
    )


def active_window(window, instant):
    return bool(
        window
        and window["closes_at"]
        and instant < datetime.fromisoformat(window["closes_at"])
    )


def normalize_code(value):
    code = re.sub(r"[-\s]", "", value).upper()
    return code if re.fullmatch(r"[0-9A-F]{12}", code) else ""


def scan_image(url):
    qr = QRCode()
    qr.add_data(url)
    matrix = qr.get_matrix()
    size = len(matrix)
    path = "".join(
        f"M{x} {y}h1v1h-1z"
        for y, row in enumerate(matrix)
        for x, filled in enumerate(row)
        if filled
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        'shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="white"/>'
        f'<path d="{path}"/></svg>'
    )
    return "data:image/svg+xml;base64," + b64encode(svg.encode("ascii")).decode("ascii")


def register_qr(app, db, people):
    with app.app_context(), db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS qr_windows(
            event INTEGER PRIMARY KEY REFERENCES events(id),
            practice INTEGER NOT NULL DEFAULT 0,
            code TEXT, closes_at TEXT)""")

    app.jinja_env.globals["qr_enabled"] = lambda event: qr_enabled(db(), event)

    def example():
        return (
            db()
            .execute("""SELECT q.event FROM qr_windows q
            JOIN events e ON e.id=q.event WHERE q.practice=1 AND e.cancelled_at IS NULL
            ORDER BY q.event DESC LIMIT 1""")
            .fetchone()
        )

    def detail(event, required=True):
        meeting = db().execute("SELECT * FROM events WHERE id=?", (event,)).fetchone()
        if not meeting and required:
            abort(404)
        window = (
            db().execute("SELECT * FROM qr_windows WHERE event=?", (event,)).fetchone()
        )
        return meeting, window

    def require_secretary():
        if g.person != "maya":
            abort(403)

    def show(view, **context):
        return render_template(
            "qr_attendance.html",
            page="qr_attendance",
            view=view,
            people=people,
            pages_demo=request.host == "chapter.invalid",
            **context,
        )

    @app.get("/qr-attendance")
    def qr_attendance():
        practice = example()
        events = (
            db()
            .execute(
                """SELECT e.id,e.title,e.starts FROM events e
            LEFT JOIN qr_windows q ON q.event=e.id
            WHERE e.cancelled_at IS NULL AND COALESCE(q.practice,0)=0
            ORDER BY ABS(julianday(e.starts) - julianday(?)), e.id DESC LIMIT 20""",
                (now_utc().astimezone(EASTERN).isoformat()[:16],),
            )
            .fetchall()
            if g.person == "maya"
            else ()
        )
        return show("guide", demo_started=bool(practice), events=events)

    @app.post("/qr-attendance/try")
    def start_qr_example():
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            practice = example()
            if practice:
                event = practice["event"]
            else:
                instant = now_utc().astimezone(EASTERN)
                event = con.execute(
                    """INSERT INTO events(
                    title,place,starts,author,attendance_category,academic_term)
                    VALUES('QR practice meeting','Chapter room',?,'jordan','optional',?)""",
                    (instant.strftime("%Y-%m-%dT%H:%M"), current_term(instant)),
                ).lastrowid
                con.execute(
                    "INSERT INTO qr_windows(event,practice) VALUES(?,1)", (event,)
                )
        session["person"] = "maya"
        return redirect(url_for("qr_secretary", event=event))

    @app.post("/meeting/<int:event>/qr-practice/<role>")
    def qr_practice_role(event, role):
        meeting, window = detail(event)
        if not window or not window["practice"] or role not in ("member", "secretary"):
            abort(404)
        if role == "secretary":
            session["person"] = "maya"
            return redirect(url_for("qr_secretary", event=event))
        session["person"] = "alex"
        code = (
            window["code"]
            if not meeting["cancelled_at"] and active_window(window, now_utc())
            else None
        )
        return redirect(url_for("qr_member", event=event, code=code))

    @app.route("/meeting/<int:event>/qr", methods=["GET", "POST"])
    def qr_secretary(event):
        require_secretary()
        if request.method == "POST":
            with db() as con:
                con.execute("BEGIN IMMEDIATE")
                meeting, window = detail(event)
                action = request.form.get("action")
                if meeting["cancelled_at"]:
                    flash("This event was cancelled. Check-in is closed.")
                elif action == "open":
                    code = secrets.token_hex(6).upper()
                    closes_at = (now_utc() + WINDOW).isoformat()
                    con.execute(
                        """INSERT INTO qr_windows(event,code,closes_at) VALUES(?,?,?)
                        ON CONFLICT(event) DO UPDATE SET code=excluded.code,closes_at=excluded.closes_at""",
                        (event, code, closes_at),
                    )
                    flash("QR check-in is open for 10 minutes.")
                elif action == "close" and window:
                    con.execute(
                        "UPDATE qr_windows SET code=NULL,closes_at=NULL WHERE event=?",
                        (event,),
                    )
                    flash("QR check-in closed. Saved attendance is in the roster.")
                else:
                    abort(400)
            return redirect(url_for("qr_secretary", event=event))

        meeting, window = detail(event)
        active = not meeting["cancelled_at"] and active_window(window, now_utc())
        scan_link = (
            url_for("qr_member", event=event, code=window["code"]) if active else None
        )
        image = None
        manual_code = None
        expiry = None
        if active:
            if request.host == "chapter.invalid":
                scan_url = PAGES_URL + "?" + urlencode({"route": scan_link})
            else:
                scan_url = request.url_root.rstrip("/") + scan_link
            image = scan_image(scan_url)
            manual_code = "-".join(window["code"][i : i + 4] for i in range(0, 12, 4))
            expiry = datetime.fromisoformat(window["closes_at"]).astimezone(EASTERN)
        arrivals = (
            db()
            .execute(
                """SELECT m.person, m.value AS mark, c.at
            FROM marks m JOIN changes c ON c.id=(
                SELECT newest.id FROM changes newest WHERE newest.event=m.event AND newest.person=m.person
                AND newest.reason=? AND newest.actor=m.person AND newest.value='Present'
                ORDER BY newest.id DESC LIMIT 1)
            WHERE m.event=?
            ORDER BY c.id DESC""",
                (QR_RECORD, event),
            )
            .fetchall()
        )
        return show(
            "secretary",
            meeting=meeting,
            practice=bool(window and window["practice"]),
            active=active,
            enabled=bool(window),
            image=image,
            code=manual_code,
            scan_link=scan_link,
            expiry=expiry,
            arrivals=arrivals,
        )

    @app.route("/meeting/<int:event>/qr-check-in", methods=["GET", "POST"])
    def qr_member(event):
        if people[g.person][1] == "Alumni":
            abort(403)
        if request.method == "POST":
            with db() as con:
                con.execute("BEGIN IMMEDIATE")
                meeting, window = detail(event)
                code = normalize_code(request.form.get("code", ""))
                instant = now_utc()
                if meeting["cancelled_at"] or not active_window(window, instant):
                    flash("Check-in is closed. Ask the Secretary to open a new code.")
                elif not code or not secrets.compare_digest(code, window["code"]):
                    flash(
                        "That code does not match. Scan the current QR or enter the code on the screen."
                    )
                elif (
                    meeting["attendance_category"] in RESTRICTED
                    and not con.execute(
                        "SELECT 1 FROM event_required WHERE event=? AND person=?",
                        (event, g.person),
                    ).fetchone()
                ):
                    flash(
                        "You are outside this event’s attendance roster. Ask the Secretary to verify it."
                    )
                else:
                    result = con.execute(
                        "INSERT INTO marks VALUES(?,?,'Present') ON CONFLICT(event,person) DO NOTHING",
                        (event, g.person),
                    )
                    if result.rowcount:
                        con.execute(
                            """INSERT INTO changes(event,person,actor,previous,value,reason,at)
                            VALUES(?,?,?,'Unmarked','Present',?,?)""",
                            (
                                event,
                                g.person,
                                g.person,
                                QR_RECORD,
                                instant.astimezone(EASTERN).isoformat(),
                            ),
                        )
                        flash("Check-in recorded. Your attendance is marked Present.")
                    else:
                        flash(
                            "You already have an attendance mark. Ask the Secretary if it needs a correction."
                        )
            return redirect(url_for("qr_member", event=event))

        meeting, window = detail(event, required=False)
        if not meeting:
            return show("unavailable"), 404
        active = not meeting["cancelled_at"] and active_window(window, now_utc())
        mark = (
            db()
            .execute(
                "SELECT value FROM marks WHERE event=? AND person=?", (event, g.person)
            )
            .fetchone()
        )
        if meeting["attendance_category"] in RESTRICTED:
            eligible = (
                db()
                .execute(
                    "SELECT 1 FROM event_required WHERE event=? AND person=?",
                    (event, g.person),
                )
                .fetchone()
                is not None
            )
        else:
            eligible = True
        return show(
            "member",
            meeting=meeting,
            active=active,
            mark=mark["value"] if mark else None,
            code=normalize_code(request.args.get("code", "")),
            eligible=eligible,
            practice=bool(window and window["practice"]),
        )
