"""A pregnancy month moves with the calendar; a child's age comes from the birth date."""
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import age_estimate as ages
from app.db import connect
from app.main import app
from app.nlu.extract import apply_correction, extract
from app.routes import confirm_visit, draft_details, households_from, prepare_draft

TODAY = date(2026, 12, 12)
CONTRACT = {"kind", "text", "speech", "estimated", "last_said_text", "months", "days"}


def house(month, noted_days_ago, extra=0):
    return {"pregnancy_month": month, "pregnancy_noted_on": (TODAY - timedelta(days=noted_days_ago)).isoformat(),
            "pregnancy_noted_days": extra, "child_dob": None}


@pytest.fixture
def client(monkeypatch, tmp_path):
    for key in ("SARVAM_API_KEY", "GEMINI_API_KEY", "GEMINI_API_KEY_2"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "age.db"))
    with TestClient(app) as test_client:
        yield test_client


def set_household(**columns):
    with connect(write=True) as db:
        for name, value in columns.items():
            db.execute(f"UPDATE households SET {name} = ? WHERE id = 10", (value,))  # Mamta Devi, pregnant


def mamta(client):
    return next(h for h in client.get("/api/households").json() if h["id"] == 10)


def test_projection_adds_the_days_since_she_said_it():
    assert ages.pregnancy_projection(house(4, 25), TODAY)[:3] == (4, 25, 25)
    assert ages.pregnancy_projection(house(4, 0), TODAY)[:3] == (4, 0, 0)
    assert ages.pregnancy_projection(house(4, 10, extra=25), TODAY)[:2] == (5, 5)  # 4 m 25 d said, 10 days on


def test_projection_rolls_into_the_next_month_after_thirty_days():
    assert ages.pregnancy_projection(house(4, 40), TODAY)[:2] == (5, 10)
    assert ages.pregnancy_projection(house(4, 30), TODAY)[:2] == (5, 0)


def test_projection_caps_at_nine_and_a_half_months_and_flags_due():
    months, days, _, due = ages.pregnancy_projection(house(9, 200), TODAY)
    assert (months, days, due) == (9, 15, True)
    assert ages.pregnancy_projection(house(8, 10), TODAY)[3] is False
    estimate = ages.age_estimate({**house(9, 200), "category": "pregnant"}, TODAY)
    assert "due ho sakti hai" in estimate["text"] and estimate["months"] == 9 and estimate["days"] == 15


def test_age_estimate_contract_for_pregnancy_and_child():
    old = ages.age_estimate(house(4, 25), TODAY)
    assert set(old) == CONTRACT
    assert old == {"kind": "pregnancy", "text": "lagbhag 4 mahine 25 din", "speech": "लगभग चार महीने पच्चीस दिन",
                   "estimated": True, "last_said_text": "Pichhli baar (25 din pehle) 4 mahine bataya tha",
                   "months": 4, "days": 25}
    today = ages.age_estimate(house(4, 0), TODAY)
    assert (today["estimated"], today["last_said_text"], today["text"]) == (False, None, "4 mahine")
    child = ages.age_estimate({"pregnancy_month": None, "child_dob": (TODAY - timedelta(days=37)).isoformat()}, TODAY)
    assert set(child) == CONTRACT and child["kind"] == "child"
    assert (child["text"], child["estimated"], child["days"], child["months"]) == ("37 din", False, 37, None)
    grown = ages.age_estimate({"pregnancy_month": None, "child_dob": (TODAY - timedelta(days=200)).isoformat()}, TODAY)
    assert grown["months"] == 7 and grown["text"] == "7 mahine"
    assert ages.age_estimate({"pregnancy_month": None, "child_dob": None}, TODAY) is None


def test_household_api_carries_age_estimate_on_list_and_detail(client):
    set_household(pregnancy_month=4, pregnancy_noted_on=(date.today() - timedelta(days=25)).isoformat())
    listed = mamta(client)["age_estimate"]
    detail = client.get("/api/households/10").json()["household"]["age_estimate"]
    assert listed == detail and set(listed) == CONTRACT
    assert (listed["kind"], listed["estimated"], listed["months"], listed["days"]) == ("pregnancy", True, 4, 25)
    newborn = client.get("/api/households/3").json()["household"]["age_estimate"]
    assert newborn["kind"] == "child" and newborn["estimated"] is False and newborn["days"] == 2
    assert next(h for h in client.get("/api/households").json() if h["id"] == 2)["age_estimate"] is None


def test_confirmed_month_is_noted_today_and_keeps_projected_days(client):
    set_household(pregnancy_month=4, pregnancy_noted_on=(date.today() - timedelta(days=25)).isoformat())
    fields = {"beneficiary_id": 10, "visit_type": "ANC", "pregnancy_month": 4, "symptoms": [], "services_given": []}
    with connect(write=True) as db:
        confirm_visit(db, prepare_draft(fields, households_from(db))["fields"], datetime.now(), force=True)
        row = dict(db.execute("SELECT * FROM households WHERE id = 10").fetchone())
    assert (row["pregnancy_month"], row["pregnancy_noted_on"], row["pregnancy_noted_days"]) == (4, date.today().isoformat(), 25)
    assert ages.age_estimate(row)["text"] == "4 mahine 25 din" and ages.age_estimate(row)["estimated"] is False


def test_a_different_month_replaces_the_register(client):
    set_household(pregnancy_month=4, pregnancy_noted_on=(date.today() - timedelta(days=25)).isoformat())
    fields = {"beneficiary_id": 10, "visit_type": "ANC", "pregnancy_month": 5, "symptoms": [], "services_given": []}
    with connect(write=True) as db:
        confirm_visit(db, prepare_draft(fields, households_from(db))["fields"], datetime.now(), force=True)
        row = dict(db.execute("SELECT * FROM households WHERE id = 10").fetchone())
    assert (row["pregnancy_month"], row["pregnancy_noted_days"]) == (5, 0)


def test_child_age_said_at_a_visit_sets_the_birth_date(client):
    set_household(category="newborn", pregnancy_month=None, child_dob=None, pregnancy_noted_on=None)
    fields = {"beneficiary_id": 10, "visit_type": "HBNC", "child_age_days": 37, "symptoms": [], "services_given": []}
    with connect(write=True) as db:
        confirm_visit(db, prepare_draft(fields, households_from(db))["fields"], datetime.now(), force=True)
        dob = db.execute("SELECT child_dob FROM households WHERE id = 10").fetchone()[0]
    assert dob == (date.today() - timedelta(days=37)).isoformat()
    assert mamta(client)["age_estimate"]["days"] == 37


def test_a_known_birth_date_is_not_moved_by_a_visit(client):
    before = client.get("/api/households/3").json()["household"]["child_dob"]
    fields = {"beneficiary_id": 3, "visit_type": "HBNC", "child_age_days": 30, "symptoms": [], "services_given": []}
    with connect(write=True) as db:
        confirm_visit(db, prepare_draft(fields, households_from(db))["fields"], datetime.now(), force=True)
    assert client.get("/api/households/3").json()["household"]["child_dob"] == before


def test_unsaid_month_is_prefilled_from_the_estimate_and_read_back_as_one(client):
    set_household(pregnancy_month=4, pregnancy_noted_on=(date.today() - timedelta(days=25)).isoformat())
    village = client.get("/api/households").json()
    draft = client.post("/api/visits/draft", json={"transcript": "Mamta Devi ka ANC kiya, BP check kiya"}).json()
    assert draft["fields"]["pregnancy_month"] == 4 and draft["missing"] == []
    assert "lagbhag" in draft["readback"]["text"] and "25" in draft["readback"]["text"]
    assert "pichhli baar" in draft["readback"]["text"] and "4" in draft["readback"]["text"]
    assert "लगभग" in draft["readback"]["speech"] and "पिछली बार" in draft["readback"]["speech"]
    # Said today there is nothing to estimate.
    set_household(pregnancy_noted_on=date.today().isoformat())
    today = client.post("/api/visits/draft", json={"transcript": "Mamta Devi ka ANC kiya, BP check kiya"}).json()
    assert "lagbhag" not in today["readback"]["text"]
    assert village  # the list endpoint served the households the draft was built from


def test_a_month_far_from_the_projection_is_asked_once_and_the_same_month_again_is_accepted(client):
    set_household(pregnancy_month=3, pregnancy_noted_on=(date.today() - timedelta(days=10)).isoformat())
    draft = client.post("/api/visits/draft", json={"transcript": "Mamta Devi chhe mahine, BP check kiya"}).json()
    assert draft["fields"]["pregnancy_month"] == 6
    assert draft["missing"] == ["check:pregnancy_month:3:10:6"]
    assert draft["question"]["text"] == ("Pichhli baar ke hisaab se ab lagbhag 3 mahine 10 din hona chahiye. "
                                         "6 mahine sahi hai?")
    assert "सही है" in draft["question"]["speech"]
    again = client.post(f"/api/visits/draft/{draft['draft_id']}/correct", json={"utterance": "haan chhe mahine"}).json()
    assert again["missing"] == [] and again["fields"]["pregnancy_month"] == 6
    # A different month is judged afresh.
    other = client.post(f"/api/visits/draft/{draft['draft_id']}/correct", json={"utterance": "nahi, saat mahine"}).json()
    assert other["fields"]["pregnancy_month"] == 7 and other["missing"] == ["check:pregnancy_month:3:10:7"]
    near = client.post(f"/api/visits/draft/{draft['draft_id']}/correct", json={"utterance": "nahi, paanch mahine"}).json()
    assert near["fields"]["pregnancy_month"] == 5 and near["missing"] == []  # 5 is 1.67 months from 3 m 10 d


def test_a_month_one_off_from_the_projection_is_not_asked(client):
    set_household(pregnancy_month=3, pregnancy_noted_on=(date.today() - timedelta(days=10)).isoformat())
    draft = client.post("/api/visits/draft", json={"transcript": "Mamta Devi paanch mahine, BP check kiya"}).json()
    assert draft["missing"] == []


def test_child_age_off_by_more_than_ten_days_is_asked_once(client):
    village = client.get("/api/households").json()
    rekha = next(h for h in village if h["id"] == 3)  # two days old
    first = extract("Rekha ke bachche ka bees din ka HBNC, doodh pi raha hai", village)
    assert first["fields"]["child_age_days"] == 20
    draft = draft_details(prepare_draft(first["fields"], village, candidates=first["candidates"]), village)
    assert draft["missing"] == [f"check:child_age_days:{rekha['age_estimate']['days']}:20"]
    assert draft["question"]["text"].startswith("Register ke hisaab se ab lagbhag 2 din hona chahiye.")
    repeated = prepare_draft(draft["fields"], village, prior_fields=draft["fields"])
    assert repeated["missing"] == []
    close = extract("Rekha ke bachche ka paanch din ka HBNC", village)
    assert prepare_draft(close["fields"], village)["missing"] == []  # 3 days apart


def test_correction_path_accepts_a_repeat_without_a_prior_draft_only_when_the_value_is_unchanged(client):
    village = client.get("/api/households").json()
    mamta_house = next(h for h in village if h["id"] == 10)
    first = prepare_draft(extract("Mamta Devi chhe mahine, BP check kiya", village)["fields"], village)
    corrected = apply_correction(first["fields"], "haan", village)
    assert "check:pregnancy_month:3:" in "".join(prepare_draft(corrected["fields"], village)["missing"])
    accepted = prepare_draft(corrected["fields"], village, prior_fields=first["fields"])
    assert accepted["missing"] == [] and mamta_house["age_estimate"]["kind"] == "pregnancy"


def test_voice_turn_asks_the_age_question_and_a_haan_accepts_it(client):
    from tests.test_brain import action, turn

    set_household(pregnancy_month=3, pregnancy_noted_on=(date.today() - timedelta(days=10)).isoformat())
    asked = turn(client, "Mamta Devi chhe mahine, BP check kiya")
    draft = action(asked, "show_draft")["draft"]
    assert draft["missing"] == ["check:pregnancy_month:3:10:6"] and "sahi hai?" in asked["reply"]["text"]
    accepted = turn(client, "haan", asked, "draft")
    draft = action(accepted, "show_draft")["draft"]
    assert draft["missing"] == [] and draft["fields"]["pregnancy_month"] == 6
    saved = turn(client, "haan, likh do", accepted, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["pregnancy_month"] == 6
    row = mamta(client)["age_estimate"]
    assert (row["months"], row["estimated"]) == (6, False)
