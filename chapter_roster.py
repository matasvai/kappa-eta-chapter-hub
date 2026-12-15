"""Secretary attendance overview, event roll and individual attendance history."""

from collections import Counter, defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

from attendance_policy import RESTRICTED, attendance_warnings, current_term
from chapter_exports import csv_download

EASTERN = ZoneInfo("America/New_York")
MARKS = ("Present", "Late", "Absent", "Excused", "Unmarked")
PERSON_SORTS = {
    "last": "Last name (A–Z)",
    "first": "First name (A–Z)",
    "missed": "Most unexcused absences",
    "present": "Most present marks",
    "warning": "Attendance warnings first",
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


def records(con, *, event=None, person=None, term=None, now=None):
    """Only fetch audit details for the requested meeting or member."""
    if event is not None:
        where, params = "m.event=%s", (event,)
    else:
        where = "m.person=%s AND e.academic_term=%s AND e.starts<=%s AND e.cancelled_at IS NULL"
        params = (person, term, now)
    return con.execute(
        f"""SELECT m.event,m.person,m.value,m.value as mark,c.reason,c.at,e.title,e.starts,
        e.id,e.cancelled_at,e.academic_term,e.attendance_category,
        exists(select 1 from event_required er where er.event=e.id and er.person=m.person) as required_for_member
        FROM marks m JOIN events e ON e.id=m.event
        LEFT JOIN changes c ON c.id=(
            SELECT max(ch.id) FROM changes ch WHERE ch.event=m.event AND ch.person=m.person
        ) WHERE {where}""",
        params,
    ).fetchall()


def semester_summary(con, term, now):
    """Count the roll in SQL. Only absences need individual bylaw checks."""
    past = "e.academic_term=%s AND e.starts<=%s AND e.cancelled_at IS NULL"
    counts = Counter()
    members = set()
    for row in con.execute(
        f"""SELECT m.person,m.value,count(*) AS n FROM marks m JOIN events e ON e.id=m.event
            WHERE {past} GROUP BY m.person,m.value""",
        (term, now),
    ):
        members.add(row["person"])
        counts[row["person"], row["value"]] = row["n"]
    absences = defaultdict(list)
    for row in con.execute(
        f"""SELECT e.id,e.title,e.starts,e.academic_term,e.cancelled_at,e.attendance_category,
            m.person,m.value AS mark,er.person IS NOT NULL AS required_for_member
            FROM marks m JOIN events e ON e.id=m.event
            LEFT JOIN event_required er ON er.event=m.event AND er.person=m.person
            WHERE {past} AND m.value IN ('Absent','Excused')""",
        (term, now),
    ):
        absences[row["person"]].append(row)
    warnings = {
        person: attendance_warnings(entries, term, now)
        for person, entries in absences.items()
    }
    return members, counts, warnings


LEVELS = {"over": "Limit exceeded", "at": "At the limit", "near": "One absence left"}


def export_roll(rows, selected, member, term, people):
    if selected or member:
        return csv_download(
            "chapter-attendance",
            [
                "Semester",
                "Meeting",
                "Start (ET)",
                "Member",
                "Mark",
                "Updated (ET)",
                "Event status",
            ],
            (
                [
                    term,
                    selected["title"] if selected else r["title"],
                    selected["starts"] if selected else r["starts"],
                    people[member][0] if member else r["name"],
                    r["mark"],
                    r["at"] or "",
                    "Cancelled"
                    if selected and selected["cancelled_at"]
                    else "Scheduled",
                ]
                for r in rows
            ),
        )
    return csv_download(
        "chapter-attendance-totals",
        ["Semester", "Member", *MARKS[:-1], "Review"],
        (
            [term, r["name"], *(r[mark.lower()] for mark in MARKS[:-1]), r["level"]]
            for r in rows
        ),
    )


def register_roster(app, db, people):
    @app.post("/attendance-roster/<int:event>/mark")
    def mark_group(event):
        if g.role != "Secretary":
            abort(403)
        con = db()
        row = con.execute("select * from events where id=%s", (event,)).fetchone()
        if not row:
            abort(404)
        now = datetime.now(EASTERN)
        if row["cancelled_at"] or row["starts"] > now.isoformat()[:16]:
            flash("Group marking is only available after a meeting starts.")
            abort(400)
        selected = set(request.form.getlist("person"))
        value = request.form.get("value")
        reason = request.form.get("reason", "").strip()
        if (
            not selected
            or not selected.issubset(people)
            or value not in MARKS[:-1]
            or not 1 <= len(reason) <= 200
        ):
            flash("Choose active members, an attendance mark and a reason.", "error")
            abort(400)
        if row["attendance_category"] in RESTRICTED:
            required = {
                r["person"]
                for r in con.execute(
                    "select person from event_required where event=%s", (event,)
                )
            }
            if not selected.issubset(required):
                abort(400)
        # The same chapter write lock guards manual corrections and QR scans.
        # Skip any marks created while the Secretary was selecting members.
        recorded = {
            r["person"]
            for r in con.execute("select person from marks where event=%s", (event,))
        }
        fresh = sorted(selected - recorded)
        if fresh:
            con.cursor().executemany(
                "insert into marks(event,person,value) values(%s,%s,%s)",
                ((event, person, value) for person in fresh),
            )
            con.cursor().executemany(
                """insert into changes(event,person,actor,previous,value,reason,at)
                   values(%s,%s,%s,'Unmarked',%s,%s,%s)""",
                (
                    (event, person, g.person, value, reason, now.isoformat())
                    for person in fresh
                ),
            )
        message = f"{len(fresh)} marked {value}."
        if len(fresh) < len(selected):
            message += f" Kept {len(selected) - len(fresh)} existing marks."
        flash(message)
        return redirect(url_for("attendance_roster", event=event))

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

        warnings = {}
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
            wall = now.isoformat()[:16]
            if member:
                history = records(con, person=member, term=term, now=wall)
                warnings[member] = attendance_warnings(history, term, wall)
                rows = [
                    dict(row, mark=row["value"], name=row["title"]) for row in history
                ]
                sorts = HISTORY_SORTS
            else:
                members, counts, warnings = semester_summary(con, term, wall)
                rows = [
                    {
                        "id": person,
                        "name": name,
                        "present": counts[person, "Present"],
                        "late": counts[person, "Late"],
                        "absent": counts[person, "Absent"],
                        "excused": counts[person, "Excused"],
                        "level": LEVELS[warnings[person][0]["level"]]
                        if warnings.get(person)
                        else "",
                    }
                    for person, (name, _) in roll_names(members)
                ]
                sorts = PERSON_SORTS

        totals = Counter(r["mark"] for r in rows) if selected else {}
        warning_only = (
            not selected and not member and request.args.get("focus") == "warnings"
        )
        sort = request.args.get("sort")
        if sort not in sorts:
            sort = next(iter(sorts))
        rows = [
            row
            for row in rows
            if query.casefold() in row["name"].casefold()
            and (not warning_only or row["level"])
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
        elif sort == "warning":
            order = [*LEVELS.values(), ""]
            rows.sort(key=lambda row: order.index(row["level"]))
        elif sort == "mark":
            rows.sort(key=lambda row: MARKS.index(row["mark"]))
        elif sort == "recent" and selected:
            rows.sort(key=lambda row: row["at"] or "", reverse=True)

        if request.args.get("format") == "csv":
            return export_roll(rows, selected, member, term, people)
        batch = bool(
            selected
            and not selected["cancelled_at"]
            and selected["starts"] <= now.isoformat()[:16]
            and any(r["mark"] == "Unmarked" for r in rows)
        )
        return render_template(
            "attendance_roster.html",
            warning_only=warning_only,
            warnings=warnings.get(member, []),
            totals=totals,
            batch=batch,
            download=url_for(
                "attendance_roster",
                format="csv",
                q=query,
                mark=mark_filter,
                sort=sort,
                term=term,
                member=member,
                event=selected["id"] if selected else None,
                focus="warnings" if warning_only else None,
            ),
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
