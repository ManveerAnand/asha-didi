"""Tests for security headers, CSP, rate limiting, body limits, structured PHI-safe logging,
ANM PIN gate, DATA_RETENTION_DAYS, DELETE /api/workspace, and SQLite online backup.
"""
import json
import logging
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import security, workspace
from app.main import app

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import backup_db


@pytest.fixture(autouse=True)
def reset_limiter():
    security.reset_limiters()
    yield
    security.reset_limiters()


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "sec.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY", "ANM_PIN", "RATE_LIMIT_CONVERSE"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


def test_security_headers_csp_and_request_id(client):
    resp = client.get("/api/health", headers={"X-Request-ID": "req-abc-123"})
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "microphone=(self)" in resp.headers["permissions-policy"]
    assert "camera=(self)" in resp.headers["permissions-policy"]  # face scan
    csp = resp.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "worker-src 'self' blob:" in csp
    assert "media-src 'self' blob: data:" in csp
    assert "frame-ancestors 'none'" in csp
    assert resp.headers["x-request-id"] == "req-abc-123"


def test_rate_limiting_returns_429_with_retry_after_and_hindi_reply(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_CONVERSE", "2")
    for _ in range(2):
        ok = client.post("/api/converse", json={"transcript": "mera hisaab", "screen": "home"})
        assert ok.status_code == 200
    blocked = client.post("/api/converse", json={"transcript": "mera hisaab", "screen": "home"})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    body = blocked.json()
    assert body["error"] == "rate_limited"
    assert "speech" in body and "text" in body


def test_global_body_size_limit_rejects_oversized_json(client):
    huge = b'{"transcript":"' + b"a" * (security.MAX_JSON_BODY_BYTES + 100) + b'"}'
    resp = client.post("/api/converse", content=huge, headers={"Content-Type": "application/json"})
    assert resp.status_code == 413
    assert resp.json()["error"] == "request too large"


def test_structured_json_logs_include_request_id_and_never_log_phi(client, caplog):
    secret_utterance = "Lalita Devi, chaar mahine, BP 150/95, iron ki goli di"
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        resp = client.post(
            "/api/converse",
            json={"transcript": secret_utterance, "screen": "home"},
            headers={"X-Request-ID": "trace-42"},
        )
    assert resp.status_code == 200
    converse_logs = [json.loads(r.getMessage()) for r in caplog.records if '"event":"converse"' in r.getMessage()]
    assert converse_logs, "expected structured JSON converse log"
    entry = converse_logs[-1]
    assert entry["request_id"] == "trace-42"
    assert entry["brain"] == "rules"
    assert "Lalita" not in caplog.text
    assert "150/95" not in caplog.text

    # Redaction helper scrubs forbidden keys explicitly.
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        security.log_event("audit_check", transcript="Sunita ko khoon aa raha hai", api_key="sk-secret", count=1)
    assert "Sunita" not in caplog.text
    assert "sk-secret" not in caplog.text
    assert "[REDACTED]" in caplog.text


def test_anm_pin_protection_when_configured(client, monkeypatch):
    # Open when ANM_PIN is unset
    assert client.get("/api/anm/claims").status_code == 200

    # Protected when ANM_PIN is set
    monkeypatch.setenv("ANM_PIN", "4321")
    assert client.get("/api/health").json()["anm_pin_enabled"] is True

    no_pin = client.get("/api/anm/claims")
    assert no_pin.status_code == 401
    assert no_pin.json()["error"] == "anm_pin_required"

    wrong_pin = client.get("/api/anm/claims", headers={"X-ANM-Pin": "0000"})
    assert wrong_pin.status_code == 401

    ok = client.get("/api/anm/claims", headers={"X-ANM-Pin": "4321"})
    assert ok.status_code == 200
    line_id = next(l["id"] for l in ok.json()["lines"] if l["status"] == "awaiting_anm")

    assert client.post(f"/api/anm/claims/{line_id}/approve").status_code == 401
    assert client.post(f"/api/anm/claims/{line_id}/approve", headers={"X-ANM-Pin": "4321"}).status_code == 200


def test_delete_workspace_and_retention_days(monkeypatch, tmp_path):
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("DB_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("DATA_RETENTION_DAYS", "7")
    assert workspace.retention_seconds() == 7 * 86400

    with TestClient(app) as api:
        headers = {"X-Demo-Workspace": "erase-me"}
        assert api.get("/api/households", headers=headers).status_code == 200
        db_file = tmp_path / "ws" / "erase-me.db"
        assert db_file.is_file()

        deleted = api.delete("/api/workspace", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json() == {"ok": True, "deleted": True}
        assert deleted.headers.get("clear-site-data") == '"storage"'
        assert not db_file.exists()

    # Verify DATA_RETENTION_DAYS controls sweep()
    old_file = tmp_path / "ws" / "old-ws.db"
    old_file.parent.mkdir(parents=True, exist_ok=True)
    old_file.write_bytes(b"")
    ten_days_ago = time.time() - 10 * 86400
    os.utime(old_file, (ten_days_ago, ten_days_ago))
    workspace.sweep()
    assert not old_file.exists()


def test_sqlite_online_backup_and_anonymized_summary(client, tmp_path):
    src = tmp_path / "sec.db"
    assert src.is_file()
    dest = tmp_path / "backups"
    summary_path = tmp_path / "summary.json"
    backed_up = backup_db.run_backup(src, dest, summary_path)
    assert len(backed_up) == 1 and backed_up[0].is_file()

    # Verify backup DB is readable and has the seeded households.
    with sqlite3.connect(backed_up[0]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM households").fetchone()[0] == 20

    # Verify summary JSON has counts and ZERO PHI (no names/transcripts).
    summary_text = summary_path.read_text(encoding="utf-8")
    summary = json.loads(summary_text)
    assert summary["databases"][0]["households"] == 20
    assert "Sunita" not in summary_text
    assert "Lalita" not in summary_text


def test_rate_limiter_keys_on_rightmost_ip_and_ignores_workspace_header(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_CONVERSE", "2")
    # Rotating X-Demo-Workspace and spoofing leftmost X-Forwarded-For must NOT bypass the IP rate limit.
    r1 = client.post(
        "/api/converse",
        json={"transcript": "mera hisaab", "screen": "home"},
        headers={"X-Demo-Workspace": "ws-one", "X-Forwarded-For": "1.1.1.1, 203.0.113.9"},
    )
    r2 = client.post(
        "/api/converse",
        json={"transcript": "mera hisaab", "screen": "home"},
        headers={"X-Demo-Workspace": "ws-two", "X-Forwarded-For": "2.2.2.2, 203.0.113.9"},
    )
    r3 = client.post(
        "/api/converse",
        json={"transcript": "mera hisaab", "screen": "home"},
        headers={"X-Demo-Workspace": "ws-three", "X-Forwarded-For": "3.3.3.3, 203.0.113.9"},
    )
    assert r1.status_code == 200 and r2.status_code == 200
    assert r3.status_code == 429


def test_anm_pin_brute_force_locks_out_after_five_wrong_attempts(client, monkeypatch):
    monkeypatch.setenv("ANM_PIN", "4321")
    for _ in range(5):
        resp = client.get("/api/anm/claims", headers={"X-ANM-Pin": "9999"})
        assert resp.status_code == 401
    locked = client.get("/api/anm/claims", headers={"X-ANM-Pin": "9999"})
    assert locked.status_code == 429
    assert locked.json()["error"] == "anm_pin_locked"
    assert int(locked.headers["retry-after"]) >= 1


def test_cors_allows_configured_origin_and_blocks_third_party(client):
    good = client.get("/api/health", headers={"Origin": "https://asha-didi.onrender.com"})
    assert good.headers.get("access-control-allow-origin") == "https://asha-didi.onrender.com"
    native = client.get("/api/health", headers={"Origin": "https://localhost"})
    assert native.headers.get("access-control-allow-origin") == "https://localhost"
    bad = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_chunked_oversized_body_without_content_length_returns_413(client):
    def chunks():
        yield b'{"transcript":"'
        for _ in range(60):
            yield b"a" * 10_000
        yield b'"}'

    resp = client.post("/api/converse", content=chunks(), headers={"Content-Type": "application/json"})
    assert resp.status_code == 413
    assert resp.json()["error"] == "request too large"
