import wave
import io

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.voice import stream


def test_sentences_split_on_hindi_and_latin_stops():
    assert stream.sentences("दीदी, लिख लिया। सेव करूँ? Haan.") == ["दीदी, लिख लिया।", "सेव करूँ?", "Haan."]


def test_wav_wraps_16k_pcm():
    with wave.open(io.BytesIO(stream.wav_bytes(b"\0\0" * 160))) as clip:
        assert (clip.getframerate(), clip.getnchannels(), clip.getnframes()) == (16000, 1, 160)


def test_stream_closes_without_key(monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    with TestClient(app) as client, client.websocket_connect("/api/voice/stream") as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()
    assert closed.value.code == 4503


def test_stream_caps_concurrent_connections_per_ip_and_total(monkeypatch):
    stream.reset_stream_slots()
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setenv("DUPLEX_MAX_PER_IP", "1")
    monkeypatch.setenv("DUPLEX_MAX_TOTAL", "2")

    # Pre-occupy 1 slot for 198.51.100.5 -> second connection from same IP must close 4429 immediately.
    assert stream.acquire_stream_slot("198.51.100.5") is True
    try:
        with TestClient(app) as client:
            with client.websocket_connect(
                "/api/voice/stream", headers={"X-Forwarded-For": "198.51.100.5"}
            ) as socket:
                with pytest.raises(WebSocketDisconnect) as closed:
                    socket.receive_text()
            assert closed.value.code == 4429

            # Fill the 2nd global slot with another IP -> 3rd distinct IP must also close 4429.
            assert stream.acquire_stream_slot("198.51.100.6") is True
            with client.websocket_connect(
                "/api/voice/stream", headers={"X-Forwarded-For": "198.51.100.7"}
            ) as socket:
                with pytest.raises(WebSocketDisconnect) as closed_total:
                    socket.receive_text()
            assert closed_total.value.code == 4429
    finally:
        stream.reset_stream_slots()


def test_silent_turn_sends_the_reply_but_no_speech(monkeypatch):
    import asyncio
    from app.voice import stream

    async def fake_converse(payload):
        return {"reply": {"text": "Theek hai.", "speech": "ठीक है।"}}

    monkeypatch.setattr(stream, "converse", fake_converse)
    monkeypatch.setattr(stream, "demo", None)
    sent, spoken = [], []

    class Client:
        async def send_text(self, text):
            sent.append(text)

    session = stream.Session(Client(), "key")

    async def start_speaking(text, turn_id):
        spoken.append(text)

    session.start_speaking = start_speaking
    request = {"session_id": None, "transcript": "haan", "screen": "home"}
    asyncio.run(session.turn({"type": "turn", "turn": 1, "silent": True, "request": request}))
    assert len(sent) == 1 and not spoken
    asyncio.run(session.turn({"type": "turn", "turn": 2, "request": request}))
    assert spoken == ["ठीक है।"]


# --- Live STT recovery: the phone must never be left in silence ---

import asyncio
import base64
import json
import logging
import queue
import time

FATAL = {"event": "error", "is_fatal": True, "code": "internal_error", "message": "upstream exploded"}


class FakeStt:
    """Stands in for Sarvam's realtime socket. `script` maps a count of audio frames (100 ms each) to events, emitted once reached."""

    def __init__(self, script=None):
        self.script, self.audio, self.events, self.closed = script or {}, [], queue.Queue(), False

    async def send(self, raw):
        if self.closed:
            raise ConnectionError("closed")
        self.audio.append(base64.b64decode(json.loads(raw)["audio"]))
        frames = sum(map(len, self.audio)) // len(FRAME)
        for after in [after for after in self.script if after <= frames]:
            for event in self.script.pop(after):
                self.events.put(event)

    def __aiter__(self):
        return self

    async def __anext__(self):
        while True:
            try:
                return json.dumps(self.events.get_nowait())
            except queue.Empty:
                if self.closed:
                    raise StopAsyncIteration
                await asyncio.sleep(0.005)

    async def close(self):
        self.closed = True


class FakeTts:
    close_code = None

    async def send(self, raw):
        pass

    async def close(self):
        pass


def run_stream(monkeypatch, sockets, frames, batch, *, pause=0.0, env=None):
    """Plays `frames` into /api/voice/stream; `sockets` are the STT sockets handed out in order (an Exception raises).

    `batch` holds the text the batch chain returns (empty list: every provider fails); it then records the PCM sizes sent."""
    stream.reset_stream_slots()
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    for name, value in (env or {}).items():
        monkeypatch.setenv(name, value)
    handed = list(sockets)

    async def connect(url, **kwargs):
        if "text-to-speech" in url:
            return FakeTts()
        item = handed.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    answer = batch.pop() if batch else None

    async def fake_batch(pcm):
        batch.append(len(pcm))
        return answer

    monkeypatch.setattr(stream.websockets, "connect", connect)
    monkeypatch.setattr(stream, "batch_transcribe", fake_batch)
    seen = []
    with TestClient(app) as client, client.websocket_connect("/api/voice/stream") as socket:
        assert json.loads(socket.receive_text())["type"] == "ready"
        for frame in frames:
            socket.send_bytes(frame)
            time.sleep(pause)
        try:
            while True:
                message = json.loads(socket.receive_text())
                seen.append(message)
                if message["type"] in ("final", "stt_failed"):
                    break
        except WebSocketDisconnect:
            pass
    return seen


FRAME = b"\x01\x00" * 1600  # 100 ms


def test_fatal_error_reconnects_and_replays_the_buffered_audio(monkeypatch, caplog):
    first = FakeStt({3: [FATAL]})
    second = FakeStt({3: [{"event": "transcript.final", "text": "namaste didi"}]})
    caplog.set_level(logging.WARNING, logger="uvicorn.error")
    seen = run_stream(monkeypatch, [first, second], [FRAME] * 3, [])
    assert seen[-1] == {"type": "final", "text": "namaste didi"}
    assert b"".join(second.audio) == FRAME * 3  # all of it came back in order
    assert "code=internal_error message=upstream exploded" in caplog.text


def test_failed_reconnect_falls_back_to_batch_transcription(monkeypatch):
    batch = ["dard hai"]
    seen = run_stream(monkeypatch, [FakeStt({2: [FATAL]}), OSError("sarvam down")], [FRAME] * 2, batch)
    assert seen[-1] == {"type": "final", "text": "dard hai"}
    assert batch == [len(FRAME) * 2]  # the whole unfinished utterance, nothing more


def test_when_everything_fails_the_phone_is_told_to_ask_again(monkeypatch):
    seen = run_stream(monkeypatch, [FakeStt({2: [FATAL]}), OSError("sarvam down")], [FRAME] * 2, [])
    assert seen[-1] == {"type": "stt_failed"}


def test_continuous_sound_past_the_cap_forces_a_final(monkeypatch):
    first = FakeStt({1: [{"event": "vad.speech_start"}]})
    second = FakeStt()
    batch = ["theek hai"]
    seen = run_stream(monkeypatch, [first, second], [FRAME] * 12, batch, pause=0.02,
                      env={"DUPLEX_MAX_UTTERANCE_SECONDS": "0.1"})
    assert seen[-1] == {"type": "final", "text": "theek hai"}
    assert first.closed and {"type": "vad", "speaking": False} in seen
    assert len(batch) == 1 and batch[0] >= len(FRAME) * 3


def test_batch_chain_goes_sarvam_then_gemini(monkeypatch):
    from app.voice import gemini, sarvam

    async def sarvam_down(*args, **kwargs):
        raise OSError("down")

    async def gemini_hears(audio, content_type, *args):
        assert audio[:4] == b"RIFF"
        return "बुखार है"

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(sarvam, "transcribe", sarvam_down)
    monkeypatch.setattr(gemini, "transcribe", gemini_hears)
    monkeypatch.setattr(gemini, "configured_gemini_keys", lambda: ["k"])
    assert asyncio.run(stream.batch_transcribe(FRAME)) == "बुखार है"
