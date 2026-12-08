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


def _ok_stt_response(transcript="सविता देवी का बीपी सामान्य है"):
    return httpx.Response(
        200,
        json={"transcript": transcript},
        request=httpx.Request("POST", "https://api.sarvam.ai/speech-to-text"),
    )


def _ok_tts_response():
    import base64
    wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00"
    return httpx.Response(
        200,
        json={"audios": [base64.b64encode(wav).decode("ascii")]},
        request=httpx.Request("POST", "https://api.sarvam.ai/text-to-speech"),
    )


def test_multikey_sticks_to_primary_and_never_touches_backup_when_healthy(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "mk-healthy.db"))
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "tts"))
    monkeypatch.setenv("SARVAM_API_KEY", "primary-key-aaa")
    monkeypatch.setenv("SARVAM_API_KEY_2", "backup-key-bbb")

    used_keys = []

    async def fake_post(url, headers=None, **kwargs):
        used_keys.append((headers or {}).get("api-subscription-key"))
        return _ok_stt_response() if "speech-to-text" in url else _ok_tts_response()

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(side_effect=fake_post)
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["sarvam"] == "ok"
        assert health["providers"]["sarvam_backup"] is True

        for _ in range(3):
            resp = client.post("/api/stt", files={"audio": ("a.webm", b"abc", "audio/webm")})
            assert resp.status_code == 200

    assert used_keys == ["primary-key-aaa", "primary-key-aaa", "primary-key-aaa"]
    assert "backup-key-bbb" not in used_keys
    assert sarvam.active_key() == "primary-key-aaa"


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(500, text="internal server error", request=httpx.Request("POST", "https://api.sarvam.ai/speech-to-text")),
        httpx.Response(502, text="bad gateway", request=httpx.Request("POST", "https://api.sarvam.ai/speech-to-text")),
        httpx.Response(503, text="service unavailable", request=httpx.Request("POST", "https://api.sarvam.ai/speech-to-text")),
        httpx.Response(429, text='{"error":{"code":"rate_limit_exceeded","message":"Too many requests; rate quota exceeded"}}', request=httpx.Request("POST", "https://api.sarvam.ai/speech-to-text")),
        httpx.TimeoutException("read timeout"),
    ],
)
def test_multikey_never_fails_over_on_transient_errors_or_rate_limits(tmp_path, monkeypatch, failure):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "mk-transient.db"))
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "tts"))
    monkeypatch.setenv("SARVAM_API_KEY", "primary-key-aaa")
    monkeypatch.setenv("SARVAM_API_KEY_2", "backup-key-bbb")

    used_keys = []

    async def fake_post(url, headers=None, **kwargs):
        used_keys.append((headers or {}).get("api-subscription-key"))
        if isinstance(failure, Exception):
            raise failure
        return failure

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(side_effect=fake_post)
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with TestClient(app) as client:
        stt = client.post("/api/stt", files={"audio": ("a.webm", b"abc", "audio/webm")})
        assert stt.status_code == 502
        tts = client.post("/api/tts", json={"text": "अनोखा परीक्षण वाक्य जो बेक नहीं है।", "lang": "hi-IN"})
        assert tts.status_code == 502
        assert client.get("/api/health").json()["sarvam"] == "ok"

    # Backup key MUST NEVER be touched on 5xx, timeouts, or 429 rate limits.
    assert used_keys == ["primary-key-aaa", "primary-key-aaa"]
    assert "backup-key-bbb" not in used_keys
    assert sarvam.active_key() == "primary-key-aaa"


def test_multikey_fails_over_only_on_confirmed_out_of_credits_and_stays_on_backup(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "mk-failover.db"))
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "tts"))
    monkeypatch.setenv("SARVAM_API_KEY", "primary-key-aaa")
    monkeypatch.setenv("SARVAM_API_KEY_2", "backup-key-bbb")

    used_keys = []
    backup_exhausted = False

    async def fake_post(url, headers=None, **kwargs):
        key = (headers or {}).get("api-subscription-key")
        used_keys.append(key)
        if key == "primary-key-aaa":
            return _quota_response(402)
        if backup_exhausted:
            return _quota_response(402)
        return _ok_stt_response("सुनीता देवी का बीपी सामान्य है")

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(side_effect=fake_post)
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"), TestClient(app) as client:
        # 1. Primary returns 402 -> same request seamlessly succeeds on backup key #2.
        first = client.post("/api/stt", files={"audio": ("a.webm", b"abc", "audio/webm")})
        assert first.status_code == 200
        assert first.json()["transcript"] == "सुनीता देवी का बीपी सामान्य है"
        assert used_keys == ["primary-key-aaa", "backup-key-bbb"]
        assert client.get("/api/health").json()["sarvam"] == "ok"
        assert sarvam.active_key() == "backup-key-bbb"

        # 2. Subsequent call goes directly to backup key #2 without retrying exhausted key #1.
        second = client.post("/api/stt", files={"audio": ("b.webm", b"def", "audio/webm")})
        assert second.status_code == 200
        assert used_keys == ["primary-key-aaa", "backup-key-bbb", "backup-key-bbb"]

        # 3. Once backup key #2 ALSO returns 402 -> all keys exhausted, health flips to no_credits.
        backup_exhausted = True
        third = client.post("/api/stt", files={"audio": ("c.webm", b"ghi", "audio/webm")})
        assert third.status_code == 402
        assert third.json()["code"] == "no_credits"
        assert client.get("/api/health").json()["sarvam"] == "no_credits"

        # 4. Further calls fail fast with 0 outbound HTTP calls.
        fourth = client.post("/api/stt", files={"audio": ("d.webm", b"jkl", "audio/webm")})
        assert fourth.status_code == 402
        assert len(used_keys) == 4

    # Logs must never leak either raw key.
    full_log = "\n".join(r.getMessage() for r in caplog.records)
    assert "primary-key-aaa" not in full_log
    assert "backup-key-bbb" not in full_log
    assert "failing over to backup key #2" in full_log


def test_llm_providers_only_exposes_single_active_sarvam_key(monkeypatch):
    from app.brain import llm

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY_2", raising=False)
    monkeypatch.setenv("SARVAM_API_KEY", "primary-key-aaa")
    monkeypatch.setenv("SARVAM_API_KEY_2", "backup-key-bbb")

    names_and_keys = list(llm.providers())
    assert names_and_keys == [("sarvam", "primary-key-aaa")]

    sarvam.mark_no_credits("primary-key-aaa", "confirmed 402")
    names_and_keys = list(llm.providers())
    assert names_and_keys == [("sarvam", "backup-key-bbb")]


def test_no_credits_latch_auto_recovers_after_ttl(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "ttl.db"))
    monkeypatch.setenv("SARVAM_API_KEY", "primary-key-ttl")
    monkeypatch.setenv("SARVAM_NO_CREDITS_TTL_SECONDS", "300")

    now = [1000.0]
    monkeypatch.setattr(sarvam.time, "monotonic", lambda: now[0])

    sarvam.mark_no_credits("primary-key-ttl", "HTTP 402")
    assert sarvam.sarvam_status() == "no_credits"
    assert sarvam.active_key() is None

    # Before 5 minutes: still in cooldown.
    now[0] = 1299.0
    assert sarvam.sarvam_status() == "no_credits"

    # After 5 minutes: automatically recovers without server restart.
    now[0] = 1301.0
    assert sarvam.sarvam_status() == "ok"
    assert sarvam.active_key() == "primary-key-ttl"


def test_429_never_latches_even_if_body_mentions_insufficient_quota():
    assert sarvam.is_quota_response(429, '{"error":{"code":"insufficient_quota","message":"rate limit"}}') is False
    assert sarvam.is_quota_response(402, '{"error":"no credits"}') is True


def test_daily_sarvam_budget_soft_degrades_without_touching_backup_key(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "budget.db"))
    monkeypatch.setenv("SARVAM_API_KEY", "primary-key-aaa")
    monkeypatch.setenv("SARVAM_API_KEY_2", "backup-key-bbb")
    monkeypatch.setenv("SARVAM_DAILY_STT_LIMIT", "1")

    used_keys = []

    async def fake_post(url, headers=None, **kwargs):
        used_keys.append((headers or {}).get("api-subscription-key"))
        return _ok_stt_response()

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(side_effect=fake_post)
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with TestClient(app) as client:
        first = client.post("/api/stt", files={"audio": ("a.webm", b"abc", "audio/webm")})
        assert first.status_code == 200
        second = client.post("/api/stt", files={"audio": ("b.webm", b"def", "audio/webm")})
        assert second.status_code == 402
        assert second.json()["code"] == "daily_budget"

    assert used_keys == ["primary-key-aaa"]
    assert sarvam.active_key() == "primary-key-aaa"


def test_tts_requests_native_mp3_and_skips_ffmpeg(tmp_path, monkeypatch):
    import base64
    monkeypatch.setenv("DB_PATH", str(tmp_path / "mp3.db"))
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "tts"))
    monkeypatch.setattr(cache, "BUNDLED_DIR", tmp_path / "bundled")
    monkeypatch.setenv("SARVAM_API_KEY", "primary-key-mp3")
    monkeypatch.setattr(cache.shutil, "which", lambda _: None)  # no ffmpeg in container

    sent_payloads = []
    fake_mp3 = b"ID3\x03\x00\x00\x00\x00\x00\x00fake-mp3-frame"

    async def fake_post(url, json=None, **kwargs):
        sent_payloads.append(json)
        return httpx.Response(
            200,
            json={"audios": [base64.b64encode(fake_mp3).decode("ascii")]},
            request=httpx.Request("POST", url),
        )

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(side_effect=fake_post)
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/api/tts", json={"text": "नया एमपीथ्री परीक्षण।", "lang": "hi-IN"})
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "audio/mpeg"
        assert resp.content == fake_mp3
    assert sent_payloads[0]["output_audio_codec"] == "mp3"
