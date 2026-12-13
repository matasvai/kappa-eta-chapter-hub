"""Versioned chapter meeting minutes and their PDF attachments."""

import re
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from flask import (
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.utils import secure_filename

EASTERN = ZoneInfo("America/New_York")
PDF_LIMIT = 1024 * 1024
UPLOAD_FORM_LIMIT = PDF_LIMIT + 64_000


def submitted_pdf():
    upload = request.files.get("pdf")
    if not upload or not upload.filename:
        return None
    name = upload.filename
    data = upload.stream.read(PDF_LIMIT + 1)
    if len(data) > PDF_LIMIT:
        raise ValueError("Choose a PDF of 1 MB or less.")
    if (
        not name.lower().endswith(".pdf")
        or not re.match(rb"%PDF-[0-9]\.[0-9](?:\r\n?|\n)", data)
        or not data.rstrip().endswith(b"%%EOF")
    ):
        raise ValueError("Choose a valid PDF file.")
    filename = secure_filename(name[:-4])[:116] or "meeting-minutes"
    return filename + ".pdf", data


def register_minutes(app, db, people):

    @app.url_value_preprocessor
    def allow_pdf_form(endpoint, _values):
        if endpoint == "save_minutes":
            request.max_content_length = UPLOAD_FORM_LIMIT
            request.max_form_memory_size = UPLOAD_FORM_LIMIT

    def render_minutes(
        event=None, error=None, edited_body=None, submitted_revision=None
    ):
        con = db()
        secretary = g.role == "Secretary"
        meetings = (
            con.execute(
                "SELECT id,title,starts FROM events ORDER BY starts DESC,id DESC"
            ).fetchall()
            if secretary
            else []
        )
        archive = con.execute(
            """SELECT e.id,e.title,e.starts,m.state,m.saved_at FROM events e
            JOIN meeting_minutes m ON e.id=m.event WHERE m.revision=(
                SELECT max(n.revision) FROM meeting_minutes n WHERE n.event=e.id AND (%s OR n.state='Published'))
            ORDER BY e.starts DESC,e.id DESC""",
            (secretary,),
        ).fetchall()
        selected = None
        versions = []
        if event is not None:
            selected = con.execute(
                "SELECT id,title,starts FROM events WHERE id=%s", (event,)
            ).fetchone()
            if not selected:
                abort(404)
            versions = con.execute(
                """SELECT m.*,p.name AS pdf_name FROM meeting_minutes m
                LEFT JOIN minutes_pdfs p ON p.id=m.pdf
                WHERE m.event=%s AND (%s OR m.state='Published')
                ORDER BY m.revision DESC""",
                (event, secretary),
            ).fetchall()
        published = next((row for row in versions if row["state"] == "Published"), None)
        latest = versions[0] if versions else None
        return render_template(
            "minutes.html",
            page="minutes",
            people=people,
            e=None,
            secretary=secretary,
            meetings=meetings,
            archive=archive,
            selected=selected,
            versions=versions,
            latest=latest,
            published=published,
            error=error,
            edited_body=edited_body,
            submitted_revision=submitted_revision,
        )

    @app.errorhandler(413)
    def minutes_form_too_large(error):
        if request.endpoint == "save_minutes" and g.role == "Secretary":
            return render_minutes(
                request.view_args["event"], "Choose a PDF of 1 MB or less."
            ), 413
        return error

    @app.get("/minutes")
    def minutes():
        if not request.args.get("event"):
            return render_minutes()
        event = request.args.get("event", type=int)
        if event is None:
            abort(400)
        return render_minutes(event)

    @app.get("/minutes/<int:event>/<int:revision>.pdf")
    def minutes_pdf(event, revision):
        item = (
            db()
            .execute(
                """SELECT p.name,p.data FROM meeting_minutes m
            JOIN minutes_pdfs p ON p.id=m.pdf
            WHERE m.event=%s AND m.revision=%s AND (m.state='Published' OR %s)""",
                (event, revision, g.role == "Secretary"),
            )
            .fetchone()
        )
        if not item:
            abort(404)
        response = send_file(
            BytesIO(item["data"]),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=item["name"],
            conditional=False,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.post("/minutes/<int:event>")
    def save_minutes(event):
        if g.role != "Secretary":
            abort(403)
        revision = request.form.get("revision", type=int)
        body = request.form.get("body", "").strip()
        state = request.form.get("state")
        remove_pdf = request.form.get("remove_pdf") == "yes"
        if state not in ("Published", "Draft") or revision is None:
            abort(400)
        try:
            attachment = submitted_pdf()
            if attachment and remove_pdf:
                raise ValueError(
                    "Clear the remove option before attaching a replacement PDF."
                )
        except ValueError as error:
            return render_minutes(event, str(error), body, revision), 422
        if len(body) > 6000:
            return render_minutes(
                event, "Keep the meeting notes within 6,000 characters.", body, revision
            ), 422

        con = db()
        if not con.execute("SELECT id FROM events WHERE id=%s", (event,)).fetchone():
            abort(404)
        current = con.execute(
            "SELECT * FROM meeting_minutes WHERE event=%s ORDER BY revision DESC LIMIT 1",
            (event,),
        ).fetchone()
        existing_revision = current["revision"] if current else 0
        current_pdf = current["pdf"] if current else None
        keep_pdf = None if remove_pdf else current_pdf
        if not body and not (attachment or keep_pdf):
            return render_minutes(
                event, "Enter meeting notes or attach a PDF.", body, revision
            ), 422
        if attachment and current_pdf:
            saved = con.execute(
                "SELECT name,data FROM minutes_pdfs WHERE id=%s", (current_pdf,)
            ).fetchone()
            if (saved["name"], saved["data"]) == attachment:
                attachment = None
        if (
            current
            and not attachment
            and (current["body"], current["state"], current_pdf)
            == (body, state, keep_pdf)
        ):
            flash("This version is already saved.")
        elif existing_revision != revision:
            return render_minutes(
                event,
                "A newer version was saved. Copy your edits, then reopen the meeting to compare versions before saving.",
                body,
                revision,
            ), 409
        else:
            if attachment:
                keep_pdf = con.execute(
                    "INSERT INTO minutes_pdfs(name,data) VALUES(%s,%s) RETURNING id",
                    attachment,
                ).fetchone()["id"]
            con.execute(
                """INSERT INTO meeting_minutes(event,revision,state,body,author,saved_at,pdf)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                (
                    event,
                    revision + 1,
                    state,
                    body,
                    g.person,
                    datetime.now(EASTERN).isoformat(),
                    keep_pdf,
                ),
            )
            flash(
                "Minutes published to the chapter."
                if state == "Published"
                else "Draft saved."
            )
        return redirect(url_for("minutes", event=event))
