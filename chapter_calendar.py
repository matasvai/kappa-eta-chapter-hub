"""Download only event details. Never include the roster or attendance marks."""

from datetime import UTC, datetime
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
    now = datetime.now(UTC)
    for row in rows:
        event_time = datetime.fromisoformat(row["starts"]).replace(tzinfo=EASTERN)
        modified = datetime.fromisoformat(row["published_at"]) if public else now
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
        elif row["cancelled_at"]:
            lines.extend(["STATUS:CANCELLED", "SEQUENCE:1"])
        elif reminder:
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
        rows = (
            db()
            .execute(
                """select id,title,place,starts,cancelled_at from events
            where cancelled_at is null and starts>=%s order by starts,id""",
                (datetime.now(EASTERN).strftime("%Y-%m-%dT%H:%M"),),
            )
            .fetchall()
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
        flash("Reminder preference saved for future calendar downloads.")
        return redirect(url_for("settings", _anchor="reminders"))
