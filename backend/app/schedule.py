"""The NHM visit schedule of one household, each visit with its status and its sourced checklist.

Newborn: one entry per HBNC day (days from incentives.json, by delivery type). A recorded visit counts for the
day claims.hbnc_slot gives it, and a day counts as missed by claims.hbnc_missed, so this strip and the HBNC claim
never disagree. Pregnant: the four ANC contacts (data/schedule.json) with the same "latest slot on or before" rule.
Checklist items are only those with a page reference in data/schedule.json.
"""
import json
from datetime import date, timedelta
from pathlib import Path

from app import claims
from app.age_estimate import pregnancy_projection

DATA = json.loads((Path(__file__).parent / "data" / "schedule.json").read_text(encoding="utf-8"))


def _checklist(doc, groups):
    items = [item for group in groups for item in group]
    refs = list(dict.fromkeys(item["ref"] for item in items))
    source = f"{doc}: " + "; ".join(refs) if refs else None
    return [{"text": item["text"], "speech": item["speech"]} for item in items], source


def newborn(db, household, today):
    dob = date.fromisoformat(household["child_dob"])
    days = claims.hbnc_days(household.get("delivery_type"))
    life_day = (today - dob).days + 1
    visits = {}
    for visit in db.execute(
        "SELECT id, visit_date FROM visits WHERE household_id = ? AND visit_type = 'HBNC' AND visit_date BETWEEN ? "
        "AND ? ORDER BY visit_date, id",
        (household["id"], dob.isoformat(), today.isoformat()),
    ):
        if slot := claims.hbnc_slot(days, dob, date.fromisoformat(visit["visit_date"])):
            visits.setdefault(slot, visit["id"])  # the first visit that filled the slot
    hbnc = DATA["hbnc"]
    entries = []
    for index, day in enumerate(days):
        groups = [hbnc["first_visit"]] * (index == 0) + [hbnc["every_visit"]] + [hbnc["last_visit"]] * (index == len(days) - 1)
        checklist, source = _checklist(hbnc["doc"], groups)
        missed = claims.hbnc_missed(days, day, life_day)
        status = "done" if day in visits else "missed" if missed else "due_today" if life_day >= day else "upcoming"
        entries.append({
            "kind": "HBNC", "label": f"Day {day}", "label_hi": hbnc["day_hi"][str(day)],
            "due_date": (dob + timedelta(days=day - 1)).isoformat(), "status": status,
            "late": status == "due_today" and life_day > day,
            "visit_id": visits.get(day), "checklist": checklist, "source": source,
        })
    return entries


def pregnant(db, household, today):
    projection = pregnancy_projection(household, today)
    if not projection:
        return []
    months, extra, _, _ = projection
    now_days = months * 30 + extra
    anc = DATA["anc"]
    contacts = anc["contacts"]
    starts = [contact["from_week"] * 7 for contact in contacts]

    def slot(days):
        return max((index for index, start in enumerate(starts) if start <= days), default=None)

    visits = {}
    for visit in db.execute(
        "SELECT id, visit_date, pregnancy_month FROM visits WHERE household_id = ? AND visit_type = 'ANC' "
        "AND visit_date <= ? ORDER BY visit_date, id",
        (household["id"], today.isoformat()),
    ):
        # Her own month at that visit when she said one, else counted back from today's projection.
        days = (visit["pregnancy_month"] * 30 if visit["pregnancy_month"] is not None
                else now_days - (today - date.fromisoformat(visit["visit_date"])).days)
        if (index := slot(days)) is not None:
            visits.setdefault(index, visit["id"])
    current = slot(now_days)
    entries = []
    for index, contact in enumerate(contacts):
        checklist, source = _checklist(anc["doc"], [anc["every_contact"], contact["items"]])
        status = "done" if index in visits else "missed" if index < current else "due_today" if index == current else "upcoming"
        entries.append({
            "kind": "ANC", "label": contact["label"], "label_hi": contact["label_hi"],
            "window": contact["window"], "window_hi": contact["window_hi"],
            # Estimated from her stated month, so it moves with the calendar like her age does.
            "due_date": (today + timedelta(days=starts[index] - now_days)).isoformat(), "status": status,
            "late": False, "visit_id": visits.get(index), "checklist": checklist, "source": source,
        })
    return entries


def for_household(db, household, today, summarize=None):
    """Schedule entries for a newborn or pregnant household, else []. summarize(visit_id) -> the visit with summary_text and summary_speech, for done entries."""
    if household["category"] == "newborn" and household["child_dob"]:
        entries = newborn(db, household, today)
    elif household["category"] == "pregnant":
        entries = pregnant(db, household, today)
    else:
        return []
    if summarize:
        for entry in entries:
            if entry["visit_id"]:
                visit = summarize(entry["visit_id"])
                entry["summary_text"], entry["summary_speech"] = visit["summary_text"], visit["summary_speech"]
    return entries
