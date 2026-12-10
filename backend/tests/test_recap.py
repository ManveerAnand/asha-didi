"""Opening a house: one spoken line from a template, and nothing to write until the ASHA speaks."""
from test_brain import client, turn  # noqa: F401  (client is a fixture)


def house(client, name):
    return next(h for h in client.get("/api/households").json() if h["name"] == name)


def test_recap_says_where_the_house_stands_and_drafts_nothing(client):
    for h in client.get("/api/households").json():
        recap = client.post(f"/api/households/{h['id']}/recap").json()
        detail = client.get(f"/api/households/{h['id']}").json()
        speech = recap["reply"]["speech"]
        assert speech.endswith("आज क्या हुआ?") and "लिख" not in speech, speech
        assert h["name_hi"].split()[0] in speech
        # a danger is always spoken first
        assert speech.startswith("ध्यान दीजिए") == bool(detail["open_alerts"]), speech
        assert len(speech.split()) <= 32, speech


def test_her_next_words_are_about_the_opened_house(client):
    lalita = house(client, "Lalita Devi")
    for said in ("BP 130/85, iron ki goli di", "sab theek hai"):
        recap = client.post(f"/api/households/{lalita['id']}/recap").json()
        reply = turn(client, said, recap, screen="household")
        draft = next(a["draft"] for a in reply["actions"] if a["type"] == "show_draft")
        assert draft["fields"]["beneficiary_id"] == lalita["id"], (said, draft["fields"])


def test_another_name_still_wins_over_the_opened_house(client):
    lalita, mamta = house(client, "Lalita Devi"), house(client, "Mamta Devi")
    recap = client.post(f"/api/households/{lalita['id']}/recap").json()
    reply = turn(client, "Mamta Devi, teen mahine, BP check kiya", recap, screen="household")
    draft = next(a["draft"] for a in reply["actions"] if a["type"] == "show_draft")
    assert draft["fields"]["beneficiary_id"] == mamta["id"]


def test_opening_by_voice_speaks_the_same_line(client):
    reply = turn(client, "Lalita Devi ka ghar kholo")
    shown = next(a for a in reply["actions"] if a["type"] == "show_household")
    recap = client.post(f"/api/households/{shown['household']['id']}/recap").json()
    assert reply["reply"] == recap["reply"]


def test_unknown_household(client):
    assert client.post("/api/households/9999/recap").status_code == 404
