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
    assert client.get("/api/health").json() == {
        "ok": True,
        "keys": {"sarvam": False, "gemini": False},
        "version": "0.1",
    }


def test_seed_today_and_month_totals(client):
    assert client.get("/api/asha").json()["name"] == "Meena Devi"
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
    due = {item["name"]: item["kind"] for item in today["items"] if item["priority"] == "due"}
    assert expected.items() <= due.items()
    assert next(item["household_id"] for item in today["items"] if item["name"] == "Sunita Devi") == sunitas["Ramesh"]["id"]
    assert "तीसरे दिन" in today["speech"]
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
    assert summary["earned"] == 3350 == sum(
        line["amount"] for line in summary["lines"] if line["status"] in ("awaiting_anm", "approved")
    )
    assert len(summary["lines"]) == 44
    assert summary["approved"] > 0 and summary["awaiting_anm"] > 0
    assert summary["pending_followup_total"] == 600
    assert len(summary["pending_followup"]) == 2
    assert "तीन हज़ार तीन सौ पचास रुपये" in summary["speech"]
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
        assert summary["earned"] == 3350
        lines = client.get("/api/anm/claims", params={"month": "2026-11"}).json()["lines"]
        assert all(line["visit"]["visit_date"][:7] == "2026-11" for line in lines)
        assert {item["urgency"] for item in routes.today()["items"]} == {"danger", "today", "overdue", "this_week"}


@pytest.mark.parametrize(
    ("name", "rule_ids", "amount"),
    [
        ("Sunita Devi", ["ANC-02"], 100),
        ("Rekha Kumari", ["HBNC-01", "HBNC-02"], 50),
    ],
)
def test_confirmation_records_alerts_before_claim_speech(client, stub_nlu, name, rule_ids, amount):
    draft = make_draft(client, name)
    response = client.post(f"/api/visits/draft/{draft['draft_id']}/confirm")
    assert response.status_code == 200, response.text
    result = response.json()
    alerts = result["alerts"]
    assert [alert["rule_id"] for alert in alerts] == rule_ids
    assert result["speech"].startswith(" ".join(alert["speech"] for alert in alerts))
    assert result["speech"].endswith("विज़िट आपके क्लेम में जुड़ गई।")
    assert result["claim_lines"][0]["amount"] == amount
    assert result["earned_total"] == 3350 + amount
    if name == "Sunita Devi":
        summary = client.get("/api/hisaab").json()
        assert summary["text"] == "Didi, is mahine aapke ₹3,450 bante hain. Do family planning referral pending hain."
        assert "तीन हज़ार चार सौ पचास रुपये" in summary["speech"]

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


def test_fp_followup_flips_original_line(client, stub_nlu):
    summary = client.get("/api/hisaab").json()
    original = next(line for line in summary["pending_followup"] if line["name"] == "Pooja Devi")
    another = make_draft(client, "Pooja Devi:pending")
    queued = client.post(f"/api/visits/draft/{another['draft_id']}/confirm", json={"force": True}).json()
    second_line = queued["claim_lines"][0]
    assert second_line["status"] == "pending_followup"

    # The explicit duplicate override permits two FP visits on the same day.
    draft = make_draft(client, "Pooja Devi")
    url = f"/api/visits/draft/{draft['draft_id']}/confirm"
    response = client.post(url, json={"force": True})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["claim_lines"] == [{**original, "status": "awaiting_anm"}]
    assert original["visit_id"] != result["visit"]["id"]
    summary = client.get("/api/hisaab").json()
    assert summary["earned"] == 3650
    assert summary["pending_followup_total"] == 600
    assert len(summary["lines"]) == 45
    assert any(item["name"] == "Pooja Devi" for item in client.get("/api/today").json()["items"])

    final = make_draft(client, "Pooja Devi")
    result = client.post(f"/api/visits/draft/{final['draft_id']}/confirm", json={"force": True}).json()
    assert result["claim_lines"] == [{**second_line, "status": "awaiting_anm"}]
    summary = client.get("/api/hisaab").json()
    assert summary["earned"] == 3950
    assert summary["pending_followup_total"] == 300
    assert len(summary["lines"]) == 45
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
    assert client.get(f"/api/households/{household_id}").json() == {
        "household": household, "recent_visits": [], "open_claims": [],
    }

    draft = routes.create_draft({
        "beneficiary_id": household_id, "visit_type": "ANC", "pregnancy_month": 3,
    }, "Kavita ke ghar gayi")
    updated = routes.update_draft(draft["draft_id"], {"services_given": ["bp_check"]})
    assert updated["fields"]["services_given"] == ["bp_check"]
    assert routes.get_draft(draft["draft_id"]) == updated
    confirmed = routes.confirm(draft["draft_id"])
    detail = routes.household_detail(household_id)
    assert detail["recent_visits"] == [confirmed["visit"]]
    assert detail["open_claims"] == confirmed["claim_lines"]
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
    overdue = [item for item in before["items"] if item["urgency"] == "overdue"]
    assert [item["household_id"] for item in overdue][:2] == [6, 3]
    assert overdue[0]["due_by"] == (today - timedelta(days=5)).isoformat()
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
    assert after["progress"] == {
        "done": before["progress"]["done"] + 1, "total": before["progress"]["total"],
    }


def test_triage_recent_alert_expires_or_clears_after_a_later_visit(client):
    red = next(item for item in routes.today()["items"] if item["urgency"] == "danger")
    with connect(write=True) as db:
        db.execute("UPDATE alerts SET created_at = ?", ((datetime.now() - timedelta(hours=49)).isoformat(),))
    assert not any(item["urgency"] == "danger" for item in routes.today()["items"])

    with connect(write=True) as db:
        db.execute("UPDATE alerts SET created_at = ?", (datetime.now().isoformat(),))
    assert any(item["urgency"] == "danger" for item in routes.today()["items"])
    draft = routes.create_draft({
        "beneficiary_id": red["household_id"], "visit_type": "OTHER",
    }, "Ghar ja kar dobara dekha")
    routes.confirm(draft["draft_id"])
    assert not any(item["urgency"] == "danger" for item in routes.today()["items"])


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
        "Meena Devi", "Bakraur", summary["month"], "SAMPLE rates", "ANM signature", "&lt;b&gt;Please check&lt;/b&gt;",
    ))
    assert note not in response.text
    assert response.text.count("<tbody>") == 1
    assert response.text.count("<tr>") == len(summary["lines"]) + 1

    assert client.get("/api/hisaab", params={"month": "wrong"}).json() == {"error": "month must be YYYY-MM"}
    prior_month = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    assert client.get("/api/hisaab", params={"month": prior_month}).json()["earned"] == 0
