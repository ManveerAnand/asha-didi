import asyncio
import os
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.voice import cache, routes, sarvam


@pytest.fixture
def setup(tmp_path, monkeypatch):
    bundle = tmp_path / "bundled"
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(cache, "BUNDLED_DIR", bundle)
    monkeypatch.setenv("TTS_CACHE_DIR", str(runtime))
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    provider = AsyncMock(return_value=b"raw-wav")
    monkeypatch.setattr(sarvam, "synthesize", provider)
    app = FastAPI()
    app.include_router(routes.router)
    return app, bundle, runtime, provider


def tts(client, text="दीदी, बोलिए।", lang="hi-IN"):
    return client.post("/api/tts", json={"text": text, "lang": lang})


def test_bundled_wins_over_runtime_without_a_key(setup, monkeypatch):
    app, bundle, runtime, provider = setup
    monkeypatch.delenv("SARVAM_API_KEY")
    key = cache.cache_key("दीदी, बोलिए।", "hi-IN")
    cache.write_audio(bundle / f"{key}.mp3", b"bundled-mp3")
    cache.write_audio(runtime / f"{key}.wav", b"runtime-wav")
    with TestClient(app) as client:
        response = tts(client)
    assert response.headers["x-tts-cache"] == "bundled"
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.content == b"bundled-mp3"
    provider.assert_not_awaited()


@pytest.mark.parametrize(("ffmpeg", "expected_type", "expected_data"), [
    (None, "audio/wav", b"raw-wav"), ("ffmpeg", "audio/mpeg", b"converted-mp3"),
])
def test_miss_then_normalized_hit(setup, monkeypatch, ffmpeg, expected_type, expected_data):
    app, _, runtime, provider = setup
    monkeypatch.setattr(cache.shutil, "which", lambda _: ffmpeg)
    monkeypatch.setattr(cache, "convert_mp3", lambda *_: b"converted-mp3")
    with TestClient(app) as client:
        first = tts(client, "  दीदी,  BP  जाँचा। ")
        second = tts(client, "दीदी, बी पी जाँचा।")
    assert [response.headers["x-tts-cache"] for response in (first, second)] == ["miss", "hit"]
    for response in (first, second):
        assert response.status_code == 200
        assert response.headers["content-type"] == expected_type
        assert response.content == expected_data
    assert len(list(runtime.iterdir())) == 1
    provider.assert_awaited_once_with("test-key", "दीदी, बी पी जाँचा।", "hi-IN")


def test_hit_touches_mtime_before_500_file_lru_pruning(setup, monkeypatch):
    app, _, runtime, provider = setup
    runtime.mkdir()
    monkeypatch.setattr(cache, "runtime_format", lambda wav: (wav, ".wav"))
    files = []
    for index in range(cache.MAX_RUNTIME_FILES):
        path = runtime / f"{cache.cache_key(str(index), 'hi-IN')}.wav"
        path.write_bytes(b"wav")
        mtime = 1_000_000_000 + index * 1_000_000
        os.utime(path, ns=(mtime, mtime))
        files.append(path)
    with TestClient(app) as client:
        assert tts(client, "0").headers["x-tts-cache"] == "hit"
        assert tts(client, "new").headers["x-tts-cache"] == "miss"
    assert files[0].exists() and not files[1].exists()
    assert len(list(runtime.iterdir())) == 500
    provider.assert_awaited_once()


def test_concurrent_identical_misses_use_one_synthesis(setup, monkeypatch):
    app, _, _, provider = setup
    monkeypatch.setattr(cache, "runtime_format", lambda wav: (wav, ".wav"))

    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await asyncio.gather(tts(client), tts(client))

    responses = asyncio.run(exercise())
    assert sorted(response.headers["x-tts-cache"] for response in responses) == ["hit", "miss"]
    provider.assert_awaited_once()


def test_cache_identity_includes_language_and_provider_voice(monkeypatch):
    key = cache.cache_key("शुभ दिन", "hi-IN")
    assert cache.cache_key("शुभ दिन", "en-IN") != key
    monkeypatch.setattr(sarvam, "TTS_SPEAKER", "another-speaker")
    assert cache.cache_key("शुभ दिन", "hi-IN") != key
    monkeypatch.undo()
    monkeypatch.setattr(sarvam, "TTS_MODEL", "another-model")
    assert cache.cache_key("शुभ दिन", "hi-IN") != key
