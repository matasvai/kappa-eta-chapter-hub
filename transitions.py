"""Send term handoff packets and record receipt without changing chapter roles."""
from datetime import datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for


EASTERN = ZoneInfo("America/New_York")


def register_transitions(app, db, people):
    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS officer_handoffs (
                id INTEGER PRIMARY KEY, sender TEXT NOT NULL, recipient TEXT NOT NULL,
                role TEXT NOT NULL, term TEXT NOT NULL, priorities TEXT NOT NULL,
                resources TEXT NOT NULL, next_steps TEXT NOT NULL,
                sent_at TEXT NOT NULL, received_at TEXT, submission_key TEXT NOT NULL,
                UNIQUE(sender,submission_key)
            );
            CREATE INDEX IF NOT EXISTS handoffs_inbox ON officer_handoffs(recipient,received_at);
        """)

    def display(error=None):
        packets = db().execute("""SELECT * FROM officer_handoffs
            WHERE sender=? OR recipient=? OR ?
            ORDER BY sent_at DESC,id DESC""",
            (g.person,g.person,people[g.person][1]=="President")).fetchall()
        return render_template("transitions.html",page="handoffs",people=people,
            can_send=people[g.person][1]!="Member", error=error,
            awaiting=[r for r in packets if not r["received_at"]],
            received=[r for r in packets if r["received_at"]], submission_key=uuid4().hex)

    @app.get("/handoffs")
    def handoffs():
        return display()

    @app.post("/handoffs")
    def send_handoff():
        role = people[g.person][1]
        if role=="Member":
            abort(403)
        recipient = request.form.get("recipient")
        if recipient not in people or recipient==g.person:
            return display("Choose another chapter member to receive this handoff."),422
        term = request.form.get("term","").strip()
        priorities,resources,steps = [request.form.get(key,"").strip() for key in ("priorities","resources","next_steps")]
        if not 1<=len(term)<=80:
            return display("Enter a term of up to 80 characters, such as Spring 2027."),422
        if not all(1<=len(text)<=1200 for text in (priorities,resources,steps)):
            return display("Complete each handoff section using up to 1,200 characters."),422
        try:
            key = UUID(request.form.get("submission_key","")).hex
        except ValueError:
            abort(400)
        with db() as con:
            created = con.execute("""INSERT INTO officer_handoffs
                (sender,recipient,role,term,priorities,resources,next_steps,sent_at,submission_key)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(sender,submission_key) DO NOTHING""",
                (g.person,recipient,role,term,priorities,resources,steps,datetime.now(EASTERN).isoformat(),key))
            packet = con.execute("SELECT id FROM officer_handoffs WHERE sender=? AND submission_key=?",(g.person,key)).fetchone()
        flash(f"Handoff sent to {people[recipient][0]}." if created.rowcount else "This handoff was already sent.")
        return redirect(url_for("handoffs", _anchor=f"packet-{packet['id']}"))

    @app.post("/handoffs/<int:packet>/acknowledge")
    def acknowledge_handoff(packet):
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT recipient,received_at FROM officer_handoffs WHERE id=?",(packet,)).fetchone()
            if not row:
                abort(404)
            if row["recipient"]!=g.person:
                abort(403)
            if not row["received_at"]:
                con.execute("UPDATE officer_handoffs SET received_at=? WHERE id=?",(datetime.now(EASTERN).isoformat(),packet))
        flash("Handoff receipt recorded.")
        return redirect(url_for("handoffs", _anchor=f"packet-{packet}"))
