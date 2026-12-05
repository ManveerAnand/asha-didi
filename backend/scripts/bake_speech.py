"""Bake tour audio and exact app speech with the same Sarvam settings as /api/tts."""

import argparse
import ast
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.danger import RULES
from app.main import app
from app.nlu.speech import question_for
from app.routes import VISIT_TYPE_HI
from app.voice import cache, sarvam

LANG = "hi-IN"
TOUR_DIR = ROOT / "web" / "public" / "audio" / "tour"
TOUR_SOURCE = ROOT / "web" / "src" / "voice" / "tour-audio.json"
APP_DIR = ROOT / "backend" / "app"
MAX_BUNDLE_BYTES = 8_000_000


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
        environment = {key: "" for key in ("SARVAM_API_KEY", "GEMINI_API_KEY", "GEMINI_API_KEY_2")}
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


async def bake(key, ffmpeg, entries, reference_dir, changed):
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
                    wav = await sarvam.synthesize(key, cache.normalize_text(text), LANG)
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
    args = parser.parse_args()
    key = (dotenv_values(ROOT / ".env").get("SARVAM_API_KEY") or "").strip()
    ffmpeg = shutil.which("ffmpeg")
    if not key or not ffmpeg:
        parser.error("A SARVAM_API_KEY in .env and ffmpeg on PATH are required")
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
    asyncio.run(bake(key, ffmpeg, entries, args.reference_dir, changed))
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
