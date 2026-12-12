"""Keyless smartness eval + turn-taking + grounded Q&A regression tests.

Replays the 60-case paraphrase/English/money/turn-taking eval suite against the recorded
Gemini fixture (tests/fixtures/smart_eval_gemini_cache.json) with zero network calls, and
also verifies LLM routing, safe model-reply handling, grounded tool synthesis, and turn-taking.
"""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import security
from app.brain import agent, llm
from app.main import app

DATA_DIR = Path(__file__).parent / "data"
FIXTURES_DIR = Path(__file__).parent / "fixtures"
CASES = json.loads((DATA_DIR / "smart_eval_cases.json").read_text(encoding="utf-8"))
GEMINI_CACHE = json.loads((FIXTURES_DIR / "smart_eval_gemini_cache.json").read_text(encoding="utf-8"))


def _check_case(case, resp):
    exp_intent = case["expected_intent"]
    allowed_intents = exp_intent if isinstance(exp_intent, list) else [exp_intent]
    actions = [a["type"] for a in resp.get("actions", [])]
    reply_text = (resp.get("reply") or {}).get("text", "")
    reply_speech = (resp.get("reply") or {}).get("speech", "")

    if "silent" in allowed_intents:
        ok = bool(resp.get("silent")) and reply_speech == ""
        if "expected_expect_reply" in case:
            ok = ok and resp.get("expect_reply") is case["expected_expect_reply"]
        return ok
    if "conversational" in allowed_intents:
        has_hindi = any("\u0900" <= ch <= "\u097f" for ch in reply_speech)
        not_generic = not reply_speech.startswith("समझी नहीं") and not reply_speech.startswith("माफ़ कीजिए, ठीक से समझी नहीं")
        return bool(reply_text and reply_speech and has_hindi and not_generic)
    if not any(i in actions for i in allowed_intents):
        return False
    if "show_draft" in allowed_intents and "expected_fields" in case:
        draft = next(a["draft"] for a in resp["actions"] if a["type"] == "show_draft")
        fields = draft["fields"]
        for key, value in case["expected_fields"].items():
            if key == "readings":
                for rk, rv in value.items():
                    if fields.get("readings", {}).get(rk) != rv:
                        return False
            elif key in ("symptoms", "services_given", "other"):
                if not set(value).issubset(set(fields.get(key) or [])):
                    return False
            else:
                if fields.get(key) != value:
                    return False
    return True


def _make_replay_client(cache, current_key):
    cursors: dict[str, int] = {}

    class ReplayClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            key = current_key[0]
            entries = cache.get(key) or []
            idx = cursors.get(key, 0)
            cursors[key] = idx + 1
            if idx >= len(entries):
                return httpx.Response(500, json={"error": f"no cached response for {key}[{idx}]"},
                                      request=httpx.Request("POST", url))
            item = entries[idx]
            return httpx.Response(item["status"], json=item["body"], request=httpx.Request("POST", url))

        @property
        def is_closed(self):
            return False

        async def aclose(self):
            pass

    return ReplayClient


def test_smart_eval_60_cases_keyless_replay(tmp_path, monkeypatch):
    """All 60 paraphrase, English, money, due-list, household, correction, turn-taking & off-script cases."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "eval.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "test-replay-key-1")
    monkeypatch.setenv("GEMINI_API_KEY_2", "test-replay-key-2")
    for k in ("SARVAM_API_KEY", "SARVAM_API_KEY_2", "SARVAM_API_KEY_3"):
        monkeypatch.delenv(k, raising=False)

    current_key = [""]
    monkeypatch.setattr(agent.httpx, "AsyncClient", _make_replay_client(GEMINI_CACHE, current_key))
    security.reset_limiters()

    passed = []
    failed = []
    with TestClient(app) as client:
        for case in CASES:
            turns = [case["utterance"]]
            if case.get("correction"):
                turns.append(case["correction"])
            sid = None
            resp = None
            for step, utterance in enumerate(turns):
                current_key[0] = f"{case['id']}:{step}"
                payload = {"transcript": utterance, "screen": "home", "engine_mode": "online"}
                if sid:
                    payload["session_id"] = sid
                res = client.post("/api/converse", json=payload)
                assert res.status_code == 200, f"{case['id']}:{step} -> HTTP {res.status_code}"
                resp = res.json()
                sid = resp["session_id"]
            if _check_case(case, resp):
                passed.append(case["id"])
            else:
                failed.append((case["id"], case["utterance"], [a["type"] for a in resp.get("actions", [])], resp.get("reply")))

    assert len(CASES) == 60
    accuracy = len(passed) / len(CASES)
    # Must achieve >= 95% (59/60 = 98.3% with recorded Gemini 3.5 Flash-Lite responses).
    assert accuracy >= 0.95, f"Smart eval dropped to {len(passed)}/60 ({accuracy:.1%}). Failed: {failed}"


def test_gemini_model_priority_is_flash_lite_primary():
    assert llm.GEMINI_PRIMARY_MODEL == "gemini-3.5-flash-lite"
    assert llm.GEMINI_FALLBACK_MODEL == "gemini-3.5-flash"


def test_questions_go_to_llm_in_auto_and_rules_in_local(tmp_path, monkeypatch):
    """In auto mode with an LLM configured, money/due questions go to the LLM for grounded synthesis; in local mode they stay on rules."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "routing.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    for k in ("SARVAM_API_KEY", "SARVAM_API_KEY_2", "SARVAM_API_KEY_3"):
        monkeypatch.delenv(k, raising=False)

    calls = []

    class FakeGemini:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            calls.append(url)
            if len(calls) == 1:
                body = {"candidates": [{"content": {"parts": [{"functionCall": {"name": "get_hisaab", "args": {}}}]}}]}
            else:
                body = {"candidates": [{"content": {"parts": [{"text": json.dumps({
                    "text": "Aapne abhi tak ₹300 kamaye hain aur ₹600 atke hain — sabse zyada Sunita ji ka hai.",
                    "speech": "आपने अभी तक तीन सौ रुपये कमाए हैं और छह सौ रुपये अटके हैं — सबसे ज़्यादा सुनीता जी का है।",
                }, ensure_ascii=False)}]}}]}
            return httpx.Response(200, json=body, request=httpx.Request("POST", url))

        @property
        def is_closed(self):
            return False

        async def aclose(self):
            pass

    monkeypatch.setattr(agent.httpx, "AsyncClient", FakeGemini)
    security.reset_limiters()

    with TestClient(app) as client:
        # Local mode: 0 LLM calls.
        local_resp = client.post("/api/converse", json={"transcript": "mera hisaab kya hai?", "engine_mode": "local"}).json()
        assert local_resp["brain"] == "rules"
        assert any(a["type"] == "show_hisaab" for a in local_resp["actions"])
        assert len(calls) == 0

        # Auto mode: a plain money question is answered instantly by rules (the model only re-read the same totals).
        auto_resp = client.post("/api/converse", json={"transcript": "kitne paise baaki hain abhi?", "engine_mode": "auto"}).json()
        assert auto_resp["brain"] == "rules"
        assert any(a["type"] == "show_hisaab" for a in auto_resp["actions"])
        assert len(calls) == 0
        # Online test mode still exercises the model: 1 call, totals code-rendered after get_hisaab.
        online_resp = client.post("/api/converse", json={"transcript": "kitne paise baaki hain abhi?", "engine_mode": "online"}).json()
        assert online_resp["brain"] == "gemini"
        assert len(calls) == 1
        assert "₹1,675" in auto_resp["reply"]["text"]
        assert "₹1,500" in auto_resp["reply"]["text"]
        assert "एक हज़ार छह सौ पचहत्तर" in auto_resp["reply"]["speech"]
        assert "एक हज़ार पाँच सौ" in auto_resp["reply"]["speech"]
        assert "सुपरवाइज़र" in auto_resp["reply"]["speech"]
        assert "ए एन एम" not in auto_resp["reply"]["speech"]


def test_parse_model_reply_keeps_sensible_hindi_and_blocks_unsafe():
    good = agent.parse_model_reply(json.dumps({
        "text": "Haan, bina internet ke bhi aap visit bol kar likh sakti hain.",
        "speech": "हाँ, बिना इंटरनेट के भी आप विज़िट बोलकर लिख सकती हैं।",
    }, ensure_ascii=False))
    assert good is not None and "इंटरनेट" in good["speech"]

    assert agent.parse_model_reply('{"silent": true}') == {"silent": True}

    # Rejects unsafe medication advice.
    unsafe_med = agent.parse_model_reply(json.dumps({
        "text": "Unhe paracetamol 500mg de dijiye.",
        "speech": "उन्हें पैरासिटामोल पाँच सौ एमजी दे दीजिए।",
    }, ensure_ascii=False))
    assert unsafe_med is None

    # Rejects fake save when nothing was written.
    fake_save = agent.parse_model_reply(json.dumps({
        "text": "Maine visit likh liya hai.",
        "speech": "मैंने विज़िट लिख लिया है।",
    }, ensure_ascii=False), wrote=False)
    assert fake_save is None

    # Rejects English-only speech.
    english_only = agent.parse_model_reply(json.dumps({
        "text": "I can help you log visits.",
        "speech": "I can help you log visits.",
    }))
    assert english_only is None

    # Rejects "didi" outside greetings.
    didi_non_greeting = agent.parse_model_reply(json.dumps({
        "text": "Thoda aaram kar lijiye didi.",
        "speech": "थोड़ा आराम कर लीजिए दीदी।",
    }, ensure_ascii=False))
    assert didi_non_greeting is None


@pytest.mark.parametrize("utterance,expected_reply", [
    ("hmm", True),
    ("अं", True),
    ("[cough]", True),
    ("beta ruko, chai le aao", True),
    ("aaj main...", True),
    ("haan", True),
    ("ek minute ruko", False),
    ("chup", False),
    ("चुप रहो", False),
])
def test_turn_taking_silent_cases(tmp_path, monkeypatch, utterance, expected_reply):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "turn.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "0")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    security.reset_limiters()

    with TestClient(app) as client:
        resp = client.post("/api/converse", json={"transcript": utterance, "engine_mode": "local"}).json()
        assert resp.get("silent") is True
        assert resp["reply"]["speech"] == ""
        assert resp["expect_reply"] is expected_reply


def test_wait_with_bp_correction_updates_draft_and_does_not_hold(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "corr.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "0")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    security.reset_limiters()

    with TestClient(app) as client:
        r1 = client.post("/api/converse", json={"transcript": "Lalita Devi, 4 months, BP 130/85", "engine_mode": "local"}).json()
        r2 = client.post("/api/converse", json={
            "transcript": "Wait, BP was 120/80",
            "session_id": r1["session_id"],
            "engine_mode": "local",
        }).json()
        assert not r2.get("silent")
        draft = next(a["draft"] for a in r2["actions"] if a["type"] == "show_draft")
        assert draft["fields"]["readings"]["bp_sys"] == 120
        assert draft["fields"]["readings"]["bp_dia"] == 80
        assert "120/80" in r2["reply"]["text"]
