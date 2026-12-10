"""Voice engine benchmark: STT WER (when Sarvam has credits), NLU field accuracy, TTFA (classic & duplex),
and filler/noise false-reply rate.

Loads API keys from repo `.env` without ever printing them. When Sarvam has credits, synthesises a
fixed 20-utterance WAV set with Bulbul once (cached in --wav-dir) and benchmarks live STT, classic TTS,
and duplex WS streaming. When Sarvam is out of credits (HTTP 402 / no_credits), cleanly records
`sarvam_status: "no_credits"` and still measures ground-truth NLU field accuracy, /api/converse +
baked/offline TTS latency, and filler/noise false-reply rate.

Usage:
    python web/qa/voice_benchmark.py --output <json> [--wav-dir <dir>] [--sentence-split]
"""
import argparse
import asyncio
import io
import json
import math
import os
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.nlu.extract import _name_token
from app.nlu.lexicon import tokenize
from app.voice import sarvam, stream as voice_stream

from free_port import free_port

PORT = free_port()
BASE = f"http://127.0.0.1:{PORT}"
WS_BASE = f"ws://127.0.0.1:{PORT}"

# 20 realistic ASHA utterances (Devanagari speech for Bulbul synthesis + expected NLU fields).
UTTERANCES = [
    {
        "id": "u01",
        "speech": "ललिता देवी, चार महीने, बीपी चेक किया, आयरन की गोली दी।",
        "expected": {"beneficiary_name": "Lalita Devi", "visit_type": "ANC", "pregnancy_month": 4,
                     "services_given": ["bp_check", "ifa_tablets"]},
    },
    {
        "id": "u02",
        "speech": "रमेश वाली सुनीता, आठ महीने, पैरों में सूजन और सिर दर्द है।",
        "expected": {"beneficiary_name": "Sunita Devi", "visit_type": "ANC", "pregnancy_month": 8,
                     "symptoms": ["swelling", "headache"]},
    },
    {
        "id": "u03",
        "speech": "रेखा के बच्चे को बुखार है और दूध नहीं पी रहा।",
        "expected": {"beneficiary_name": "Rekha Kumari", "visit_type": "HBNC",
                     "symptoms": ["fever", "not_feeding"]},
    },
    {
        "id": "u04",
        "speech": "ममता देवी, तीन महीने, बीपी 150 बाय 95 था, चक्कर आ रहा है।",
        "expected": {"beneficiary_name": "Mamta Devi", "visit_type": "ANC", "pregnancy_month": 3,
                     "symptoms": ["high_bp"], "readings": {"bp_sys": 150, "bp_dia": 95}},
    },
    {
        "id": "u05",
        "speech": "अंजलि को आज टीका लगाया।",
        "expected": {"beneficiary_name": "Anjali", "visit_type": "IMMUNISATION",
                     "services_given": ["vaccine_given"]},
    },
    {
        "id": "u06",
        "speech": "पूजा देवी की नसबंदी हो गई।",
        "expected": {"beneficiary_name": "Pooja Devi", "visit_type": "FP_REFERRAL",
                     "services_given": ["fp_service_done"]},
    },
    {
        "id": "u07",
        "speech": "रानी के बच्चे को एक सौ तीन डिग्री बुखार है।",
        "expected": {"beneficiary_name": "Rani Kumari", "visit_type": "HBNC",
                     "symptoms": ["fever"], "readings": {"temp_f": 103}},
    },
    {
        "id": "u08",
        "speech": "नीलम देवी, पाँच महीने, बीपी एक सौ चालीस बाय नब्बे था।",
        "expected": {"beneficiary_name": "Neelam Devi", "visit_type": "ANC", "pregnancy_month": 5,
                     "symptoms": ["high_bp"], "readings": {"bp_sys": 140, "bp_dia": 90}},
    },
    {
        "id": "u09",
        "speech": "कविता कुमारी, आठवाँ महीना, खून आ रहा है, पीएचसी भेजा।",
        "expected": {"beneficiary_name": "Kavita Kumari", "visit_type": "ANC", "pregnancy_month": 8,
                     "symptoms": ["bleeding"], "referral_made": True},
    },
    {
        "id": "u10",
        "speech": "रेखा के लइका दू दिन के बा, दूध नइखे पियत और देह ठंढा बा।",
        "expected": {"beneficiary_name": "Rekha Kumari", "visit_type": "HBNC", "child_age_days": 2,
                     "symptoms": ["not_feeding", "cold_body"]},
    },
    {
        "id": "u11",
        "speech": "सीमा के बच्चे को 24 दिन हुए, वज़न 2.4 किलो, बुखार नहीं है।",
        "expected": {"beneficiary_name": "Seema Devi", "visit_type": "HBNC", "child_age_days": 24,
                     "symptoms": [], "readings": {"weight_kg": 2.4}},
    },
    {
        "id": "u12",
        "speech": "ऋतु के बच्चे की साँस 64 है और पसली चल रही है।",
        "expected": {"beneficiary_name": "Ritu Kumari", "visit_type": "HBNC",
                     "symptoms": ["fast_breathing", "chest_indrawing"], "readings": {"rr": 64}},
    },
    {
        "id": "u13",
        "speech": "गीता के बच्चे को सात दिन, नाभि में मवाद है।",
        "expected": {"beneficiary_name": "Geeta Devi", "visit_type": "HBNC", "child_age_days": 7,
                     "symptoms": ["umbilical_infection"]},
    },
    {
        "id": "u14",
        "speech": "मंजू देवी को अंतरा इंजेक्शन लग गया।",
        "expected": {"beneficiary_name": "Manju Devi", "visit_type": "FP_REFERRAL",
                     "services_given": ["fp_service_done"]},
    },
    {
        "id": "u15",
        "speech": "संगीता को कॉपर टी के लिए बताया।",
        "expected": {"beneficiary_name": "Sangeeta Devi", "visit_type": "FP_REFERRAL",
                     "services_given": ["fp_counselling"]},
    },
    {
        "id": "u16",
        "speech": "ललिता चार महीने, टीटी का टीका लगाया, वज़न 52 किलो, एचबी 9.5।",
        "expected": {"beneficiary_name": "Lalita Devi", "visit_type": "ANC", "pregnancy_month": 4,
                     "services_given": ["tt_injection", "weight_check"], "readings": {"weight_kg": 52, "hb": 9.5}},
    },
    {
        "id": "u17",
        "speech": "रानी के बच्चे को दिन में पाँच बार दूध पिया और पेशाब चार बार किया।",
        "expected": {"beneficiary_name": "Rani Kumari", "visit_type": "HBNC",
                     "symptoms": ["low_feeding", "low_urine"], "readings": {"feeds_per_day": 5, "urine_per_day": 4}},
    },
    {
        "id": "u18",
        "speech": "रेखा देवी, छह महीने, पेट में तेज़ दर्द और बच्चा कम हिल रहा है।",
        "expected": {"beneficiary_name": "Rekha Devi", "visit_type": "ANC", "pregnancy_month": 6,
                     "symptoms": ["severe_abdominal_pain", "reduced_fetal_movement"]},
    },
    {
        "id": "u19",
        "speech": "राहुल को दस्त है, ओआरएस दिया और ज़िंक दी।",
        "expected": {"beneficiary_name": "Rahul", "visit_type": "OTHER",
                     "other": ["diarrhoea", "ors_given", "zinc_given"]},
    },
    {
        "id": "u20",
        "speech": "ममता देवी, तीन महीने, कपार दरद बा और पाँव फूलल बा।",
        "expected": {"beneficiary_name": "Mamta Devi", "visit_type": "ANC", "pregnancy_month": 3,
                     "symptoms": ["headache", "swelling"]},
    },
]

FILLER_TESTS = [
    {"id": "f01", "text": "हम्म"},
    {"id": "f02", "text": "अरे"},
    {"id": "f03", "text": "हैं"},
    {"id": "f04", "text": "अच्छा वो तो"},
    {"id": "f05", "text": "ओह"},
    {"id": "f06", "text": "hmm umm"},
    {"id": "f07", "text": "जी अच्छा"},
]


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def resample_to_16k_mono(wav_bytes: bytes) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return subprocess.run(
            [ffmpeg, "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", "-f", "wav", "pipe:1"],
            input=wav_bytes, capture_output=True, check=True, timeout=20,
        ).stdout
    with wave.open(io.BytesIO(wav_bytes), "rb") as src:
        rate, channels, width, frames = src.getframerate(), src.getnchannels(), src.getsampwidth(), src.readframes(src.getnframes())
    if rate == 16000 and channels == 1 and width == 2:
        return wav_bytes
    count = len(frames) // (width * channels)
    samples = struct.unpack(f"<{count * channels}h", frames)
    mono = [samples[i * channels] for i in range(count)]
    ratio = rate / 16000.0
    out_len = int(len(mono) / ratio)
    resampled = []
    for i in range(out_len):
        pos = i * ratio
        lo = int(pos)
        hi = min(lo + 1, len(mono) - 1)
        frac = pos - lo
        resampled.append(int(mono[lo] * (1 - frac) + mono[hi] * frac))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(16000)
        dst.writeframes(struct.pack(f"<{len(resampled)}h", *resampled))
    return buf.getvalue()


def silence_wav(seconds: float = 1.2, amplitude: int = 8) -> bytes:
    n = int(16000 * seconds)
    samples = [int(amplitude * math.sin(i * 0.13)) for i in range(n)]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(16000)
        dst.writeframes(struct.pack(f"<{n}h", *samples))
    return buf.getvalue()


def pcm_from_wav(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes), "rb") as src:
        return src.readframes(src.getnframes())


def norm_words(text: str) -> list[str]:
    return [_name_token(w) for w in tokenize(text) if w != "|"]


def wer(ref: list[str], hyp: list[str]) -> float:
    if not ref:
        return 0.0 if not hyp else 1.0
    m, n = len(ref), len(hyp)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, n + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            prev, dp[j] = dp[j], min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
    return dp[n] / m


def score_fields(expected: dict, got: dict) -> tuple[int, int, list[str]]:
    hits = 0
    total = 0
    misses = []
    for key, want in expected.items():
        if key == "readings":
            got_r = got.get("readings") or {}
            for rk, rv in want.items():
                total += 1
                gv = got_r.get(rk)
                if gv is not None and abs(float(gv) - float(rv)) < 0.05:
                    hits += 1
                else:
                    misses.append(f"readings.{rk}: want {rv}, got {gv}")
        elif isinstance(want, list):
            total += 1
            got_set = set(got.get(key) or [])
            if (not want and not got_set) or (want and set(want).issubset(got_set)):
                hits += 1
            else:
                misses.append(f"{key}: want {want}, got {got.get(key)}")
        else:
            total += 1
            if got.get(key) == want:
                hits += 1
            else:
                misses.append(f"{key}: want {want}, got {got.get(key)}")
    return hits, total, misses


async def try_ensure_wavs(wav_dir: Path) -> tuple[dict[str, Path], str]:
    wav_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    if not sarvam.configured_keys():
        return paths, "missing"
    for item in UTTERANCES:
        path = wav_dir / f"{item['id']}.wav"
        if not path.is_file() or path.stat().st_size < 1000:
            while True:
                active = sarvam.active_key()
                if not active:
                    return {}, "no_credits"
                try:
                    raw = await sarvam.synthesize(active, item["speech"], "hi-IN", codec="wav")
                    path.write_bytes(resample_to_16k_mono(raw))
                    break
                except sarvam.SarvamQuotaError:
                    continue
                except Exception:
                    return {}, "unavailable"
        paths[item["id"]] = path
    return paths, "ok"


def start_server(temp_dir: str, env_vars: dict[str, str]):
    env = {
        **os.environ,
        **env_vars,
        "STATIC_DIR": str(ROOT / "web" / "dist"),
        "DB_DIR": temp_dir,
        "TTS_CACHE_DIR": str(Path(temp_dir) / "tts-cache"),
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(60):
        try:
            urllib.request.urlopen(f"{BASE}/api/health", timeout=1)
            return server
        except OSError:
            time.sleep(0.25)
    server.kill()
    raise SystemExit("benchmark server did not start")


async def run_duplex_typed(ws_id: str, transcript: str) -> tuple[float, dict] | None:
    uri = f"{WS_BASE}/api/voice/stream?ws={ws_id}"
    try:
        async with websockets.connect(uri, open_timeout=10) as ws:
            ready = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if ready.get("type") != "ready":
                return None
            t0 = time.perf_counter()
            await ws.send(json.dumps({
                "type": "turn", "turn": 1,
                "request": {"session_id": None, "transcript": transcript, "screen": "home"},
            }))
            result = None
            first_audio_ms = None
            while True:
                msg = await asyncio.wait_for(ws.recv(), 15)
                if isinstance(msg, bytes):
                    if first_audio_ms is None:
                        first_audio_ms = (time.perf_counter() - t0) * 1000
                    continue
                data = json.loads(msg)
                if data.get("type") == "turn":
                    result = data.get("result")
                elif data.get("type") == "speech_end":
                    break
            return first_audio_ms or 0.0, result or {}
    except Exception:
        return None


async def benchmark(wav_dir: Path, sentence_split: bool, use_gemini: bool) -> dict:
    env_file = load_env(ROOT / ".env")
    for env_name in sarvam.KEY_ENV_VARS:
        val = env_file.get(env_name, "").strip()
        if val:
            os.environ[env_name] = val
    wavs, sarvam_probe = await try_ensure_wavs(wav_dir)

    server_env = {
        env_name: (env_file.get(env_name, "").strip() if sarvam_probe == "ok" else "")
        for env_name in sarvam.KEY_ENV_VARS
    }
    if use_gemini:
        server_env["GEMINI_API_KEY"] = env_file.get("GEMINI_API_KEY", "")
        server_env["GEMINI_API_KEY_2"] = env_file.get("GEMINI_API_KEY_2", "")
    else:
        server_env["GEMINI_API_KEY"] = ""
        server_env["GEMINI_API_KEY_2"] = ""

    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp, server_env)
        try:
            async with httpx.AsyncClient(base_url=BASE, timeout=20.0) as client:
                ws_headers = {"X-Demo-Workspace": "bench-main"}
                health = (await client.get("/api/health")).json()
                await client.get("/api/households", headers=ws_headers)
                # Warm offline clip manifest fetch latency (what client uses when Sarvam has no credits).
                manifest = (await client.get("/audio/offline/manifest.json")).json()["clips"] if (ROOT / "web" / "dist" / "audio" / "offline" / "manifest.json").is_file() else {}
                sample_clip = next(iter(manifest.values()), None)

                stt_wers = []
                stt_field_hits = stt_field_total = 0
                gt_field_hits = gt_field_total = 0
                conv_field_hits = conv_field_total = 0
                typed_ttfas = []
                voice_ttfas = []
                converse_times = []
                brains: dict[str, int] = {}
                per_utterance = []

                for item in UTTERANCES:
                    # 1. Pure NLU extraction on ground truth (keyless deterministic or configured).
                    gt_resp = await client.post("/api/visits/draft", json={"transcript": item["speech"]}, headers=ws_headers)
                    gt_fields = gt_resp.json()["fields"]
                    gh, gt_t, g_miss = score_fields(item["expected"], gt_fields)
                    gt_field_hits += gh
                    gt_field_total += gt_t

                    # 2. Optional live Sarvam STT if credits available.
                    stt_ms = 0.0
                    transcript = item["speech"]
                    u_wer = None
                    if sarvam_probe == "ok" and item["id"] in wavs:
                        t_stt0 = time.perf_counter()
                        stt_resp = await client.post(
                            "/api/stt",
                            files={"audio": (f"{item['id']}.wav", wavs[item["id"]].read_bytes(), "audio/wav")},
                        )
                        stt_ms = (time.perf_counter() - t_stt0) * 1000
                        if stt_resp.status_code == 200:
                            transcript = stt_resp.json()["transcript"]
                            u_wer = wer(norm_words(item["speech"]), norm_words(transcript))
                            stt_wers.append(u_wer)
                        elif stt_resp.status_code == 402:
                            sarvam_probe = "no_credits"

                    # 3. Full /api/converse turn + first audio fetch (live TTS or baked/offline clip).
                    t_conv0 = time.perf_counter()
                    conv_resp = await client.post(
                        "/api/converse",
                        json={"session_id": None, "transcript": transcript, "screen": "home"},
                        headers={"X-Demo-Workspace": f"bench-{item['id']}"},
                    )
                    t_conv1 = time.perf_counter()
                    conv = conv_resp.json()
                    brains[conv.get("brain", "unknown")] = brains.get(conv.get("brain", "unknown"), 0) + 1
                    draft_action = next((a for a in conv.get("actions", []) if a.get("type") == "show_draft"), None)
                    got_fields = draft_action["draft"]["fields"] if draft_action else {}
                    ch, ct, c_miss = score_fields(item["expected"], got_fields)
                    conv_field_hits += ch
                    conv_field_total += ct
                    if u_wer is not None:
                        stt_field_hits += ch
                        stt_field_total += ct

                    reply_speech = conv["reply"]["speech"]
                    sents = voice_stream.sentences(reply_speech) or [reply_speech]
                    tts_target = sents[0] if sentence_split else reply_speech

                    t_tts0 = time.perf_counter()
                    tts_source = "none"
                    if sarvam_probe == "ok":
                        r_tts = await client.post("/api/tts", json={"text": tts_target, "lang": "hi-IN"})
                        if r_tts.status_code == 200:
                            tts_source = r_tts.headers.get("X-TTS-Cache", "live")
                        elif r_tts.status_code == 402:
                            sarvam_probe = "no_credits"
                    if tts_source == "none":
                        # Check bundled full-sentence hit first, then offline stitched clip fetch.
                        r_tts = await client.post("/api/tts", json={"text": tts_target, "lang": "hi-IN"})
                        if r_tts.status_code == 200:
                            tts_source = r_tts.headers.get("X-TTS-Cache", "bundled")
                        elif sample_clip:
                            await client.get(f"/audio/offline/{sample_clip}")
                            tts_source = "offline-clips"
                    t_tts1 = time.perf_counter()

                    conv_ms = (t_conv1 - t_conv0) * 1000
                    tts_ms = (t_tts1 - t_tts0) * 1000
                    converse_times.append(conv_ms)
                    typed_ttfas.append(conv_ms + tts_ms)
                    if stt_ms > 0:
                        voice_ttfas.append(stt_ms + conv_ms + tts_ms)

                    per_utterance.append({
                        "id": item["id"],
                        "wer": round(u_wer, 3) if u_wer is not None else None,
                        "gt_field_hits": f"{gh}/{gt_t}",
                        "conv_field_hits": f"{ch}/{ct}",
                        "gt_misses": g_miss,
                        "conv_misses": c_miss,
                        "brain": conv.get("brain"),
                        "converse_ms": round(conv_ms, 1),
                        "tts_ms": round(tts_ms, 1),
                        "tts_source": tts_source,
                    })

                # 4. Duplex typed TTFA when Sarvam has credits.
                duplex_typed_ttfas = []
                if sarvam_probe == "ok":
                    for idx, item in enumerate(UTTERANCES[:5]):
                        res = await run_duplex_typed(f"bench-dt-{idx}", item["speech"])
                        if res:
                            duplex_typed_ttfas.append(res[0])

                # 5. Filler / noise-only false-reply rate.
                filler_wrong = 0
                filler_details = []
                for f in FILLER_TESTS:
                    r = await client.post(
                        "/api/converse",
                        json={"session_id": None, "transcript": f["text"], "screen": "home"},
                        headers={"X-Demo-Workspace": f"bench-{f['id']}"},
                    )
                    body = r.json()
                    ok = (not body.get("actions")) and body["reply"]["text"] in ("Ji, boliye.", "Ji, sun rahi hoon.")
                    if not ok:
                        filler_wrong += 1
                    filler_details.append({"id": f["id"], "ok": ok, "reply": body["reply"]["text"], "actions": len(body.get("actions", []))})

                def pct(values, p):
                    if not values:
                        return None
                    s = sorted(values)
                    k = min(len(s) - 1, max(0, int(math.ceil(len(s) * p / 100.0)) - 1))
                    return round(s[k], 1)

                return {
                    "sarvam_live_status": sarvam_probe,
                    "use_gemini": use_gemini,
                    "sentence_split": sentence_split,
                    "utterances_count": len(UTTERANCES),
                    "mean_wer": round(statistics.mean(stt_wers), 4) if stt_wers else None,
                    "gt_field_accuracy": round(gt_field_hits / max(1, gt_field_total), 4),
                    "gt_field_counts": f"{gt_field_hits}/{gt_field_total}",
                    "converse_field_accuracy": round(conv_field_hits / max(1, conv_field_total), 4),
                    "converse_field_counts": f"{conv_field_hits}/{conv_field_total}",
                    "stt_field_accuracy": round(stt_field_hits / max(1, stt_field_total), 4) if stt_field_total else None,
                    "converse_median_ms": round(statistics.median(converse_times), 1),
                    "classic_typed_ttfa_median_ms": round(statistics.median(typed_ttfas), 1),
                    "classic_typed_ttfa_p95_ms": pct(typed_ttfas, 95),
                    "classic_voice_ttfa_median_ms": round(statistics.median(voice_ttfas), 1) if voice_ttfas else None,
                    "duplex_typed_ttfa_median_ms": round(statistics.median(duplex_typed_ttfas), 1) if duplex_typed_ttfas else None,
                    "filler_wrong_count": filler_wrong,
                    "filler_total": len(filler_details),
                    "filler_false_reply_rate": round(filler_wrong / len(filler_details), 4),
                    "brains": brains,
                    "filler_details": filler_details,
                    "per_utterance": per_utterance,
                }
        finally:
            server.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav-dir", type=Path, default=Path(tempfile.gettempdir()) / "asha-voice-bench-wavs")
    parser.add_argument("--output", type=Path, help="Write JSON report to this path")
    parser.add_argument("--sentence-split", action="store_true", help="Count first-sentence TTS as classic TTFA")
    parser.add_argument("--with-gemini", action="store_true", default=True)
    parser.add_argument("--no-gemini", action="store_false", dest="with_gemini")
    args = parser.parse_args()

    result = asyncio.run(benchmark(args.wav_dir, args.sentence_split, args.with_gemini))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {k: v for k, v in result.items() if k not in ("per_utterance", "filler_details")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
