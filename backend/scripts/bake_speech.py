"""Bake tour audio and exact app speech with the same Sarvam settings as /api/tts."""

import argparse
import ast
import asyncio
import json
import hashlib
import os
import re
import shutil
import sys
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from unittest.mock import patch

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.brain import llm as brain_llm
from app.danger import RULES
from app.main import app
from app.nlu import speech as nlu_speech
from app.nlu.numbers import number_words_hi
from app.nlu.readings import OTHER, reading_labels
from app.nlu.speech import question_for
from app.routes import VISIT_TYPE_HI
from app.voice import cache, sarvam

LANG = "hi-IN"
TOUR_DIR = ROOT / "web" / "public" / "audio" / "tour"
TOUR_SOURCE = ROOT / "web" / "src" / "voice" / "tour-audio.json"
APP_DIR = ROOT / "backend" / "app"
MAX_BUNDLE_BYTES = 12_000_000
OFFLINE_DIR = ROOT / "web" / "public" / "audio" / "offline"
OFFLINE_LINES = ROOT / "web" / "src" / "voice" / "offline-lines.json"
MAX_OFFLINE_BYTES = 8_000_000


def offline_key(text):
    # Must match clipKey() in web/src/voice/index.ts.
    return " ".join(re.sub(r"[।?!.,:]", " ", unicodedata.normalize("NFC", text)).split())


def offline_phrases(text):
    """Phrases the phone stitches: split like speakOffline, numbers and {name} left out (baked or cached apart)."""
    for segment in re.split(r"[,।?!:]", text):
        for piece in re.split(r"\{name\}|\d+(?:\.\d+)?", segment):
            if key := offline_key(piece):
                yield key


def offline_speech():
    """Every phrase an offline turn can say (see web/src/nlu/speech.ts and web/src/main.tsx)."""
    for line in json.loads(OFFLINE_LINES.read_text(encoding="utf-8")).values():
        yield line["speech"]
    yield "वहाँ क्या हुआ?"
    yield "एक सेकंड"
    # Range checks (app/bounds.py): a misheard number is asked again, an unusual one is flagged.
    from app import bounds
    yield bounds.UNUSUAL_NOTE["speech"]
    for key in bounds.LABELS:
        yield bounds.misheard_question(key)["speech"]
    # Natural readback openers & rotated closers.
    for _, op_hi in nlu_speech.READBACK_OPENERS:
        if op_hi:
            yield op_hi
    for _, cl_hi in nlu_speech.READBACK_CLOSERS:
        yield cl_hi
    # Honorific, pronouns, and natural clause connectors cut cleanly for offline stitching.
    yield from (
        "जी", "का", "की", "के", "को", "और", "या", "भी", "वो", "आपने",
        "उनका", "उनकी", "उनके", "उन्हें", "उसका", "उसकी", "उसे",
        "आपने उन्हें", "आपने उसे", "आपने उनका", "आपने उसका", "आपने बच्चे को",
        "तेज़ साँस ले रहा है", "बहुत सुस्त है", "वज़न भी लिया है", "भी लिया है",
        "उनका बीपी", "बीपी", "बाय", "आया", "आया है", "था", "है", "हैं", "हुई है",
        "बुखार", "माँ को बुखार", "तापमान", "डिग्री था", "माँ का तापमान",
        "उसका वज़न", "उनका वज़न", "वज़न", "किलो है", "ढाई", "डेढ़", "साढ़े", "पॉइंट", "दशमलव",
        "उनका एचबी", "एचबी",
        "बच्चा दिन में", "बार दूध पी रहा है", "बार पेशाब कर रहा है", "सिर्फ़",
        "माँ को दिन में", "पैड लग रहे हैं", "पैड भीग रहे हैं",
        "साँस", "प्रति मिनट है",
        "के बच्चे का आज", "बच्चे का आज", "दिन है",
        "का बच्चा", "बच्चा", "दिन का है", "का है", "की उम्र", "के बच्चे की उम्र", "बच्चे की उम्र",
        "टीकाकरण की जाँच है", "के यहाँ परिवार नियोजन की बात हुई है", "परिवार नियोजन की जाँच है",
        "के घर की जाँच है", "कोई दिक्कत नहीं", "पीएचसी रेफ़र किया है", "पीएचसी रेफ़र भी किया है",
        # Danger-first natural reason + action clauses
        "ये ज़्यादा है", "ये तेज़ बुखार है", "ये बहुत कम है", "ये कम है", "ये तेज़ है",
        "ये ख़तरे का संकेत है", "ख़तरे का संकेत है",
        "उन्हें आज ही पीएचसी ले जाइए", "बच्चे को आज ही पीएचसी ले जाइए", "बच्चे को आज ही एसएनसीयू ले जाइए",
        "उन्हें हर दो घंटे दूध पिलाने की सलाह दीजिए",
        "गर्भावस्था में बीपी ज़्यादा होना ख़तरे का संकेत है",
        "गर्भावस्था में खून आना ख़तरे का संकेत है",
        "गर्भावस्था में दौरे पड़ना ख़तरे का संकेत है",
        "गर्भावस्था में सूजन और सिर दर्द ख़तरे का संकेत है",
        "गर्भावस्था में ये ख़तरे का संकेत है",
        "गर्भावस्था में तेज़ बुखार ख़तरे का संकेत है",
        "गर्भावस्था में पेट में तेज़ दर्द ख़तरे का संकेत है",
        "प्रसव के बाद दौरे पड़ना ख़तरे का संकेत है",
        "प्रसव के बाद तेज़ बुखार ख़तरे का संकेत है",
        "नवजात को बुखार ख़तरे का संकेत है",
        "दूध न पीना ख़तरे का संकेत है",
        "तेज़ साँस लेना ख़तरे का संकेत है",
        "बदन ठंडा होना ख़तरे का संकेत है",
        "बच्चे का बहुत सुस्त होना ख़तरे का संकेत है",
        "नाभि में संक्रमण ख़तरे का संकेत है",
        "ये पीलापन ख़तरे का संकेत है",
        "के बच्चे को", "के बच्चे का", "के बच्चे की", "बच्चे को", "बच्चे का", "बच्चे की",
        "पेट में बच्चे की हलचल कम है", "बदबूदार स्राव और बुखार है", "पैरों में सूजन और सिर दर्द है",
        "पैरों में सूजन और धुंधला दिख रहा है", "पीला पड़ गया है", "बदन ठंडा है", "वज़न बहुत कम है",
        "पसली चल रही है", "नाभि में संक्रमण है",
        # Short single-field correction fragments
        "कर दिया", "कर दी", "भी जोड़ दिया", "जोड़ दिया", "हटा दिया", "माँ का बुखार", "बच्चे की उम्र",
        "दूध", "बार कर दिया", "पेशाब", "पैड कर दिया",
    )
    # Ordinals for HBNC days.
    for _, ord_hi in nlu_speech._DAY_ORDINALS.values():
        yield ord_hi
    # Pregnancy months (first mention "से गर्भवती हैं" & pronoun "की गर्भवती हैं").
    for month in range(1, 10):
        yield f"{number_words_hi(month)} महीने से गर्भवती हैं"
        yield f"{number_words_hi(month)} महीने की गर्भवती हैं"
        yield f"{number_words_hi(month)} महीने की गर्भवती"
    # A month projected from what she said last time (app/age_estimate.py); the numbers are clips of their own.
    yield from ("लगभग", "से गर्भवती हैं", "की गर्भवती हैं", "पिछली बार", "बताया था",
                "पिछली बार के हिसाब से अब लगभग", "रजिस्टर के हिसाब से अब लगभग", "होना चाहिए", "सही है")
    # Natural symptom clauses (positive, bhi, negated).
    for clause in nlu_speech._SYMPTOM_CLAUSES.values():
        yield clause[1]
        yield clause[3]
        yield clause[5]
    # Gender-agreed service clauses.
    for _, _, item_hi, verb_hi, _, verb_bhi_hi in (
        (g[0], g[1], g[2], g[4], g[5], g[6]) for g in nlu_speech._SERVICE_GRAMMAR.values()
    ):
        yield f"{item_hi} {verb_hi}"
        yield f"{item_hi} {verb_bhi_hi}"
        yield item_hi
    # Natural other-observation clauses.
    for clause in nlu_speech._OTHER_CLAUSES.values():
        yield clause[1]
        yield clause[3]
    # Legacy labels & visit types.
    for labels in (nlu_speech._SYMPTOM_LABELS, nlu_speech._SERVICE_LABELS, nlu_speech._VISIT_LABELS):
        yield from (speech for _, speech in labels.values())
    yield from (speech for _, speech, _ in OTHER.values())
    yield "रेफ़र किया"
    yield from ("दिन का बच्चा", "महीने का बच्चा", "साल का बच्चा", "साल", "महीने", "दिन", "दशमलव")
    sample = {"temp_f": 101, "mother_temp_f": 101, "bp_sys": 150, "bp_dia": 100, "weight_kg": 52, "hb": 9,
              "pads_per_day": 3, "feeds_per_day": 8, "urine_per_day": 6, "rr": 40}
    yield from (speech for _, speech in reading_labels(sample) + reading_labels({"temp_f": 98}))
    # All varied missing-field questions, unclear replies, and save confirmations.
    for variants in nlu_speech._QUESTION_VARIANTS.values():
        yield from (speech for _, speech in variants)
    yield from (speech for _, speech in nlu_speech.UNCLEAR_VARIANTS)
    yield from (speech for _, speech in nlu_speech.SAVE_PLAIN_VARIANTS)
    for _, kind_hi in nlu_speech._VISIT_KIND_PLAIN.values():
        for _, tmpl in nlu_speech.SAVE_CLAIM_VARIANTS:
            yield tmpl.format(kind_hi=kind_hi)
    yield from (rule["speech"] for rule in RULES)
    # Numbers 0-100 for months, days, readings ("एक सौ पचास" = "एक" + "सौ" + "पचास") and the sync count.
    yield from (number_words_hi(n) for n in range(101))


async def _synthesize_strict(text: str) -> bytes:
    """Synthesize using the active Sarvam key; fail over ONLY on confirmed SarvamQuotaError."""
    while True:
        active = sarvam.active_key()
        if not active:
            raise RuntimeError("All configured Sarvam keys are out of credits")
        try:
            return await sarvam.synthesize(active, cache.normalize_text(text), LANG, codec="wav")
        except sarvam.SarvamQuotaError:
            if not sarvam.active_key():
                raise RuntimeError("All configured Sarvam keys are out of credits") from None


def bake_offline(ffmpeg, danger_only=False):
    """danger_only bakes just the danger-rule lines, keeps every other clip and adds to the manifest."""
    texts = [rule["speech"] for rule in RULES] if danger_only else offline_speech()
    phrases = sorted({phrase for text in texts for phrase in offline_phrases(text)})
    files = {phrase: f"{hashlib.sha1(phrase.encode('utf-8')).hexdigest()[:12]}.mp3" for phrase in phrases}
    missing_count = sum(
        1 for name in files.values()
        if not ((OFFLINE_DIR / name).is_file() and (OFFLINE_DIR / name).stat().st_size)
    )
    stats = {"sarvam_calls": 0, "sarvam_ok": 0, "baked": 0, "skipped": len(files) - missing_count, "quota_error": None}

    async def render_all():
        limiter = asyncio.Semaphore(2)
        stop_event = asyncio.Event()

        async def render(phrase, path):
            if path.is_file() and path.stat().st_size:
                return
            if stop_event.is_set():
                return
            async with limiter:
                if stop_event.is_set():
                    return
                wav = None
                for attempt in range(6):
                    if stop_event.is_set():
                        return
                    stats["sarvam_calls"] += 1
                    try:
                        wav = await _synthesize_strict(phrase)
                        stats["sarvam_ok"] += 1
                        break
                    except RuntimeError as exc:
                        stats["quota_error"] = str(exc)
                        stop_event.set()
                        return
                    except httpx.HTTPError as exc:
                        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                        retryable = status is None or status in {429, 500, 502, 503, 504}
                        if not retryable or attempt == 5:
                            raise RuntimeError(f"Sarvam request failed for {path.name}: {exc}") from None
                        wait_s = 10 * (attempt + 1) if status == 429 else (1 + attempt)
                        if status == 429 and isinstance(exc, httpx.HTTPStatusError):
                            ra = exc.response.headers.get("retry-after")
                            if ra and ra.isdigit():
                                wait_s = max(wait_s, int(ra))
                        await asyncio.sleep(wait_s)
                if wav is None:
                    return
                await asyncio.sleep(0.25)
            # 48 kbps mono: half the bundled replies' bitrate, still clear for short phrases.
            mp3 = await asyncio.to_thread(lambda: subprocess.run(
                [ffmpeg, "-v", "error", "-f", "wav", "-i", "pipe:0", "-ac", "1", "-codec:a", "libmp3lame",
                 "-b:a", "48k", "-f", "mp3", "pipe:1"], input=wav, capture_output=True, check=True, timeout=20).stdout)
            if not mp3:
                raise RuntimeError(f"FFmpeg produced no audio for {path.name}")
            cache.write_audio(path, mp3)
            stats["baked"] += 1
            if stats["baked"] % 25 == 0 or stats["baked"] == missing_count:
                print(
                    f"Progress: {stats['baked']}/{missing_count} baked "
                    f"(Sarvam ok: {stats['sarvam_ok']}, attempts: {stats['sarvam_calls']})",
                    flush=True,
                )

        try:
            await asyncio.gather(*(render(phrase, OFFLINE_DIR / name) for phrase, name in files.items()))
        finally:
            print(
                f"Run summary: baked={stats['baked']}/{missing_count}, "
                f"sarvam_ok={stats['sarvam_ok']}, sarvam_attempts={stats['sarvam_calls']}",
                flush=True,
            )

    OFFLINE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Offline clips: {len(files)} total, {stats['skipped']} already baked, {missing_count} new to bake.", flush=True)
    asyncio.run(render_all())
    if stats["quota_error"]:
        print(
            f"STOPPED on quota/no-credits error: {stats['quota_error']} | "
            f"baked={stats['baked']}/{missing_count} | sarvam_calls={stats['sarvam_calls']}",
            flush=True,
        )
        raise SystemExit(2)
    manifest_path = OFFLINE_DIR / "manifest.json"
    if danger_only:
        files = dict(sorted({**json.loads(manifest_path.read_text(encoding="utf-8"))["clips"], **files}.items()))
    for path in OFFLINE_DIR.glob("*.mp3"):
        if path.name not in files.values():
            path.unlink()
    total = sum(path.stat().st_size for path in OFFLINE_DIR.glob("*.mp3"))
    if total >= MAX_OFFLINE_BYTES:
        raise SystemExit(f"Offline clips exceed {MAX_OFFLINE_BYTES:,} bytes ({total:,})")
    manifest = {"language": LANG, "model": sarvam.TTS_MODEL, "speaker": sarvam.TTS_SPEAKER, "clips": files}
    cache.write_audio(OFFLINE_DIR / "manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"Verified {len(files)} offline clips, {total:,} bytes (newly baked: {stats['baked']}, Sarvam calls: {stats['sarvam_calls']}).")


# The first-open and face-screen lines (research/intro-lines.md), played by web/src/intro.tsx.
INTRO_DIR = ROOT / "web" / "public" / "audio" / "intro"
INTRO_LINES = {
    # the first-open story, one line per clip so each animation starts with its line (STORY in intro.tsx)
    "w1": "अरे, नमस्ते! मैं हूँ आशा दीदी, आशा बहनों की साथी और सलाहकार।",
    "w2": "मेरा काम है आपका काम आसान करना। देखिए, कैसे।",
    "w3": "आप घर जाकर बस बोलिए। जैसे: ललिता, चार महीने, बी पी एक सौ तीस बटा पचासी।",
    "w4": "मैं सुनते-सुनते सब लिख लेती हूँ।",
    "w5": "कुछ ख़तरा दिखे, तो मैं तुरंत बताती हूँ, और क्या करना है, वो भी।",
    "w6": "और हर विज़िट का पैसा, मैं हिसाब में जोड़ देती हूँ।",
    "w7": "तो चलिए, पहले आपको पहचान लूँ?",
    "denied": "कोई बात नहीं। पहचान के लिए बस कैमरा चालू कर दीजिए।",
    "sunita": "नमस्ते सुनीता दीदी!",
    "sushila": "नमस्ते सुशीला जी!",
    "new-phone": "आप नई हैं — अपना नाम बताइए?",
    "who": "आपका चेहरा नहीं दिखा। आप कौन हैं, आशा या सुपरवाइज़र?",
}


ABOUT_FILE = APP_DIR / "data" / "about.json"
ABOUT_PHONE_VARIANTS = 2  # the phone plays the first two variants of a topic as clips, or entry["baked"] (web/src/nlu/about.ts)


def about_clips():
    """Her greeting, wake, thanks and about lines as {clip name: Devanagari speech}; the names are the ones web/src/nlu/about.ts plays."""
    data = json.loads(ABOUT_FILE.read_text(encoding="utf-8"))
    clips = {"no-answer": data["no_answer"][1]}
    for prefix, key in (("greet", "greetings"), ("wake", "wakes"), ("thanks", "thanks")):
        clips.update({f"{prefix}-{i}": speech for i, (_, speech) in enumerate(data[key])})
    for topic, entry in data["topics"].items():
        clips.update({f"about-{topic}-{i}": speech for i, (_, speech, *_) in enumerate(entry["variants"][:entry.get("baked", ABOUT_PHONE_VARIANTS)])})
    return clips


def literal_speech():
    files = [*sorted((APP_DIR / "brain").glob("*.py")), APP_DIR / "routes.py",
             APP_DIR / "claims.py", APP_DIR / "nlu" / "speech.py"]
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in {"pair", "_pair"} and len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                yield node.args[1].value
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if (isinstance(key, ast.Constant) and key.value == "speech"
                            and isinstance(value, ast.Constant) and isinstance(value.value, str)):
                        yield value.value
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if not any(isinstance(target, ast.Name) and target.id == "speech" for target in targets):
                    continue
                value = node.value
                if isinstance(value, ast.BinOp):
                    value = value.left
                if isinstance(value, ast.JoinedStr) and value.values:
                    value = value.values[0]
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    yield value.value


def conversation_speech(client, transcripts, guided=False):
    session_id, screen = None, "home"
    for transcript in transcripts:
        response = client.post("/api/converse", json={
            "session_id": session_id, "screen": screen, "transcript": transcript, "guided": guided,
        })
        response.raise_for_status()
        turn = response.json()
        session_id = turn["session_id"]
        yield turn["reply"]["speech"]
        for action in turn["actions"]:
            if action["type"] in {"show_draft", "disambiguate"}:
                screen = "draft"
            if action["type"] == "show_draft":
                draft = action["draft"]
                yield draft["readback"]["speech"]
                if draft["question"]:
                    yield draft["question"]["speech"]
            elif action["type"] == "confirmed":
                screen = "result"


def demo_speech():
    # Use the rules path and a throwaway seed database to collect the actual, composed replies.
    scenarios = [
        ["आज कहाँ जाना है?", "मेरा हिसाब"],
        ["Lalita, चार महीने, BP चेक किया, iron ki goli di", "haan"],
        ["रमेश वाली सुनीता आठ महीने, पैरों में सूजन, बीपी ज़्यादा था", "नहीं सातवाँ महीना", "हाँ", "मेरा हिसाब"],
        ["Haan to… Ramesh wali Sunita… aath mahina… pair bahut sooje hain, aur BP zyada tha.", "nahi nahi, saatvan chal raha hai", "haan"],
        ["सुनीता सात महीने पैरों में सूजन सिर दर्द", "नहीं, आठ महीने", "हाँ"],
        ["Rekha ke bachche ko bukhar hai, doodh nahi pi raha", "हाँ"],
        ["ममता देवी", "तीन महीने, बीपी चेक किया और आयरन की गोली दी", "हाँ"],
        ["पूजा के परिवार नियोजन का फ़ॉलो-अप बाकी है?", "पूजा देवी का कॉपर टी लग गया", "हाँ"],
        ["Sunita ko Copper-T ke liye bataya", "haan"],
        ["Sunita aayi thi", "Ramesh wali", "aath mahine sujan aur sir dard"],
        ["अंजलि को आज टीका लगाया", "हाँ"],
    ]
    with tempfile.TemporaryDirectory() as temp:
        environment = {
            key: ""
            for key in (*sarvam.KEY_ENV_VARS, *brain_llm.GEMINI_KEY_ENV_VARS)
        }
        environment["DB_PATH"] = str(Path(temp) / "demo.db")
        with patch.dict(os.environ, environment), TestClient(app) as client:
            households = client.get("/api/households").json()
            demo = {"Sunita Devi": "pregnant", "Lalita Devi": "pregnant", "Mamta Devi": "pregnant",
                    "Rekha Kumari": "newborn", "Pooja Devi": "eligible_couple"}
            for household in households:
                category = demo.get(household["name"])
                if category and category == household["category"]:
                    for rule in RULES:
                        if rule["applies_to"] == category:
                            yield rule["speech"].format(name=household["name_hi"])
            for scenario in scenarios:
                yield from conversation_speech(client, scenario)
        environment["DB_PATH"] = str(Path(temp) / "tour.db")
        with patch.dict(os.environ, environment), TestClient(app) as client:
            practice_names = {"Lalita Devi", "Neelam Devi", "Kavita Kumari", "Rekha Devi"}
            for household in client.get("/api/households").json():
                if household["name"] in practice_names:
                    visit = f"{household['name']}, {household['pregnancy_month']} mahine, BP check kiya"
                    yield from conversation_speech(client, [visit, "haan darj karo"], guided=True)
                    earnings = client.get("/api/hisaab")
                    earnings.raise_for_status()
                    yield earnings.json()["speech"]


def bundled_speech():
    yield from literal_speech()
    for field in ("beneficiary", "visit_type", "pregnancy_month", "child_age_days"):
        yield question_for([field], [])["speech"]
    for kind in VISIT_TYPE_HI.values():
        yield f"लिख लिया। {kind} विज़िट क्लेम में जुड़ गई।"
        yield f"लिख लिया। {kind} विज़िट क्लेम में जुड़ गई। अगला घर कौन सा है?"
    yield "ठीक है, लिख लिया। अगला घर कौन सा है?"
    yield "अगला घर कौन सा है?"
    yield from demo_speech()
    yield from about_clips().values()  # the server speaks these too: its TTS cache starts warm


async def bake(ffmpeg, entries, reference_dir, changed):
    limiter = asyncio.Semaphore(4)
    references = {"greet-day.mp3", f"{cache.cache_key('हाँ दीदी, बोलो।', LANG)}.mp3",
                  f"{cache.cache_key('किसके घर से आ रही हो? वहाँ क्या हुआ?', LANG)}.mp3"}

    async def render(path, text):
        reference = reference_dir and path.name in references
        if path.is_file() and path.stat().st_size and not reference and path not in changed:
            return
        async with limiter:
            for attempt in range(3):
                try:
                    wav = await _synthesize_strict(text)
                    break
                except httpx.HTTPError as exc:
                    retryable = not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code in {429, 500, 502, 503, 504}
                    if not retryable or attempt == 2:
                        raise RuntimeError(f"Sarvam request failed for {path.name}") from None
                    await asyncio.sleep(1 + attempt)
            mp3 = await asyncio.to_thread(cache.convert_mp3, wav, ffmpeg)
            if not mp3:
                raise RuntimeError(f"FFmpeg produced no audio for {path.name}")
            cache.write_audio(path, mp3)
            if reference:
                cache.write_audio(reference_dir / f"{path.stem}.wav", wav)

    await asyncio.gather(*(render(path, text) for path, text in entries.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-dir", type=Path, help="Save three source WAVs for codec A/B measurements")
    parser.add_argument("--offline", action="store_true", help="Only bake the phrase clips for offline turns")
    parser.add_argument("--danger", action="store_true", help="Only bake the danger-rule lines the offline clips lack (keeps the rest)")
    parser.add_argument("--intro", action="store_true", help="Only bake the first-open lines")
    parser.add_argument("--about", action="store_true", help="Only bake her greeting, wake, thanks and about clips (about.json)")
    args = parser.parse_args()
    env_file = dotenv_values(ROOT / ".env")
    for env_name in sarvam.KEY_ENV_VARS:
        val = (env_file.get(env_name) or "").strip()
        if val and not os.getenv(env_name):
            os.environ[env_name] = val
    ffmpeg = shutil.which("ffmpeg")
    if not sarvam.active_key() or not ffmpeg:
        parser.error("A SARVAM_API_KEY in .env and ffmpeg on PATH are required")
    if args.offline or args.danger:
        bake_offline(ffmpeg, danger_only=args.danger)
        return
    if args.intro:
        entries = {INTRO_DIR / f"{name}.mp3": text for name, text in INTRO_LINES.items()}
        missing = sum(not path.is_file() for path in entries)
        asyncio.run(bake(ffmpeg, entries, None, set()))
        print(f"Intro: {len(entries)} clips, {missing} newly baked (one Sarvam call each).")
        return
    if args.about:
        clips = about_clips()
        entries = {INTRO_DIR / f"{name}.mp3": text for name, text in clips.items()}
        missing = sum(not path.is_file() for path in entries)
        asyncio.run(bake(ffmpeg, entries, None, set()))
        for path, text in entries.items():  # the same audio under the server's cache key, so its own speech of these lines is free
            copy = cache.BUNDLED_DIR / f"{cache.cache_key(cache.normalize_text(text), LANG)}.mp3"
            if not copy.is_file():
                shutil.copyfile(path, copy)
        print(f"About: {len(entries)} clips, {missing} newly baked (one Sarvam call each).")
        return
    tour = json.loads(TOUR_SOURCE.read_text(encoding="utf-8"))
    entries = {TOUR_DIR / f"{name}.mp3": text for name, text in tour.items()}
    manifest_path = TOUR_DIR / "manifest.json"
    old_manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    speech_keys = {name: cache.cache_key(text, LANG) for name, text in tour.items()}
    changed = {TOUR_DIR / f"{name}.mp3" for name, key in speech_keys.items()
               if old_manifest.get("speech_keys", {}).get(name) != key}
    for text in bundled_speech():
        normalized = cache.normalize_text(text)
        if normalized:
            entries[cache.BUNDLED_DIR / f"{cache.cache_key(normalized, LANG)}.mp3"] = normalized
    print(f"Baking {len(tour)} tour files and {len(entries) - len(tour)} bundled replies.", flush=True)
    asyncio.run(bake(ffmpeg, entries, args.reference_dir, changed))
    orphans = [path for path in cache.BUNDLED_DIR.glob("*.mp3") if path not in entries]
    for path in orphans:
        path.unlink()
    print(f"Removed {len(orphans)} orphaned replies.", flush=True)
    total = sum(path.stat().st_size for folder in (TOUR_DIR, cache.BUNDLED_DIR) for path in folder.glob("*.mp3"))
    if total >= MAX_BUNDLE_BYTES:
        raise SystemExit(f"Audio bundle exceeds the 12 MB limit ({total:,} bytes)")
    manifest = {"language": LANG, "model": sarvam.TTS_MODEL, "speaker": sarvam.TTS_SPEAKER,
                "files": {name: f"{name}.mp3" for name in tour}, "speech": tour, "speech_keys": speech_keys}
    cache.write_audio(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"Verified {len(entries)} files, {total:,} bytes.")


if __name__ == "__main__":
    main()
