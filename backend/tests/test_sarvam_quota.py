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


def _make_wav_bytes(seconds: float = 2.0, rate: int = 16000) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


def test_five_sarvam_keys_strict_failover_to_slot_5(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "slot5.db"))
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "tts"))
    monkeypatch.setattr(cache, "BUNDLED_DIR", tmp_path / "bundled")
    for idx, env_name in enumerate(sarvam.KEY_ENV_VARS, start=1):
        monkeypatch.setenv(env_name, f"sarvam-slot-{idx}-secret")

    used_keys: list[str] = []

    async def fake_post(url, headers=None, **kwargs):
        key = (headers or {}).get("api-subscription-key")
        used_keys.append(key)
        if key != "sarvam-slot-5-secret":
            return _quota_response(402)
        return _ok_stt_response("ममता देवी तीन महीने")

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(side_effect=fake_post)
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with caplog.at_level(logging.INFO, logger="uvicorn.error"), TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["key_slots"]["sarvam"] == 5
        assert health["providers"]["sarvam_backup"] is True

        wav_2s = _make_wav_bytes(2.0)
        resp = client.post("/api/stt", files={"audio": ("visit.wav", wav_2s, "audio/wav")})
        assert resp.status_code == 200
        assert resp.json()["transcript"] == "ममता देवी तीन महीने"
        assert used_keys == [f"sarvam-slot-{i}-secret" for i in range(1, 6)]
        assert sarvam.active_key() == "sarvam-slot-5-secret"

        # Failover retries must NOT consume daily budget multiple times for 1 successful call.
        health_after = client.get("/api/health").json()
        assert health_after["usage"]["daily_budget"]["stt_used"] == 1
        assert "key_5" in health_after["usage"]["by_key"]
        assert health_after["usage"]["by_key"]["key_5"]["stt_seconds"] == pytest.approx(2.0, abs=0.05)

    # Confirm no raw key leaked anywhere in logs or /api/health.
    full_log = "\n".join(r.getMessage() for r in caplog.records)
    for i in range(1, 6):
        assert f"sarvam-slot-{i}-secret" not in full_log
        assert f"sarvam-slot-{i}-secret" not in str(health_after)


def test_slot_5_alone_works_for_sarvam_and_gemini(tmp_path, monkeypatch):
    from app.brain import llm

    monkeypatch.setenv("DB_PATH", str(tmp_path / "slot5-only.db"))
    for env_name in (*sarvam.KEY_ENV_VARS, *llm.GEMINI_KEY_ENV_VARS):
        monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setenv("SARVAM_API_KEY_5", "only-sarvam-5")
    monkeypatch.setenv("GEMINI_API_KEY_5", "only-gemini-5")

    assert sarvam.configured_keys() == ["only-sarvam-5"]
    assert sarvam.active_key() == "only-sarvam-5"
    assert sarvam.key_slot_label("only-sarvam-5") == "key_5"
    assert llm.configured_gemini_keys() == ["only-gemini-5"]
    assert list(llm.providers()) == [("gemini", "only-gemini-5"), ("sarvam", "only-sarvam-5")]

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["sarvam"] == "ok"
        assert health["key_slots"]["sarvam"] == 1
        assert health["providers"]["gemini"] is True
        assert health["key_slots"]["gemini"] == 1
        assert health["keys"]["gemini"] is True


def test_five_gemini_keys_priority_order_and_deduplication(monkeypatch):
    from app.brain import llm

    for env_name in sarvam.KEY_ENV_VARS:
        monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-1")
    monkeypatch.setenv("GEMINI_API_KEY_2", "gem-2")
    monkeypatch.setenv("GEMINI_API_KEY_3", "gem-3")
    monkeypatch.setenv("GEMINI_API_KEY_4", "gem-2")  # duplicate should be deduplicated
    monkeypatch.setenv("GEMINI_API_KEY_5", "gem-5")

    assert llm.configured_gemini_keys() == ["gem-1", "gem-2", "gem-3", "gem-5"]
    assert list(llm.providers()) == [
        ("gemini", "gem-1"),
        ("gemini", "gem-2"),
        ("gemini", "gem-3"),
        ("gemini", "gem-5"),
    ]


def test_usage_meter_tracks_stt_seconds_and_tts_chars_per_key_and_logs(tmp_path, monkeypatch, caplog):
    import base64

    monkeypatch.setenv("DB_PATH", str(tmp_path / "meter.db"))
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "tts"))
    monkeypatch.setattr(cache, "BUNDLED_DIR", tmp_path / "bundled")
    for env_name in sarvam.KEY_ENV_VARS:
        monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setenv("SARVAM_API_KEY", "meter-key-1")
    monkeypatch.setenv("SARVAM_API_KEY_2", "meter-key-2")

    fake_mp3 = b"ID3\x03\x00\x00\x00\x00\x00\x00fake-mp3-frame"
    exhaust_first = False

    async def fake_post(url, headers=None, **kwargs):
        key = (headers or {}).get("api-subscription-key")
        if exhaust_first and key == "meter-key-1":
            return _quota_response(402)
        if "speech-to-text" in url:
            return _ok_stt_response("ललिता देवी चार महीने")
        return httpx.Response(
            200,
            json={"audios": [base64.b64encode(fake_mp3).decode("ascii")]},
            request=httpx.Request("POST", url),
        )

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(side_effect=fake_post)
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with caplog.at_level(logging.INFO, logger="uvicorn.error"), TestClient(app) as client:
        # 1. STT on key_1 (3.0 s WAV)
        r1 = client.post("/api/stt", files={"audio": ("a.wav", _make_wav_bytes(3.0), "audio/wav")})
        assert r1.status_code == 200
        # 2. TTS miss on key_1 (text length N), then repeat TTS hits runtime cache (must NOT double count!)
        phrase1 = "जी, ललिता जी चार महीने की गर्भवती हैं।"
        r2 = client.post("/api/tts", json={"text": phrase1, "lang": "hi-IN"})
        assert r2.status_code == 200 and r2.headers["x-tts-cache"] == "miss"
        r2_cached = client.post("/api/tts", json={"text": phrase1, "lang": "hi-IN"})
        assert r2_cached.status_code == 200 and r2_cached.headers["x-tts-cache"] == "hit"

        # 3. Failover to key_2 for a second TTS miss
        exhaust_first = True
        phrase2 = "ममता जी का बीपी सामान्य है।"
        r3 = client.post("/api/tts", json={"text": phrase2, "lang": "hi-IN"})
        assert r3.status_code == 200

        health = client.get("/api/health").json()
        usage = health["usage"]
        assert usage["rates_inr"] == {"stt_per_min": 0.49, "tts_per_1k_chars": 2.0}
        assert usage["by_key"]["key_1"]["stt_calls"] == 1
        assert usage["by_key"]["key_1"]["stt_seconds"] == pytest.approx(3.0, abs=0.05)
        assert usage["by_key"]["key_1"]["tts_calls"] == 1
        assert usage["by_key"]["key_1"]["tts_chars"] == len(cache.normalize_text(phrase1))
        assert usage["by_key"]["key_2"]["tts_calls"] == 1
        assert usage["by_key"]["key_2"]["tts_chars"] == len(cache.normalize_text(phrase2))
        assert usage["totals"]["stt_seconds"] == pytest.approx(3.0, abs=0.05)
        assert usage["totals"]["tts_chars"] == len(cache.normalize_text(phrase1)) + len(cache.normalize_text(phrase2))
        assert usage["totals"]["estimated_inr"] > 0

    full_log = "\n".join(r.getMessage() for r in caplog.records)
    assert "Sarvam STT usage key=key_1" in full_log
    assert "Sarvam TTS usage key=key_1" in full_log
    assert "Sarvam TTS usage key=key_2" in full_log
    assert "meter-key-1" not in full_log and "meter-key-2" not in full_log
    assert "ललिता" not in full_log and "ममता" not in full_log


@pytest.mark.parametrize(
    "bad_text",
    ["", "   ", "...", "??!", "a", "क", "\ufffd\ufffd", "aaaaa", "हहहहह", "ला ला ला ला ला", "हम्म", "uh", "مرحبا", "日本語テスト"],
)
def test_garbled_transcript_rejected(bad_text):
    assert sarvam.is_garbled_transcript(bad_text) is True


@pytest.mark.parametrize(
    "good_text",
    ["हाँ", "नहीं", "जी", "ठीक है", "7", "140/90", "BP", "ललिता देवी, चार महीने, बीपी 130/85", "Ramesh wali Sunita"],
)
def test_valid_transcript_accepted(good_text):
    assert sarvam.is_garbled_transcript(good_text) is False


def test_stt_endpoint_returns_honest_garbled_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "garbled.db"))
    monkeypatch.setenv("SARVAM_API_KEY", "garble-key-1")

    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.post = AsyncMock(return_value=_ok_stt_response("ला ला ला ला ला"))
    monkeypatch.setattr(sarvam, "_http_client", lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/api/stt", files={"audio": ("noisy.wav", _make_wav_bytes(1.5), "audio/wav")})
        assert resp.status_code == 200
        body = resp.json()
        assert body["transcript"] == ""
        assert body["garbled"] is True
        assert "समझी नहीं" in body["speech"]


def test_bake_speech_redacts_all_5_provider_slots():
    from pathlib import Path
    import sys

    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    import bake_speech
    from app.brain import llm

    assert len(sarvam.KEY_ENV_VARS) == 5
    assert len(llm.GEMINI_KEY_ENV_VARS) == 5
    assert "SARVAM_API_KEY_5" in sarvam.KEY_ENV_VARS
    assert "GEMINI_API_KEY_5" in llm.GEMINI_KEY_ENV_VARS
    source = (scripts_dir / "bake_speech.py").read_text(encoding="utf-8")
    assert "*sarvam.KEY_ENV_VARS" in source and "*brain_llm.GEMINI_KEY_ENV_VARS" in source
    assert callable(bake_speech.demo_speech)
