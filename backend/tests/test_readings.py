import pytest

from tests.test_api import client  # noqa: F401 (fixture)

from app.nlu.intent import classify, is_filler
from app.nlu.readings import merge_readings, reading_symptoms, readings_in


@pytest.mark.parametrize("text, expected", [
    ("Anjali ke bachche ko 103 bukhar hai", {"temp_f": 103.0}),
    ("9 mahine ka bachcha, 103 ka fever", {"temp_f": 103.0}),
    ("तापमान 38.5 था", {"temp_f": 101.3}),
    ("बुखार १०२ है", {"temp_f": 102.0}),
    ("BP 140/90 tha", {"bp_sys": 140, "bp_dia": 90}),
    ("बीपी 150 बाय 100", {"bp_sys": 150, "bp_dia": 100}),
    ("बीपी एक सौ तीस बटा पचासी", {"bp_sys": 130, "bp_dia": 85}),
    ("BP ek sau tees bata pachasi", {"bp_sys": 130, "bp_dia": 85}),
    ("बी पी एक सौ चालीस बटे नब्बे", {"bp_sys": 140, "bp_dia": 90}),
    ("बच्चे का वजन 3 किलो", {"weight_kg": 3.0}),
    ("Hb 9 tha", {"hb": 9.0}),
    ("Lalita 4 mahine BP check kiya", {}),
    ("Rekha ke bachche ko bukhar hai, 7 din ka", {}),
])
def test_readings_in(text, expected):
    assert readings_in(text) == expected


def test_reading_implies_danger_and_correction_drops_stale_code():
    assert reading_symptoms({"temp_f": 103}, "ANC") == ["high_fever"]
    assert reading_symptoms({"temp_f": 100}, "HBNC") == ["fever"]
    assert reading_symptoms({"bp_sys": 150, "bp_dia": 100}, "ANC") == ["high_bp"]
    fields = {"visit_type": "ANC", "symptoms": ["high_fever", "swelling"], "readings": {"temp_f": 103.0}}
    revised = merge_readings(fields, "nahi, bukhar 99 tha")
    assert revised["readings"] == {"temp_f": 99.0} and revised["symptoms"] == ["swelling"]


def test_spoken_temperature_reaches_the_draft(client):
    draft = client.post("/api/visits/draft", json={"transcript": "Rekha ke bachche ko 103 bukhar hai"}).json()
    assert draft["fields"]["readings"] == {"temp_f": 103.0}
    assert "fever" in draft["fields"]["symptoms"]
    assert "bukhar 103 tha" in draft["readback"]["text"]


@pytest.mark.parametrize("text, filler", [("अरे", True), ("हैं", True), ("arre didi", True),
                                          ("hai ji", False), ("ji", False), ("haan hai", False)])
def test_stray_exclamations_are_fillers(text, filler):
    assert is_filler(text) is filler
    assert (classify(text) == "unknown") or not filler


@pytest.mark.parametrize("text, found, denied", [
    ("Lalita ko chakkar aa rahe hain aur ulti ho rahi hai", ["dizziness", "vomiting"], []),
    ("दस्त हो रहे हैं, ओआरएस दिया", ["diarrhoea", "ors_given"], []),
    ("ulti nahi hai", [], ["vomiting"]),
    ("Mamta ki delivery ho gayi", ["delivered"], []),
    ("Doors band hain", [], []),
])
def test_other_observations(text, found, denied):
    from app.nlu.readings import other_in
    assert other_in(text) == (found, denied)


def test_other_observations_reach_the_saved_visit(client):
    draft = client.post("/api/visits/draft", json={"transcript": "Rekha ke bachche ko dast hai, ORS diya"}).json()
    assert draft["fields"]["other"] == ["diarrhoea", "ors_given"]
    assert "Dast ho rahe hain, aur aapne ORS diya hai" in draft["readback"]["text"]


@pytest.mark.parametrize("text, details", [
    ("nayi entry banani hai", ""),
    ("नई एंट्री बनानी है", ""),
    ("ek nayi mahila register karni hai, Geeta Devi, 5 mahine pregnant", "Geeta Devi, 5 mahine pregnant"),
    ("Naya ghar jodo: Kavita Devi", "Kavita Devi"),
    ("ghar jodo Seema", "Seema"),
    ("Naina ke ghar gayi", None),
])
def test_new_entry_phrases(text, details):
    import re
    from app.brain.rules_brain import ADD
    match = re.match(ADD, text, re.I)
    assert (match[1] or match[2] or "" if match else None) == details


@pytest.mark.parametrize("text, days", [
    ("Anjali ka bachcha 6 mahine ka hai, teeka lagaya", 180),
    ("Rekha ke bachche ko 10 din ho gaye, doodh pi raha hai", 10),
])
def test_spoken_child_age_beats_the_register(client, text, days):
    draft = client.post("/api/visits/draft", json={"transcript": text}).json()
    assert draft["fields"]["child_age_days"] == days and draft["fields"]["pregnancy_month"] is None


@pytest.mark.parametrize("text, intent", [("ना रे", "no"), ("na re", "no"), ("haan re", "yes"), ("re", "unknown")])
def test_bhojpuri_re_particle(text, intent):
    assert classify(text, draft_open=True) == intent


@pytest.mark.parametrize("text, expected", [
    ("diastole 90 tha", {"bp_dia": 90}),
    ("neeche wala 85", {"bp_dia": 85}),
    ("BP lower 90", {"bp_dia": 90}),
    ("systolic 135 aur diastolic 90", {"bp_sys": 135, "bp_dia": 90}),
    ("BP 135/90.", {"bp_sys": 135, "bp_dia": 90}),
    # A garbled pair is kept as heard so app/bounds.py asks again, never read as a clean BP.
    ("BP 1. by 90 hai", {"bp_sys": 1, "bp_dia": 90}),
    ("BP 130.4", {"bp_sys": 130, "bp_dia": 4}),
    ("BP 130 by 4", {"bp_sys": 130, "bp_dia": 4}),
])
def test_bp_slots_and_garbled_pairs(text, expected):
    assert readings_in(text) == expected


@pytest.mark.parametrize("old, said, expected", [
    ({"bp_sys": 130}, "diastole 90 tha", {"bp_sys": 130, "bp_dia": 90}),
    ({"bp_sys": 130, "bp_dia": 90}, "systolic 150", {"bp_sys": 150, "bp_dia": 90}),
    ({"bp_sys": 130}, "BP 90", {"bp_sys": 130, "bp_dia": 90}),  # a lone number below the systolic is the diastolic
    ({"bp_sys": 130, "bp_dia": 90}, "BP 120", {"bp_sys": 120, "bp_dia": 90}),  # nearer the systolic
    ({"bp_sys": 130, "bp_dia": 90}, "nahi 150 tha", {"bp_sys": 150, "bp_dia": 90}),
    ({"bp_sys": 130, "weight_kg": 4.2}, "diastole 90", {"bp_sys": 130, "bp_dia": 90, "weight_kg": 4.2}),
])
def test_a_lone_bp_number_updates_one_slot(old, said, expected):
    fields = {"visit_type": "HBNC", "symptoms": [], "other": [], "readings": old}
    assert merge_readings(fields, said)["readings"] == expected
