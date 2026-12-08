import asyncio
import logging
import os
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


def _api_key() -> str:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "key not set")
    return key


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
async def speech_to_text(key: Annotated[str, Depends(_api_key)], audio: Annotated[UploadFile, File()]):
    if sarvam.sarvam_status() == "no_credits":
        raise HTTPException(402, _NO_CREDITS_STT)
    content = await audio.read(MAX_AUDIO_BYTES + 1)
    if not content:
        raise HTTPException(400, "empty audio")
    if len(content) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "audio too large")
    try:
        transcript = await sarvam.transcribe(
            # Sarvam rejects codec parameters ("audio/webm;codecs=opus", Android Chrome's default) but accepts the bare type.
            key, content, audio.filename or "recording.webm", (audio.content_type or "application/octet-stream").split(";")[0].strip()
        )
    except sarvam.SarvamQuotaError as exc:
        raise HTTPException(402, _NO_CREDITS_STT) from exc
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(502, {
            "error": "speech recognition unavailable",
            "code": "stt_unavailable",
            "text": "Awaaz abhi server par nahi sunai di. Phone se bol sakti hain.",
            "speech": "आवाज़ अभी सर्वर पर नहीं सुनाई दी। फ़ोन से बोल सकती हैं।",
        }) from exc
    return {"transcript": transcript}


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
        found = cache.find_audio(key, directory)
        if found:
            audio, media_type, status = found
        else:
            api_key = _api_key()
            if sarvam.sarvam_status() == "no_credits":
                raise HTTPException(402, _NO_CREDITS_TTS)
            logger.info("TTS cache miss; requesting Sarvam")
            try:
                wav = await sarvam.synthesize(api_key, text, payload.lang)
            except sarvam.SarvamQuotaError as exc:
                raise HTTPException(402, _NO_CREDITS_TTS) from exc
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
                raise HTTPException(502, {
                    "error": "speech synthesis unavailable",
                    "code": "tts_unavailable",
                }) from exc
            audio, extension = await asyncio.to_thread(cache.runtime_format, wav)
            media_type, status = cache.MEDIA_TYPES[extension], "miss"
            try:
                cache.store_runtime(directory, key, extension, audio)
            except OSError:
                logger.warning("TTS runtime cache write unavailable")
    if status != "miss":
        logger.info("TTS cache %s", status)
    return Response(audio, media_type=media_type, headers={"X-TTS-Cache": status})
