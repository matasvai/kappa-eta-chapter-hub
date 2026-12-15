"""Calendar checks and committee attendance reports under Articles V and VI."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

EASTERN = ZoneInfo("America/New_York")


def local_time(value):
    """Accept a real, unambiguous Eastern wall-clock time at minute precision."""
    try:
        wall = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        options = {
            wall.replace(tzinfo=EASTERN, fold=fold).astimezone(UTC) for fold in (0, 1)
        }
        valid = [
            instant
            for instant in options
            if instant.astimezone(EASTERN).replace(tzinfo=None) == wall
        ]
    except (OverflowError, TypeError, ValueError):
        return None
    return valid[0] if len(valid) == 1 else None


def due_time(ended):
    return datetime.fromisoformat(ended).astimezone(UTC) + timedelta(hours=48)


def show_time(value):
    return value.astimezone(EASTERN).strftime("%b %-d, %Y · %-I:%M %p %Z")


def committee_actions(con, now):
    """Keep unfinished work on This week even after the 30-day inbox window."""
    rows = con.execute(
        """select e.id, e.title, e.starts, r.head, r.ended, r.sent, r.acknowledged
           from committee_reports r join events e on e.id=r.event
           where e.attendance_category='committee' and e.cancelled_at is null
             and (r.head=%s or (%s and r.sent is not null and r.acknowledged is null))
           order by e.starts,e.id""",
        (g.person, g.role == "Secretary"),
    ).fetchall()
    g.is_committee_head = any(row["head"] == g.person for row in rows)
    tasks = {}
    for row in rows:
        if row["sent"]:
            if g.role == "Secretary" and not row["acknowledged"]:
                tasks.setdefault("receipt", ("Review committee attendance", row))
            continue
        if row["starts"] > now.isoformat()[:16]:
            continue
        label = "Record the committee end time"
        if row["ended"]:
            deadline = due_time(row["ended"])
            label = (
                "Committee report overdue"
                if now > deadline
                else "Send committee attendance"
            )
        tasks.setdefault("head", (label, row))
    return [
        (
            "clipboard-list",
            label,
            row["title"],
            url_for("meeting_obligations", _anchor=f"committee-{row['id']}"),
        )
        for label, row in tasks.values()
    ]


def register_bylaw_agenda(app, db, people):

    @app.context_processor
    def committee_access():
        if (
            not g.get("person")
            or g.role == "Alumni"
            or request.endpoint == "qr_arrivals"
        ):
            return {}
        if "is_committee_head" in g:
            return {"is_committee_head": g.is_committee_head}
        assigned = (
            db()
            .execute(
                """SELECT 1 FROM committee_reports r JOIN events e ON e.id=r.event
            WHERE r.head=%s AND e.attendance_category='committee' AND e.cancelled_at IS NULL LIMIT 1""",
                (g.person,),
            )
            .fetchone()
        )
        context = {"is_committee_head": bool(assigned)}
        if request.endpoint == "officer_desk":
            summary = (
                db()
                .execute(
                    """SELECT count(*) FILTER (WHERE r.sent IS NULL AND
                          r.ended::timestamptz + interval '48 hours' < now()) AS overdue,
                          count(*) FILTER (WHERE r.sent IS NOT NULL AND
                          r.acknowledged IS NULL AND %s) AS inbox
                   FROM committee_reports r JOIN events e ON r.event=e.id
                   WHERE e.attendance_category='committee' AND e.cancelled_at IS NULL
                     AND (%s OR r.head=%s)""",
                    (
                        g.role == "Secretary",
                        g.role in ("Secretary", "President"),
                        g.person,
                    ),
                )
                .fetchone()
            )
            context.update(
                overdue_reports=summary["overdue"], new_reports=summary["inbox"]
            )
        return context

    @app.get("/meeting-obligations")
    def meeting_obligations():
        if (
            people[g.person][1] == "Member"
            and not committee_access()["is_committee_head"]
        ):
            abort(403)
        now = datetime.now(UTC)
        month = request.args.get("month", now.astimezone(EASTERN).strftime("%Y-%m"))
        try:
            month_name = datetime.strptime(month, "%Y-%m")
            month = month_name.strftime("%Y-%m")
        except ValueError:
            abort(400)
        formal = (
            db()
            .execute(
                """SELECT id,title,starts FROM events WHERE attendance_category='formal'
            AND cancelled_at IS NULL AND substr(starts,1,7)=%s ORDER BY starts,id""",
                (month,),
            )
            .fetchall()
        )
        rows = db().execute(
            """SELECT e.id,e.title,e.starts,r.head,r.ended,r.sent,r.attendance,r.acknowledged
            FROM events e LEFT JOIN committee_reports r ON r.event=e.id
            WHERE e.attendance_category='committee' AND e.cancelled_at IS NULL
            AND (%s OR r.head=%s)
            ORDER BY r.sent IS NULL DESC, e.starts DESC, e.id DESC""",
            (g.role in ("Secretary", "President"), g.person),
        )
        entries = []
        for row in rows:
            item = dict(row)
            if row["ended"]:
                item["end_label"] = show_time(datetime.fromisoformat(row["ended"]))
                deadline = due_time(row["ended"])
                item["due_label"] = show_time(deadline)
                item["overdue"] = now > deadline and not row["sent"]
                item["sent_late"] = bool(
                    row["sent"] and datetime.fromisoformat(row["sent"]) > deadline
                )
            if row["sent"]:
                item["sent_label"] = show_time(datetime.fromisoformat(row["sent"]))
            if row["acknowledged"]:
                item["receipt_label"] = show_time(
                    datetime.fromisoformat(row["acknowledged"])
                )
            entries.append(item)
        return render_template(
            "bylaw_agenda.html",
            page="meeting_obligations",
            people=people,
            month=month,
            month_label=month_name.strftime("%B %Y"),
            formal=formal,
            entries=entries,
        )

    @app.post("/committee-reports/<int:event>/<action>")
    def committee_report_action(event, action):
        now = datetime.now(UTC)
        con = db()
        meeting = con.execute(
            """SELECT r.*,e.id,e.starts FROM events e
            LEFT JOIN committee_reports r ON r.event=e.id WHERE e.id=%s AND
            e.cancelled_at IS NULL AND e.attendance_category='committee'""",
            (event,),
        ).fetchone()
        if not meeting:
            abort(404)
        if action == "assign":
            if g.role != "President":
                abort(403)
            head = request.form.get("head")
            if head not in people:
                abort(400)
            if meeting["sent"]:
                abort(409)
            con.execute(
                """INSERT INTO committee_reports (event,head) VALUES(%s,%s)
                ON CONFLICT(event) DO UPDATE SET head=excluded.head""",
                (event, head),
            )
            flash("Committee head assigned.")
        elif action == "acknowledge":
            if g.role != "Secretary":
                abort(403)
            if not meeting["sent"]:
                abort(409)
            con.execute(
                "UPDATE committee_reports SET acknowledged=COALESCE(acknowledged,%s) WHERE event=%s",
                (now.isoformat(), event),
            )
            flash("Receipt recorded.")
        elif action in ("ended", "send"):
            if g.person != meeting["head"]:
                abort(403)
            if not meeting["sent"]:
                ended = meeting["ended"]
                if action == "ended":
                    instant = local_time(request.form.get("ended"))
                    scheduled = datetime.fromisoformat(meeting["starts"])
                    if (
                        instant is None
                        or instant > now
                        or instant.astimezone(EASTERN).replace(tzinfo=None) < scheduled
                    ):
                        flash(
                            "Enter an unambiguous Eastern time between the scheduled start and now."
                        )
                        return redirect(
                            url_for("meeting_obligations", _anchor=f"committee-{event}")
                        )
                    ended = instant.isoformat()
                elif not ended:
                    abort(
                        409,
                        description="Record the meeting end before sending attendance.",
                    )
                if action == "send":
                    attendance = request.form.get("attendance", "").strip()
                    if not 1 <= len(attendance) <= 3000:
                        abort(400)
                    con.execute(
                        "UPDATE committee_reports SET ended=%s, sent=%s, attendance=%s WHERE event=%s",
                        (ended, now.isoformat(), attendance, event),
                    )
                else:
                    con.execute(
                        "UPDATE committee_reports SET ended=%s WHERE event=%s",
                        (ended, event),
                    )
            flash(
                "Report delivered to the Secretary’s inbox."
                if action == "send"
                else "Meeting end recorded."
            )
        else:
            abort(404)
        return redirect(url_for("meeting_obligations", _anchor=f"committee-{event}"))
