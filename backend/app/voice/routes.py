import os
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import sarvam


router = APIRouter(prefix="/api")
MAX_AUDIO_BYTES = 4 * 1024 * 1024


class SpeechInput(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    lang: str = "hi-IN"


def _api_key() -> str:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "key not set")
    return key


@router.post("/stt")
async def speech_to_text(key: Annotated[str, Depends(_api_key)], audio: Annotated[UploadFile, File()]):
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
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(502, "speech recognition unavailable") from exc
    return {"transcript": transcript}


@router.post("/tts")
async def text_to_speech(key: Annotated[str, Depends(_api_key)], payload: SpeechInput):
    if not payload.text.strip():
        raise HTTPException(400, "empty text")
    try:
        audio = await sarvam.synthesize(key, payload.text, payload.lang)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(502, "speech synthesis unavailable") from exc
    return Response(audio, media_type="audio/wav")
