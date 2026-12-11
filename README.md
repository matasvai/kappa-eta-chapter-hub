# Kappa Eta Chapter Hub

**[Open the interactive chapter demo](https://matasvai.github.io/kappa-eta-chapter-hub/)**

Try a chapter vote, send the decision to an officer, and follow it through a handoff. The account menu lets you play each role. The demo also includes attendance, service hours, minutes, a link to the ATO dues portal, and the Scholarship workspace.

GitHub Pages runs the demo in your browser with fictional records. Your changes are private to that browser. Share the link to give someone their own copy of the walkthrough.

## Secretary and community walkthroughs

- [QR attendance walkthrough](https://matasvai.github.io/kappa-eta-chapter-hub/?route=%2Fqr-attendance). Open check-in as Maya, confirm as Alex, then return to the Secretary view to see the saved arrival. A real scan across two devices needs a shared server. On Pages, use the two views in one browser.
- [Chapter sign-in demo](https://matasvai.github.io/kappa-eta-chapter-hub/?route=%2Flogin). Choose Maya for the attendance roster and PDF minutes. Choose Avery for the alumni calendar, RSVPs, and mentoring and volunteer interests.
- [Public chapter site](https://matasvai.github.io/kappa-eta-chapter-hub/?route=%2Fpublic). Share this link with guests for the calendar and newsletter. Maya and Jordan use **Publications** to put an item on the public site or in the alumni workspace.
- Open **Settings** for theme presets, primary and secondary colors, and term handoffs for eligible accounts.

## Shared sign-in for a chapter pilot

Use a separate HTTPS staging deployment with shared database storage. Keep the Pages link as the passwordless proof of concept. A shared deployment must replace the persona switch and fictional roster before real chapter records are entered.

1. The chapter selects a sign-in provider and owns its project, sender address, and recovery access. With [Supabase Auth invitations](https://supabase.com/docs/guides/auth/users#inviting-users), a roster administrator can send invitations, require email verification, and allow the staging and live sign-in callback URLs. Disable self-service signup for internal accounts.
2. Associate the provider's stable user ID with an approved roster entry in the shared database. Verify current members against the chapter roster and verify alumni against chapter records before inviting them. Use a personal address for alumni. Record officer assignments separately so a change of office revokes the former officer's access without rewriting their history.
3. Check the verified account and current roster entry on every protected server request. Members get their own attendance and active chapter tools. The Secretary gets minutes and rolls, and the President and Secretary can publish community content. Alumni get the alumni dashboard, their own RSVPs, and opportunities. Guests get published public entries. Use [server-assigned roles](https://supabase.com/docs/guides/api/custom-claims-and-role-based-access-control-rbac) and private file storage for minutes. Require an active account before accepting a QR code, keep scan and roll writes on the server, and restrict them to the event roster where required.
4. Check a guest, a member, a Secretary, an alumnus, and a revoked account on staging. Use two separately signed-in devices to confirm the Secretary sees a phone check-in on the roll. Verify published PDF access, backups, and ownership before onboarding the chapter.

## Try the bylaw warnings

[Open Jamie Parker’s attendance demo](https://matasvai.github.io/kappa-eta-chapter-hub/?route=%2Fattendance-example) and select **Open Jamie’s attendance**. The three warnings cover different meeting types. Expand **Show counted events** on any warning to inspect the record. You can also select Jamie from the account menu. If you switch to Maya Chen (Secretary) and correct a mark, Jamie sees the updated warning when you return.

From Jamie’s account, open **Scholarship** to see the private warning for a fictional cumulative GPA below 2.50. Choose **Excuses** in the Hub to check an event’s filing deadline. As Riley Brooks, open **Meeting obligations** to see the overdue pantry committee report and send attendance to the Secretary. As Jordan Ellis (President), open **Voting** to post notice for a formal electronic motion.

![Chapter Hub overview](evidence/redesign/live-overview.png)

## Try a chapter decision

1. Open **Voting** as Alex and choose a service project.
2. Switch to Jordan Ellis (President). Close the motion and select **Assign follow-up**. Give an officer a deadline and instructions.
3. Switch to the assigned officer and open **Officer desk**. Hand off the task with a note. The next officer can complete it and trace the original vote.
4. To explore an existing example, open the closed winter pantry vote. Riley Brooks has the related assignment, and the planning minutes are in **Meeting minutes**.

## Run on your computer

Run `./run` and open **http://localhost:4178**. Devices using the same running local server share chapter records.

## Local data

Chapter records persist in `.demo-data/chapter.sqlite`. Set `HUB_DATA` to a different folder for an isolated trial. The Scholarship demo keeps its fictional academic records in the browser tab. The local account menu simulates roles. Use fictional information throughout.

After starting a fresh instance, run `.venv/bin/python seed_demo.py` once to add the winter pantry example. Re-running it preserves existing entries.

Run `.venv/bin/python tests/test_chapter.py` to check the dues link, event cancellation, reminders, and member routes using a temporary database. Browser evidence is in `evidence/redesign/`.

## GitHub Pages

The Pages workflow builds and publishes the demo when changes reach `main`. It packages the chapter application, templates, and browser runtime as static assets. The published site starts with generated sample records. The local chapter database and session key stay outside the repository and build.

For a local preview of the static build, run `python3 scripts/build_pages.py _site`, then `python3 -m http.server 8000 --directory _site`. The build downloads runtime dependencies. Use an empty output directory for each build.
