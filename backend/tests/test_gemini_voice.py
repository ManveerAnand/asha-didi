import asyncio
import base64
import io
import json
import time
import wave
from array import array
from unittest.mock import AsyncMock

import httpx
import pytest
import websockets
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app as main_app
from app.voice import cache, gemini, routes, sarvam

TEXT = "ममता देवी का बी पी 150/95 है। आज अस्पताल नहीं जाना?"
QUIET = array("h", [300, -300] * 2400).tobytes()


class FakeLive:
    """One Live socket: answers each read_aloud turn with audio and a transcription."""

    def __init__(self, heard=None, hang=False, error=None, paced=False):
        self.heard, self.hang, self.error, self.paced = heard, hang, error, paced
        self.sent, self.close_code, self.queue = [], None, []

    async def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        if "setup" in message:
            self.queue.append({"setupComplete": {}})
            return
        if self.error:
            raise self.error
        text = message["realtimeInput"]["text"].removeprefix("<read_aloud>").removesuffix("</read_aloud>")
        self.queue += [
            {"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": base64.b64encode(QUIET).decode()}}]}}},
            {"serverContent": {"outputTranscription": {"text": text if self.heard is None else self.heard}}},
            {"serverContent": {"generationComplete": True}} if self.paced else {},
            {"serverContent": {"turnComplete": True}},
        ]

    async def recv(self):
        if self.queue and (not self.hang or "setupComplete" in self.queue[0]):
            return json.dumps(self.queue.pop(0), ensure_ascii=False).encode()
        await asyncio.sleep(60)

    async def close(self):
        self.close_code = 1000


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "BUNDLED_DIR", tmp_path / "bundled")
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(cache.shutil, "which", lambda _: None)  # keep WAV, like a host without ffmpeg
    monkeypatch.delenv("TTS_PROVIDERS", raising=False)
    for name in (*sarvam.KEY_ENV_VARS, "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4",
                 "GEMINI_API_KEY_5"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-1")
    sarvam.reset_status()
    bulbul = AsyncMock(return_value=b"ID3bulbul")
    monkeypatch.setattr(sarvam, "synthesize", bulbul)
    sockets, opened = [FakeLive()], []

    async def connect(key):
        opened.append(key)
        return sockets[min(len(opened), len(sockets)) - 1]

    monkeypatch.setattr(gemini, "_connect", connect)
    stt_hears(monkeypatch, "")  # the second opinion on a clip hears nothing unless a test says otherwise
    app = FastAPI()
    app.include_router(routes.router)
    return app, bulbul, sockets, opened


def stt_hears(monkeypatch, heard):
    posts = []

    async def post(url, headers=None, json=None):
        posts.append((url, headers["x-goog-api-key"], json))
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"candidates": [{"content": {"parts": [{"text": heard}]}}]})

    client_double = AsyncMock()
    client_double.post = post
    monkeypatch.setattr(sarvam, "_http_client", lambda: client_double)
    return posts


def tts(client, text=TEXT, **extra):
    return client.post("/api/tts", json={"text": text, "lang": "hi-IN", **extra})


def test_provider_order_comes_from_env_and_shows_in_health(monkeypatch):
    for value, order in (
        (None, ["cache", "sarvam", "gemini_live", "clips"]),
        ("cache,gemini_live,sarvam,clips", ["cache", "gemini_live", "sarvam", "clips"]),
        ("cache,clips", ["cache", "clips"]),
        ("typo", ["cache", "sarvam", "gemini_live", "clips"]),
    ):
        if value is None:
            monkeypatch.delenv("TTS_PROVIDERS", raising=False)
        else:
            monkeypatch.setenv("TTS_PROVIDERS", value)
        assert routes.provider_order() == order
        with TestClient(main_app) as client:
            health = client.get("/api/health").json()
        assert health["tts_providers"] == order
        assert health["usage"]["gemini_live"]["calls"] == 0


def test_default_order_keeps_bulbul_first(setup):
    app, bulbul, _, opened = setup
    with TestClient(app) as client:
        assert tts(client).content == b"ID3bulbul"
    bulbul.assert_awaited_once()
    assert opened == []


def test_saving_mode_reads_with_gemini_on_one_warm_socket(setup, monkeypatch):
    app, bulbul, sockets, opened = setup
    monkeypatch.setenv("TTS_PROVIDERS", "cache,gemini_live,sarvam,clips")
    with TestClient(app) as client:
        first, again, other = tts(client), tts(client), tts(client, "नमस्ते दीदी।")
    assert [r.headers["x-tts-cache"] for r in (first, again, other)] == ["miss", "miss", "miss"]  # Auto never replays
    assert first.content == again.content and opened == ["gem-1"]  # one warm socket for both sentences
    assert [m["realtimeInput"]["text"] for m in sockets[0].sent if "realtimeInput" in m][0] == \
        f"<read_aloud>{cache.normalize_text(TEXT)}</read_aloud>"
    with wave.open(io.BytesIO(first.content)) as clip:
        samples = array("h", clip.readframes(clip.getnframes()))
        assert clip.getframerate() == 24000
    assert abs(max(samples) - gemini.TARGET_RMS) < 2  # quiet input raised to the Bulbul level
    assert gemini.usage()["calls"] == 3 and gemini.usage()["seconds"] == 0.6
    bulbul.assert_not_awaited()


@pytest.mark.parametrize("fault", [
    {"heard": "ममता देवी का बी पी 140/95 है। आज अस्पताल नहीं जाना?"},
    {"heard": "ममता देवी का बी पी 150/95 है। आज अस्पताल जाना?"},
    {"heard": ""},
    {"hang": True},
    {"error": ValueError("boom")},
])
def test_wrong_or_late_audio_is_discarded_for_the_next_provider(setup, monkeypatch, fault):
    app, bulbul, sockets, _ = setup
    monkeypatch.setenv("TTS_PROVIDERS", "cache,gemini_live,sarvam,clips")
    monkeypatch.setattr(gemini, "FIRST_AUDIO_SECONDS", 0.2)
    sockets[0] = FakeLive(**fault)
    with TestClient(app) as client:
        assert tts(client).content == b"ID3bulbul"
    bulbul.assert_awaited_once()
    assert sockets[0].close_code == 1000


def test_gemini_engine_never_calls_sarvam_even_when_it_fails(setup):
    app, bulbul, sockets, _ = setup
    sockets[0] = FakeLive(heard="कुछ और ही")
    with TestClient(app) as client:
        response = tts(client, engine="gemini")
    assert response.status_code == 502  # the phone falls back to its baked clips
    bulbul.assert_not_awaited()
    assert gemini.usage()["rejected"] == 1


def test_quota_moves_to_the_next_key_then_silently_to_the_next_provider(setup, monkeypatch):
    app, bulbul, sockets, opened = setup
    monkeypatch.setenv("TTS_PROVIDERS", "cache,gemini_live,sarvam,clips")
    monkeypatch.setenv("GEMINI_API_KEY_2", "gem-2")
    quota = websockets.ConnectionClosedError(
        websockets.frames.Close(1011, "You exceeded your current quota"), None)
    sockets[:] = [FakeLive(error=quota), FakeLive(error=quota)]
    with TestClient(app) as client:
        assert tts(client).content == b"ID3bulbul"
        assert tts(client, "दूसरा वाक्य।").content == b"ID3bulbul"
    assert opened == ["gem-1", "gem-2"]  # both keys cool down, so the second sentence skips Gemini


def test_dropped_warm_socket_reconnects_once(setup):
    app, _, sockets, opened = setup
    sockets.append(FakeLive())
    with TestClient(app) as client:
        assert tts(client, engine="gemini").status_code == 200
        sockets[0].error = websockets.ConnectionClosedError(None, None)
        assert tts(client, "नमस्ते दीदी।", engine="gemini").status_code == 200
    assert len(opened) == 2


def test_a_gemini_clip_is_only_replayed_in_gemini_mode(setup):
    app, bulbul, _, _ = setup
    with TestClient(app) as client:
        made = tts(client, engine="gemini")
        auto, auto_again = tts(client), tts(client)
        replayed = tts(client, engine="gemini")
        tts(client, "नमस्ते दीदी।")
        borrowed = tts(client, "नमस्ते दीदी।", engine="gemini")
    seen = [(r.headers["x-tts-cache"], r.headers["x-tts-voice"]) for r in (made, auto, auto_again, replayed, borrowed)]
    assert seen == [("miss", "gemini"), ("miss", "bulbul"), ("hit", "bulbul"), ("hit", "gemini"), ("hit", "bulbul")]
    assert auto.content == auto_again.content == b"ID3bulbul" and replayed.content == made.content
    assert gemini.usage()["calls"] == 1 and bulbul.await_count == 2


def test_finishes_before_the_playback_paced_turn_end(setup):
    app, _, sockets, opened = setup
    sockets[:] = [FakeLive(paced=True), FakeLive(paced=True)]
    with TestClient(app) as client:
        assert tts(client, engine="gemini").status_code == 200
        assert [m for m in sockets[0].queue if m] == [{"serverContent": {"turnComplete": True}}]  # not waited for
        # Still "playing": the next sentence gets a fresh socket instead of interrupting this one.
        assert tts(client, "नमस्ते दीदी।", engine="gemini").status_code == 200
        assert len(opened) == 2
        for session in gemini._sessions.values():
            session["free_at"] = 0.0
        # Playback time over: the warm socket is reused and its late turnComplete is skipped.
        assert tts(client, "ठीक है दीदी।", engine="gemini").status_code == 200
    assert len(opened) == 2 and gemini.usage()["rejected"] == 0


@pytest.mark.parametrize("cut_short", ["ममता देवी", ""])
def test_a_cut_off_live_transcript_is_checked_against_the_audio(setup, monkeypatch, cut_short):
    app, _, sockets, _ = setup
    sockets[0] = FakeLive(heard=cut_short, paced=True)
    monkeypatch.setattr(gemini, "LATE_TRANSCRIPT_SECONDS", 0.1)
    sockets[0].hang, queue_recv = False, sockets[0].recv

    async def recv():  # turnComplete only comes when playback would end
        if sockets[0].queue and "turnComplete" in sockets[0].queue[0].get("serverContent", {}):
            await asyncio.sleep(60)
        return await queue_recv()

    sockets[0].recv = recv
    posts = stt_hears(monkeypatch, TEXT)
    with TestClient(app) as client:
        response = tts(client, engine="gemini")
    assert response.status_code == 200 and gemini.usage()["rejected"] == 0
    assert posts[0][2]["contents"][0]["parts"][1]["text"] == gemini.CHECK_PROMPT


def test_a_new_line_streams_as_pcm_and_is_cached_only_after_the_check(setup, monkeypatch):
    app, bulbul, sockets, _ = setup
    with TestClient(app) as client:
        streamed = tts(client, engine="gemini", stream=True)
        for _ in range(100):  # the clip is saved just after the last audio goes out
            if list(cache.runtime_dir().glob("*.wav")):
                break
            time.sleep(0.02)
        replayed = tts(client, engine="gemini", stream=True)
    assert streamed.headers["content-type"].startswith("audio/pcm")
    assert streamed.headers["x-tts-cache"] == "stream" and streamed.headers["x-tts-keep"] == "no"
    samples = array("h", streamed.content)
    assert len(streamed.content) == len(QUIET) and max(samples) == round(300 * gemini.STREAM_GAIN)
    assert (replayed.headers["x-tts-cache"], replayed.headers["x-tts-voice"]) == ("hit", "gemini")
    bulbul.assert_not_awaited()


def test_a_stream_that_fails_the_check_is_heard_once_and_never_cached(setup):
    app, _, sockets, _ = setup
    wrong_ending = TEXT.replace("नहीं जाना", "जाना")
    sockets[:] = [FakeLive(heard=wrong_ending), FakeLive(heard=wrong_ending)]
    with TestClient(app) as client:
        first = tts(client, engine="gemini", stream=True)
        second = tts(client, engine="gemini", stream=True)
    assert first.status_code == 200 and second.headers["x-tts-cache"] == "stream"
    assert gemini.usage()["rejected"] == 2


@pytest.mark.parametrize("fault", [{"heard": "कृपया वह पाठ फिर से प्रदान करें"}, {"error": ValueError("boom")}])
def test_a_stream_that_starts_wrong_sends_no_audio(setup, fault):
    app, bulbul, sockets, _ = setup
    sockets[0] = FakeLive(**fault)
    with TestClient(app) as client:
        assert tts(client, engine="gemini", stream=True).status_code == 502
    bulbul.assert_not_awaited()


@pytest.mark.parametrize(("wanted", "heard", "same"), [
    ("बीपी 150/95 है", "बी पी एक सौ पचास बटे पंचानवे है", True),
    ("बी पी 150/95 है", "बी पी एक सौ पचास बटे पंचानवे है।", True),
    ("बीपी एक सौ बीस बाय अस्सी आया", "बीपी 120/80 आया", True),
    ("बीपी एक सौ बीस बाय अस्सी आया", "बीपी 120/90 आया", False),
    ("₹1,350 आपका हिसाब", "एक हज़ार तीन सौ पचास रुपये आपका हिसाब", True),
    ("सुपरवाइज़र को फ़ोन कीजिए, उन्हें बताइए", "सुपरवाइजर को फोन कीजिए उन्हें बताइए", True),
    ("बच्चा सत्रह दिन का है और ठीक है", "बच्चा सत्तर दिन का है और ठीक है", False),
    ("आज ही अस्पताल ले जाइए, देर मत कीजिए", "आज ही अस्पताल ले जाइए, देर कीजिए", False),
    ("लड़का ठीक है और दूध पी रहा है", "लड़की ठीक है और दूध पी रहा है", False),
])
def test_transcript_check(wanted, heard, same):
    assert gemini.matches(wanted, heard) is same


def test_gemini_stt_uses_no_sarvam_and_offline_sync_follows_the_mode(setup, monkeypatch):
    app, _, _, _ = setup
    posts = stt_hears(monkeypatch, "ममता तीन महीने")
    saaras = AsyncMock(side_effect=AssertionError("Sarvam STT called in Gemini mode"))
    monkeypatch.setattr(sarvam, "transcribe", saaras)
    monkeypatch.delenv("SARVAM_API_KEY")
    with TestClient(app) as client:
        response = client.post("/api/stt", files={"audio": ("v.webm", b"opus", "audio/webm;codecs=opus")},
                               data={"engine": "gemini"})
        keyless = client.post("/api/stt", files={"audio": ("v.webm", b"opus", "audio/webm")})
    assert response.json() == {"transcript": "ममता तीन महीने"} and keyless.status_code == 503
    assert posts[0][2]["contents"][0]["parts"][0]["inlineData"]["mimeType"] == "audio/webm"

    from app.offline import OfflineVisit, server_transcript
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test")
    visit = OfflineVisit(client_id="c1", recorded_at="2026-12-10T10:00:00", fields={}, engine_mode="gemini",
                         audio=base64.b64encode(b"opus").decode())
    assert asyncio.run(server_transcript(visit)) == "ममता तीन महीने"
    saaras.assert_not_awaited()


def test_a_slow_check_does_not_hold_up_the_next_sentence(setup, monkeypatch):
    sockets = setup[2]
    sockets[0].heard = "ममता"  # Live's own transcript is cut short, so the audio check runs

    async def run():
        release = asyncio.Event()

        async def slow_check(audio, content_type, prompt):
            await release.wait()
            return TEXT

        monkeypatch.setattr(gemini, "transcribe", slow_check)
        first = asyncio.create_task(gemini.speak(TEXT))
        await asyncio.sleep(0.05)
        done = asyncio.Event()
        second = asyncio.create_task(gemini.speak(TEXT, lambda piece: piece is None and done.set()))
        await asyncio.wait_for(done.wait(), 1)  # its audio is out while the first is still being checked
        release.set()
        await asyncio.gather(first, second, return_exceptions=True)

    asyncio.run(run())
