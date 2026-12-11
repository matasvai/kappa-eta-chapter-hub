"""Versioned chapter meeting minutes."""
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

EASTERN = ZoneInfo("America/New_York")


def register_minutes(app, db, people):
    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS meeting_minutes (
                event INTEGER NOT NULL REFERENCES events(id),
                revision INTEGER NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('Draft','Published')),
                body TEXT NOT NULL, author TEXT NOT NULL, saved_at TEXT NOT NULL,
                PRIMARY KEY(event,revision)
            );
        """)

    def render_minutes(event=None, error=None, edited_body=None, submitted_revision=None):
        con = db()
        secretary = g.person=="maya"
        meetings = con.execute("SELECT id,title,starts FROM events ORDER BY starts DESC,id DESC").fetchall() if secretary else []
        archive = con.execute("""SELECT e.id,e.title,e.starts,m.state,m.saved_at FROM events e
            JOIN meeting_minutes m ON e.id=m.event WHERE m.revision=(
                SELECT max(n.revision) FROM meeting_minutes n WHERE n.event=e.id AND (? OR n.state='Published'))
            ORDER BY e.starts DESC,e.id DESC""",(secretary,)).fetchall()
        selected = None
        versions = []
        if event is not None:
            selected = con.execute("SELECT id,title,starts FROM events WHERE id=?", (event,)).fetchone()
            if not selected:
                abort(404)
            versions = con.execute("""SELECT * FROM meeting_minutes WHERE event=? AND (? OR state='Published')
                ORDER BY revision DESC""", (event,secretary)).fetchall()
        published = next((row for row in versions if row["state"]=="Published"),None)
        latest = versions[0] if versions else None
        return render_template("minutes.html",page="minutes",people=people,e=None,
            secretary=secretary, meetings=meetings, archive=archive, selected=selected,
            versions=versions, latest=latest, published=published, error=error,
            edited_body=edited_body, submitted_revision=submitted_revision)

    @app.get("/minutes")
    def minutes():
        raw = request.args.get('event')
        if raw is None or raw=="":
            return render_minutes()
        event = request.args.get("event",type=int)
        if event is None:
            abort(400)
        return render_minutes(event)

    @app.post("/minutes/<int:event>")
    def save_minutes(event):
        if g.person!="maya":
            abort(403)
        revision = request.form.get("revision",type=int)
        body = request.form.get("body","").strip()
        state = request.form.get("state")
        if state not in ("Published","Draft") or revision is None:
            abort(400)
        if not 1<=len(body)<=6000:
            return render_minutes(event,"Enter meeting minutes of up to 6,000 characters.",body,revision),422
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("SELECT id FROM events WHERE id=?", (event,)).fetchone():
                abort(404)
            current = con.execute("SELECT * FROM meeting_minutes WHERE event=? ORDER BY revision DESC LIMIT 1",
                                  (event,)).fetchone()
            existing_revision = current["revision"] if current else 0
            if current and (current["body"],current["state"])==(body,state):
                flash("This version is already saved.")
            elif existing_revision!=revision:
                return render_minutes(event,"A newer version was saved. Copy your edits, then reopen the meeting to compare versions before saving.",body,revision),409
            else:
                con.execute("INSERT INTO meeting_minutes(event,revision,state,body,author,saved_at) VALUES(?,?,?,?,?,?)",
                    (event,revision+1,state,body,g.person,datetime.now(EASTERN).isoformat()))
                flash("Minutes published to the chapter." if state=="Published" else "Draft saved.")
        return redirect(url_for("minutes",event=event))
