"""Schedule and revise chapter events without rewriting the attendance record."""

import json
import re
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, request, url_for

from attendance_policy import LIMITS, RESTRICTED, current_term
from bylaw_agenda import local_time
from chapter_qr import qr_enabled
from chapter_requests import EXCUSE_EVENT_TYPES

EASTERN = ZoneInfo("America/New_York")


def invalid(message):
    flash(message, "error")
    abort(400)


def classification_from_form(starts, people, previous_event_type="standard"):
    category = request.form.get("attendance_category", "").strip() or None
    if category not in LIMITS and category != "optional":
        invalid("Choose an attendance category.")
    event_type = request.form.get("excuse_event_type", previous_event_type)
    if event_type not in EXCUSE_EVENT_TYPES:
        abort(400)
    term = request.form.get("academic_term", "").strip() or current_term(starts)
    if not re.fullmatch(r"(Spring|Summer|Fall) [0-9]{4}", term):
        invalid(
            "Enter a semester such as Fall 2026, or leave it blank to use the event date."
        )
    required = (
        set(request.form.getlist("required_people"))
        if category in RESTRICTED
        else set()
    )
    if not required and category in RESTRICTED:
        invalid("Select the members required to attend this meeting.")
    if not required.issubset(people):
        invalid("Check the list of active members and try again.")
    return category, term, required, event_type


def save_required_members(con, event, members):
    con.execute("DELETE FROM event_required WHERE event=%s", (event,))
    if members:
        con.cursor().executemany(
            "INSERT INTO event_required(event, person) VALUES(%s, %s)",
            ((event, member) for member in members),
        )


def schedule_from_form():
    title, place, starts, details = (
        request.form.get(key, "").strip()
        for key in ("title", "place", "starts", "details")
    )
    raw_duration = request.form.get("duration", "60")
    if not all(0 < len(v) <= 100 and v.isprintable() for v in (title, place)):
        invalid("Enter a name and location of up to 100 characters each.")
    if len(details) > 1600:
        invalid("Enter up to 1,600 characters for event details.")
    if (
        not re.fullmatch("[0-9]{1,4}", raw_duration)
        or not 5 <= int(raw_duration) <= 1440
    ):
        invalid("Use a duration of 5 to 1,440 whole minutes.")
    duration = int(raw_duration)
    instant = local_time(starts)
    if not instant or not 2 <= instant.year <= 9998:
        invalid("Choose a valid Eastern time outside the daylight saving transition.")
    return (
        title,
        place,
        instant.astimezone(EASTERN).strftime("%Y-%m-%dT%H:%M"),
        duration,
        details,
    )


def schedule_locked(con, row):
    """A past meeting or one with roll already under way must stay in place."""
    return bool(
        row["cancelled_at"]
        or row["starts"] <= datetime.now(EASTERN).isoformat()[:16]
        or qr_enabled(con, row["id"])
        or con.execute(
            "select 1 from marks where event=%s limit 1", (row["id"],)
        ).fetchone()
    )


def event_state(row, now):
    start = datetime.fromisoformat(row["starts"]).replace(tzinfo=EASTERN)
    end = (
        start.astimezone(UTC) + timedelta(minutes=row["duration_minutes"])
    ).astimezone(EASTERN)
    row["end"] = end
    row["started"] = start <= now
    row["ended"] = end <= now
    row["invited"] = (
        row["attendance_category"] not in RESTRICTED or row["required_for_member"]
    )
    row["reconfirm"] = bool(
        row["response"] and row["for_start"] and row["for_start"] != row["starts"]
    )
    row["needs_rsvp"] = (
        not row["started"]
        and not row["cancelled_at"]
        and row["invited"]
        and (not row["response"] or row["reconfirm"])
    )


def required_members(con, event):
    return {
        r["person"]
        for r in con.execute(
            "select person from event_required where event=%s", (event,)
        )
    }


def remember_event(con, old, required, scope_changed=False):
    """Capture a complete revision before changing time, place or attendance rules."""
    reason = request.form.get("reason", "").strip()
    if not 1 <= len(reason) <= 200:
        invalid("Include a short reason so members know what changed.")
    stamp = datetime.now(EASTERN).isoformat()
    con.execute(
        """insert into event_history(event,revision,actor,title,place,starts,duration_minutes,details,
           attendance_category,academic_term,excuse_event_type,required_people,scope_changed,reason,at)
           values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            old["id"],
            old["revision"],
            g.person,
            old["title"],
            old["place"],
            old["starts"],
            old["duration_minutes"],
            old["details"],
            old["attendance_category"],
            old["academic_term"],
            old["excuse_event_type"],
            json.dumps(sorted(required)),
            scope_changed,
            reason,
            stamp,
        ),
    )
    return stamp


def register_events(app, db, people):
    app.jinja_env.globals["form_key"] = lambda: uuid4().hex

    def president():
        if g.role != "President":
            abort(403)
        return db()

    def existing(event):
        con = president()
        row = con.execute("SELECT * FROM events WHERE id=%s", (event,)).fetchone()
        if not row:
            abort(404)
        if row["cancelled_at"]:
            invalid("This event has already been cancelled.")
        if (
            "revision" in request.form
            and request.form.get("revision", type=int) != row["revision"]
        ):
            invalid(
                "The event changed while you were editing. Reopen it to see the new details."
            )
        return con, row

    @app.post("/meeting/<int:event>/classification")
    def classify_meeting(event):
        con, row = existing(event)
        category, term, required, event_type = classification_from_form(
            datetime.fromisoformat(row["starts"]), people, row["excuse_event_type"]
        )
        if "revision" not in request.form:
            abort(400)
        original = required_members(con, event)
        if (category, term, event_type, required) == (
            row["attendance_category"],
            row["academic_term"],
            row["excuse_event_type"],
            original,
        ):
            flash("The attendance requirements are unchanged.")
            return redirect(url_for("meeting", event=event))
        stamp = remember_event(con, row, original, original != required)
        con.execute(
            """UPDATE events SET attendance_category=%s,academic_term=%s,excuse_event_type=%s,
                    updated_at=%s,revision=revision+1 WHERE id=%s""",
            (category, term, event_type, stamp, event),
        )
        save_required_members(con, event, required)
        flash("Attendance classification saved.")
        return redirect(url_for("meeting", event=event))

    @app.post("/publish")
    def publish():
        con = president()
        title, place, starts, duration, details = schedule_from_form()
        start = datetime.fromisoformat(starts)
        frequency = request.form.get("frequency", "once")
        if frequency not in ("once", "weekly", "fortnightly"):
            abort(400)
        count = 1 if frequency == "once" else request.form.get("count", type=int)
        if count is None or (frequency != "once" and not 2 <= count <= 18):
            invalid("Choose between 2 and 18 meetings in the series.")
        key = request.form.get("publish_key") or uuid4().hex
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            abort(400)
        prior = con.execute(
            "select id from events where author=%s and publish_key=%s", (g.person, key)
        ).fetchone()
        if prior:
            flash("This event was already published.")
            return redirect(url_for("meeting", event=prior["id"]))
        meetings = []
        for i in range(count):
            occurrence = start + timedelta(
                weeks=i * (2 if frequency == "fortnightly" else 1)
            )
            wall = occurrence.isoformat(timespec="minutes")
            if not local_time(wall) or occurrence.year > 9998:
                invalid(
                    "One of these dates falls in a daylight saving transition. Choose another time."
                )
            meetings.append((wall, classification_from_form(occurrence, people)))
        stamp = datetime.now(EASTERN).isoformat()
        for index, (when, (category, term, required, event_type)) in enumerate(
            meetings
        ):
            event = con.execute(
                """INSERT INTO events(title,place,starts,author,attendance_category,academic_term,
                   excuse_event_type,duration_minutes,details,updated_at,publish_key)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (
                    title,
                    place,
                    when,
                    g.person,
                    category,
                    term,
                    event_type,
                    duration,
                    details,
                    stamp,
                    key if not index else f"{key}-{index}",
                ),
            ).fetchone()["id"]
            save_required_members(con, event, required)
            if not index:
                first = event
        flash(
            "Meeting published to the chapter calendar."
            if count == 1
            else f"{count} events published. Each date has its own RSVP and roll."
        )
        return redirect(url_for("meeting", event=first))

    @app.post("/meeting/<int:event>/edit")
    def edit_meeting(event):
        con, old = existing(event)
        if "revision" not in request.form:
            abort(400)
        if schedule_locked(con, old):
            invalid(
                "The schedule is locked once a meeting starts or attendance is under way."
            )
        values = schedule_from_form()
        _, _, starts, _, _ = values
        now = datetime.now(EASTERN)
        if starts <= now.isoformat()[:16]:
            invalid("Reschedule this event to a future date and time.")
        previous = tuple(
            old[k] for k in ("title", "place", "starts", "duration_minutes", "details")
        )
        if previous == values:
            flash("There were no schedule changes to save.")
            return redirect(url_for("meeting", event=event))
        stamp = remember_event(con, old, required_members(con, event))
        term = old["academic_term"]
        if term == current_term(datetime.fromisoformat(old["starts"])):
            term = current_term(datetime.fromisoformat(starts))
        con.execute(
            """update events set title=%s,place=%s,starts=%s,duration_minutes=%s,details=%s,
               updated_at=%s,academic_term=%s,revision=revision+1 where id=%s""",
            (*values, stamp, term, event),
        )
        if starts != old["starts"]:
            # Old RSVPs remain on file. Preserve the time each member answered for.
            con.execute(
                "update responses set for_start=%s where event=%s and for_start is null",
                (old["starts"], event),
            )
            flash(
                "Event moved. Members who already replied will be asked to confirm again."
            )
        else:
            flash("Event details updated for this date.")
        return redirect(url_for("meeting", event=event))

    @app.post("/meeting/<int:event>/cancel")
    def cancel_event(event):
        con, _row = existing(event)
        reason = request.form.get("reason", "").strip()
        if not 1 <= len(reason) <= 200:
            invalid("Give members a reason for the cancellation.")
        stamp = datetime.now(EASTERN).isoformat()
        con.execute(
            """UPDATE events SET cancelled_at=%s,cancel_reason=%s,updated_at=%s,revision=revision+1
               WHERE id=%s AND cancelled_at IS NULL""",
            (stamp, reason, stamp, event),
        )
        con.execute(
            "update qr_windows set code=null,closes_at=null where event=%s", (event,)
        )
        flash("Event cancelled. Members can see the reason on the calendar.")
        return redirect(url_for("meeting", event=event))
