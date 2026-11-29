import json
from datetime import datetime
from pathlib import Path


RULES = json.loads(
    (Path(__file__).parent / "data" / "danger_rules.json").read_text(encoding="utf-8")
)
APPLIES_TO = {"ANC": "pregnancy", "HBNC": "newborn", "IMMUNISATION": "newborn"}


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
