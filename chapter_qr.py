"""Secretary-controlled QR check-in."""

import re
import secrets
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for
from qrcode import QRCode

from attendance_policy import RESTRICTED

EASTERN = ZoneInfo("America/New_York")
WINDOW = timedelta(minutes=10)

QR_RECORD = "Member QR check-in"


def now_utc():
    return datetime.now(UTC)


def qr_enabled(con, event):
    window = con.execute(
        "select closes_at from qr_windows where event=%s", (event,)
    ).fetchone()
    return active_window(window, now_utc())


def active_window(window, instant):
    return bool(
        window
        and window["closes_at"]
        and instant < datetime.fromisoformat(window["closes_at"])
    )


def normalize_code(value):
    code = re.sub(r"[-\s]", "", value).upper()
    return code if re.fullmatch(r"[0-9A-F]{12}", code) else ""


def scan_image(url):
    qr = QRCode()
    qr.add_data(url)
    matrix = qr.get_matrix()
    size = len(matrix)
    path = "".join(
        f"M{x} {y}h1v1h-1z"
        for y, row in enumerate(matrix)
        for x, filled in enumerate(row)
        if filled
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        'shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="white"/>'
        f'<path d="{path}"/></svg>'
    )
    return "data:image/svg+xml;base64," + b64encode(svg.encode("ascii")).decode("ascii")


def register_qr(app, db, people):

    app.jinja_env.globals["qr_enabled"] = lambda event: qr_enabled(db(), event)

    def detail(event, required=True):
        meeting = db().execute("SELECT * FROM events WHERE id=%s", (event,)).fetchone()
        if not meeting and required:
            abort(404)
        window = (
            db().execute("SELECT * FROM qr_windows WHERE event=%s", (event,)).fetchone()
        )
        return meeting, window

    def require_secretary():
        if g.role != "Secretary":
            abort(403)

    def show(view, **context):
        return render_template(
            "qr_attendance.html",
            page="qr_attendance",
            view=view,
            people=people,
            **context,
        )

    @app.get("/qr-attendance")
    def qr_attendance():

        events = (
            db()
            .execute(
                """SELECT e.id,e.title,e.starts FROM events e
            WHERE e.cancelled_at IS NULL
            ORDER BY abs(extract(epoch from (e.starts::timestamp - %s::timestamp))), e.id DESC LIMIT 20""",
                (now_utc().astimezone(EASTERN).isoformat()[:16],),
            )
            .fetchall()
            if g.role == "Secretary"
            else ()
        )
        active = (
            db()
            .execute(
                """select e.id,e.title,e.starts,w.closes_at,m.value as mark
               from qr_windows w join events e on e.id=w.event
               left join marks m on m.event=e.id and m.person=%s
               where w.closes_at>%s and e.cancelled_at is null
                 and (%s or e.attendance_category is null
                   or e.attendance_category not in ('committee','executive','elections')
                   or exists(select 1 from event_required r where r.event=e.id and r.person=%s))
               order by w.closes_at,e.id""",
                (g.person, now_utc().isoformat(), g.role == "Secretary", g.person),
            )
            .fetchall()
        )
        for row in active:
            row["expires"] = datetime.fromisoformat(row["closes_at"]).astimezone(
                EASTERN
            )
        return show("guide", events=events, active_checkins=active)

    def recorded_arrivals(event):
        return (
            db()
            .execute(
                """SELECT m.person, m.value AS mark, c.at
            FROM marks m JOIN changes c ON c.id=(
                SELECT newest.id FROM changes newest WHERE newest.event=m.event AND newest.person=m.person
                AND newest.reason=%s AND newest.actor=m.person AND newest.value='Present'
                ORDER BY newest.id DESC LIMIT 1)
            WHERE m.event=%s
            ORDER BY c.id DESC""",
                (QR_RECORD, event),
            )
            .fetchall()
        )

    @app.get("/meeting/<int:event>/qr/arrivals")
    def qr_arrivals(event):
        from hashlib import sha256

        require_secretary()
        meeting, window = detail(event)
        if meeting["cancelled_at"] or not active_window(window, now_utc()):
            return {"expiry": None}
        expiry = int(datetime.fromisoformat(window["closes_at"]).timestamp() * 1000)
        rows = recorded_arrivals(event)
        html = render_template("arrival_rows.html", arrivals=rows, people=people)
        return {
            "total": len(rows),
            "expiry": expiry,
            "html": html,
            "version": sha256(html.encode()).hexdigest(),
        }

    @app.route("/meeting/<int:event>/qr", methods=["GET", "POST"])
    def qr_secretary(event):
        require_secretary()
        if request.method == "POST":
            con = db()
            meeting, window = detail(event)
            action = request.form.get("action")
            if meeting["cancelled_at"]:
                flash("This event was cancelled. Check-in is closed.")
            elif action == "open":
                code = secrets.token_hex(6).upper()
                closes_at = (now_utc() + WINDOW).isoformat()
                con.execute(
                    """INSERT INTO qr_windows(event,code,closes_at) VALUES(%s,%s,%s)
                    ON CONFLICT(event) DO UPDATE SET code=excluded.code,closes_at=excluded.closes_at""",
                    (event, code, closes_at),
                )
                flash("QR check-in is open for 10 minutes.")
            elif action == "close" and window:
                con.execute(
                    "UPDATE qr_windows SET code=NULL,closes_at=NULL WHERE event=%s",
                    (event,),
                )
                flash("QR check-in closed. Saved attendance is in the roster.")
            else:
                abort(400)
            return redirect(url_for("qr_secretary", event=event))

        meeting, window = detail(event)
        active = not meeting["cancelled_at"] and active_window(window, now_utc())
        scan_link = (
            url_for("qr_member", event=event) + "#code=" + window["code"]
            if active
            else None
        )
        image = None
        manual_code = None
        expiry = None
        if active:
            # A second device can open a fresh practice session. Its code
            # must never point at a live chapter attendance route.
            scan_url = app.config["HUB_ORIGIN"] + (
                "/try#check-in" if g.get("tryout") else scan_link
            )
            image = scan_image(scan_url)
            manual_code = "-".join(window["code"][i : i + 4] for i in range(0, 12, 4))
            expiry = datetime.fromisoformat(window["closes_at"]).astimezone(EASTERN)
        arrivals = recorded_arrivals(event)
        return show(
            "secretary",
            meeting=meeting,
            active=active,
            enabled=bool(window),
            image=image,
            code=manual_code,
            scan_link=scan_link,
            expiry=expiry,
            arrivals=arrivals,
        )

    @app.route("/meeting/<int:event>/qr-check-in", methods=["GET", "POST"])
    def qr_member(event):
        if people[g.person][1] == "Alumni":
            abort(403)
        if request.method == "POST":
            con = db()
            meeting, window = detail(event)
            code = normalize_code(request.form.get("code", ""))
            instant = now_utc()
            if meeting["cancelled_at"] or not active_window(window, instant):
                flash("Check-in is closed. Ask the Secretary to open a new code.")
            elif not code or not secrets.compare_digest(code, window["code"]):
                flash(
                    "That code does not match. Scan the current QR or enter the code on the screen."
                )
            elif (
                meeting["attendance_category"] in RESTRICTED
                and not con.execute(
                    "SELECT 1 FROM event_required WHERE event=%s AND person=%s",
                    (event, g.person),
                ).fetchone()
            ):
                flash(
                    "You are outside this event’s attendance roster. Ask the Secretary to verify it."
                )
            else:
                result = con.execute(
                    "INSERT INTO marks VALUES(%s,%s,'Present') ON CONFLICT(event,person) DO NOTHING",
                    (event, g.person),
                )
                if result.rowcount:
                    con.execute(
                        """INSERT INTO changes(event,person,actor,previous,value,reason,at)
                        VALUES(%s,%s,%s,'Unmarked','Present',%s,%s)""",
                        (
                            event,
                            g.person,
                            g.person,
                            QR_RECORD,
                            instant.astimezone(EASTERN).isoformat(),
                        ),
                    )
                    flash("Check-in recorded. Your attendance is marked Present.")
                else:
                    flash(
                        "You already have an attendance mark. Ask the Secretary if it needs a correction."
                    )
            return redirect(url_for("qr_member", event=event))

        meeting, window = detail(event, required=False)
        if not meeting:
            return show("unavailable"), 404
        active = not meeting["cancelled_at"] and active_window(window, now_utc())
        mark = (
            db()
            .execute(
                "SELECT value FROM marks WHERE event=%s AND person=%s",
                (event, g.person),
            )
            .fetchone()
        )
        if meeting["attendance_category"] in RESTRICTED:
            eligible = (
                db()
                .execute(
                    "SELECT 1 FROM event_required WHERE event=%s AND person=%s",
                    (event, g.person),
                )
                .fetchone()
                is not None
            )
        else:
            eligible = True
        return show(
            "member",
            meeting=meeting,
            active=active,
            mark=mark["value"] if mark else None,
            eligible=eligible,
        )
