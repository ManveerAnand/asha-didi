import asyncio
import base64
import hashlib
import io
import logging
import os
import re
import threading
import time
import unicodedata
import wave
from datetime import date
from typing import Literal
from weakref import WeakKeyDictionary

import httpx


STT_MODEL = "saaras:v4"
TTS_MODEL = "bulbul:v4-flash"
TTS_SPEAKER = "simran_hi_conversation"
_BASE_URL = "https://api.sarvam.ai"
KEY_ENV_VARS = (
    "SARVAM_API_KEY",
    "SARVAM_API_KEY_2",
    "SARVAM_API_KEY_3",
    "SARVAM_API_KEY_4",
    "SARVAM_API_KEY_5",
)
DEFAULT_NO_CREDITS_TTL_SECONDS = 300.0
DEFAULT_DAILY_STT_LIMIT = 500
DEFAULT_DAILY_TTS_LIMIT = 2000
# Verified Pay-as-you-go Sarvam AI rates (excl. GST): Saaras STT ₹0.49/min, Bulbul v4 Flash TTS ₹2.00/1k chars.
STT_RATE_INR_PER_MIN = 0.49
TTS_RATE_INR_PER_1K_CHARS = 2.00
logger = logging.getLogger("uvicorn.error")

_exhausted_key_until: dict[str, float] = {}
_budget_lock = threading.Lock()
_budget_day: str = ""
_budget_counts: dict[str, int] = {"stt": 0, "tts": 0}
_usage_lock = threading.Lock()
_usage_by_key: dict[str, dict[str, float | int]] = {}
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


def _refund_daily_budget(kind: Literal["stt", "tts"]) -> None:
    """Undo a pre-charged daily budget increment when a call fails over due to confirmed quota exhaustion."""
    with _budget_lock:
        if _budget_counts[kind] > 0:
            _budget_counts[kind] -= 1


def key_slot_label(key: str) -> str:
    """Return a non-secret slot label ('key_1'..'key_5') for a configured Sarvam key."""
    for idx, env in enumerate(KEY_ENV_VARS, start=1):
        if os.getenv(env, "").strip() == key:
            return f"key_{idx}"
    return "key_other"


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


def _estimate_audio_seconds(audio: bytes, content_type: str = "", filename: str = "") -> float:
    """Measure WAV duration exactly; estimate compressed audio duration from typical voice bitrates."""
    if not audio:
        return 0.0
    if len(audio) >= 12 and audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(audio), "rb") as wav:
                rate = wav.getframerate()
                if rate > 0:
                    return max(0.0, wav.getnframes() / float(rate))
        except (wave.Error, EOFError):
            pass
    hint = f"{content_type} {filename}".lower()
    # Opus/WebM/OGG/M4A voice recordings average ~32 kbps (4,000 B/s); MP3 averages ~48 kbps (6,000 B/s).
    bytes_per_sec = 6000.0 if ("mpeg" in hint or "mp3" in hint) else 4000.0
    return max(0.1, len(audio) / bytes_per_sec)


def _cost_inr(stt_seconds: float, tts_chars: int) -> float:
    return (stt_seconds / 60.0) * STT_RATE_INR_PER_MIN + (tts_chars / 1000.0) * TTS_RATE_INR_PER_1K_CHARS


def _slot_bucket(slot: str) -> dict[str, float | int]:
    bucket = _usage_by_key.get(slot)
    if bucket is None:
        bucket = {"stt_calls": 0, "stt_seconds": 0.0, "tts_calls": 0, "tts_chars": 0}
        _usage_by_key[slot] = bucket
    return bucket


def record_stt_usage(key: str, seconds: float, *, calls: int = 1, log: bool = True) -> None:
    """Record Sarvam STT seconds for a key slot without ever logging the raw key or transcript."""
    seconds = max(0.0, float(seconds))
    slot = key_slot_label(key)
    with _usage_lock:
        bucket = _slot_bucket(slot)
        bucket["stt_calls"] = int(bucket["stt_calls"]) + max(0, calls)
        bucket["stt_seconds"] = float(bucket["stt_seconds"]) + seconds
        total_sec = float(bucket["stt_seconds"])
        est = _cost_inr(total_sec, int(bucket["tts_chars"]))
    if log:
        logger.info(
            "Sarvam STT usage key=%s seconds=%.2f total_seconds=%.2f est_inr=%.4f",
            slot, seconds, total_sec, est,
        )


def record_tts_usage(key: str, chars: int, *, calls: int = 1, log: bool = True) -> None:
    """Record Sarvam TTS characters for a key slot without ever logging the raw key or text."""
    chars = max(0, int(chars))
    slot = key_slot_label(key)
    with _usage_lock:
        bucket = _slot_bucket(slot)
        bucket["tts_calls"] = int(bucket["tts_calls"]) + max(0, calls)
        bucket["tts_chars"] = int(bucket["tts_chars"]) + chars
        total_chars = int(bucket["tts_chars"])
        est = _cost_inr(float(bucket["stt_seconds"]), total_chars)
    if log:
        logger.info(
            "Sarvam TTS usage key=%s chars=%d total_chars=%d est_inr=%.4f",
            slot, chars, total_chars, est,
        )


def usage_summary() -> dict:
    """Return per-key and total Sarvam STT/TTS usage metrics and estimated INR cost for /api/health."""
    today = date.today().isoformat()
    with _usage_lock:
        by_key: dict[str, dict[str, float | int]] = {}
        total_stt_calls = 0
        total_stt_seconds = 0.0
        total_tts_calls = 0
        total_tts_chars = 0
        for slot in sorted(_usage_by_key):
            b = _usage_by_key[slot]
            sc = int(b["stt_calls"])
            ss = float(b["stt_seconds"])
            tc = int(b["tts_calls"])
            tch = int(b["tts_chars"])
            total_stt_calls += sc
            total_stt_seconds += ss
            total_tts_calls += tc
            total_tts_chars += tch
            by_key[slot] = {
                "stt_calls": sc,
                "stt_seconds": round(ss, 2),
                "tts_calls": tc,
                "tts_chars": tch,
                "estimated_inr": round(_cost_inr(ss, tch), 4),
            }
    with _budget_lock:
        stt_used = _budget_counts["stt"] if _budget_day == today else 0
        tts_used = _budget_counts["tts"] if _budget_day == today else 0
    return {
        "rates_inr": {
            "stt_per_min": STT_RATE_INR_PER_MIN,
            "tts_per_1k_chars": TTS_RATE_INR_PER_1K_CHARS,
        },
        "totals": {
            "stt_calls": total_stt_calls,
            "stt_seconds": round(total_stt_seconds, 2),
            "tts_calls": total_tts_calls,
            "tts_chars": total_tts_chars,
            "estimated_inr": round(_cost_inr(total_stt_seconds, total_tts_chars), 4),
        },
        "by_key": by_key,
        "daily_budget": {
            "stt_used": stt_used,
            "stt_limit": _daily_limit("stt"),
            "tts_used": tts_used,
            "tts_limit": _daily_limit("tts"),
        },
    }


def reset_status() -> None:
    global _budget_day
    _exhausted_key_until.clear()
    with _budget_lock:
        _budget_day = ""
        _budget_counts["stt"] = 0
        _budget_counts["tts"] = 0
    with _usage_lock:
        _usage_by_key.clear()


_NOISE_ONLY_RE = re.compile(
    r"^(?:\s|[.,!?।\-:;~…\"'()\[\]{}]|hm+|hmm+|um+|uh+|ah+|er+|oh+|o|arre|are|arey|अरे|ओह|ओ|हम्म+|ह्म्म+|अं|आह)+$",
    re.IGNORECASE,
)
_HAS_SPEECH_CHAR_RE = re.compile(r"[\u0900-\u097FA-Za-z0-9]")
_VALID_CHAR_RE = re.compile(r"[\u0900-\u097FA-Za-z0-9\s.,!?।\-/:₹%+'\"]")
_DIGIT_RE = re.compile(r"[0-9\u0966-\u096F]")
_LETTER_RE = re.compile(r"[\u0900-\u097FA-Za-z]")


def is_garbled_transcript(raw: str) -> bool:
    """Return True when an STT transcript is empty, pure noise, foreign-script garbage, or repetitive stutter."""
    text = unicodedata.normalize("NFC", raw or "").strip()
    if not text or "\ufffd" in text:
        return True
    if not _HAS_SPEECH_CHAR_RE.search(text):
        return True
    if _NOISE_ONLY_RE.match(text):
        return True

    non_space = re.sub(r"\s+", "", text)
    valid_non_space = sum(1 for ch in non_space if _VALID_CHAR_RE.match(ch))
    if non_space and (valid_non_space / len(non_space)) < 0.5:
        return True

    has_digits = bool(_DIGIT_RE.search(text))
    letters = _LETTER_RE.findall(text)
    if not has_digits and len(letters) < 2:
        return True

    stripped = re.sub(r"[.,!?।\-:;~…\"'()\[\]{}]", "", non_space).lower()
    if not has_digits and len(stripped) >= 3 and len(set(stripped)) == 1:
        return True

    words = [w for w in re.sub(r"[.,!?।]", " ", text.lower()).split() if w]
    if len(words) >= 4:
        run = 1
        for i in range(1, len(words)):
            if words[i] == words[i - 1]:
                run += 1
                if run >= 4:
                    return True
            else:
                run = 1
    return False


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
        _refund_daily_budget("stt")
        mark_no_credits(key, f"STT HTTP {response.status_code}")
        raise SarvamQuotaError(f"Sarvam STT quota error (HTTP {response.status_code})")
    response.raise_for_status()
    payload = response.json()
    transcript = payload["transcript"]
    if not isinstance(transcript, str):
        raise ValueError("Invalid Sarvam transcript")
    reported_duration = payload.get("audio_duration") or payload.get("duration")
    if isinstance(reported_duration, (int, float)) and reported_duration > 0:
        duration_s = float(reported_duration)
    else:
        duration_s = _estimate_audio_seconds(audio, content_type, filename)
    record_stt_usage(key, duration_s)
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
        _refund_daily_budget("tts")
        mark_no_credits(key, f"TTS HTTP {response.status_code}")
        raise SarvamQuotaError(f"Sarvam TTS quota error (HTTP {response.status_code})")
    response.raise_for_status()
    audio = base64.b64decode(response.json()["audios"][0], validate=True)
    if not _is_valid_audio(audio, codec):
        raise ValueError(f"Invalid Sarvam {codec.upper()}")
    record_tts_usage(key, len(text))
    return audio
