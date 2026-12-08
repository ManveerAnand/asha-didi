import os
import time

import pytest
from fastapi.testclient import TestClient

from app import workspace
from app.main import app


@pytest.fixture
def make_client(monkeypatch, tmp_path):
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("DB_DIR", str(tmp_path))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    workspace._ready.clear()
    clients = []

    def make(ws=None):
        client = TestClient(app, headers={"X-Demo-Workspace": ws} if ws else {})
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def record_visit(client):
    reply = client.post("/api/converse", json={"transcript": "Lalita, chaar mahine, BP check kiya, iron ki goli di"}).json()
    done = client.post("/api/converse", json={"session_id": reply["session_id"], "transcript": "haan save karo", "screen": "draft"}).json()
    assert any(action["type"] == "confirmed" for action in done["actions"]), done


def visits(client):
    return len(client.get("/api/households/6").json()["recent_visits"])


def test_workspaces_are_isolated(make_client, tmp_path):
    a, b = make_client("village-a"), make_client("village-b")
    before = b.get("/api/hisaab").json()["earned"]
    base = visits(b)
    record_visit(a)
    assert visits(a) == base + 1
    assert visits(b) == base
    assert b.get("/api/hisaab").json()["earned"] == before
    assert a.get("/api/hisaab").json()["earned"] == before + 300
    assert {p.name for p in tmp_path.glob("*.db")} == {"village-a.db", "village-b.db"}


def test_demo_name_is_shared_and_cookie_gives_private_village(make_client, tmp_path):
    first, second = make_client("jury"), make_client("jury")
    base = visits(second)
    record_visit(first)
    assert visits(second) == base + 1

    anonymous = make_client()
    response = anonymous.get("/api/today")
    ws = response.cookies.get("asha_ws")
    assert workspace.clean(ws) and ws != "jury"
    assert "samesite=lax" in response.headers["set-cookie"].lower()
    assert visits(anonymous) == base  # cookie kept by the client: same private village
    assert anonymous.get("/api/today").cookies.get("asha_ws") is None
    assert (tmp_path / f"{ws}.db").exists()


def test_invalid_header_never_uses_a_shared_db(make_client, tmp_path):
    client = make_client("../../etc/passwd")
    response = client.get("/api/today")
    ws = response.cookies.get("asha_ws")
    assert workspace.clean(ws)
    assert [p.stem for p in tmp_path.glob("*.db")] == [ws]


def test_reset_only_touches_its_own_workspace(make_client):
    a, b = make_client("a"), make_client("b")
    base = visits(a)
    record_visit(a)
    record_visit(b)
    assert a.post("/api/workspace/reset").json() == {"ok": True}
    assert visits(a) == base
    assert visits(b) == base + 1


def test_sweep_deletes_idle_and_caps_count(make_client, tmp_path, monkeypatch):
    make_client("old").get("/api/today")
    make_client("fresh").get("/api/today")
    stale = time.time() - workspace.IDLE_SECONDS - 60
    os.utime(tmp_path / "old.db", (stale, stale))
    workspace.sweep()
    assert not (tmp_path / "old.db").exists()
    assert (tmp_path / "fresh.db").exists()

    monkeypatch.setattr(workspace, "MAX_WORKSPACES", 1)
    make_client("newest").get("/api/today")
    os.utime(tmp_path / "fresh.db", (time.time() - 100, time.time() - 100))
    workspace.sweep()
    assert [p.stem for p in tmp_path.glob("*.db")] == ["newest"]
    # A swept workspace is re-created and seeded on its next request.
    assert make_client("old").get("/api/today").status_code == 200


def test_workspaces_use_wal_mode_and_template_copy(make_client, tmp_path):
    import sqlite3

    client = make_client("wal-check")
    assert client.get("/api/today").status_code == 200
    assert (tmp_path / "_template.sqlite").is_file()
    with sqlite3.connect(tmp_path / "wal-check.db") as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_wiped_disk_reseeds_demo_on_boot(monkeypatch, tmp_path):
    """Simulates a Render Free ephemeral disk wipe + fresh boot."""
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("DB_DIR", str(tmp_path))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    workspace._ready.clear()
    workspace._template_stamp = None

    # 1. First boot seeds template and creates a visitor workspace.
    with TestClient(app, headers={"X-Demo-Workspace": "finale"}) as client:
        assert (tmp_path / "_template.sqlite").is_file()
        today_before = client.get("/api/today").json()
        assert len(today_before["items"]) >= 5
        households_before = client.get("/api/households").json()
        assert len(households_before) == 20

    # 2. Wipe entire DB_DIR (as on Render Free spin-down / container restart) and reset in-process state.
    for path in list(tmp_path.iterdir()):
        path.unlink()
    assert list(tmp_path.iterdir()) == []
    workspace._ready.clear()
    workspace._template_stamp = None

    # 3. Rebooting app re-creates template on lifespan startup and serves full demo data.
    with TestClient(app, headers={"X-Demo-Workspace": "finale"}) as client:
        assert (tmp_path / "_template.sqlite").is_file()
        today = client.get("/api/today").json()
        households = client.get("/api/households").json()
        hisaab = client.get("/api/hisaab").json()
        assert len(households) == 20
        assert len(today["items"]) == len(today_before["items"])
        assert hisaab["earned"] > 0
