import json

import pytest

from app import events
from tests.test_workspace import make_client, record_visit  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def short_stream(monkeypatch):
    # TestClient reads a stream to its end, so end it quickly.
    monkeypatch.setattr(events, "STREAM_SECONDS", 0.2)
    monkeypatch.setattr(events, "POLL_SECONDS", 0.05)


def changes(client, since=None):
    return client.get("/api/changes", params={} if since is None else {"since": since}).json()


def sse(client, **kwargs):
    """(hello id, [(id, data)]) from one finished stream."""
    response = client.get("/api/events", **kwargs)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    hello, *rest = [dict(line.split(": ", 1) for line in block.split("\n")) for block in response.text.split("\n\n")
                    if block and not block.startswith(":")]
    assert hello["event"] == "hello"
    return int(hello["id"]), [(int(item["id"]), json.loads(item["data"])) for item in rest]


def test_writes_produce_events_and_workspaces_are_isolated(make_client):
    a, b = make_client("village-a"), make_client("village-b")
    start_a, start_b = changes(a)["cursor"], changes(b)["cursor"]
    assert changes(a)["events"] == []
    record_visit(a)
    seen = {event["type"] for event in changes(a, start_a)["events"]}
    assert {"visit", "claim"} <= seen
    assert changes(b, start_b)["events"] == []
    assert sse(b, params={"since": start_b})[1] == []


def test_alert_household_and_claim_status_events(make_client):
    client = make_client("v")
    start = changes(client)["cursor"]
    added = client.post("/api/households", json={"name": "Meena Devi", "husband_name": "Ram", "category": "eligible_couple"})
    assert added.status_code == 201, added.text
    saved = client.post("/api/visits/sync", json={
        "client_id": "c-live-1", "household_id": 6, "visit_type": "ANC", "symptoms": ["bleeding"],
        "services_given": [], "recorded_at": "2026-01-05T10:00:00"})
    assert saved.status_code == 200, saved.text
    assert {"household", "visit", "alert"} <= {event["type"] for event in changes(client, start)["events"]}
    line = next(line for line in client.get("/api/anm/claims", params={"month": "2026-01"}).json()["lines"]
                if line["status"] == "awaiting_anm")
    before = changes(client)["cursor"]
    assert client.post(f"/api/anm/claims/{line['id']}/approve").status_code == 200
    events = changes(client, before)["events"]
    assert [e["type"] for e in events] == ["claim", "notice"] and events[0]["id"] == line["id"]


def test_stream_resumes_after_reconnect(make_client):
    client = make_client("v")
    cursor, none = sse(client)
    assert none == []
    record_visit(client)  # happens while disconnected
    again, missed = sse(client, params={"since": 0}, headers={"Last-Event-ID": str(cursor)})
    assert again == cursor and [data["type"] for _, data in missed].count("visit") == 1
    assert set(missed[0][1]) == {"type", "id", "at"}
    assert sse(client, headers={"Last-Event-ID": str(missed[-1][0])})[1] == []


def test_reset_reaches_an_older_cursor(make_client):
    client = make_client("v")
    record_visit(client)
    cursor = changes(client)["cursor"]
    assert client.post("/api/workspace/reset").status_code == 200
    assert [event["type"] for event in changes(client, cursor)["events"]] == ["reset"]
