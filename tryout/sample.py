"""Fictional data initialized in each visitor's private in-memory chapter."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from attendance_policy import current_term

PERSONAS = {
    "president": ("Jordan Ellis", "President"),
    "secretary": ("Maya Chen", "Secretary"),
    "service": ("Sam Rivera", "Social Service Officer"),
    "vp": ("Casey Patel", "Vice President"),
    "treasurer": ("Taylor Brooks", "Treasurer"),
    "scholarship": ("Logan Hayes", "Scholarship Chair"),
    "alumni": ("Alex Reed", "Alumni"),
    "warning": ("Jamie Park", "Member"),
}
EASTERN = ZoneInfo("America/New_York")


def seed(con, profiles):
    now = datetime.now(EASTERN)
    yesterday = (now - timedelta(days=1)).isoformat()
    term = current_term(now)

    def when(delta, hour):
        return (now + timedelta(days=delta)).strftime(f"%Y-%m-%dT{hour:02}:00")

    con.executemany(
        "insert into accounts(id,name,role) values(?,?,?)",
        [(person, *profile) for person, profile in profiles.items()],
    )
    con.executemany(
        """insert into events(id,title,place,starts,author,attendance_category,academic_term)
           values(?,?,?,?,'president',?,?)""",
        [
            (
                1,
                "Chapter meeting",
                "Student Union · Room 201",
                when(1, 19),
                "chapter",
                term,
            ),
            (
                2,
                "Beach cleanup",
                "Paradise Beach Park",
                when(3, 9),
                "mandatory_service",
                term,
            ),
            (
                3,
                "Brotherhood cookout",
                "Southgate pavilion",
                when(5, 17),
                "optional",
                term,
            ),
            (4, "Formal chapter meeting", "Chapter room", when(-2, 19), "formal", term),
            (
                5,
                "Chapter planning meeting",
                "Chapter room",
                when(-6, 19),
                "chapter",
                term,
            ),
            (
                6,
                "Food drive shift",
                "Campus pantry",
                when(-9, 10),
                "mandatory_service",
                term,
            ),
            (7, "Service committee", "Student Union", when(-4, 16), "committee", term),
        ],
    )
    con.executemany(
        "insert into event_required(event,person) values(7,?)",
        [(who,) for who in ("service", "treasurer", "secretary")],
    )
    ended = datetime.fromisoformat(when(-4, 17)).replace(tzinfo=EASTERN)
    con.execute(
        "insert into committee_reports(event,head,ended) values(7,'service',?)",
        (ended.astimezone(UTC).isoformat(),),
    )
    con.executemany(
        "insert into responses(event,person,value) values(1,?,'Going')",
        [(key,) for key in ("secretary", "president", "service", "vp")],
    )
    recorded = {4: when(-2, 20), 5: when(-6, 20), 6: when(-9, 11)}
    for event, person, mark in [
        (4, "warning", "Excused"),
        (4, "member", "Present"),
        (4, "vp", "Present"),
        (5, "member", "Present"),
        (5, "warning", "Absent"),
        (6, "warning", "Absent"),
        (5, "treasurer", "Late"),
    ]:
        con.execute("insert into marks values(?,?,?)", (event, person, mark))
        con.execute(
            """insert into changes(event,person,actor,previous,value,reason,at)
               values(?,?,'secretary','Unmarked',?,'Sample meeting roll',?)""",
            (event, person, mark, recorded[event]),
        )
    con.execute(
        """insert into meeting_minutes(event,revision,state,body,author,saved_at)
           values(4,1,'Published',?,'secretary',?)""",
        (
            "The chapter approved the beach cleanup. Meet at the north entrance. The service team will bring gloves and bags.",
            yesterday,
        ),
    )
    con.execute(
        """insert into announcements(title,body,pinned,due,published,author)
           values('Beach cleanup volunteers','Bring water and closed-toe shoes. Check the calendar to confirm your spot.',true,?,?,'president')""",
        (when(3, 9)[:10], yesterday),
    )
    con.execute(
        """insert into motions(title,author,published,form_id)
           values('Which activity should we plan next?','president',?,'sample-poll')""",
        (yesterday,),
    )
    con.executemany(
        "insert into motion_options values(1,?,?)",
        [(1, "Beach volleyball"), (2, "Bowling"), (3, "Kayaking")],
    )
    con.executemany(
        "insert into motion_votes values(1,?,?)",
        [("president", 1), ("secretary", 3), ("vp", 2)],
    )
    con.execute(
        """insert into chapter_requests(kind,person,title,minutes,service_date,details,submitted_at,submission_key)
           values('service','warning','Food pantry shift',120,?,'Sorted donations and packed grocery boxes.',?,'sample-service')""",
        (yesterday[:10], yesterday),
    )
    con.execute(
        """insert into chapter_requests(kind,person,status,title,minutes,service_date,details,submitted_at,submission_key,reviewed_by,reviewed_at)
           values('service','member','Approved','Campus cleanup',90,?,'Cleared trails near the botanical garden.',?,'past-service','service',?)""",
        (when(-4, 10)[:10], when(-4, 14), yesterday),
    )
    con.execute(
        """insert into chapter_requests(kind,person,event,details,submitted_at,submission_key,excuse_due_at)
           values('excuse','vp',1,'Required lab at the same time.',?,'sample-excuse',?)""",
        (
            yesterday,
            now.replace(hour=19, minute=0, second=0, microsecond=0).isoformat(),
        ),
    )
    con.execute(
        """insert into officer_tasks(title,assigned,due,status,creator,submission_key)
           values('Reserve the chapter room','secretary',?,'Open','president','room-task')""",
        (when(1, 19)[:10],),
    )
    con.execute(
        """insert into officer_task_history(task,actor,assigned,status,due,note,at)
           values(1,'president','secretary','Open',?,'Confirm seating for the full chapter.',?)""",
        (when(1, 19)[:10], yesterday),
    )
    con.executemany(
        """insert into community_publications(kind,audience,title,body,place,starts,published_at,publication_key,author)
           values(?,?,?,?,?,?,?,?,'president')""",
        [
            (
                "event",
                "public",
                "Beach cleanup",
                "Friends and family are welcome. Bring a water bottle.",
                "Paradise Beach Park",
                when(3, 9),
                yesterday,
                "cleanup",
            ),
            (
                "event",
                "alumni",
                "Alumni breakfast",
                "Meet the new officers and discuss mentoring.",
                "Student Union",
                when(6, 10),
                yesterday,
                "breakfast",
            ),
            (
                "newsletter",
                "public",
                "Kappa Eta in the community",
                "Our latest campus cleanup brought students and alumni together to restore the garden trails.",
                None,
                None,
                yesterday,
                "news",
            ),
        ],
    )
    con.execute(
        """insert into chapter_resources(category,title,description,url,author)
           values('Campus','Florida Tech','Campus information and student services.','https://www.fit.edu/','president')"""
    )
    con.commit()
