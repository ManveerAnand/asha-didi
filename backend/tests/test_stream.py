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
