# Kappa Eta Chapter Hub

A local chapter demo with fictional members. Run `./run` and open **http://localhost:4178**. The account menu switches between members and named officers.

## Try a chapter decision

1. Open **Voting** as Alex and choose a service project.
2. Switch to Jordan Ellis (President). Close the motion and select **Assign follow-up**. Give an officer a deadline and instructions.
3. Switch to the assigned officer and open **Officer desk**. Hand off the task with a note. The next officer can complete it and trace the original vote.
4. To explore an existing example, open the closed winter pantry vote. Riley Brooks has the related assignment, and the planning minutes are in **Meeting minutes**.

## Local data

Chapter records persist in `.demo-data/chapter.sqlite`. Set `HUB_DATA` to a different folder for an isolated trial. The Scholarship demo keeps its fictional academic records in the browser tab. The local account menu simulates roles. Use fictional information throughout.

After starting a fresh instance, run `.venv/bin/python seed_demo.py` once to add the winter pantry example. Re-running it preserves existing entries.

Run `.venv/bin/python tests/test_chapter.py` to check the ledger, event cancellation, reminders, and member routes using a temporary database. Browser evidence is in `evidence/redesign/`.
