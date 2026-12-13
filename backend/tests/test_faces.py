import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    with TestClient(app) as test_client:
        yield test_client


def face(name="Sunita", role="asha", value=0.1):
    return {"name": name, "role": role, "descriptor": [value] * 128}


def test_enrol_list_replace_delete(client):
    assert client.get("/api/faces").json() == []
    assert client.post("/api/faces", json=face()).status_code == 201
    assert client.post("/api/faces", json=face("Meena", "supervisor", -0.2)).status_code == 201
    client.post("/api/faces", json=face(value=0.3))  # same person again replaces
    assert client.get("/api/faces").json() == [face("Meena", "supervisor", -0.2), face(value=0.3)]
    assert client.delete("/api/faces").json() == {"ok": True}
    assert client.get("/api/faces").json() == []


@pytest.mark.parametrize("body", [
    {**face(), "image": "data:image/jpeg;base64,AAAA"},
    {**face(), "descriptor": [0.1] * 127},
    {**face(), "descriptor": [9.0] * 128},
    {**face(), "name": ""},
    {**face(), "role": "admin"},
])
def test_rejects_anything_but_a_named_descriptor(client, body):
    assert client.post("/api/faces", json=body).status_code == 422
    assert client.get("/api/faces").json() == []


def test_the_list_is_capped(client):
    for number in range(23):
        client.post("/api/faces", json=face(f"p{number}", value=number / 20 - 0.6))  # 0.05 apart: different people
    names = [item["name"] for item in client.get("/api/faces").json()]
    assert len(names) == 20 and names[-1] == "p22" and "p0" not in names


def test_erasing_the_workspace_erases_faces(client):
    client.post("/api/faces", json=face())
    assert client.delete("/api/workspace").status_code == 200
    assert client.get("/api/faces").json() == []


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_match_threshold_on_real_descriptors():
    result = subprocess.run(["node", "--experimental-strip-types", str(ROOT / "web" / "qa" / "face_match_test.ts")],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_rename_keeps_the_face_and_replaces_a_clash(client):
    client.post("/api/faces", json=face("तो मैंने already"))
    client.post("/api/faces", json=face("Manveer", value=0.4))  # an older face already under the new name
    client.post("/api/faces", json=face("Meena", "supervisor", -0.2))
    body = {"role": "asha", "old": "तो मैंने already", "name": " Manveer "}
    assert client.post("/api/faces/rename", json=body).json() == {"ok": True}
    assert client.get("/api/faces").json() == [face("Manveer"), face("Meena", "supervisor", -0.2)]
    assert client.post("/api/faces/rename", json={**body, "name": "   "}).status_code == 422


def test_one_person_keeps_one_identity(client):
    client.post("/api/faces", json=face("Manveer", "supervisor", 0.10))
    client.post("/api/faces", json=face("Junk name", "asha", 0.11))  # same face, distance 0.11: replaces
    client.post("/api/faces", json=face("Rinki", "asha", 0.50))  # different person: kept
    assert [(f["name"], f["role"]) for f in client.get("/api/faces").json()] == [("Junk name", "asha"), ("Rinki", "asha")]
