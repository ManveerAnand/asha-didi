"""Full-duplex voice prototype (`?duplex=1`): one WebSocket per browser session.

Client -> server: binary 16 kHz PCM16 mono frames; JSON {"type": "turn"|"speak"|"interrupt", ...}.
Server -> client: JSON partial/final/vad/turn/speech_end/error events; binary audio frames tagged by
their first byte (1 = whole cached file, 2 = raw PCM16 at 16 kHz from streaming TTS).
Keys never leave the server. Any failure closes the socket and the client falls back to /api/stt.
"""
import asyncio
import base64
import contextlib
import io
import json
import logging
import os
import re
import threading
import wave

import websockets
from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app import security
from app.brain.routes import ConverseInput, converse

from . import cache, sarvam
from .routes import router

try:  # per-visitor demo workspaces; HTTP middleware sets them, but WebSockets bypass it
    from app import workspace as demo
    from app.db import workspace as current_workspace
except ImportError:
    demo = None


logger = logging.getLogger("uvicorn.error")
STT_URL = ("wss://api.sarvam.ai/speech-to-text-realtime/ws?language_code=hi-IN&model=saaras:v4&mode=codemix"
           "&stream_type=fast&sample_rate=16000&encoding=linear16&silence_duration_ms={silence}")
TTS_URL = f"wss://api.sarvam.ai/text-to-speech/ws?model={sarvam.TTS_MODEL}&send_completion_event=true"
TTS_CONFIG = {"type": "config", "data": {
    "language_code": "hi-IN", "speaker": sarvam.TTS_SPEAKER, "output_audio_codec": "linear16",
    "speech_sample_rate": "16000", "pace": 1.0, "temperature": 0.5, "min_buffer_size": 30}}
SILENCE_MS = int(os.getenv("DUPLEX_SILENCE_MS", "600"))  # measured: 900 ms added ~0.3 s to every turn
CACHED, PCM = b"\x01", b"\x02"
MAX_FRAME = 16000
SENTENCES = re.compile(r"[^।?!.]+[।?!.]*")
DEFAULT_MAX_PER_IP = 2
DEFAULT_MAX_TOTAL = 10
DEFAULT_MAX_LIFETIME_SECONDS = 600.0

_ws_lock = threading.Lock()
_ws_by_ip: dict[str, int] = {}
_ws_total = 0


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def acquire_stream_slot(ip: str) -> bool:
    global _ws_total
    max_per_ip = _int_env("DUPLEX_MAX_PER_IP", DEFAULT_MAX_PER_IP)
    max_total = _int_env("DUPLEX_MAX_TOTAL", DEFAULT_MAX_TOTAL)
    with _ws_lock:
        if _ws_total >= max_total or _ws_by_ip.get(ip, 0) >= max_per_ip:
            return False
        _ws_total += 1
        _ws_by_ip[ip] = _ws_by_ip.get(ip, 0) + 1
        return True


def release_stream_slot(ip: str) -> None:
    global _ws_total
    with _ws_lock:
        _ws_total = max(0, _ws_total - 1)
        count = _ws_by_ip.get(ip, 0) - 1
        if count <= 0:
            _ws_by_ip.pop(ip, None)
        else:
            _ws_by_ip[ip] = count


def reset_stream_slots() -> None:
    global _ws_total
    with _ws_lock:
        _ws_total = 0
        _ws_by_ip.clear()


def sentences(text):
    return [part.strip() for part in SENTENCES.findall(text) if part.strip()]


def wav_bytes(pcm):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(pcm)
    return buffer.getvalue()


class Session:
    def __init__(self, client, key):
        self.client = client
        self.key = key
        self.headers = {"api-subscription-key": key}
        self.speaking = None
        self.tts = None
        self.send_lock = asyncio.Lock()
        self.stt_seconds = 0.0

    async def send(self, message):
        async with self.send_lock:
            if isinstance(message, bytes):
                await self.client.send_bytes(message)
            else:
                await self.client.send_text(json.dumps(message, ensure_ascii=False))

    async def tts_socket(self):
        if self.tts is None or self.tts.close_code is not None:
            self.tts = await websockets.connect(TTS_URL, additional_headers=self.headers, open_timeout=5)
            await self.tts.send(json.dumps(TTS_CONFIG))
        return self.tts

    async def drop_tts(self):
        tts, self.tts = self.tts, None
        if tts is not None:
            with contextlib.suppress(Exception):
                await tts.close()

    async def synthesize(self, sentence):
        tts = await self.tts_socket()
        await tts.send(json.dumps({"type": "text", "data": {"text": sentence}}))
        await tts.send(json.dumps({"type": "flush"}))
        pcm = bytearray()
        while True:
            message = json.loads(await asyncio.wait_for(tts.recv(), 10))
            if message["type"] == "audio":
                chunk = base64.b64decode(message["data"]["audio"])
                pcm += chunk
                await self.send(PCM + chunk)
            elif message["type"] == "event":
                sarvam.record_tts_usage(self.key, len(sentence))
                return bytes(pcm)
            else:
                raise ValueError(f"TTS error: {message.get('data')}")

    async def speak(self, text, turn_id):
        text = cache.normalize_text(text)
        try:
            if text:
                key = cache.cache_key(text, "hi-IN")
                whole = await asyncio.to_thread(cache.find_audio, key, cache.runtime_dir())
                if whole:
                    await self.send(CACHED + whole[0])
                else:
                    # Synthesize the entire reply in one whole-sentence pass so there are never audible joins.
                    pcm = await self.synthesize(text)
                    if pcm:
                        with contextlib.suppress(OSError):
                            await asyncio.to_thread(cache.store_runtime, cache.runtime_dir(), key, ".wav", wav_bytes(pcm))
            await self.send({"type": "speech_end", "turn": turn_id})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("duplex TTS failed: %s", type(exc).__name__)
            await self.drop_tts()
            await self.send({"type": "speech_end", "turn": turn_id, "error": "tts"})

    async def interrupt(self):
        task, self.speaking = self.speaking, None
        if task and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            # Audio already requested from Sarvam would arrive late on this socket, so start a clean one.
            await self.drop_tts()

    async def start_speaking(self, text, turn_id):
        await self.interrupt()
        self.speaking = asyncio.create_task(self.speak(text, turn_id))

    async def turn(self, message):
        turn_id = message.get("turn")
        token = None
        try:
            payload = ConverseInput.model_validate(message.get("request") or {})
            if demo and not demo.single_file():
                ws = demo.clean(self.client.query_params.get("ws")) or demo.clean(self.client.cookies.get(demo.COOKIE))
                if not ws:
                    raise HTTPException(409, "workspace missing")
                await asyncio.to_thread(demo.ensure, ws)
                token = current_workspace.set(ws)
            result = await converse(payload)
        except HTTPException as exc:
            await self.send({"type": "turn", "turn": turn_id, "status": exc.status_code, "error": exc.detail})
            return
        except ValidationError:
            await self.send({"type": "turn", "turn": turn_id, "status": 422, "error": "invalid request"})
            return
        except Exception:  # never leave the phone waiting on a turn that died
            logger.exception("duplex turn failed")
            await self.send({"type": "turn", "turn": turn_id, "status": 500, "error": "turn failed"})
            return
        finally:
            if token is not None:
                current_workspace.reset(token)
        await self.send({"type": "turn", "turn": turn_id, "status": 200, "result": result})
        if not message.get("silent"):  # silent replies: the phone shows the slips and asks only for a danger line
            await self.start_speaking(result["reply"]["speech"], turn_id)

    async def upstream(self, stt):
        async for raw in stt:
            message = json.loads(raw)
            event = message.get("event")
            if event == "transcript.partial":
                await self.send({"type": "partial", "text": message["text"]})
            elif event == "transcript.final":
                text = message.get("text") or ""
                if not sarvam.is_garbled_transcript(text):
                    await self.send({"type": "final", "text": text})
            elif event in ("vad.speech_start", "vad.speech_end"):
                await self.send({"type": "vad", "speaking": event == "vad.speech_start"})
            elif event == "error" and message.get("is_fatal"):
                raise ConnectionError(message.get("code"))

    async def downstream(self, stt):
        turns = set()
        while True:
            message = await self.client.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("bytes"):
                frame = message["bytes"]
                if len(frame) > MAX_FRAME or len(frame) % 2:
                    raise ValueError("bad audio frame")
                frame_seconds = len(frame) / 32000.0
                self.stt_seconds += frame_seconds
                sarvam.record_stt_usage(self.key, frame_seconds, calls=0, log=False)
                await stt.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(frame).decode()}))
                continue
            data = json.loads(message.get("text") or "{}")
            kind = data.get("type")
            if kind == "turn":
                task = asyncio.create_task(self.turn(data))
                turns.add(task)
                task.add_done_callback(turns.discard)
            elif kind == "speak" and isinstance(data.get("text"), str) and len(data["text"]) <= 2500:
                await self.start_speaking(data["text"], data.get("turn"))
            elif kind == "interrupt":
                await self.interrupt()


@router.websocket("/voice/stream")
async def voice_stream(client: WebSocket):
    await client.accept()
    if not sarvam.configured_keys():
        await client.close(4503, "key not set")
        return
    ip = security.client_ip(client)
    if not acquire_stream_slot(ip):
        security.log_event("duplex_ws_capped", level=logging.WARNING)
        await client.close(4429, "too many voice streams")
        return
    max_lifetime = _float_env("DUPLEX_MAX_LIFETIME_SECONDS", DEFAULT_MAX_LIFETIME_SECONDS)
    try:
        while True:
            key = sarvam.active_key()
            if not key:
                await client.close(4402, "sarvam no credits")
                return
            session = Session(client, key)
            try:
                async with websockets.connect(STT_URL.format(silence=SILENCE_MS), additional_headers=session.headers,
                                              open_timeout=5) as stt:
                    await session.tts_socket()  # pre-opened so the first reply skips the ~0.4 s handshake
                    await session.send({"type": "ready"})
                    reader = asyncio.create_task(session.upstream(stt))
                    writer = asyncio.create_task(session.downstream(stt))
                    done, pending = await asyncio.wait(
                        {reader, writer},
                        timeout=max_lifetime,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    for task in done:
                        task.result()
                    if not done:
                        with contextlib.suppress(Exception):
                            await client.close(1000, "session lifetime reached")
                return
            except (WebSocketDisconnect, asyncio.CancelledError):
                return
            except Exception as exc:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                body = str(exc)
                confirmed_quota = (
                    (status_code is not None and sarvam.is_quota_response(status_code, body))
                    or (
                        status_code != 429
                        and any(marker in body.lower() for marker in ("insufficient_quota", "no credits", "out of credits"))
                    )
                )
                if confirmed_quota:
                    sarvam.mark_no_credits(key, f"duplex WS {status_code or type(exc).__name__}")
                    if sarvam.active_key() is not None:
                        continue
                    with contextlib.suppress(Exception):
                        await client.close(4402, "sarvam no credits")
                    return
                logger.warning("duplex stream closed: %s", type(exc).__name__)
                with contextlib.suppress(Exception):
                    await client.close(1011, "voice stream unavailable")
                return
            finally:
                if session.stt_seconds > 0:
                    sarvam.record_stt_usage(session.key, 0.0, calls=1, log=True)
                await session.interrupt()
                await session.drop_tts()
    finally:
        release_stream_slot(ip)
