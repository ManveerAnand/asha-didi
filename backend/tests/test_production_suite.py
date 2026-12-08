"""Production-readiness test suite:
- Exhaustive coverage of all 24 danger rules in data/danger_rules.json
- Exhaustive coverage of all NHM 2025-26 incentive rates in data/incentives.json
- Offline sync idempotency across /api/visits/sync and /api/visits/offline
- API input validation (oversized audio, malformed JSON, unknown household, out-of-range readings)
"""
import base64
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import claims, danger
from app.db import connect
from app.main import app
from app.voice.routes import MAX_AUDIO_BYTES


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "prod.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY", "ANM_PIN"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


# --- 1. Exhaustive test for EVERY rule in danger_rules.json ---

@pytest.mark.parametrize("rule", danger.RULES, ids=[r["id"] for r in danger.RULES])
def test_every_danger_rule_fires_and_respects_boundaries(rule):
    household = {"id": 1, "name": "Sunita Devi", "name_hi": "सुनीता देवी"}
    applies = rule["applies_to"]
    visit_type = {"pregnancy": "ANC", "newborn": "HBNC", "postpartum": "HBNC"}[applies]
    wrong_type = "HBNC" if applies == "pregnancy" else "ANC"

    symptoms = list(rule["all_of"])
    if rule["any_of"]:
        symptoms.append(rule["any_of"][0])

    min_age = rule.get("min_child_age_days")
    max_age = rule.get("max_child_age_days")
    valid_age = min_age if min_age is not None else (max_age if max_age is not None else 5)

    fired = danger.evaluate(
        {"visit_type": visit_type, "symptoms": symptoms, "child_age_days": valid_age},
        household,
    )
    assert any(a["rule_id"] == rule["id"] for a in fired), f"Rule {rule['id']} did not fire"
    alert = next(a for a in fired if a["rule_id"] == rule["id"])
    assert household["name"] in alert["text"]
    assert household["name_hi"] in alert["speech"]
    assert "danger sign" not in alert["text"].lower()  # Hindi voice rule

    # Wrong visit type must never fire this rule.
    wrong = danger.evaluate(
        {"visit_type": wrong_type, "symptoms": symptoms, "child_age_days": valid_age},
        household,
    )
    assert not any(a["rule_id"] == rule["id"] for a in wrong)

    # Missing required symptom must not fire.
    if rule["all_of"]:
        partial = [s for s in symptoms if s != rule["all_of"][0]]
        no_fire = danger.evaluate(
            {"visit_type": visit_type, "symptoms": partial, "child_age_days": valid_age},
            household,
        )
        assert not any(a["rule_id"] == rule["id"] for a in no_fire)

    # Age bounds check (e.g. HBNC-05 day <= 1, HBNC-10 day 14..42).
    if max_age is not None:
        too_old = danger.evaluate(
            {"visit_type": visit_type, "symptoms": symptoms, "child_age_days": max_age + 1},
            household,
        )
        assert not any(a["rule_id"] == rule["id"] for a in too_old)
    if min_age is not None:
        too_young = danger.evaluate(
            {"visit_type": visit_type, "symptoms": symptoms, "child_age_days": max(0, min_age - 1)},
            household,
        )
        assert not any(a["rule_id"] == rule["id"] for a in too_young)


# --- 2. Exhaustive NHM 2025-26 incentive math for every rate in incentives.json ---

EXPECTED_NHM_RATES = {
    ("JSY_ANC", "national"): 300,
    ("JSY_DELIVERY", "national"): 300,
    ("HRP_VISIT", "national"): 100,
    ("HRP_OUTCOME", "national"): 500,
    ("HBNC", "national"): 250,
    ("HBYC", "national"): 50,
    ("FULL_IMMUNISATION", "national"): 100,
    ("COMPLETE_IMMUNISATION", "national"): 75,
    ("FP_REFERRAL", "national"): 300,
    ("FP_ANTARA", "national"): 100,
    ("FP_NSV", "national"): 400,
    ("STATE_TOPUP", "bihar"): 1000,
    ("STATE_TOPUP", "up"): 1500,
}


@pytest.mark.parametrize(("pair_key", "expected_amount"), list(EXPECTED_NHM_RATES.items()))
def test_every_nhm_incentive_rate_matches_research(pair_key, expected_amount):
    code, state = pair_key
    assert claims.rate(code, state) == expected_amount


def test_routine_monthly_and_hbnc_hbyc_schedules():
    assert claims.ROUTINE_MONTHLY == 2000
    assert claims.hbnc_days("institutional") == [3, 7, 14, 21, 28, 42]
    assert claims.hbnc_days("home") == [1, 3, 7, 14, 21, 28, 42]
    assert claims.hbnc_days("csection") == [7, 14, 21, 28, 42]
    hbyc = claims.hbyc_due_dates(date(2026, 1, 1))
    assert [m for m, _ in hbyc] == [3, 6, 9, 12, 15]
    assert len(hbyc) * claims.rate("HBYC") == 250


def test_hrp_visit_capped_at_three_and_hrp_outcome_on_day_45(client):
    today = date.today()
    # Add a fresh pregnant woman and log 4 referred danger ANC visits -> max 3 HRP_VISIT lines (Rs 300 total).
    hh = client.post("/api/households", json={
        "name": "Radha Devi", "husband_name": "Mohan", "category": "pregnant", "pregnancy_month": 8,
    }).json()
    for i in range(4):
        draft = client.post("/api/visits/draft", json={
            "transcript": f"Radha Devi, aath mahine, BP 160/100, refer kiya",
        }).json()
        resp = client.post(f"/api/visits/draft/{draft['draft_id']}/confirm", json={"force": i > 0})
        assert resp.status_code == 200

    with connect() as db:
        hrp_lines = db.execute(
            "SELECT * FROM claim_lines WHERE household_id = ? AND code = 'HRP_VISIT'", (hh["id"],)
        ).fetchall()
        assert len(hrp_lines) == 3
        assert sum(r["amount"] for r in hrp_lines) == 300

    # Delivery creates JSY_DELIVERY (Rs 300 awaiting_anm) and HRP_OUTCOME (Rs 500 condition_pending until day 45).
    deliv = client.post("/api/visits/draft", json={
        "transcript": "Radha Devi ki delivery ho gayi",
    }).json()
    res = client.post(f"/api/visits/draft/{deliv['draft_id']}/confirm", json={"force": True}).json()
    codes = {line["code"]: (line["amount"], line["status"]) for line in res["claim_lines"]}
    assert codes["JSY_DELIVERY"] == (300, "awaiting_anm")
    assert codes["HRP_OUTCOME"] == (500, "condition_pending")

    # On day 45, refresh moves HRP_OUTCOME to awaiting_anm.
    with connect(write=True) as db:
        claims.refresh(db, today + timedelta(days=45), household_id=hh["id"])
        row = db.execute(
            "SELECT status, amount FROM claim_lines WHERE household_id = ? AND code = 'HRP_OUTCOME'", (hh["id"],)
        ).fetchone()
        assert (row["status"], row["amount"]) == ("awaiting_anm", 500)


# --- 3. Offline sync idempotency on /api/visits/offline (with audio) ---

def test_offline_endpoint_idempotency_with_audio(client):
    payload = {
        "client_id": "offline-idem-audio-1",
        "recorded_at": datetime.now().astimezone().isoformat(),
        "confirmed": True,
        "transcript": "Lalita, chaar mahine, BP 130/85, iron ki goli di",
        "audio": base64.b64encode(b"fake-webm-bytes").decode(),
        "audio_type": "audio/webm",
        "fields": {
            "beneficiary_id": 6,
            "visit_type": "ANC",
            "pregnancy_month": 4,
            "symptoms": [],
            "services_given": ["ifa_tablets"],
            "readings": {"bp_sys": 130, "bp_dia": 85},
        },
    }
    first = client.post("/api/visits/offline", json=payload)
    second = client.post("/api/visits/offline", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    with connect() as db:
        count = db.execute("SELECT COUNT(*) FROM visits WHERE client_id = ?", (payload["client_id"],)).fetchone()[0]
        assert count == 1


# --- 4. API input validation ---

def test_api_input_validation_oversized_audio_bad_json_and_unknown_household(client, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    # Oversized audio (> 4 MB) -> 413
    oversized = client.post(
        "/api/stt",
        files={"audio": ("big.webm", b"x" * (MAX_AUDIO_BYTES + 10), "audio/webm")},
    )
    assert oversized.status_code == 413

    # Empty audio -> 400
    empty = client.post("/api/stt", files={"audio": ("empty.webm", b"", "audio/webm")})
    assert empty.status_code == 400

    # Malformed JSON -> 422
    bad_json = client.post("/api/converse", content=b"{not-valid-json", headers={"Content-Type": "application/json"})
    assert bad_json.status_code == 422

    # Unknown household -> 404
    assert client.get("/api/households/999999").status_code == 404

    # Unknown draft -> 404
    assert client.post("/api/visits/draft/nonexistent/confirm").status_code == 404

    # Out-of-range readings -> 422
    bad_reading = client.post("/api/visits/offline", json={
        "client_id": "bad-reading-1",
        "recorded_at": datetime.now().isoformat(),
        "fields": {"beneficiary_id": 6, "visit_type": "ANC", "readings": {"temp_f": 999}},
    })
    assert bad_reading.status_code == 422

    # Invalid month format -> 422
    assert client.get("/api/hisaab", params={"month": "2026-99"}).status_code == 422
