"""The offline TypeScript extractor (web/src/nlu) must read a visit exactly like app/nlu does."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.nlu.extract import apply_correction, extract
from app.routes import draft_details, prepare_draft

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
UTTERANCES = json.loads((FIXTURES / "offline_utterances.json").read_text(encoding="utf-8"))
CORRECTIONS = json.loads((FIXTURES / "offline_corrections.json").read_text(encoding="utf-8"))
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
        input=json.dumps({"utterances": UTTERANCES, "corrections": CORRECTIONS, "households": village}), capture_output=True,
        text=True, encoding="utf-8", check=True, timeout=60,
    )
    output = json.loads(run.stdout)

    def online(result):
        fields = result.pop("fields")
        return draft_details(prepare_draft(fields, village, **result), village)

    mismatches = []
    for transcript, offline in zip(UTTERANCES, output["drafts"], strict=True):
        mismatches.append((transcript, online(extract(transcript, village)), offline))
    for (first, then), offline in zip(CORRECTIONS, output["corrections"], strict=True):
        mismatches.append((f"{first} -> {then}", online(apply_correction(online(extract(first, village))["fields"], then, village)), offline))
    mismatches = [(text, {k: want[k] for k in KEYS}, {k: got[k] for k in KEYS}) for text, want, got in mismatches
                  if {k: want[k] for k in KEYS} != {k: got[k] for k in KEYS}]
    assert not mismatches, json.dumps(mismatches, ensure_ascii=False, indent=1)
