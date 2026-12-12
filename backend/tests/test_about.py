import json
import re
from pathlib import Path

from app.brain import smalltalk
from app.brain.smalltalk import ABOUT, SENTENCE, about_beats, about_topic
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
        for text, speech, _ in entry["variants"]:
            assert "—" not in text + speech and len(text) < 260, (topic, text)
            assert any("\u0900" <= ch <= "\u097f" for ch in speech), (topic, speech)


def test_every_sentence_of_every_variant_has_its_card():
    ui = (Path(__file__).parents[2] / "web/src/ui.tsx").read_text(encoding="utf-8")
    icons = set(re.findall(r"^  (\w+): \"", ui.split("const iconPaths = {")[1].split("} as const")[0], re.M))
    for topic, entry in ABOUT.items():
        assert 2 <= len(entry["beats"]) <= 6, topic
        for card in entry["beats"]:
            assert card["icon"] in icons and all(card["title"]) and len(card["title"][0].split()) <= 5, (topic, card)
            assert len(card["line"][0].split()) <= 6 and not any("—" in part for part in card["title"] + card["line"]), (topic, card)
        for index, (text, speech, order) in enumerate(entry["variants"]):
            beats = about_beats(entry, index)
            assert len(SENTENCE.split(text)) == len(SENTENCE.split(speech)) == len(order) >= 1, (topic, index)
            assert " ".join(beat["say"]["text"] for beat in beats) == text
            assert " ".join(beat["say"]["speech"] for beat in beats) == speech


def test_openers_are_many_and_the_intro_does_not_repeat_the_greeting():
    data = json.loads((Path(__file__).parents[1] / "app/data/about.json").read_text(encoding="utf-8"))
    assert len(data["greetings"]) >= 6 and len(data["wakes"]) >= 6
    intro = ABOUT["intro"]["variants"]
    for text, speech, _ in intro:
        assert "namaste" not in text.lower() and "नमस्ते" not in speech, text
    assert len({text.split()[0] for text, _, _ in intro}) == len(intro)


def test_asking_twice_never_repeats_the_line_and_shows_a_card(client):  # noqa: F811
    first = turn(client, "Why should we trust you?")
    second = turn(client, "aap par bharosa kyun karein?", first)
    assert first["reply"]["text"] != second["reply"]["text"]
    card = next(a for a in second["actions"] if a["type"] == "show_about")
    assert card["topic"] == "reliable" and card["points"]
    assert [beat["say"]["text"] for beat in card["beats"]] == SENTENCE.split(second["reply"]["text"])


def test_the_intro_ends_on_todays_houses_as_a_big_number(client):  # noqa: F811
    reply = turn(client, "apna parichay dijiye")
    beats = next(a for a in reply["actions"] if a["type"] == "show_about")["beats"]
    assert [beat["say"]["speech"] for beat in beats] == SENTENCE.split(reply["reply"]["speech"])
    assert beats[-1]["stat"].isdigit() and beats[-1]["icon"] == "home"


def test_stuck_money_is_a_big_amount_only_when_something_is_stuck(monkeypatch):
    monkeypatch.setattr(smalltalk.routes, "hisaab", lambda: {"pending_followup_total": 1250})
    beat = smalltalk.stuck_beat()
    assert beat["stat"] == "₹1,250" and "1,250" in beat["say"]["text"]
    assert any("ऀ" <= ch <= "ॿ" for ch in beat["say"]["speech"])
    monkeypatch.setattr(smalltalk.routes, "hisaab", lambda: {"pending_followup_total": 0})
    assert smalltalk.stuck_beat() is None


def test_rest_is_silent_and_says_nothing(client):  # noqa: F811
    rest = turn(client, "Didi ab aap so jaiye")
    assert rest["reply"]["text"] == "" and any(a["type"] == "sleep" for a in rest["actions"])
