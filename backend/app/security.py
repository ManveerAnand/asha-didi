"""Production hardening helpers: security headers + CSP, in-process rate limiting,
body size caps, ANM PIN verification, and PHI-safe structured JSON logging.
"""
import json
import logging
import os
import re
import secrets
import threading
import time
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import HTTPException, Request

logger = logging.getLogger("uvicorn.error")
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_FORBIDDEN_LOG_KEYS = frozenset({
    "transcript", "utterance", "text", "speech", "audio", "name", "name_hi",
    "husband_name", "father_name", "phone", "phone_last4", "pin", "api_key", "key", "authorization",
})

# Compatible with Vite PWA, service worker, AudioWorklet blob:, audio blob:, Google Fonts,
# /api/claim-form inline style, and wss:/ws: duplex streaming.
CSP_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self' blob:",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com data:",
    "img-src 'self' data: blob:",
    "media-src 'self' blob: data:",
    "connect-src 'self' ws: wss: https://fonts.googleapis.com https://fonts.gstatic.com",
    "worker-src 'self' blob:",
    "manifest-src 'self'",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
])

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "microphone=(self), camera=(self), geolocation=()",
    "Content-Security-Policy": CSP_POLICY,
}

MAX_JSON_BODY_BYTES = 512 * 1024       # 512 KB for normal JSON API requests
MAX_AUDIO_BODY_BYTES = 6 * 1024 * 1024  # 6 MB for /api/stt and base64 /api/visits/offline
AUDIO_PATHS = ("/api/stt", "/api/visits/offline")


def clean_request_id(value: str | None) -> str:
    if value and _REQ_ID_RE.fullmatch(value.strip()):
        return value.strip()
    return secrets.token_hex(6)


def log_event(event: str, *, level: int = logging.INFO, **fields) -> None:
    """Emit a single-line structured JSON log with request_id, redacting any PHI/secret keys."""
    safe = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "event": event,
        "request_id": request_id_var.get(),
    }
    for key, value in fields.items():
        if key.lower() in _FORBIDDEN_LOG_KEYS:
            safe[key] = "[REDACTED]"
        else:
            safe[key] = value
    logger.log(level, json.dumps(safe, ensure_ascii=False, separators=(",", ":")))


class SlidingWindowLimiter:
    """Thread-safe in-process sliding-window rate limiter (stdlib only, no Redis required)."""

    def __init__(self, window_seconds: float = 60.0):
        self.window = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def allow(self, bucket: str, client_key: str, limit: int) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - self.window
        key = (bucket, client_key)
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(self.window - (now - q[0])) + 1)
                return False, retry_after
            q.append(now)
            # Bound memory if many unique clients hit the server.
            if len(self._hits) > 4096:
                stale = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
                for k in stale:
                    del self._hits[k]
            return True, 0


limiter = SlidingWindowLimiter(window_seconds=60.0)
anm_pin_limiter = SlidingWindowLimiter(window_seconds=900.0)

DEFAULT_CORS_ORIGINS = (
    "https://asha-didi.onrender.com",
    "https://localhost",
    "http://localhost",
    "capacitor://localhost",
    "http://localhost:5173",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:8000",
)

_BUCKET_LIMITS = {
    "/api/stt": ("RATE_LIMIT_STT", 120),
    "/api/tts": ("RATE_LIMIT_TTS", 400),
    "/api/converse": ("RATE_LIMIT_CONVERSE", 240),
}


class BodyTooLargeError(Exception):
    """Raised when a streamed/chunked request body exceeds max_body_bytes()."""


def reset_limiters() -> None:
    limiter.reset()
    anm_pin_limiter.reset()


def allowed_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if raw:
        origins = [item.strip() for item in raw.split(",") if item.strip()]
        if origins:
            return origins
    return list(DEFAULT_CORS_ORIGINS)


def client_ip(conn) -> str:
    """Return the real client IP (rightmost X-Forwarded-For entry added by the reverse proxy, never X-Demo-Workspace)."""
    forwarded = conn.headers.get("x-forwarded-for") or ""
    parts = [part.strip() for part in forwarded.split(",") if part.strip()]
    if parts:
        return parts[-1]
    return conn.client.host if conn.client else "unknown"


def rate_limit_check(request: Request) -> int | None:
    """Return Retry-After seconds if rate-limited, else None. Strictly keyed by real client IP."""
    if os.getenv("RATE_LIMIT_ENABLED", "1").strip() in ("0", "false", "no"):
        return None
    path = request.url.path
    spec = _BUCKET_LIMITS.get(path)
    if not spec or request.method != "POST":
        return None
    env_var, default_limit = spec
    try:
        limit = int(os.getenv(env_var, str(default_limit)))
    except ValueError:
        limit = default_limit
    ok, retry_after = limiter.allow(path, client_ip(request), limit)
    if not ok:
        log_event("rate_limited", level=logging.WARNING, path=path, retry_after=retry_after)
        return retry_after
    return None


def max_body_bytes(path: str) -> int:
    return MAX_AUDIO_BODY_BYTES if path in AUDIO_PATHS else MAX_JSON_BODY_BYTES


def require_anm_pin(request: Request) -> None:
    """Optional PIN gate for /api/anm/* endpoints when ANM_PIN env var is configured, with brute-force lockout."""
    expected = os.getenv("ANM_PIN", "").strip()
    if not expected:
        return
    ip = client_ip(request)
    try:
        max_attempts = max(1, int(os.getenv("ANM_PIN_MAX_ATTEMPTS", "5")))
    except ValueError:
        max_attempts = 5
    provided = (request.headers.get("x-anm-pin") or "").strip()
    if not provided or not secrets.compare_digest(provided, expected):
        ok, retry_after = anm_pin_limiter.allow("anm_pin_fail", ip, max_attempts)
        log_event("anm_auth_rejected", level=logging.WARNING, path=request.url.path)
        if not ok:
            raise HTTPException(
                429,
                {
                    "error": "anm_pin_locked",
                    "text": "Bahut baar galat PIN dala gaya. 15 minute baad dobara koshish kijiye.",
                    "speech": "बहुत बार ग़लत पिन डाला गया। पंद्रह मिनट बाद दोबारा कोशिश कीजिए।",
                },
                headers={"Retry-After": str(retry_after)},
            )
        raise HTTPException(
            401,
            {
                "error": "anm_pin_required",
                "text": "ANM PIN galat ya khaali hai.",
                "speech": "एएनएम पिन ग़लत या खाली है।",
            },
        )
