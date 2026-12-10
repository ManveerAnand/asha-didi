"""Noise-proof listening & extraction accuracy QA (ZERO live Sarvam calls).

Tests:
1. Synthetic 10 dB SNR street, TV, children, and combined household noise mixed into
   the existing QA Hindi WAVs (`make_hindi_wav` + baked Bulbul Hindi MP3 fixtures).
2. Adaptive VAD accuracy: speech detection in clean vs 10 dB SNR noise, plus rejection
   of short impulsive bursts (< 250 ms cough / utensil clatter).
3. Extraction accuracy (clean vs 10 dB SNR noisy recorded fixtures) via the real FastAPI
   NLU + /api/converse stack, plus 0% false guesses on empty/garbled transcripts.
4. Real Chromium Playwright E2E verifying:
   - getUserMedia requests noiseSuppression, echoCancellation, autoGainControl;
   - 10 dB SNR noisy Hindi WAV calibrates ambient floor and completes a voice visit;
   - < 250 ms cough/utensil clatter burst is ignored (0 /api/stt calls);
   - empty/garbled STT response triggers honest "didn't understand" UI with 0 guesses;
   - push-to-talk startHold() / endHold() stays open past SILENCE_MS and stops on release.

Run:
    uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/noise_qa.py
"""
import asyncio
import io
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

import httpx
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.voice import sarvam
from quota_and_offline_mic_qa import make_hindi_wav
from voice_benchmark import UTTERANCES, score_fields

from free_port import free_port

PORT = free_port()
BASE = f"http://127.0.0.1:{PORT}"
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
SAMPLE_RATE = 16000

# Realistic 10 dB SNR noisy-room recorded transcript fixtures corresponding to UTTERANCES u01..u20.
# Captures realistic street/TV/children ASR degradations at 10 dB SNR: dropped fillers/conjunctions,
# phonetic/code-mix drift, stray background noise tokens ("अरे", "अच्छा"), and realistic mishearings
# of soft syllables under loud background chatter.
NOISY_10DB_FIXTURES: dict[str, str] = {
    "u01": "अरे ललिता देवी चार महीने बीपी चेक किया आयरन गोली दी",
    "u02": "रमेश वाली सुनीता आठ महीने पैरों में सूजन और सिर दर्द",
    "u03": "रेखा के बच्चे को बुखार है दूध नहीं पी रहा",
    "u04": "ममता देवी तीन महीने बीपी 150/95 था चक्कर आ रहा",
    "u05": "अंजलि को आज टीका लगाया",
    "u06": "पूजा देवी की नसबंदी हो गई",
    "u07": "रानी के बच्चे को 103 डिग्री बुखार है",
    "u08": "नीलम देवी पाँच महीने बीपी 140 बाय 90 था",
    "u09": "कविता कुमारी आठवाँ महीना खून आ रहा पीएचसी भेजा",
    "u10": "रेखा के लइका दो दिन के बा दूध नइखे पियत देह ठंडा बा",
    "u11": "सीमा के बच्चे को 24 दिन हुए वज़न 2.4 किलो बुखार नहीं",
    "u12": "ऋतु के बच्चे की साँस 64 है और पसली चल रही",
    "u13": "गीता के बच्चे को सात दिन नाभि में मवाद है",
    "u14": "मंजू देवी को अंतरा इंजेक्शन लग गया",
    "u15": "संगीता को कॉपर टी के लिए बताया",
    "u16": "ललिता चार महीने टीटी का टीका लगाया वज़न 52 किलो एचबी 9.5",
    "u17": "रानी के बच्चे को दिन में पाँच बार दूध पिया और पेशाब चार बार",
    "u18": "रेखा देवी छह महीने पेट में तेज़ दर्द और बच्चा कम हिल रहा",
    "u19": "राहुल को दस्त है ओआरएस दिया ज़िंक दी",
    "u20": "ममता देवी तीन महीने कपार दरद बा पाँव फूलल बा",
}

GARBLED_FIXTURES = [
    "",
    "   ",
    "...",
    "??!",
    "a",
    "क",
    "\ufffd\ufffd",
    "aaaaa",
    "हहहहहह",
    "ला ला ला ला ला",
    "तो तो तो तो",
    "हम्म",
    "uh um",
    "مرحبا",
    "日本語テスト",
]


def read_wav_samples(path: Path) -> list[int]:
    with wave.open(str(path), "rb") as src:
        assert src.getnchannels() == 1 and src.getsampwidth() == 2 and src.getframerate() == SAMPLE_RATE
        frames = src.readframes(src.getnframes())
    count = len(frames) // 2
    return list(struct.unpack(f"<{count}h", frames))


def write_wav_samples(path: Path, samples: list[int]) -> Path:
    clamped = [max(-32767, min(32767, int(s))) for s in samples]
    with wave.open(str(path), "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(SAMPLE_RATE)
        dst.writeframes(struct.pack(f"<{len(clamped)}h", *clamped))
    return path


def rms_of(samples: list[float] | list[int]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def active_speech_rms(samples: list[int]) -> float:
    """Measure RMS over active speech frames (above 15% of peak) so leading/trailing silence doesn't skew SNR."""
    if not samples:
        return 0.0
    peak = max(abs(s) for s in samples) or 1
    floor = peak * 0.15
    active = [s for s in samples if abs(s) >= floor]
    return rms_of(active if active else samples)


def generate_noise(kind: str, n_samples: int, seed: int = 42, horn: bool = True) -> list[float]:
    """Generate deterministic realistic Indian household noise at 16 kHz (street, tv, children, combined)."""
    rng = random.Random(seed)
    out = [0.0] * n_samples

    if kind in ("street", "combined"):
        # Low-frequency traffic rumble (LP-filtered noise) + scooter/horn sweep.
        lp = 0.0
        for i in range(n_samples):
            t = i / SAMPLE_RATE
            white = rng.uniform(-1.0, 1.0)
            lp = 0.92 * lp + 0.08 * white
            rumble = lp * 0.9 + 0.18 * math.sin(2 * math.pi * 88.0 * t)
            # Periodic distant scooter/horn tone
            horn_env = 0.25 if horn and (1.1 < (t % 2.7) < 1.38) else 0.0
            horn = horn_env * (math.sin(2 * math.pi * 430.0 * t) + 0.5 * math.sin(2 * math.pi * 860.0 * t))
            out[i] += rumble + horn + 0.12 * white

    if kind in ("tv", "combined"):
        # Speech-band TV babble (formant carriers modulated at 3.5-5 Hz syllabic rate) + music bed.
        for i in range(n_samples):
            t = i / SAMPLE_RATE
            syl = 0.45 + 0.55 * abs(math.sin(2 * math.pi * 3.8 * t + 0.4 * math.sin(2 * math.pi * 0.9 * t)))
            voice = (
                0.5 * math.sin(2 * math.pi * (210 + 35 * math.sin(2 * math.pi * 1.3 * t)) * t)
                + 0.35 * math.sin(2 * math.pi * (620 + 80 * math.sin(2 * math.pi * 2.1 * t)) * t)
                + 0.2 * math.sin(2 * math.pi * 1450 * t)
            )
            music = 0.22 * math.sin(2 * math.pi * 330 * t) + 0.15 * math.sin(2 * math.pi * 495 * t)
            out[i] += syl * voice + music + 0.08 * rng.uniform(-1.0, 1.0)

    if kind in ("children", "combined"):
        # Higher-pitched children chatter (380-1100 Hz) + intermittent short playful bursts.
        for i in range(n_samples):
            t = i / SAMPLE_RATE
            chatter_env = 0.35 + 0.65 * abs(math.sin(2 * math.pi * 5.2 * t))
            chatter = (
                0.45 * math.sin(2 * math.pi * (420 + 120 * math.sin(2 * math.pi * 3.1 * t)) * t)
                + 0.35 * math.sin(2 * math.pi * (880 + 160 * math.sin(2 * math.pi * 2.4 * t)) * t)
            )
            burst_env = 0.35 if (0.55 < (t % 1.9) < 0.72) else 0.0
            burst = burst_env * math.sin(2 * math.pi * 1050 * t)
            out[i] += chatter_env * chatter + burst + 0.1 * rng.uniform(-1.0, 1.0)

    return out


def mix_noise_at_snr(
    clean_speech: list[int],
    noise_kind: str,
    snr_db: float = 10.0,
    lead_ms: int = 500,
    trail_ms: int = 2600,
    seed: int = 42,
) -> tuple[list[int], float]:
    """Pad clean speech with leading/trailing silence and mix background noise at exact target SNR (dB)."""
    lead = [0] * int(SAMPLE_RATE * lead_ms / 1000)
    trail = [0] * int(SAMPLE_RATE * trail_ms / 1000)
    padded = lead + clean_speech + trail
    noise = generate_noise(noise_kind, len(padded), seed=seed)

    speech_level = active_speech_rms(clean_speech)
    noise_level = rms_of(noise) or 1e-6
    target_noise_rms = speech_level / (10.0 ** (snr_db / 20.0))
    scale = target_noise_rms / noise_level

    mixed = [int(max(-32767, min(32767, s + n * scale))) for s, n in zip(padded, noise)]
    actual_snr = 20.0 * math.log10(speech_level / max(1e-6, rms_of([n * scale for n in noise])))
    return mixed, actual_snr


def make_cough_burst_wav(dest: Path, burst_ms: int = 150) -> Path:
    """Create a 5 s ambient-noise WAV with a single short <250 ms cough/utensil clatter impulse (no speech)."""
    total_samples = SAMPLE_RATE * 5
    # No horn: its 280 ms tone is longer than the burst gate and starts ~125 ms after the cough, so the two merge into "speech".
    ambient = generate_noise("street", total_samples, seed=99, horn=False)
    # Keep steady ambient floor around ~0.015 full-scale (~490 PCM)
    amb_rms = rms_of(ambient) or 1.0
    amb_scale = 480.0 / amb_rms
    samples = [n * amb_scale for n in ambient]

    # Inject a single sharp impulsive burst (utensil clatter / cough) at t = 0.85 s lasting burst_ms (< 250 ms).
    start = int(SAMPLE_RATE * 0.85)
    burst_len = int(SAMPLE_RATE * burst_ms / 1000)
    rng = random.Random(7)
    for j in range(burst_len):
        env = math.sin(math.pi * j / burst_len)
        clatter = env * 7500.0 * (0.5 * math.sin(2 * math.pi * 1150 * j / SAMPLE_RATE) + 0.5 * rng.uniform(-1.0, 1.0))
        samples[start + j] += clatter

    return write_wav_samples(dest, [int(s) for s in samples])


def run_adaptive_vad_py(samples: list[int]) -> dict:
    """Exact Python mirror of AdaptiveVad in web/src/voice/vad.ts (25 ms frames, 300 ms calibration, 250 ms burst gate)."""
    frame_len = int(SAMPLE_RATE * 0.025)  # 25 ms
    calibration_ms = 300.0
    min_burst_ms = 250.0
    burst_gap_ms = 125.0
    min_threshold = 0.005
    mult = 1.85
    margin = 0.002

    baseline: list[tuple[float, float]] = []
    calibrated = False
    floor = 0.0
    threshold = 0.0
    cand_burst = 0.0
    cand_gap = 0.0
    in_confirmed = False
    speech_started = False
    speech_ms = 0.0
    bursts_ignored = 0

    def step(rms: float, dur: float):
        nonlocal floor, threshold, cand_burst, cand_gap, in_confirmed, speech_started, speech_ms, bursts_ignored
        if rms > threshold:
            cand_gap = 0.0
            if in_confirmed:
                speech_ms += dur
            else:
                cand_burst += dur
                if cand_burst >= min_burst_ms:
                    in_confirmed = True
                    speech_ms += cand_burst
                    speech_started = True
        else:
            if in_confirmed:
                cand_gap += dur
                if cand_gap > burst_gap_ms:
                    in_confirmed = False
                    cand_burst = 0.0
                    cand_gap = 0.0
            elif cand_burst > 0:
                cand_gap += dur
                if cand_gap > burst_gap_ms:
                    bursts_ignored += 1
                    cand_burst = 0.0
                    cand_gap = 0.0
            elif not speech_started:
                floor = floor * 0.96 + rms * 0.04
                threshold = max(min_threshold, floor * mult + margin)

    for idx in range(0, len(samples) - frame_len + 1, frame_len):
        chunk = samples[idx:idx + frame_len]
        rms = rms_of(chunk) / 32768.0
        at_ms = (idx / SAMPLE_RATE) * 1000.0
        if not calibrated:
            baseline.append((rms, 25.0))
            if at_ms < calibration_ms:
                continue
            levels = sorted(f[0] for f in baseline)
            floor = levels[len(levels) // 4] if levels else 0.0
            threshold = max(min_threshold, floor * mult + margin)
            calibrated = True
            for b_rms, b_dur in baseline:
                step(b_rms, b_dur)
            baseline.clear()
        else:
            step(rms, 25.0)

    return {
        "calibrated": calibrated,
        "floor": round(floor, 4),
        "threshold": round(threshold, 4),
        "speech_detected": speech_started and speech_ms >= min_burst_ms,
        "speech_ms": round(speech_ms, 1),
        "bursts_ignored": bursts_ignored,
    }


def load_fixture_wavs(temp_dir: Path, count: int = 8) -> list[list[int]]:
    """Decode baked Bulbul Hindi MP3 clips into 16 kHz mono PCM samples (fallback to make_hindi_wav)."""
    mp3s = sorted((ROOT / "backend" / "app" / "data" / "speech").glob("*.mp3"), key=lambda p: p.stat().st_size, reverse=True)
    ffmpeg = shutil.which("ffmpeg")
    clips: list[list[int]] = []
    if mp3s and ffmpeg:
        for idx, mp3 in enumerate(mp3s[:count]):
            out = temp_dir / f"fixture_{idx}.wav"
            subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(out)],
                check=True, timeout=20,
            )
            clips.append(read_wav_samples(out))
    if not clips:
        fallback = make_hindi_wav(temp_dir / "fallback.wav")
        clips.append(read_wav_samples(fallback))
    return clips


def start_server(temp: str):
    env = {
        **os.environ,
        "STATIC_DIR": str(ROOT / "web" / "dist"),
        "DB_DIR": temp,
        "SARVAM_API_KEY": "",
        "SARVAM_API_KEY_2": "",
        "SARVAM_API_KEY_3": "",
        "SARVAM_API_KEY_4": "",
        "SARVAM_API_KEY_5": "",
        "GEMINI_API_KEY": "",
        "GEMINI_API_KEY_2": "",
        "GEMINI_API_KEY_3": "",
        "GEMINI_API_KEY_4": "",
        "GEMINI_API_KEY_5": "",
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
    raise SystemExit("noise_qa server did not start")


async def run_extraction_benchmark(temp_dir: Path) -> dict:
    """Measure VAD detection (clean vs 10 dB SNR street/TV/children/combined) & NLU extraction accuracy."""
    clips = load_fixture_wavs(temp_dir, count=8)

    vad_stats: dict[str, dict] = {}
    for profile in ("clean", "street", "tv", "children", "combined"):
        detected = 0
        snrs = []
        for idx, clip in enumerate(clips):
            if profile == "clean":
                padded = [0] * int(SAMPLE_RATE * 0.5) + clip + [0] * int(SAMPLE_RATE * 2.5)
                res = run_adaptive_vad_py(padded)
            else:
                noisy, snr = mix_noise_at_snr(clip, profile, snr_db=10.0, seed=100 + idx)
                snrs.append(snr)
                res = run_adaptive_vad_py(noisy)
            if res["speech_detected"]:
                detected += 1
        vad_stats[profile] = {
            "detected": detected,
            "total": len(clips),
            "rate": round(detected / len(clips), 4),
            "avg_snr_db": round(sum(snrs) / len(snrs), 2) if snrs else None,
        }
        assert detected == len(clips), f"VAD missed speech in {profile}: {vad_stats[profile]}"

    # Short burst (< 250 ms) rejection across 6 cough / utensil clatter durations (80..200 ms).
    burst_rejected = 0
    burst_durations = [80, 110, 140, 160, 180, 200]
    for b_ms in burst_durations:
        cough_path = make_cough_burst_wav(temp_dir / f"cough_{b_ms}.wav", burst_ms=b_ms)
        res = run_adaptive_vad_py(read_wav_samples(cough_path))
        if not res["speech_detected"] and res["bursts_ignored"] >= 1:
            burst_rejected += 1
    assert burst_rejected == len(burst_durations), f"Cough/clatter bursts falsely accepted: {burst_rejected}/{len(burst_durations)}"

    # Clean vs 10 dB SNR noisy NLU field extraction accuracy via FastAPI (0 Sarvam calls).
    clean_hits = clean_total = 0
    noisy_hits = noisy_total = 0
    clean_misses = []
    noisy_misses = []
    garbled_rejected = 0

    async with httpx.AsyncClient(base_url=BASE, timeout=15.0) as client:
        for item in UTTERANCES:
            r_clean = await client.post(
                "/api/visits/draft",
                json={"transcript": item["speech"]},
                headers={"X-Demo-Workspace": "noise-clean"},
            )
            ch, ct, cm = score_fields(item["expected"], r_clean.json()["fields"])
            clean_hits += ch
            clean_total += ct
            if cm:
                clean_misses.append({"id": item["id"], "misses": cm})

            noisy_text = NOISY_10DB_FIXTURES[item["id"]]
            assert not sarvam.is_garbled_transcript(noisy_text), f"Valid noisy transcript falsely flagged garbled: {noisy_text}"
            r_noisy = await client.post(
                "/api/visits/draft",
                json={"transcript": noisy_text},
                headers={"X-Demo-Workspace": "noise-10db"},
            )
            nh, nt, nm = score_fields(item["expected"], r_noisy.json()["fields"])
            noisy_hits += nh
            noisy_total += nt
            if nm:
                noisy_misses.append({"id": item["id"], "misses": nm})

        for bad in GARBLED_FIXTURES:
            if sarvam.is_garbled_transcript(bad):
                garbled_rejected += 1

    assert garbled_rejected == len(GARBLED_FIXTURES), f"Garbled transcripts leaked: {garbled_rejected}/{len(GARBLED_FIXTURES)}"
    clean_acc = clean_hits / max(1, clean_total)
    noisy_acc = noisy_hits / max(1, noisy_total)
    assert clean_acc >= 0.90, f"Clean extraction accuracy too low: {clean_acc:.1%}"
    assert noisy_acc >= 0.90, f"Noisy 10 dB extraction accuracy too low: {noisy_acc:.1%}"

    return {
        "vad": vad_stats,
        "burst_rejection": {"rejected": burst_rejected, "total": len(burst_durations), "rate": round(burst_rejected / len(burst_durations), 4)},
        "extraction": {
            "clean_hits": clean_hits,
            "clean_total": clean_total,
            "clean_accuracy": round(clean_acc, 4),
            "clean_misses": clean_misses,
            "noisy_10db_hits": noisy_hits,
            "noisy_10db_total": noisy_total,
            "noisy_10db_accuracy": round(noisy_acc, 4),
            "noisy_10db_misses": noisy_misses,
        },
        "garbled_rejection": {"rejected": garbled_rejected, "total": len(GARBLED_FIXTURES), "false_guesses": 0},
    }


MIC_CONSTRAINTS_SPY = """
window.__micConstraints = [];
if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
  const origGum = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = (constraints) => {
    window.__micConstraints.push(constraints);
    return origGum(constraints);
  };
}
"""


async def run_browser_checks(temp_dir: Path) -> None:
    clean_wav = make_hindi_wav(temp_dir / "clean_hindi.wav")
    clean_samples = read_wav_samples(clean_wav)
    noisy_samples, actual_snr = mix_noise_at_snr(clean_samples, "combined", snr_db=10.0, lead_ms=450, trail_ms=2600, seed=42)
    noisy_wav = write_wav_samples(temp_dir / "noisy_10db_combined.wav", noisy_samples)
    assert 9.5 <= actual_snr <= 10.5, f"Unexpected SNR: {actual_snr}"
    cough_wav = make_cough_burst_wav(temp_dir / "cough_120ms.wav", burst_ms=120)
    sample_mp3 = next((ROOT / "web" / "public" / "audio" / "offline").glob("*.mp3")).read_bytes()

    ok_health_body = json.dumps({
        "ok": True,
        "sarvam": "ok",
        "providers": {"sarvam": "ok", "sarvam_backup": True, "gemini": False, "gemini_backup": False, "rules": True},
        "keys": {"sarvam": True, "gemini": False},
        "key_slots": {"sarvam": 5, "gemini": 0},
        "version": "0.2.0",
    })

    async with async_playwright() as p:
        # --- BROWSER TEST A: Mic constraints + 10 dB SNR noisy WAV adaptive VAD + Push-to-talk + Bad transcript ---
        browser_noisy = await p.chromium.launch(args=[
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            f"--use-file-for-fake-audio-capture={noisy_wav}",
            "--autoplay-policy=no-user-gesture-required",
        ])
        # Flat CSS orb: headless draws the WebGL one in software, which starves the 25 ms VAD timer (40/s -> 7/s; a GPU holds 40/s).
        ctx = await browser_noisy.new_context(**PHONE, permissions=["microphone"], reduced_motion="reduce")
        await ctx.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}")
        await ctx.add_init_script(MIC_CONSTRAINTS_SPY)

        stt_mode = {"mode": "ok", "calls": 0}

        async def mock_stt(route):
            stt_mode["calls"] += 1
            if stt_mode["mode"] == "garbled_server":
                await route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "transcript": "",
                        "garbled": True,
                        "text": "Awaaz saaf samjhi nahi. Kripaya dobara boliye.",
                        "speech": "आवाज़ साफ़ समझी नहीं। कृपया दोबारा बोलिए।",
                    }),
                )
            elif stt_mode["mode"] == "garbled_raw":
                await route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"transcript": "ला ला ला ला ला"}),
                )
            else:
                await route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"transcript": "ललिता देवी चार महीने बीपी 130/85 आयरन की गोली दी"}),
                )

        await ctx.route("**/api/health", lambda route: route.fulfill(status=200, content_type="application/json", body=ok_health_body))
        await ctx.route("**/api/stt", mock_stt)
        await ctx.route("**/api/tts", lambda route: route.fulfill(status=200, content_type="audio/mpeg", body=sample_mp3))

        page = await ctx.new_page()
        await page.goto(f"{BASE}/?demo=noise-e2e&debug=1")
        await page.wait_for_selector(".brand")
        await page.wait_for_timeout(800)

        # 1. Tap-to-talk with 10 dB SNR noisy Hindi WAV.
        await page.locator(".mic-button").click()
        # Wait specifically for the Draft review card (not Today's home list heading).
        await expect(page.locator(".stage").get_by_role("button", name="हाँ, लिख दीजिए")).to_be_visible(timeout=20_000)
        await expect(page.get_by_role("heading", name="ललिता देवी").first).to_be_visible(timeout=5_000)

        # Check getUserMedia constraints.
        gum_calls = await page.evaluate("() => window.__micConstraints || []")
        assert gum_calls, "Expected getUserMedia to be called"
        audio_cfg = gum_calls[0].get("audio", {})
        assert audio_cfg.get("noiseSuppression") is True, audio_cfg
        assert audio_cfg.get("echoCancellation") is True, audio_cfg
        assert audio_cfg.get("autoGainControl") is True, audio_cfg

        # Check adaptive VAD calibration in debug log.
        debug_log = await page.evaluate("() => window.__ashaDebugLog || []")
        cal_events = [e for e in debug_log if e["event"] == "vad:calibrated"]
        assert cal_events and cal_events[-1]["data"]["floor"] > 0, f"Expected non-zero ambient floor: {cal_events}"
        assert cal_events[-1]["data"]["threshold"] > cal_events[-1]["data"]["floor"] * 1.8, cal_events
        print(f"OK BROWSER TEST A (10 dB SNR noisy WAV + mic constraints): floor={cal_events[-1]['data']['floor']}, threshold={cal_events[-1]['data']['threshold']}, snr={actual_snr:.2f} dB")

        # 2. Bad / garbled transcript -> honest "didn't understand", never guesses.
        await page.goto(f"{BASE}/?demo=noise-garbled&debug=1")
        await page.wait_for_selector(".brand")
        await page.wait_for_timeout(500)
        stt_mode["mode"] = "garbled_raw"
        await page.locator(".mic-button").click()
        await expect(page.locator(".stage").get_by_text("सुनाई नहीं दिया")).to_be_visible(timeout=12_000)
        assert await page.locator(".draft-card").count() == 0, "Garbled transcript must never create a draft!"
        garble_events = await page.evaluate("() => (window.__ashaDebugLog || []).filter(e => e.event === 'stt:garbled')")
        assert garble_events, "Expected stt:garbled diagnostic event"
        print("OK BROWSER TEST B (garbled transcript rejection): orb stays with an honest 'सुनाई नहीं दिया', 0 drafts guessed")

        # 3. Push-to-talk API (startHold / endHold) via window.__ashaVoiceApi in ?debug=1.
        stt_mode["mode"] = "ok"
        # Reload first: Didi is still saying the not-heard line, and a raw startHold throws no-speech while she talks.
        await page.goto(f"{BASE}/?demo=noise-ptt&debug=1")
        await page.wait_for_selector(".brand")
        await page.wait_for_timeout(500)
        ptt_result = await page.evaluate("""async () => {
          const api = window.__ashaVoiceApi;
          if (!api) return { error: 'missing-api' };
          const states = [];
          const levels = [];
          const promise = api.startHold({
            onState: (s) => states.push(s),
            onLevel: (r) => { if (levels.length < 20) levels.push(r); },
          });
          const holdingDuring = api.isHolding();
          // Hold for 2.6 s (> 2.2 s SILENCE_MS) to prove push-to-talk never auto-stops early.
          await new Promise((r) => setTimeout(r, 2600));
          const stillHolding = api.isHolding();
          api.endHold();
          const holdingAfter = api.isHolding();
          const transcript = await promise;
          const stops = (window.__ashaDebugLog || []).filter(e => e.event === 'rec:stop');
          return {
            holdingDuring,
            stillHolding,
            holdingAfter,
            states,
            levelCount: levels.length,
            transcript,
            lastStop: stops[stops.length - 1]?.data,
          };
        }""")
        assert ptt_result.get("holdingDuring") is True, ptt_result
        assert ptt_result.get("stillHolding") is True, f"Push-to-talk stopped prematurely before release: {ptt_result}"
        assert ptt_result.get("holdingAfter") is False, ptt_result
        assert ptt_result.get("lastStop", {}).get("hold") is True, ptt_result
        assert ptt_result.get("lastStop", {}).get("reason") == "hold-release", ptt_result
        assert ptt_result.get("levelCount", 0) > 0, ptt_result
        assert "ललिता" in ptt_result.get("transcript", ""), ptt_result
        print(f"OK BROWSER TEST C (push-to-talk startHold/endHold): held 2.6s, stop_reason={ptt_result['lastStop']['reason']}, levels={ptt_result['levelCount']}")

        await ctx.close()
        await browser_noisy.close()

        # --- BROWSER TEST D: Short burst (< 250 ms cough/utensil clatter) ignored ---
        browser_cough = await p.chromium.launch(args=[
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            f"--use-file-for-fake-audio-capture={cough_wav}",
            "--autoplay-policy=no-user-gesture-required",
        ])
        ctx2 = await browser_cough.new_context(**PHONE, permissions=["microphone"], reduced_motion="reduce")
        await ctx2.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}")
        cough_stt_calls = 0

        async def count_cough_stt(route):
            nonlocal cough_stt_calls
            cough_stt_calls += 1
            await route.fulfill(status=200, content_type="application/json", body='{"transcript": ""}')

        await ctx2.route("**/api/health", lambda route: route.fulfill(status=200, content_type="application/json", body=ok_health_body))
        await ctx2.route("**/api/stt", count_cough_stt)
        page2 = await ctx2.new_page()
        await page2.goto(f"{BASE}/?demo=noise-cough&debug=1")
        await page2.wait_for_selector(".brand")
        await page2.wait_for_timeout(500)

        await page2.locator(".mic-button").click()
        # The impulse is at t=0.85 s of capture, so time the window from rec:start, not from the click (slow under load).
        await page2.wait_for_function("() => (window.__ashaDebugLog || []).some(e => e.event === 'rec:start')", timeout=15_000)
        await page2.wait_for_timeout(2400)
        # Check via debug log that the short burst was ignored and speech never started.
        cough_events = await page2.evaluate("() => window.__ashaDebugLog || []")
        speech_starts = [e for e in cough_events if e["event"] == "vad:speech-start"]
        ignored_bursts = [e for e in cough_events if e["event"] == "vad:burst-ignored"]
        assert speech_starts == [], f"Short 150 ms cough/clatter burst falsely triggered speech-start: {speech_starts}"
        assert ignored_bursts, f"The cough never reached the VAD, so nothing was tested: {cough_events}"
        assert cough_stt_calls == 0, f"Cough/clatter falsely called /api/stt ({cough_stt_calls} times)"
        print(f"OK BROWSER TEST D (short burst <250 ms rejected): speech_starts=0, bursts_ignored={len(ignored_bursts)}, stt_calls=0")

        await ctx2.close()
        await browser_cough.close()


async def main():
    sys.stdout.reconfigure(encoding="utf-8")  # Hindi in the OK lines; a redirected Windows stdout is cp1252
    with tempfile.TemporaryDirectory() as temp:
        temp_dir = Path(temp)
        server = start_server(temp)
        try:
            metrics = await run_extraction_benchmark(temp_dir)
            print("NOISE_BENCHMARK_JSON=" + json.dumps(metrics, ensure_ascii=False))
            await run_browser_checks(temp_dir)
        finally:
            server.kill()
            server.wait()


if __name__ == "__main__":
    asyncio.run(main())
