"""A supervisor's sector: her home ASHA, three seeded ASHAs with their own registers, and any phone that joins."""
from fastapi.testclient import TestClient

from app import workspace
from app.main import app


def test_sector_lists_each_asha_with_her_own_register(monkeypatch, tmp_path):
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("DB_DIR", str(tmp_path))
    monkeypatch.setenv("ANM_PIN", "")
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    workspace._ready.clear()
    workspace._template_stamp = None
    with TestClient(app) as client:
        sector = client.get("/api/anm/sector", headers={"X-Demo-Workspace": "sec"}).json()
        assert [a["ws"] for a in sector["ashas"]] == ["sec", "sec--rinki", "sec--pushpa", "sec--anita"]
        assert len({a["name"] for a in sector["ashas"]}) == 4
        assert len({a["village"] for a in sector["ashas"]}) == 4
        assert len({(a["pending"], a["pending_count"]) for a in sector["ashas"]}) > 1  # not four copies of one board
        assert all(a["danger"] >= 1 for a in sector["ashas"])

        home = {h["name"] for h in client.get("/api/households", headers={"X-Demo-Workspace": "sec"}).json()}
        rinki = {h["name"] for h in client.get("/api/households", headers={"X-Demo-Workspace": "sec--rinki"}).json()}
        assert "Mamta Devi" in home and "Kanchan Devi" in rinki and "Mamta Devi" not in rinki
        assert "Lalita Devi" in rinki  # the tour's practice name stays in every register

        client.get("/api/households", headers={"X-Demo-Workspace": "sec--a1b2c3"})  # a judge's phone joins
        joined = client.get("/api/anm/sector", headers={"X-Demo-Workspace": "sec--a1b2c3"}).json()
        assert joined["home"] == "sec" and joined["ashas"][-1]["ws"] == "sec--a1b2c3"
        assert joined["version"] and joined["version"].count(".") == 4
