"""The phone's about matcher (web/src/nlu/about.ts) must answer exactly like the server's about_topic."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.brain.smalltalk import ABOUT, about_beats, about_topic

ROOT = Path(__file__).resolve().parents[2]
PHRASES = [
    "Hello Asha Didi, today we are presenting you to our panelists. Shall we begin?", "aap kaun ho", "apna parichay dijiye",
    "Why should we trust you?", "aap par bharosa kyun karein", "आप पर भरोसा क्यों करें", "what if there is no network",
    "net nahi ho to kya hoga", "kahan galti ho sakti hai", "Where can this go wrong?", "Can you explain how you understand Hindi?",
    "kaise samajhti ho aap", "khatra kaise pakadti ho", "paisa kaise judta hai", "thank you for your help asha didi", "shukriya didi",
    "धन्यवाद दीदी", "Didi ab so jao", "आराम करो दीदी", "bas aaram karo", "good night", "what about privacy bharosa", "hello didi",
    "BP 160 by 110, kaunsi dawai doon?", "Sunita ke ghar gayi thi", "mera paisa kahan atka hai", "Where should I go next?", "namaste",
    "thank you so much for the visit", "kaunsi dawai deni chahiye",
]


def test_about_json_is_the_same_on_the_phone():
    assert (ROOT / "web/src/nlu/about.json").read_text(encoding="utf-8") == \
        (ROOT / "backend/app/data/about.json").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript matcher")
def test_typescript_about_matcher_and_stories_match_python():
    variants = [(topic, i) for topic, entry in ABOUT.items() for i in range(len(entry["variants"]))]
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "about_parity.ts")],
        input=json.dumps({"phrases": PHRASES, "beats": variants}), capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
    )
    got = json.loads(run.stdout)
    assert [(p, g) for p, g in zip(PHRASES, got["topics"], strict=True)] == [(p, about_topic(p)) for p in PHRASES]
    assert got["beats"] == [about_beats(ABOUT[topic], i) for topic, i in variants]
