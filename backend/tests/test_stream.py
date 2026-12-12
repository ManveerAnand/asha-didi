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
