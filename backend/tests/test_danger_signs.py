"""Official post-partum and newborn danger signs from the HBNC home-visit form (asha-research.md 3.1-3.2)."""
import pytest
from fastapi.testclient import TestClient

from app.danger import evaluate
from app.main import app
from app.nlu.readings import reading_symptoms, readings_in

MOTHER = {"id": 3, "name": "Rekha Kumari", "name_hi": "रेखा कुमारी"}


def rule_ids(kind, symptoms, age=5):
    return [alert["rule_id"] for alert in evaluate({"visit_type": kind, "symptoms": symptoms, "child_age_days": age}, MOTHER)]


@pytest.mark.parametrize(("transcript", "readings"), [
    ("bachcha din mein 4 baar doodh piya", {"feeds_per_day": 4}),
    ("chaar baar doodh pilaya", {"feeds_per_day": 4}),
    ("बच्चे ने दिन में 5 बार दूध पिया", {"feeds_per_day": 5}),
    ("doodh 8 baar piya", {"feeds_per_day": 8}),
    ("6 pad badle", {"pads_per_day": 6}),
    ("दिन में 7 पैड बदले", {"pads_per_day": 7}),
    ("peshab 3 baar kiya", {"urine_per_day": 3}),
    ("2 baar susu", {"urine_per_day": 2}),
    ("saans 64 prati minute", {"rr": 64}),
    ("सांस 62", {"rr": 62}),
    ("maa ko 103 bukhar hai", {"mother_temp_f": 103.0}),
    ("bachche ko 100 bukhar, maa theek hai", {"temp_f": 100.0}),
    ("sir dard 2 din se", {}),
])
def test_counts_are_extracted(transcript, readings):
    assert readings_in(transcript) == readings


@pytest.mark.parametrize(("readings", "kind", "codes"), [
    ({"pads_per_day": 6}, "HBNC", ["excess_pads"]),
    ({"pads_per_day": 5}, "HBNC", []),
    ({"feeds_per_day": 6}, "HBNC", ["low_feeding"]),
    ({"feeds_per_day": 7}, "HBNC", []),
    ({"urine_per_day": 5}, "HBNC", ["low_urine"]),
    ({"urine_per_day": 6}, "HBNC", []),
    ({"temp_f": 99.2}, "HBNC", ["fever"]),
    ({"temp_f": 99}, "HBNC", []),
    ({"temp_f": 95.8}, "HBNC", ["cold_body"]),
    ({"weight_kg": 1.7}, "HBNC", ["very_low_weight"]),
    ({"weight_kg": 1.8}, "HBNC", []),
    ({"rr": 60}, "HBNC", ["fast_breathing"]),
    ({"rr": 59}, "HBNC", []),
    ({"mother_temp_f": 102.5}, "HBNC", ["high_fever"]),
    ({"mother_temp_f": 101}, "HBNC", ["maternal_fever"]),
    ({"mother_temp_f": 100}, "HBNC", []),
    ({"temp_f": 102}, "ANC", []),
    ({"temp_f": 102.2}, "ANC", ["high_fever"]),
])
def test_thresholds(readings, kind, codes):
    assert reading_symptoms(readings, kind) == codes


@pytest.mark.parametrize(("symptoms", "age", "expected"), [
    (["excess_pads"], 5, ["PNC-01"]),
    (["high_fever"], 5, ["PNC-02"]),
    (["foul_discharge"], 5, []),
    (["foul_discharge", "maternal_fever"], 5, ["PNC-03"]),
    (["fits"], 5, ["PNC-04"]),
    (["low_feeding"], 5, ["HBNC-08"]),
    (["low_urine"], 5, ["HBNC-09"]),
    (["jaundice"], 1, ["HBNC-05"]),
    (["jaundice"], 8, []),
    (["jaundice"], 14, ["HBNC-10"]),
    (["very_low_weight"], 5, ["HBNC-11"]),
    (["chest_indrawing"], 5, ["HBNC-12"]),
])
def test_postpartum_and_newborn_rules(symptoms, age, expected):
    assert rule_ids("HBNC", symptoms, age) == expected


def test_postpartum_rules_stay_off_pregnancy_and_vaccine_visits():
    assert rule_ids("ANC", ["excess_pads", "foul_discharge", "maternal_fever"]) == []
    assert rule_ids("IMMUNISATION", ["excess_pads"]) == []
    alert = evaluate({"visit_type": "HBNC", "symptoms": ["low_urine"], "child_age_days": 3}, MOTHER)[0]
    assert alert["text"] == "Bachcha din mein 6 se kam baar peshab kar raha hai. Rekha Kumari ko har 2 ghante doodh pilane ki salah dijiye."


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize(("transcript", "symptoms", "rules"), [
    ("Rekha Kumari ke bachche ki HBNC visit, din mein 4 baar doodh piya, pasli chal rahi hai",
     ["chest_indrawing", "low_feeding"], ["HBNC-08", "HBNC-12"]),
    ("Rekha Kumari ki HBNC visit, maa ko tez bukhar hai aur 6 pad badle", ["high_fever", "excess_pads"], ["PNC-01", "PNC-02"]),
    ("Rekha Kumari ke bachche ki HBNC visit, bachche ko tez bukhar", ["fever"], ["HBNC-01"]),
])
def test_spoken_counts_reach_the_rules(client, transcript, symptoms, rules):
    draft = client.post("/api/visits/draft", json={"transcript": transcript}).json()
    assert draft["fields"]["visit_type"] == "HBNC"
    assert sorted(draft["fields"]["symptoms"]) == sorted(symptoms)
    result = client.post(f"/api/visits/draft/{draft['draft_id']}/confirm").json()
    assert sorted(alert["rule_id"] for alert in result["alerts"]) == rules
