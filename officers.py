"""Chapter officer assignments with an immutable handoff history."""
from datetime import date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

EASTERN = ZoneInfo("America/New_York")
STATES = ("Open", "In progress", "Complete")


def register_officers(app, db, people):
    officers = {key: person for key, person in people.items() if person[1] != "Member"}
    with app.app_context():
        con = db()
        con.executescript("""
            CREATE TABLE IF NOT EXISTS officer_tasks (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, assigned TEXT NOT NULL,
                due TEXT NOT NULL, status TEXT NOT NULL, creator TEXT NOT NULL,
                submission_key TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
                UNIQUE(creator,submission_key)
            );
            CREATE TABLE IF NOT EXISTS officer_task_history (
                id INTEGER PRIMARY KEY, task INTEGER NOT NULL REFERENCES officer_tasks(id),
                actor TEXT NOT NULL, assigned TEXT NOT NULL, status TEXT NOT NULL,
                due TEXT NOT NULL, note TEXT NOT NULL, at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS officer_history_task ON officer_task_history(task,id);
        """)

        with con:
            con.execute("BEGIN IMMEDIATE")
            if "source_motion" not in {col["name"] for col in con.execute("PRAGMA table_info(officer_tasks)")}:
                con.execute("ALTER TABLE officer_tasks ADD COLUMN source_motion INTEGER REFERENCES motions(id)")

    def closed_motion(raw):
        if raw is None or raw=="":
            return None
        if g.person!="jordan":
            abort(403)
        if not raw.isascii() or not raw.isdigit() or len(raw)>19 or int(raw)>2**63-1:
            abort(400)
        source = db().execute("SELECT id,title,closed FROM motions WHERE id=?", (int(raw),)).fetchone()
        if source is None:
            abort(404)
        if not source["closed"]:
            abort(409, description="Close voting before creating a follow-up task.")
        return source

    def render_desk(error=None, source=None):
        if g.person not in officers:
            abort(403)
        tasks = db().execute("""SELECT t.*,m.title AS motion_title FROM officer_tasks t
            LEFT JOIN motions m ON m.id=t.source_motion
            WHERE ?='jordan' OR assigned=? OR EXISTS(
                SELECT 1 FROM officer_task_history h WHERE h.task=t.id AND (h.actor=? OR h.assigned=?)
            ) ORDER BY t.status='Complete', t.due, t.id""", (g.person,)*4).fetchall()
        history = {r['id']: [] for r in tasks}
        changes = db().execute("""SELECT * FROM officer_task_history h
            WHERE ?='jordan' OR EXISTS(SELECT 1 FROM officer_task_history own
                WHERE own.task=h.task AND (own.actor=? OR own.assigned=?))
            ORDER BY h.id DESC""",(g.person,)*3).fetchall()
        for r in changes:
            history[r["task"]].append(r)
        count = 0
        if g.person in ("maya","riley"):
            kind = "excuse" if g.person=="maya" else "service"
            count = db().execute("SELECT count(*) FROM chapter_requests WHERE kind=? AND status='Pending'",(kind,)).fetchone()[0]
        return render_template("officers.html", page="officers", people=people, officers=officers,
            tasks=tasks, history=history, states=STATES, count=count, error=error, source=source,
            today=datetime.now(EASTERN).date(), submission_key=uuid4().hex)

    @app.get("/officers")
    def officer_desk():
        return render_desk(source=closed_motion(request.args.get("motion")))

    @app.post("/officers/tasks")
    def create_officer_task():
        if g.person not in officers:
            abort(403)
        assigned = request.form.get("assigned",g.person)
        if assigned not in officers or (assigned!=g.person and g.person!="jordan"):
            abort(403)
        source = closed_motion(request.form.get("source_motion"))
        title = request.form.get("title","").strip()
        note = request.form.get("note","").strip()
        key = request.form.get("submission_key","")
        try:
            due = date.fromisoformat(request.form.get("due","")).isoformat()
        except ValueError:
            return render_desk("Choose a valid due date.", source), 422
        if not 1<=len(title)<=120 or len(note)>600 or len(key)!=32:
            return render_desk("Enter a task name of up to 120 characters and a note of up to 600 characters.", source), 422
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            source_id = None
            if source:
                checked = closed_motion(request.form["source_motion"])
                source_id = checked["id"]
            cursor = con.execute("""INSERT INTO officer_tasks(title,assigned,due,status,creator,submission_key,source_motion)
                VALUES(?,?,?,'Open',?,?,?) ON CONFLICT(creator,submission_key) DO NOTHING""",
                (title,assigned,due,g.person,key,source_id))
            if cursor.rowcount:
                con.execute("""INSERT INTO officer_task_history(task,actor,assigned,status,due,note,at)
                    VALUES(?,?,?,'Open',?,?,?)""",(cursor.lastrowid,g.person,assigned,due,note,datetime.now(EASTERN).isoformat()))
        flash("Officer task saved.")
        return redirect(url_for("officer_desk"))

    @app.post("/officers/tasks/<int:task>")
    def update_officer_task(task):
        if g.person not in officers:
            abort(403)
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT * FROM officer_tasks WHERE id=?",(task,)).fetchone()
            if not row:
                abort(404)
            if g.person not in (row["assigned"],"jordan"):
                abort(403)
            if row["version"]!=request.form.get("version",type=int):
                return render_desk("This task changed. Read the latest update before saving again."), 409
            assigned = request.form.get("assigned")
            status = request.form.get("status")
            note = request.form.get("note","").strip()
            try:
                due = date.fromisoformat(request.form.get("due","")).isoformat()
            except ValueError:
                return render_desk("Choose a valid due date."), 422
            if assigned not in officers or status not in STATES or len(note)>600:
                return render_desk("Choose an officer and status, and keep the note to 600 characters."), 422
            if assigned!=row["assigned"] and not note:
                return render_desk("Add a handoff note for the next officer."), 422
            if (assigned,status,due)==(row["assigned"],row["status"],row["due"]) and not note:
                flash("No changes to save.")
            else:
                con.execute("UPDATE officer_tasks SET assigned=?,status=?,due=?,version=version+1 WHERE id=?",
                    (assigned,status,due,task))
                con.execute("""INSERT INTO officer_task_history(task,actor,assigned,status,due,note,at)
                    VALUES(?,?,?,?,?,?,?)""",(task,g.person,assigned,status,due,note,datetime.now(EASTERN).isoformat()))
                flash("Officer task updated.")
        return redirect(url_for("officer_desk"))
