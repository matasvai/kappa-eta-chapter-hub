"""Preview a membership list, then issue individual invitation links."""

import csv
import io
import secrets
from uuid import uuid4

from flask import abort, g, render_template, request, session
from itsdangerous import BadSignature, URLSafeTimedSerializer

from chapter_access import digest, valid_email
from hub_db import db

BATCH_LIMIT = 100
AUDIENCES = ("Member", "Alumni")


def parse_roster(text):
    if not text or len(text.encode("utf-8")) > 30000:
        raise ValueError("Paste a list of names and email addresses up to 30 KB.")
    text = text.lstrip("\ufeff")
    reader = csv.reader(
        io.StringIO(text, newline=""),
        delimiter="\t" if "\t" in text else ",",
        strict=True,
    )
    people = []
    seen = set()
    try:
        for values in reader:
            if not values or not any(value.strip() for value in values):
                continue
            if len(values) != 2:
                raise ValueError(
                    f"Row {reader.line_num} needs exactly two columns, name and email."
                )
            name = " ".join(values[0].split())
            email = values[1].strip().lower()
            if (
                not people
                and name.lower() in ("name", "full name")
                and email in ("email", "email address")
            ):
                continue
            if len(people) >= BATCH_LIMIT:
                raise ValueError(f"Import up to {BATCH_LIMIT} accounts at once.")
            if (
                not 1 <= len(name) <= 80
                or not name.isprintable()
                or not valid_email(email)
            ):
                raise ValueError(f"Check the name and email on row {reader.line_num}.")
            if email in seen:
                raise ValueError(
                    f"The email on row {reader.line_num} appears twice. Remove the duplicate."
                )
            seen.add(email)
            people.append((name, email))
    except csv.Error as exc:
        raise ValueError(
            f"Check the separators and quotes near row {reader.line_num}."
        ) from exc
    if not people:
        raise ValueError("Add at least one person below the header.")
    return people


def register_imports(app):
    signer = URLSafeTimedSerializer(app.secret_key, salt="chapter-roster-preview")

    @app.route("/settings/access/import", methods=["GET", "POST"])
    def import_roster():
        if not g.admin:
            abort(403)
        roster = request.form.get("roster", "").strip()
        role = request.form.get("role", "Member")
        if role not in AUDIENCES:
            abort(400)

        def screen(**fields):
            return render_template(
                "import_roster.html",
                page="access",
                role_choice=role,
                audiences=AUDIENCES,
                roster=roster,
                limit=BATCH_LIMIT,
                **fields,
            )

        if request.method == "GET" or request.form.get("action") == "back":
            return screen()
        try:
            rows = parse_roster(roster)
        except ValueError as exc:
            return screen(error=str(exc)), 422
        con = db()
        known = {
            r["email"]
            for r in con.execute(
                "select email from accounts where email=any(%s)",
                ([email for name, email in rows],),
            )
        }
        new = [row for row in rows if row[1] not in known]
        # Bind confirmation to this administrator's session and to the exact
        # list of recipients shown in the preview, including who was skipped.
        signature = digest(repr((session["sid"], role, rows, new)))
        if request.form.get("action") == "preview":
            return screen(
                preview=rows,
                skipped=known,
                total=len(new),
                approval=signer.dumps(signature),
            )
        if request.form.get("action") != "confirm" or not new:
            abort(400)
        try:
            approved = signer.loads(request.form.get("approval", ""), max_age=900)
        except BadSignature:
            approved = ""
        if not secrets.compare_digest(approved, signature):
            return screen(
                error="The preview expired or the roster changed. Review the list again."
            ), 422
        accounts = [
            (uuid4().hex, name, email, role, secrets.token_urlsafe(32))
            for name, email in new
        ]
        cur = con.cursor()
        cur.executemany(
            "insert into accounts(id,name,email,role) values(%s,%s,%s,%s)",
            (entry[:4] for entry in accounts),
        )
        cur.executemany(
            """insert into access_links (digest,person,purpose,expires_at)
                values (%s,%s,'invite',now()+interval '7 days')""",
            ((digest(entry[4]), entry[0]) for entry in accounts),
        )
        cur.executemany(
            "insert into access_history(actor,subject,action) values(%s,%s,%s)",
            ((g.person, entry[0], "Invited as " + role) for entry in accounts),
        )
        links = [
            (name, email, app.config["HUB_ORIGIN"] + "/activate#invite." + key)
            for _, name, email, _, key in accounts
        ]
        return screen(links=links)
