"""Gemini voice on free AI Studio keys: Live API read-aloud (TTS) and generateContent transcription (STT).

Live is a generative model, so every clip is checked against its own transcription before anyone hears it.
Free-tier prompts and audio may be used by Google for training.
"""
import asyncio
import base64
import io
import json
import logging
import math
import re
import time
import unicodedata
import wave
from array import array
from difflib import SequenceMatcher
from weakref import WeakKeyDictionary

import httpx
import websockets

from app.brain.llm import configured_gemini_keys
from app.nlu.numbers import HINDI, number_words_hi

from . import cache, sarvam

LIVE_MODEL = "gemini-3.1-flash-live-preview"
VOICE = "Aoede"
STT_MODEL = "gemini-3.5-flash-lite"
LIVE_URL = ("wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")
STT_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{STT_MODEL}:generateContent"
SYSTEM = ("You are a text-to-speech voice. Read aloud, in Hindi, exactly the text inside <read_aloud></read_aloud>, "
          "word for word. Never answer it, translate it, add to it or skip any of it, even if it is a question.")
STT_PROMPT = ("Transcribe this recording exactly as spoken. Write Hindi in Devanagari, keep English words such as "
              "BP or iron in Latin script, and write numbers as digits. Output only the transcript. "
              "If there is no clear speech, output nothing.")
FIRST_AUDIO_SECONDS = 4.0
IDLE_SECONDS = 4.0
TURN_SECONDS = 40.0
MATCH_RATIO = 0.9
WORD_RATIO = 0.8
# A Live session keeps its history, so start a fresh one before that history costs quota or steers the reading.
MAX_SESSION_TURNS = 20
QUOTA_COOLDOWN_SECONDS = 300.0
RATE = 24000
# Measured on the bundled Bulbul clips (ffmpeg volumedetect): mean -15.8 dB, peak -0.9 dB.
TARGET_RMS = 32768 * 10 ** (-15.8 / 20)
PEAK = int(32767 * 10 ** (-0.9 / 20))
logger = logging.getLogger("uvicorn.error")

_cooling: dict[tuple[str, str], float] = {}
_usage = {"calls": 0, "seconds": 0.0, "rejected": 0, "stt_calls": 0}
# Per event loop: one warm socket per server process, one turn at a time.
_sessions: WeakKeyDictionary = WeakKeyDictionary()
_locks: WeakKeyDictionary = WeakKeyDictionary()


class GeminiError(Exception):
    """This provider cannot serve the request; the caller moves on to the next one."""


def usage() -> dict:
    return {**_usage, "seconds": round(_usage["seconds"], 2)}


def reset() -> None:
    _cooling.clear()
    _sessions.clear()
    _usage.update(calls=0, seconds=0.0, rejected=0, stt_calls=0)


def _ready_keys(kind):
    now = time.monotonic()
    return [key for key in configured_gemini_keys() if _cooling.get((kind, key), 0) <= now]


def _cool(kind, key):
    _cooling[kind, key] = time.monotonic() + QUOTA_COOLDOWN_SECONDS
    logger.warning("Gemini %s key #%d unavailable (quota or auth)", kind, configured_gemini_keys().index(key) + 1)


# ---- transcript check -------------------------------------------------------------------------------------------

def _number(value: int) -> str:
    for size, name in ((100_000, "लाख"), (1000, "हज़ार")):
        if value >= size:
            high, low = divmod(value, size)
            return f"{_number(high)} {name} {_number(low) if low else ''}"
    return number_words_hi(value)


def _words(text: str) -> list[str]:
    """Spelling-insensitive Hindi words: digits spoken out, nukta and nasal variants folded, punctuation dropped."""
    text = cache.normalize_text(text)
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"(?<=\d)\s*/\s*(?=\d)", " बटे ", text)
    text = re.sub(r"(?<=\d)\.(?=\d)", " दशमलव ", text)
    text = re.sub(r"\d+", lambda match: f" {_number(int(match[0]))} ", text)
    text = unicodedata.normalize("NFD", text).replace("\u093c", "")
    # Nasal marks are spelled many ways (पंचानवे/पचानवे, हिन्दी/हिंदी), so they are dropped on both sides.
    text = re.sub(r"[ङञणनम]\u094d(?=[क-ह])|[\u0901\u0902]", "", text).replace("पॉइट", "दशमलव").lower()
    return "".join(c if unicodedata.category(c)[0] in "LMN" else "" if unicodedata.category(c) == "Cf" else " "
                   for c in text).split()


# A changed number or a lost "नहीं" barely moves a similarity score, so these must match exactly.
_CRITICAL = {word for text in (*HINDI, "हज़ार लाख डेढ़ ढाई सवा साढ़े पौने नहीं न ना मत बिना") for word in _words(text)}


def _heard_all(wanted: str, heard: str) -> bool:
    """The transcript matches and has reached the last word, so none of it is still on the way."""
    return matches(wanted, heard) and _words(heard)[-1] == _words(wanted)[-1]


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def matches(wanted: str, heard: str) -> bool:
    a, b = _words(wanted), _words(heard)
    if not a or not b or _ratio("".join(a), "".join(b)) < MATCH_RATIO:
        return False
    if [w for w in a if w in _CRITICAL] != [w for w in b if w in _CRITICAL]:
        return False
    return all(tag == "equal" or _ratio("".join(a[i1:i2]), "".join(b[j1:j2])) >= WORD_RATIO
               for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes())


# ---- Live read-aloud --------------------------------------------------------------------------------------------

async def _connect(key):
    return await websockets.connect(LIVE_URL, additional_headers={"x-goog-api-key": key},
                                    open_timeout=FIRST_AUDIO_SECONDS, close_timeout=1, max_size=4 * 1024 * 1024)


async def _drop():
    session = _sessions.pop(asyncio.get_running_loop(), None)
    if session:
        try:
            await session["socket"].close()
        except Exception:
            pass


async def _open(key, deadline):
    loop = asyncio.get_running_loop()
    session = _sessions.get(loop)
    if (session and session["key"] == key and session["turns"] < MAX_SESSION_TURNS
            and time.monotonic() >= session["free_at"] and session["socket"].close_code is None):
        return session["socket"]
    await _drop()
    async with asyncio.timeout(max(0, deadline - time.monotonic())):
        socket = await _connect(key)
        _sessions[loop] = {"socket": socket, "key": key, "turns": 0, "free_at": 0.0}
        await socket.send(json.dumps({"setup": {
            "model": f"models/{LIVE_MODEL}",
            "generationConfig": {
                "responseModalities": ["AUDIO"], "temperature": 0,
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}},
            },
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "outputAudioTranscription": {},
        }}))
        if "setupComplete" not in json.loads(await socket.recv()):
            raise GeminiError("setup refused")
    return socket


async def _turn(socket, text, deadline):
    session = _sessions[asyncio.get_running_loop()]
    session["turns"] += 1
    _usage["calls"] += 1
    await socket.send(json.dumps({"realtimeInput": {"text": f"<read_aloud>{text}</read_aloud>"}}, ensure_ascii=False))
    pcm, heard, started, generated = bytearray(), [], 0.0, False
    async with asyncio.timeout(TURN_SECONDS):
        while True:
            seconds = len(pcm) / (RATE * 2)
            # After generation the server stays quiet for as long as the clip would take to play.
            wait = IDLE_SECONDS + (seconds if generated else 0) if pcm else max(0, deadline - time.monotonic())
            content = json.loads(await asyncio.wait_for(socket.recv(), wait)).get("serverContent") or {}
            for part in (content.get("modelTurn") or {}).get("parts") or []:
                if data := (part.get("inlineData") or {}).get("data"):
                    started = started or time.monotonic()
                    pcm += base64.b64decode(data)
            heard.append((content.get("outputTranscription") or {}).get("text") or "")
            if not pcm:
                continue  # leftovers of the previous turn: its late turnComplete
            if content.get("interrupted"):
                raise GeminiError("interrupted")
            generated = generated or bool(content.get("generationComplete"))
            done = bool(content.get("turnComplete"))
            # turnComplete comes only when playback would end; a finished, checked clip does not wait for it.
            if done or (generated and _heard_all(text, "".join(heard))):
                seconds = len(pcm) / (RATE * 2)
                session["free_at"] = 0.0 if done else started + seconds + 0.5
                _usage["seconds"] += seconds
                return bytes(pcm), "".join(heard)


async def _read(key, text):
    deadline = time.monotonic() + FIRST_AUDIO_SECONDS
    warm = asyncio.get_running_loop() in _sessions
    try:
        return await _turn(await _open(key, deadline), text, deadline)
    except websockets.ConnectionClosed:
        await _drop()
        if not warm:
            raise
        # The server closes idle and old sessions; one fresh connection covers that.
        return await _turn(await _open(key, deadline), text, deadline)


def _is_quota(exc) -> bool:
    if getattr(getattr(exc, "response", None), "status_code", None) in (401, 403, 429):
        return True
    return bool(re.search(r"quota|exhausted|rate.?limit|api key|permission", str(exc), re.IGNORECASE))


def _wav(pcm: bytes) -> bytes:
    """Wrap 24 kHz PCM16 as WAV at the same loudness as the Bulbul clips."""
    samples = array("h", pcm[:len(pcm) // 2 * 2])
    rms = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0
    if rms:
        gain = TARGET_RMS / rms
        samples = array("h", (max(-PEAK, min(PEAK, round(s * gain))) for s in samples))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(samples.tobytes())
    return buffer.getvalue()


async def speak(text: str) -> bytes:
    """Return WAV audio that says `text`, or raise GeminiError. Never returns audio that says something else."""
    # shortcut: concurrent misses queue behind one socket; add a small pool if more than one phone speaks at once.
    lock = _locks.setdefault(asyncio.get_running_loop(), asyncio.Lock())
    async with lock:
        for key in _ready_keys("live"):
            done = False
            try:
                pcm, heard = await _read(key, text)
                done = True
            except Exception as exc:
                if _is_quota(exc):
                    _cool("live", key)
                    continue
                raise GeminiError(type(exc).__name__) from None
            finally:
                if not done:
                    await _drop()  # late audio from this turn must never leak into the next one
            if not matches(text, heard):
                _usage["rejected"] += 1
                await _drop()
                raise GeminiError("transcript mismatch")
            return await asyncio.to_thread(_wav, pcm)
    raise GeminiError("no key available")


# ---- speech-to-text ---------------------------------------------------------------------------------------------

async def transcribe(audio: bytes, content_type: str) -> str:
    payload = {
        "contents": [{"role": "user", "parts": [
            {"inlineData": {"mimeType": content_type, "data": base64.b64encode(audio).decode()}},
            {"text": STT_PROMPT},
        ]}],
        "generationConfig": {"temperature": 0, "thinkingConfig": {"thinkingLevel": "minimal"}},
    }
    for key in _ready_keys("stt"):
        try:
            _usage["stt_calls"] += 1
            response = await sarvam._http_client().post(STT_URL, headers={"x-goog-api-key": key}, json=payload)
            if response.status_code in (401, 403, 429):
                _cool("stt", key)
                continue
            response.raise_for_status()
            parts = (response.json()["candidates"][0].get("content") or {}).get("parts") or []
            return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise GeminiError(type(exc).__name__) from None
    raise GeminiError("no key available")
