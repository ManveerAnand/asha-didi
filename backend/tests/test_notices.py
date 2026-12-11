"""The claim review loop: notices to the supervisor and the ASHA, and the ASHA's answer to a question."""
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from app import claims, notices, workspace
from app.db import connect
from tests.test_workspace import make_client  # noqa: F401 (fixture)


@pytest.fixture
def client(make_client):  # noqa: F811
    return make_client("v")


def save(client, household_id=6, visit_type="ANC", symptoms=(), services=(), client_id="c-1"):
    response = client.post("/api/visits/sync", json={
        "client_id": client_id, "household_id": household_id, "visit_type": visit_type, "symptoms": list(symptoms),
        "services_given": list(services), "recorded_at": datetime.now().isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


def feed(client, side="/anm"):
    return client.get(f"/api{side}/notices").json()


def ask(client, line_id, note="BP kitna tha?"):
    response = client.post(f"/api/anm/claims/{line_id}/query", json={"note": note})
    assert response.status_code == 200, response.text


def answer(client, line_id, text="BP 120/80 tha"):
    return client.post(f"/api/claims/{line_id}/reply", json={"text": text})


def two_line_visit(client):
    """A referred danger visit: the JSY and the high-risk claim both wait for the supervisor."""
    saved = save(client, symptoms=["bleeding"], services=["referral_slip"])
    ids = [line["id"] for line in saved["claim_lines"]]
    assert len(ids) == 2
    return saved, ids


def test_seeded_village_has_no_notices(client):
    assert feed(client) == feed(client, "") == {"unread": 0, "items": []}


def test_routine_visit_asks_for_approval_once(client):
    saved = save(client)
    assert save(client) == saved  # the phone sends it again
    [item] = feed(client)["items"]
    [line] = saved["claim_lines"]
    assert item.pop("created_at").endswith("Z") and item.pop("id")
    assert item == {
        "kind": "approval", "visit_id": saved["visit"]["id"], "household_id": 6, "name": "Lalita Devi",
        "name_hi": "ललिता देवी", "visit_type": "ANC", "line_ids": [line["id"]], "amount": 300,
        "note": None, "reply": None, "read": False,
    }
    assert feed(client, "")["items"] == []


def test_visit_that_needs_nothing_makes_no_notice(client):
    saved = save(client, household_id=4, visit_type="FP_REFERRAL", services=["referral_slip"])
    assert {line["status"] for line in saved["claim_lines"]} == {"condition_pending"}
    assert feed(client) == {"unread": 0, "items": []}


def test_danger_visit_makes_one_danger_notice_for_all_its_claims(client):
    _, ids = two_line_visit(client)
    [item] = feed(client)["items"]
    assert (item["kind"], item["line_ids"], item["amount"]) == ("danger", ids, 400)


def test_danger_without_a_claim_and_a_referral_marked_later(client):
    save(client)
    saved = save(client, symptoms=["bleeding"], client_id="c-2", household_id=1)
    first = feed(client)["items"][0]
    assert (first["kind"], first["amount"]) == ("danger", sum(line["amount"] for line in saved["claim_lines"]))
    assert client.post(f"/api/visits/{saved['visit']['id']}/referral").status_code == 200
    after = feed(client)
    assert after["unread"] == 2 and len(after["items"]) == 2
    assert after["items"][0]["amount"] == first["amount"] + claims.rate("HRP_VISIT")


def test_approval_tells_the_asha_and_reads_the_supervisors_notice(client):
    [line] = save(client)["claim_lines"]
    for _ in range(2):  # a second tap changes nothing
        assert client.post(f"/api/anm/claims/{line['id']}/approve").json()["status"] == "approved"
    asha = feed(client, "")
    assert asha["unread"] == 1
    assert [(i["kind"], i["line_ids"], i["amount"]) for i in asha["items"]] == [("approved", [line["id"]], 300)]
    assert feed(client)["unread"] == 0 and feed(client)["items"][0]["read"] is True


def test_claims_of_one_visit_share_a_notice_and_danger_is_never_auto_read(client):
    _, ids = two_line_visit(client)
    for line_id in ids:
        client.post(f"/api/anm/claims/{line_id}/approve")
    [approved] = feed(client, "")["items"]
    assert (approved["kind"], approved["line_ids"], approved["amount"]) == ("approved", ids, 400)
    assert [(i["kind"], i["read"]) for i in feed(client)["items"]] == [("danger", False)]


def test_question_answer_and_approval(client):
    [line] = save(client)["claim_lines"]
    ask(client, line["id"])
    asha = feed(client, "")
    assert [(i["kind"], i["note"], i["reply"], i["read"]) for i in asha["items"]] == [("query", "BP kitna tha?", None, False)]
    assert feed(client)["unread"] == 0

    updated = answer(client, line["id"], "  BP 120/80 tha  ").json()
    assert (updated["status"], updated["note"], updated["reply"]) == ("awaiting_anm", "BP kitna tha?", "BP 120/80 tha")
    assert feed(client, "")["unread"] == 0  # answering reads the question
    supervisor = feed(client)
    assert supervisor["unread"] == 1
    assert (supervisor["items"][0]["kind"], supervisor["items"][0]["note"], supervisor["items"][0]["reply"]) == (
        "answered", "BP kitna tha?", "BP 120/80 tha")
    for path in ("/api/hisaab", "/api/anm/claims"):
        found = next(item for item in client.get(path).json()["lines"] if item["id"] == line["id"])
        assert found["reply"] == "BP 120/80 tha"
    assert "BP kitna tha? — BP 120/80 tha" in client.get("/api/claim-form").text

    ask(client, line["id"], "Aur wazan?")  # a new question starts without the old answer
    current = next(item for item in client.get("/api/hisaab").json()["lines"] if item["id"] == line["id"])
    assert (current["status"], current["note"], current["reply"]) == ("queried", "Aur wazan?", None)
    assert answer(client, line["id"], "48 kilo").status_code == 200
    done = client.post(f"/api/anm/claims/{line['id']}/approve").json()
    assert (done["status"], done["note"], done["reply"]) == ("approved", "Aur wazan?", "48 kilo")
    assert feed(client)["unread"] == 0


def test_reply_only_to_an_open_question(client):
    [line] = save(client)["claim_lines"]
    assert answer(client, line["id"]).status_code == 409  # not asked yet
    assert answer(client, 999999).status_code == 404
    ask(client, line["id"])
    for text in ("", "   ", "x" * 501):
        assert answer(client, line["id"], text).status_code == 422
    assert answer(client, line["id"], "x" * 500).status_code == 200
    assert answer(client, line["id"]).status_code == 409  # answered already
    client.post(f"/api/anm/claims/{line['id']}/approve")
    assert answer(client, line["id"]).status_code == 409
    assert len([i for i in feed(client)["items"] if i["kind"] == "answered"]) == 1


def test_each_side_reads_only_its_own(client):
    [line] = save(client)["claim_lines"]
    client.post(f"/api/anm/claims/{line['id']}/approve")
    save(client, household_id=1, client_id="c-2")
    mine, hers = feed(client, "")["items"][0]["id"], feed(client)["items"][0]["id"]
    assert client.post("/api/notices/read", json={"ids": [hers]}).json() == {"unread": 1}
    assert client.post("/api/anm/notices/read", json={"ids": [mine]}).json() == {"unread": 1}
    assert client.post("/api/anm/notices/read", json={"ids": [hers, 999]}).json() == {"unread": 0}
    assert client.post("/api/notices/read", json={"ids": [mine]}).json() == {"unread": 0}
    assert client.post("/api/notices/read", json={"ids": [2**70]}).status_code == 422


def test_feed_is_newest_first_and_keeps_an_old_unread_danger(client, monkeypatch):
    monkeypatch.setattr(notices, "LIMIT", 2)
    save(client, symptoms=["bleeding"])
    for n, household in enumerate((1, 7, 8)):
        save(client, household_id=household, client_id=f"c-{n + 2}", services=["bp_check"])
    result = feed(client)
    kinds = [item["kind"] for item in result["items"]]
    assert result["unread"] >= 2 and len(kinds) == 2 and kinds[-1] == "danger"


def test_pin_guards_the_supervisor_side_only(client, monkeypatch):
    monkeypatch.setenv("ANM_PIN", "4321")
    assert client.get("/api/anm/notices").status_code == 401
    assert client.post("/api/anm/notices/read", json={"ids": []}).status_code == 401
    assert client.get("/api/anm/notices", headers={"X-ANM-Pin": "4321"}).status_code == 200
    assert client.get("/api/notices").status_code == 200


def test_a_notice_wakes_the_live_feed(client):
    cursor = client.get("/api/changes").json()["cursor"]
    save(client)
    assert "notice" in {e["type"] for e in client.get("/api/changes", params={"since": cursor}).json()["events"]}


def test_old_village_upgrades_in_place(client, make_client, tmp_path):  # noqa: F811
    [line] = save(client)["claim_lines"]
    client.post("/api/faces", json={"name": "Sunita", "role": "asha", "descriptor": [0.1] * 128})
    before = client.get("/api/hisaab").json()["earned"]
    with closing(sqlite3.connect(tmp_path / "v.db")) as db, db:  # as a build without the review loop left it
        db.execute("DROP TRIGGER changes_notice")
        db.execute("DROP TABLE notices")
        db.execute("ALTER TABLE claim_lines DROP COLUMN reply")
    workspace._ready.clear()
    again = make_client("v")
    assert feed(again) == {"unread": 0, "items": []}
    assert again.get("/api/hisaab").json()["earned"] == before
    assert [face["name"] for face in again.get("/api/faces").json()] == ["Sunita"]
    ask(again, line["id"])
    assert answer(again, line["id"]).status_code == 200
    assert feed(again)["unread"] == 1


def test_reset_clears_notices(client):
    save(client)
    assert client.post("/api/workspace/reset").status_code == 200
    assert feed(client) == {"unread": 0, "items": []}


def test_single_file_erase_clears_notices(client, monkeypatch, tmp_path):
    save(client)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "v.db"))
    monkeypatch.delenv("DB_DIR")
    assert client.delete("/api/workspace").status_code == 200
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM notices").fetchone()[0] == 0


def test_visit_report_holds_what_the_supervisor_needs(client, monkeypatch):
    earlier = client.get("/api/households/7").json()["recent_visits"]  # seeded ANC visits
    saved = save(client, household_id=7, symptoms=["bleeding"], services=["referral_slip"])
    visit_id = saved["visit"]["id"]
    report = client.get(f"/api/anm/visits/{visit_id}").json()
    assert report["visit"] == saved["visit"] and report["household"]["husband_name"] == "Deepak"
    assert [alert["rule_id"] for alert in report["alerts"]] == [alert["rule_id"] for alert in saved["alerts"]]
    assert [line["id"] for line in report["lines"]] == [line["id"] for line in saved["claim_lines"]]
    assert [visit["id"] for visit in report["earlier"]][:3] == [visit["id"] for visit in earlier] and visit_id not in earlier
    assert client.get("/api/anm/visits/999999").status_code == 404
    urgent = next(item for item in client.get("/api/today").json()["items"] if item["household_id"] == 7)
    assert urgent["visit_id"] == visit_id
    monkeypatch.setenv("ANM_PIN", "4321")
    assert client.get(f"/api/anm/visits/{visit_id}").status_code == 401


def test_claim_completed_by_a_later_visit_opens_that_visit(client):
    """Pooja's referral line keeps its first visit, but the service visit is what the supervisor approves."""
    saved = save(client, household_id=4, visit_type="FP_REFERRAL", services=["fp_service_done"])
    [line] = saved["claim_lines"]
    service = saved["visit"]["id"]
    assert line["visit_id"] != service
    listed = next(item for item in client.get("/api/anm/claims").json()["lines"] if item["id"] == line["id"])
    assert listed["visit"]["id"] == service
    assert [item["id"] for item in client.get(f"/api/anm/visits/{service}").json()["lines"]] == [line["id"]]
    assert client.get(f"/api/anm/visits/{line['visit_id']}").json()["lines"] == []
    ask(client, line["id"])
    assert feed(client, "")["items"][0]["visit_id"] == service
