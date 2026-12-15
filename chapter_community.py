"""Guest publications and alumni tools for the chapter beta."""

from calendar import Calendar
from datetime import date, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

from bylaw_agenda import local_time
from chapter_calendar import calendar_file

INTERESTS = {
    "mentoring": "Mentor an active member",
    "volunteering": "Volunteer at a chapter event",
    "career": "Join a career Q&A",
}
AUDIENCES = {"public": "Public website", "alumni": "Alumni only"}
ZONE = ZoneInfo("America/New_York")


def register_community(app, db, people):

    def upcoming_public_events():
        return (
            db()
            .execute(
                """SELECT id,title,body,place,starts,published_at FROM community_publications
                WHERE kind='event' AND audience='public' AND withdrawn_at IS NULL AND starts>=%s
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
                    AND substr(starts,1,7)=%s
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
        return calendar_file(
            upcoming_public_events(), "kappa-eta-public-calendar", public=True
        )

    @app.route("/alumni", methods=["GET", "POST"])
    def alumni_workspace():
        if g.role != "Alumni":
            abort(403)
        if request.method == "POST":
            action = request.form.get("action")
            con = db()
            if action == "interests":
                choices = set(request.form.getlist("interests"))
                if not choices.issubset(INTERESTS):
                    abort(400)
                con.execute("DELETE FROM alumni_interests WHERE person=%s", (g.person,))
                con.cursor().executemany(
                    "INSERT INTO alumni_interests(person,interest) VALUES(%s,%s)",
                    [(g.person, choice) for choice in choices],
                )
                flash("Your interests are saved.")
            elif action == "rsvp":
                event = request.form.get("event", type=int)
                response = request.form.get("response")
                if response not in ("Going", "Maybe", "Not going"):
                    abort(400)
                available = con.execute(
                    """SELECT 1 FROM community_publications WHERE id=%s AND kind='event'
                        AND withdrawn_at IS NULL AND starts>=%s""",
                    (event, datetime.now(ZONE).strftime("%Y-%m-%dT%H:%M")),
                ).fetchone()
                if not available:
                    abort(404)
                con.execute(
                    """INSERT INTO alumni_responses(event,person,response) VALUES(%s,%s,%s)
                        ON CONFLICT(event,person) DO UPDATE SET response=excluded.response""",
                    (event, g.person, response),
                )
                flash("Your RSVP is saved.")
                return redirect(url_for("alumni_workspace", _anchor=f"event-{event}"))
            else:
                abort(400)
            return redirect(url_for("alumni_workspace"))

        events = (
            db()
            .execute(
                """SELECT e.id,e.title,e.body,e.place,e.starts,e.audience,r.response
                FROM community_publications e
                LEFT JOIN alumni_responses r ON r.event=e.id AND r.person=%s
                WHERE e.kind='event' AND e.withdrawn_at IS NULL AND e.starts>=%s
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
                "SELECT interest FROM alumni_interests WHERE person=%s", (g.person,)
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
                """SELECT p.id,p.title,p.audience,p.kind,p.starts,p.published_at,p.author
                FROM community_publications p WHERE withdrawn_at IS NULL
                ORDER BY published_at DESC,id DESC"""
            )
            .fetchall()
        )
        replies = {}
        for row in db().execute(
            """select r.event,r.response,a.name from alumni_responses r
               join accounts a on a.id=r.person
               join community_publications p on p.id=r.event
               where p.withdrawn_at is null and a.active and a.role='Alumni'
               order by lower(a.name),a.id"""
        ):
            replies.setdefault(row["event"], {}).setdefault(row["response"], []).append(
                row["name"]
            )
        alumni_interest = (
            db()
            .execute(
                """select ai.person,ai.interest from alumni_interests ai join accounts a on ai.person=a.id
                where a.active and a.role='Alumni' order by lower(a.name),ai.interest"""
            )
            .fetchall()
        )
        return render_template(
            "publications.html",
            page="publications",
            people=people,
            items=items,
            replies=replies,
            audiences=AUDIENCES,
            alumni_interest=alumni_interest,
            alumni=g.accounts,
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
        con = db()
        con.execute(
            """INSERT INTO community_publications(kind,audience,title,body,place,starts,published_at,publication_key,author)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(publication_key) DO NOTHING""",
            (
                kind,
                audience,
                title,
                body,
                place,
                starts,
                datetime.now(ZONE).isoformat(),
                key,
                g.person,
            ),
        )
        flash(
            "Published on the public site."
            if audience == "public"
            else "Published for alumni only."
        )
        return redirect(url_for("publications"))

    @app.post("/publications/<kind>/<int:item>/remove")
    def remove_publication(kind, item):
        require_publisher()
        con = db()
        changed = con.execute(
            """UPDATE community_publications SET withdrawn_at=%s
                WHERE id=%s AND kind=%s AND withdrawn_at IS NULL""",
            (datetime.now(ZONE).isoformat(), item, kind),
        )
        if not changed.rowcount:
            abort(404)
        flash("Publication withdrawn.")
        return redirect(url_for("publications"))
