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
MAX_BUNDLE_BYTES = 8_000_000
OFFLINE_DIR = ROOT / "web" / "public" / "audio" / "offline"
OFFLINE_LINES = ROOT / "web" / "src" / "voice" / "offline-lines.json"
MAX_OFFLINE_BYTES = 2_500_000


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
    yield f"{nlu_speech.READBACK_LEAD[1]} वहाँ क्या हुआ? {nlu_speech.READBACK_ASK[1]}"
    for labels in (nlu_speech._SYMPTOM_LABELS, nlu_speech._SERVICE_LABELS, nlu_speech._VISIT_LABELS):
        yield from (speech for _, speech in labels.values())
    yield from (speech for _, speech, _ in OTHER.values())
    yield "रेफ़र किया"
    yield "और"
    yield "या"
    for month in range(1, 10):
        yield f"{number_words_hi(month)} महीने की गर्भवती"
    yield from ("दिन का बच्चा", "महीने का बच्चा", "साल का बच्चा", "साल", "महीने", "दशमलव")
    sample = {"temp_f": 101, "mother_temp_f": 101, "bp_sys": 150, "bp_dia": 100, "weight_kg": 52, "hb": 9,
              "pads_per_day": 3, "feeds_per_day": 8, "urine_per_day": 6, "rr": 40}
    yield from (speech for _, speech in reading_labels(sample) + reading_labels({"temp_f": 98}))
    for field in ("beneficiary", "visit_type", "pregnancy_month", "child_age_days"):
        yield question_for([field], [])["speech"]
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


def bake_offline(ffmpeg):
    phrases = sorted({phrase for text in offline_speech() for phrase in offline_phrases(text)})
    files = {phrase: f"{hashlib.sha1(phrase.encode('utf-8')).hexdigest()[:12]}.mp3" for phrase in phrases}

    async def render_all():
        limiter = asyncio.Semaphore(4)

        async def render(phrase, path):
            if path.is_file() and path.stat().st_size:
                return
            async with limiter:
                wav = await _synthesize_strict(phrase)
            # 48 kbps mono: half the bundled replies' bitrate, still clear for short phrases.
            mp3 = await asyncio.to_thread(lambda: subprocess.run(
                [ffmpeg, "-v", "error", "-f", "wav", "-i", "pipe:0", "-ac", "1", "-codec:a", "libmp3lame",
                 "-b:a", "48k", "-f", "mp3", "pipe:1"], input=wav, capture_output=True, check=True, timeout=20).stdout)
            if not mp3:
                raise RuntimeError(f"FFmpeg produced no audio for {path.name}")
            cache.write_audio(path, mp3)

        await asyncio.gather(*(render(phrase, OFFLINE_DIR / name) for phrase, name in files.items()))

    OFFLINE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Baking {len(files)} offline phrases.", flush=True)
    asyncio.run(render_all())
    for path in OFFLINE_DIR.glob("*.mp3"):
        if path.name not in files.values():
            path.unlink()
    total = sum(path.stat().st_size for path in OFFLINE_DIR.glob("*.mp3"))
    if total >= MAX_OFFLINE_BYTES:
        raise SystemExit(f"Offline clips exceed {MAX_OFFLINE_BYTES:,} bytes ({total:,})")
    manifest = {"language": LANG, "model": sarvam.TTS_MODEL, "speaker": sarvam.TTS_SPEAKER, "clips": files}
    cache.write_audio(OFFLINE_DIR / "manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"Verified {len(files)} offline clips, {total:,} bytes.")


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
            for key in ("SARVAM_API_KEY", "SARVAM_API_KEY_2", "SARVAM_API_KEY_3", "GEMINI_API_KEY", "GEMINI_API_KEY_2")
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
    args = parser.parse_args()
    env_file = dotenv_values(ROOT / ".env")
    for env_name in sarvam.KEY_ENV_VARS:
        val = (env_file.get(env_name) or "").strip()
        if val and not os.getenv(env_name):
            os.environ[env_name] = val
    ffmpeg = shutil.which("ffmpeg")
    if not sarvam.active_key() or not ffmpeg:
        parser.error("A SARVAM_API_KEY in .env and ffmpeg on PATH are required")
    if args.offline:
        bake_offline(ffmpeg)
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
        raise SystemExit(f"Audio bundle exceeds the 8 MB limit ({total:,} bytes)")
    manifest = {"language": LANG, "model": sarvam.TTS_MODEL, "speaker": sarvam.TTS_SPEAKER,
                "files": {name: f"{name}.mp3" for name in tour}, "speech": tour, "speech_keys": speech_keys}
    cache.write_audio(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"Verified {len(entries)} files, {total:,} bytes.")


if __name__ == "__main__":
    main()
