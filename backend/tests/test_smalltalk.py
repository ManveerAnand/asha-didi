from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.brain import smalltalk
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_MODEL", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


def say(client, transcript, previous=None):
    response = client.post("/api/converse", json={
        "session_id": previous["session_id"] if previous else None, "transcript": transcript, "screen": "home"})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("transcript, expected", [
    ("Namaste", "greeting"), ("नमस्ते दीदी", "greeting"), ("Hello", "greeting"), ("राम राम", "greeting"),
    ("tum kaise ho", "how_are_you"), ("hello didi, kaisi ho aap?", "how_are_you"), ("क्या हाल है", "how_are_you"),
    ("ab mujhe kya karna chahiye", "next_work"), ("और मेरे को क्या करना चाहिए अब", "next_work"),
    ("आगे कौन से घर हैं", "next_work"), ("aage kya kaam hai", "next_work"), ("agla ghar kaunsa hai", "next_work"),
    ("kya baaki hai", "next_work"), ("pehle kahan jaun", "next_work"),
    ("shukriya didi", "thanks"), ("bye", "goodbye"), ("tum kya kar sakti ho", "help"),
    # Existing handling stays: full list, earnings, visits, one household, plain yes.
    ("aaj kahan jaana hai", None), ("kitna paisa baaki hai", None), ("namaste, Sunita ke ghar gayi BP check kiya", None),
    ("Sunita ka aage kya hai", None), ("theek hai didi", None),
])
def test_kind(transcript, expected):
    assert smalltalk.kind(transcript, [{"name": "Sunita Devi", "name_hi": "सुनीता देवी"}]) == expected


def test_salutation_uses_india_time_and_the_screen_boundaries():
    assert [smalltalk.salutation(datetime(2026, 12, 5, hour))[0] for hour in (6, 11, 12, 16, 17, 22)] == [
        "Suprabhat", "Suprabhat", "Namaste", "Namaste", "Shubh sandhya", "Shubh sandhya"]


def test_greetings_get_one_fixed_shape_with_todays_work(client):
    today = client.get("/api/today").json()
    pending = [item for item in today["items"] if not item["done_today"]]
    replies = [say(client, phrase) for phrase in ("Namaste", "hello didi", "नमस्ते")]
    for reply in replies:
        assert reply["brain"] == "rules" and reply["expect_reply"]
        assert reply["actions"][0]["type"] == "show_today"
        assert f"{pending[0]['name']} ke ghar jaiye" in reply["reply"]["text"]
        assert reply["reply"]["text"].endswith("Kahan se shuru karein?")
    # Same answer whatever greeting word she uses.
    assert len({reply["reply"]["text"] for reply in replies}) == 1
    assert "Main theek hoon." in say(client, "tum kaise ho")["reply"]["text"]


def test_next_work_follows_the_screen_order(client):
    names = [item["name"] for item in client.get("/api/today").json()["items"] if not item["done_today"]]
    replies = [say(client, phrase) for phrase in ("aage kya kaam hai", "अब मेरे को क्या करना चाहिए", "agla ghar kaunsa hai")]
    assert len({reply["reply"]["text"] for reply in replies}) == 1
    text = replies[0]["reply"]["text"]
    assert text.startswith(f"Ab {names[0]} ke ghar jaiye")
    assert f"Uske baad {names[1]}, phir {names[2]}." in text
    assert replies[0]["actions"][0]["type"] == "show_today" and replies[0]["expect_reply"]


def test_next_work_over_an_open_draft_resumes_it(client):
    draft = say(client, "Kavita Kumari saat mahine ki garbhvati hai, BP check kiya")
    assert any(item["type"] == "show_draft" for item in draft["actions"])
    reply = say(client, "aage kya kaam hai", draft)
    assert [item["type"] for item in reply["actions"]][:2] == ["show_today", "show_draft"]
    assert "Kavita" in reply["reply"]["text"]


def test_thanks_and_goodbye_are_fixed(client):
    from app.brain.smalltalk import THANKS_REPLIES
    assert say(client, "dhanyawad")["reply"]["text"] in {text for text, _ in THANKS_REPLIES}
    bye = say(client, "bye")
    assert bye["reply"]["text"].startswith("Theek hai, phir milte hain. Aaj") and not bye["expect_reply"]
