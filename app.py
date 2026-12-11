from calendar import Calendar
from datetime import date
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import (
    send_from_directory,
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from waitress import serve

from attendance_policy import LIMITS, RESTRICTED, attendance_warnings, current_term
from transitions import register_transitions
from chapter_minutes import register_minutes
from officers import register_officers
from chapter_ballots import next_motion_notice, next_open_vote, register_ballots
from bylaw_agenda import register_bylaw_agenda
from seed_demo import seed_warning_member
from chapter_progress import register_progress
from chapter_dues import register_dues
from chapter_board import register_board
from chapter_requests import EXCUSE_EVENT_TYPES, register_requests
from chapter_settings import register_settings
from chapter_community import ALUMNI, register_community
from chapter_roster import register_roster
from chapter_qr import qr_enabled, register_qr

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("HUB_DATA", ROOT / ".demo-data"))
DATA.mkdir(exist_ok=True)
key = DATA / "session.key"
if not key.exists():
    key.write_bytes(secrets.token_bytes(32))
    key.chmod(0o600)
app = Flask(__name__)
app.jinja_env.globals["attendance_limits"] = LIMITS
app.jinja_env.globals["scoped_attendance_categories"] = RESTRICTED
app.secret_key = key.read_bytes()
app.config.update(MAX_CONTENT_LENGTH=16384, SESSION_COOKIE_SAMESITE="Lax")
people = {
    "alex": ("Alex Morgan", "Member"),
    "jamie": ("Jamie Parker", "Member"),
    "maya": ("Maya Chen", "Secretary"),
    "jordan": ("Jordan Ellis", "President"),
    "sam": ("Sam Rivera", "Member"),
    "riley": ("Riley Brooks", "Social Service Officer"),
    "taylor": ("Taylor Morgan", "Scholarship Chair"),
    "casey": ("Casey Lane", "Vice President"),
    "lee": ("Lee Carter", "Treasurer"),
}
accounts = {**people, **ALUMNI}
VISITOR_ROUTES = {"public_site", "public_calendar_download", "demo_login", "static"}
ALUMNI_ROUTES = VISITOR_ROUTES | {"alumni_workspace", "settings", "switch", "sign_out"}
QR_RETURN = re.compile(
    r"(?:/qr-attendance|/meeting/[0-9]+/qr-check-in(?:\?code=[0-9A-F]{12})?)\Z"
)
zone = ZoneInfo("America/New_York")


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DATA / "chapter.sqlite")
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close(_):
    if "db" in g:
        g.db.close()


with app.app_context():
    con = db()
    con.executescript("""
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,title TEXT,place TEXT,starts TEXT,author TEXT);
        CREATE TABLE IF NOT EXISTS responses(event INTEGER,person TEXT,value TEXT,PRIMARY KEY(event,person));
        CREATE TABLE IF NOT EXISTS marks(event INTEGER,person TEXT,value TEXT,PRIMARY KEY(event,person));
        CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY,event INTEGER,person TEXT,actor TEXT,
            previous TEXT,value TEXT,reason TEXT,at TEXT);
    """)
    con.execute("BEGIN IMMEDIATE")
    columns = {column[1] for column in con.execute("PRAGMA table_info(events)")}
    if "cancelled_at" not in columns:
        con.execute("ALTER TABLE events ADD COLUMN cancelled_at TEXT")
        con.execute("ALTER TABLE events ADD COLUMN cancel_reason TEXT")
    if "attendance_category" not in columns:
        con.execute("ALTER TABLE events ADD COLUMN attendance_category TEXT")
    if "academic_term" not in columns:
        con.execute("ALTER TABLE events ADD COLUMN academic_term TEXT")
    if "excuse_event_type" not in columns:
        con.execute(
            "ALTER TABLE events ADD COLUMN excuse_event_type TEXT NOT NULL DEFAULT 'standard'"
        )
    con.execute("""CREATE TABLE IF NOT EXISTS event_required(
        event INTEGER NOT NULL REFERENCES events(id), person TEXT NOT NULL,
        PRIMARY KEY(event, person))""")
    if not con.execute("SELECT 1 FROM events").fetchone():
        today = datetime.now(zone)
        for days, title, place, category in [
            (0, "Chapter meeting", "Chapter room", "chapter"),
            (2, "Campus service morning", "Panther Plaza", None),
        ]:
            start = (today + timedelta(days=days)).replace(
                hour=19 if not days else 9, minute=0
            )
            con.execute(
                """INSERT INTO events(title,place,starts,author,attendance_category,academic_term)
                   VALUES(?,?,?,?,?,?)""",
                (
                    title,
                    place,
                    start.strftime("%Y-%m-%dT%H:%M"),
                    "jordan",
                    category,
                    current_term(start),
                ),
            )
    con.commit()


@app.template_filter("date")
def datefmt(value, fmt):
    return datetime.fromisoformat(value).strftime(fmt)


@app.before_request
def identity():
    endpoint = request.endpoint
    if (
        "person" not in session
        and not session.get("signed_out")
        and endpoint not in (None, "static", "scholarship")
    ):
        if endpoint in VISITOR_ROUTES or endpoint == "qr_member":
            session["signed_out"] = True
        else:
            session["person"] = "alex"
    g.person = session.get("person")
    if g.person not in accounts:
        g.person = None
    if endpoint and not g.person and endpoint not in VISITOR_ROUTES:
        destination = request.full_path.rstrip("?")
        return redirect(
            url_for("demo_login", next=destination)
            if QR_RETURN.fullmatch(destination)
            else url_for("demo_login")
        )
    if endpoint and g.person in ALUMNI and endpoint not in ALUMNI_ROUTES:
        if endpoint == "home":
            return redirect(url_for("alumni_workspace"))
        abort(403)
    if request.method == "POST":
        if request.form.get("csrf") != session.get("csrf") or not session.get("csrf"):
            abort(403)
    session.setdefault("csrf", secrets.token_urlsafe(20))


@app.context_processor
def handoff_navigation():
    has_handoffs = g.person in people and bool(
        db()
        .execute(
            "SELECT 1 FROM officer_handoffs WHERE recipient=? LIMIT 1", (g.person,)
        )
        .fetchone()
    )
    return {"accounts": accounts, "has_handoffs": has_handoffs}


@app.get("/")
def home():
    return display("week")


@app.get("/calendar")
def calendar():
    return display("calendar")


@app.get("/attendance")
def attendance():
    return display("attendance")


@app.get("/attendance-example")
def attendance_example():
    return render_template(
        "attendance_example.html", page="attendance_example", people=people
    )


@app.get("/meeting/<int:event>")
def meeting(event):
    return display("meeting", event)


def display(page, event=None):
    rows = (
        db()
        .execute(
            """SELECT e.*,r.value response,m.value mark,
        EXISTS(SELECT 1 FROM event_required er WHERE er.event=e.id AND er.person=?) required_for_member
        FROM events e
        LEFT JOIN responses r ON r.event=e.id AND r.person=?
        LEFT JOIN marks m ON m.event=e.id AND m.person=? ORDER BY starts,id""",
            (g.person, g.person, g.person),
        )
        .fetchall()
    )
    today = datetime.now(zone).date()
    now = datetime.now(zone).strftime("%Y-%m-%dT%H:%M")
    week = [
        r
        for r in rows
        if not r["cancelled_at"]
        and today.isoformat()
        <= r["starts"][:10]
        < (today + timedelta(days=7)).isoformat()
    ]
    featured = next((r for r in week if r["starts"] >= now), None)
    selected = next((r for r in rows if r["id"] == event), None)
    if page == "meeting" and not selected:
        abort(404)
    marks = {
        r["person"]: r["value"]
        for r in db().execute("SELECT * FROM marks WHERE event=?", (event,))
    }
    changes = (
        db()
        .execute(
            """SELECT c.*,e.title FROM changes c JOIN events e ON e.id=c.event
        WHERE (c.person=? OR ?='maya') AND (? IS NULL OR c.event=?) ORDER BY c.id DESC LIMIT 8""",
            (g.person, g.person, event, event),
        )
        .fetchall()
    )
    try:
        selected_day = (
            date.fromisoformat(request.args["day"]) if "day" in request.args else None
        )
        month = (
            date.fromisoformat(request.args["month"] + "-01")
            if "month" in request.args
            else (selected_day or today).replace(day=1)
        )
        previous = (month - timedelta(days=1)).strftime("%Y-%m")
        following = (month + timedelta(days=32)).strftime("%Y-%m")
        weeks = Calendar(firstweekday=6).monthdatescalendar(month.year, month.month)
    except (ValueError, OverflowError):
        abort(400)
    agenda = rows if page == "calendar" else week
    if page == "calendar" and selected_day:
        agenda = [r for r in rows if r["starts"][:10] == selected_day.isoformat()]
    replies = {
        r["person"]: r["value"]
        for r in db().execute("SELECT * FROM responses WHERE event=?", (event,))
    }
    announcement = (
        db()
        .execute(
            "SELECT * FROM announcements ORDER BY pinned DESC, published DESC, id DESC LIMIT 1"
        )
        .fetchone()
        if page == "week"
        else None
    )
    actions = []
    if page == "week":
        unanswered = [r for r in week if not r["response"] and r["starts"] >= now]
        if unanswered:
            actions.append(
                (
                    "calendar-check",
                    "Respond to an event",
                    unanswered[0]["title"],
                    url_for("meeting", event=unanswered[0]["id"]),
                )
            )
        motion = next_open_vote(db(), g.person)
        if motion:
            actions.append(
                (
                    "circle-check",
                    "Vote on a chapter motion",
                    motion["title"],
                    url_for("votes", _anchor=f"motion-{motion['id']}"),
                )
            )
        upcoming_vote = next_motion_notice(db(), g.person)
        if upcoming_vote:
            actions.append(
                (
                    "calendar-days",
                    "Upcoming chapter vote",
                    upcoming_vote["title"],
                    url_for("votes", _anchor=f"motion-{upcoming_vote['id']}"),
                )
            )
        officer_tasks = (
            db()
            .execute(
                "SELECT COUNT(*) FROM officer_tasks WHERE assigned=? AND status!='Complete'",
                (g.person,),
            )
            .fetchone()[0]
        )
        if officer_tasks:
            actions.insert(
                0,
                (
                    "clipboard-list",
                    "Officer assignments",
                    f"{officer_tasks} open",
                    "/officers",
                ),
            )
        if g.person in ("maya", "riley"):
            kind = "excuse" if g.person == "maya" else "service"
            count = (
                db()
                .execute(
                    "SELECT COUNT(*) FROM chapter_requests WHERE status='Pending' AND kind=?",
                    (kind,),
                )
                .fetchone()[0]
            )
            if count:
                actions.insert(
                    0,
                    (
                        "clipboard-list",
                        "Review requests",
                        f"{count} awaiting your decision",
                        "/excuses" if kind == "excuse" else "/service",
                    ),
                )
    active_term = current_term(today)
    terms = sorted(
        {r["academic_term"] for r in rows if r["mark"] and r["academic_term"]}
        | {active_term}
    )
    selected_term = (
        request.args.get("term", active_term) if page == "attendance" else active_term
    )
    if selected_term not in terms:
        selected_term = active_term
    alerts = (
        attendance_warnings(rows, selected_term, datetime.now(zone))
        if page in ("week", "attendance")
        else []
    )
    unclassified_absences = (
        sum(
            1
            for row in rows
            if not row["attendance_category"]
            and row["mark"] in ("Absent", "Excused")
            and not row["cancelled_at"]
            and row["starts"] <= now
            and (
                row["academic_term"]
                or current_term(date.fromisoformat(row["starts"][:10]))
            )
            == selected_term
        )
        if page == "attendance"
        else 0
    )
    required_for_event = (
        {
            r[0]
            for r in db().execute(
                "SELECT person FROM event_required WHERE event=?", (event,)
            )
        }
        if event
        else set()
    )
    return render_template(
        "hub.html",
        can_view_committee_report=bool(
            selected
            and selected["attendance_category"] == "committee"
            and (
                g.person in ("maya", "jordan")
                or db()
                .execute(
                    "SELECT 1 FROM committee_reports WHERE event=? AND head=?",
                    (event, g.person),
                )
                .fetchone()
            )
        ),
        alerts=alerts,
        attendance_term=selected_term,
        attendance_terms=terms,
        unclassified_absences=unclassified_absences,
        required_for_event=required_for_event,
        featured=featured,
        actions=actions,
        replies=replies,
        announcement=announcement,
        page=page,
        rows=rows,
        week=week,
        e=selected,
        people=people,
        agenda=agenda,
        selected_day=selected_day,
        weeks=weeks,
        month=month,
        previous=previous,
        following=following,
        event_days={r["starts"][:10] for r in rows},
        marks=marks,
        changes=changes,
        today=today,
        until=today + timedelta(days=6),
    )


@app.post("/switch")
def switch():
    person = request.form.get("person")
    if person not in accounts:
        abort(400)
    session["person"] = person
    if person in ALUMNI:
        return redirect(url_for("alumni_workspace"))
    if person == "jamie":
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            seed_warning_member(con, datetime.now(zone))
        return redirect(url_for("attendance"))
    event = request.form.get("event", type=int)
    page = request.form.get("page")
    if page == "officers" and people[person][1] != "Member":
        page = "officer_desk"
    elif page == "progress" and person == "casey":
        page = "progress"
    elif page not in (
        "calendar",
        "attendance",
        "service",
        "excuses",
        "directory",
        "board",
        "resources",
        "dues",
        "budget",
        "votes",
        "minutes",
        "handoffs",
        "settings",
    ):
        page = "home"
    return redirect(url_for("meeting", event=event) if event else url_for(page))


@app.route("/login", methods=["GET", "POST"])
def demo_login():
    next_path = request.values.get("next", "")
    next_path = next_path if QR_RETURN.fullmatch(next_path) else ""
    if request.method == "POST":
        person = request.form.get("person")
        if person not in ("alex", "maya", "avery") or (next_path and person in ALUMNI):
            abort(400)
        session.clear()
        session["person"] = person
        if next_path:
            return redirect(next_path)
        return redirect(
            url_for(
                {
                    "alex": "home",
                    "maya": "attendance_roster",
                    "avery": "alumni_workspace",
                }[person]
            )
        )
    return render_template("login.html", page="login", next_path=next_path)


@app.post("/sign-out")
def sign_out():
    session.clear()
    session["signed_out"] = True
    return redirect(url_for("public_site"))


def classification_from_form(starts, previous_event_type="standard"):
    category = request.form.get("attendance_category", "").strip() or None
    if category not in LIMITS and category not in (None, "optional"):
        abort(400)
    event_type = request.form.get("excuse_event_type", previous_event_type)
    if event_type not in EXCUSE_EVENT_TYPES:
        abort(400)
    term = request.form.get("academic_term", "").strip() or current_term(starts)
    if not re.fullmatch(r"(Spring|Summer|Fall) [0-9]{4}", term):
        flash(
            "Enter a semester such as Fall 2026, or leave it blank to use the event date."
        )
        abort(400)
    required = (
        set(request.form.getlist("required_people"))
        if category in RESTRICTED
        else set()
    )
    if not required and category in RESTRICTED:
        flash("Select the members required to attend this meeting.")
        abort(400)
    if not required.issubset(people):
        abort(400)
    return category, term, required, event_type


def save_required_members(con, event, members):
    con.execute("DELETE FROM event_required WHERE event=?", (event,))
    con.executemany(
        "INSERT INTO event_required(event, person) VALUES(?, ?)",
        ((event, member) for member in members),
    )


@app.post("/meeting/<int:event>/classification")
def classify_meeting(event):
    if g.person != "jordan":
        abort(403)
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT starts,excuse_event_type FROM events WHERE id=?", (event,)
        ).fetchone()
        if not row:
            abort(404)
        category, term, required, event_type = classification_from_form(
            datetime.fromisoformat(row["starts"]), row["excuse_event_type"]
        )
        con.execute(
            "UPDATE events SET attendance_category=?,academic_term=?,excuse_event_type=? WHERE id=?",
            (category, term, event_type, event),
        )
        save_required_members(con, event, required)
    flash("Attendance classification saved.")
    return redirect(url_for("meeting", event=event))


@app.post("/publish")
def publish():
    if g.person != "jordan":
        abort(403)
    title, place, starts = [
        request.form.get(k, "").strip() for k in ("title", "place", "starts")
    ]
    try:
        start = datetime.strptime(starts, "%Y-%m-%dT%H:%M")
    except ValueError:
        abort(400)
    if not all(0 < len(v) <= 100 for v in (title, place)):
        abort(400)
    category, term, required, event_type = classification_from_form(start)
    with db() as con:
        event = con.execute(
            """INSERT INTO events(title,place,starts,author,attendance_category,academic_term,excuse_event_type)
               VALUES(?,?,?,?,?,?,?)""",
            (title, place, starts, g.person, category, term, event_type),
        ).lastrowid
        save_required_members(con, event, required)
    flash("Meeting published to the chapter calendar.")
    return redirect(url_for("meeting", event=event))


@app.post("/meeting/<int:event>/<action>")
def record(event, action):
    con = db()
    with con:
        con.execute("BEGIN IMMEDIATE")
        meeting_row = con.execute(
            "SELECT * FROM events WHERE id=?", (event,)
        ).fetchone()
        if not meeting_row:
            abort(404)
        if meeting_row["cancelled_at"]:
            flash("This event was cancelled. The attendance record is closed.")
            return redirect(url_for("meeting", event=event))
        person = g.person
        value = request.form.get("value")
        if action == "rsvp" and value in ("Going", "Can't go"):
            con.execute(
                "INSERT OR REPLACE INTO responses VALUES(?,?,?)", (event, person, value)
            )
            flash("RSVP saved.")
        elif action in ("check-in", "roll"):
            reason = "Member check-in"
            if action == "roll":
                if person != "maya":
                    abort(403)
                person = request.form.get("person")
                reason = request.form.get("reason", "").strip()
                if (
                    person not in people
                    or value not in ("Present", "Late", "Absent", "Excused")
                    or not 1 <= len(reason) <= 200
                ):
                    abort(400)
            else:
                if qr_enabled(con, event):
                    flash("Use the Secretary’s QR code or meeting code to check in.")
                    return redirect(url_for("meeting", event=event))
                value = "Present"
            old = con.execute(
                "SELECT value FROM marks WHERE event=? AND person=?", (event, person)
            ).fetchone()
            if not old or (action == "roll" and old[0] != value):
                con.execute(
                    "INSERT OR REPLACE INTO marks VALUES(?,?,?)", (event, person, value)
                )
                con.execute(
                    "INSERT INTO changes VALUES(NULL,?,?,?,?,?,?,?)",
                    (
                        event,
                        person,
                        g.person,
                        old[0] if old else "Unmarked",
                        value,
                        reason,
                        datetime.now(zone).isoformat(),
                    ),
                )
                flash("Attendance saved.")
            else:
                flash("Attendance already recorded.")
        else:
            abort(400)
    return redirect(url_for("meeting", event=event))


register_dues(app, people)
register_board(app, db, people)
register_requests(app, db, people)
register_officers(app, db, people)
register_ballots(app, db, people)
register_progress(app, db, people)
register_minutes(app, db, people)
register_transitions(app, db, people)
register_bylaw_agenda(app, db, people)
register_settings(app, db)
register_community(app, db, people)
register_roster(app, db, people)
register_qr(app, db, people)


@app.post("/meeting/<int:event>/cancel")
def cancel_event(event):
    if g.person != "jordan":
        abort(403)
    reason = request.form.get("reason", "").strip()
    if not 1 <= len(reason) <= 200:
        abort(400)
    with db() as con:
        changed = con.execute(
            """UPDATE events SET cancelled_at=?,cancel_reason=?
            WHERE id=? AND cancelled_at IS NULL""",
            (datetime.now(zone).isoformat(), reason, event),
        )
    if (
        not changed.rowcount
        and not db().execute("SELECT id FROM events WHERE id=?", (event,)).fetchone()
    ):
        abort(404)
    flash("Event cancelled. Members can see the reason on the calendar.")
    return redirect(url_for("meeting", event=event))


@app.get("/meeting/<int:event>/calendar.ics")
def event_reminder(event):
    from flask import Response
    from datetime import timezone

    row = db().execute("SELECT * FROM events WHERE id=?", (event,)).fetchone()
    if not row:
        abort(404)

    def escape(value):
        return (
            value.replace(chr(92), chr(92) * 2)
            .replace(",", chr(92) + ",")
            .replace(";", chr(92) + ";")
            .replace("\r", "")
            .replace("\n", chr(92) + "n")
        )

    def utcstamp(value):
        return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    start = datetime.fromisoformat(row["starts"]).replace(tzinfo=zone)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Kappa Eta//Chapter Hub Demo//EN",
        "BEGIN:VEVENT",
        f"UID:meeting-{event}@kappa-eta.demo",
        f"DTSTAMP:{utcstamp(datetime.now(zone))}",
        f"DTSTART:{utcstamp(start)}",
        f"SUMMARY:{escape(row['title'])}",
        f"LOCATION:{escape(row['place'])}",
    ]
    if row["cancelled_at"]:
        lines.append("STATUS:CANCELLED")
    else:
        lines.extend(
            [
                "BEGIN:VALARM",
                "TRIGGER:-PT30M",
                "ACTION:DISPLAY",
                "DESCRIPTION:Chapter event in 30 minutes",
                "END:VALARM",
            ]
        )
    lines.extend(["END:VEVENT", "END:VCALENDAR"])
    folded = []
    for line in lines:
        part = ""
        for char in line:
            if len((part + char).encode()) > 75:
                folded.append(part)
                part = " "
            part += char
        folded.append(part)
    return Response(
        "\r\n".join(folded) + "\r\n",
        mimetype="text/calendar",
        headers={
            "Content-Disposition": f'attachment; filename="chapter-event-{event}.ics"'
        },
    )


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def explain_problem(error):
    heading, explanation = {
        400: (
            "Check the entry",
            "Go back to the form and check the date, amount, and required fields.",
        ),
        403: (
            "Action unavailable",
            "Check the selected demo account. For an expired form, reopen the page and try again.",
        ),
        404: (
            "Page unavailable",
            "This link does not point to an existing chapter page or event.",
        ),
    }[error.code]
    return render_template(
        "problem.html",
        page="problem",
        people=people,
        heading=heading,
        explanation=explanation,
    ), error.code


@app.get("/<path:asset>")
def scholarship(asset):
    return send_from_directory(ROOT / "scholarship", asset)


if __name__ == "__main__":
    serve(
        app, host=os.getenv("HUB_HOST", "0.0.0.0"), port=int(os.getenv("PORT", "4178"))
    )
