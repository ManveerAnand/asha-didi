import asyncio
import base64
import hashlib
import logging
import os
from typing import Literal
from weakref import WeakKeyDictionary

import httpx


STT_MODEL = "saaras:v4"
TTS_MODEL = "bulbul:v4-flash"
TTS_SPEAKER = "simran_hi_conversation"
_BASE_URL = "https://api.sarvam.ai"
logger = logging.getLogger("uvicorn.error")

_no_credits_key_hash: str | None = None
_clients: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = WeakKeyDictionary()


class SarvamQuotaError(Exception):
    """Raised when Sarvam rejects a request due to exhausted credits or invalid auth."""


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def sarvam_status() -> Literal["ok", "no_credits", "missing"]:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        return "missing"
    if _no_credits_key_hash == _key_hash(key):
        return "no_credits"
    return "ok"


def mark_no_credits(key: str, reason: str = "") -> None:
    global _no_credits_key_hash
    if not key:
        return
    digest = _key_hash(key)
    if _no_credits_key_hash != digest:
        _no_credits_key_hash = digest
        logger.warning(
            "Sarvam credits unavailable (%s); degrading to baked/offline Bulbul clips and local voice fallback",
            reason or "insufficient_quota",
        )


def reset_status() -> None:
    global _no_credits_key_hash
    _no_credits_key_hash = None


def is_quota_response(status_code: int, body_text: str = "") -> bool:
    if status_code in (401, 402, 403):
        return True
    if 400 <= status_code < 500:
        lower = (body_text or "").lower()
        return any(marker in lower for marker in ("insufficient_quota", "no credits", "out of credits", "quota"))
    return False


def _http_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=12.0,
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20, keepalive_expiry=60.0),
        )
        _clients[loop] = client
    return client


async def close_clients() -> None:
    for client in list(_clients.values()):
        if not client.is_closed:
            await client.aclose()
    _clients.clear()


async def transcribe(key: str, audio: bytes, filename: str, content_type: str) -> str:
    if _no_credits_key_hash == _key_hash(key):
        raise SarvamQuotaError("Sarvam credits exhausted")
    client = _http_client()
    response = await client.post(
        f"{_BASE_URL}/speech-to-text",
        headers={"api-subscription-key": key},
        files={"file": (filename, audio, content_type)},
        data={"model": STT_MODEL, "language_code": "hi-IN", "mode": "codemix"},
    )
    if is_quota_response(response.status_code, response.text):
        mark_no_credits(key, f"STT HTTP {response.status_code}")
        raise SarvamQuotaError(f"Sarvam STT quota error (HTTP {response.status_code})")
    response.raise_for_status()
    transcript = response.json()["transcript"]
    if not isinstance(transcript, str):
        raise ValueError("Invalid Sarvam transcript")
    return transcript.strip()


async def synthesize(key: str, text: str, language: str) -> bytes:
    if _no_credits_key_hash == _key_hash(key):
        raise SarvamQuotaError("Sarvam credits exhausted")
    client = _http_client()
    response = await client.post(
        f"{_BASE_URL}/text-to-speech",
        headers={"api-subscription-key": key},
        json={
            "text": text,
            "language_code": language,
            "model": TTS_MODEL,
            "speaker": TTS_SPEAKER,
            "output_audio_codec": "wav",
            "pace": 1.0,
            "temperature": 0.5,
        },
    )
    if is_quota_response(response.status_code, response.text):
        mark_no_credits(key, f"TTS HTTP {response.status_code}")
        raise SarvamQuotaError(f"Sarvam TTS quota error (HTTP {response.status_code})")
    response.raise_for_status()
    audio = base64.b64decode(response.json()["audios"][0], validate=True)
    if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise ValueError("Invalid Sarvam WAV")
    return audio
