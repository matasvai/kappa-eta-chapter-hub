"""Chapter features shared by the hosted Hub and a disposable browser workspace."""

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
from bylaw_agenda import committee_actions, register_bylaw_agenda
from chapter_ballots import next_motion_notice, next_open_vote, register_ballots
from chapter_board import register_board
from chapter_calendar import register_calendar
from chapter_community import register_community
from chapter_dues import register_dues
from chapter_events import event_state, register_events, schedule_locked
from chapter_minutes import register_minutes
from chapter_qr import register_qr
from chapter_requests import register_requests
from chapter_roster import register_roster
from chapter_service import register_service, service_totals
from chapter_settings import register_settings
from chapter_updates import register_updates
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
        has_handoffs = (
            request.endpoint != "qr_arrivals"
            and g.person in people
            and bool(
                db()
                .execute(
                    "SELECT 1 FROM officer_handoffs WHERE recipient=%s LIMIT 1",
                    (g.person,),
                )
                .fetchone()
            )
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
                """SELECT e.*,r.value response,r.for_start,m.value mark,w.closes_at,
            EXISTS(SELECT 1 FROM event_required er WHERE er.event=e.id AND er.person=%s) required_for_member
            FROM events e
            LEFT JOIN qr_windows w ON w.event=e.id
            LEFT JOIN responses r ON r.event=e.id AND r.person=%s
            LEFT JOIN marks m ON m.event=e.id AND m.person=%s ORDER BY starts,id""",
                (g.person, g.person, g.person),
            )
            .fetchall()
        )
        instant = datetime.now(zone)
        today = instant.date()
        now = instant.isoformat()[:16]
        for row in rows:
            event_state(row, instant)
            row["check_in_open"] = bool(
                not row["cancelled_at"]
                and row["closes_at"]
                and datetime.fromisoformat(row["closes_at"]) > instant
                and row["invited"]
            )
        week = [
            r
            for r in rows
            if not r["cancelled_at"]
            and today.isoformat()
            <= r["starts"][:10]
            < (today + timedelta(days=7)).isoformat()
        ]
        live = next((r for r in rows if r["check_in_open"] and not r["mark"]), None)
        featured = live or next(
            (r for r in week if r["invited"] and not r["ended"]), None
        )
        if not featured:
            featured = next(
                (
                    r
                    for r in rows
                    if r["invited"] and not r["cancelled_at"] and r["starts"] > now
                ),
                None,
            )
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
        view = request.args.get(
            "view", "month" if "month" in request.args else "upcoming"
        )
        if view not in ("month", "upcoming", "past"):
            view = "upcoming"
        agenda = week
        if page == "calendar":
            if selected_day:
                view = "month"
                agenda = [
                    r for r in rows if r["starts"][:10] == selected_day.isoformat()
                ]
            elif view == "month":
                agenda = [r for r in rows if r["starts"][:7] == month.isoformat()[:7]]
            elif view == "past":
                agenda = [r for r in reversed(rows) if r["ended"]]
            else:
                agenda = [r for r in rows if not r["ended"]]
        schedule_changes = []
        editable = False
        if selected and not selected["cancelled_at"]:
            if selected["revision"]:
                schedule_changes = (
                    db()
                    .execute(
                        """select actor,title,starts,place,duration_minutes,details,attendance_category,
                        academic_term,excuse_event_type,scope_changed,reason,at from event_history
                        where event=%s order by revision desc""",
                        (event,),
                    )
                    .fetchall()
                )
            editable = g.role == "President" and not schedule_locked(db(), selected)
        replies = {}
        if selected and g.role in ("President", "Secretary"):
            replies = {
                r["person"]: (
                    "Reconfirm"
                    if r["for_start"] and r["for_start"] != selected["starts"]
                    else r["value"]
                )
                for r in db().execute(
                    "select person,value,for_start from responses where event=%s",
                    (event,),
                )
            }
        announcement = (
            db()
            .execute(
                "SELECT * FROM announcements WHERE archived_at is null ORDER BY pinned DESC, coalesce(edited_at,published) DESC, id DESC LIMIT 1"
            )
            .fetchone()
            if page == "week"
            else None
        )
        actions = []
        if page == "week":
            actions.extend(committee_actions(db(), instant))
            unanswered = [r for r in week if r["needs_rsvp"] and not r["check_in_open"]]
            if unanswered:
                actions.append(
                    (
                        "calendar-check",
                        "Confirm a new time"
                        if unanswered[0]["reconfirm"]
                        else "Respond to an event",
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
        if selected and selected["attendance_category"] in RESTRICTED:
            replies = {
                pid: response
                for pid, response in replies.items()
                if pid in required_for_event
            }
        term_marks = [
            r
            for r in rows
            if r["academic_term"] == selected_term
            and not r["cancelled_at"]
            and r["started"]
            and r["mark"]
        ]
        if page == "week" and g.role == "Secretary" and featured:
            actions.insert(
                0,
                (
                    "qr-code",
                    "Manage check-in",
                    featured["title"],
                    url_for("qr_secretary", event=featured["id"]),
                ),
            )
        return render_template(
            "hub.html",
            semester_service=service_totals(db(), g.person, selected_term)
            if page == "week"
            else {},
            attended=sum(r["mark"] in ("Present", "Late") for r in term_marks),
            attendance_total=len(term_marks),
            calendar_view=view,
            editable=editable,
            schedule_changes=schedule_changes,
            marked_rows=[
                r
                for r in reversed(rows)
                if r["mark"]
                and r["academic_term"] == selected_term
                and not r["cancelled_at"]
            ],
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
            event_days={r["starts"][:10] for r in rows if not r["cancelled_at"]},
            marks=marks,
            changes=changes,
            today=today,
            until=today + timedelta(days=6),
        )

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
            if meeting_row["starts"] <= datetime.now(zone).isoformat()[:16]:
                flash("RSVPs closed when the event started.")
                return redirect(url_for("meeting", event=event))
            if (
                "for_start" in request.form
                and request.form["for_start"] != meeting_row["starts"]
            ):
                flash("This event moved. Check the new time and respond again.")
                return redirect(url_for("meeting", event=event))
            if (
                meeting_row["attendance_category"] in RESTRICTED
                and not con.execute(
                    "select 1 from event_required where event=%s and person=%s",
                    (event, person),
                ).fetchone()
            ):
                abort(403)
            con.execute(
                """INSERT INTO responses(event,person,value,for_start) VALUES(%s,%s,%s,%s)
                   ON CONFLICT(event,person) DO UPDATE SET value=excluded.value,for_start=excluded.for_start""",
                (event, person, value, meeting_row["starts"]),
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
            if "previous" in request.form and request.form["previous"] != (
                old["value"] if old else "Unmarked"
            ):
                flash(
                    "This mark changed while the form was open. Review the current mark before correcting it.",
                    "error",
                )
                return redirect(url_for("meeting", event=event, mark=person))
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
            if request.form.get("back") == "roll":
                return redirect(url_for("attendance_roster", event=event))
        else:
            abort(400)
        return redirect(url_for("meeting", event=event))

    register_events(app, db, people)
    register_updates(app, db)
    register_calendar(app, db)
    register_service(app, db, people)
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
