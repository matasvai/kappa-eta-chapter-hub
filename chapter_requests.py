"""Service-hour and meeting-excuse workflows for the chapter pilot."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

EASTERN = ZoneInfo("America/New_York")
HISTORY_SIZE = 15
REVIEWER = {"service": "Social Service Officer", "excuse": "Secretary"}
ENDPOINT = {"service": "service", "excuse": "excuses"}
EXCUSE_EVENT_TYPES = {
    "standard": "Standard event · 24 hours",
    "retreat": "Brotherhood retreat · one week",
    "signature_philanthropy": "Signature philanthropy event · one week",
}


def excuse_window(event, now=None):
    """Apply Article V §1.2.2 in the chapter's Eastern time zone."""
    starts = datetime.fromisoformat(event["starts"])
    if starts.tzinfo is None:
        starts = starts.replace(tzinfo=EASTERN)
    if event["excuse_event_type"] in ("retreat", "signature_philanthropy"):
        deadline = starts.astimezone(EASTERN) - timedelta(weeks=1)
        label = "one week before"
    else:
        deadline = (starts.astimezone(UTC) - timedelta(hours=24)).astimezone(EASTERN)
        label = "24 hours before"
    late = (now or datetime.now(EASTERN)).astimezone(UTC) > deadline.astimezone(UTC)
    stamp = deadline.strftime("%b %-d, %Y at %-I:%M %p %Z")
    message = f"Excuse due {stamp} ({label})."
    if late:
        message = (
            f"Deadline passed · {stamp} ({label}). You can still submit for review."
        )
    return {"deadline": deadline, "label": label, "late": late, "message": message}


def receipt_timing(entry):
    if not entry["excuse_due_at"]:
        return "Deadline unavailable for this earlier request"
    submitted = datetime.fromisoformat(entry["submitted_at"])
    deadline = datetime.fromisoformat(entry["excuse_due_at"])
    return "Submitted late" if submitted > deadline else "Submitted on time"


def register_requests(app, db, people, unique_violation):
    app.jinja_env.globals.update(
        excuse_event_types=EXCUSE_EVENT_TYPES,
        excuse_window=excuse_window,
        receipt_timing=receipt_timing,
    )

    def records(kind, condition, values, *, offset=None):
        paging = "LIMIT %s OFFSET %s" if offset is not None else ""
        order = "q.reviewed_at DESC,q.id DESC" if paging else "q.id DESC"
        if paging:
            values = (*values, HISTORY_SIZE + 1, offset)
        return (
            db()
            .execute(
                f"""
            SELECT q.*, e.title AS meeting, e.starts AS meeting_time FROM chapter_requests q
            LEFT JOIN events e ON e.id=q.event
            WHERE q.kind=%s AND {condition} ORDER BY {order} {paging}
        """,
                (kind, *values),
            )
            .fetchall()
        )

    def review_history(kind):
        member = request.args.get("member", "")
        decision = request.args.get("decision", "")
        page = request.args.get("p", 1, type=int)
        reviewed_people = {
            row["person"]: people[row["person"]]
            for row in db().execute(
                "select distinct person from chapter_requests where kind=%s and status!='Pending'",
                (kind,),
            )
        }
        if (
            (member and member not in reviewed_people)
            or decision not in ("", "Approved", "Declined")
            or not 1 <= page <= 1000000
        ):
            abort(400)
        offset = (page - 1) * HISTORY_SIZE
        reviewed = records(
            kind,
            "q.status!='Pending' AND (%s='' OR q.person=%s) AND (%s='' OR q.status=%s)",
            (member, member, decision, decision),
            offset=offset,
        )

        def link(number):
            return url_for(
                ENDPOINT[kind],
                p=number,
                member=member or None,
                decision=decision or None,
                _anchor="reviewed",
            )

        return {
            "entries": reviewed[:HISTORY_SIZE],
            "people": sorted(
                reviewed_people.items(), key=lambda data: data[1][0].casefold()
            ),
            "member": member,
            "decision": decision,
            "page": page,
            "previous": link(page - 1) if page > 1 else None,
            "next": link(page + 1) if len(reviewed) > HISTORY_SIZE else None,
        }

    def show(kind, error=None):
        today = datetime.now(EASTERN).date()
        reviewer = g.role == REVIEWER[kind]
        mine = records(kind, "q.person=%s", (g.person,))
        events = (
            db()
            .execute(
                "SELECT * FROM events WHERE cancelled_at IS NULL ORDER BY starts DESC,id DESC"
            )
            .fetchall()
            if kind == "excuse"
            else []
        )
        selected = request.values.get("event", type=int)
        return render_template(
            "requests.html",
            page=ENDPOINT[kind],
            kind=kind,
            today=today,
            people=people,
            e=None,
            error=error,
            mine=mine,
            meetings=events,
            selected=selected,
            officer=reviewer,
            submission_key=request.form.get("submission_key") or uuid4().hex,
            queue=records(kind, "q.status='Pending'", ()) if reviewer else [],
            history=review_history(kind) if reviewer else None,
            approved_minutes=sum(
                r["minutes"] or 0 for r in mine if r["status"] == "Approved"
            ),
        )

    @app.get("/service")
    def service():
        return show("service")

    @app.get("/excuses")
    def excuses():
        return show("excuse")

    @app.post("/service")
    def submit_service():
        title = request.form.get("title", "").strip()
        service_date = request.form.get("service_date", "")
        try:
            day = date.fromisoformat(service_date)
            hours = Decimal(request.form.get("hours", ""))
            if not hours.is_finite() or not Decimal(0) < hours <= 24:
                raise ValueError
            minutes = hours * 60
            if minutes != minutes.to_integral_value():
                raise ValueError
        except (ValueError, InvalidOperation, OverflowError):
            return show(
                "service",
                "Enter a valid service date and up to 24 hours in whole minutes.",
            ), 422
        if day > datetime.now(EASTERN).date() or not 1 <= len(title) <= 100:
            return show(
                "service", "Enter the activity name and a date on or before today."
            ), 422
        return submit(
            "service", title=title, minutes=int(minutes), service_date=day.isoformat()
        )

    @app.post("/excuses")
    def submit_excuse():
        return submit("excuse", event=request.form.get("event", type=int))

    def submit(kind, event=None, title=None, minutes=None, service_date=None):
        details = request.form.get("details", "").strip()
        key = request.form.get("submission_key", "")
        if not 1 <= len(details) <= 600:
            return show(kind, "Add a short description of up to 600 characters."), 422
        if len(key) != 32 or not all(c in "0123456789abcdef" for c in key):
            abort(400)
        try:
            con = db()
            with con.transaction():
                now = datetime.now(EASTERN)
                deadline = None
                if kind == "excuse":
                    meeting = con.execute(
                        "SELECT starts,excuse_event_type FROM events WHERE id=%s AND cancelled_at IS NULL",
                        (event,),
                    ).fetchone()
                    if not meeting:
                        return show(
                            kind, "Choose a meeting on the chapter calendar."
                        ), 422
                    deadline = excuse_window(meeting, now)["deadline"].isoformat()
                con.execute(
                    """INSERT INTO chapter_requests
                    (kind,person,event,title,minutes,service_date,details,submitted_at,submission_key,excuse_due_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        kind,
                        g.person,
                        event,
                        title,
                        minutes,
                        service_date,
                        details,
                        now.isoformat(),
                        key,
                        deadline,
                    ),
                )
            flash(
                "Service entry submitted for review."
                if kind == "service"
                else "Excuse sent to the Secretary."
            )
        except unique_violation:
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
        if g.role != REVIEWER[kind]:
            abort(403)
        decision = request.form.get("decision")
        note = request.form.get("note", "").strip()
        if decision not in ("Approved", "Declined") or len(note) > 300:
            abort(400)
        if decision == "Declined" and not note:
            return show(
                kind, "Add a note so the member knows why the entry was declined."
            ), 422
        con = db()
        item = con.execute(
            "SELECT * FROM chapter_requests WHERE id=%s AND kind=%s", (entry, kind)
        ).fetchone()
        if not item:
            abort(404)
        if item["person"] == g.person:
            abort(403)
        if item["status"] != "Pending":
            flash("This entry has already been reviewed.")
            return redirect(url_for(ENDPOINT[kind]))
        if (
            kind == "excuse"
            and decision == "Approved"
            and con.execute(
                "SELECT cancelled_at FROM events WHERE id=%s", (item["event"],)
            ).fetchone()["cancelled_at"]
        ):
            return show(
                kind, "This meeting was cancelled. Close the request with a note."
            ), 422
        now = datetime.now(EASTERN).isoformat()
        con.execute(
            """UPDATE chapter_requests SET status=%s,reviewed_by=%s,reviewed_at=%s,review_note=%s
            WHERE id=%s""",
            (decision, g.person, now, note, entry),
        )
        if kind == "excuse" and decision == "Approved":
            mark = con.execute(
                "SELECT value FROM marks WHERE event=%s AND person=%s",
                (item["event"], item["person"]),
            ).fetchone()
            previous = mark["value"] if mark else "Unmarked"
            if previous not in ("Present", "Late", "Excused"):
                con.execute(
                    "INSERT INTO marks VALUES(%s,%s,%s) ON CONFLICT(event,person) DO UPDATE SET value=excluded.value",
                    (item["event"], item["person"], "Excused"),
                )
                con.execute(
                    """INSERT INTO changes(event,person,actor,previous,value,reason,at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        item["event"],
                        item["person"],
                        g.person,
                        previous,
                        "Excused",
                        "Excuse approval recorded by the Secretary",
                        now,
                    ),
                )
        flash("Review saved.")
        return redirect(url_for(ENDPOINT[kind]))
