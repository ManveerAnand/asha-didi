"""Evaluation set accuracy gate (>=80 ASHA utterances) + voice turn-taking & duplex barge-in tests."""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.nlu.extract import apply_correction, extract
from app.routes import prepare_draft

EVAL_PATH = Path(__file__).parent / "data" / "eval_utterances.json"
EVAL_SET = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
# Recorded baseline on finale: 100.00% (335/335 fields across 85 utterances); fail below 98%.
EVAL_ACCURACY_FLOOR = 0.98


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "eval.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


def _check_expected(expected: dict, result: dict) -> tuple[int, int, list[str]]:
    fields = result["fields"]
    hits = 0
    total = 0
    misses = []
    for key, want in expected.items():
        if key == "candidates_min":
            total += 1
            if len(result["candidates"]) >= want:
                hits += 1
            else:
                misses.append(f"candidates: want >= {want}, got {len(result['candidates'])}")
        elif key == "readings":
            got_r = fields.get("readings") or {}
            for rk, rv in want.items():
                total += 1
                gv = got_r.get(rk)
                if gv is not None and abs(float(gv) - float(rv)) < 0.05:
                    hits += 1
                else:
                    misses.append(f"readings.{rk}: want {rv}, got {gv}")
        elif isinstance(want, list):
            total += 1
            got = set(fields.get(key) or [])
            if (not want and not got) or (want and set(want).issubset(got)):
                hits += 1
            else:
                misses.append(f"{key}: want {want}, got {fields.get(key)}")
        else:
            total += 1
            if fields.get(key) == want:
                hits += 1
            else:
                misses.append(f"{key}: want {want}, got {fields.get(key)}")
    return hits, total, misses


def test_eval_utterances_field_accuracy_meets_baseline(client):
    assert len(EVAL_SET) >= 80
    households = client.get("/api/households").json()
    total_hits = 0
    total_fields = 0
    failures = []

    for case in EVAL_SET:
        raw = extract(case["utterance"], households)
        prepped = prepare_draft(raw["fields"], households, candidates=raw["candidates"],
                                missing=raw["missing"], low_confidence=raw["low_confidence"], source=raw["source"])
        if "correction" in case:
            corr = apply_correction(prepped["fields"], case["correction"], households)
            prepped = prepare_draft(corr["fields"], households, candidates=corr["candidates"],
                                    missing=corr["missing"], low_confidence=corr["low_confidence"], source=corr["source"])
        hits, count, misses = _check_expected(case["expected"], prepped)
        total_hits += hits
        total_fields += count
        if misses:
            failures.append((case["id"], case["utterance"], misses))

    accuracy = total_hits / total_fields
    assert accuracy >= EVAL_ACCURACY_FLOOR, f"Eval accuracy {accuracy:.4f} ({total_hits}/{total_fields}) < {EVAL_ACCURACY_FLOOR}; misses: {failures[:10]}"


def test_session_memory_last_household_pronoun_followup(client):
    first = client.post("/api/converse", json={
        "session_id": None, "transcript": "Lalita Devi, chaar mahine, iron ki goli di", "screen": "home",
    }).json()
    sid = first["session_id"]
    saved = client.post("/api/converse", json={
        "session_id": sid, "transcript": "haan likh do", "screen": "draft",
    }).json()
    assert any(a["type"] == "confirmed" for a in saved["actions"])

    # Follow-up with pronoun ("uska BP 140/90") remembers Lalita Devi and raises high_bp.
    followup = client.post("/api/converse", json={
        "session_id": sid, "transcript": "uska BP 140/90 tha", "screen": "result",
    }).json()
    draft = next(a["draft"] for a in followup["actions"] if a["type"] == "show_draft")
    assert draft["fields"]["beneficiary_name"] == "Lalita Devi"
    assert draft["fields"]["readings"] == {"bp_sys": 140, "bp_dia": 90}
    assert "high_bp" in draft["fields"]["symptoms"]


def test_multiple_households_in_one_utterance_asks_which_one(client):
    resp = client.post("/api/converse", json={
        "session_id": None, "transcript": "Lalita aur Mamta ka BP check kiya", "screen": "home",
    }).json()
    disambig = next(a for a in resp["actions"] if a["type"] == "disambiguate")
    names = {c["name"] for c in disambig["candidates"]}
    assert names == {"Lalita Devi", "Mamta Devi"}
    assert "Lalita Devi" in resp["reply"]["text"] and "Mamta Devi" in resp["reply"]["text"]


def test_repeated_question_rephrases_instead_of_identical_wording(client):
    first = client.post("/api/converse", json={
        "session_id": None, "transcript": "Lalita Devi, BP check kiya", "screen": "home",
    }).json()
    sid = first["session_id"]
    # Send an unclear utterance while draft is open; question must NOT repeat identical wording twice.
    second = client.post("/api/converse", json={
        "session_id": sid, "transcript": "xyz blurb", "screen": "draft",
    }).json()
    third = client.post("/api/converse", json={
        "session_id": sid, "transcript": "xyz blurb", "screen": "draft",
    }).json()
    assert second["reply"]["text"] != third["reply"]["text"]
    assert second["reply"]["speech"] != third["reply"]["speech"]


@pytest.mark.parametrize("phrase", [
    "haan likh do",
    "haan haan, darj kar do",
    "haan submit kar do",
    "हाँ सही है, लिख लो",
    "haan, likh lijiye",
])
def test_barge_in_explicit_save_phrases_confirm_immediately(client, phrase):
    first = client.post("/api/converse", json={
        "session_id": None, "transcript": "Lalita Devi, chaar mahine, BP check kiya", "screen": "home",
    }).json()
    # Immediately (< 1 s, simulating barge-in during readback) say explicit save phrase.
    t0 = time.monotonic()
    saved = client.post("/api/converse", json={
        "session_id": first["session_id"], "transcript": phrase, "screen": "draft",
    }).json()
    assert time.monotonic() - t0 < 1.0
    assert any(a["type"] == "confirmed" for a in saved["actions"]), saved
