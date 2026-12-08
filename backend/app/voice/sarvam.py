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
KEY_ENV_VARS = ("SARVAM_API_KEY", "SARVAM_API_KEY_2", "SARVAM_API_KEY_3")
logger = logging.getLogger("uvicorn.error")

_exhausted_key_hashes: set[str] = set()
_clients: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = WeakKeyDictionary()


class SarvamQuotaError(Exception):
    """Raised ONLY when Sarvam confirms exhausted credits or invalid subscription auth."""


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def configured_keys() -> list[str]:
    """Return configured Sarvam keys in strict priority order, deduplicated."""
    seen: set[str] = set()
    keys: list[str] = []
    for env in KEY_ENV_VARS:
        val = os.getenv(env, "").strip()
        if val and val not in seen:
            seen.add(val)
            keys.append(val)
    return keys


def active_key() -> str | None:
    """Return the first configured key that has NOT been confirmed out-of-credits."""
    for key in configured_keys():
        if _key_hash(key) not in _exhausted_key_hashes:
            return key
    return None


def sarvam_status() -> Literal["ok", "no_credits", "missing"]:
    keys = configured_keys()
    if not keys:
        return "missing"
    return "ok" if active_key() is not None else "no_credits"


def mark_no_credits(key: str, reason: str = "") -> None:
    if not key:
        return
    digest = _key_hash(key)
    if digest in _exhausted_key_hashes:
        return
    _exhausted_key_hashes.add(digest)
    keys = configured_keys()
    idx = next((i + 1 for i, k in enumerate(keys) if k == key), None)
    nxt = active_key()
    if nxt is not None:
        nxt_idx = next((i + 1 for i, k in enumerate(keys) if k == nxt), None)
        logger.warning(
            "Sarvam key #%s credits unavailable (%s); failing over to backup key #%s",
            idx or "?", reason or "insufficient_quota", nxt_idx or "?",
        )
    else:
        logger.warning(
            "Sarvam credits unavailable (%s); all configured keys exhausted — degrading to baked/offline Bulbul clips and local voice fallback",
            reason or "insufficient_quota",
        )


def reset_status() -> None:
    _exhausted_key_hashes.clear()


def is_quota_response(status_code: int, body_text: str = "") -> bool:
    """Strictly match confirmed out-of-credits or invalid auth. Never match 5xx, timeouts, or 429 rate limits."""
    if status_code in (401, 402, 403):
        return True
    if 400 <= status_code < 500:
        lower = (body_text or "").lower()
        return any(
            marker in lower
            for marker in ("insufficient_quota", "no credits", "out of credits", "credits exhausted")
        )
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
    if _key_hash(key) in _exhausted_key_hashes:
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
    if _key_hash(key) in _exhausted_key_hashes:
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
