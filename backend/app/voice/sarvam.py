import asyncio
import base64
import hashlib
import logging
import os
import threading
import time
from datetime import date
from typing import Literal
from weakref import WeakKeyDictionary

import httpx


STT_MODEL = "saaras:v4"
TTS_MODEL = "bulbul:v4-flash"
TTS_SPEAKER = "simran_hi_conversation"
_BASE_URL = "https://api.sarvam.ai"
KEY_ENV_VARS = ("SARVAM_API_KEY", "SARVAM_API_KEY_2", "SARVAM_API_KEY_3")
DEFAULT_NO_CREDITS_TTL_SECONDS = 300.0
DEFAULT_DAILY_STT_LIMIT = 500
DEFAULT_DAILY_TTS_LIMIT = 2000
logger = logging.getLogger("uvicorn.error")

_exhausted_key_until: dict[str, float] = {}
_budget_lock = threading.Lock()
_budget_day: str = ""
_budget_counts: dict[str, int] = {"stt": 0, "tts": 0}
_clients: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = WeakKeyDictionary()


class SarvamQuotaError(Exception):
    """Raised ONLY when Sarvam confirms exhausted credits or invalid subscription auth."""


class SarvamBudgetError(Exception):
    """Raised when the local daily Sarvam call budget is reached (soft-degrades without touching backup keys)."""


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def no_credits_ttl_seconds() -> float:
    raw = os.getenv("SARVAM_NO_CREDITS_TTL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_NO_CREDITS_TTL_SECONDS
    try:
        value = float(raw)
        return value if value > 0 else DEFAULT_NO_CREDITS_TTL_SECONDS
    except ValueError:
        return DEFAULT_NO_CREDITS_TTL_SECONDS


def _prune_expired_exhaustion(now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    expired = [digest for digest, until in _exhausted_key_until.items() if now >= until]
    for digest in expired:
        del _exhausted_key_until[digest]


def _is_exhausted(key: str, now: float | None = None) -> bool:
    _prune_expired_exhaustion(now)
    return _key_hash(key) in _exhausted_key_until


def _daily_limit(kind: Literal["stt", "tts"]) -> int:
    env = "SARVAM_DAILY_STT_LIMIT" if kind == "stt" else "SARVAM_DAILY_TTS_LIMIT"
    default = DEFAULT_DAILY_STT_LIMIT if kind == "stt" else DEFAULT_DAILY_TTS_LIMIT
    raw = os.getenv(env, "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def consume_daily_budget(kind: Literal["stt", "tts"]) -> None:
    """Enforce a daily per-process Sarvam call ceiling so public traffic cannot drain credits."""
    global _budget_day
    limit = _daily_limit(kind)
    if limit <= 0:
        return
    today = date.today().isoformat()
    with _budget_lock:
        if _budget_day != today:
            _budget_day = today
            _budget_counts["stt"] = 0
            _budget_counts["tts"] = 0
        if _budget_counts[kind] >= limit:
            logger.warning("Daily Sarvam %s budget reached (%s/%s); soft-degrading", kind.upper(), _budget_counts[kind], limit)
            raise SarvamBudgetError(f"Daily Sarvam {kind} budget reached")
        _budget_counts[kind] += 1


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
    """Return the first configured key that is NOT currently in a no-credits cooldown."""
    now = time.monotonic()
    _prune_expired_exhaustion(now)
    for key in configured_keys():
        if _key_hash(key) not in _exhausted_key_until:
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
    now = time.monotonic()
    _prune_expired_exhaustion(now)
    digest = _key_hash(key)
    if digest in _exhausted_key_until:
        return
    ttl = no_credits_ttl_seconds()
    _exhausted_key_until[digest] = now + ttl
    keys = configured_keys()
    idx = next((i + 1 for i, k in enumerate(keys) if k == key), None)
    nxt = active_key()
    if nxt is not None:
        nxt_idx = next((i + 1 for i, k in enumerate(keys) if k == nxt), None)
        logger.warning(
            "Sarvam key #%s credits unavailable (%s); failing over to backup key #%s (cooldown %.0fs)",
            idx or "?", reason or "insufficient_quota", nxt_idx or "?", ttl,
        )
    else:
        logger.warning(
            "Sarvam credits unavailable (%s); all configured keys in %.0fs cooldown — degrading to baked/offline Bulbul clips and local voice fallback",
            reason or "insufficient_quota", ttl,
        )


def reset_status() -> None:
    global _budget_day
    _exhausted_key_until.clear()
    with _budget_lock:
        _budget_day = ""
        _budget_counts["stt"] = 0
        _budget_counts["tts"] = 0


def is_quota_response(status_code: int, body_text: str = "") -> bool:
    """Strictly match confirmed out-of-credits or invalid auth. Never match 429 rate limits, 5xx, or timeouts."""
    if status_code == 429:
        return False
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
    if _is_exhausted(key):
        raise SarvamQuotaError("Sarvam credits exhausted")
    consume_daily_budget("stt")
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


def _is_valid_audio(audio: bytes, codec: str) -> bool:
    if len(audio) < 4:
        return False
    if audio[:4] == b"RIFF" and len(audio) >= 12 and audio[8:12] == b"WAVE":
        return True
    if codec == "mp3":
        # MP3 starts with an ID3 tag or an MPEG frame sync header (11 set bits: 0xFF 0xE0).
        return audio[:3] == b"ID3" or (audio[0] == 0xFF and (audio[1] & 0xE0) == 0xE0)
    return False


async def synthesize(key: str, text: str, language: str, *, codec: Literal["mp3", "wav"] = "mp3") -> bytes:
    if _is_exhausted(key):
        raise SarvamQuotaError("Sarvam credits exhausted")
    consume_daily_budget("tts")
    client = _http_client()
    response = await client.post(
        f"{_BASE_URL}/text-to-speech",
        headers={"api-subscription-key": key},
        json={
            "text": text,
            "language_code": language,
            "model": TTS_MODEL,
            "speaker": TTS_SPEAKER,
            "output_audio_codec": codec,
            "pace": 1.0,
            "temperature": 0.5,
        },
    )
    if is_quota_response(response.status_code, response.text):
        mark_no_credits(key, f"TTS HTTP {response.status_code}")
        raise SarvamQuotaError(f"Sarvam TTS quota error (HTTP {response.status_code})")
    response.raise_for_status()
    audio = base64.b64decode(response.json()["audios"][0], validate=True)
    if not _is_valid_audio(audio, codec):
        raise ValueError(f"Invalid Sarvam {codec.upper()}")
    return audio
