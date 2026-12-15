"""Invitation-only access for one chapter. No identity or role comes from the client."""

import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask import abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.local import LocalProxy

from hub_db import CHAPTER_LOCK, db

ROLES = (
    "Member",
    "Secretary",
    "President",
    "Vice President",
    "Social Service Officer",
    "Treasurer",
    "Scholarship Chair",
    "Alumni",
)
PUBLIC = {"login", "activate", "public_site", "public_calendar_download", "static"}
ALUMNI = PUBLIC | {
    "alumni_workspace",
    "settings",
    "sign_out",
    "change_password",
    "end_other_sessions",
}
LOGIN_RETURN = re.compile(
    r"(?:/calendar|/updates|/qr-attendance|/meeting/[0-9]{1,9}(?:/qr-check-in)?)\Z"
)
PASSWORDS = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(36))
SESSION_LIFE = timedelta(days=7)
INVITE_LIFE = timedelta(days=7)
RESET_LIFE = timedelta(minutes=30)
people = LocalProxy(lambda: g.people)
officers = LocalProxy(lambda: g.officers)


class Directory(dict):
    """Only active members may be selected. Keep older authors identifiable."""

    def __missing__(self, key):
        return g.accounts.get(key, ("Former member", "Former member"))


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def valid_email(value):
    return (
        value.isprintable()
        and len(value) <= 254
        and re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", value)
    )


def matches(encoded, password):
    try:
        return PASSWORDS.verify(encoded or DUMMY_HASH, password)
    except VerifyMismatchError:
        return False


def history(subject, action, actor=None):
    db().execute(
        "insert into access_history (actor,subject,action) values (%s,%s,%s)",
        (actor or g.person, subject, action),
    )


def create_link(con, origin, purpose, person=None):
    token = secrets.token_urlsafe(32)
    lifetime = RESET_LIFE if purpose == "reset" else INVITE_LIFE
    if person:
        con.execute("delete from access_links where person=%s", (person,))
    con.execute(
        """insert into access_links (digest,person,purpose,expires_at)
           values (%s,%s,%s,now()+%s)""",
        (digest(token), person, purpose, lifetime),
    )
    # A fragment stays out of the HTTP request URL, Referer header and access logs.
    return f"{origin}/activate#{purpose}.{token}"


def limit_attempts(email):
    # Store keyed digests, never a list of guessed email addresses or raw IPs.
    g.auth_attempt = True
    address = request.remote_addr or "unknown"
    if os.getenv("VERCEL"):
        address = (
            request.headers.get("X-Vercel-Forwarded-For", address).split(",")[0].strip()
        )
    con = db()
    con.execute("delete from auth_limits where until_at < now()")
    for value, maximum in (("ip:" + address, 60), ("email:" + email[:254], 12)):
        key = hmac.digest(
            os.environ["HUB_SECRET_KEY"].encode(), value.encode(), "sha256"
        ).hex()
        row = con.execute(
            """insert into auth_limits (bucket,until_at,attempts) values (%s,now()+interval '15 minutes',1)
               on conflict (bucket) do update set attempts=auth_limits.attempts+1
               returning attempts""",
            (key,),
        ).fetchone()
        if row["attempts"] > maximum:
            return True
        if value.startswith("ip:"):
            g.ip_limit = key
        else:
            g.email_limit = key
    return False


def clear_success_limits(con):
    if g.get("email_limit"):
        con.execute("delete from auth_limits where bucket=%s", (g.email_limit,))
        con.execute(
            "update auth_limits set attempts=greatest(0,attempts-1) where bucket=%s",
            (g.ip_limit,),
        )


def signed_in(account, next_path=""):
    token = secrets.token_urlsafe(32)
    session.clear()
    session.permanent = True
    session.update(sid=token, csrf=secrets.token_urlsafe(32))
    con = db()
    con.execute("delete from sessions where expires_at <= now()")
    con.execute(
        "insert into sessions (digest,person,expires_at) values (%s,%s,now()+%s)",
        (digest(token), account["id"], SESSION_LIFE),
    )
    clear_success_limits(con)
    if account["role"] == "Alumni":
        return redirect(url_for("alumni_workspace"))
    return redirect(next_path or url_for("home"))


def register_access(app):
    origin = os.environ.get("HUB_ORIGIN", "").rstrip("/")
    if not origin and os.getenv("VERCEL_ENV") == "preview":
        origin = "https://" + os.environ["VERCEL_URL"]
    parsed = urlsplit(origin)
    local = parsed.hostname in {"127.0.0.1", "localhost"} and not os.getenv("VERCEL")
    if (
        (not local and parsed.scheme != "https")
        or not parsed.hostname
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Set HUB_ORIGIN to the beta HTTPS origin.")
    app.config.update(
        HUB_ORIGIN=origin,
        SECRET_KEY=os.environ["HUB_SECRET_KEY"],
        SESSION_COOKIE_NAME="hub_local" if local else "__Host-kappa-eta-beta",
        SESSION_COOKIE_SECURE=not local,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_REFRESH_EACH_REQUEST=False,
        PERMANENT_SESSION_LIFETIME=SESSION_LIFE,
        MAX_CONTENT_LENGTH=64000,
    )
    if len(app.secret_key) < 32:
        raise RuntimeError(
            "Generate a private Hub session key of at least 32 characters."
        )

    @app.before_request
    def identify():
        g.script_nonce = secrets.token_urlsafe(24)
        endpoint = request.endpoint
        g.person = g.role = None
        g.admin = False
        g.accounts, g.people, g.officers = {}, Directory(), Directory()
        # The tryout is a public shell. Never resolve a live identity for it.
        if endpoint in (None, "static", "health", "tryout", "subscription_feed"):
            return
        if not os.getenv("HUB_DATABASE_URL"):
            if endpoint in ("home", "login") and request.method == "GET":
                return render_template(
                    "login.html", page="login", unavailable=True
                ), 503
            return render_template(
                "problem.html",
                page="problem",
                heading="Workspace unavailable",
                explanation="Sign-in and chapter records are temporarily offline. Try again later.",
            ), 503
        if request.method == "OPTIONS":
            return
        if request.method == "POST":
            csrf = session.get("csrf")
            if not csrf or not secrets.compare_digest(
                request.form.get("csrf", "").encode(), csrf.encode()
            ):
                abort(403)
            if any("\x00" in val for _, val in request.form.items(multi=True)):
                abort(400)
        if any("\x00" in val for _, val in request.args.items(multi=True)):
            abort(400)
        session.setdefault("csrf", secrets.token_urlsafe(32))
        if session.get("sid"):
            if request.method == "POST":
                # Scans share a lock and rely on the unique mark key. Closing a
                # window, editing roll, or revoking access must wait for them.
                if endpoint == "qr_member":
                    db().execute(
                        "select pg_advisory_xact_lock_shared(%s)", (CHAPTER_LOCK,)
                    )
                else:
                    db().execute("select pg_advisory_xact_lock(%s)", (CHAPTER_LOCK,))
            account = (
                db()
                .execute(
                    """select a.id,a.name,a.email,a.role,a.is_admin,a.reminder_minutes from sessions s
                   join accounts a on a.id=s.person where s.digest=%s and a.active
                   and a.activated_at is not null and s.expires_at > now()""",
                    (digest(session["sid"]),),
                )
                .fetchone()
            )
            if account:
                g.person, g.role = account["id"], account["role"]
                g.admin, g.email = account["is_admin"], account["email"]
                g.reminder = account["reminder_minutes"]
                g.accounts[g.person] = (account["name"], g.role)
            else:
                session.pop("sid", None)
        if not g.person and endpoint not in PUBLIC:
            destination = request.full_path.rstrip("?")
            if LOGIN_RETURN.fullmatch(destination):
                return redirect(url_for("login", next=destination))
            return redirect(url_for("login"))
        if g.role == "Alumni" and endpoint not in ALUMNI:
            if endpoint == "home":
                return redirect(url_for("alumni_workspace"))
            abort(403)
        if endpoint == "qr_member" and g.person:
            g.people[g.person] = g.accounts[g.person]
        elif g.person and g.role != "Alumni" and endpoint not in PUBLIC:
            for row in db().execute(
                """select id,name,role,active from accounts where activated_at is not null
                   order by lower(name),id"""
            ):
                profile = (row["name"], row["role"])
                g.accounts[row["id"]] = profile
                if row["active"] and row["role"] != "Alumni":
                    g.people[row["id"]] = profile
                    if row["role"] != "Member":
                        g.officers[row["id"]] = profile

    @app.after_request
    def headers(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
            + (
                "form-action 'none'; worker-src 'self'; frame-src 'self'; connect-src 'none'; "
                if request.endpoint == "tryout"
                else "form-action 'self'; "
            )
            + "img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'nonce-" + g.script_nonce + "'"
        )
        if request.endpoint == "static" and request.path.startswith(
            "/static/tryout-runtime/0.29.3/"
        ):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        # Only the isolated test worker runs WebAssembly. Keep the same policy
        # in vercel.json for static files served outside Flask.
        if request.endpoint == "static" and request.path == "/static/tryout-worker.js":
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self';"
            )
        return response

    @app.route("/login", methods=["GET", "POST"])
    def login():
        next_path = request.values.get("next", "")
        if not LOGIN_RETURN.fullmatch(next_path):
            next_path = ""
        if g.person:
            return redirect(next_path or url_for("home"))
        if request.method == "GET":
            return render_template("login.html", page="login", next_path=next_path)
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if limit_attempts(email):
            return render_template(
                "login.html",
                page="login",
                next_path=next_path,
                error="Too many attempts. Try again in 15 minutes.",
            ), 429
        account = (
            db()
            .execute(
                """select id,role,password_hash from accounts
               where email=%s and active and activated_at is not null for update""",
                (email,),
            )
            .fetchone()
        )
        if (
            len(password) > 256
            or not matches(account and account["password_hash"], password)
            or not account
        ):
            return render_template(
                "login.html",
                page="login",
                next_path=next_path,
                error="Check your email and password. New members need an invitation.",
            ), 401
        return signed_in(account, next_path)

    @app.route("/activate", methods=["GET", "POST"])
    def activate():
        if g.person:
            flash("Sign out before opening a private account link.")
            return redirect(url_for("settings"))
        if request.method == "GET":
            return render_template("activate.html", page="activate")

        def issue(message, status=422):
            return render_template(
                "activate.html",
                page="activate",
                error=message,
                ticket=request.form.get("ticket", "")[:64],
            ), status

        con = db()
        con.execute("select pg_advisory_xact_lock(%s)", (CHAPTER_LOCK,))
        email = request.form.get("email", "").strip().lower()
        if limit_attempts(email):
            return issue("Too many attempts. Try again in 15 minutes.", 429)
        password = request.form.get("password", "")
        if not valid_email(email):
            return issue("Enter the email address for your invitation.")
        if not 12 <= len(password) <= 256 or password != request.form.get("confirm"):
            return issue(
                "Use at least 12 characters and enter the same password twice."
            )
        purpose, _, token = request.form.get("ticket", "").partition(".")
        if purpose not in ("bootstrap", "invite", "reset") or len(token) != 43:
            return issue("Open the full private link from the chapter administrator.")
        link = con.execute(
            """select person from access_links where digest=%s and purpose=%s
               and expires_at > now()""",
            (digest(token), purpose),
        ).fetchone()
        invalid = "This link is invalid, expired, or for another email. Ask the administrator for a new link."
        if not link:
            return issue(invalid)
        if purpose == "bootstrap":
            name = " ".join(request.form.get("name", "").split())
            if not 1 <= len(name) <= 80:
                return issue("Enter the name you use in the chapter.")
            if con.execute("select 1 from accounts limit 1").fetchone():
                return issue(invalid)
            account = con.execute(
                """insert into accounts (name,email,role,is_admin,password_hash,activated_at)
                   values (%s,%s,'President',true,%s,now()) returning id,role""",
                (name, email, PASSWORDS.hash(password)),
            ).fetchone()
        else:
            account = con.execute(
                """update accounts set password_hash=%s,activated_at=coalesce(activated_at,now())
                   where id=%s and active and email=%s returning id,role""",
                (PASSWORDS.hash(password), link["person"], email),
            ).fetchone()
            if not account:
                return issue(invalid)
        con.execute("delete from access_links where digest=%s", (digest(token),))
        con.execute("delete from sessions where person=%s", (account["id"],))
        con.execute("delete from calendar_feeds where person=%s", (account["id"],))
        history(
            account["id"],
            "Password reset" if purpose == "reset" else "Account activated",
            account["id"],
        )
        response = signed_in(account)
        flash("Your account is ready." if purpose != "reset" else "Password updated.")
        return response

    @app.post("/sign-out")
    def sign_out():
        db().execute("delete from sessions where digest=%s", (digest(session["sid"]),))
        session.clear()
        return redirect(url_for("login"))

    @app.context_processor
    def active_sessions():
        if request.endpoint != "settings" or not g.get("person"):
            return {}
        result = (
            db()
            .execute(
                """select count(*) n from sessions where person=%s and digest<>%s
               and expires_at>now()""",
                (g.person, digest(session["sid"])),
            )
            .fetchone()
        )
        return {"other_sessions": result["n"]}

    @app.post("/settings/sessions")
    def end_other_sessions():
        if request.form.get("action") != "end-others":
            abort(400)
        db().execute(
            "delete from sessions where person=%s and digest<>%s",
            (g.person, digest(session["sid"])),
        )
        flash("Signed out of other sessions. This browser is still signed in.")
        return redirect(url_for("settings"))

    @app.post("/settings/password")
    def change_password():
        new = request.form.get("password", "")
        if not 12 <= len(new) <= 256 or new != request.form.get("confirm"):
            flash("Use 12 to 256 characters and enter the same new password twice.")
            return redirect(url_for("settings", _anchor="password"))
        if limit_attempts(g.email):
            abort(429)
        con = db()
        current = con.execute(
            "select password_hash from accounts where id=%s", (g.person,)
        ).fetchone()
        if not matches(current["password_hash"], request.form.get("current", "")):
            flash("The current password did not match. Try again.")
            return redirect(url_for("settings", _anchor="password"))
        con.execute(
            "update accounts set password_hash=%s where id=%s",
            (PASSWORDS.hash(new), g.person),
        )
        con.execute("delete from sessions where person=%s", (g.person,))
        con.execute("delete from access_links where person=%s", (g.person,))
        con.execute("delete from calendar_feeds where person=%s", (g.person,))
        history(g.person, "Password changed")
        signed_in({"id": g.person, "role": g.role})
        flash("Password updated. Your other devices have been signed out.")
        return redirect(url_for("settings"))

    @app.route("/settings/access", methods=["GET", "POST"])
    def manage_access():
        if not g.admin:
            abort(403)
        con = db()

        def show(link=None, recipient=None, purpose=None, error=None):
            rows = con.execute(
                """select a.id,a.email,a.name,a.role,a.active,a.activated_at,a.is_admin,
                          l.purpose,l.expires_at > now() as has_link
                   from accounts a left join access_links l on a.id=l.person
                   order by a.active desc,lower(a.name),a.id"""
            ).fetchall()
            changes = con.execute(
                """select h.at,h.action,a.name as actor,s.name as subject
                   from access_history h join accounts a on a.id=h.actor
                   join accounts s on s.id=h.subject order by h.id desc limit 12"""
            ).fetchall()
            return render_template(
                "access.html",
                page="access",
                roles=ROLES,
                rows=rows,
                changes=changes,
                link=link,
                recipient=recipient,
                purpose=purpose,
                error=error,
            ), 422 if error else 200

        if request.method == "GET":
            return show()
        action = request.form.get("action")
        role = request.form.get("role")
        if action == "invite":
            name = " ".join(request.form.get("name", "").split())
            email = request.form.get("email", "").strip().lower()
            if not valid_email(email) or not 1 <= len(name) <= 80 or role not in ROLES:
                return show(error="Enter a name, a valid email, and a chapter role.")
            created = con.execute(
                """insert into accounts (name,email,role) values (%s,%s,%s)
                   on conflict (email) do nothing returning id""",
                (name, email, role),
            ).fetchone()
            if not created:
                return show(
                    error="This email already has an account. Open it below to manage access."
                )
            history(created["id"], "Invited as " + role)
            return show(
                create_link(con, app.config["HUB_ORIGIN"], "invite", created["id"]),
                email,
                "invite",
            )
        person = request.form.get("person")
        account = con.execute(
            "select id,name,email,active,role,activated_at,is_admin from accounts where id=%s for update",
            (person,),
        ).fetchone()
        if not account:
            abort(404)
        if account["is_admin"]:
            abort(403)
        if action == "correct" and account["active"] and not account["activated_at"]:
            name = " ".join(request.form.get("name", "").split())
            email = request.form.get("email", "").strip().lower()
            if not valid_email(email) or not 1 <= len(name) <= 80:
                return show(error="Enter a name and valid email for the invitation.")
            if con.execute(
                "select 1 from accounts where email=%s and id<>%s", (email, person)
            ).fetchone():
                return show(error="Another account already uses this email.")
            con.execute(
                "update accounts set name=%s,email=%s where id=%s",
                (name, email, person),
            )
            history(person, "Corrected pending invitation and revoked earlier link")
            return show(
                create_link(con, app.config["HUB_ORIGIN"], "invite", person),
                email,
                "invite",
            )
        if action == "link" and account["active"]:
            purpose = "reset" if account["activated_at"] else "invite"
            history(
                person,
                "Issued a "
                + (
                    "password reset" if purpose == "reset" else "replacement invitation"
                ),
            )
            return show(
                create_link(con, app.config["HUB_ORIGIN"], purpose, person),
                account["email"],
                purpose,
            )
        if action == "role" and role in ROLES and account["active"]:
            if account["role"] == role:
                flash("That role is already assigned.")
                return redirect(url_for("manage_access"))
            con.execute("update accounts set role=%s where id=%s", (role, person))
            message = f"Role changed from {account['role']} to {role}"
        elif action in ("disable", "enable"):
            con.execute(
                "update accounts set active=%s where id=%s",
                (action == "enable", person),
            )
            message = "Access paused" if action == "disable" else "Access restored"
        elif action == "revoke":
            message = "Private link revoked"
        else:
            abort(400)
        con.execute("delete from access_links where person=%s", (person,))
        if action != "revoke":
            con.execute("delete from sessions where person=%s", (person,))
            con.execute("delete from calendar_feeds where person=%s", (person,))
            if action == "disable" or (action == "role" and role == "Alumni"):
                con.execute("delete from directory_contacts where person=%s", (person,))
        history(person, message)
        flash(f"{account['name']} · {message}")
        return redirect(url_for("manage_access"))

    @app.post("/settings/administrator")
    def administrator():
        """Sensitive administration changes require a fresh password confirmation."""
        if not g.admin:
            abort(403)
        action = request.form.get("action")
        if action not in {"transfer", "office"}:
            abort(400)
        con = db()
        if limit_attempts(g.email):
            abort(429)
        admin = con.execute(
            "select password_hash from accounts where id=%s and is_admin for update",
            (g.person,),
        ).fetchone()
        current = request.form.get("current", "")
        if (
            not admin
            or len(current) > 256
            or not matches(admin["password_hash"], current)
        ):
            flash("The password did not match. No changes were made.")
            return redirect(url_for("manage_access"))
        if action == "office":
            role = request.form.get("role")
            if role not in ROLES or role == "Alumni":
                abort(400)
            if role == g.role:
                clear_success_limits(con)
                flash("You already hold that role.")
                return redirect(url_for("manage_access"))
            con.execute("update accounts set role=%s where id=%s", (role, g.person))
            con.execute("delete from sessions where person=%s", (g.person,))
            con.execute("delete from access_links where person=%s", (g.person,))
            con.execute("delete from calendar_feeds where person=%s", (g.person,))
            history(g.person, f"Administrator role changed from {g.role} to {role}")
            signed_in({"id": g.person, "role": role})
            flash(
                "Your chapter role has been updated. You still manage chapter access."
            )
            return redirect(url_for("manage_access"))
        if request.form.get("confirm") != "yes":
            abort(400)
        successor = con.execute(
            """select id,name from accounts where id=%s and active and not is_admin
               and activated_at is not null and role not in ('Member','Alumni') for update""",
            (request.form.get("successor"),),
        ).fetchone()
        if not successor:
            abort(400)
        # Demote before promotion to satisfy the unique partial index. Both writes
        # and session revocations commit together under the chapter lock.
        con.execute("update accounts set is_admin=false where id=%s", (g.person,))
        con.execute("update accounts set is_admin=true where id=%s", (successor["id"],))
        pair = (g.person, successor["id"])
        con.execute("delete from access_links where person in (%s,%s)", pair)
        con.execute("delete from sessions where person in (%s,%s)", pair)
        history(successor["id"], "Administration transferred")
        clear_success_limits(con)
        session.clear()
        flash("Chapter administration transferred. Both accounts must sign in again.")
        return redirect(url_for("login"))
