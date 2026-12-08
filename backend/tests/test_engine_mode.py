"""Tests for local-first auto mode, explicit online/local engine_mode, and high abuse safety-net limits."""
import httpx
import pytest
from fastapi.testclient import TestClient

from app import security
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "engine.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY", "SARVAM_API_KEY_2"):
        monkeypatch.delenv(key, raising=False)
    security.reset_limiters()
    with TestClient(app) as api:
        yield api


def _mock_gemini(monkeypatch, calls_out):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            calls_out.append((str(url), kwargs.get("json")))
            body = {
                "candidates": [{
                    "content": {
                        "parts": [{
                            "functionCall": {
                                "name": "upsert_draft",
                                "args": {
                                    "fields": {
                                        "beneficiary_id": 6,
                                        "visit_type": "ANC",
                                        "pregnancy_month": 4,
                                        "services_given": ["bp_check", "ifa_tablets"],
                                        "symptoms": [],
                                    }
                                },
                            }
                        }]
                    }
                }]
            }
            return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.brain.agent.httpx.AsyncClient", FakeClient)


def test_auto_mode_is_local_first_for_structured_visit_and_followup_correction(client, monkeypatch):
    calls = []
    _mock_gemini(monkeypatch, calls)

    first = client.post("/api/converse", json={
        "transcript": "Lalita, chaar mahine, BP 130/85, iron ki goli di",
        "screen": "home",
        "engine_mode": "auto",
    }).json()
    assert first["brain"] == "rules"
    assert len(calls) == 0

    second = client.post("/api/converse", json={
        "session_id": first["session_id"],
        "transcript": "nahi, paanch mahine",
        "screen": "draft",
        "engine_mode": "auto",
    }).json()
    assert second["brain"] == "rules"
    assert len(calls) == 0

    third = client.post("/api/converse", json={
        "session_id": first["session_id"],
        "transcript": "haan likh do",
        "screen": "draft",
        "engine_mode": "auto",
    }).json()
    assert third["brain"] == "rules"
    assert any(a["type"] == "confirmed" for a in third["actions"])
    assert len(calls) == 0


def test_online_mode_exercises_llm_even_for_structured_visit(client, monkeypatch):
    calls = []
    _mock_gemini(monkeypatch, calls)

    resp = client.post("/api/converse", json={
        "transcript": "Lalita, chaar mahine, BP 130/85, iron ki goli di",
        "screen": "home",
        "engine_mode": "online",
    }).json()
    assert resp["brain"] == "gemini"
    assert len(calls) == 1


def test_local_mode_never_calls_llm_even_for_colloquial_speech(client, monkeypatch):
    calls = []
    _mock_gemini(monkeypatch, calls)

    resp = client.post("/api/converse", json={
        "transcript": "Are Sunita, Ramesh ji wali, uske pair phool se gaye aur sir phat raha tha. Saat mahine.",
        "screen": "home",
        "engine_mode": "local",
    }).json()
    assert resp["brain"] == "rules"
    assert len(calls) == 0


def test_default_rate_limits_are_high_abuse_safety_nets():
    assert security._BUCKET_LIMITS["/api/stt"][1] >= 100
    assert security._BUCKET_LIMITS["/api/tts"][1] >= 300
    assert security._BUCKET_LIMITS["/api/converse"][1] >= 200
