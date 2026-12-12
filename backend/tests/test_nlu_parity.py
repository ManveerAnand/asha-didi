"""The offline TypeScript extractor (web/src/nlu) must read a visit exactly like app/nlu does."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.brain.rules_brain import names_nobody, nav_target, open_request, report_request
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

    def online(result, prior=None):
        fields = result.pop("fields")
        return draft_details(prepare_draft(fields, village, prior_fields=prior, **result), village)

    mismatches = []
    for transcript, offline in zip(UTTERANCES, output["drafts"], strict=True):
        mismatches.append((transcript, online(extract(transcript, village)), offline))
    for (first, then), offline in zip(CORRECTIONS, output["corrections"], strict=True):
        said = online(extract(first, village))["fields"]
        mismatches.append((f"{first} -> {then}", online(apply_correction(said, then, village), said), offline))
    mismatches = [(text, {k: want[k] for k in KEYS}, {k: got[k] for k in KEYS}) for text, want, got in mismatches
                  if {k: want[k] for k in KEYS} != {k: got[k] for k in KEYS}]
    assert not mismatches, json.dumps(mismatches, ensure_ascii=False, indent=1)


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript extractor")
def test_typescript_screen_requests_match_python():
    phrases = [
        "home pe jao", "होम पर चलो", "wapas jao", "पीछे जाओ", "settings kholo", "सेटिंग्स खोलो", "supervisor wala dikhao",
        "सुपरवाइज़र वाला दिखाओ", "ए एन एम दिखाओ", "wapas home jao", "Lalita ke ghar se wapas aayi", "mandir ke peeche",
        "Lalita ki report dikhao", "ललिता की जानकारी", "pichli visit dikhao", "Lalita ko family planning ki jaankari di",
        "pichli visit ke baad Lalita ko bukhar hai", "Lalita ka ghar kholo", "ललिता जी का घर खोल दीजिए", "naya ghar jodo",
        "Lalita ke ghar gayi, BP check kiya", "uski report dikhao", "Sunil ki report dikhao", "aaj ke ghar dikhao",
    ]
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "nlu_parity.ts")],
        input=json.dumps({"utterances": [], "corrections": [], "households": [], "screens": phrases}),
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
    )
    # classify() has no offline twin: offline_heard() answers hisaab and today before it looks for a report.
    want = [[nav_target(p), report_request(p), open_request(p), names_nobody(p)] for p in phrases]
    assert json.loads(run.stdout)["screens"] == want
