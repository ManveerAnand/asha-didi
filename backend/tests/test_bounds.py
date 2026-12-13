from app import bounds, routes
from tests.test_brain import client, turn  # noqa: F401 (fixture)


def test_screen_drops_impossible_and_flags_unusual():
    fields, misheard, unusual = bounds.screen({
        "visit_type": "ANC", "pregnancy_month": 12,
        "readings": {"bp_sys": 210, "bp_dia": 120, "weight_kg": 900, "hb": "abc", "made_up": 4},
    })
    assert fields["readings"] == {"bp_sys": 210, "bp_dia": 120}
    assert fields["pregnancy_month"] is None
    assert misheard == ["weight_kg", "hb", "pregnancy_month"]
    assert unusual == ["bp_sys"]


def test_newborn_weight_is_judged_against_a_newborn():
    _, misheard, unusual = bounds.screen({"visit_type": "HBNC", "readings": {"weight_kg": 12}})
    assert not misheard and unusual == ["weight_kg"]
    _, _, unusual = bounds.screen({"visit_type": "HBNC", "readings": {"weight_kg": 2.8}})
    assert not unusual


def test_impossible_values_never_422_and_block_the_save():
    draft = routes.prepare_draft({"visit_type": "ANC", "symptoms": ["fever", "invented"],
                                  "readings": {"bp_sys": 250, "bp_dia": 200}}, [])
    assert draft["fields"]["readings"] == {"bp_sys": 250}
    assert draft["fields"]["symptoms"][0] == "fever" and "invented" not in draft["fields"]["symptoms"]
    assert draft["missing"][0] == "misheard:bp_dia"
    assert "galti" in routes.draft_details(draft, [])["question"]["text"]


def test_spoken_absurd_weight_asks_again_instead_of_saving(client):  # noqa: F811
    first = turn(client, "Lalita ke ghar gayi, paanch mahine, vajan nau sau kilo")
    assert "galti" in first["reply"]["text"]
    yes = turn(client, "haan", first)
    assert not any(a["type"] == "visit_saved" for a in yes["actions"])


def test_phone_copy_of_bounds_matches():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    assert (root / "web/src/nlu/bounds.json").read_text(encoding="utf-8") == \
        (root / "backend/app/data/bounds.json").read_text(encoding="utf-8")


def test_half_bp_asks_for_the_other_number_and_repeats_the_heard_one():
    draft = routes.prepare_draft({"visit_type": "ANC", "readings": {"bp_sys": 130}}, [])
    assert draft["missing"][0] == "misheard:half_bp_dia:130"
    question = routes.draft_details(draft, [])["question"]
    assert question["text"] == "BP 130 by...? Doosra bhi bataiye."
    assert question["speech"] == "बीपी एक सौ तीस बाय? दूसरा भी बताइए।"
    assert "galti" not in question["text"]
    draft = routes.prepare_draft({"visit_type": "ANC", "readings": {"bp_dia": 90}}, [])
    assert routes.draft_details(draft, [])["question"]["text"] == "BP ... by 90? Pehla bhi bataiye."
