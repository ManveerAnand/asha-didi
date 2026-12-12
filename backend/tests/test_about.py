from app.brain.smalltalk import ABOUT, about_topic
from tests.test_brain import client, turn  # noqa: F401 (fixture)


def test_questions_about_didi_find_their_topic_and_visits_do_not():
    assert about_topic("Hello Asha Didi, today we are presenting you to our panelists. Shall we begin?") == "intro"
    assert about_topic("Why should we trust you?") == "reliable"
    assert about_topic("what if there is no network") == "offline"
    assert about_topic("kahan galti ho sakti hai") == "limits"
    assert about_topic("Where can this go wrong?") == "limits"
    assert about_topic("Can you explain how you understand Hindi and English both?") == "how"
    assert about_topic("thank you for your help asha didi") == "thanks"
    assert about_topic("Didi ab so jao") == "sleep"
    for work in ("BP 160 by 110, kaunsi dawai doon?", "Sunita ke ghar gayi thi", "mera paisa kahan atka hai",
                 "Sunita ka BP galat likha", "Where should I go next?"):
        assert about_topic(work) is None


def test_about_lines_are_short_hindi_and_have_a_card():
    for topic, entry in ABOUT.items():
        assert entry["points"] and len(entry["variants"]) >= 2, topic
        for text, speech in entry["variants"]:
            assert "—" not in text + speech and len(text) < 260, (topic, text)
            assert any("\u0900" <= ch <= "\u097f" for ch in speech), (topic, speech)


def test_asking_twice_never_repeats_the_line_and_shows_a_card(client):  # noqa: F811
    first = turn(client, "Why should we trust you?")
    second = turn(client, "aap par bharosa kyun karein?", first)
    assert first["reply"]["text"] != second["reply"]["text"]
    card = next(a for a in second["actions"] if a["type"] == "show_about")
    assert card["topic"] == "reliable" and card["points"]


def test_rest_is_silent_and_says_nothing(client):  # noqa: F811
    rest = turn(client, "Didi ab aap so jaiye")
    assert rest["reply"]["text"] == "" and any(a["type"] == "sleep" for a in rest["actions"])
