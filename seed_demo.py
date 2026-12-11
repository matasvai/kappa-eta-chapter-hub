"""Optional fictional service-project walkthrough. Run after starting the Chapter Hub."""
from contextlib import closing
from datetime import datetime, time, timedelta
from pathlib import Path
import sqlite3
import os
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from attendance_policy import current_term
from bylaw_agenda import seed_committee_report_example

VERSION = "service-project-v1"
ZONE = ZoneInfo("America/New_York")


def sample_key(kind):
    return uuid5(NAMESPACE_URL, f"urn:ato:demo:{VERSION}:{kind}").hex


def seed_warning_member(con, now):
    """Add Jamie's editable attendance example once per semester in the caller's transaction."""
    con.execute("""CREATE TABLE IF NOT EXISTS demo_seed_versions(
        version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)""")
    term = current_term(now)
    inserted = con.execute(
        "INSERT INTO demo_seed_versions(version, applied_at) VALUES(?, ?) ON CONFLICT(version) DO NOTHING",
        (f"jamie-attendance-v1:{term}", now.isoformat()),
    )
    if not inserted.rowcount:
        return
    for days_ago, title, place, category, mark in (
        (8, "Weekly chapter meeting", "Chapter room", "chapter", "Absent"),
        (5, "Formal chapter meeting", "Chapter room", "formal", "Excused"),
        (2, "Required pantry service day", "Campus pantry", "mandatory_service", "Absent"),
    ):
        start = now - timedelta(days=days_ago)
        if current_term(start) != term:
            start = now.replace(hour=0, minute=0)
        event = con.execute(
            """INSERT INTO events(title,place,starts,author,attendance_category,academic_term)
               VALUES(?,?,?,'jordan',?,?)""",
            (title, place, start.strftime("%Y-%m-%dT%H:%M"), category, term),
        ).lastrowid
        con.execute("INSERT INTO marks(event,person,value) VALUES(?,'jamie',?)", (event, mark))
        con.execute(
            """INSERT INTO changes(event,person,actor,previous,value,reason,at)
               VALUES(?,'jamie','maya','Unmarked',?,'Fictional attendance example',?)""",
            (event, mark, now.isoformat()),
        )


def seed_attendance_example(con, now):
    version = "attendance-warning-v1"
    if con.execute("SELECT 1 FROM demo_seed_versions WHERE version=?", (version,)).fetchone():
        return False
    term = current_term(now.date())
    start = now - timedelta(days=1)
    if current_term(start.date()) != term:
        start = now
    event = con.execute(
        """INSERT INTO events(title,place,starts,author,attendance_category,academic_term)
           VALUES(?,?,?,'jordan','chapter',?)""",
        ("Chapter business meeting", "Chapter room", start.strftime("%Y-%m-%dT%H:%M"), term),
    ).lastrowid
    con.execute("INSERT INTO marks(event,person,value) VALUES(?,'sam','Absent')", (event,))
    con.execute(
        """INSERT INTO changes(event,person,actor,previous,value,reason,at)
           VALUES(?,'sam','maya','Unmarked','Absent','Fictional roll-call example',?)""",
        (event, now.isoformat()),
    )
    con.execute("INSERT INTO demo_seed_versions VALUES(?,?)", (version, now.isoformat()))
    return True


def seed(database):
    """Insert one connected storyline without updating existing chapter records."""
    if not database.is_file():
        raise RuntimeError("Start the demo before adding sample records.")
    with closing(sqlite3.connect(database)) as con, con:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        con.execute("CREATE TABLE IF NOT EXISTS demo_seed_versions(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        now = datetime.now(ZONE)
        added_committee = seed_committee_report_example(con, now)
        added_example = seed_attendance_example(con, now)
        if con.execute("SELECT 1 FROM demo_seed_versions WHERE version=?", (VERSION,)).fetchone():
            return added_example or added_committee
        if "source_motion" not in {r[1] for r in con.execute("PRAGMA table_info(officer_tasks)")}:
            raise RuntimeError("Start the current demo to initialize the officer task schema.")
        meeting_day = now.date() - timedelta(days=6)
        meeting_time = datetime.combine(meeting_day, time(19, 0), ZONE)
        closed_at = meeting_time + timedelta(minutes=25)
        due = (now.date() + timedelta(days=4)).isoformat()
        event = con.execute("""INSERT INTO events(title,place,starts,author)
            VALUES('Service planning meeting','Chapter room',?,'jordan')""",
            (meeting_time.strftime("%Y-%m-%dT%H:%M"),)).lastrowid
        con.execute("""INSERT INTO meeting_minutes(event,revision,state,body,author,saved_at)
            VALUES(?,1,'Published',?,'maya',?)""", (event,
            "Members compared two ways to support the winter pantry drive. The chapter selected a packing shift by a vote of 4 to 2. Riley will confirm table space and coordinate supplies. Sam volunteered to sort the first delivery before the shift.",
            (closed_at + timedelta(minutes=20)).isoformat()))
        motion = con.execute("""INSERT INTO motions(title,author,published,form_id,closed,closed_by)
            VALUES(?,'jordan',?,?,?,'jordan')""", ("How should we support the winter pantry drive?",
            meeting_time.isoformat(), sample_key("motion"), closed_at.isoformat())).lastrowid
        con.executemany("INSERT INTO motion_options(motion,position,label) VALUES(?,?,?)", [
            (motion, 1, "Host a packing shift"), (motion, 2, "Run a supply collection")])
        con.executemany("INSERT INTO motion_votes(motion,person,position) VALUES(?,?,?)", [
            (motion, person, choice) for person, choice in
            (("sam",1),("maya",1),("jordan",1),("riley",1),("casey",2),("alex",2))])
        task = con.execute("""INSERT INTO officer_tasks(title,assigned,due,status,creator,submission_key,version,source_motion)
            VALUES(?,'riley',?,'In progress','jordan',?,2,?)""", ("Coordinate the pantry packing shift",
            due, sample_key("officer-task"), motion)).lastrowid
        con.executemany("""INSERT INTO officer_task_history(task,actor,assigned,status,due,note,at)
            VALUES(?,?,'riley',?,?,?,?)""", [
            (task, "jordan", "Open", due, "Confirm table space and list the supplies for the packing shift.",
             (closed_at + timedelta(minutes=10)).isoformat()),
            (task, "riley", "In progress", due, "The tables are reserved. Sam is sorting the first delivery.",
             (meeting_time + timedelta(days=1)).isoformat())])
        service_day = now.date() - timedelta(days=1)
        con.execute("""INSERT INTO chapter_requests(kind,person,title,minutes,service_date,details,submitted_at,submission_key)
            VALUES('service','sam',?,90,?,?,?,?)""", ("Winter pantry drive preparation", service_day.isoformat(),
            "Sorted donated supplies and packed the first boxes for the chapter's pantry shift.",
            datetime.combine(service_day,time(16,30),ZONE).isoformat(),sample_key("service")))
        con.execute("INSERT INTO demo_seed_versions VALUES(?,?)",(VERSION,now.isoformat()))
    return True


if __name__ == "__main__":
    folder = Path(os.getenv("HUB_DATA", Path(__file__).resolve().parent / ".demo-data"))
    print("Sample records added." if seed(folder / "chapter.sqlite") else "Sample records already present.")
