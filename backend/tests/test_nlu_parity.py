"""The offline TypeScript extractor (web/src/nlu) must read a visit exactly like app/nlu does."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.nlu.extract import extract
from app.routes import draft_details, prepare_draft

ROOT = Path(__file__).resolve().parents[2]
UTTERANCES = json.loads((Path(__file__).parent / "fixtures" / "offline_utterances.json").read_text(encoding="utf-8"))
KEYS = ("fields", "candidates", "missing", "low_confidence", "readback", "question")


@pytest.fixture
def village(tmp_path, monkeypatch):
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "parity.db"))
    monkeypatch.delenv("DB_DIR", raising=False)
    with TestClient(app) as client:
        return client.get("/api/households").json()


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript extractor")
def test_typescript_extractor_matches_python(village):
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "nlu_parity.ts")],
        input=json.dumps({"utterances": UTTERANCES, "households": village}), capture_output=True,
        text=True, encoding="utf-8", check=True, timeout=60,
    )
    drafts = json.loads(run.stdout)
    mismatches = []
    for transcript, offline in zip(UTTERANCES, drafts, strict=True):
        result = extract(transcript, village)
        expected = draft_details(prepare_draft(result["fields"], village, candidates=result["candidates"],
                                               missing=result["missing"], low_confidence=result["low_confidence"]), village)
        expected = {key: expected[key] for key in KEYS}
        offline = {key: offline[key] for key in KEYS}
        if offline != expected:
            mismatches.append((transcript, expected, offline))
    assert not mismatches, json.dumps(mismatches, ensure_ascii=False, indent=1)
