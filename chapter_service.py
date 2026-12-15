"""Service totals use dates of service, independent of review dates."""

from collections import Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import abort, g, render_template, request, url_for

from attendance_policy import current_term
from chapter_exports import csv_download

EASTERN = ZoneInfo("America/New_York")
SORTS = {
    "name": "Last name",
    "hours": "Most approved hours",
    "pending": "Most pending hours",
    "least": "Fewest approved hours",
}


def service_totals(con, person, term):
    entries = con.execute(
        """select status,minutes,service_date from chapter_requests
           where kind='service' and person=%s and status in ('Pending','Approved')""",
        (person,),
    )
    totals = Counter()
    for entry in entries:
        if current_term(date.fromisoformat(entry["service_date"])) == term:
            totals[entry["status"]] += entry["minutes"]
    return totals


def hours(minutes):
    return f"{minutes / 60:.2f}".rstrip("0").rstrip(".")


def register_service(app, db, people):
    app.jinja_env.globals["hours"] = hours

    @app.get("/service/summary")
    def service_summary():
        if g.role != "Social Service Officer":
            abort(403)
        current = current_term(datetime.now(EASTERN))
        entries = (
            db()
            .execute(
                """select person,status,service_date,minutes from chapter_requests
               where kind='service' and status in ('Approved','Pending')
               order by service_date desc,id desc"""
            )
            .fetchall()
        )
        by_term = {}
        for entry in entries:
            by_term.setdefault(
                current_term(date.fromisoformat(entry["service_date"])), []
            ).append(entry)
        terms = list(dict.fromkeys([current, *by_term]))
        term = request.args.get("term")
        if term not in terms:
            term = current
        items = by_term.get(term, ())
        query = request.args.get("q", "").strip()[:100]
        order = request.args.get("sort")
        if order not in SORTS:
            order = "name"
        people_ids = set(people)
        counts = Counter()
        totals = Counter()
        for record in items:
            person = record["person"]
            people_ids.add(person)
            status = record["status"]
            totals[person, status] += record["minutes"]
            counts[person, status] += 1
        members = []
        for person in sorted(people_ids):
            name = people[person][0] + (" (archived)" if person not in people else "")
            if query.casefold() not in name.casefold():
                continue
            members.append(
                {
                    "id": person,
                    "name": name,
                    "approved": totals[person, "Approved"],
                    "pending": totals[person, "Pending"],
                    "entries": counts[person, "Approved"],
                }
            )
        members.sort(
            key=lambda r: (
                r["name"].removesuffix(" (archived)").split()[-1].casefold(),
                r["name"].casefold(),
            )
        )
        if order != "name":
            members.sort(
                key=lambda r: r["pending" if order == "pending" else "approved"],
                reverse=order != "least",
            )
        if request.args.get("format") == "csv":
            return csv_download(
                "chapter-service-totals",
                [
                    "Semester",
                    "Member",
                    "Approved entries",
                    "Approved hours",
                    "Pending hours",
                    "Approved minutes",
                    "Pending minutes",
                ],
                (
                    [
                        term,
                        row["name"],
                        row["entries"],
                        hours(row["approved"]),
                        hours(row["pending"]),
                        row["approved"],
                        row["pending"],
                    ]
                    for row in members
                ),
            )
        return render_template(
            "service_summary.html",
            page="service",
            members=members,
            terms=terms,
            term=term,
            query=query,
            order=order,
            sorts=SORTS,
            approved=sum(r["approved"] for r in members),
            pending=sum(r["pending"] for r in members),
            download=url_for(
                "service_summary", format="csv", term=term, q=query, sort=order
            ),
        )
