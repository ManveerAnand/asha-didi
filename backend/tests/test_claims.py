"""Conditional incentive claims: stages, day-45 payment and the due list from the delivery date."""
import json
from datetime import date, datetime, time, timedelta
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

from app import claims, routes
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


def lines(household_id, code=None):
    with connect() as db:
        rows = db.execute("SELECT * FROM claim_lines WHERE household_id = ? ORDER BY id", (household_id,)).fetchall()
    return [dict(row) for row in rows if code in (None, row["code"])]


def test_rate_table_is_versioned_and_sourced():
    assert claims.RATE_VERSION == "NHM 2025-26 dar"
    assert claims.ROUTINE_MONTHLY == 2000
    for item in claims.TABLE["items"]:
        assert item["label"] and item["label_hi"] and item["conditions"]
        assert urlparse(item["source"]).scheme == "https"
        date.fromisoformat(item["effective_from"])
    assert claims.rate("HBNC") == 250 and claims.rate("JSY_ANC") == 300 and claims.rate("HRP_OUTCOME") == 500
    assert claims.rate("STATE_TOPUP", "Bihar") == 1000 and claims.rate("STATE_TOPUP", "up") == 1500
    assert claims.rate("HBNC", "bihar") == 250  # falls back to the national rate


def test_hbnc_waits_for_every_visit_and_pays_on_day_45(client):
    dob = TODAY - timedelta(days=50)
    household = add(client, "newborn", child_dob=dob.isoformat())
    first = save(household, "HBNC", dob + timedelta(days=2))
    [line] = first["claim_lines"]
    assert (line["code"], line["amount"], line["status"]) == ("HBNC", 250, "condition_pending")
    assert line["condition"] == "ke bachche ka day-7 visit baaki hai"
    assert line["due_date"] == (dob + timedelta(days=6)).isoformat()
    assert first["text"].endswith("Asha Test ke bachche ka day-7 visit baaki hai.")

    for day in (7, 14, 21, 28):
        save(household, "HBNC", dob + timedelta(days=day - 1))
    assert lines(household, "HBNC")[0]["condition"] == "ke bachche ka day-42 visit baaki hai"
    last = save(household, "HBNC", dob + timedelta(days=41))["claim_lines"][0]
    assert last["status"] == "ready" and last["payable_on"] == (dob + timedelta(days=44)).isoformat()

    # Day 45 has passed today: reading the hisaab moves it to the ANM, in the month it became payable.
    client.get("/api/hisaab")
    [line] = lines(household, "HBNC")
    assert line["status"] == "awaiting_anm" and line["created_at"].startswith(line["payable_on"])
    assert client.post(f"/api/anm/claims/{line['id']}/approve").json()["status"] == "approved"


def test_missed_hbnc_day_is_named(client):
    dob = TODAY - timedelta(days=20)
    household = add(client, "newborn", child_dob=dob.isoformat())
    save(household, "HBNC", dob + timedelta(days=2))
    save(household, "HBNC", TODAY)  # day 21: fills the day-21 slot, not the missed 7 and 14
    summary = client.get("/api/hisaab").json()
    pending = next(line for line in summary["pending_followup"] if line["household_id"] == household)
    assert pending["reason_text"] == "Asha Test ke bachche ka day-7 visit chhoot gaya, ₹250 atka hai."
    assert pending["reason_speech"] == "Asha Test के बच्चे की सातवें दिन की विज़िट छूट गई, दो सौ पचास रुपये अटके हैं।"


def test_delivery_switches_household_and_starts_schedule(client):
    household = add(client, "pregnant", pregnancy_month=8)
    result = save(household, "ANC", TODAY, other=["delivered", "home_delivery"])
    codes = {line["code"]: line["status"] for line in result["claim_lines"]}
    # Home birth: JSY ANC still pays, the institutional-delivery ₹300 does not.
    assert codes == {"JSY_ANC": "awaiting_anm", "HBNC": "condition_pending"}
    detail = client.get(f"/api/households/{household}").json()
    assert detail["household"]["category"] == "newborn"
    assert detail["household"]["child_dob"] == TODAY.isoformat()
    assert detail["household"]["delivery_type"] == "home"
    assert detail["household"]["pregnancy_month"] is None
    item = next(item for item in client.get("/api/today").json()["items"] if item["household_id"] == household)
    assert (item["kind"], item["urgency"]) == ("HBNC", "today")
    assert item["reason_text"] == "Aaj bachche ka pehla (1) din — HBNC visit."
    assert lines(household, "HBNC")[0]["condition"] == "ke bachche ka day-1 visit baaki hai"


def test_institutional_delivery_pays_jsy_and_schedules_day_3(client):
    household = add(client, "pregnant", pregnancy_month=9)
    save(household, "ANC", TODAY - timedelta(days=30))
    result = save(household, "OTHER", TODAY, other=["delivered"])
    assert [line["code"] for line in result["claim_lines"]] == ["JSY_DELIVERY", "HBNC"]
    detail = client.get(f"/api/households/{household}").json()
    assert detail["household"]["delivery_type"] == "institutional"
    assert detail["next_due"]["due_by"] == (TODAY + timedelta(days=2)).isoformat()
    assert "teesra (3) din" in detail["next_due"]["why_text"]


def test_csection_schedule_starts_on_day_7(client):
    household = add(client, "pregnant", pregnancy_month=9)
    save(household, "ANC", TODAY, other=["delivered", "csection"])
    assert lines(household, "HBNC")[0]["condition"] == "ke bachche ka day-7 visit baaki hai"


def test_hrp_doctor_visits_cap_at_three_and_outcome_pays_on_day_45(client):
    household = add(client, "pregnant", pregnancy_month=6)
    paid = []
    for offset in range(4):
        result = save(household, "ANC", TODAY - timedelta(days=60 - offset), symptoms=["high_bp"], referral_made=True)
        paid += [line for line in result["claim_lines"] if line["code"] == "HRP_VISIT"]
    assert [line["amount"] for line in paid] == [100, 100, 100]
    save(household, "ANC", TODAY - timedelta(days=50), other=["delivered"])
    [outcome] = lines(household, "HRP_OUTCOME")
    assert (outcome["status"], outcome["amount"]) == ("condition_pending", 500)
    client.get("/api/anm/claims")
    assert lines(household, "HRP_OUTCOME")[0]["status"] == "awaiting_anm"


def test_hrp_visit_needs_a_danger_sign_and_a_referral(client):
    household = add(client, "pregnant", pregnancy_month=6)
    plain = save(household, "ANC", TODAY - timedelta(days=2), referral_made=True)
    assert not lines(household, "HRP_VISIT")
    flagged = save(household, "ANC", TODAY - timedelta(days=1), symptoms=["bleeding"])
    assert not lines(household, "HRP_VISIT")
    client.post(f"/api/visits/{flagged['visit']['id']}/referral")
    assert [line["visit_id"] for line in lines(household, "HRP_VISIT")] == [flagged["visit"]["id"]]
    assert plain["visit"]["id"] != flagged["visit"]["id"]


def test_full_immunisation_waits_for_the_nine_month_dose(client):
    dob = TODAY - timedelta(days=300)
    household = add(client, "child", child_dob=dob.isoformat())
    early = save(household, "IMMUNISATION", dob + timedelta(days=100), services_given=["vaccine_given"])
    [line] = early["claim_lines"]
    assert (line["code"], line["status"]) == ("FULL_IMMUNISATION", "condition_pending")
    assert line["due_date"] == (dob + timedelta(days=270)).isoformat()
    done = save(household, "IMMUNISATION", dob + timedelta(days=275), services_given=["vaccine_given"])
    assert [(line["id"], line["status"]) for line in done["claim_lines"]] == [(line["id"], "awaiting_anm")]
    again = save(household, "IMMUNISATION", dob + timedelta(days=290), services_given=["vaccine_given"])
    assert again["claim_lines"] == []


def test_hbyc_due_and_paid_once_per_window(client):
    household = add(client, "child", child_dob=(TODAY - timedelta(days=100)).isoformat())
    item = next(item for item in client.get("/api/today").json()["items"] if item["household_id"] == household)
    assert (item["urgency"], item["rupees_at_stake"]) == ("this_week", 50)
    assert item["reason_text"] == "3 mahine wali HBYC visit baaki hai."
    first = save(household, "OTHER", TODAY - timedelta(days=1))
    assert [(line["code"], line["amount"], line["status"]) for line in first["claim_lines"]] == [("HBYC", 50, "awaiting_anm")]
    assert save(household, "HBNC", TODAY)["claim_lines"] == []
    assert not any(item["household_id"] == household for item in client.get("/api/today").json()["items"])


def test_fp_antara_uses_its_own_rate(client):
    household = add(client, "eligible_couple")
    with connect(write=True) as db:
        pending = routes.confirm_visit(db, {
            "beneficiary_id": household, "visit_type": "FP_REFERRAL", "symptoms": [],
            "services_given": ["fp_counselling"]}, datetime.now(), "Antara injection ke liye referral diya")
    [line] = pending["claim_lines"]
    assert (line["code"], line["amount"], line["status"]) == ("FP_ANTARA", 100, "condition_pending")
    assert line["condition"] == "ka Antara injection follow-up baaki hai"
    done = save(household, "FP_REFERRAL", TODAY, services_given=["fp_service_done"])
    assert [(row["id"], row["status"]) for row in done["claim_lines"]] == [(line["id"], "awaiting_anm")]


def test_rules_endpoint_reports_rate_version(client):
    rules = client.get("/api/rules").json()
    assert rules["rate_version"] == "NHM 2025-26 dar"
    assert rules["rates"]["HBNC"] == 250 and rules["routine_monthly"] == 2000
    assert json.dumps(rules["incentives"])


@pytest.mark.parametrize(("days_ago", "delivery", "reason"), [
    (6, ["delivered"], "Aaj bachche ka saatva (7) din — HBNC visit."),
    (2, ["delivered"], "Aaj bachche ka teesra (3) din — HBNC visit."),
    (0, ["delivered", "home_delivery"], "Aaj bachche ka pehla (1) din — HBNC visit."),
    (6, ["delivered", "csection"], "Aaj bachche ka saatva (7) din — HBNC visit."),
])
def test_due_list_follows_the_recorded_delivery_date(client, days_ago, delivery, reason):
    household = add(client, "pregnant", pregnancy_month=9)
    save(household, "ANC", TODAY - timedelta(days=days_ago), other=delivery)
    items = client.get("/api/today").json()["items"]
    item = next(item for item in items if item["household_id"] == household)
    assert (item["kind"], item["urgency"], item["reason_text"]) == ("HBNC", "today", reason)
    assert item["rupees_at_stake"] == 250


def test_no_hbnc_visit_due_between_scheduled_days(client):
    household = add(client, "newborn", child_dob=(TODAY - timedelta(days=4)).isoformat())  # day 5
    save(household, "HBNC", TODAY - timedelta(days=2))  # day 3 done
    assert not any(item["household_id"] == household for item in client.get("/api/today").json()["items"])
    upcoming = client.get(f"/api/households/{household}").json()["next_due"]
    assert upcoming["due_by"] == (TODAY + timedelta(days=2)).isoformat() and "saatva (7) din" in upcoming["why_text"]


def test_today_keeps_danger_first_after_a_delivery(client):
    household = add(client, "pregnant", pregnancy_month=9)
    save(household, "ANC", TODAY - timedelta(days=2), other=["delivered"])
    items = client.get("/api/today").json()["items"]
    order = ["danger", "today", "overdue", "this_week"]
    assert [item["urgency"] for item in items] == sorted((item["urgency"] for item in items), key=order.index)
    assert items[0]["urgency"] == "danger"


def test_spoken_delivery_switches_the_household(client):
    draft = client.post("/api/visits/draft", json={"transcript": "Lalita Devi ki ghar par delivery ho gayi"}).json()
    assert {"delivered", "home_delivery"} <= set(draft["fields"]["other"])
    client.post(f"/api/visits/draft/{draft['draft_id']}/confirm")
    household = client.get("/api/households/6").json()["household"]
    assert (household["category"], household["child_dob"], household["delivery_type"]) == ("newborn", TODAY.isoformat(), "home")
    assert "0 din ka bachcha" in household["summary_text"]
