"""IndicF5 sidecar on the same machine (tts-lab/indicf5_server.py). Local: no cloud call, no key, no quota."""
import os
import time

import httpx

from . import cache

URL = os.environ.get("INDICF5_URL", "http://127.0.0.1:3701")  # QA points it at a dead port
# Cache identity; change the second value when the sidecar's reference clip changes.
VOICE = ("indicf5", "didi-voice-sample")
HEALTH_SECONDS = 1.0
HEALTH_TTL_SECONDS = 10.0
SPEAK_SECONDS = 20.0

_health = {"at": float("-inf"), "ok": False}


class IndicF5Error(Exception):
    """The sidecar cannot serve the request; the caller moves on to the next provider."""


def reset() -> None:
    _health.update(at=float("-inf"), ok=False)


def ready() -> bool:
    """Probe /health, remembering the answer briefly so a laptop without the sidecar pays at most 1 s now and then."""
    now = time.monotonic()
    if now - _health["at"] >= HEALTH_TTL_SECONDS:
        try:
            ok = httpx.get(f"{URL}/health", timeout=HEALTH_SECONDS, trust_env=False).status_code == 200
        except httpx.HTTPError:
            ok = False
        _health.update(at=now, ok=ok)
    return _health["ok"]


async def speak(text: str) -> bytes:
    """Return mp3. Numbers go as Hindi words: nobody has checked how the model reads digits."""
    try:
        async with httpx.AsyncClient(timeout=SPEAK_SECONDS, trust_env=False) as client:
            response = await client.post(f"{URL}/tts", json={"text": cache.spoken_numbers(text)})
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise IndicF5Error(type(exc).__name__) from None
    if not cache.is_mp3(response.content):
        raise IndicF5Error("not mp3")
    return response.content
