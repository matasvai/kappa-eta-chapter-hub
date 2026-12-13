"""Create a single-use administrator link offline. Never shipped to Vercel."""

import argparse
import hashlib
import os
import re
import secrets
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from hub_db import CHAPTER_LOCK, connect

ROOT = Path(__file__).resolve().parent
BETA_ORIGIN = "https://kappa-eta-hub-beta.vercel.app"
BETA_REF_SHA256 = "0162a066f44fc11bb3deadaffb2970f9a6e2c5284adbf5090f596c337fc875c8"


def linked_beta():
    ref_path = ROOT / "supabase" / ".temp" / "project-ref"
    ref = ref_path.read_text().strip() if ref_path.is_file() else ""
    if (
        not re.fullmatch("[a-z]{20}", ref)
        or hashlib.sha256(ref.encode()).hexdigest() != BETA_REF_SHA256
    ):
        raise SystemExit("Link the Supabase CLI to Kappa Eta Hub Beta first.")
    return ref


def owner_statement(token, recovery):
    # The only variable data interpolated is the locally computed hex digest.
    # Never give the CLI the private link or its bearer token.
    digest = hashlib.sha256(token.encode()).hexdigest()
    if recovery:
        operation = f"""
            select id into owner_id from hub.accounts where is_admin and active;
            if owner_id is null then
                raise exception 'Expected an active chapter administrator.';
            end if;
            delete from hub.access_links where person = owner_id;
            insert into hub.access_links(digest,person,purpose,expires_at)
            values ('{digest}',owner_id,'reset',now()+interval '30 minutes');"""
    else:
        operation = f"""
            if exists(select 1 from hub.accounts) then
                raise exception 'Chapter already initialized.';
            end if;
            delete from hub.access_links where purpose = 'bootstrap';
            insert into hub.access_links(digest,purpose,expires_at)
            values ('{digest}','bootstrap',now()+interval '7 days');"""
    return f"""do $issue$
        declare owner_id text;
        begin
            perform pg_advisory_xact_lock({CHAPTER_LOCK});
            {operation}
        end $issue$;"""


def issue_link(path, recovery=False, *, beta=False):
    ref = linked_beta() if beta else None
    origin = BETA_ORIGIN if beta else os.environ["HUB_ORIGIN"].rstrip("/")
    purpose, expiry = ("reset", "30 minutes") if recovery else ("bootstrap", "7 days")
    token = secrets.token_urlsafe(32)
    statement = owner_statement(token, recovery)
    link = f"{origin}/activate#{purpose}.{token}"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write(
                f"Kappa Eta Chapter Hub beta\nPrivate administrator link · use once within {expiry}\n"
                f"Issued {datetime.now(UTC).isoformat()}\n\n{link}\n\n"
                "Open the full link in a signed-out browser. Keep it private.\n"
                "After signing in, go to Settings → Chapter access to invite a Secretary, members, and alumni.\n"
            )
        if beta:
            command = ["supabase", "db", "query", f"--remote={ref}", "--yes", statement]
            try:
                subprocess.run(command, cwd=ROOT, capture_output=True, check=True)
            except (FileNotFoundError, subprocess.CalledProcessError):
                raise SystemExit(
                    "Link creation failed. Check Supabase CLI access and the chapter setup state."
                ) from None
        else:
            try:
                with connect() as con:
                    con.execute(statement)
            except psycopg.errors.RaiseException as exc:
                raise SystemExit(exc.diag.message_primary) from None
    except BaseException:
        path.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "path", type=Path, help="New owner-only file outside this repository"
    )
    parser.add_argument(
        "--beta",
        action="store_true",
        help="Use the authenticated Supabase CLI for the hosted beta",
    )
    parser.add_argument(
        "--recover", action="store_true", help="Issue an administrator reset link"
    )
    args = parser.parse_args()
    target = args.path.expanduser().resolve()
    if target.is_relative_to(ROOT):
        parser.error("Choose a file outside this repository.")
    issue_link(target, args.recover, beta=args.beta)
    print("Private, single-use link saved.")
