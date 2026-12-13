"""Secretary attendance overview, event roll and individual attendance history."""

from collections import Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import abort, g, render_template, request

from attendance_policy import RESTRICTED, current_term

EASTERN = ZoneInfo("America/New_York")
MARKS = ("Present", "Late", "Absent", "Excused", "Unmarked")
PERSON_SORTS = {
    "last": "Last name (A–Z)",
    "first": "First name (A–Z)",
    "missed": "Most unexcused absences",
    "present": "Most present marks",
}
EVENT_SORTS = {
    "last": "Last name (A–Z)",
    "first": "First name (A–Z)",
    "mark": "Attendance mark",
    "recent": "Latest update",
}
HISTORY_SORTS = {
    "recent": "Newest meeting",
    "oldest": "Oldest meeting",
    "mark": "Attendance mark",
}


def by_name(name):
    parts = name.casefold().split()
    return parts[-1], parts[0]


def records(con, event=None, person=None):
    """Use current marks with the audit detail from the latest change."""
    return con.execute(
        """SELECT m.event,m.person,m.value,c.reason,c.at,e.title,e.starts
        FROM marks m JOIN events e ON e.id=m.event
        LEFT JOIN changes c ON c.id=(
            SELECT max(ch.id) FROM changes ch WHERE ch.event=m.event AND ch.person=m.person
        ) WHERE (%s::integer IS NULL OR m.event=%s) AND (%s::text IS NULL OR m.person=%s)""",
        (event, event, person, person),
    ).fetchall()


def register_roster(app, db, people):
    @app.get("/attendance-roster")
    def attendance_roster():
        if g.role != "Secretary":
            abort(403)

        con = db()
        now = datetime.now(EASTERN)
        active_term = current_term(now.date())
        meetings = [
            dict(row)
            for row in con.execute(
                "SELECT id,title,starts,cancelled_at,attendance_category,academic_term FROM events ORDER BY starts DESC,id DESC"
            )
        ]
        for event in meetings:
            event["term"] = event["academic_term"] or current_term(
                date.fromisoformat(event["starts"][:10])
            )
        terms = sorted(
            {event["term"] for event in meetings} | {active_term},
            key=lambda term: (
                int(term[-4:]),
                ("Spring", "Summer", "Fall").index(term.split()[0]),
            ),
            reverse=True,
        )
        term = request.args.get("term", active_term)
        if term not in terms:
            term = active_term
        selected = None
        member = request.args.get("member")
        if request.args.get("event"):
            event_id = request.args.get("event", type=int)
            selected = next(
                (event for event in meetings if event["id"] == event_id), None
            )
            if not selected:
                abort(404)
            term = selected["term"]
            member = None
        if (
            member
            and member not in people
            and (
                member not in g.accounts
                or not con.execute(
                    "select 1 from marks where person=%s limit 1", (member,)
                ).fetchone()
            )
        ):
            abort(404)

        def roll_names(recorded):
            # Retain historical attendance after someone graduates or leaves.
            yield from people.items()
            for person in set(recorded).difference(people):
                name, role = people[person]
                yield person, (name + " (archived)", role)

        query = request.args.get("q", "").strip()[:100]
        requested_mark = request.args.get("mark", "")
        mark_filter = requested_mark if requested_mark in MARKS else ""
        scoped = selected and selected["attendance_category"] in RESTRICTED

        if selected:
            event_id = selected["id"]
            marked = {row["person"]: row for row in records(con, event=event_id)}
            required = {
                row["person"]
                for row in con.execute(
                    "SELECT person FROM event_required WHERE event=%s", (event_id,)
                )
            }
            rows = []
            for person, (name, _) in roll_names(marked):
                if scoped and person not in required and person not in marked:
                    continue
                record = marked.get(person)
                rows.append(
                    {
                        "id": person,
                        "name": name,
                        "required": person in required,
                        "mark": record["value"] if record else "Unmarked",
                        "reason": record["reason"] if record else None,
                        "at": record["at"] if record else None,
                    }
                )
            sorts = EVENT_SORTS
        else:
            past = {
                event["id"]
                for event in meetings
                if event["term"] == term
                and not event["cancelled_at"]
                and event["starts"] <= now.strftime("%Y-%m-%dT%H:%M")
            }
            history = [
                row for row in records(con, person=member) if row["event"] in past
            ]
            if member:
                rows = [
                    dict(row, mark=row["value"], name=row["title"]) for row in history
                ]
                sorts = HISTORY_SORTS
            else:
                counts = Counter((row["person"], row["value"]) for row in history)
                rows = [
                    {
                        "id": person,
                        "name": name,
                        "present": counts[person, "Present"],
                        "late": counts[person, "Late"],
                        "absent": counts[person, "Absent"],
                        "excused": counts[person, "Excused"],
                    }
                    for person, (name, _) in roll_names(r["person"] for r in history)
                ]
                sorts = PERSON_SORTS

        sort = request.args.get("sort")
        if sort not in sorts:
            sort = next(iter(sorts))
        rows = [
            row
            for row in rows
            if query.casefold() in row["name"].casefold()
            and (
                not mark_filter
                or not (selected or member)
                or row["mark"] == mark_filter
            )
        ]
        if member:
            rows.sort(
                key=lambda row: (row["starts"], row["event"]), reverse=sort != "oldest"
            )
        else:
            rows.sort(key=lambda row: by_name(row["name"]))
        if sort == "first":
            rows.sort(key=lambda row: row["name"].casefold())
        elif sort == "present":
            rows.sort(key=lambda row: row["present"], reverse=True)
        elif sort == "missed":
            rows.sort(key=lambda row: row["absent"], reverse=True)
        elif sort == "mark":
            rows.sort(key=lambda row: MARKS.index(row["mark"]))
        elif sort == "recent" and selected:
            rows.sort(key=lambda row: row["at"] or "", reverse=True)

        return render_template(
            "attendance_roster.html",
            page="attendance_roster",
            people=people,
            terms=terms,
            term=term,
            meetings=meetings,
            selected=selected,
            member=member,
            rows=rows,
            filters={"q": query, "mark": mark_filter, "sort": sort},
            sorts=sorts,
            marks=MARKS,
            scoped=scoped,
        )
