"""Voice navigation and "report dikhao": answered by rules for every brain, and never a draft."""
import pytest
from fastapi.testclient import TestClient

from app.brain.agent import parse_model_reply
from app.brain.rules_brain import nav_target, report_request
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


@pytest.mark.parametrize("phrase,target", [
    ("home pe jao", "home"), ("होम पर चलो", "home"), ("wapas jao", "back"), ("पीछे जाओ", "back"),
    ("wapas home jao", "home"), ("settings kholo", "settings"), ("सेटिंग खोलो", "settings"),
    ("supervisor wala dikhao", "anm"), ("ANM ki manzoori dikhao", "anm"), ("सुपरवाइज़र वाला दिखाओ", "anm"),
    ("ए एन एम दिखाओ", "anm"),
])
def test_nav_phrases(phrase, target):
    assert nav_target(phrase) == target


@pytest.mark.parametrize("phrase", [
    "Lalita ke ghar se wapas aayi", "supervisor ne mana kiya", "mandir ke peeche", "hisaab dikhao", "dikhao", "wapas mat jao",
])
def test_not_navigation(phrase):
    assert nav_target(phrase) is None


@pytest.mark.parametrize("phrase", ["Lalita ki report dikhao", "ललिता की जानकारी", "Lalita ki pichli visit", "pichli visit dikhao"])
def test_report_phrases(phrase):
    assert report_request(phrase)


@pytest.mark.parametrize("phrase", [
    "Lalita ko family planning ki jaankari di", "pichli visit ke baad Lalita ko bukhar hai", "hisaab ki details dikhao",
])
def test_not_a_report(phrase):
    assert not report_request(phrase)


def converse(client, transcript, mode="local", **extra):
    response = client.post("/api/converse", json={"transcript": transcript, "engine_mode": mode, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def types(result):
    return [action["type"] for action in result["actions"]]


@pytest.mark.parametrize("mode", ["local", "gemini"])
def test_converse_navigates(client, monkeypatch, mode):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")  # a clear command never reaches the model
    for phrase, target in (("settings kholo", "settings"), ("wapas jao", "back"), ("supervisor wala dikhao", "anm")):
        action = converse(client, phrase, mode)["actions"][0]
        if target == "anm":  # the ASHA's voice never opens the supervisor's screen
            assert (action["type"], action["focus"]) == ("show_hisaab", "approvals")
        else:
            assert (action["type"], action["to"]) == ("navigate", target)
    assert action["waiting"] >= 0
    assert types(converse(client, "home pe jao", mode)) == ["show_today"]


@pytest.mark.parametrize("mode", ["local", "gemini"])
def test_report_never_drafts(client, monkeypatch, mode):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    result = converse(client, "Lalita ki report dikhao", mode)
    assert types(result) == ["show_household"]
    assert result["reply"]["speech"].endswith("आज क्या हुआ?")

    session = result["session_id"]
    again = converse(client, "pichli visit dikhao", mode, session_id=session, screen="household")
    assert types(again) == ["show_household"]
    assert again["actions"][0]["household"]["id"] == result["actions"][0]["household"]["id"]

    asked = converse(client, "pichli visit dikhao", mode)
    assert types(asked) == [] and asked["reply"]["speech"] == "किसकी पिछली विज़िट?"
    named = converse(client, "Lalita", mode, session_id=asked["session_id"])
    assert types(named) == ["show_household"]

    unknown = converse(client, "Sunil ki report dikhao", mode, session_id=session, screen="household")
    assert types(unknown) == [] and "किसकी" in unknown["reply"]["speech"]


def test_report_keeps_the_open_draft(client):
    draft = converse(client, "Lalita, chaar mahine, BP check kiya")
    result = converse(client, "Mamta ki report dikhao", session_id=draft["session_id"], screen="draft")
    assert types(result)[0] == "show_household"
    shown = [action for action in result["actions"] if action["type"] == "show_draft"]
    assert shown[0]["draft"]["draft_id"] == draft["actions"][0]["draft"]["draft_id"]


def test_model_reply_must_not_be_english():
    english = {"text": "Lalita Devi is 4 months pregnant, and her visit is due today.", "speech": "ललिता जी चार महीने की गर्भवती हैं।"}
    assert parse_model_reply(english) is None
    hinglish = {"text": "Is hafte do teeke baaki hain.", "speech": "इस हफ़्ते दो टीके बाकी हैं।"}
    assert parse_model_reply(hinglish) is not None


@pytest.mark.parametrize("phrase", [
    "Lalita ka ghar kholo", "Lalita ji ke ghar ko kholiye na", "Lalita ji ka ghar khol dijiye", "ललिता जी का घर खोलिए",
])
def test_open_house_recaps(client, phrase):
    result = converse(client, phrase, "gemini")
    assert types(result) == ["show_household"] and result["reply"]["speech"].endswith("आज क्या हुआ?")


def test_model_cannot_rewrite_the_recap(client, monkeypatch):
    """The reported bug: Gemini opened the house, then replaced the recap with "ghar khol diya"."""
    from app.brain import llm

    rounds = [
        llm.Completion({}, [{"name": "get_household", "args": {"id": 1}}], ""),
        llm.Completion({}, [], '{"text": "Ji ka ghar khol diya hai.", "speech": "जी का घर खोल दिया है।"}'),
    ]

    async def complete(self, budget):
        return rounds.pop(0)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(llm.Chat, "complete", complete)
    monkeypatch.setattr(llm.Chat, "respond", lambda self, completion, dispatch: [
        dispatch(call["name"], call["args"]) for call in completion.calls])
    result = converse(client, "woh pehli wali ka haal sunao", "gemini")
    assert types(result) == ["show_household"] and result["reply"]["speech"].endswith("आज क्या हुआ?")
