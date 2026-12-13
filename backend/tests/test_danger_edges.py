"""Edge cases of the sourced danger rules (research/danger-signs.md): every rule, every threshold, wrong person,
combinations, negation, spoken Hinglish and Devanagari through the whole parse, and the phone's offline brain."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import bounds, danger
from app.main import app
from app.nlu.extract import extract
from app.nlu.readings import reading_symptoms, readings_in
from app.routes import draft_details, prepare_draft

ROOT = Path(__file__).resolve().parents[2]
KEYS = ("fields", "candidates", "missing", "low_confidence", "readback", "question")
VISIT_OF = {"pregnancy": "ANC", "newborn": "HBNC", "postpartum": "HBNC"}
HOUSEHOLD = {"id": 1, "name": "Rekha Kumari", "name_hi": "रेखा कुमारी"}


def fired(visit_type, symptoms, age=5):
    visit = {"visit_type": visit_type, "symptoms": symptoms, "child_age_days": age}
    return [alert["rule_id"] for alert in danger.evaluate(visit, HOUSEHOLD)]


@pytest.fixture(scope="module")
def village(tmp_path_factory):
    import os

    saved = {key: os.environ.pop(key, None) for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY", "DB_DIR")}
    os.environ["DB_PATH"] = str(tmp_path_factory.mktemp("edges") / "edges.db")
    with TestClient(app) as client:
        yield client.get("/api/households").json()
    for key, value in saved.items():
        if value is not None:
            os.environ[key] = value


def parse(transcript, village):
    result = extract(transcript, village)
    fields = result.pop("fields")
    return draft_details(prepare_draft(fields, village, **result), village)


# ---- the rule file itself -------------------------------------------------------------------------------------------

def test_there_are_44_rules_and_each_names_its_source():
    assert len(danger.RULES) == 44
    assert len({rule["id"] for rule in danger.RULES}) == 44
    for rule in danger.RULES:
        assert rule["source"].strip(), rule["id"]
        assert "{name}" in rule["text"] and "{name}" in rule["speech"], rule["id"]
        assert "—" not in rule["text"] + rule["speech"], rule["id"]


@pytest.mark.parametrize("rule", danger.RULES, ids=lambda rule: rule["id"])
def test_every_rule_fires_on_its_signs_and_only_them(rule):
    visit = VISIT_OF[rule["applies_to"]]
    age = 20 if rule.get("min_child_age_days") else 0 if rule["max_child_age_days"] is not None else 5
    signs = [*rule["all_of"], *rule["any_of"][:1]]
    assert rule["id"] in fired(visit, signs, age)
    for missing in rule["all_of"]:
        assert rule["id"] not in fired(visit, [s for s in signs if s != missing], age), f"{missing} is required"
    for visit_type in ("OTHER", "FP_REFERRAL", None):
        assert fired(visit_type, signs, age) == []
    # a rule for the mother during pregnancy is not for a baby's visit, and the reverse
    if rule["applies_to"] == "pregnancy":
        assert rule["id"] not in fired("HBNC", signs, age) + fired("IMMUNISATION", signs, age)
    else:
        assert rule["id"] not in fired("ANC", signs, age)
    if rule["applies_to"] == "postpartum":
        assert rule["id"] not in fired("IMMUNISATION", signs, age)


def test_jaundice_rules_follow_the_babys_age():
    assert fired("HBNC", ["jaundice"], 0) == ["HBNC-05"]
    assert fired("HBNC", ["jaundice"], 1) == ["HBNC-05"]
    assert fired("HBNC", ["jaundice"], 2) == []
    assert fired("HBNC", ["jaundice"], 13) == []
    assert fired("HBNC", ["jaundice"], 14) == ["HBNC-10"]
    assert fired("HBNC", ["jaundice"], 42) == ["HBNC-10"]
    assert fired("HBNC", ["jaundice"], 43) == []
    assert fired("HBNC", ["jaundice"], None) == []


# ---- thresholds: one step either side ------------------------------------------------------------------------------

@pytest.mark.parametrize(("readings", "visit", "codes"), [
    ({"bp_sys": 89}, "ANC", ["low_bp"]), ({"bp_sys": 90}, "ANC", []),
    ({"bp_sys": 70, "bp_dia": 40}, "ANC", ["low_bp"]),
    ({"bp_sys": 89, "bp_dia": 50}, "HBNC", ["low_bp"]), ({"bp_sys": 90, "bp_dia": 50}, "HBNC", []),
    ({"bp_sys": 139, "bp_dia": 89}, "ANC", []), ({"bp_sys": 140, "bp_dia": 89}, "ANC", ["high_bp"]),
    ({"bp_sys": 139, "bp_dia": 90}, "ANC", ["high_bp"]), ({"bp_sys": 140, "bp_dia": 90}, "HBNC", ["high_bp"]),
    ({"bp_sys": 120, "bp_dia": 80}, "ANC", []),
    ({"hb": 6.9}, "ANC", ["severe_anaemia"]), ({"hb": 7.0}, "ANC", []), ({"hb": 7}, "HBNC", []),
    ({"hb": 6.9}, "HBNC", ["severe_anaemia"]), ({"hb": 11.5}, "ANC", []),
    ({"rr": 59}, "HBNC", []), ({"rr": 60}, "HBNC", ["fast_breathing"]), ({"rr": 61}, "IMMUNISATION", ["fast_breathing"]),
    ({"temp_f": 99}, "HBNC", []), ({"temp_f": 99.1}, "HBNC", ["fever"]),
    ({"temp_f": 95.9}, "HBNC", []), ({"temp_f": 95.8}, "HBNC", ["cold_body"]),
    ({"temp_f": 102}, "ANC", []), ({"temp_f": 102.1}, "ANC", ["high_fever"]),
    ({"mother_temp_f": 100}, "HBNC", []), ({"mother_temp_f": 100.1}, "HBNC", ["maternal_fever"]),
    ({"mother_temp_f": 102}, "HBNC", ["maternal_fever"]), ({"mother_temp_f": 102.1}, "HBNC", ["high_fever"]),
    ({"weight_kg": 1.79}, "HBNC", ["very_low_weight"]), ({"weight_kg": 1.8}, "HBNC", []),
    ({"feeds_per_day": 6}, "HBNC", ["low_feeding"]), ({"feeds_per_day": 7}, "HBNC", []),
    ({"urine_per_day": 5}, "HBNC", ["low_urine"]), ({"urine_per_day": 6}, "HBNC", []),
    ({"pads_per_day": 5}, "HBNC", []), ({"pads_per_day": 6}, "HBNC", ["excess_pads"]),
])
def test_thresholds_one_step_either_side(readings, visit, codes):
    assert reading_symptoms(readings, visit) == codes


@pytest.mark.parametrize(("readings", "visit", "rule_ids"), [
    ({"bp_sys": 89}, "ANC", ["ANC-09"]), ({"bp_sys": 90}, "ANC", []),
    ({"bp_sys": 140}, "ANC", ["ANC-08"]), ({"bp_sys": 139, "bp_dia": 89}, "ANC", []),
    ({"bp_sys": 140}, "HBNC", ["PNC-05"]), ({"bp_sys": 89}, "HBNC", ["PNC-06"]),
    ({"hb": 6.9}, "ANC", ["ANC-10"]), ({"hb": 7.0}, "ANC", []), ({"hb": 6.9}, "HBNC", ["PNC-07"]),
    ({"rr": 60}, "HBNC", ["HBNC-03"]), ({"rr": 59}, "HBNC", []),
    ({"weight_kg": 1.79}, "HBNC", ["HBNC-11"]), ({"weight_kg": 1.8}, "HBNC", []),
])
def test_a_reading_reaches_the_same_rule_as_the_word(readings, visit, rule_ids):
    assert fired(visit, reading_symptoms(readings, visit)) == rule_ids


# ---- the wrong person -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("readings", "visit"), [
    ({"bp_sys": 200, "bp_dia": 120}, "IMMUNISATION"), ({"bp_sys": 60}, "IMMUNISATION"), ({"hb": 3}, "IMMUNISATION"),
    ({"bp_sys": 200}, "OTHER"), ({"hb": 3}, "FP_REFERRAL"), ({"bp_sys": 70}, None),
    ({"rr": 80}, "ANC"), ({"weight_kg": 1.0}, "ANC"), ({"feeds_per_day": 1}, "ANC"), ({"urine_per_day": 1}, "ANC"),
    ({"pads_per_day": 9}, "ANC"), ({"temp_f": 95.0}, "ANC"), ({"temp_f": 101}, "ANC"),
    ({"mother_temp_f": 99}, "ANC"),
])
def test_a_number_for_the_other_person_is_ignored(readings, visit):
    assert reading_symptoms(readings, visit) == []


def test_a_mothers_reading_never_reaches_a_newborn_only_visit():
    codes = reading_symptoms({"bp_sys": 85, "bp_dia": 150, "hb": 5}, "IMMUNISATION")
    assert not {"high_bp", "low_bp", "severe_anaemia"} & set(codes)
    assert fired("IMMUNISATION", ["high_bp", "low_bp", "severe_anaemia", "breathlessness", "heavy_bleeding"]) == []


# ---- combinations ----------------------------------------------------------------------------------------------------

def test_signs_together_fire_every_rule_they_complete():
    assert fired("ANC", ["bleeding", "low_bp"]) == ["ANC-01", "ANC-09"]
    assert fired("ANC", ["swelling", "headache", "blurred_vision"]) == ["ANC-02", "ANC-03", "ANC-14"]
    assert fired("ANC", ["headache", "blurred_vision"]) == ["ANC-14"]
    assert fired("ANC", ["headache"]) == [] and fired("ANC", ["blurred_vision"]) == []
    assert fired("ANC", ["severe_anaemia", "breathlessness", "persistent_vomiting", "water_leaking"]) == [
        "ANC-10", "ANC-11", "ANC-12", "ANC-13"]


def test_a_newborn_visit_checks_the_mother_and_the_baby_together():
    both = fired("HBNC", ["heavy_bleeding", "baby_fits"])
    assert both == ["PNC-11", "HBNC-13"]
    assert fired("HBNC", ["high_bp", "weak_cry", "cord_bleeding"]) == ["PNC-05", "HBNC-14", "HBNC-17"]
    # the same word means a different rule for each person: vomiting is the baby's rule, not the mother's, after birth
    assert fired("HBNC", ["persistent_vomiting"]) == ["HBNC-15"]
    assert fired("ANC", ["persistent_vomiting"]) == ["ANC-12"]
    assert fired("HBNC", ["breathlessness"]) == ["PNC-08"] and fired("HBNC", ["fast_breathing"]) == ["HBNC-03"]


def test_pregnancy_only_signs_do_not_fire_after_the_birth():
    assert fired("HBNC", ["water_leaking"]) == []
    assert fired("HBNC", ["reduced_fetal_movement"]) == []
    assert fired("ANC", ["heavy_bleeding"]) == [] and fired("ANC", ["baby_fits", "weak_cry", "eye_pus"]) == []


# ---- bounds: an impossible number is a mishearing, never a danger sign ----------------------------------------------

@pytest.mark.parametrize(("key", "value"), [
    ("hb", 1.5), ("hb", 25), ("hb", 0), ("bp_sys", 59), ("bp_sys", 300), ("bp_dia", 20), ("rr", 9), ("rr", 200),
    ("weight_kg", 0.1), ("temp_f", 80),
])
def test_impossible_values_are_dropped_and_flagged(key, value):
    fields, misheard, _ = bounds.screen({"visit_type": "HBNC", "readings": {key: value}})
    assert fields["readings"] == {} and misheard == [key]


@pytest.mark.parametrize(("key", "value", "unusual"), [
    ("hb", 2, True), ("hb", 4.9, True), ("hb", 5, False), ("hb", 17, False), ("hb", 22, True),
    ("bp_sys", 60, True), ("bp_sys", 79, True), ("bp_sys", 80, False), ("bp_sys", 260, True),
])
def test_odd_but_possible_values_are_kept_and_questioned(key, value, unusual):
    fields, misheard, odd = bounds.screen({"visit_type": "ANC", "readings": {key: value}})
    assert fields["readings"] == {key: value} and misheard == []
    assert (key in odd) is unusual


def test_a_misheard_hb_or_bp_never_raises_an_alarm(village):
    for said in ("Lalita ka Hb 1 aaya, 6 mahine", "Lalita ka Hb 30 aaya, 6 mahine"):
        draft = parse(said, village)
        assert "severe_anaemia" not in draft["fields"]["symptoms"], said
    # An impossible pair is kept as heard, then dropped by the bounds: no reading, no alarm, and she is asked again.
    fields, misheard, _ = bounds.screen({"visit_type": "ANC", "readings": readings_in("BP 55 by 40")})
    assert fields["readings"] == {} and misheard == ["bp_sys"]


def test_hb_is_a_whole_word_and_hbnc_is_not_haemoglobin():
    assert readings_in("HBNC 4") == {} and readings_in("hb 6.5") == {"hb": 6.5}
    assert readings_in("एचबी 6") == {"hb": 6.0}


# ---- spoken: transcript -> readings and symptoms -> alerts ---------------------------------------------------------------

SPOKEN = [
    # (what she says, visit, symptoms, readings, rule ids)
    ("Lalita ko 7 mahina hai, BP 80 by 50 aaya", "ANC", ["low_bp"], {"bp_sys": 80, "bp_dia": 50}, ["ANC-09"]),
    ("Lalita ka BP 89 by 55 hai, 7 mahina", "ANC", ["low_bp"], {"bp_sys": 89, "bp_dia": 55}, ["ANC-09"]),
    ("Lalita ka BP 90 by 60 hai, 7 mahina", "ANC", [], {"bp_sys": 90, "bp_dia": 60}, []),
    ("ललिता का बीपी 80 पर 50 आया, सात महीने", "ANC", ["low_bp"], {"bp_sys": 80, "bp_dia": 50}, ["ANC-09"]),
    ("Lalita 6 mahine, Hb 6.5 aaya", "ANC", ["severe_anaemia"], {"hb": 6.5}, ["ANC-10"]),
    ("Lalita ka Hb 6.9 hai, 6 mahine", "ANC", ["severe_anaemia"], {"hb": 6.9}, ["ANC-10"]),
    ("Lalita ka Hb 7 hai, 6 mahine", "ANC", [], {"hb": 7.0}, []),
    ("ललिता का एचबी 6 आया, छह महीने", "ANC", ["severe_anaemia"], {"hb": 6.0}, ["ANC-10"]),
    ("Lalita ko saans lene mein takleef hai, 6 mahina", "ANC", ["breathlessness"], {}, ["ANC-11"]),
    ("ललिता को साँस लेने में तकलीफ़ है, छह महीने", "ANC", ["breathlessness"], {}, ["ANC-11"]),
    ("Lalita ko baar baar ulti ho rahi hai, 5 mahina", "ANC", ["persistent_vomiting"], {}, ["ANC-12"]),
    ("ललिता को बार बार उल्टी हो रही है, पाँच महीने", "ANC", ["persistent_vomiting"], {}, ["ANC-12"]),
    ("Lalita ka paani toot kar beh raha hai, 8 mahina", "ANC", ["water_leaking"], {}, ["ANC-13"]),
    ("ललिता का पानी टूट कर बह रहा है, आठ महीने", "ANC", ["water_leaking"], {}, ["ANC-13"]),
    ("Lalita ko sir dard aur dhundhla dikhta hai, 7 mahina", "ANC", ["headache", "blurred_vision"], {}, ["ANC-14"]),
    ("Lalita ko bahut zyada khoon aa raha hai, 7 mahina", "ANC", ["bleeding"], {}, ["ANC-01"]),
    ("Rekha Kumari ke bachche ko daure pad rahe hain, 5 din ka", "HBNC", ["baby_fits"], {}, ["HBNC-13"]),
    ("रेखा कुमारी के बच्चे को दौरे पड़ रहे हैं, 5 दिन का", "HBNC", ["baby_fits"], {}, ["HBNC-13"]),
    ("Rekha Kumari ke bachche ka rona kamzor hai, 5 din ka", "HBNC", ["weak_cry"], {}, ["HBNC-14"]),
    ("रेखा कुमारी के बच्चे का रोना कमज़ोर है, 5 दिन का", "HBNC", ["weak_cry"], {}, ["HBNC-14"]),
    ("Rekha Kumari ke bachche ko baar baar ulti ho rahi hai, 5 din ka", "HBNC", ["persistent_vomiting"], {}, ["HBNC-15"]),
    ("रेखा कुमारी के बच्चे को बार बार उल्टी हो रही है, 5 दिन का", "HBNC", ["persistent_vomiting"], {}, ["HBNC-15"]),
    ("Rekha Kumari ke bachche ki naak se khoon aa raha hai, 5 din ka", "HBNC", ["baby_bleeding"], {}, ["HBNC-16"]),
    ("रेखा कुमारी के बच्चे की नाक से खून आ रहा है, 5 दिन का", "HBNC", ["baby_bleeding"], {}, ["HBNC-16"]),
    ("Rekha Kumari ke bachche ki naal se khoon aa raha hai, 5 din ka", "HBNC", ["cord_bleeding"], {}, ["HBNC-17"]),
    ("रेखा कुमारी के बच्चे की नाल से खून आ रहा है, 5 दिन का", "HBNC", ["cord_bleeding"], {}, ["HBNC-17"]),
    ("Rekha Kumari ke bachche ke badan par bahut phunsiyan hain, 5 din ka", "HBNC", ["many_pustules"], {}, ["HBNC-18"]),
    ("रेखा कुमारी के बच्चे के बदन पर बहुत फुंसियाँ हैं, 5 दिन का", "HBNC", ["many_pustules"], {}, ["HBNC-18"]),
    ("Rekha Kumari ke bachche ki aankh mein peep hai, 5 din ka", "HBNC", ["eye_pus"], {}, ["HBNC-19"]),
    ("रेखा कुमारी के बच्चे की आँख में पीप है, 5 दिन का", "HBNC", ["eye_pus"], {}, ["HBNC-19"]),
    ("Rekha Kumari ko prasav ke baad bahut zyada khoon aa raha hai, 5 din ka", "HBNC", ["heavy_bleeding"], {}, ["PNC-11"]),
    ("रेखा कुमारी को प्रसव के बाद बहुत ज़्यादा खून आ रहा है, 5 दिन का", "HBNC", ["heavy_bleeding"], {}, ["PNC-11"]),
    ("Rekha Kumari ka BP 150 by 95 aaya, 5 din ka", "HBNC", ["high_bp"], {"bp_sys": 150, "bp_dia": 95}, ["PNC-05"]),
    ("Rekha Kumari ka BP 85 by 50 aaya, 5 din ka", "HBNC", ["low_bp"], {"bp_sys": 85, "bp_dia": 50}, ["PNC-06"]),
    ("Rekha Kumari ka Hb 6 aaya, 5 din ka", "HBNC", ["severe_anaemia"], {"hb": 6.0}, ["PNC-07"]),
    ("रेखा कुमारी का एचबी 6 आया, 5 दिन का", "HBNC", ["severe_anaemia"], {"hb": 6.0}, ["PNC-07"]),
    ("Rekha Kumari ko saans lene mein takleef hai, 5 din ka", "HBNC", ["breathlessness"], {}, ["PNC-08"]),
    ("Rekha Kumari ko pet mein tez dard hai, 5 din ka", "HBNC", ["severe_abdominal_pain"], {}, ["PNC-09"]),
    ("Rekha Kumari ko sir dard aur dhundhla dikhta hai, 5 din ka", "HBNC", ["headache", "blurred_vision"], {}, ["PNC-10"]),
]
# "no" phrases: the sign is named and denied, so nothing may fire and the sign must not be recorded.
DENIED = [
    ("Rekha Kumari ke bachche ko bukhar nahi hai, 5 din ka", "HBNC"),
    ("रेखा कुमारी को बुखार नहीं है, 5 दिन का", "HBNC"),
    ("Lalita ko zyada khoon nahi aa raha, 7 mahina", "ANC"),
    ("ललिता को बहुत ज़्यादा खून नहीं आ रहा, सात महीने", "ANC"),
    ("Lalita ko baar baar ulti nahi ho rahi, 5 mahina", "ANC"),
    ("Lalita ko saans lene mein takleef nahi hai, 6 mahina", "ANC"),
    ("Rekha Kumari ke bachche ka rona theek hai, 5 din ka", "HBNC"),
    ("रेखा कुमारी के बच्चे का रोना ठीक है, 5 दिन का", "HBNC"),
    ("Rekha Kumari ke bachche ke daure nahi pad rahe, 5 din ka", "HBNC"),
    ("Rekha Kumari ke bachche ki naal se khoon nahi aa raha, 5 din ka", "HBNC"),
    ("रेखा कुमारी के बच्चे की नाल से खून नहीं आ रहा, 5 दिन का", "HBNC"),
    ("Rekha Kumari ke bachche ki aankh mein peep nahi hai, 5 din ka", "HBNC"),
    ("Rekha Kumari ke bachche ko phunsiyan nahi hain, 5 din ka", "HBNC"),
]


@pytest.mark.parametrize(("said", "visit", "symptoms", "readings", "rule_ids"), SPOKEN, ids=[row[0] for row in SPOKEN])
def test_spoken_danger_signs_reach_the_right_rule(village, said, visit, symptoms, readings, rule_ids):
    draft = parse(said, village)
    fields = draft["fields"]
    assert fields["visit_type"] == visit
    assert fields["symptoms"] == symptoms
    assert fields["readings"] == readings
    household = next(h for h in village if h["id"] == fields["beneficiary_id"])
    alerts = danger.evaluate({"visit_type": visit, "symptoms": fields["symptoms"],
                              "child_age_days": fields["child_age_days"]}, household)
    assert [alert["rule_id"] for alert in alerts] == rule_ids
    if rule_ids:  # the read-back says it is a danger and where to go
        assert "पीएचसी" in draft["readback"]["speech"] and "PHC" in draft["readback"]["text"]


@pytest.mark.parametrize(("said", "visit"), DENIED, ids=[row[0] for row in DENIED])
def test_a_denied_sign_is_not_recorded_and_fires_nothing(village, said, visit):
    fields = parse(said, village)["fields"]
    assert fields["visit_type"] == visit and fields["symptoms"] == []
    household = next(h for h in village if h["id"] == fields["beneficiary_id"])
    assert danger.evaluate({"visit_type": visit, "symptoms": fields["symptoms"],
                            "child_age_days": fields["child_age_days"]}, household) == []


def test_the_baby_and_the_mother_get_their_own_meaning_for_the_same_words(village):
    # at a newborn visit "fast breathing" is the baby's; saying the mother has trouble breathing is hers
    assert parse("Rekha Kumari ka bachcha tez saans le raha hai, 5 din ka", village)["fields"]["symptoms"] == ["fast_breathing"]
    assert parse("Rekha Kumari ko saans lene mein takleef hai, 5 din ka", village)["fields"]["symptoms"] == ["breathlessness"]
    # the baby not moving in the womb is a pregnancy sign; a newborn who does not move is lethargic
    assert parse("Lalita ka bachcha pet mein hilta nahi, 8 mahina", village)["fields"]["symptoms"] == ["reduced_fetal_movement"]


# ---- the phone's offline brain reads the same phrases the same way ---------------------------------------------------

@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript extractor")
def test_the_offline_brain_reads_every_phrase_like_the_server(village):
    phrases = [row[0] for row in SPOKEN] + [row[0] for row in DENIED] + [
        "Lalita ka BP 88 by 50 hai, 7 mahina", "Lalita ka Hb 5 hai, 6 mahine", "HBNC 4",
        "Rekha Kumari ka bachcha 2 baar doodh piya, rona kamzor, 5 din ka",
        "Rekha Kumari ko pet mein dard aur bahut zyada khoon, 5 din ka",
        "Lalita ko bleeding aur BP 80 by 50, 6 mahine",
    ]
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "nlu_parity.ts")],
        input=json.dumps({"utterances": phrases, "corrections": [], "households": village}), capture_output=True,
        text=True, encoding="utf-8", check=True, timeout=60,
    )
    drafts = json.loads(run.stdout)["drafts"]
    mismatches = []
    for said, offline in zip(phrases, drafts, strict=True):
        online = parse(said, village)
        if {k: online[k] for k in KEYS} != {k: offline[k] for k in KEYS}:
            mismatches.append((said, {k: online[k] for k in KEYS}, {k: offline[k] for k in KEYS}))
    assert not mismatches, json.dumps(mismatches[:3], ensure_ascii=False, indent=1)


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript extractor")
def test_the_offline_rules_fire_like_the_server_on_every_rule():
    cases = []
    for rule in danger.RULES:
        age = 20 if rule.get("min_child_age_days") else 0 if rule["max_child_age_days"] is not None else 5
        signs = [*rule["all_of"], *rule["any_of"][:1]]
        for visit_type in ("ANC", "HBNC", "IMMUNISATION", "OTHER"):
            for symptoms in (signs, signs[:-1], []):
                cases.append({"household": {"id": 1, "name": "Rekha Kumari", "name_hi": "रेखा कुमारी", "child_dob": None},
                              "visit_type": visit_type, "symptoms": symptoms, "child_age_days": age,
                              "recorded_at": "2026-12-06T10:00:00"})
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "danger_parity.ts")],
        input=json.dumps({"rules": danger.RULES, "cases": cases}), capture_output=True,
        text=True, encoding="utf-8", check=True, timeout=60,
    )
    offline = json.loads(run.stdout)
    for case, got in zip(cases, offline, strict=True):
        visit = {"visit_type": case["visit_type"], "symptoms": case["symptoms"], "child_age_days": case["child_age_days"]}
        assert [alert["text"] for alert in danger.evaluate(visit, case["household"])] == got, case
    assert sum(1 for got in offline if got) > 60
