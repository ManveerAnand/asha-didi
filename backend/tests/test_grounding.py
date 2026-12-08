"""Tests for code-rendered money grounding, numeric tool-result validation, and UI glossary consistency."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import security
from app.brain import agent
from app.brain.grounding import (
    extract_numbers,
    extract_tool_numbers,
    normalize_glossary_reply,
    validate_tool_grounded_reply,
)
from app.main import app
from app.voice import cache as voice_cache

TEN_MONEY_PHRASINGS = [
    "kitne paise baaki hain, kya scene hai",
    "How much have I earned this month?",
    "Whose payment is stuck and why?",
    "mera hisaab batao",
    "paisa kahan atka hai",
    "pending kyun hai",
    "is mahine kitna kamaya hai",
    "kitna paisa ruka hua hai abhi?",
    "What is my pending incentive total?",
    "हिसाब दिखाइए, कितने पैसे अटके हैं?",
]


def _fake_hisaab_gemini():
    """Simulates a Gemini provider that always resolves money questions to get_hisaab
    (and even if called a second time, would try to emit inconsistent/hallucinated figures)."""
    class FakeGemini:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            body = json.loads(kwargs["content"].decode("utf-8")) if "content" in kwargs else kwargs.get("json", {})
            contents = body.get("contents") or []
            has_tool_resp = any(
                any("functionResponse" in p for p in c.get("parts", []))
                for c in contents
            )
            if not has_tool_resp:
                resp = {"candidates": [{"content": {"parts": [{"functionCall": {"name": "get_hisaab", "args": {}}}]}}]}
            else:
                # Deliberately tries to return wrong/partial figures + spelled-out ANM if round 2 ever ran.
                resp = {"candidates": [{"content": {"parts": [{"text": json.dumps({
                    "text": "ANM ke paas ₹999 baaki hain.",
                    "speech": "ए एन एम के पास नौ सौ निन्यानवे रुपये बाकी हैं।",
                }, ensure_ascii=False)}]}}]}
            return httpx.Response(200, json=resp, request=httpx.Request("POST", url))

        @property
        def is_closed(self):
            return False

        async def aclose(self):
            pass

    return FakeGemini


def test_ten_money_phrasings_produce_identical_totals_online(tmp_path, monkeypatch):
    """Asking 10 different money questions online must yield identical code-rendered rupee totals."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "money10.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    for k in ("SARVAM_API_KEY", "SARVAM_API_KEY_2", "SARVAM_API_KEY_3"):
        monkeypatch.delenv(k, raising=False)

    monkeypatch.setattr(agent.httpx, "AsyncClient", _fake_hisaab_gemini())
    security.reset_limiters()

    replies_text = []
    replies_speech = []
    extracted_sets = []

    with TestClient(app) as client:
        api_hisaab = client.get("/api/hisaab").json()
        expected_earned = float(api_hisaab["earned"])
        expected_awaiting = float(api_hisaab["awaiting_anm"])
        expected_stuck = float(api_hisaab["pending_followup_total"])

        for phrasing in TEN_MONEY_PHRASINGS:
            resp = client.post("/api/converse", json={
                "transcript": phrasing,
                "screen": "home",
                "engine_mode": "online",
            })
            assert resp.status_code == 200
            data = resp.json()
            assert data["brain"] == "gemini"
            hisaab_action = next(a for a in data["actions"] if a["type"] == "show_hisaab")
            assert hisaab_action["hisaab"]["earned"] == api_hisaab["earned"]
            assert hisaab_action["hisaab"]["pending_followup_total"] == api_hisaab["pending_followup_total"]

            text = data["reply"]["text"]
            speech = data["reply"]["speech"]
            replies_text.append(text)
            replies_speech.append(speech)

            text_nums = extract_numbers(text)
            speech_nums = extract_numbers(speech)
            assert text_nums == speech_nums, f"Text/speech number mismatch for {phrasing!r}: {text_nums} vs {speech_nums}"
            assert {expected_earned, expected_awaiting, expected_stuck}.issubset(text_nums)
            assert 999.0 not in text_nums
            assert "ए एन एम" not in speech and "ANM" not in speech and "ANM" not in text
            assert "सुपरवाइज़र" in speech and "Supervisor" in text
            assert not any(ch.isdecimal() for ch in speech)
            extracted_sets.append(frozenset(text_nums))

    # Every single phrasing yields the exact same totals and wording.
    assert len(set(extracted_sets)) == 1
    assert len(set(replies_text)) == 1
    assert len(set(replies_speech)) == 1


def test_household_specific_money_question_is_grounded(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "hh_money.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    monkeypatch.setattr(agent.httpx, "AsyncClient", _fake_hisaab_gemini())
    security.reset_limiters()

    with TestClient(app) as client:
        r_rani = client.post("/api/converse", json={
            "transcript": "Rani Kumari ka paisa kyun atka hai?",
            "engine_mode": "online",
        }).json()
        assert "Rani Kumari" in r_rani["reply"]["text"]
        assert "₹250" in r_rani["reply"]["text"]
        assert "दो सौ पचास रुपये" in r_rani["reply"]["speech"]
        assert "इक्कीसवें दिन" in r_rani["reply"]["speech"]

        r_pooja = client.post("/api/converse", json={
            "transcript": "Pooja Devi ke kitne paise atke hain?",
            "engine_mode": "online",
        }).json()
        assert "Pooja Devi" in r_pooja["reply"]["text"]
        assert "₹300" in r_pooja["reply"]["text"]
        assert "तीन सौ रुपये" in r_pooja["reply"]["speech"]
        assert "कॉपर-टी" in r_pooja["reply"]["speech"]


def test_extract_numbers_parses_digits_and_hindi_compounds():
    assert extract_numbers("₹1,675 earned, ₹1,500 stuck, ₹675 awaiting") == {1675.0, 1500.0, 675.0}
    assert extract_numbers("एक हज़ार छह सौ पचहत्तर रुपये बन चुके हैं और एक हज़ार पाँच सौ रुपये अटके हैं।") == {1675.0, 1500.0}
    assert extract_numbers("सोलह सौ पचहत्तर रुपये और पंद्रह सौ रुपये") == {1675.0, 1500.0}
    assert extract_numbers("छः सौ पचहत्तर रुपये और तीन सौ रुपये") == {675.0, 300.0}
    assert extract_numbers("ढाई सौ रुपये और इक्कीसवें दिन की विज़िट") == {250.0, 21.0}
    # Common non-quantity idioms are ignored.
    assert extract_numbers("एक सेकंड रुकिए, एक बार फिर बताइए।") == set()


def test_validator_rejects_ungrounded_numbers_and_falls_back():
    tool_outputs = [{
        "tool": "get_today",
        "result": {
            "date": "2026-12-08",
            "total_count": 6,
            "pending_count": 4,
            "vaccine_count": 2,
            "items": [
                {"name": "Anjali", "name_hi": "अंजलि", "kind": "IMMUNISATION", "rupees_at_stake": 100},
                {"name": "Khushi", "name_hi": "खुशी", "kind": "IMMUNISATION", "rupees_at_stake": 100},
            ],
        },
    }]
    fallback = {
        "text": "Is hafte 2 teeke baaki hain.",
        "speech": "इस हफ़्ते दो टीके बाकी हैं।",
    }

    # Grounded reply passes (2 is in tool_outputs as vaccine_count / len(items)).
    good_reply = {
        "text": "Is hafte 2 bachchon ko teeka lagna hai: Anjali aur Khushi.",
        "speech": "इस हफ़्ते दो बच्चों को टीका लगना है: अंजलि और खुशी।",
    }
    accepted, bad = validate_tool_grounded_reply(good_reply, tool_outputs, fallback=fallback)
    assert bad == []
    assert accepted == good_reply

    # Hallucinated count in digits (9) is rejected -> returns fallback.
    bad_digits = {
        "text": "Is hafte 9 bachchon ko teeka lagna hai.",
        "speech": "इस हफ़्ते नौ बच्चों को टीका लगना है।",
    }
    rewritten, bad = validate_tool_grounded_reply(bad_digits, tool_outputs, fallback=fallback)
    assert 9.0 in bad
    assert rewritten == fallback

    # Hallucinated rupee amount in Devanagari words ONLY ("पाँच सौ") is also rejected!
    bad_words = {
        "text": "Aapko paanch sau rupaye milenge.",
        "speech": "आपको पाँच सौ रुपये मिलेंगे।",
    }
    rewritten2, bad2 = validate_tool_grounded_reply(bad_words, tool_outputs, fallback=fallback)
    assert 500.0 in bad2
    assert rewritten2 == fallback


def test_converse_rejects_hallucinated_number_in_today_synthesis(tmp_path, monkeypatch):
    """End-to-end check: if Gemini hallucinates a number after get_today, converse falls back to tool reply."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "hallucinate.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    for k in ("SARVAM_API_KEY", "SARVAM_API_KEY_2", "SARVAM_API_KEY_3"):
        monkeypatch.delenv(k, raising=False)

    calls = []

    class HallucinatingGemini:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            calls.append(url)
            if len(calls) == 1:
                resp = {"candidates": [{"content": {"parts": [{"functionCall": {"name": "get_today", "args": {}}}]}}]}
            else:
                resp = {"candidates": [{"content": {"parts": [{"text": json.dumps({
                    "text": "Aaj kul 99 ghar baaki hain.",
                    "speech": "आज कुल निन्यानवे घर बाकी हैं।",
                }, ensure_ascii=False)}]}}]}
            return httpx.Response(200, json=resp, request=httpx.Request("POST", url))

        @property
        def is_closed(self):
            return False

        async def aclose(self):
            pass

    monkeypatch.setattr(agent.httpx, "AsyncClient", HallucinatingGemini)
    security.reset_limiters()

    with TestClient(app) as client:
        resp = client.post("/api/converse", json={
            "transcript": "How many homes are still pending today?",
            "engine_mode": "online",
        }).json()
        assert len(calls) == 2
        assert any(a["type"] == "show_today" for a in resp["actions"])
        # Hallucinated 99 was rejected; deterministic tool reply was kept instead!
        assert "99" not in resp["reply"]["text"]
        assert "निन्यानवे" not in resp["reply"]["speech"]


def test_glossary_normalization_replaces_spelled_anm_everywhere():
    normalized = normalize_glossary_reply({
        "text": "ANM ke paas ₹675 baaki hain.",
        "speech": "ए एन एम के पास छह सौ पचहत्तर रुपये बाकी हैं।",
    })
    assert normalized["text"] == "Supervisor ke paas ₹675 baaki hain."
    assert normalized["speech"] == "सुपरवाइज़र के पास छह सौ पचहत्तर रुपये बाकी हैं।"
    assert "ए एन एम" not in normalized["speech"]

    assert voice_cache.normalize_text("ANM ने मंज़ूर किया") == "सुपरवाइज़र ने मंज़ूर किया"
    assert voice_cache.normalize_text("ए एन एम के पास बाकी है") == "सुपरवाइज़र के पास बाकी है"
    assert voice_cache.normalize_text("ए.एन.एम. की मंज़ूरी") == "सुपरवाइज़र की मंज़ूरी"
