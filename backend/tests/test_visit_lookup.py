"""'Ritu ke ghar hoon, purani visit kholkar batao' is a lookup, not a new visit; facts still make a draft."""
import pytest
from fastapi.testclient import TestClient

from app.brain import llm
from app.brain.tools import disambiguation
from app.main import app

SPOKEN = "So मैं अभी Ritu Kumari के घर हूँ और Ritu Kumari का पहले पुराना visit खोलकर बताऊँ।"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


def converse(client, transcript, mode="local"):
    response = client.post("/api/converse", json={"transcript": transcript, "engine_mode": mode})
    assert response.status_code == 200, response.text
    return response.json()


def types(result):
    return [action["type"] for action in result["actions"]]


@pytest.mark.parametrize("phrase", [
    SPOKEN,
    "Ritu ki pichhli visit batao",
    "main Ritu ke ghar hoon, uski purani visit kholkar bataun",
    "मैं ऋतु कुमारी के घर हूँ, उनकी पिछली विज़िट खोलकर बताइए",
])
def test_old_visit_lookup_opens_house_without_a_draft(client, phrase):
    result = converse(client, phrase)
    assert types(result) == ["show_household"]
    assert "pichhli baar" in result["reply"]["text"]


def test_facts_still_make_a_draft(client):
    result = converse(client, "Ritu ke ghar hoon, BP 120/80 hai")
    assert "show_draft" in types(result)


def fake_model(monkeypatch, calls):
    rounds = list(calls)

    async def complete(self, budget):
        return rounds.pop(0)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(llm.Chat, "complete", complete)
    monkeypatch.setattr(llm.Chat, "respond", lambda self, completion, dispatch: [
        dispatch(call["name"], call["args"]) for call in completion.calls])


def test_model_lookup_survives_visit_shaped_sentence(client, monkeypatch):
    """The model opened Ritu's house; the sentence reads like a visit but holds no facts, so keep its answer."""
    fake_model(monkeypatch, [llm.Completion({}, [{"name": "get_household", "args": {"id": 14}}], "")])
    result = converse(client, "main Ritu ke ghar visit pe hoon, uski file dekh rahi hoon", "gemini")
    assert types(result) == ["show_household"]


def test_model_lookup_never_swallows_visit_facts(client, monkeypatch):
    fake_model(monkeypatch, [llm.Completion({}, [{"name": "get_household", "args": {"id": 14}}], "")])
    result = converse(client, "main Ritu ke ghar visit pe hoon, BP 120/80 hai", "gemini")
    assert "show_draft" in types(result)


def house(name, **extra):
    return {"name": name, "name_hi": name, "category": "pregnant", "husband_name": "", "father_name": "",
            "tola": "", "age": 0, **extra}


def test_same_name_asks_aloud_by_relative_tola_or_stage():
    by_husband = disambiguation([house("Ritu Devi", husband_name="Ravi"), house("Ritu Devi", husband_name="Raju")])
    assert "Ravi ji wali" in by_husband["text"] and "Raju ji wali" in by_husband["text"]
    by_tola = disambiguation([house("Ritu Devi", husband_name="Ravi", tola="Purab tola"),
                              house("Ritu Devi", husband_name="Ravi", tola="Mandir tola")])
    assert "Purab tola wali" in by_tola["text"]
    by_stage = disambiguation([house("Ritu Devi", husband_name="Ravi", tola="Purab tola"),
                               house("Ritu Devi", husband_name="Ravi", tola="Purab tola", category="newborn")])
    assert "garbhvati wali" in by_stage["text"] and "navjaat" in by_stage["text"]
    by_age = disambiguation([house("Ritu Devi", age=22), house("Ritu Devi", age=30)])
    assert "saal wali" in by_age["text"]


def test_same_name_nothing_distinguishes_still_asks_aloud():
    result = disambiguation([house("Ritu Devi"), house("Ritu Devi")])
    assert "Screen" not in result["text"] and "स्क्रीन" not in result["speech"]
    assert "tola bataiye" in result["text"] and "टोला बताइए" in result["speech"]
