"""On screen a count is digits ("11 ghar"), never "gyarah (11)" or "ग्यारह"; what she says is untouched (the words stay in `speech`)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CASES = [
    ("Aaj gyarah (11) ghar hain: ek (1) ho gaye, das baaki.", False, "Aaj 11 ghar hain: 1 ho gaye, das baaki."),
    ("Aaj ke sab baarah (12) ghar ho gaye.", False, "Aaj ke sab 12 ghar ho gaye."),
    ("BP ek sau chaalees (140) bata nabbe.", False, "BP 140 bata nabbe."),
    ("Teen baatein.", False, "Teen baatein."),
    ("आज ग्यारह घर हैं: एक हो गए, दस बाकी।", True, "आज 11 घर हैं: 1 हो गए, 10 बाकी।"),
    ("आज के सब बारह घर हो गए। बहुत बढ़िया!", True, "आज के सब 12 घर हो गए। बहुत बढ़िया!"),
    ("बीपी एक सौ चालीस बटा नब्बे या ऊपर", True, "बीपी 140 बटा 90 या ऊपर"),
    ("एक ही बार और एक बार भेजती हूँ, कर दो", True, "एक ही बार और एक बार भेजती हूँ, कर दो"),
    ("तीन बातें, तीनों अलग", True, "3 बातें, तीनों अलग"),
    ("इस महीने आपके एक हज़ार छह सौ पचहत्तर रुपये बन चुके हैं", True, "इस महीने आपके 1,675 रुपये बन चुके हैं"),
    ("दो तीन दिन में, सौ बार", True, "दो 3 दिन में, सौ बार"),
]


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript")
def test_numbers_on_screen_are_digits():
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "display_numbers_test.ts")],
        input=json.dumps({"cases": [[text, hindi] for text, hindi, _ in CASES]}), capture_output=True, text=True, encoding="utf-8",
        check=True, timeout=60)
    assert json.loads(run.stdout) == [want for _, _, want in CASES]


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the TypeScript")
def test_subtitles_show_one_short_sentence_at_a_time_in_step_with_the_speech():
    run = subprocess.run(["node", "--experimental-strip-types", "--no-warnings", str(ROOT / "web" / "qa" / "subtitles_test.ts")],
                         capture_output=True, text=True, encoding="utf-8", check=True, timeout=60)
    got = json.loads(run.stdout)
    assert all(len(piece) <= 64 for piece in got["pieces"]) and len(got["pieces"]) == 2
    assert [beat for _, beat in got["cues"]] == [0, 1, 1, 2]  # a long sentence is two cues of one card
    assert got["at"] == [0, 0, 2, 3, 3]  # the start, the first sentence, the middle of the long one, the end, past the end
