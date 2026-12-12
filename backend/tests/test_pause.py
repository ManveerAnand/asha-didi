"""Side talk and "wait" stay quiet, "how are you built" is about her, and the greeting knows her name."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.brain import smalltalk
from app.brain.agent import echoes_user
from app.brain.tools import no_dashes, pair
from app.main import app

ROOT = Path(__file__).resolve().parents[2]
HOUSES = [{"name": "Sunita Devi", "name_hi": "सुनीता देवी"}]
HOLD = [
    "हम लोग बात कर रहे हैं।", "hum log baat kar rahe hain", "hum log aapas mein baat kar rahe hain", "hum aapas mein baat kar rahe hain",
    "we are talking", "We're talking", "not you", "not you didi", "ek minute", "ruk jao", "ruko", "aap ruko", "wait", "Wait please",
    "just a second", "just a minute", "one second", "चुप रहो", "एक मिनट दीदी", "आपस में बात कर रहे हैं", "जस्ट अ सेकंड",
]
WAIT_IDLE = ["abhi nahi", "abhi nahi didi", "not now", "अभी नहीं"]
NOT_PAUSE = [
    "Sunita ke ghar gayi thi", "Wait, BP was 120/80", "hello didi", "kaise ho", "aaj kahan jaana hai", "haan", "nahi",
    "ruko Sunita ka BP 120 tha", "hum log ne Sunita ke ghar BP check kiya", "how are you built",
]


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_MODEL", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


def say(client, transcript, previous=None):
    return client.post("/api/converse", json={
        "session_id": previous["session_id"] if previous else None, "transcript": transcript, "screen": "home"}).json()


def test_pause_kind():
    for phrase in HOLD:
        assert smalltalk.pause_kind(phrase, HOUSES) == "hold", phrase
    for phrase in WAIT_IDLE:
        assert smalltalk.pause_kind(phrase, HOUSES) == "wait_idle", phrase
    for phrase in NOT_PAUSE:
        assert smalltalk.pause_kind(phrase, HOUSES) is None, phrase


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript matcher")
def test_phone_pause_matcher_matches_python():
    phrases = [*HOLD, *WAIT_IDLE, *NOT_PAUSE]
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "pause_parity.ts")],
        input=json.dumps({"phrases": phrases}), capture_output=True, text=True, encoding="utf-8", check=True, timeout=60)
    assert list(zip(phrases, json.loads(run.stdout), strict=True)) == [(p, smalltalk.pause_kind(p, HOUSES)) for p in phrases]


@pytest.mark.parametrize("phrase", ["हम लोग बात कर रहे हैं।", "hum log aapas mein baat kar rahe hain", "we are talking", "not you", "ek minute"])
def test_side_talk_is_silent_waits_for_her_name_and_never_reopens_the_mic(client, phrase):
    reply = say(client, phrase)
    assert reply["silent"] is True and reply["reply"] == {"text": "", "speech": ""}
    assert reply["expect_reply"] is False
    assert [a["type"] for a in reply["actions"]] == ["sleep"]


def test_side_talk_over_an_open_visit_is_quiet_but_does_not_rest(client):
    draft = say(client, "Kavita Kumari saat mahine ki garbhvati hai, BP check kiya")
    reply = say(client, "hum log baat kar rahe hain", draft)
    assert reply["silent"] is True and reply["expect_reply"] is False
    assert not [a for a in reply["actions"] if a["type"] == "sleep"]


def test_abhi_nahi_answers_a_question_but_rests_when_nothing_was_asked(client):
    draft = say(client, "Kavita Kumari saat mahine ki garbhvati hai, BP check kiya")
    assert not say(client, "abhi nahi", draft).get("silent")
    assert [a["type"] for a in say(client, "abhi nahi")["actions"]] == ["sleep"]


@pytest.mark.parametrize("phrase", [
    "Please tell us how are you actually built?", "how are you built", "how are you actually built", "how were you made",
    "kaise banaya gaya hai aapko", "tech kya hai", "kis cheez se bani ho", "आप कैसे बनी हैं", "what is your architecture",
])
def test_how_she_is_built_is_the_how_topic_not_a_greeting(client, phrase):
    assert smalltalk.about_topic(phrase) == "how", phrase
    assert smalltalk.kind(phrase) is None
    reply = say(client, phrase)
    assert any(a["type"] == "show_about" and a["topic"] == "how" for a in reply["actions"])
    assert "Main theek hoon" not in reply["reply"]["text"]


def test_how_are_you_still_greets():
    assert smalltalk.kind("how are you") == "how_are_you" and smalltalk.kind("didi how are you today") == "how_are_you"
    assert smalltalk.about_topic("how are you") is None


def test_greeting_uses_the_enrolled_face_name_not_nayi(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_DIR", str(tmp_path))  # a phone that joined a sector starts as "Nayi ASHA"
    monkeypatch.delenv("DB_PATH", raising=False)
    head = {"x-demo-workspace": "finale--6375cd"}
    with TestClient(app) as api:
        def greet():
            return api.post("/api/converse", headers=head, json={"transcript": "namaste", "screen": "home"}).json()["reply"]
        assert "Nayi didi" in greet()["text"]
        api.post("/api/faces", headers=head, json={"name": "Manveer", "role": "asha", "descriptor": [0.5] * 128})
        reply = greet()
        assert "Manveer didi" in reply["text"] and "Nayi" not in reply["text"] and "नयि" not in reply["speech"]


def test_no_dashes_in_text_or_speech():
    cleaned = no_dashes(pair("Aaj teesra din — HBNC visit. Do – teen din, 10–12 mahine.", "आज तीसरा दिन — एच बी एन सी — विज़िट।"))
    assert cleaned["text"] == "Aaj teesra din, HBNC visit. Do, teen din, 10-12 mahine."
    assert cleaned["speech"] == "आज तीसरा दिन, एच बी एन सी, विज़िट।"


def test_a_reply_that_repeats_what_she_heard_is_an_echo():
    echo = pair("Hum sabhi aapas mein baat kar rahe hain, boliye kisse milna hai?",
                "हम सभी आपस में बात कर रहे हैं, बोलिए किससे मिलना है?")
    assert echoes_user("हम लोग बात कर रहे हैं।", echo)
    assert echoes_user("hum log baat kar rahe hain", echo)
    assert not echoes_user("aapka naam kya hai", pair("Main Asha Didi hoon.", "मैं आशा दीदी हूँ।"))
    assert not echoes_user("kaise ho", pair("Kaise ho", "कैसे हो"))  # two words: too short to call an echo


def test_model_that_parrots_her_back_is_dropped_for_silence(client, monkeypatch):
    from app.brain import agent, llm

    class Parrot:
        def __init__(self, *args, **kwargs):
            pass

        async def complete(self, budget):
            budget.rounds += 1
            return llm.Completion({}, [], json.dumps({
                "text": "Hum sabhi aapas mein baat kar rahe hain, boliye kisse milna hai?",
                "speech": "हम सभी आपस में बात कर रहे हैं, बोलिए किससे मिलना है?"}, ensure_ascii=False))

    monkeypatch.setattr(agent.llm, "Chat", Parrot)
    monkeypatch.setattr(agent.llm, "providers", lambda: iter([("gemini", "test")]))
    reply = client.post("/api/converse", json={"transcript": "हम लोग यहाँ बात कर रहे हैं", "screen": "home"}).json()
    assert reply["brain"] == "gemini" and reply["silent"] is True and reply["expect_reply"] is False
    assert reply["reply"] == {"text": "", "speech": ""}
    ok = client.post("/api/converse", json={"transcript": "Aap kaun si technology use karti hain", "screen": "home"}).json()
    assert not ok.get("silent")  # a model line that is not an echo still goes through


YES_NO_PROMPTS = [
    "Likh doon?", "Pehle use likh doon?", "Sahi hai na?", "Kya yeh jaankari register mein darj kar doon?", "Y sahi hai?",
    "Aaj bhi khoon aa raha hai?", "Kya aaj bhi yahi dikkat hai?", "क्या यह जानकारी दर्ज कर दूँ?", "सही है ना?", "आज भी खून आ रहा है?",
    "Theek hai, abhi nahi likha. Likh doon?",
]
OPEN_PROMPTS = [
    "Hum sabhi aapas mein baat kar rahe hain, boliye kisse milna hai?", "Kahan se shuru karein?", "Kiske ghar ki baat hai?",
    "Kya badalna hai?", "Aaj kya hua?", "Is ghar mein kya jaanch ya seva di gayi?", "Aaj teeka laga ya abhi baaki hai?",
    "Pehli visit dekhein ya nayi visit darj karein?", "Agla ghar kaunsa hai?", "Naya ghar kiska hai?", "Kisko dekhna hai?",
    "Garbh ka kaunsa mahina chal raha hai, bataiye?", "किसके घर की बात है?", "क्या बदलना है?", "आज क्या हुआ?", "कहाँ से शुरू करें?",
    "बताइए, किसे देखना है?", "Koi baat nahi! Aur kuch?", "Theek hai, aaj ka kaam yahin tak.", "",
]


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript helper")
def test_quick_reply_buttons_only_for_a_true_yes_no_question():
    prompts = [*YES_NO_PROMPTS, *OPEN_PROMPTS]
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "quick_reply_test.ts")],
        input=json.dumps({"prompts": prompts}), capture_output=True, text=True, encoding="utf-8", check=True, timeout=60)
    got = dict(zip(prompts, json.loads(run.stdout), strict=True))
    assert [p for p in YES_NO_PROMPTS if not got[p][0]] == []
    assert [p for p in OPEN_PROMPTS if got[p][0]] == []
