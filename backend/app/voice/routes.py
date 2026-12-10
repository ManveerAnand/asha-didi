import asyncio
import logging
from typing import Annotated
from weakref import WeakValueDictionary

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import cache, sarvam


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


def _require_configured() -> None:
    if not sarvam.configured_keys():
        raise HTTPException(503, "key not set")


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
async def speech_to_text(_: Annotated[None, Depends(_require_configured)], audio: Annotated[UploadFile, File()]):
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

    # Strictly retry with a backup key ONLY on confirmed SarvamQuotaError (never on timeouts, 5xx, or 429 rate limits).
    while True:
        key = sarvam.active_key()
        if key is None:
            raise HTTPException(402, _NO_CREDITS_STT)
        try:
            transcript = await sarvam.transcribe(key, content, filename, content_type)
            if sarvam.is_garbled_transcript(transcript):
                logger.info("Sarvam STT rejected empty/garbled transcript (len=%d)", len(transcript))
                return {
                    "transcript": "",
                    "garbled": True,
                    "text": "Awaaz saaf samjhi nahi. Kripaya dobara boliye.",
                    "speech": "आवाज़ साफ़ समझी नहीं। कृपया दोबारा बोलिए।",
                }
            return {"transcript": transcript}
        except sarvam.SarvamBudgetError as exc:
            raise HTTPException(402, {**_NO_CREDITS_STT, "code": "daily_budget"}) from exc
        except sarvam.SarvamQuotaError as exc:
            if sarvam.active_key() is None:
                raise HTTPException(402, _NO_CREDITS_STT) from exc
            continue
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise HTTPException(502, {
                "error": "speech recognition unavailable",
                "code": "stt_unavailable",
                "text": "Awaaz abhi server par nahi sunai di. Phone se bol sakti hain.",
                "speech": "आवाज़ अभी सर्वर पर नहीं सुनाई दी। फ़ोन से बोल सकती हैं।",
            }) from exc


@router.post("/tts")
async def text_to_speech(payload: SpeechInput):
    text = cache.normalize_text(payload.text)
    if not text:
        raise HTTPException(400, "empty text")
    key = cache.cache_key(text, payload.lang)
    directory = cache.runtime_dir()
    lock = tts_locks.get(key)
    if lock is None:
        lock = tts_locks[key] = asyncio.Lock()
    async with lock:
        found = await asyncio.to_thread(cache.find_audio, key, directory)
        if found:
            audio, media_type, status = found
        else:
            _require_configured()
            raw_audio = None
            while raw_audio is None:
                api_key = sarvam.active_key()
                if api_key is None:
                    raise HTTPException(402, _NO_CREDITS_TTS)
                logger.info("TTS cache miss; requesting Sarvam")
                try:
                    raw_audio = await sarvam.synthesize(api_key, text, payload.lang)
                except sarvam.SarvamBudgetError as exc:
                    raise HTTPException(402, {**_NO_CREDITS_TTS, "code": "daily_budget"}) from exc
                except sarvam.SarvamQuotaError as exc:
                    if sarvam.active_key() is None:
                        raise HTTPException(402, _NO_CREDITS_TTS) from exc
                    continue
                except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
                    raise HTTPException(502, {
                        "error": "speech synthesis unavailable",
                        "code": "tts_unavailable",
                    }) from exc
            audio, extension = await asyncio.to_thread(cache.runtime_format, raw_audio)
            media_type, status = cache.MEDIA_TYPES[extension], "miss"
            try:
                await asyncio.to_thread(cache.store_runtime, directory, key, extension, audio)
            except OSError:
                logger.warning("TTS runtime cache write unavailable")
    if status != "miss":
        logger.info("TTS cache %s", status)
    return Response(audio, media_type=media_type, headers={"X-TTS-Cache": status})
