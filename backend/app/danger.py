import json
from datetime import datetime
from pathlib import Path


RULES = json.loads(
    (Path(__file__).parent / "data" / "danger_rules.json").read_text(encoding="utf-8")
)
APPLIES_TO = {"ANC": "pregnancy", "HBNC": "newborn", "IMMUNISATION": "newborn"}
RULES_BY_ID = {rule["id"]: rule for rule in RULES}

OBSERVATIONS = {
    "swelling": ("sujan thi", "सूजन थी"),
    "headache": ("sir dard tha", "सिर दर्द था"),
    "blurred_vision": ("dhundhla dikh raha tha", "धुंधला दिख रहा था"),
    "bleeding": ("khoon aaya tha", "खून आया था"),
    "fits": ("daure pade the", "दौरे पड़े थे"),
    "high_fever": ("tez bukhar tha", "तेज़ बुखार था"),
    "severe_abdominal_pain": ("pet mein tez dard tha", "पेट में तेज़ दर्द था"),
    "reduced_fetal_movement": ("pet mein bachche ki halchal kam thi", "पेट में बच्चे की हलचल कम थी"),
    "high_bp": ("BP zyada tha", "बीपी ज़्यादा था"),
    "fever": ("bukhar tha", "बुखार था"),
    "not_feeding": ("bachcha doodh nahi pee raha tha", "बच्चा दूध नहीं पी रहा था"),
    "fast_breathing": ("bachcha tez saans le raha tha", "बच्चा तेज़ साँस ले रहा था"),
    "cold_body": ("badan thanda tha", "बदन ठंडा था"),
    "jaundice": ("bachcha peela pad gaya tha", "बच्चा पीला पड़ गया था"),
    "lethargy": ("bachcha bahut sust tha", "बच्चा बहुत सुस्त था"),
    "umbilical_infection": ("naabhi mein infection ke sanket the", "नाभि में इन्फेक्शन के संकेत थे"),
}


def alert_symptoms(rule_id, recorded_symptoms):
    rule = RULES_BY_ID.get(rule_id)
    if not rule:
        return [code for code in recorded_symptoms if code in OBSERVATIONS]
    return [code for code in (*rule["all_of"], *rule["any_of"]) if code in recorded_symptoms]


def evaluate(visit, household):
    applies_to = APPLIES_TO.get(visit["visit_type"])
    symptoms = set(visit["symptoms"])
    age = visit.get("child_age_days")
    created_at = datetime.now().isoformat(timespec="seconds")
    alerts = []
    for rule in RULES:
        if rule["applies_to"] != applies_to:
            continue
        if not symptoms.issuperset(rule["all_of"]):
            continue
        if rule["any_of"] and symptoms.isdisjoint(rule["any_of"]):
            continue
        max_age = rule["max_child_age_days"]
        if max_age is not None and (age is None or not 0 <= age <= max_age):
            continue
        alerts.append({
            "rule_id": rule["id"],
            "household_id": household["id"],
            "text": rule["text"].format(name=household["name"]),
            "speech": rule["speech"].format(name=household["name_hi"]),
            "created_at": created_at,
        })
    return alerts
