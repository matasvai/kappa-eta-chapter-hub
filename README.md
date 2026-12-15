# Kappa Eta Chapter Hub

[Try with a temporary account](https://kappa-eta-hub-beta.vercel.app/try) · [Sign in to the beta](https://kappa-eta-hub-beta.vercel.app/) · [Public newsletter and calendar](https://kappa-eta-hub-beta.vercel.app/public) · [Fictional Pages demo](https://matasvai.github.io/kappa-eta-chapter-hub/)

The `beta` branch runs a shared, invitation-only chapter workspace on Vercel and Supabase. The GitHub Pages demo on `main` keeps its data in the browser. Scholarship and the ATO dues portal open as separate sites. The Hub has its own accounts, database and deployment.

## Share a temporary test account

Send [the test link](https://kappa-eta-hub-beta.vercel.app/try) to anyone who wants to try the Hub. Enter a name or nickname. Use **View as** to try officer and alumni tools or view an attendance warning. Choose **End test**, reload, close the tab or navigate away to clear the test. A new visit starts with a fresh sample chapter.

To demonstrate one workflow, choose **Start with** and then **Copy test link**. Each recipient gets a fresh sample chapter. You can also share a starting point directly.

- [Attendance warnings](https://kappa-eta-hub-beta.vercel.app/try#attendance) shows Jamie at three absence levels. Open the counted events. As Secretary, correct the food drive mark and return to Jamie to see the warning change.
- [Secretary check-in](https://kappa-eta-hub-beta.vercel.app/try#secretary) opens the meeting. Choose **Open check-in**, then **Try as member**. The [member practice link](https://kappa-eta-hub-beta.vercel.app/try#check-in) starts a separate scan.
- [Committee attendance](https://kappa-eta-hub-beta.vercel.app/try#committee) starts with an overdue report. Send it, switch to Secretary and acknowledge the report from the inbox. The Social Service Officer is the sample committee head and receives the acknowledgment.
- [Publish a meeting](https://kappa-eta-hub-beta.vercel.app/try#events), [review service hours](https://kappa-eta-hub-beta.vercel.app/try#service) or [explore alumni tools](https://kappa-eta-hub-beta.vercel.app/try#alumni).

Every tab runs the same chapter views in a dedicated browser worker with an in-memory SQLite database. The test has no hosted account or invitation and cannot see chapter records. Use the Secretary’s **Try as member** link to practice both sides of a QR check-in in one tab. Each device gets its own sample chapter. Files that visitors download remain on their devices.

## Start a chapter pilot

1. If the workspace is empty, open the private setup link in a signed-out browser. Enter your name, email and a unique password of at least 12 characters. The first account manages chapter access and starts as President. Existing administrators can sign in directly.
2. In **Settings → Chapter access**, invite a Secretary and a Social Service Officer. Use **Invite a roster** to paste two spreadsheet columns or load a CSV with names and email addresses. Review up to 100 people at a time. Invite members and alumni separately. Existing accounts keep their roles. Assign officer roles individually.
3. Give each person only their own private link. Invitations work once for the selected email address and last seven days. The Hub does not send them automatically. Password reset links last 30 minutes. Correcting a pending invitation or issuing a new link invalidates its previous link.
4. As President, publish a meeting on **This week**. Select the attendance category, semester and required members carefully. Times use Eastern time. Meetings can repeat weekly or every two weeks. Each date has its own attendance and RSVP records. An edit affects one date. Moving a meeting asks members to reconfirm.
5. As a member, open the meeting on **This week**, respond and check **Inbox**. On phones the bottom bar also opens the calendar and check-in. **Settings** includes home screen instructions, theme colors and a way to sign out of other sessions.
6. As Secretary, choose **Run QR check-in**, open the ten-minute window and choose **Display in room**. This shows a code and count without the names. Members can scan the QR code or type the room code and confirm. Close check-in, then use **Attendance roster** to verify the roll. Group marking applies only to selected, unmarked members after the start. Correct a mark individually and enter a reason visible to that member. Verify the change in the member’s account on a second device.

## Day-to-day chapter tools

- **Members** can choose which contact details to share in the directory. Login email stays private. The inbox shows recent notices, decisions, upcoming events, attendance changes and officer work. **My attendance** shows semester warnings for officer review. No disciplinary action happens automatically.
- **Secretary** can filter and export the roll, see members with warnings, record excuse decisions and publish versioned minutes. Drafts stay with the Secretary. Each revision supports a PDF up to 1 MiB.
- **Social Service Officer** can approve or decline entries, filter review history and export semester totals by member. The date of service determines the semester. Pending hours stay separate from approved hours.
- **Committee heads** record the end of a committee meeting under **Meeting obligations**, then send attendance within 48 hours. Opening the notification leaves the Secretary’s task in place until they acknowledge receipt. The Secretary records individual marks separately.
- **Officers** can track assignments and follow-up work. The President can edit, archive and restore notices and resources. Member votes are associated with accounts in the database.
- **President and Secretary** can preview newsletters and events under **Publications**. Confirm the audience before publishing. Public links are available only for public items. Alumni have their own workspace for RSVPs, newsletters and mentoring interests.
- **Administrator** can pause access, replace an invitation and transfer administration to an active officer. Both accounts sign in again after a transfer. Use **Settings → Term handoffs** for transition notes. **Dues ledger** opens the ATO Portal. **Budget / reimbursements** stays unconfigured until the administrator adds the chapter’s member-facing MoneyMinder URL under Settings.

## Event reminders

Choose a lead time under **Settings → Calendar reminders**. The Hub shows reminders in the inbox. Download a one-time calendar file or use **Private calendar subscription** in a hosted member account. After consent, copy the link while it is visible and subscribe through your calendar app. Anyone with the link can read the times, locations and titles of the included events. Keep it private.

Calendar apps control refresh timing and alerts. Check the Hub for last-minute changes. Revoke a lost link and remove the old subscription in your calendar app. Changing a password or chapter role, resetting a password or pausing access also revokes the feed. Email and SMS delivery are not connected.

## Local development

Install Python 3.13 and Podman or Docker. Run `./run` from the repository root. The first run downloads and checks the pinned browser runtime. It creates a virtual environment, starts a disposable PostgreSQL 17 instance on loopback and prints the path to a private setup file. Open the link inside the file. Stop with Ctrl+C to discard the local database. Set `PORT` to override the default port of 4178.

Run the tests in a separate disposable database with [uv](https://docs.astral.sh/uv/).

```sh
uv venv --python 3.13
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/ruff check .
.venv/bin/ruff format --check
scripts/check
```

For browser tests, install Playwright and the optional QR decoder. The pilot test starts a fresh, isolated database and local server. The temporary account test needs `./run` open in a second terminal.

```sh
uv pip install --python .venv/bin/python playwright==1.66.0 pillow==13.0.0 zxing-cpp==3.2.2
.venv/bin/python -m playwright install chromium webkit firefox
.venv/bin/python -m scripts.check_pilot_browser --decode-qr
.venv/bin/python scripts/check_tryout_browser.py
```

Pass `--browser webkit` or `--browser firefox` to either browser test to switch engines. The pilot test accepts `--evidence` with a directory for screenshots. All chapter actions in that test use disposable accounts.

## Operate the hosted beta

Deploy this branch to **kappa-eta-hub-beta** in the **ATO KH** Vercel team. Build the temporary workspace with `.venv/bin/python scripts/build_tryout.py` before each deployment. Include the generated `public/static/tryout-runtime/` directory in the upload. Only the build script and inputs are versioned. A Git push alone does not update the live beta. Apply pending migrations from `supabase/migrations` to **Kappa Eta Hub Beta** in Supabase before deploying code that depends on them. Verify the target in both CLIs before making changes. Check [database readiness](https://kappa-eta-hub-beta.vercel.app/health) after deployment.

Flask manages password hashes and revocable sessions in the private `hub` schema in Supabase Postgres. The server uses the restricted `hub_runtime` role via the transaction pooler with certificate verification. Browser database roles do not have schema access. The application enforces member and officer permissions. The certificate bundle contains public Supabase trust roots.

Configure `HUB_ORIGIN`, `HUB_PROJECT_REF`, `HUB_DATABASE_URL` and `HUB_SECRET_KEY` as server environment variables on the beta deployment. Keep the database URL and signing key sensitive. Use a separate key for previews and keep live database credentials out of previews, local tests and Git.

An authorized operator can issue a replacement first-use link **only while there are no accounts**. Use the authenticated Supabase CLI v3 linked to Kappa Eta Hub Beta. The command verifies the project reference and writes to a new owner-only file outside the repository.

```sh
.venv/bin/python manage.py --beta ~/.local/share/ato-hub-beta/new-setup.txt
```

For an existing administrator who has lost access, add `--recover` and choose a new file path. A new link invalidates the previous one. Share links privately and remove the file after use. Never paste setup URLs, QR codes, session cookies or credentials into an issue.
