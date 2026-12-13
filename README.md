# Kappa Eta Chapter Hub

[Sign in to the beta](https://kappa-eta-hub-beta.vercel.app/) · [Public newsletter and calendar](https://kappa-eta-hub-beta.vercel.app/public) · [Fictional Pages demo](https://matasvai.github.io/kappa-eta-chapter-hub/)

The `beta` branch runs a shared, invitation-only chapter workspace on Vercel and Supabase. The GitHub Pages demo on `main` keeps its data in the browser. Scholarship and the ATO dues portal open as separate sites. The Hub has its own accounts, database and deployment.

## Start a chapter pilot

1. Open the private setup link in a signed-out browser. Enter your name, email and a unique password of at least 12 characters. The first account manages chapter access and starts as President.
2. In **Settings → Chapter access**, invite a Secretary, a Social Service Officer and members. Give each person their own link privately. Each invitation works once for the selected email address and lasts seven days. Password reset links last 30 minutes.
3. Publish an event as President. Choose the attendance category and semester carefully. Times use the Eastern time zone.
4. As Secretary, open the event and select **Run QR check-in**. Open the ten-minute window and display the code. A member scans the QR code, signs in and confirms attendance. The Secretary can watch arrivals, correct the roll with a reason and publish meeting minutes. PDF attachments are limited to 1 MiB per revision.
5. Use **Settings → Chapter access** to pause an account, issue a replacement link, change your own chapter role or transfer administration to another active officer. Both accounts sign in again after a transfer. A term handoff in Settings is a separate record.

Members can submit service hours and excuses, respond to events, see attendance warnings and participate in votes. Officers can review requests, manage assignments and publish notices. Alumni have a separate workspace. Only items explicitly published to the public audience appear on the public site.

Calendar downloads include the member's reminder preference. An imported calendar file is a snapshot. The beta does not send email or SMS. The MoneyMinder link is pending. Attendance warnings support officer review. Votes are associated with accounts in the database.

## Local development

Install Python 3.13 and Podman or Docker. Run `./run` from the repository root. It creates a virtual environment, starts a disposable PostgreSQL 17 instance on loopback and prints the path to a private setup file. Open the link inside the file. Stop with Ctrl+C to discard the local database. Set `PORT` to override the default port of 4178.

Run the tests in a separate disposable database with [uv](https://docs.astral.sh/uv/).

```sh
uv venv --python 3.13
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/ruff check .
.venv/bin/ruff format --check
scripts/check
```

## Operate the hosted beta

Deploy this branch to **kappa-eta-hub-beta** in the **ATO KH** Vercel team. A Git push alone does not update the live beta. Apply pending migrations from `supabase/migrations` to **Kappa Eta Hub Beta** in Supabase before deploying code that depends on them. Verify the target in both CLIs before making changes. Check [database readiness](https://kappa-eta-hub-beta.vercel.app/health) after deployment.

Flask manages password hashes and revocable sessions in the private `hub` schema in Supabase Postgres. The server uses the restricted `hub_runtime` role via the transaction pooler with certificate verification. Browser database roles do not have schema access. The application enforces member and officer permissions. The certificate bundle contains public Supabase trust roots.

Configure `HUB_ORIGIN`, `HUB_PROJECT_REF`, `HUB_DATABASE_URL` and `HUB_SECRET_KEY` as server environment variables on the beta deployment. Keep the database URL and signing key sensitive. Use a separate key for previews and keep live database credentials out of previews, local tests and Git.

An authorized operator can issue a replacement first-use link **only while there are no accounts**. Use the authenticated Supabase CLI v3 linked to Kappa Eta Hub Beta. The command verifies the project reference and writes to a new owner-only file outside the repository.

```sh
.venv/bin/python manage.py --beta ~/.local/share/ato-hub-beta/new-setup.txt
```

For an existing administrator who has lost access, add `--recover` and choose a new file path. A new link invalidates the previous one. Share links privately and remove the file after use. Never paste setup URLs, QR codes, session cookies or credentials into an issue.
