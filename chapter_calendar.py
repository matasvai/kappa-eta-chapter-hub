"""Download only event details. Never include the roster or attendance marks."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Response, abort, flash, g, redirect, request, url_for

EASTERN = ZoneInfo("America/New_York")
REMINDERS = {
    0: "Off",
    15: "15 minutes before",
    30: "30 minutes before",
    60: "1 hour before",
    1440: "1 day before",
}


def escape(value):
    return (
        value.replace("\\", "\\\\")
        .replace(",", "\\,")
        .replace(";", "\\;")
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def stamp(value):
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def fold(lines):
    for line in lines:
        part = ""
        size = 0
        for char in line:
            octets = len(char.encode("utf-8"))
            if size + octets > 75:
                yield part
                part = " "
                size = 1
            part += char
            size += octets
        yield part


def calendar_file(rows, filename, *, public=False, reminder=0):
    label = "Public Calendar" if public else "Chapter Hub Beta"
    prefix = "public-event" if public else "meeting"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//Kappa Eta//{label}//EN"]
    lines.append(f"X-WR-CALNAME:Kappa Eta {label}")
    for row in rows:
        event_time = datetime.fromisoformat(row["starts"]).replace(tzinfo=EASTERN)
        changed = (
            row["published_at"]
            if public
            else row.get("updated_at") or row.get("cancelled_at")
        )
        modified = datetime.fromisoformat(changed) if changed else event_time
        if not modified.tzinfo:
            modified = modified.replace(tzinfo=EASTERN)
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{prefix}-{row['id']}@kappa-eta-hub-beta.vercel.app",
                f"DTSTAMP:{stamp(modified)}",
                f"DTSTART:{stamp(event_time)}",
                f"SUMMARY:{escape(row['title'])}",
                f"LOCATION:{escape(row['place'])}",
            ]
        )
        if public:
            lines.append(f"DESCRIPTION:{escape(row['body'])}")
        else:
            end = event_time.astimezone(UTC) + timedelta(
                minutes=row["duration_minutes"]
            )
            lines.extend(
                [
                    f"DTEND:{stamp(end)}",
                    f"LAST-MODIFIED:{stamp(modified)}",
                    f"SEQUENCE:{row['revision']}",
                    "CLASS:PRIVATE",
                    "STATUS:CANCELLED" if row["cancelled_at"] else "STATUS:CONFIRMED",
                ]
            )
        if not public and reminder and not row["cancelled_at"]:
            trigger = {1440: "P1D", 60: "PT1H"}.get(reminder, f"PT{reminder}M")
            lines.extend(
                [
                    "BEGIN:VALARM",
                    f"TRIGGER:-{trigger}",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{escape(row['title'])}",
                    "END:VALARM",
                ]
            )
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return Response(
        "\r\n".join(fold(lines)) + "\r\n",
        mimetype="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="{filename}.ics"'},
    )


def member_calendar(con, person, since, *, include_cancelled=False):
    """Project a subscription down to the time and place of the member's events."""
    return con.execute(
        """select id,title,place,starts,duration_minutes,revision,updated_at,cancelled_at
           from events e where e.starts>=%s and (e.cancelled_at is null or %s)
           and (e.attendance_category is null or e.attendance_category not in ('executive','committee','elections')
             or exists(select 1 from event_required r where r.event=e.id and r.person=%s))
           order by e.starts,e.id""",
        (since, include_cancelled, person),
    ).fetchall()


def register_calendar(app, db):
    app.jinja_env.globals["reminders"] = REMINDERS

    @app.get("/meeting/<int:event>/calendar.ics")
    def event_reminder(event):
        row = db().execute("select * from events where id=%s", (event,)).fetchone()
        if not row:
            abort(404)
        return calendar_file([row], f"chapter-event-{event}", reminder=g.reminder)

    @app.get("/calendar.ics")
    def upcoming_download():
        rows = member_calendar(
            db(), g.person, datetime.now(EASTERN).strftime("%Y-%m-%dT%H:%M")
        )
        if not rows:
            flash("No upcoming meetings to add yet.")
            return redirect(url_for("calendar"))
        return calendar_file(rows, "chapter-calendar", reminder=g.reminder)

    @app.post("/settings/reminders")
    def change_reminder():
        minutes = request.form.get("minutes", type=int)
        if minutes not in REMINDERS:
            abort(400)
        db().execute(
            "update accounts set reminder_minutes=%s where id=%s", (minutes, g.person)
        )
        flash(
            "Event reminders updated. Reimport any previously downloaded files to use this setting."
        )
        return redirect(url_for("settings", _anchor="reminders"))
