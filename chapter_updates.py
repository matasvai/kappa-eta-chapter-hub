"""Personal inbox. Visibility always follows the underlying chapter records."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

from bylaw_agenda import due_time

EASTERN = ZoneInfo("America/New_York")
WINDOW = timedelta(days=30)

# One round trip for both the header count and inbox. No bodies, ballots,
# review notes, excuse details or QR codes enter this result.
UPDATES = """
with viewer as (
    select %s::text as person, %s::text as role, %s::text as cutoff,
           %s::text as wall_now, %s::text as remind_until, %s::text as instant
), visible_events as (
    select e.* from events e cross join viewer v
    where (e.attendance_category is null or e.attendance_category not in ('executive','committee','elections')
        or exists (select 1 from event_required er where er.event=e.id and er.person=v.person))
), items as (
    select 'notice' as kind, a.id as item, a.title, coalesce(a.edited_at,a.published) as happened,
           a.due as extra, 'board' as target
    from announcements a where a.archived_at is null
    union all
    select case when e.cancelled_at is not null then 'cancelled' when e.revision>0 then 'changed' else 'scheduled' end,
           e.id,e.title,coalesce(e.cancelled_at,e.updated_at),e.starts,'meeting'
    from visible_events e cross join viewer v
    where e.cancelled_at is not null or e.revision>0 or (length(e.publish_key)=32 and e.starts>v.wall_now)
    union all
    select 'reminder',e.id,e.title,e.starts,e.starts,'meeting'
    from visible_events e cross join viewer v
    where e.cancelled_at is null and e.starts>v.wall_now and e.starts<=v.remind_until
        and not exists (select 1 from responses r where r.event=e.id and r.person=v.person
            and r.value='Can''t go' and (r.for_start is null or r.for_start=e.starts))
    union all
    select 'attendance',e.id,e.title,c.at,c.value,'meeting'
    from changes c join events e on e.id=c.event cross join viewer v
    where c.person=v.person and e.cancelled_at is null and c.id=(
        select max(ch.id) from changes ch where ch.person=c.person and ch.event=c.event)
    union all
    select 'minutes',m.event,e.title,m.saved_at,null,'minutes'
    from meeting_minutes m join events e on e.id=m.event
    where m.state='Published' and m.revision=(select max(x.revision) from meeting_minutes x
        where x.event=m.event and x.state='Published')
    union all
    select 'decision',q.id,coalesce(e.title,q.title),q.reviewed_at,q.status,q.kind
    from chapter_requests q left join events e on e.id=q.event cross join viewer v
    where q.person=v.person and q.reviewed_at is not null
    union all
    select 'review',q.id,coalesce(e.title,q.title),q.submitted_at,null,q.kind
    from chapter_requests q left join events e on e.id=q.event cross join viewer v
    where q.person<>v.person and q.status='Pending' and
        ((v.role='Secretary' and q.kind='excuse') or (v.role='Social Service Officer' and q.kind='service'))
    union all
    select 'assignment',t.id,t.title,h.at,t.due,'officers'
    from officer_tasks t join officer_task_history h on h.task=t.id cross join viewer v
    where t.assigned=v.person and v.role<>'Member' and t.status<>'Complete'
        and h.id=(select max(x.id) from officer_task_history x where x.task=t.id)
    union all
    select case when f.opens_at>v.instant then 'scheduled_vote' else 'vote' end,
           m.id,m.title,case when f.opens_at<=v.instant then f.opens_at else m.published end,f.opens_at,'votes'
    from motions m left join formal_motions f on f.motion=m.id cross join viewer v
    where m.closed is null and not exists(select 1 from motion_votes b where b.motion=m.id and b.person=v.person)
        and (f.motion is null or exists(select 1 from motion_electorate b where b.motion=m.id and b.person=v.person))
    union all
    select case when c.ended is null then 'committee_end' else 'committee_due' end,
           e.id,e.title,coalesce(c.ended,e.starts),null,'committee'
    from committee_reports c join events e on e.id=c.event cross join viewer v
    where c.head=v.person and c.sent is null and e.starts<=v.wall_now
        and e.attendance_category='committee' and e.cancelled_at is null
    union all
    select 'committee_received',e.id,e.title,c.sent,null,'committee'
    from committee_reports c join events e on e.id=c.event cross join viewer v
    where v.role='Secretary' and c.sent is not null and c.acknowledged is null
        and e.attendance_category='committee' and e.cancelled_at is null
    union all
    select 'committee_ack',e.id,e.title,c.acknowledged,null,'committee'
    from committee_reports c join events e on e.id=c.event cross join viewer v
    where c.head=v.person and c.acknowledged is not null
        and e.attendance_category='committee' and e.cancelled_at is null
    union all
    select 'handoff',h.id,h.role,h.sent_at,h.term,'handoffs'
    from officer_handoffs h cross join viewer v where h.recipient=v.person and h.received_at is null
)
select items.* from items cross join viewer v where happened>=v.cutoff order by happened desc, kind, item desc
limit 150
"""

LABELS = {
    "notice": ("Chapter board", "bookmark"),
    "scheduled": ("New event", "calendar-plus"),
    "changed": ("Event updated", "calendar-days"),
    "cancelled": ("Event cancelled", "calendar-days"),
    "reminder": ("Starting soon", "clock"),
    "attendance": ("Attendance", "calendar-check"),
    "minutes": ("Minutes published", "clipboard-list"),
    "review": ("Review requested", "clipboard-list"),
    "decision": ("Request reviewed", "circle-check"),
    "assignment": ("Officer assignment", "clipboard-list"),
    "vote": ("Voting open", "circle-check"),
    "scheduled_vote": ("Upcoming vote", "circle-check"),
    "handoff": ("Term handoff", "clipboard-list"),
    "committee_end": ("Record the committee end time", "clock"),
    "committee_due": ("Committee attendance due", "clock"),
    "committee_late": ("Committee report overdue", "clock"),
    "committee_received": ("Review committee attendance", "clipboard-list"),
    "committee_ack": ("Secretary acknowledged attendance", "circle-check"),
}


def local_stamp(value):
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(EASTERN) if stamp.tzinfo else stamp.replace(tzinfo=EASTERN)


def describe(row):
    kind, extra, item, target = (
        row[key] for key in ("kind", "extra", "item", "target")
    )
    label, icon = LABELS[kind]
    if target == "meeting":
        link = url_for("meeting", event=item)
        if kind == "attendance":
            label += " · " + extra
        else:
            label += local_stamp(extra).strftime(" · %b %-d, %-I:%M %p ET")
    elif target in ("service", "excuse"):
        name = "Service hours" if target == "service" else "Excuse"
        label = name + " · " + (extra or "Review requested")
        section = "review" if kind == "review" else "request"
        link = url_for(
            "service" if target == "service" else "excuses", _anchor=f"{section}-{item}"
        )
    elif target == "minutes":
        link = url_for("minutes", event=item)
    elif target == "votes":
        link = url_for("votes", _anchor=f"motion-{item}")
        if kind == "scheduled_vote":
            label += local_stamp(extra).strftime(" · Opens %b %-d at %-I:%M %p ET")
    elif target == "committee":
        link = url_for("meeting_obligations", _anchor=f"committee-{item}")
        if kind == "committee_due":
            label += (
                due_time(row["happened"])
                .astimezone(EASTERN)
                .strftime(" · %b %-d, %-I:%M %p ET")
            )
    elif target == "handoffs":
        link = "/handoffs"
        label += " · " + extra
    else:
        link = f"/board#post-{item}" if target == "board" else f"/officers#task-{item}"
        if extra:
            label += local_stamp(extra).strftime(" · Due %b %-d")
    return {"label": label, "icon": icon, "link": link}


def inbox(con):
    now = datetime.now(EASTERN)
    until = (now.astimezone(UTC) + timedelta(minutes=g.reminder)).astimezone(EASTERN)
    cutoff = now - WINDOW
    data = con.execute(
        UPDATES,
        (
            g.person,
            g.role,
            cutoff.date().isoformat(),
            now.isoformat()[:16],
            until.isoformat()[:16],
            now.astimezone(UTC).isoformat(),
        ),
    ).fetchall()
    read = {
        r["notice"]
        for r in con.execute(
            "select notice from notification_reads where person=%s and read_at>=%s",
            (g.person, cutoff.date().isoformat()),
        )
    }
    result = []
    for row in data:
        stamp = local_stamp(row["happened"])
        if row["kind"] == "committee_due" and now > due_time(row["happened"]):
            # A previously read reminder becomes a new notice at the deadline.
            row["kind"] = "committee_late"
            stamp = due_time(row["happened"]).astimezone(EASTERN)
        if row["kind"] == "reminder":
            stamp = (stamp.astimezone(UTC) - timedelta(minutes=g.reminder)).astimezone(
                EASTERN
            )
        if stamp < cutoff:
            continue
        fingerprint = f"{row['kind']}:{row['item']}:{row['happened']}"
        key = sha256(fingerprint.encode()).hexdigest()[:32]
        result.append({**row, "key": key, "read": key in read, "stamp": stamp})
    return sorted(result, key=lambda item: item["stamp"], reverse=True)


def register_updates(app, db):
    def current():
        if "inbox" not in g:
            g.inbox = inbox(db())
        return g.inbox

    @app.context_processor
    def inbox_count():
        if (
            not g.get("person")
            or "reminder" not in g
            or g.role == "Alumni"
            or request.endpoint
            in ("public_site", "login", "activate", "tryout", "health", "qr_arrivals")
        ):
            return {}
        return {"unread_count": sum(not row["read"] for row in current())}

    @app.get("/updates")
    def updates():
        unread = request.args.get("view") == "unread"
        rows = [
            {**row, **describe(row)}
            for row in current()
            if not unread or not row["read"]
        ]
        return render_template("updates.html", page="updates", rows=rows, unread=unread)

    @app.post("/updates")
    def read_updates():
        action = request.form.get("action")
        if action not in ("open", "read", "unread", "all"):
            abort(400)
        keys = set(request.form.getlist("notice"))
        items = [row for row in current() if row["key"] in keys]
        back = (
            url_for("updates", view="unread")
            if request.form.get("view") == "unread"
            else url_for("updates")
        )
        if not items or (action != "all" and len(items) != 1):
            flash("This update is no longer available.")
            return redirect(back)
        con = db()
        now = datetime.now(UTC)
        con.execute(
            "delete from notification_reads where person=%s and read_at<%s",
            (g.person, (now - WINDOW - timedelta(days=1)).isoformat()),
        )
        if action == "unread":
            con.execute(
                "delete from notification_reads where person=%s and notice=%s",
                (g.person, items[0]["key"]),
            )
        else:
            # Only mark items rendered in the submitted view. Concurrent posts stay new.
            con.cursor().executemany(
                """insert into notification_reads(person,notice,read_at) values(%s,%s,%s)
                   on conflict(person,notice) do nothing""",
                (
                    (g.person, row["key"], now.isoformat())
                    for row in items
                    if not row["read"]
                ),
            )
            if action == "open":
                return redirect(describe(items[0])["link"])
            if action == "all":
                flash("Marked the displayed updates as read.")
        return redirect(back)
