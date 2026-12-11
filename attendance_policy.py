"""Kappa Eta bylaws, Article V §1.2.1. Limits apply per academic semester."""

from collections import defaultdict
from datetime import date, datetime


LIMITS = {
    "chapter": {"label": "Chapter meetings", "excused": 3, "unexcused": 2},
    "formal": {"label": "Formal chapter meetings", "excused": 1, "unexcused": 0},
    "executive": {
        "label": "Executive committee meetings",
        "excused": 2,
        "unexcused": 1,
    },
    "committee": {"label": "Committee meetings", "excused": 2, "unexcused": 2},
    "mandatory_service": {
        "label": "Mandatory service or philanthropy events",
        "excused": 1,
        "unexcused": 0,
    },
    "elections": {"label": "Elections", "excused": 0, "unexcused": 0},
}

RESTRICTED = frozenset({"executive", "committee", "elections"})
ABSENCE_TYPES = {"Absent": "unexcused", "Excused": "excused"}
SEVERITY = {"over": 0, "at": 1, "near": 2}


def current_term(day: date) -> str:
    """Suggest a demo semester. The semester assigned to an event governs counting."""
    if day.month <= 5:
        term = "Spring"
    elif day.month <= 7:
        term = "Summer"
    else:
        term = "Fall"
    return f"{term} {day.year}"


def attendance_warnings(rows, term: str, now: str | datetime) -> list[dict]:
    """Summarize a member's current marks, one row per event, in local chapter time."""
    if isinstance(now, datetime):
        now = now.strftime("%Y-%m-%dT%H:%M")
    events = defaultdict(list)
    for row in rows:
        category = row["attendance_category"]
        if row["academic_term"] != term or row["cancelled_at"] or row["starts"] > now:
            continue
        if category not in LIMITS or (
            category in RESTRICTED and not row["required_for_member"]
        ):
            continue
        kind = ABSENCE_TYPES.get(row["mark"])
        if kind:
            events[category, kind].append({"id": row["id"], "title": row["title"]})

    warnings = []
    for category, rule in LIMITS.items():
        for kind in ("excused", "unexcused"):
            entries = events[category, kind]
            count = len(entries)
            limit = rule[kind]
            if count == 0 or count < limit - 1:
                continue
            level = "over" if count > limit else "at" if count == limit else "near"
            warnings.append(
                {
                    "category": category,
                    "label": rule["label"],
                    "kind": kind,
                    "count": count,
                    "limit": limit,
                    "level": level,
                    "events": entries,
                }
            )
    return sorted(warnings, key=lambda notice: SEVERITY[notice["level"]])
