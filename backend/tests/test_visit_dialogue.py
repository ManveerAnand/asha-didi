"""A real visit conversation, turn by turn: she answers what Didi just asked, and Didi only says what happened.

The twelve turns are the ones one ASHA spoke on the live server (STT mistakes included). Every provider call times out,
as Gemini did there, so everything below is decided by the rules.
"""
import pytest

from app.brain import llm, smalltalk
from app.brain.grounding import claimed_actions
from app.brain.tools import pair
from app.nlu.intent import explicit_save, is_fragment
from tests.test_brain import FINAL, action, client, mock_provider, turn  # noqa: F401 (fixtures and helpers)

TURNS = [
    "तो आज भी नवजात का वज़न पता ही है। We weighed him. He is now 4.2 kg and he is not sick. Looks normal. Also, key और.",
    "हाँ।",
    "हम Ritu जी हैं।",
    "हाँ but रितु जी की BP थोड़ी high थी। 130.4.",
    "हाँ। और diastole 90 था।",
    "हाँ BP 1. by 90 है।",
    "नहीं। इनका BP 135/90.",
    "हाँ, ऐसे नहीं।",
    "नहीं लिखतो ऐसे।",
    "I know ना, खत्म करो यार, submit करो इसे।",
    "haan darj karo",
    "haan darj karo",
]
DANGER_LINE = "khatre ka sanket"
ASKS_BP_AGAIN = "BP ek baar phir bataiye?"


def timing_out_gemini(monkeypatch):
    monkeypatch.setattr(llm, "CALL_SECONDS", 0.05)
    return mock_provider(monkeypatch, [(2.0, FINAL)] * 80)


def readings(reply):
    shown = [item for item in reply["actions"] if item["type"] == "show_draft"]
    return shown[-1]["draft"]["fields"]["readings"] if shown else None


def walk(client, monkeypatch, texts):
    timing_out_gemini(monkeypatch)
    replies, previous = [], None
    for text in texts:
        previous = turn(client, text, previous, "draft" if previous else "home")
        replies.append(previous)
    return replies


def test_the_live_conversation_ends_with_bp_135_over_90_saved_once(client, monkeypatch):
    replies = walk(client, monkeypatch, TURNS)
    said = [reply["reply"]["text"] for reply in replies]
    types = [[item["type"] for item in reply["actions"]] for reply in replies]

    assert readings(replies[2])["weight_kg"] == 4.2
    # "130.4" is not a blood pressure: Didi asks again instead of keeping a lone 130.
    assert said[3].endswith(ASKS_BP_AGAIN)
    # "diastole 90" fills only the diastolic slot, so the 130 is kept; that is the first (full) readback with the danger.
    assert readings(replies[4]) == {"weight_kg": 4.2, "bp_sys": 130, "bp_dia": 90}
    assert DANGER_LINE in said[4] and "130/90" in said[4]
    # "1. by 90" is garbled: asked again, not read back as BP 90.
    assert said[5].endswith(ASKS_BP_AGAIN) and "BP 90" not in said[5]
    assert readings(replies[6])["bp_sys"] == 135 and readings(replies[6])["bp_dia"] == 90
    # The danger line is spoken once for this draft; the card stays on screen.
    assert [DANGER_LINE in text for text in said[:9]].count(True) == 1
    # "submit karo" saves at once, with the model timing out.
    assert "confirmed" not in sum(types[:9], [])
    saved = action(replies[9], "confirmed")["result"]
    assert saved["visit"]["readings"] == {"weight_kg": 4.2, "bp_sys": 135, "bp_dia": 90}
    assert saved["visit"]["child_age_days"] == 36
    # Nothing is saved twice and nothing is read back again after the save.
    assert not any("confirmed" in kinds or "show_draft" in kinds for kinds in types[10:])
    # She never says "likh diya" (or any save claim) in a turn that saved nothing.
    for reply in replies:
        claims = claimed_actions(reply["reply"])
        assert "save" not in claims or any(item["type"] == "confirmed" for item in reply["actions"]), reply["reply"]


def test_haan_darj_karo_saves_on_the_first_try_even_after_other_talk(client, monkeypatch):
    replies = walk(client, monkeypatch, [*TURNS[:7], "तो फिर हम लोग", "haan darj karo"])
    assert replies[7].get("silent") and replies[7]["actions"] == []
    assert action(replies[8], "confirmed")["result"]["visit"]["readings"]["bp_sys"] == 135


def test_a_correction_with_a_yes_is_applied_and_asks_again(client, monkeypatch):
    replies = walk(client, monkeypatch, [*TURNS[:5], "haan, lekin BP 140/95 tha"])
    assert not any(item["type"] == "confirmed" for item in replies[5]["actions"])
    assert readings(replies[5])["bp_sys"] == 140
    assert replies[5]["reply"]["text"].rstrip().endswith("?")


def test_a_correction_confirms_only_what_changed_and_the_danger_is_not_repeated(client):
    first = turn(client, "Ritu ke ghar gayi, bachcha 36 din ka, BP 130/90")
    assert DANGER_LINE in first["reply"]["text"]
    fixed = turn(client, "nahi, BP 135/90 tha", first, "draft")
    assert fixed["reply"]["text"].startswith("Theek hai, BP 135/90 kar diya.")
    assert DANGER_LINE not in fixed["reply"]["text"] and fixed["reply"]["text"].endswith("?")
    saved = turn(client, "haan darj karo", fixed, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["readings"] == {"bp_sys": 135, "bp_dia": 90}


def test_a_fragment_with_nothing_pending_changes_nothing(client, monkeypatch):
    timing_out_gemini(monkeypatch)
    first = turn(client, "तो फिर हम लोग")
    assert first.get("silent") and first["actions"] == [] and first["reply"] == {"text": "", "speech": ""}
    # Even with a house open and a draft waiting for her answer, it creates and changes nothing.
    draft = turn(client, "Ritu ke ghar gayi, bachcha 36 din ka, BP 135/90")
    after = turn(client, "तो फिर हम लोग", draft, "draft")
    assert after.get("silent") and after["actions"] == []
    saved = turn(client, "haan, theek hai likh do", after, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["readings"]["bp_sys"] == 135


def test_cancel_karo_still_cancels(client, monkeypatch):
    replies = walk(client, monkeypatch, [*TURNS[:7], "cancel karo"])
    assert any(item["type"] == "cancelled" for item in replies[7]["actions"])
    assert "hata" in replies[7]["reply"]["text"]


def test_sunita_one_shot_still_reads_the_danger_first(client):
    first = turn(client, "Sunita, saat mahine, BP 150/100, sir dard, pairon mein sujan")
    text = first["reply"]["text"]
    assert text.startswith("Achha, Sunita ji ka BP 150/100 aaya hai. Ye zyada hai, khatre ka sanket hai")
    assert "unhe aaj hi PHC le jaiye" in text and "sujan bhi hai" in text and text.endswith("Yahi likh doon?")
    assert action(first, "show_draft")["draft"]["readback"]["text"] == text


def test_a_model_that_claims_a_save_is_not_believed(client, monkeypatch):
    draft = turn(client, "Ritu ke ghar gayi, bachcha 36 din ka, BP 135/90")
    earned = client.get("/api/hisaab").json()["earned"]
    mock_provider(monkeypatch, [{"text": "Theek hai ji, likh diya.", "speech": "ठीक है जी, लिख दिया।"}])
    reply = turn(client, "ek minute, ek baat aur batani hai", draft, "draft")
    assert "save" not in claimed_actions(reply["reply"])
    assert client.get("/api/hisaab").json()["earned"] == earned


def test_any_reply_that_claims_a_save_is_replaced_by_where_the_draft_stands(client, monkeypatch):
    claim = pair("Theek hai ji, likh diya.", "ठीक है जी, लिख दिया।")
    monkeypatch.setattr(smalltalk, "reply", lambda turn, found, now=None: turn.say(claim))
    nothing = turn(client, "namaste")
    assert nothing["reply"]["text"] == "Abhi kuch save nahi hua."
    draft = turn(client, "Ritu ke ghar gayi, bachcha 36 din ka, BP 135/90")
    held = turn(client, "namaste", draft, "draft")
    assert held["reply"]["text"] == "Abhi save nahi hua. Likh doon?"
    assert not any(item["type"] == "confirmed" for item in held["actions"])
    # Her yes to that "Likh doon?" is a yes to the draft she heard, so it saves.
    saved = turn(client, "haan, theek hai likh do", held, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["readings"]["bp_sys"] == 135


@pytest.mark.parametrize("said, wanted", [
    ("I know ना, खत्म करो यार, submit करो इसे।", True),
    ("submit karo", True),
    ("haan darj karo", True),
    ("save kar do bas", True),
    ("haan, कद कह दर्ज?", False),
    ("हाँ, नहीं दर्ज?", False),
    ("हाँ, 8 दर्ज?", False),
    ("nahi likho", False),
    ("ruko save karo", False),
    ("BP 135/90 save karo", False),
    ("khatam karo", False),
])
def test_only_a_bare_save_command_answers_the_readback(said, wanted):
    assert explicit_save(said, {"ritu", "रितु"}) is wanted


@pytest.mark.parametrize("said, wanted", [
    ("तो फिर हम लोग", True), ("hum log", True), ("और", True), ("to phir", True),
    ("हम लोग बात कर रहे", False), ("Ritu", False), ("haan", False), ("nahi", False), ("BP 90", False),
])
def test_a_fragment_is_only_function_words(said, wanted):
    assert is_fragment(said) is wanted


@pytest.mark.parametrize("said, claims", [
    ("Theek hai ji, likh diya.", {"save"}), ("ठीक है जी, लिख दिया।", {"save"}), ("Likh liya. Aur kuch?", {"save"}),
    ("Theek hai, BP 130 kar diya. Likh doon?", {"change"}), ("Abhi save nahi hua. Likh doon?", set()),
    ("Yahi likh doon?", set()), ("Theek hai, abhi nahi likha.", set()), ("Sunita ka ghar khol diya.", set()),
])
def test_what_a_reply_says_is_already_done(said, claims):
    assert claimed_actions({"text": said, "speech": said}) & {"save", "change"} == claims
