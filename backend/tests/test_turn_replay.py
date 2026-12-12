from tests.test_brain import client  # noqa: F401 (fixture)


def post(client, transcript, session_id=None, turn_id=None):  # noqa: F811
    response = client.post("/api/converse", json={"session_id": session_id, "transcript": transcript,
                                                   "screen": "home", "turn_id": turn_id})
    assert response.status_code == 200, response.text
    return response.json()


def visits(client):  # noqa: F811
    return sum(len(client.get(f"/api/households/{h['id']}").json()["recent_visits"])
               for h in client.get("/api/households").json())


def test_a_retried_turn_returns_its_first_result_and_saves_once(client):  # noqa: F811
    first = post(client, "Lalita ke ghar gayi, paanch mahine, BP 120 by 80", turn_id="t1")
    before = visits(client)
    yes = post(client, "haan likh do", first["session_id"], turn_id="t2")
    again = post(client, "haan likh do", first["session_id"], turn_id="t2")
    assert again["reply"] == yes["reply"] and again["actions"] == yes["actions"]
    assert visits(client) == before + 1


def test_screen_text_never_shows_an_em_dash(client):  # noqa: F811
    # "Is ghar mein kya kaam hua — jaanch, tika ya salah?" is one of the fixed visit-type questions.
    for words in ("Lalita ke ghar gayi", "Rekha ke ghar gayi", "Sunita ke ghar gayi", "Anjali ke ghar gayi"):
        assert "\u2014" not in post(client, words)["reply"]["text"]
