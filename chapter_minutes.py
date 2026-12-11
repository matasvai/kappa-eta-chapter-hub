"""Versioned chapter meeting minutes and their PDF attachments."""

from base64 import b64decode
from binascii import Error as Base64Error
from datetime import datetime
from io import BytesIO
import re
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
# The static demo serializes each upload as URL-encoded base64.
UPLOAD_FORM_LIMIT = 4 * PDF_LIMIT + 64_000


def submitted_pdf():
    """Read a native form upload or its equivalent in the browser demo."""
    encoded = request.form.get("pdf_data")
    if request.form.get("pdf_oversize"):
        raise ValueError("Choose a PDF of 1 MB or less.")
    if encoded is not None:
        if len(encoded) > ((PDF_LIMIT + 2) // 3) * 4:
            raise ValueError("Choose a PDF of 1 MB or less.")
        try:
            data = b64decode(encoded, validate=True)
        except Base64Error as error:
            raise ValueError("Choose a PDF file and try again.") from error
        name = request.form.get("pdf_name", "")
    else:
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
    with app.app_context():
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("""
                CREATE TABLE IF NOT EXISTS minutes_pdfs (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, data BLOB NOT NULL
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS meeting_minutes (
                    event INTEGER NOT NULL REFERENCES events(id),
                    revision INTEGER NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('Draft','Published')),
                    body TEXT NOT NULL, author TEXT NOT NULL, saved_at TEXT NOT NULL,
                    pdf INTEGER REFERENCES minutes_pdfs(id),
                    PRIMARY KEY(event,revision)
                )
            """)
            if "pdf" not in {
                row["name"] for row in con.execute("PRAGMA table_info(meeting_minutes)")
            }:
                con.execute(
                    "ALTER TABLE meeting_minutes ADD COLUMN pdf INTEGER REFERENCES minutes_pdfs(id)"
                )

    @app.url_value_preprocessor
    def allow_pdf_form(endpoint, _values):
        if endpoint == "save_minutes":
            request.max_content_length = UPLOAD_FORM_LIMIT
            request.max_form_memory_size = UPLOAD_FORM_LIMIT

    def render_minutes(
        event=None, error=None, edited_body=None, submitted_revision=None
    ):
        con = db()
        secretary = g.person == "maya"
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
                SELECT max(n.revision) FROM meeting_minutes n WHERE n.event=e.id AND (? OR n.state='Published'))
            ORDER BY e.starts DESC,e.id DESC""",
            (secretary,),
        ).fetchall()
        selected = None
        versions = []
        if event is not None:
            selected = con.execute(
                "SELECT id,title,starts FROM events WHERE id=?", (event,)
            ).fetchone()
            if not selected:
                abort(404)
            versions = con.execute(
                """SELECT m.*,p.name AS pdf_name FROM meeting_minutes m
                LEFT JOIN minutes_pdfs p ON p.id=m.pdf
                WHERE m.event=? AND (? OR m.state='Published')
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
        if request.endpoint == "save_minutes" and g.person == "maya":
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
            WHERE m.event=? AND m.revision=? AND (m.state='Published' OR ?)""",
                (event, revision, g.person == "maya"),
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
        if g.person != "maya":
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

        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("SELECT id FROM events WHERE id=?", (event,)).fetchone():
                abort(404)
            current = con.execute(
                "SELECT * FROM meeting_minutes WHERE event=? ORDER BY revision DESC LIMIT 1",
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
                    "SELECT name,data FROM minutes_pdfs WHERE id=?", (current_pdf,)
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
                        "INSERT INTO minutes_pdfs(name,data) VALUES(?,?)", attachment
                    ).lastrowid
                con.execute(
                    """INSERT INTO meeting_minutes(event,revision,state,body,author,saved_at,pdf)
                    VALUES(?,?,?,?,?,?,?)""",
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
