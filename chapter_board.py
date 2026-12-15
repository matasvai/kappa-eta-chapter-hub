"""Chapter notices, member directory, and resource library for the pilot."""

import re
from datetime import date, datetime
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

ZONE = ZoneInfo("America/New_York")
CATEGORIES = ("Chapter", "Campus", "Academic")


def valid_https(link):
    try:
        parsed = urlsplit(link)
        return (
            len(link) <= 2048
            and parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and "\\" not in link
            and all(c.isprintable() and not c.isspace() for c in link)
        )
    except ValueError:
        return False


def register_board(app, db, people):

    def view(page, title, **context):
        return render_template(
            "board.html",
            page=page,
            title=title,
            people=people,
            today=datetime.now(ZONE).date(),
            **context,
        )

    def require_president():
        if people[g.person][1] != "President":
            abort(403)

    @app.route("/board", methods=["GET", "POST"])
    def board():
        error = None
        post = None
        archive = request.args.get("archive") == "1"
        if archive:
            require_president()
        if request.method == "POST":
            require_president()
            con = db()
            now = datetime.now(ZONE).isoformat()
            if "post" in request.form:
                post = con.execute(
                    "select * from announcements where id=%s",
                    (request.form.get("post", type=int),),
                ).fetchone()
                if not post:
                    abort(404)
                if request.form.get("version") != (
                    post["edited_at"] or post["published"]
                ):
                    flash(
                        "That announcement changed. Review the saved version before trying again.",
                        "error",
                    )
                    return redirect(url_for("board"))
                action = request.form.get("action")
                if action in ("archive", "restore"):
                    con.execute(
                        "update announcements set archived_at=%s,edited_at=%s,editor=%s where id=%s",
                        (
                            now if action == "archive" else None,
                            now,
                            g.person,
                            post["id"],
                        ),
                    )
                    flash(
                        "Announcement archived."
                        if action == "archive"
                        else "Announcement restored."
                    )
                    return redirect(url_for("board"))
                if action != "edit" or post["archived_at"]:
                    abort(400)
            title = request.form.get("title", "").strip()
            body = request.form.get("body", "").strip()
            due = request.form.get("due", "").strip() or None
            pinned = "pinned" in request.form
            if due:
                try:
                    due = date.fromisoformat(due).isoformat()
                except ValueError:
                    error = "Enter a valid due date."
            if not (1 <= len(title) <= 100 and 1 <= len(body) <= 2000):
                error = "Enter a title of up to 100 characters and a message of up to 2,000 characters."
            if not error and post:
                con.execute(
                    """update announcements set title=%s,body=%s,pinned=%s,due=%s,edited_at=%s,editor=%s
                            where id=%s""",
                    (title, body, pinned, due, now, g.person, post["id"]),
                )
                flash("Announcement updated.")
                return redirect(url_for("board", _anchor=f"post-{post['id']}"))
            if not error:
                con.execute(
                    """INSERT INTO announcements(title,body,pinned,due,published,author)
                    VALUES(%s,%s,%s,%s,%s,%s)""",
                    (
                        title,
                        body,
                        pinned,
                        due,
                        datetime.now(ZONE).isoformat(),
                        g.person,
                    ),
                )
                flash("Announcement published.")
                return redirect(url_for("board"))
        notices = (
            db()
            .execute(
                """SELECT * FROM announcements where (archived_at is not null)=%s
                   ORDER BY pinned DESC, coalesce(edited_at,published) DESC, id DESC""",
                (archive,),
            )
            .fetchall()
        )
        return view(
            "board",
            "Chapter board",
            notices=notices,
            error=error,
            archived=archive,
            editing=post["id"] if post else None,
        ), 400 if error else 200

    @app.route("/directory", methods=["GET", "POST"])
    def directory():
        con = db()
        query = request.args.get("q", "").strip()[:100]
        group = request.args.get("group", "all")
        if group not in ("officers", "all"):
            group = "all"
        error = None
        if request.method == "POST":
            action = request.form.get("action")
            if action == "remove":
                con.execute(
                    "delete from directory_contacts where person=%s", (g.person,)
                )
                flash("Your contact details were removed from the directory.")
                return redirect(url_for("directory"))
            if action != "share":
                abort(400)
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            bio = " ".join(request.form.get("bio", "").split())
            if email and (
                len(email) > 254
                or not re.fullmatch(
                    r"[a-zA-Z0-9_.+%-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", email
                )
            ):
                error = "Enter a valid email address or leave it blank."
            elif phone and (
                len(phone) > 32
                or not re.fullmatch(r"\+?[0-9 ().-]+", phone)
                or not 7 <= sum(c.isdigit() for c in phone) <= 15
            ):
                error = "Enter a phone number with 7 to 15 digits or leave it blank."
            elif len(bio) > 160 or not (bio or email or phone):
                error = "Share an email, a phone number or an introduction of up to 160 characters."
            else:
                con.execute(
                    """insert into directory_contacts(person,email,phone,bio) values(%s,%s,%s,%s)
                          on conflict(person) do update set email=excluded.email,phone=excluded.phone,bio=excluded.bio""",
                    (g.person, email, phone, bio),
                )
                flash("Contact details updated for chapter members.")
                return redirect(url_for("directory", _anchor="profile"))
        contacts = {
            r["person"]: r for r in con.execute("select * from directory_contacts")
        }
        members = []
        for person, (name, role) in people.items():
            if group == "officers" and role == "Member":
                continue
            contact = contacts.get(person, {})
            if (
                query.casefold()
                not in f"{name} {role} {contact.get('bio', '')}".casefold()
            ):
                continue
            members.append(
                {
                    "name": name,
                    "role": role,
                    "contact": contact,
                    "mail": quote(contact.get("email", ""), safe="@.+-"),
                    "tel": re.sub(r"[^+0-9]", "", contact.get("phone", "")),
                }
            )
        members.sort(
            key=lambda member: (member["role"] == "Member", member["name"].casefold())
        )
        return view(
            "directory",
            "Member directory",
            query=query,
            group=group,
            members=members,
            mine=contacts.get(g.person, {}),
            error=error,
        ), 422 if error else 200

    @app.route("/resources", methods=["GET", "POST"])
    def resources():
        error = None
        if request.method == "POST":
            require_president()
            category = request.form.get("category")
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            link = request.form.get("url", "").strip()
            if (
                category not in CATEGORIES
                or not 1 <= len(title) <= 100
                or len(description) > 240
            ):
                error = "Choose a category and enter a title of up to 100 characters. Keep the description under 241 characters."
            elif not valid_https(link):
                error = (
                    "Enter an HTTPS web address with a hostname and no sign-in details."
                )
            if not error and "resource" in request.form:
                saved = db().execute(
                    """update chapter_resources set category=%s,title=%s,description=%s,url=%s,revision=revision+1
                                  where id=%s and archived=0 and revision=%s""",
                    (
                        category,
                        title,
                        description,
                        link,
                        request.form.get("resource", type=int),
                        request.form.get("revision", 0, type=int),
                    ),
                )
                if not saved.rowcount:
                    flash(
                        "This resource changed. Review the latest version before editing.",
                        "error",
                    )
                    return redirect(url_for("resources"))
                flash("Resource updated.")
                return redirect(url_for("resources"))
            if not error:
                con = db()
                con.execute(
                    """INSERT INTO chapter_resources(category,title,description,url,author)
                    VALUES(%s,%s,%s,%s,%s)""",
                    (category, title, description, link, g.person),
                )
                flash("Resource added.")
                return redirect(url_for("resources"))
        archive = request.args.get("archive") == "1"
        if archive:
            require_president()
        links = (
            db()
            .execute(
                "SELECT * FROM chapter_resources WHERE archived=%s ORDER BY lower(title)",
                (int(archive),),
            )
            .fetchall()
        )
        return view(
            "resources",
            "Resource library",
            links=links,
            archived=archive,
            editing=request.form.get("resource", type=int),
            categories=CATEGORIES,
            error=error,
        ), 400 if error else 200

    @app.post("/resources/<int:resource>/archive")
    def archive_resource(resource):
        require_president()
        con = db()
        restore = request.form.get("action") == "restore"
        changed = con.execute(
            "UPDATE chapter_resources SET archived=%s,revision=revision+1 WHERE id=%s and revision=%s and archived=%s",
            (
                int(not restore),
                resource,
                request.form.get("revision", 0, type=int),
                int(restore),
            ),
        )
        if not changed.rowcount:
            flash(
                "That resource changed. Review the latest version and try again.",
                "error",
            )
            return redirect(url_for("resources"))
        flash("Resource restored." if restore else "Resource archived.")
        return redirect(url_for("resources"))
