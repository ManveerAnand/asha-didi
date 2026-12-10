"""The finale laptop server restarts every few hours: a village is seeded once and then only ever kept."""
import os
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import httpx

from app import workspace
from tests.test_workspace import make_client, record_visit, visits  # noqa: F401 (fixture)

BACKEND = Path(__file__).resolve().parents[1]
VILLAGE = {"X-Demo-Workspace": "finale"}


def start_server(db_dir):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    env = {**os.environ, "DB_DIR": str(db_dir), "STATIC_DIR": str(db_dir / "no-web"),
           "SARVAM_API_KEY": "", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": ""}
    env.pop("DB_PATH", None)
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                              cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=VILLAGE, timeout=30)
    for _ in range(100):
        try:
            client.get("/api/health")
            return server, client
        except httpx.TransportError:
            time.sleep(0.2)
    server.kill()
    raise AssertionError("server did not start")


def snapshot(client):
    return {path: client.get(path).json() for path in ("/api/households", "/api/households/6", "/api/hisaab")}


def test_saved_visits_survive_a_server_restart(tmp_path):
    server, client = start_server(tmp_path)
    try:
        fresh = snapshot(client)
        added = client.post("/api/households", json={"name": "Meena Devi", "husband_name": "Ram", "category": "eligible_couple"})
        assert added.status_code == 201, added.text
        saved = client.post("/api/visits/sync", json={
            "client_id": "before-restart", "household_id": 6, "visit_type": "ANC", "symptoms": ["bleeding"],
            "services_given": ["bp_check"], "recorded_at": "2026-01-05T10:00:00"})
        assert saved.status_code == 200, saved.text
        before = snapshot(client)
        assert before != fresh
        for _ in range(2):
            server.kill()  # the hardest restart: no shutdown hooks run
            server.wait()
            client.close()
            server, client = start_server(tmp_path)
            assert snapshot(client) == before
    finally:
        client.close()
        server.kill()
        server.wait()


def test_older_village_gets_the_new_schema_and_keeps_its_visits(make_client, tmp_path):
    client = make_client("old")
    record_visit(client)
    saved = visits(client)
    with closing(sqlite3.connect(tmp_path / "old.db")) as db, db:
        for (trigger,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            db.execute(f"DROP TRIGGER {trigger}")
        db.execute("DROP TABLE changes")
    workspace._ready.clear()  # a restarted process has not seen the village yet
    assert client.get("/api/changes").status_code == 200
    assert visits(client) == saved
