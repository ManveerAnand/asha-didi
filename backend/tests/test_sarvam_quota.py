"""Tests for Sarvam out-of-credits / quota detection, single warning, and graceful degradation."""
import logging
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.voice import cache, sarvam


@pytest.fixture(autouse=True)
def reset_sarvam_state():
    sarvam.reset_status()
    yield
    sarvam.reset_status()


def _quota_response(status_code=402, body='{"error":{"code":"insufficient_quota_error","message":"No credits available"}}'):
    return httpx.Response(status_code, text=body, request=httpx.Request("POST", "https://api.sarvam.ai/text-to-speech"))


def test_tts_quota_error_degrades_once_updates_health_and_keeps_bundled(tmp_path, monkeypatch, caplog):
    bundle = tmp_path / "bundled"
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(cache, "BUNDLED_DIR", bundle)
    monkeypatch.setenv("TTS_CACHE_DIR", str(runtime))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "quota.db"))
    monkeypatch.setenv("SARVAM_API_KEY", "secret-sarvam-key-12345")

    baked_text = "जी, बोलिए।"
    baked_key = cache.cache_key(baked_text, "hi-IN")
    cache.write_audio(bundle / f"{baked_key}.mp3", b"ID3-baked-mp3")

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(return_value=_quota_response(402))
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"), TestClient(app) as client:
        assert client.get("/api/health").json()["sarvam"] == "ok"

        # 1. Unbaked text triggers Sarvam once -> 402 typed error, degrades for the process.
        first = client.post("/api/tts", json={"text": "नया वाक्य जो बेक नहीं है।", "lang": "hi-IN"})
        assert first.status_code == 402
        assert first.json()["code"] == "no_credits"
        assert fake_client.post.await_count == 1

        # 2. /api/health reports "no_credits" and NEVER leaks the key.
        health = client.get("/api/health").json()
        assert health["sarvam"] == "no_credits"
        assert health["keys"]["sarvam"] is False
        assert "secret-sarvam-key" not in str(health)

        # 3. Second unbaked TTS and STT fail fast with 402 WITHOUT hitting Sarvam HTTP again.
        second = client.post("/api/tts", json={"text": "एक और नया वाक्य।", "lang": "hi-IN"})
        assert second.status_code == 402
        stt = client.post("/api/stt", files={"audio": ("clip.webm", b"fake-audio", "audio/webm")})
        assert stt.status_code == 402
        assert stt.json()["code"] == "no_credits"
        assert fake_client.post.await_count == 1

        # 4. Bundled clips STILL work even when Sarvam has no credits!
        bundled = client.post("/api/tts", json={"text": baked_text, "lang": "hi-IN"})
        assert bundled.status_code == 200
        assert bundled.headers["x-tts-cache"] == "bundled"
        assert bundled.content == b"ID3-baked-mp3"

        # 5. /api/tts/bundled lists baked hashes.
        idx = client.get("/api/tts/bundled").json()
        assert baked_key in idx["keys"]

        # 6. Duplex WebSocket closes cleanly with 4402 without opening upstream Sarvam WS.
        with client.websocket_connect("/api/voice/stream") as ws:
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_text()
        assert closed.value.code == 4402

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and "credits" in r.getMessage().lower()]
    assert len(warnings) == 1
    assert "secret-sarvam-key" not in warnings[0]


@pytest.mark.parametrize("status_code", [401, 403])
def test_stt_auth_error_marks_no_credits(tmp_path, monkeypatch, status_code):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("SARVAM_API_KEY", "bad-key-999")

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(return_value=_quota_response(status_code, '{"error":"unauthorized"}'))
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/api/stt", files={"audio": ("a.webm", b"abc", "audio/webm")})
        assert resp.status_code == 402
        assert client.get("/api/health").json()["sarvam"] == "no_credits"
