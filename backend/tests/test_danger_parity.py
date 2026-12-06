"""The phone's offline danger check (web/src/offline.ts) must fire exactly the rules danger.py fires."""
import json
import subprocess
from datetime import date, timedelta
from itertools import product
from pathlib import Path

from app import danger

ROOT = Path(__file__).resolve().parents[2]
TODAY = date(2026, 12, 6)


def server_age(visit_type, spoken, dob):
    # Same as confirm_visit: the spoken age, else days since the recorded birth for newborn visits.
    if spoken is None and visit_type in ("HBNC", "IMMUNISATION") and dob:
        elapsed = (TODAY - date.fromisoformat(dob)).days
        return elapsed if elapsed >= 0 else None
    return spoken


def test_offline_alerts_match_danger_py():
    symptom_sets = {tuple(rule["all_of"]) + tuple(rule["any_of"][:1]) for rule in danger.RULES}
    symptom_sets |= {tuple(rule["any_of"][-1:]) for rule in danger.RULES if rule["any_of"]}
    cases = []
    for symptoms, visit_type, spoken, dob_days in product(
        sorted(symptom_sets), ("ANC", "HBNC", "IMMUNISATION", "OTHER"), (None, 0, 13, 14, 42, 43, 400), (None, 3, 20, 50, -2),
    ):
        dob = (TODAY - timedelta(days=dob_days)).isoformat() if dob_days is not None else None
        household = {"id": 1, "name": "Rekha", "name_hi": "रेखा", "child_dob": dob}
        cases.append({"household": household, "visit_type": visit_type, "symptoms": list(symptoms),
                      "child_age_days": spoken, "recorded_at": f"{TODAY.isoformat()}T10:00:00"})
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "danger_parity.ts")],
        input=json.dumps({"rules": danger.RULES, "cases": cases}), capture_output=True,
        text=True, encoding="utf-8", check=True, timeout=60,
    )
    mismatches = []
    for case, offline in zip(cases, json.loads(run.stdout), strict=True):
        visit = {"visit_type": case["visit_type"], "symptoms": case["symptoms"],
                 "child_age_days": server_age(case["visit_type"], case["child_age_days"], case["household"]["child_dob"])}
        online = [alert["text"] for alert in danger.evaluate(visit, case["household"])]
        if online != offline:
            mismatches.append((case, online, offline))
    assert not mismatches, json.dumps(mismatches[:5], ensure_ascii=False, indent=1)
    assert any(json.loads(run.stdout)), "no case fired any rule"
