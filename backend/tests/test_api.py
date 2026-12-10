import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from types import ModuleType

import pytest
from fastapi.testclient import TestClient

from app import routes, seed
from app.db import connect
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def stub_nlu(monkeypatch):
    def result(fields, candidates=()):
        return {
            "fields": fields,
            "candidates": list(candidates),
            "missing": ["beneficiary"] if fields["beneficiary_id"] is None else [],
            "low_confidence": [],
            "source": "rules",
        }

    def extract(transcript, households):
        name = transcript.split(":")[0]
        household = next((h for h in households if h["name"] == name), None)
        fields = {
            "beneficiary_id": household["id"] if household else None,
            "beneficiary_name": name if household else None,
            "visit_type": "ANC",
            "pregnancy_month": 7,
            "child_age_days": None,
            "symptoms": ["swelling", "headache"],
            "services_given": [],
            "referral_made": False,
        }
        if name == "Rekha Kumari":
            fields.update(visit_type="HBNC", pregnancy_month=None, symptoms=["fever", "not_feeding"])
        if name == "Pooja Devi":
            services = ["fp_counselling"] if transcript.endswith(":pending") else ["fp_service_done"]
            fields.update(visit_type="FP_REFERRAL", pregnancy_month=None, symptoms=[], services_given=services)
        candidates = [
            {key: h[key] for key in ("id", "name", "name_hi", "category")}
            for h in households
            if household is None and h["name"].startswith(name + " ")
        ]
        return result(fields, candidates)

    def apply_correction(fields, utterance, households):
        if utterance == "aath mahine":
            return result({**fields, "pregnancy_month": 8})
        assert utterance == "Ramesh wali"
        household = next(h for h in households if h["husband_name"] == "Ramesh")
        return result({**fields, "beneficiary_id": household["id"], "beneficiary_name": household["name"]})

    for module_name, functions in (
        ("extract", {"extract": extract, "apply_correction": apply_correction}),
        ("intent", {"classify": lambda transcript: "hisaab" if transcript == "mera hisaab" else "unknown"}),
        ("speech", {
            "readback": lambda fields, household: {
                "text": f"{household['name'] if household else 'Didi'}, sahi hai?",
                "speech": "सही है?",
            },
            "question_for": lambda missing, candidates: (
                {"text": "Ramesh wali, Suresh wali ya Mahesh wali?", "speech": "रमेश वाली, सुरेश वाली या महेश वाली?"}
                if missing and candidates else None
            ),
        }),
    ):
        module = ModuleType(f"app.nlu.{module_name}")
        vars(module).update(functions)
        monkeypatch.setitem(sys.modules, module.__name__, module)


def make_draft(client, transcript):
    response = client.post("/api/visits/draft", json={"transcript": transcript})
    assert response.status_code == 200, response.text
    return response.json()


def test_health_without_keys(client):
    body = client.get("/api/health").json()
    assert body["ok"] is True
    assert body["sarvam"] == "missing"
    assert body["keys"] == {"sarvam": False, "gemini": False}
    assert body["providers"] == {
        "sarvam": "missing",
        "sarvam_backup": False,
        "gemini": False,
        "gemini_backup": False,
        "indicf5": False,
        "rules": True,
    }
    assert isinstance(body["version"], str) and body["version"]
    assert isinstance(body["git_sha"], str) and body["git_sha"]
    assert body["anm_pin_enabled"] is False


def test_seed_today_and_month_totals(client):
    assert client.get("/api/asha").json()["name"] == "Sunita Devi"
    households = client.get("/api/households").json()
    assert len(households) == 20
    assert "रमेश की पत्नी" in households[0]["aliases"]
    assert all(
        (h["husband_name"] or h["father_name"])
        and h["tola"] and h["landmark"] and h["age"] is not None
        for h in households
    )
    sunitas = {h["husband_name"]: h for h in households if h["name"].startswith("Sunita ")}
    assert set(sunitas) == {"Ramesh", "Suresh", "Mahesh"}
    assert sunitas["Ramesh"]["name"] == sunitas["Mahesh"]["name"] == "Sunita Devi"
    assert "Purab tola · 7 mahine pregnant" in sunitas["Ramesh"]["summary_text"]
    assert "Paschim tola · 4 mahine ka bachcha" in sunitas["Mahesh"]["summary_text"]
    assert "Mandir ke paas" in sunitas["Suresh"]["summary_text"]
    assert len([h for h in households if h["name"].startswith("Rekha ")]) == 2

    today = client.get("/api/today").json()
    expected = {
        "Rekha Kumari": "HBNC", "Anjali": "IMMUNISATION",
        "Sunita Devi": "ANC", "Pooja Devi": "FP_REFERRAL",
    }
    due = {(item["name"], item["kind"]) for item in today["items"] if item["priority"] == "due"}
    assert expected.items() <= due
    assert next(item["household_id"] for item in today["items"] if item["name"] == "Sunita Devi") == sunitas["Ramesh"]["id"]
    assert "तीसरा दिन" in today["speech"]
    assert all(name in today["text"] for name in expected)
    order = ["danger", "today", "overdue", "this_week"]
    urgencies = [item["urgency"] for item in today["items"]]
    assert set(urgencies) == set(order)
    assert urgencies == sorted(urgencies, key=order.index)
    assert today["progress"] == {
        "done": sum(item["done_today"] for item in today["items"]),
        "total": len(today["items"]),
    }
    assert all(item["why_speech"] in today["speech"] for item in today["items"][:3])
    assert all(item["name_hi"] not in today["speech"] for item in today["items"][3:])
    pooja = next(item for item in today["items"] if item["name"] == "Pooja Devi")
    assert pooja["urgency"] == "this_week" and pooja["rupees_at_stake"] == 300
    assert date.fromisoformat(pooja["due_by"]) == date.today() + timedelta(days=7)

    summary = client.get("/api/hisaab").json()
    assert summary["earned"] == 1675 == sum(
        line["amount"] for line in summary["lines"] if line["status"] in ("awaiting_anm", "approved")
    )
    assert len(summary["lines"]) == 14
    assert summary["approved"] > 0 and summary["awaiting_anm"] > 0
    # Four HBNC (₹250, day 45), Sunita's child's MR dose (₹100), two FP follow-ups (₹300 Copper-T, ₹100 Antara).
    assert summary["pending_followup_total"] == 1500
    assert len(summary["pending_followup"]) == 7
    assert summary["rate_version"] == "NHM 2025-26 dar" and summary["routine_monthly"] == 2000
    assert summary["pending_followup"][0]["reason_text"] == "Ritu Kumari ke bachche ka day-28 visit baaki hai, ₹250 atka hai."
    assert "एक हज़ार छह सौ पचहत्तर रुपये" in summary["speech"]
    assert "एक हज़ार पाँच सौ रुपये अटके हैं" in summary["speech"]
    assert not any(char.isdecimal() for char in summary["speech"])


@pytest.mark.parametrize("day", (1, 2, 3))
def test_seed_stays_in_current_month_on_first_three_days(monkeypatch, tmp_path, day):
    class EarlyDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, day)

    class EarlyDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, day, 9, tzinfo=tz)

    monkeypatch.setattr(seed, "date", EarlyDate)
    monkeypatch.setattr(routes, "date", EarlyDate)
    monkeypatch.setattr(routes, "datetime", EarlyDatetime)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    with TestClient(app) as client:
        summary = client.get("/api/hisaab", params={"month": "2026-11"}).json()
        assert summary["earned"] == 1675
        lines = client.get("/api/anm/claims", params={"month": "2026-11"}).json()["lines"]
        assert all(line["visit"]["visit_date"][:7] == "2026-11" for line in lines)
        assert {item["urgency"] for item in routes.today()["items"]} == {"danger", "today", "overdue", "this_week"}


@pytest.mark.parametrize(
    ("name", "rule_ids", "amount", "claim_speech"),
    [
        ("Sunita Devi", ["ANC-02"], 300, "क्लेम भी जुड़ गया है।"),
        # HBNC pays once on day 45, so a day-3 visit only moves the claim forward.
        ("Rekha Kumari", ["HBNC-01", "HBNC-02"], 250, "रेखा कुमारी के बच्चे की सातवें दिन की विज़िट बाकी है।"),
    ],
)
def test_confirmation_records_alerts_before_claim_speech(client, stub_nlu, name, rule_ids, amount, claim_speech):
    draft = make_draft(client, name)
    response = client.post(f"/api/visits/draft/{draft['draft_id']}/confirm")
    assert response.status_code == 200, response.text
    result = response.json()
    alerts = result["alerts"]
    assert [alert["rule_id"] for alert in alerts] == rule_ids
    assert result["speech"].startswith(" ".join(alert["speech"] for alert in alerts))
    assert result["speech"].endswith(claim_speech)
    assert result["claim_lines"][0]["amount"] == amount
    assert result["earned_total"] == 1675 + (amount if name == "Sunita Devi" else 0)
    if name == "Sunita Devi":
        summary = client.get("/api/hisaab").json()
        assert summary["text"] == (
            "Is mahine aapke ₹1,975 bante hain. ₹1,500 atka hai. Sabse pehle: Ritu Kumari ke bachche ka day-28 visit baaki hai."
        )
        assert "एक हज़ार नौ सौ पचहत्तर रुपये" in summary["speech"]

    items = client.get("/api/today").json()["items"]
    item = next(item for item in items if item["household_id"] == result["visit"]["household_id"])
    assert (item["name"], item["priority"], item["urgency"]) == (name, "red", "danger")
    assert item["done_today"]
    claim_id = result["claim_lines"][0]["id"]
    line = next(line for line in client.get("/api/anm/claims").json()["lines"] if line["id"] == claim_id)
    assert line["visit"] == result["visit"]
    assert line["alerts"] == alerts


def test_offline_sync_replays_original_result_after_approval(client, tmp_path):
    households = client.get("/api/households").json()
    household_id = next(h["id"] for h in households if h["name"] == "Lalita Devi")
    payload = {
        "client_id": "offline-uuid",
        "household_id": household_id,
        "visit_type": "ANC",
        "symptoms": [],
        "services_given": ["bp_check"],
        "recorded_at": datetime.now().astimezone().isoformat(),
    }
    def post_visit(_):
        return client.post("/api/visits/sync", json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(post_visit, range(2))
    assert first.status_code == second.status_code == 200
    assert second.json() == first.json()
    line_id = first.json()["claim_lines"][0]["id"]
    assert client.post(f"/api/anm/claims/{line_id}/approve").json()["status"] == "approved"
    second = client.post("/api/visits/sync", json=payload)
    assert second.json() == first.json()
    with sqlite3.connect(tmp_path / "asha.db") as db:
        assert db.execute("SELECT COUNT(*) FROM visits WHERE client_id = ?", (payload["client_id"],)).fetchone() == (1,)


def test_mark_referral_is_idempotent_and_visible_in_household_and_anm(client):
    response = client.post("/api/visits/sync", json={
        "client_id": "referral-visit", "household_id": 1, "visit_type": "ANC",
        "symptoms": ["bleeding"], "services_given": [], "recorded_at": datetime.now().isoformat(),
    })
    assert response.status_code == 200, response.text
    result = response.json()
    visit = result["visit"]
    visit_id = visit["id"]

    def household_alert():
        alerts = client.get("/api/households/1").json()["open_alerts"]
        return next(alert for alert in alerts if alert["visit_id"] == visit_id)

    def claim_visit():
        lines = client.get("/api/anm/claims").json()["lines"]
        return next(line["visit"] for line in lines if line["visit_id"] == visit_id)

    assert visit["referral_made"] is False
    assert household_alert()["referral_made"] is False
    assert claim_visit()["referral_made"] is False

    url = f"/api/visits/{visit_id}/referral"
    for _ in range(2):
        response = client.post(url)
        assert response.status_code == 200, response.text
        assert response.json() == {**visit, "referral_made": True}

    assert household_alert()["referral_made"] is True
    assert claim_visit() == {**visit, "referral_made": True}


def test_mark_referral_returns_404_for_unknown_visit(client):
    response = client.post("/api/visits/999999/referral")
    assert response.status_code == 404
    assert response.json() == {"error": "visit not found"}


def test_fp_followup_flips_original_line(client, stub_nlu):
    summary = client.get("/api/hisaab").json()
    original = next(line for line in summary["pending_followup"] if line["name"] == "Pooja Devi")
    another = make_draft(client, "Pooja Devi:pending")
    queued = client.post(f"/api/visits/draft/{another['draft_id']}/confirm", json={"force": True}).json()
    second_line = queued["claim_lines"][0]
    assert second_line["status"] == "condition_pending"
    keys = ("id", "visit_id", "household_id", "code", "amount")

    # The explicit duplicate override permits two FP visits on the same day.
    draft = make_draft(client, "Pooja Devi")
    url = f"/api/visits/draft/{draft['draft_id']}/confirm"
    response = client.post(url, json={"force": True})
    assert response.status_code == 200, response.text
    result = response.json()
    [line] = result["claim_lines"]
    assert line["status"] == "awaiting_anm" and {k: line[k] for k in keys} == {k: original[k] for k in keys}
    assert original["visit_id"] != result["visit"]["id"]
    summary = client.get("/api/hisaab").json()
    assert summary["earned"] == 1975
    assert summary["pending_followup_total"] == 1500
    assert len(summary["lines"]) == 15
    assert any(item["name"] == "Pooja Devi" for item in client.get("/api/today").json()["items"])

    final = make_draft(client, "Pooja Devi")
    result = client.post(f"/api/visits/draft/{final['draft_id']}/confirm", json={"force": True}).json()
    [line] = result["claim_lines"]
    assert line["status"] == "awaiting_anm" and {k: line[k] for k in keys} == {k: second_line[k] for k in keys}
    summary = client.get("/api/hisaab").json()
    assert summary["earned"] == 2275
    assert summary["pending_followup_total"] == 1200
    assert len(summary["lines"]) == 15
    assert not any(item["name"] == "Pooja Devi" for item in client.get("/api/today").json()["items"])


def test_duplicate_requires_force(client, stub_nlu):
    first_draft = make_draft(client, "Sunita Devi")
    first = client.post(f"/api/visits/draft/{first_draft['draft_id']}/confirm").json()
    next_draft = make_draft(client, "Sunita Devi")
    url = f"/api/visits/draft/{next_draft['draft_id']}/confirm"
    duplicate = client.post(url)
    assert duplicate.status_code == 409
    assert duplicate.json() == {"error": "duplicate", "existing_visit_id": first["visit"]["id"]}
    forced = client.post(url, json={"force": True})
    assert forced.status_code == 200
    assert forced.json()["visit"]["id"] != first["visit"]["id"]


def test_candidate_correction_and_intent(client, stub_nlu):
    assert client.post("/api/intent", json={"transcript": "mera hisaab"}).json() == {"intent": "hisaab"}
    draft = make_draft(client, "Sunita")
    url = f"/api/visits/draft/{draft['draft_id']}"
    assert len(draft["candidates"]) == 3
    assert draft["question"]["text"] == "Ramesh wali, Suresh wali ya Mahesh wali?"
    assert client.post(f"{url}/confirm").status_code == 409
    resolved = client.post(f"{url}/correct", json={"utterance": "Ramesh wali"}).json()
    assert resolved["question"] is None and resolved["fields"]["beneficiary_name"] == "Sunita Devi"
    corrected = client.post(f"{url}/correct", json={"utterance": "aath mahine"}).json()
    assert corrected["fields"] == {**resolved["fields"], "pregnancy_month": 8}
    assert client.post(f"{url}/confirm").json()["visit"]["pregnancy_month"] == 8


def test_household_register_details_and_direct_helpers(client):
    response = client.post("/api/households", json={
        "name": " Kavita Sharma ", "husband_name": "Mohan", "tola": "Uttar tola",
        "category": "pregnant", "pregnancy_month": 3,
    })
    assert response.status_code == 201, response.text
    household = response.json()
    household_id = household["id"]
    assert household["name"] == household["name_hi"] == "Kavita Sharma"
    assert household["summary_text"] == "Mohan ji ki patni · Uttar tola · 3 mahine pregnant"
    detail = client.get(f"/api/households/{household_id}").json()
    assert detail["household"] == household
    assert detail["recent_visits"] == detail["open_claims"] == detail["open_alerts"] == []
    assert detail["next_due"]["due_by"] == date.today().isoformat()

    draft = routes.create_draft({
        "beneficiary_id": household_id, "visit_type": "ANC", "pregnancy_month": 3,
    }, "Kavita ke ghar gayi")
    updated = routes.update_draft(draft["draft_id"], {"services_given": ["bp_check"]})
    assert updated["fields"]["services_given"] == ["bp_check"]
    assert routes.get_draft(draft["draft_id"]) == updated
    confirmed = routes.confirm(draft["draft_id"])
    detail = routes.household_detail(household_id)
    assert len(detail["recent_visits"]) == 1
    visit = detail["recent_visits"][0]
    assert all(visit[key] == value for key, value in confirmed["visit"].items())
    assert visit["summary_text"] == "ANC · 3 mahine pregnant · BP check kiya"
    assert "बीपी जाँचा" in visit["summary_speech"]
    assert detail["open_claims"] == confirmed["claim_lines"]
    assert detail["next_due"]["due_by"] == (date.today() + timedelta(days=30)).isoformat()
    assert client.get(f"/api/households/{household_id}").json() == detail
    assert client.get("/api/households/99999").status_code == 404

    nayi = routes.add_household({"name": "Rina", "father_name": "Ajit", "category": "eligible_couple"})
    assert nayi["summary_text"] == "Pita Ajit ji"


@pytest.mark.parametrize("changes", [
    {"name": "  "},
    {"category": "unknown"},
    {"husband_name": None},
    {"age": -1},
    {"pregnancy_month": None},
    {"pregnancy_month": 10},
    {"category": "child", "pregnancy_month": None},
    {"category": "child", "pregnancy_month": None, "child_dob": "2999-01-01"},
])
def test_household_input_validation(client, changes):
    valid = {"name": "Kavita Sharma", "husband_name": "Mohan", "category": "pregnant", "pregnancy_month": 3}
    response = client.post("/api/households", json={**valid, **changes})
    assert response.status_code == 422
    assert "error" in response.json()


def test_triage_uses_scheduled_dates_and_keeps_completed_vaccine_visible(client):
    today = date.today()
    with connect(write=True) as db:
        db.execute("UPDATE households SET pregnancy_month = 9 WHERE id = 1")
        db.execute("UPDATE households SET child_dob = ? WHERE id = 3", ((today - timedelta(days=3)).isoformat(),))
        db.execute(
            "INSERT INTO visits (household_id, visit_type, visit_date) VALUES (6, 'ANC', ?)",
            ((today - timedelta(days=35)).isoformat(),),
        )

    before = client.get("/api/today").json()
    assert next(item for item in before["items"] if item["household_id"] == 1)["urgency"] == "today"
    overdue = [item for item in before["items"] if item["urgency"] == "overdue" and item["household_id"] in (3, 6)]
    assert [item["household_id"] for item in overdue] == [6, 3]
    assert overdue[0]["due_by"] == (today - timedelta(days=5)).isoformat()
    assert overdue[0]["last_visit_date"] == (today - timedelta(days=35)).isoformat()
    assert "5 din" in overdue[0]["why_text"] and "पाँच दिन" in overdue[0]["why_speech"]
    assert overdue[1]["due_by"] == (today - timedelta(days=1)).isoformat()

    vaccine = client.post("/api/visits/sync", json={
        "client_id": "anjali-teeka", "household_id": 5, "visit_type": "IMMUNISATION",
        "symptoms": [], "services_given": ["vaccine_given"], "recorded_at": datetime.now().isoformat(),
    })
    assert vaccine.status_code == 200, vaccine.text
    after = client.get("/api/today").json()
    anjali = next(item for item in after["items"] if item["household_id"] == 5)
    assert anjali["done_today"] and anjali["urgency"] == "today"
    assert anjali["last_visit_date"] == today.isoformat()
    assert after["progress"] == {
        "done": before["progress"]["done"] + 1, "total": before["progress"]["total"],
    }


def test_triage_recent_alert_expires_or_clears_after_a_later_visit(client):
    red = next(item for item in routes.today()["items"] if item["urgency"] == "danger")
    with connect(write=True) as db:
        db.execute("UPDATE alerts SET created_at = ?", ((datetime.now() - timedelta(hours=49)).isoformat(),))
    assert not any(item["urgency"] == "danger" for item in routes.today()["items"])
    assert routes.household_detail(red["household_id"])["open_alerts"]

    with connect(write=True) as db:
        db.execute("UPDATE alerts SET created_at = ?", (datetime.now().isoformat(),))
    assert any(item["urgency"] == "danger" for item in routes.today()["items"])
    draft = routes.create_draft({
        "beneficiary_id": red["household_id"], "visit_type": "OTHER",
    }, "Ghar ja kar dobara dekha")
    routes.confirm(draft["draft_id"])
    assert not any(item["urgency"] == "danger" for item in routes.today()["items"])
    assert routes.household_detail(red["household_id"])["open_alerts"] == []


def test_today_uses_dated_observations_and_recorded_fp_methods(client):
    now = datetime.now()
    items = {item["household_id"]: item for item in client.get("/api/today").json()["items"]}
    observed = max(now.date().replace(day=1), now.date() - timedelta(days=1))
    when = "Aaj" if observed == now.date() else "Kal"
    assert items[10]["why_text"] == f"{when} ({observed.day} {observed:%b}) BP zyada tha — aaj dobara dekhein."
    assert "बीपी ज़्यादा था" in items[10]["why_speech"]
    assert items[3]["why_text"] == "Aaj bachche ka teesra (3) din — HBNC visit."
    assert "आज बच्चे का तीसरा दिन" in items[3]["why_speech"]
    assert items[4]["why_text"] == "Copper-T ka follow-up poora hone par ₹300 ka claim."
    assert "कॉपर-टी" in items[4]["why_speech"] and "तीन सौ रुपये" in items[4]["why_speech"]
    assert "Antara injection" in items[19]["why_text"]

    for client_id, household_id, visit_type, date_offset, codes in (
        ("high-bp", 1, "ANC", 2, ["high_bp", "headache"]),
        ("feeding-and-fever", 3, "HBNC", 0, ["fever", "not_feeding", "jaundice"]),
    ):
        response = client.post("/api/visits/sync", json={
            "client_id": client_id, "household_id": household_id, "visit_type": visit_type,
            "symptoms": codes, "services_given": [],
            "recorded_at": (now - timedelta(days=date_offset)).isoformat(),
        })
        assert response.status_code == 200, response.text
    items = {item["household_id"]: item for item in client.get("/api/today").json()["items"]}
    earlier = now.date() - timedelta(days=2)
    assert items[1]["why_text"] == f"2 din pehle ({earlier.day} {earlier:%b}) BP zyada tha — aaj dobara dekhein."
    assert "दो दिन पहले" in items[1]["why_speech"] and "बीपी ज़्यादा था" in items[1]["why_speech"]
    assert "bukhar tha aur bachcha doodh nahi pee raha tha" in items[3]["why_text"]
    assert "peela" not in items[3]["why_text"]

    with connect(write=True) as db:
        db.execute("UPDATE visits SET transcript = 'Copper-T nahi, Antara' WHERE household_id = 4")
    item = next(item for item in client.get("/api/today").json()["items"] if item["household_id"] == 4)
    assert item["why_text"] == "Family planning referral ka follow-up poora hone par ₹300 ka claim."


def test_household_detail_exposes_alert_labels_latest_three_and_upcoming_hbnc(client):
    detail = client.get("/api/households/10").json()
    visits = detail["recent_visits"]
    assert len(visits) == 3
    assert [(v["visit_date"], v["id"]) for v in visits] == sorted(
        ((v["visit_date"], v["id"]) for v in visits), reverse=True,
    )
    alert, = detail["open_alerts"]
    assert alert["date"] == visits[0]["visit_date"]
    assert alert["symptom_labels"] == [{"code": "high_bp", "text": "BP zyada tha", "speech": "बीपी ज़्यादा था"}]
    assert "BP zyada tha" in visits[0]["summary_text"]
    assert "बीपी ज़्यादा था" in visits[0]["summary_speech"]
    assert detail["next_due"]["urgency"] == "danger"

    draft = routes.create_draft({"beneficiary_id": 3, "visit_type": "HBNC"}, "Rekha ko dekha")
    routes.confirm(draft["draft_id"])
    next_due = client.get("/api/households/3").json()["next_due"]
    assert next_due["kind"] == "HBNC"
    assert next_due["due_by"] == (date.today() + timedelta(days=4)).isoformat()
    assert "saatva (7) din" in next_due["why_text"]


def test_review_query_and_print_form(client):
    summary = client.get("/api/hisaab").json()
    waiting = next(line for line in summary["lines"] if line["status"] == "awaiting_anm")
    note = "<b>Please check</b>"
    queried = client.post(f"/api/anm/claims/{waiting['id']}/query", json={"note": note})
    assert queried.json() == {**waiting, "status": "queried", "note": note}
    updated = client.get("/api/hisaab").json()
    assert updated["earned"] == summary["earned"] - waiting["amount"]

    response = client.get("/api/claim-form")
    assert response.headers["content-type"].startswith("text/html")
    assert all(label in response.text for label in (
        "Sunita Devi", "Bakraur", summary["month"], "NHM 2025-26 dar", "ANM signature", "&lt;b&gt;Please check&lt;/b&gt;",
    ))
    assert note not in response.text
    assert response.text.count("<tbody>") == 1
    assert response.text.count("<tr>") == len(summary["lines"]) + 1

    assert client.get("/api/hisaab", params={"month": "wrong"}).json() == {"error": "month must be YYYY-MM"}
    prior_month = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    assert client.get("/api/hisaab", params={"month": prior_month}).json()["earned"] == 0
