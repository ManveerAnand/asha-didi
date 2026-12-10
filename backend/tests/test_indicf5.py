import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app as main_app
from app.voice import cache, gemini, indicf5, routes, sarvam

TEXT = "बी पी 150/95, वज़न 2.05 किलो।"


class Sidecar(BaseHTTPRequestHandler):
    """Stands in for tts-lab/indicf5_server.py: same paths and status codes, a fixed mp3."""

    def reply(self, status, body):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(self.server.health, b"{}")

    def do_POST(self):
        self.server.texts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"])
        self.reply(self.server.status, b"ID3indic")

    def log_message(self, *args):
        pass


@pytest.fixture
def sidecar(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Sidecar)
    server.health, server.status, server.texts = 200, 200, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(indicf5, "URL", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "BUNDLED_DIR", tmp_path / "bundled")
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path / "runtime"))
    for name in (*sarvam.KEY_ENV_VARS, "GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3",
                 "GEMINI_API_KEY_4", "GEMINI_API_KEY_5"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test")
    sarvam.reset_status()
    monkeypatch.setattr(sarvam, "synthesize", AsyncMock(return_value=b"ID3bulbul"))
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as test_client:
        yield test_client


def tts(client, engine="auto", text=TEXT):
    response = client.post("/api/tts", json={"text": text, "engine": engine})
    return response.status_code, response.content, response.headers.get("x-tts-keep")


def test_auto_leaves_it_off_unless_listed_but_local_uses_it(client, sidecar, monkeypatch):
    monkeypatch.delenv("TTS_PROVIDERS", raising=False)
    assert routes.provider_order() == ["cache", "sarvam", "gemini_live", "clips"]
    assert tts(client)[1] == b"ID3bulbul"
    assert tts(client, "local")[1] == b"ID3bulbul"  # a cached Bulbul clip costs no call
    assert tts(client, "local", "नया वाक्य।")[1] == b"ID3indic"
    assert sidecar.texts == ["नया वाक्य।"]


def test_every_number_reaches_the_sidecar_as_hindi_words(client, sidecar):
    text = "BP 130/85, बीपी 130 / 85, 4 mahine, ₹1,350 मिले, ₹ 250, १२ दिन, वज़न 2.5 किलो।"
    assert tts(client, "local", text)[1] == b"ID3indic"
    assert sidecar.texts == [
        "बी पी एक सौ तीस बटे पचासी, बीपी एक सौ तीस बटे पचासी, चार mahine, एक हज़ार तीन सौ पचास रुपये मिले, "
        "दो सौ पचास रुपये, बारह दिन, वज़न दो दशमलव पाँच किलो।"]


def test_listed_first_speaks_numbers_as_words_and_replays_in_auto(client, sidecar, monkeypatch):
    monkeypatch.setenv("TTS_PROVIDERS", "cache,indicf5,sarvam,clips")
    assert tts(client) == (200, b"ID3indic", "yes")
    assert tts(client) == (200, b"ID3indic", "yes")
    assert sidecar.texts == ["बी पी एक सौ पचास बटे पचानवे, वज़न दो दशमलव शून्य पाँच किलो।"]
    sarvam.synthesize.assert_not_awaited()
    # Moved behind Sarvam, the same cached clip is no longer replayed in Auto.
    monkeypatch.setenv("TTS_PROVIDERS", "cache,sarvam,indicf5,clips")
    assert tts(client)[1] == b"ID3bulbul"


def test_behind_sarvam_it_is_a_fallback_that_auto_never_replays(client, sidecar, monkeypatch):
    monkeypatch.setenv("TTS_PROVIDERS", "cache,sarvam,indicf5,clips")
    sarvam.synthesize.side_effect = ValueError("down")
    assert tts(client) == (200, b"ID3indic", "no")
    assert tts(client) == (200, b"ID3indic", "no")
    assert len(sidecar.texts) == 2


def test_local_mode_uses_only_the_sidecar_and_prefers_its_clip(client, sidecar, monkeypatch):
    monkeypatch.setenv("TTS_PROVIDERS", "cache,sarvam,gemini_live,indicf5,clips")
    monkeypatch.setenv("GEMINI_API_KEY", "gem")
    monkeypatch.setattr(gemini, "speak", AsyncMock(side_effect=AssertionError("cloud call in local mode")))
    assert tts(client, "local")[1] == b"ID3indic"
    assert tts(client)[1] == b"ID3bulbul"
    assert tts(client, "local")[1] == b"ID3indic"
    sidecar.status = 500
    assert tts(client, "local", "दूसरा वाक्य।")[0] == 502
    sarvam.synthesize.assert_awaited_once()  # the one Auto request


@pytest.mark.parametrize("health", [503, None])
def test_unhealthy_or_absent_sidecar_is_skipped(client, sidecar, monkeypatch, health):
    monkeypatch.setenv("TTS_PROVIDERS", "cache,indicf5,sarvam,clips")
    if health:
        sidecar.health = health
    else:
        monkeypatch.setattr(indicf5, "URL", "http://127.0.0.1:9")
    assert tts(client)[1] == b"ID3bulbul"
    assert sidecar.texts == []


def test_health_reports_a_running_sidecar_even_when_not_listed(sidecar, monkeypatch):
    for order in ("cache,sarvam,clips", "cache,indicf5,clips"):
        monkeypatch.setenv("TTS_PROVIDERS", order)
        with TestClient(main_app) as app_client:
            health = app_client.get("/api/health").json()
        assert health["providers"]["indicf5"] is True
        assert health["tts_providers"] == order.split(",")
