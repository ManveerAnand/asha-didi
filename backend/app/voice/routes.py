import asyncio
import logging
import os
from typing import Annotated, Literal
from weakref import WeakValueDictionary

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import cache, gemini, sarvam


router = APIRouter(prefix="/api")
MAX_AUDIO_BYTES = 4 * 1024 * 1024
tts_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
logger = logging.getLogger("uvicorn.error")

_NO_CREDITS_STT = {
    "error": "sarvam_no_credits",
    "code": "no_credits",
    "text": "Awaaz pehchan abhi phone se ho rahi hai.",
    "speech": "आवाज़ पहचान अभी फ़ोन से हो रही है।",
}
_NO_CREDITS_TTS = {
    "error": "sarvam_no_credits",
    "code": "no_credits",
}


class SpeechInput(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    lang: str = "hi-IN"
    engine: Literal["auto", "gemini"] = "auto"


LIVE_PROVIDERS = ("sarvam", "gemini_live")


def provider_order() -> list[str]:
    """TTS_PROVIDERS from .env. The disk cache is always tried first and the phone's baked clips are always last."""
    names = [name.strip().lower() for name in os.getenv("TTS_PROVIDERS", "").split(",")]
    names = [name for name in dict.fromkeys(names) if name in ("cache", "clips", *LIVE_PROVIDERS)]
    live = [name for name in names if name in LIVE_PROVIDERS] if names else LIVE_PROVIDERS
    return ["cache", *live, "clips"]


def _require_configured() -> None:
    if not sarvam.configured_keys():
        raise HTTPException(503, "key not set")


_STT_UNAVAILABLE = {
    "error": "speech recognition unavailable",
    "code": "stt_unavailable",
    "text": "Awaaz abhi server par nahi sunai di. Phone se bol sakti hain.",
    "speech": "आवाज़ अभी सर्वर पर नहीं सुनाई दी। फ़ोन से बोल सकती हैं।",
}


def _transcript_reply(transcript: str) -> dict:
    if sarvam.is_garbled_transcript(transcript):
        logger.info("STT rejected empty/garbled transcript (len=%d)", len(transcript))
        return {
            "transcript": "",
            "garbled": True,
            "text": "Awaaz saaf samjhi nahi. Kripaya dobara boliye.",
            "speech": "आवाज़ साफ़ समझी नहीं। कृपया दोबारा बोलिए।",
        }
    return {"transcript": transcript}


async def _sarvam_tts(text: str, lang: str) -> bytes:
    while True:
        api_key = sarvam.active_key()
        if api_key is None:
            raise HTTPException(402, _NO_CREDITS_TTS)
        logger.info("TTS cache miss; requesting Sarvam")
        try:
            return await sarvam.synthesize(api_key, text, lang)
        except sarvam.SarvamBudgetError as exc:
            raise HTTPException(402, {**_NO_CREDITS_TTS, "code": "daily_budget"}) from exc
        except sarvam.SarvamQuotaError as exc:
            if sarvam.active_key() is None:
                raise HTTPException(402, _NO_CREDITS_TTS) from exc
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise HTTPException(502, {"error": "speech synthesis unavailable", "code": "tts_unavailable"}) from exc


async def _synthesize(text: str, lang: str, engine: str) -> tuple[bytes, str]:
    """Walk the provider order and name the voice used; the Gemini engine mode never touches Sarvam."""
    providers = ["gemini_live"] if engine == "gemini" else provider_order()[1:-1]
    failure = None
    for provider in providers:
        if provider == "sarvam" and sarvam.configured_keys():
            try:
                return await _sarvam_tts(text, lang), "bulbul"
            except HTTPException as exc:
                failure = exc
        elif provider == "gemini_live" and gemini.configured_gemini_keys():
            try:
                logger.info("TTS cache miss; requesting Gemini Live")
                return await gemini.speak(text), "gemini"
            except gemini.GeminiError as exc:
                logger.info("Gemini Live TTS skipped: %s", exc)
                failure = failure or HTTPException(
                    502, {"error": "speech synthesis unavailable", "code": "tts_unavailable"})
    raise failure or HTTPException(503, "key not set")


@router.get("/tts/bundled")
def tts_bundled_keys():
    """Return the SHA-256 cache keys already baked into BUNDLED_DIR so clients can skip doomed TTS calls."""
    keys = sorted(path.stem for path in cache.BUNDLED_DIR.glob("*.mp3")) if cache.BUNDLED_DIR.is_dir() else []
    return {
        "model": sarvam.TTS_MODEL,
        "speaker": sarvam.TTS_SPEAKER,
        "keys": keys,
    }


@router.post("/stt")
async def speech_to_text(audio: Annotated[UploadFile, File()], engine: Annotated[str, Form()] = "auto"):
    use_gemini = engine == "gemini"
    if use_gemini:
        if not gemini.configured_gemini_keys():
            raise HTTPException(503, "key not set")
    else:
        _require_configured()
        if sarvam.active_key() is None:
            raise HTTPException(402, _NO_CREDITS_STT)
    content = await audio.read(MAX_AUDIO_BYTES + 1)
    if not content:
        raise HTTPException(400, "empty audio")
    if len(content) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "audio too large")
    filename = audio.filename or "recording.webm"
    # Sarvam rejects codec parameters ("audio/webm;codecs=opus", Android Chrome's default) but accepts the bare type.
    content_type = (audio.content_type or "application/octet-stream").split(";")[0].strip()
    if use_gemini:
        try:
            return _transcript_reply(await gemini.transcribe(content, content_type))
        except gemini.GeminiError as exc:
            logger.info("Gemini STT unavailable: %s", exc)
            raise HTTPException(502, _STT_UNAVAILABLE) from exc

    # Strictly retry with a backup key ONLY on confirmed SarvamQuotaError (never on timeouts, 5xx, or 429 rate limits).
    while True:
        key = sarvam.active_key()
        if key is None:
            raise HTTPException(402, _NO_CREDITS_STT)
        try:
            transcript = await sarvam.transcribe(key, content, filename, content_type)
            return _transcript_reply(transcript)
        except sarvam.SarvamBudgetError as exc:
            raise HTTPException(402, {**_NO_CREDITS_STT, "code": "daily_budget"}) from exc
        except sarvam.SarvamQuotaError as exc:
            if sarvam.active_key() is None:
                raise HTTPException(402, _NO_CREDITS_STT) from exc
            continue
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise HTTPException(502, _STT_UNAVAILABLE) from exc


@router.post("/tts")
async def text_to_speech(payload: SpeechInput):
    text = cache.normalize_text(payload.text)
    if not text:
        raise HTTPException(400, "empty text")
    keys = {"bulbul": cache.cache_key(text, payload.lang)}
    gemini_key = cache.cache_key(text, payload.lang, (gemini.LIVE_MODEL, gemini.VOICE))
    # Only Gemini mode may replay a Gemini clip. It prefers one, and takes a Bulbul clip over generating.
    readable = [("gemini", gemini_key)] if payload.engine == "gemini" else []
    readable.append(("bulbul", keys["bulbul"]))
    keys["gemini"] = gemini_key
    directory = cache.runtime_dir()
    lock = tts_locks.get(keys["bulbul"])
    if lock is None:
        lock = tts_locks[keys["bulbul"]] = asyncio.Lock()
    async with lock:
        for voice, key in readable:
            found = await asyncio.to_thread(cache.find_audio, key, directory)
            if found:
                audio, media_type, status = found
                break
        else:
            raw_audio, voice = await _synthesize(text, payload.lang, payload.engine)
            audio, extension = await asyncio.to_thread(cache.runtime_format, raw_audio)
            media_type, status = cache.MEDIA_TYPES[extension], "miss"
            try:
                await asyncio.to_thread(cache.store_runtime, directory, keys[voice], extension, audio)
            except OSError:
                logger.warning("TTS runtime cache write unavailable")
    if status != "miss":
        logger.info("TTS cache %s", status)
    return Response(audio, media_type=media_type, headers={"X-TTS-Cache": status, "X-TTS-Voice": voice})
