"""Household schedule strip: NHM visit set per delivery type / ANC stage, statuses, sourced checklists, API shape."""
import json
from datetime import date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

from app import claims, routes, schedule
from app.db import connect
from app.main import app

TODAY = date.today()


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(app) as test_client:
        yield test_client


def add(client, category, **fields):
    body = {"name": "Asha Test", "husband_name": "Mohan", "category": category, **fields}
    response = client.post("/api/households", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def save(household_id, visit_type, day, **fields):
    fields = {"beneficiary_id": household_id, "visit_type": visit_type, "symptoms": [], "services_given": [], **fields}
    with connect(write=True) as db:
        return routes.confirm_visit(db, fields, datetime.combine(day, time(10)), force=True)


def strip(client, household_id):
    return client.get(f"/api/households/{household_id}").json()["schedule"]


def statuses(entries):
    return {entry["label"]: entry["status"] for entry in entries}


def newborn(client, age_days, delivery="institutional"):
    household_id = add(client, "newborn", child_dob=(TODAY - timedelta(days=age_days)).isoformat())
    with connect(write=True) as db:
        db.execute("UPDATE households SET delivery_type = ? WHERE id = ?", (delivery, household_id))
    return household_id


def test_one_entry_per_scheduled_day_by_delivery_type(client):
    for delivery in ("institutional", "home", "csection"):
        days = claims.hbnc_days(delivery)
        entries = strip(client, newborn(client, 10, delivery))
        assert [entry["label"] for entry in entries] == [f"Day {day}" for day in days]
        assert [entry["due_date"] for entry in entries] == [(TODAY - timedelta(days=10) + timedelta(days=day - 1)).isoformat() for day in days]


def test_newborn_statuses_done_missed_due_today_upcoming(client):
    household_id = newborn(client, 6)  # life day 7: day 3 visited, day 7 is today
    visit_id = save(household_id, "HBNC", TODAY - timedelta(days=3), child_age_days=3)["visit"]["id"]
    entries = strip(client, household_id)
    assert statuses(entries) == {"Day 3": "done", "Day 7": "due_today", "Day 14": "upcoming", "Day 21": "upcoming",
                                 "Day 28": "upcoming", "Day 42": "upcoming"}
    assert entries[0]["visit_id"] == visit_id and entries[0]["summary_text"]
    assert not any(entry["late"] for entry in entries)
    entries = strip(client, newborn(client, 15))  # life day 16: days 3 and 7 never visited, day 14 open but late
    assert statuses(entries)["Day 3"] == "missed" and statuses(entries)["Day 7"] == "missed"
    assert entries[2]["status"] == "due_today" and entries[2]["late"] is True  # day 14 stays open until day 21
    assert strip(client, newborn(client, 13))[2]["late"] is False  # life day 14: on time
    assert statuses(strip(client, newborn(client, 60)))["Day 42"] == "missed"


def test_late_visit_fills_its_slot_exactly_as_the_claim_does(client):
    household_id = newborn(client, 30)  # life day 31
    for age in (3, 9, 16, 22):  # day 3, a late day-7 visit (day 10), day 14, day 21 (+1)
        save(household_id, "HBNC", TODAY - timedelta(days=30 - age), child_age_days=age)
    done = {entry["label"] for entry in strip(client, household_id) if entry["status"] == "done"}
    with connect() as db:
        dob = TODAY - timedelta(days=30)
        slots = {claims.hbnc_slot(claims.hbnc_days("institutional"), dob, date.fromisoformat(row["visit_date"]))
                 for row in db.execute("SELECT visit_date FROM visits WHERE household_id = ?", (household_id,))}
        condition = claims.hbnc_state(db, household_id, dob, "institutional", TODAY)["condition"][0]
    assert done == {f"Day {day}" for day in slots} == {"Day 3", "Day 7", "Day 14", "Day 21"}
    assert "day-28" in condition  # the claim names the same first open day the strip shows as due


def test_every_hbnc_checklist_is_sourced_and_first_and_last_visit_differ(client):
    entries = strip(client, newborn(client, 5, "home"))
    assert [entry["label"] for entry in entries][0] == "Day 1"
    for entry in entries:
        assert entry["checklist"] and entry["source"].startswith("MoHFW, Home Based Newborn Care")
        assert all(item["text"] and item["speech"] for item in entry["checklist"])
    assert "Annexure 1b" in entries[0]["source"] and "Annexure 1b" not in entries[1]["source"]
    assert "p.12" in entries[-1]["source"] and "p.12" not in entries[1]["source"].replace("pp.12", "")
    assert len(entries[0]["checklist"]) > len(entries[1]["checklist"]) < len(entries[-1]["checklist"])


def test_json_items_all_have_a_page_reference():
    data = schedule.DATA
    groups = [data["hbnc"]["first_visit"], data["hbnc"]["every_visit"], data["hbnc"]["last_visit"], data["anc"]["every_contact"],
              *(contact["items"] for contact in data["anc"]["contacts"])]
    for item in (item for group in groups for item in group):
        assert item["ref"] and item["text"] and item["speech"]
        assert "—" not in item["text"] + item["speech"]
    assert {str(day) for days in claims.ITEMS[("HBNC", "national")]["schedule_days"].values() for day in days} <= set(data["hbnc"]["day_hi"])


def test_anc_contacts_follow_her_stage(client):
    month7 = add(client, "pregnant", pregnancy_month=7)  # 30 weeks: contact 3 is open
    entries = strip(client, month7)
    assert [entry["label"] for entry in entries] == ["ANC 1", "ANC 2", "ANC 3", "ANC 4"]
    assert statuses(entries) == {"ANC 1": "missed", "ANC 2": "missed", "ANC 3": "due_today", "ANC 4": "upcoming"}
    assert all(entry["checklist"] and entry["source"].startswith("NHSRC") for entry in entries)
    assert entries[3]["due_date"] > entries[2]["due_date"]
    month2 = statuses(strip(client, add(client, "pregnant", pregnancy_month=2)))
    assert month2 == {"ANC 1": "due_today", "ANC 2": "upcoming", "ANC 3": "upcoming", "ANC 4": "upcoming"}


def test_anc_visit_marks_its_contact_done(client):
    household_id = add(client, "pregnant", pregnancy_month=7)
    visit_id = save(household_id, "ANC", TODAY - timedelta(days=60), pregnancy_month=5)["visit"]["id"]  # 5th month: contact 2
    save(household_id, "ANC", TODAY - timedelta(days=2), pregnancy_month=7)
    entries = strip(client, household_id)
    assert statuses(entries) == {"ANC 1": "missed", "ANC 2": "done", "ANC 3": "done", "ANC 4": "upcoming"}
    assert entries[1]["visit_id"] == visit_id and entries[1]["summary_text"]


def test_other_households_have_an_empty_schedule_and_api_shape(client):
    assert strip(client, add(client, "eligible_couple", age=24)) == []
    assert set(strip(client, newborn(client, 2))[0]) >= {
        "label", "label_hi", "due_date", "status", "visit_id", "checklist", "source", "kind"}
    assert json.dumps(strip(client, add(client, "pregnant", pregnancy_month=4)), ensure_ascii=False)
