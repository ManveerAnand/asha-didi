"""Offline readbacks are stitched from baked Bulbul clips; every word but the household name must have one."""
import json
import re
import sys

from app.danger import RULES
from app.nlu.extract import extract
from app.nlu.numbers import number_words_hi
from app.routes import draft_details, prepare_draft
from tests.test_nlu_parity import ROOT, UTTERANCES, village  # noqa: F401  (fixture)

sys.path.insert(0, str(ROOT / "backend" / "scripts"))
from bake_speech import OFFLINE_DIR, OFFLINE_LINES, offline_key, offline_phrases, offline_speech  # noqa: E402

CLIPS = json.loads((OFFLINE_DIR / "manifest.json").read_text(encoding="utf-8"))["clips"]
PLANNED_CLIPS = set(CLIPS) | {phrase for text in offline_speech() for phrase in offline_phrases(text)}
DIGITS = "शून्य एक दो तीन चार पाँच छह सात आठ नौ".split()


def spoken_numbers(text):
    # Same as spokenNumbers() in web/src/voice/index.ts.
    def words(match):
        whole, _, fraction = match[0].partition(".")
        return number_words_hi(int(whole)) + (f" दशमलव {' '.join(DIGITS[int(d)] for d in fraction)}" if fraction else "")
    return re.sub(r"\d+(?:\.\d+)?", words, text)


def unspoken(speech, vocabulary=CLIPS):
    """Words clipPlan() in web/src/voice/index.ts finds no clip for (greedy, longest phrase first)."""
    missing = []
    for segment in re.split(r"[,।?!:]", speech):
        tokens = offline_key(spoken_numbers(segment)).split()
        i = 0
        while i < len(tokens):
            end = min(len(tokens), i + 14)
            while end > i and " ".join(tokens[i:end]) not in vocabulary:
                end -= 1
            if end == i:
                missing.append(tokens[i])
                i += 1
            else:
                i = end
    return missing


def test_manifest_keys_are_normalized():
    assert CLIPS and all(offline_key(key) == key for key in CLIPS)


def test_readbacks_and_offline_lines_are_covered_by_clips(village):  # noqa: F811
    names = {word for household in village for word in offline_key(household["name_hi"] or "").split()}
    gaps = {}
    for transcript in UTTERANCES:
        result = extract(transcript, village)
        draft = draft_details(prepare_draft(result["fields"], village, candidates=result["candidates"],
                                            missing=result["missing"], low_confidence=result["low_confidence"]), village)
        for spoken in (draft["readback"], draft["question"]):
            if spoken and (missing := set(unspoken(spoken["speech"], CLIPS)) - names):
                gaps[spoken["speech"]] = sorted(missing)
    for line in json.loads(OFFLINE_LINES.read_text(encoding="utf-8")).values():
        if missing := unspoken(f"तीन {line['speech']}", CLIPS):
            gaps[line["speech"]] = missing
    for rule in RULES:
        if missing := set(unspoken(rule["speech"].format(name=""), CLIPS)):
            gaps[rule["speech"]] = sorted(missing)
    assert not gaps, "missing from baked offline manifest:\n" + json.dumps(gaps, ensure_ascii=False, indent=1)


def test_samples_abc_covered_by_baked_clips():
    samples = {
        "A": ("ललिता", "ठीक है। ललिता जी चार महीने से गर्भवती हैं, उनका बीपी एक सौ तीस बाय पचासी आया, और आपने उन्हें आयरन की गोली दी है। यही लिख दूँ?"),
        "B": ("ममता", "अच्छा, ममता जी का बीपी एक सौ पचास बाय पचानवे आया है। ये ज़्यादा है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और वो सात महीने की गर्भवती हैं, पैरों में सूजन भी है। यही लिख दूँ?"),
        "C": ("रेखा", "रेखा जी के बच्चे का आज तीसरा दिन है। बच्चा ठीक से दूध पी रहा है, और उसका वज़न ढाई किलो है। यही लिख दूँ?"),
    }
    for label, (name_word, text) in samples.items():
        missing = set(unspoken(text, CLIPS)) - {name_word}
        assert not missing, f"Sample {label} missing baked offline clips: {sorted(missing)}"
    for phrase, filename in CLIPS.items():
        clip_path = OFFLINE_DIR / filename
        assert clip_path.is_file() and clip_path.stat().st_size > 0, f"Missing baked clip {filename} for {phrase!r}"
