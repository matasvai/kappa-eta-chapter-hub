"""Guest publications and alumni tools for the chapter demo."""

from calendar import Calendar
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from flask import Response, abort, flash, g, redirect, render_template, request, url_for
from bylaw_agenda import local_time


ALUMNI = {"avery": ("Avery Reed", "Alumni")}
INTERESTS = {
    "mentoring": "Mentor an active member",
    "volunteering": "Volunteer at a chapter event",
    "career": "Join a career Q&A",
}
AUDIENCES = {"public": "Public website", "alumni": "Alumni only"}
ZONE = ZoneInfo("America/New_York")


def seed_community(con):
    now = datetime.now(ZONE)
    events = [
        (
            "public",
            "Campus pantry volunteer morning",
            "Pack donated supplies with Kappa Eta members and local volunteers. Bring closed-toe shoes and a refillable water bottle.",
            "Panther Plaza, Florida Tech",
            5,
            9,
            "community-pantry",
        ),
        (
            "public",
            "Meet Kappa Eta",
            "Stop by to meet the chapter and learn about our campus service projects.",
            "Student Union, Florida Tech",
            11,
            16,
            "community-meet",
        ),
        (
            "alumni",
            "Alumni coffee and career Q&A",
            "Reconnect with brothers and share a career lesson or two with active members.",
            "Alumni Center, Florida Tech",
            8,
            11,
            "community-coffee",
        ),
    ]
    con.executemany(
        """INSERT INTO community_publications(kind, audience, title, body, place,
                starts, published_at, publication_key)
            VALUES('event', ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(publication_key) DO NOTHING""",
        [
            (
                audience,
                title,
                body,
                place,
                (now + timedelta(days=days))
                .replace(hour=hour, minute=0)
                .strftime("%Y-%m-%dT%H:%M"),
                now.isoformat(),
                key,
            )
            for audience, title, body, place, days, hour, key in events
        ],
    )
    con.executemany(
        """INSERT INTO community_publications(kind, audience, title, body, published_at, publication_key)
            VALUES('newsletter', ?, ?, ?, ?, ?) ON CONFLICT(publication_key) DO NOTHING""",
        [
            (
                "public",
                "Kappa Eta Chapter Letter",
                "This term, our brothers collected supplies for the campus food pantry and organized peer study sessions before finals. Our next pantry volunteer morning is open to the campus community. Guests can find the date and location on the public calendar.",
                now.isoformat(),
                "community-letter",
            ),
            (
                "alumni",
                "From the alumni desk",
                "We’re building a list of alumni willing to host a career Q&A or mentor an active brother. Share your interests from the alumni dashboard and RSVP for the upcoming coffee meetup.",
                now.isoformat(),
                "community-alumni-letter",
            ),
        ],
    )


def calendar_response(rows):
    def escape(value):
        return (
            value.replace("\\", "\\\\")
            .replace(";", "\\;")
            .replace(",", "\\,")
            .replace("\r", "")
            .replace("\n", "\\n")
        )

    def stamp(value):
        return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Kappa Eta//Public Calendar Demo//EN",
    ]
    for row in rows:
        lines.extend(
            (
                "BEGIN:VEVENT",
                f"UID:public-event-{row['id']}@kappa-eta.demo",
                f"DTSTAMP:{stamp(datetime.fromisoformat(row['published_at']))}",
                f"DTSTART:{stamp(datetime.fromisoformat(row['starts']).replace(tzinfo=ZONE))}",
                f"SUMMARY:{escape(row['title'])}",
                f"LOCATION:{escape(row['place'])}",
                f"DESCRIPTION:{escape(row['body'])}",
                "END:VEVENT",
            )
        )
    lines.append("END:VCALENDAR")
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
            "Content-Disposition": 'attachment; filename="kappa-eta-public-calendar.ics"'
        },
    )


def register_community(app, db, people):
    with app.app_context():
        con = db()
        con.executescript("""
            CREATE TABLE IF NOT EXISTS community_publications (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL CHECK(kind IN ('event','newsletter')),
                audience TEXT NOT NULL CHECK(audience IN ('public','alumni')),
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                place TEXT,
                starts TEXT,
                published_at TEXT NOT NULL,
                withdrawn_at TEXT,
                publication_key TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS alumni_responses (
                event INTEGER NOT NULL REFERENCES community_publications(id),
                person TEXT NOT NULL,
                response TEXT NOT NULL CHECK(response IN ('Going','Maybe','Not going')),
                PRIMARY KEY(event,person)
            );
            CREATE TABLE IF NOT EXISTS alumni_interests (
                person TEXT NOT NULL,
                interest TEXT NOT NULL,
                PRIMARY KEY(person,interest)
            );
        """)
        with con:
            con.execute("BEGIN IMMEDIATE")
            seed_community(con)

    def upcoming_public_events():
        return (
            db()
            .execute(
                """SELECT id,title,body,place,starts,published_at FROM community_publications
                WHERE kind='event' AND audience='public' AND withdrawn_at IS NULL AND starts>=?
                ORDER BY starts,id""",
                (datetime.now(ZONE).strftime("%Y-%m-%dT%H:%M"),),
            )
            .fetchall()
        )

    @app.get("/public")
    def public_site():
        today = datetime.now(ZONE).date()
        suggested_month = today.strftime("%Y-%m")
        upcoming = upcoming_public_events()
        if upcoming:
            suggested_month = upcoming[0]["starts"][:7]
        try:
            month = date.fromisoformat(
                request.args.get("month", suggested_month) + "-01"
            )
            if not 2 <= month.year <= 9998:
                raise ValueError
        except ValueError:
            abort(400)
        events_by_day = {}
        for row in db().execute(
            """SELECT id,title,body,place,starts FROM community_publications
                WHERE kind='event' AND audience='public' AND withdrawn_at IS NULL
                    AND substr(starts,1,7)=?
                ORDER BY starts,id""",
            (month.strftime("%Y-%m"),),
        ):
            events_by_day.setdefault(row["starts"][:10], []).append(row)
        newsletters = (
            db()
            .execute(
                """SELECT id,title,body,published_at FROM community_publications
                WHERE kind='newsletter' AND audience='public' AND withdrawn_at IS NULL
                ORDER BY published_at DESC,id DESC"""
            )
            .fetchall()
        )
        return render_template(
            "public_site.html",
            month=month,
            today=today,
            previous=(month - timedelta(days=1)).strftime("%Y-%m"),
            following=(month + timedelta(days=32)).strftime("%Y-%m"),
            weeks=Calendar(firstweekday=6).monthdatescalendar(month.year, month.month),
            events_by_day=events_by_day,
            upcoming=bool(upcoming),
            newsletters=newsletters,
        )

    @app.get("/public/calendar.ics")
    def public_calendar_download():
        return calendar_response(upcoming_public_events())

    @app.route("/alumni", methods=["GET", "POST"])
    def alumni_workspace():
        if g.person not in ALUMNI:
            return redirect(url_for("demo_login"))
        if request.method == "POST":
            action = request.form.get("action")
            with db() as con:
                con.execute("BEGIN IMMEDIATE")
                if action == "interests":
                    choices = set(request.form.getlist("interests"))
                    if not choices.issubset(INTERESTS):
                        abort(400)
                    con.execute(
                        "DELETE FROM alumni_interests WHERE person=?", (g.person,)
                    )
                    con.executemany(
                        "INSERT INTO alumni_interests(person,interest) VALUES(?,?)",
                        [(g.person, choice) for choice in choices],
                    )
                    flash("Your interests are saved.")
                elif action == "rsvp":
                    event = request.form.get("event", type=int)
                    response = request.form.get("response")
                    if response not in ("Going", "Maybe", "Not going"):
                        abort(400)
                    available = con.execute(
                        """SELECT 1 FROM community_publications WHERE id=? AND kind='event'
                            AND withdrawn_at IS NULL AND starts>=?""",
                        (event, datetime.now(ZONE).strftime("%Y-%m-%dT%H:%M")),
                    ).fetchone()
                    if not available:
                        abort(404)
                    con.execute(
                        """INSERT INTO alumni_responses(event,person,response) VALUES(?,?,?)
                            ON CONFLICT(event,person) DO UPDATE SET response=excluded.response""",
                        (event, g.person, response),
                    )
                    flash("Your RSVP is saved.")
                    return redirect(
                        url_for("alumni_workspace", _anchor=f"event-{event}")
                    )
                else:
                    abort(400)
            return redirect(url_for("alumni_workspace"))

        events = (
            db()
            .execute(
                """SELECT e.id,e.title,e.body,e.place,e.starts,e.audience,r.response
                FROM community_publications e
                LEFT JOIN alumni_responses r ON r.event=e.id AND r.person=?
                WHERE e.kind='event' AND e.withdrawn_at IS NULL AND e.starts>=?
                ORDER BY e.starts,e.id""",
                (g.person, datetime.now(ZONE).strftime("%Y-%m-%dT%H:%M")),
            )
            .fetchall()
        )
        newsletters = (
            db()
            .execute(
                """SELECT id,title,body,published_at FROM community_publications
                WHERE kind='newsletter' AND audience='alumni' AND withdrawn_at IS NULL
                ORDER BY published_at DESC,id DESC"""
            )
            .fetchall()
        )
        selected = {
            row["interest"]
            for row in db().execute(
                "SELECT interest FROM alumni_interests WHERE person=?", (g.person,)
            )
        }
        return render_template(
            "alumni_workspace.html",
            page="alumni",
            people=people,
            events=events,
            newsletters=newsletters,
            interests=INTERESTS,
            selected=selected,
        )

    def require_publisher():
        profile = people.get(g.person)
        if not profile or profile[1] not in ("President", "Secretary"):
            abort(403)

    def publication_form(error=None):
        items = (
            db()
            .execute(
                """SELECT p.*, (SELECT COUNT(*) FROM alumni_responses r WHERE r.event=p.id AND r.response='Going') AS going
                FROM community_publications p WHERE withdrawn_at IS NULL
                ORDER BY published_at DESC,id DESC"""
            )
            .fetchall()
        )
        alumni_interest = (
            db()
            .execute(
                "SELECT person,interest FROM alumni_interests ORDER BY person,interest"
            )
            .fetchall()
        )
        return render_template(
            "publications.html",
            page="publications",
            people=people,
            items=items,
            audiences=AUDIENCES,
            alumni_interest=alumni_interest,
            alumni=ALUMNI,
            interests=INTERESTS,
            error=error,
            form_keys={kind: uuid4().hex for kind in ("event", "newsletter")},
        ), 400 if error else 200

    @app.route("/publications", methods=["GET", "POST"])
    def publications():
        require_publisher()
        if request.method == "GET":
            return publication_form()
        kind = request.form.get("kind")
        audience = request.form.get("audience")
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        place = request.form.get("place", "").strip() if kind == "event" else None
        starts = request.form.get("starts", "") if kind == "event" else None
        if kind not in ("event", "newsletter"):
            abort(400)
        if audience not in AUDIENCES:
            return publication_form("Choose who can see this publication.")
        if not (1 <= len(title) <= 100 and 1 <= len(body) <= 3000):
            return publication_form(
                "Enter a title up to 100 characters and text up to 3,000 characters."
            )
        if request.form.get("confirmed") != "yes":
            return publication_form(
                "Confirm that this information is approved for the selected audience."
            )
        if kind == "event":
            if not 1 <= len(place) <= 120:
                return publication_form("Enter an event location up to 120 characters.")
            event_time = local_time(starts)
            if event_time is None or not 2 <= event_time.year <= 9998:
                return publication_form(
                    "Enter a valid Eastern date and time outside a daylight-saving clock change."
                )
            starts = (
                event_time.astimezone(ZONE)
                .replace(tzinfo=None)
                .isoformat(timespec="minutes")
            )
        try:
            key = UUID(request.form.get("form_key", "")).hex
        except ValueError:
            abort(400)
        with db() as con:
            con.execute(
                """INSERT INTO community_publications(kind,audience,title,body,place,starts,published_at,publication_key)
                    VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(publication_key) DO NOTHING""",
                (
                    kind,
                    audience,
                    title,
                    body,
                    place,
                    starts,
                    datetime.now(ZONE).isoformat(),
                    key,
                ),
            )
        flash("Published for the selected audience.")
        return redirect(url_for("publications"))

    @app.post("/publications/<kind>/<int:item>/remove")
    def remove_publication(kind, item):
        require_publisher()
        with db() as con:
            changed = con.execute(
                """UPDATE community_publications SET withdrawn_at=?
                    WHERE id=? AND kind=? AND withdrawn_at IS NULL""",
                (datetime.now(ZONE).isoformat(), item, kind),
            )
        if not changed.rowcount:
            abort(404)
        flash("Publication withdrawn.")
        return redirect(url_for("publications"))
