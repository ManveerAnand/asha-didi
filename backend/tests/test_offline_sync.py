from base64 import b64encode
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import offline
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(app) as test_client:
        yield test_client


def visit(client_id, **overrides):
    return {
        "client_id": client_id, "recorded_at": datetime.now().isoformat(),
        "fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 4, "symptoms": [],
                   "services_given": ["bp_check"], "readings": {"bp_sys": 150, "bp_dia": 100}, "other": ["dizziness"]},
        "transcript": "Lalita chaar mahine BP 150/100 chakkar", **overrides,
    }


def test_confirmed_offline_visit_keeps_fields_readings_and_is_idempotent(client):
    first = client.post("/api/visits/offline", json=visit("off-1"))
    assert first.status_code == 200, first.text
    saved = first.json()["visit"]
    assert saved["household_id"] == 6 and saved["transcript"] == "Lalita chaar mahine BP 150/100 chakkar"
    assert saved["readings"] == {"bp_sys": 150, "bp_dia": 100} and saved["other"] == ["dizziness"]
    assert "high_bp" in saved["symptoms"]  # implied by the reading, so danger rules see it
    assert client.post("/api/visits/offline", json=visit("off-1")).json() == first.json()


def test_server_transcript_replaces_the_phone_one_but_not_confirmed_fields(client, monkeypatch):
    async def transcribe(key, audio, filename, kind):
        assert audio == b"voice" and filename == "offline.webm" and kind == "audio/webm"
        return "Lalita chaar mahine sir dard"

    monkeypatch.setenv("SARVAM_API_KEY", "test")
    monkeypatch.setattr(offline.sarvam, "transcribe", transcribe)
    response = client.post("/api/visits/offline", json=visit(
        "off-2", audio=b64encode(b"voice").decode(), audio_type="audio/webm;codecs=opus"))
    saved = response.json()["visit"]
    assert saved["transcript"] == "Lalita chaar mahine sir dard"
    assert "headache" not in saved["symptoms"] and saved["services_given"] == ["bp_check"]


def test_unconfirmed_visit_is_read_from_the_transcript_for_the_chosen_household(client):
    response = client.post("/api/visits/offline", json=visit(
        "off-3", confirmed=False, transcript="chaar mahine, sir dard aur sujan, iron ki goli di",
        fields={"beneficiary_id": 6}))
    saved = response.json()["visit"]
    assert saved["visit_type"] == "ANC" and saved["pregnancy_month"] == 4
    assert saved["symptoms"] == ["headache", "swelling"] and saved["services_given"] == ["ifa_tablets"]


def test_unconfirmed_visit_without_words_uses_the_household_category(client):
    response = client.post("/api/visits/offline", json=visit("off-4", confirmed=False, transcript="", fields={"beneficiary_id": 3}))
    assert response.status_code == 200, response.text
    assert response.json()["visit"]["visit_type"] == "HBNC"


def test_bad_audio_is_rejected(client, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test")
    assert client.post("/api/visits/offline", json=visit("off-5", audio="not base64!")).status_code == 422


def test_unconfirmed_audio_visit_is_preserved_with_503_when_sarvam_unavailable(client, monkeypatch):
    # Sarvam unavailable (out of credits or missing key): MUST return 503 and NOT confirm an empty visit!
    payload = visit(
        "off-audio-preserve",
        confirmed=False,
        transcript="",
        fields={"beneficiary_id": 6},
        audio=b64encode(b"fake-recorded-speech").decode(),
        audio_type="audio/webm",
    )
    first = client.post("/api/visits/offline", json=payload)
    assert first.status_code == 503
    assert first.json()["code"] == "pending_transcription"
    # Verify nothing was saved yet for this client_id.
    assert not any(
        v.get("client_id") == "off-audio-preserve"
        for v in client.get("/api/households/6").json()["recent_visits"]
    )

    # Once Sarvam recovers, retrying the same client_id transcribes and confirms all symptoms cleanly!
    async def transcribe(key, audio, filename, kind):
        return "chaar mahine, sir dard aur sujan, iron ki goli di"

    monkeypatch.setenv("SARVAM_API_KEY", "recovered-key")
    monkeypatch.setattr(offline.sarvam, "transcribe", transcribe)
    second = client.post("/api/visits/offline", json=payload)
    assert second.status_code == 200, second.text
    saved = second.json()["visit"]
    assert saved["household_id"] == 6
    assert saved["symptoms"] == ["headache", "swelling"]
    assert saved["services_given"] == ["ifa_tablets"]
