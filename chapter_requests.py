"""Service-hour and meeting-excuse workflows for the chapter pilot."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for


EASTERN = ZoneInfo("America/New_York")
REVIEWER = {"service": "riley", "excuse": "maya"}
ENDPOINT = {"service": "service", "excuse": "excuses"}


def register_requests(app, db, people):
    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS chapter_requests(
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL CHECK (kind IN ('service','excuse')),
                person TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending'
                    CHECK (status IN ('Pending','Approved','Declined')),
                event INTEGER REFERENCES events(id),
                title TEXT,
                minutes INTEGER,
                service_date TEXT,
                details TEXT NOT NULL,
                submitted_at TEXT NOT NULL,
                reviewed_by TEXT,
                reviewed_at TEXT,
                review_note TEXT,
                submission_key TEXT NOT NULL,
                UNIQUE(person, submission_key)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_open_excuse
              ON chapter_requests(person,event)
              WHERE kind='excuse' AND status IN ('Pending','Approved');
        """)

    def records(kind, condition, values):
        return db().execute(f"""
            SELECT q.*, e.title AS meeting, e.starts AS meeting_time FROM chapter_requests q
            LEFT JOIN events e ON e.id=q.event
            WHERE q.kind=? AND {condition} ORDER BY q.id DESC
        """, (kind, *values)).fetchall()

    def show(kind, error=None):
        today = datetime.now(EASTERN).date()
        reviewer = g.person == REVIEWER[kind]
        mine = records(kind, "q.person=?", (g.person,))
        events = db().execute("SELECT * FROM events WHERE cancelled_at IS NULL ORDER BY starts DESC,id DESC").fetchall() if kind=="excuse" else []
        selected = request.values.get("event", type=int)
        return render_template("requests.html", page=ENDPOINT[kind], kind=kind,
            today=today, people=people, e=None, error=error, mine=mine, meetings=events,
            selected=selected, officer=reviewer, submission_key=request.form.get("submission_key") or uuid4().hex,
            queue=records(kind,"q.status='Pending'",()) if reviewer else [],
            reviewed=records(kind,"q.status!='Pending'",()) if reviewer else [],
            approved_minutes=sum(r["minutes"] or 0 for r in mine if r["status"]=="Approved"))

    @app.get("/service")
    def service():
        return show("service")

    @app.get("/excuses")
    def excuses():
        return show("excuse")

    @app.post("/service")
    def submit_service():
        title = request.form.get("title", "").strip()
        service_date = request.form.get("service_date","")
        try:
            day = date.fromisoformat(service_date)
            hours = Decimal(request.form.get("hours", ""))
            if not hours.is_finite() or not Decimal(0) < hours <= 24:
                raise ValueError
            minutes = hours * 60
            if minutes != minutes.to_integral_value():
                raise ValueError
        except (ValueError, InvalidOperation, OverflowError):
            return show("service", "Enter a valid service date and up to 24 hours in whole minutes."), 422
        if day > datetime.now(EASTERN).date() or not 1 <= len(title) <= 100:
            return show("service", "Enter the activity name and a date on or before today."), 422
        return submit("service", title=title, minutes=int(minutes), service_date=day.isoformat())

    @app.post("/excuses")
    def submit_excuse():
        event = request.form.get("event", type=int)
        if not db().execute("SELECT 1 FROM events WHERE id=? AND cancelled_at IS NULL", (event,)).fetchone():
            return show("excuse", "Choose a meeting on the chapter calendar."), 422
        return submit("excuse", event=event)

    def submit(kind, event=None, title=None, minutes=None, service_date=None):
        details = request.form.get("details","").strip()
        key = request.form.get("submission_key","")
        if not 1 <= len(details) <= 600:
            return show(kind, "Add a short description of up to 600 characters."), 422
        if len(key) != 32 or not all(c in "0123456789abcdef" for c in key):
            abort(400)
        try:
            with db() as con:
                con.execute("""INSERT INTO chapter_requests
                    (kind,person,event,title,minutes,service_date,details,submitted_at,submission_key)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (kind,g.person,event,title,minutes,service_date,details,datetime.now(EASTERN).isoformat(),key))
            flash("Service entry submitted for review." if kind=="service" else "Excuse sent to the Secretary.")
        except sqlite3.IntegrityError:
            # A retried submission or a second open excuse for this meeting.
            flash("You already have an entry for this submission.")
        return redirect(url_for(ENDPOINT[kind]))

    @app.post("/service/<int:entry>/review")
    def review_service(entry):
        return review("service", entry)

    @app.post("/excuses/<int:entry>/review")
    def review_excuse(entry):
        return review("excuse", entry)

    def review(kind, entry):
        if g.person != REVIEWER[kind]:
            abort(403)
        decision = request.form.get("decision")
        note = request.form.get("note","").strip()
        if decision not in ("Approved","Declined") or len(note)>300:
            abort(400)
        if decision=="Declined" and not note:
            return show(kind, "Add a note so the member knows why the entry was declined."), 422
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            item = con.execute("SELECT * FROM chapter_requests WHERE id=? AND kind=?", (entry,kind)).fetchone()
            if not item:
                abort(404)
            if item["status"]!="Pending":
                flash("This entry has already been reviewed.")
                return redirect(url_for(ENDPOINT[kind]))
            if kind=="excuse" and decision=="Approved" and con.execute(
                "SELECT cancelled_at FROM events WHERE id=?", (item["event"],)).fetchone()[0]:
                return show(kind, "This meeting was cancelled. Close the request with a note."), 422
            now = datetime.now(EASTERN).isoformat()
            con.execute("""UPDATE chapter_requests SET status=?,reviewed_by=?,reviewed_at=?,review_note=?
                WHERE id=?""",(decision,g.person,now,note,entry))
            if kind=="excuse" and decision=="Approved":
                mark = con.execute("SELECT value FROM marks WHERE event=? AND person=?",
                    (item["event"],item["person"])).fetchone()
                previous = mark["value"] if mark else "Unmarked"
                if previous not in ("Present","Late","Excused"):
                    con.execute("INSERT OR REPLACE INTO marks VALUES(?,?,?)",(item["event"],item["person"],"Excused"))
                    con.execute("""INSERT INTO changes(event,person,actor,previous,value,reason,at)
                        VALUES(?,?,?,?,?,?,?)""",(item["event"],item["person"],g.person,previous,"Excused",
                        "Excuse approval recorded by the Secretary",now))
        flash("Review saved.")
        return redirect(url_for(ENDPOINT[kind]))
