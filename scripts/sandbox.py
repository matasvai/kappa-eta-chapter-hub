"""Start a private, short-lived Postgres for local testing or development."""

import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
from psycopg import sql


@contextmanager
def isolated_postgres():
    runtime = shutil.which("podman") or shutil.which("docker")
    if not runtime:
        raise SystemExit("Local development requires Podman or Docker.")
    for name in (
        "HUB_DATABASE_URL",
        "HUB_SECRET_KEY",
        "HUB_ORIGIN",
        "HUB_TEST_ADMIN_URL",
        "HUB_PROJECT_REF",
        "VERCEL",
        "VERCEL_ENV",
    ):
        os.environ.pop(name, None)
    owner_password = secrets.token_urlsafe(36)
    runtime_password = secrets.token_urlsafe(36)
    image = "docker.io/library/postgres:17-alpine"
    container = subprocess.check_output(
        [
            runtime,
            "run",
            "--rm",
            "-d",
            "-e",
            "POSTGRES_PASSWORD",
            "-e",
            "POSTGRES_DB=hub_test",
            "-p",
            "127.0.0.1::5432",
            image,
        ],
        env={**os.environ, "POSTGRES_PASSWORD": owner_password},
        text=True,
    ).strip()
    try:
        addr = subprocess.check_output(
            [runtime, "port", container, "5432/tcp"], text=True
        ).splitlines()[0]
        if not addr.startswith("127.0.0.1:"):
            raise SystemExit("Expected the disposable database on loopback.")
        owner_url = f"postgresql://postgres:{owner_password}@{addr}/hub_test"
        for attempt in range(80):
            try:
                connection = psycopg.connect(owner_url, connect_timeout=2)
                break
            except psycopg.OperationalError:
                if attempt == 79:
                    raise SystemExit("The disposable Postgres did not start.") from None
                time.sleep(0.25)
        with connection:
            for migration in sorted(Path("supabase/migrations").glob("*.sql")):
                connection.execute(migration.read_text())
            connection.execute(
                sql.SQL("alter role hub_runtime login password {}").format(
                    sql.Literal(runtime_password)
                )
            )
        os.environ.update(
            HUB_DATABASE_URL=f"postgresql://hub_runtime:{runtime_password}@{addr}/hub_test",
            HUB_ORIGIN="http://127.0.0.1:" + str(int(os.environ.get("PORT", "4178"))),
            HUB_SECRET_KEY=secrets.token_urlsafe(36),
        )
        yield owner_url
    finally:
        # Scope cleanup to the exact container created above.
        subprocess.run(
            [
                runtime,
                "exec",
                "-u",
                "postgres",
                container,
                "pg_ctl",
                "-m",
                "fast",
                "-w",
                "-t",
                "5",
                "stop",
            ],
            capture_output=True,
            check=False,
        )
        # --rm removes the stopped container. If shutdown failed, remove just
        # this disposable instance, including its anonymous volume.
        if (
            subprocess.run(
                [runtime, "inspect", container], capture_output=True, check=False
            ).returncode
            == 0
        ):
            subprocess.run(
                [runtime, "rm", "-f", "-v", container], capture_output=True, check=False
            )


def local():
    from waitress import serve

    from app import app
    from manage import issue_link

    with TemporaryDirectory(prefix="chapter-local-") as temp:
        first = Path(temp) / "setup.txt"
        issue_link(first)
        print(f"Disposable local Hub at {os.environ['HUB_ORIGIN']}", flush=True)
        print(f"Open the private setup link in {first}", flush=True)
        print("Stop with Ctrl+C to discard this local database.", flush=True)
        serve(app, host="127.0.0.1", port=int(os.environ.get("PORT", "4178")))


def stop(_signal, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    try:
        with isolated_postgres() as owner:
            if sys.argv[1:2] == ["check"]:
                import pytest

                os.environ["HUB_TEST_ADMIN_URL"] = owner
                raise SystemExit(pytest.main(["-q", "tests", *sys.argv[2:]]))
            local()
    except KeyboardInterrupt:
        pass
