"""Chapter features shared by the hosted Hub and a disposable browser workspace."""

import re
from calendar import Calendar
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import (
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from attendance_policy import LIMITS, RESTRICTED, attendance_warnings, current_term
from bylaw_agenda import local_time, register_bylaw_agenda
from chapter_ballots import next_motion_notice, next_open_vote, register_ballots
from chapter_board import register_board
from chapter_calendar import register_calendar
from chapter_community import register_community
from chapter_dues import register_dues
from chapter_minutes import register_minutes
from chapter_qr import register_qr
from chapter_requests import EXCUSE_EVENT_TYPES, register_requests
from chapter_roster import register_roster
from chapter_settings import register_settings
from officers import register_officers
from transitions import register_transitions


def register_workspace(app, db, people, officers, unique_violation):
    app.jinja_env.globals["attendance_limits"] = LIMITS
    app.jinja_env.globals["scoped_attendance_categories"] = RESTRICTED
    app.config["SCHOLARSHIP_URL"] = "https://scholarship-ato-kh.vercel.app/"
    zone = ZoneInfo("America/New_York")
    app.jinja_env.globals["chapter_zone"] = zone

    @app.template_filter("date")
    def datefmt(value, fmt):
        return datetime.fromisoformat(value).strftime(fmt)

    @app.context_processor
    def handoff_navigation():
        has_handoffs = g.person in people and bool(
            db()
            .execute(
                "SELECT 1 FROM officer_handoffs WHERE recipient=%s LIMIT 1", (g.person,)
            )
            .fetchone()
        )
        return {"accounts": g.accounts, "has_handoffs": has_handoffs}

    @app.get("/")
    def home():
        return display("week")

    @app.get("/calendar")
    def calendar():
        return display("calendar")

    @app.get("/attendance")
    def attendance():
        return display("attendance")

    @app.get("/meeting/<int:event>")
    def meeting(event):
        return display("meeting", event)

    def display(page, event=None):
        rows = (
            db()
            .execute(
                """SELECT e.*,r.value response,m.value mark,
            EXISTS(SELECT 1 FROM event_required er WHERE er.event=e.id AND er.person=%s) required_for_member
            FROM events e
            LEFT JOIN responses r ON r.event=e.id AND r.person=%s
            LEFT JOIN marks m ON m.event=e.id AND m.person=%s ORDER BY starts,id""",
                (g.person, g.person, g.person),
            )
            .fetchall()
        )
        today = datetime.now(zone).date()
        now = datetime.now(zone).strftime("%Y-%m-%dT%H:%M")
        week = [
            r
            for r in rows
            if not r["cancelled_at"]
            and today.isoformat()
            <= r["starts"][:10]
            < (today + timedelta(days=7)).isoformat()
        ]
        featured = next((r for r in week if r["starts"] >= now), None)
        selected = next((r for r in rows if r["id"] == event), None)
        if page == "meeting" and not selected:
            abort(404)
        marks = {}
        if selected and g.role == "Secretary":
            marks = {
                r["person"]: r["value"]
                for r in db().execute(
                    "select person,value from marks where event=%s", (event,)
                )
            }
        changes = (
            db()
            .execute(
                """SELECT c.*,e.title FROM changes c JOIN events e ON e.id=c.event
            WHERE (c.person=%s OR %s) AND (%s::integer IS NULL OR c.event=%s) ORDER BY c.id DESC LIMIT 8""",
                (g.person, g.role == "Secretary", event, event),
            )
            .fetchall()
        )
        try:
            selected_day = (
                date.fromisoformat(request.args["day"])
                if "day" in request.args
                else None
            )
            month = (
                date.fromisoformat(request.args["month"] + "-01")
                if "month" in request.args
                else (selected_day or today).replace(day=1)
            )
            previous = (month - timedelta(days=1)).strftime("%Y-%m")
            following = (month + timedelta(days=32)).strftime("%Y-%m")
            weeks = Calendar(firstweekday=6).monthdatescalendar(month.year, month.month)
        except (ValueError, OverflowError):
            abort(400)
        agenda = rows if page == "calendar" else week
        if page == "calendar" and selected_day:
            agenda = [r for r in rows if r["starts"][:10] == selected_day.isoformat()]
        replies = {}
        if selected and g.role in ("President", "Secretary"):
            replies = {
                r["person"]: r["value"]
                for r in db().execute(
                    "select person,value from responses where event=%s", (event,)
                )
            }
        announcement = (
            db()
            .execute(
                "SELECT * FROM announcements ORDER BY pinned DESC, published DESC, id DESC LIMIT 1"
            )
            .fetchone()
            if page == "week"
            else None
        )
        actions = []
        if page == "week":
            unanswered = [r for r in week if not r["response"] and r["starts"] >= now]
            if unanswered:
                actions.append(
                    (
                        "calendar-check",
                        "Respond to an event",
                        unanswered[0]["title"],
                        url_for("meeting", event=unanswered[0]["id"]),
                    )
                )
            motion = next_open_vote(db(), g.person)
            if motion:
                actions.append(
                    (
                        "circle-check",
                        "Vote on a chapter motion",
                        motion["title"],
                        url_for("votes", _anchor=f"motion-{motion['id']}"),
                    )
                )
            upcoming_vote = next_motion_notice(db(), g.person)
            if upcoming_vote:
                actions.append(
                    (
                        "calendar-days",
                        "Upcoming chapter vote",
                        upcoming_vote["title"],
                        url_for("votes", _anchor=f"motion-{upcoming_vote['id']}"),
                    )
                )
            officer_tasks = (
                db()
                .execute(
                    "SELECT COUNT(*) AS count FROM officer_tasks WHERE assigned=%s AND status!='Complete'",
                    (g.person,),
                )
                .fetchone()["count"]
            )
            if officer_tasks:
                actions.insert(
                    0,
                    (
                        "clipboard-list",
                        "Officer assignments",
                        f"{officer_tasks} open",
                        "/officers",
                    ),
                )
            if g.role in ("Secretary", "Social Service Officer"):
                kind = "excuse" if g.role == "Secretary" else "service"
                count = (
                    db()
                    .execute(
                        "SELECT COUNT(*) AS count FROM chapter_requests WHERE status='Pending' AND kind=%s",
                        (kind,),
                    )
                    .fetchone()["count"]
                )
                if count:
                    actions.insert(
                        0,
                        (
                            "clipboard-list",
                            "Review requests",
                            f"{count} awaiting your decision",
                            "/excuses" if kind == "excuse" else "/service",
                        ),
                    )
        active_term = current_term(today)
        terms = sorted(
            {r["academic_term"] for r in rows if r["mark"] and r["academic_term"]}
            | {active_term}
        )
        selected_term = (
            request.args.get("term", active_term)
            if page == "attendance"
            else active_term
        )
        if selected_term not in terms:
            selected_term = active_term
        alerts = (
            attendance_warnings(rows, selected_term, datetime.now(zone))
            if page in ("week", "attendance")
            else []
        )
        unclassified_absences = (
            sum(
                1
                for row in rows
                if not row["attendance_category"]
                and row["mark"] in ("Absent", "Excused")
                and not row["cancelled_at"]
                and row["starts"] <= now
                and (
                    row["academic_term"]
                    or current_term(date.fromisoformat(row["starts"][:10]))
                )
                == selected_term
            )
            if page == "attendance"
            else 0
        )
        required_for_event = (
            {
                r["person"]
                for r in db().execute(
                    "SELECT person FROM event_required WHERE event=%s", (event,)
                )
            }
            if event
            else set()
        )
        return render_template(
            "hub.html",
            can_view_committee_report=bool(
                selected
                and selected["attendance_category"] == "committee"
                and (
                    g.role in ("Secretary", "President")
                    or db()
                    .execute(
                        "SELECT 1 FROM committee_reports WHERE event=%s AND head=%s",
                        (event, g.person),
                    )
                    .fetchone()
                )
            ),
            alerts=alerts,
            attendance_term=selected_term,
            attendance_terms=terms,
            unclassified_absences=unclassified_absences,
            required_for_event=required_for_event,
            featured=featured,
            actions=actions,
            replies=replies,
            announcement=announcement,
            page=page,
            rows=rows,
            week=week,
            e=selected,
            people=people,
            agenda=agenda,
            selected_day=selected_day,
            weeks=weeks,
            month=month,
            previous=previous,
            following=following,
            event_days={r["starts"][:10] for r in rows},
            marks=marks,
            changes=changes,
            today=today,
            until=today + timedelta(days=6),
        )

    def classification_from_form(starts, previous_event_type="standard"):
        category = request.form.get("attendance_category", "").strip() or None
        if category not in LIMITS and category != "optional":
            abort(400)
        event_type = request.form.get("excuse_event_type", previous_event_type)
        if event_type not in EXCUSE_EVENT_TYPES:
            abort(400)
        term = request.form.get("academic_term", "").strip() or current_term(starts)
        if not re.fullmatch(r"(Spring|Summer|Fall) [0-9]{4}", term):
            flash(
                "Enter a semester such as Fall 2026, or leave it blank to use the event date."
            )
            abort(400)
        required = (
            set(request.form.getlist("required_people"))
            if category in RESTRICTED
            else set()
        )
        if not required and category in RESTRICTED:
            flash("Select the members required to attend this meeting.")
            abort(400)
        if not required.issubset(people):
            abort(400)
        return category, term, required, event_type

    def save_required_members(con, event, members):
        con.execute("DELETE FROM event_required WHERE event=%s", (event,))
        con.cursor().executemany(
            "INSERT INTO event_required(event, person) VALUES(%s, %s)",
            ((event, member) for member in members),
        )

    @app.post("/meeting/<int:event>/classification")
    def classify_meeting(event):
        if g.role != "President":
            abort(403)
        con = db()
        row = con.execute(
            "SELECT starts,excuse_event_type FROM events WHERE id=%s", (event,)
        ).fetchone()
        if not row:
            abort(404)
        category, term, required, event_type = classification_from_form(
            datetime.fromisoformat(row["starts"]), row["excuse_event_type"]
        )
        con.execute(
            "UPDATE events SET attendance_category=%s,academic_term=%s,excuse_event_type=%s WHERE id=%s",
            (category, term, event_type, event),
        )
        save_required_members(con, event, required)
        flash("Attendance classification saved.")
        return redirect(url_for("meeting", event=event))

    @app.post("/publish")
    def publish():
        if g.role != "President":
            abort(403)
        title, place, starts = [
            request.form.get(k, "").strip() for k in ("title", "place", "starts")
        ]
        instant = local_time(starts)
        if not instant or not 2 <= instant.year <= 9998:
            flash("Choose a valid Eastern time outside the daylight saving transition.")
            abort(400)
        start = instant.astimezone(zone)
        starts = start.strftime("%Y-%m-%dT%H:%M")
        if not all(0 < len(v) <= 100 for v in (title, place)):
            abort(400)
        category, term, required, event_type = classification_from_form(start)
        con = db()
        event = con.execute(
            """INSERT INTO events(title,place,starts,author,attendance_category,academic_term,excuse_event_type)
               VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (title, place, starts, g.person, category, term, event_type),
        ).fetchone()["id"]
        save_required_members(con, event, required)
        flash("Meeting published to the chapter calendar.")
        return redirect(url_for("meeting", event=event))

    @app.post("/meeting/<int:event>/<action>")
    def record(event, action):
        con = db()
        meeting_row = con.execute(
            "SELECT * FROM events WHERE id=%s", (event,)
        ).fetchone()
        if not meeting_row:
            abort(404)
        if meeting_row["cancelled_at"]:
            flash("This event was cancelled. The attendance record is closed.")
            return redirect(url_for("meeting", event=event))
        person = g.person
        value = request.form.get("value")
        if action == "rsvp" and value in ("Going", "Can't go"):
            con.execute(
                "INSERT INTO responses VALUES(%s,%s,%s) ON CONFLICT(event,person) DO UPDATE SET value=excluded.value",
                (event, person, value),
            )
            flash("RSVP saved.")
        elif action == "roll":
            if g.role != "Secretary":
                abort(403)
            person = request.form.get("person")
            reason = request.form.get("reason", "").strip()
            if (
                person not in people
                or value not in ("Present", "Late", "Absent", "Excused")
                or not 1 <= len(reason) <= 200
            ):
                abort(400)
            old = con.execute(
                "SELECT value FROM marks WHERE event=%s AND person=%s", (event, person)
            ).fetchone()
            if not old or old["value"] != value:
                con.execute(
                    "INSERT INTO marks VALUES(%s,%s,%s) ON CONFLICT(event,person) DO UPDATE SET value=excluded.value",
                    (event, person, value),
                )
                con.execute(
                    "INSERT INTO changes(event,person,actor,previous,value,reason,at) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                    (
                        event,
                        person,
                        g.person,
                        old["value"] if old else "Unmarked",
                        value,
                        reason,
                        datetime.now(zone).isoformat(),
                    ),
                )
                flash("Attendance saved.")
            else:
                flash("Attendance already recorded.")
        else:
            abort(400)
        return redirect(url_for("meeting", event=event))

    register_calendar(app, db)
    register_dues(app, people)
    register_board(app, db, people)
    register_requests(app, db, people, unique_violation)
    register_officers(app, db, people, officers)
    register_ballots(app, db, people)

    register_minutes(app, db, people)
    register_transitions(app, db, people)
    register_bylaw_agenda(app, db, people)
    register_settings(app, db)
    register_community(app, db, people)
    register_roster(app, db, people)
    register_qr(app, db, people)

    @app.post("/meeting/<int:event>/cancel")
    def cancel_event(event):
        if g.role != "President":
            abort(403)
        reason = request.form.get("reason", "").strip()
        if not 1 <= len(reason) <= 200:
            abort(400)
        con = db()
        changed = con.execute(
            """UPDATE events SET cancelled_at=%s,cancel_reason=%s
            WHERE id=%s AND cancelled_at IS NULL""",
            (datetime.now(zone).isoformat(), reason, event),
        )
        if (
            not changed.rowcount
            and not db()
            .execute("SELECT id FROM events WHERE id=%s", (event,))
            .fetchone()
        ):
            abort(404)
        flash("Event cancelled. Members can see the reason on the calendar.")
        return redirect(url_for("meeting", event=event))

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def explain_problem(error):
        heading, explanation = {
            400: (
                "Check the entry",
                "Go back to the form and check the date, amount, and required fields.",
            ),
            403: (
                "Action unavailable",
                "Check your chapter role. If this form expired, reopen the page and try again.",
            ),
            404: (
                "Page unavailable",
                "This link does not point to an existing chapter page or event.",
            ),
        }[error.code]
        return render_template(
            "problem.html",
            page="problem",
            people=people,
            heading=heading,
            explanation=explanation,
        ), error.code
