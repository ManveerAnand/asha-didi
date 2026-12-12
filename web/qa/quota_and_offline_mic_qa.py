"""Playwright E2E proof for URGENT #1 (Sarvam out-of-credits / 502 TTS fallback) and
URGENT #2 (Android offline Chrome `no-speech` mic fallback + MediaRecorder + audio sync + ?debug=1).

Run:
    uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/quota_and_offline_mic_qa.py
"""
import asyncio
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
from free_port import free_port

PORT = free_port()
BASE = f"http://localhost:{PORT}"
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}

SPY_SCRIPT = """
window.__browserTtsCalls = 0;
window.__audioSourceStarts = 0;
if (window.speechSynthesis) {
  const origSpeak = window.speechSynthesis.speak.bind(window.speechSynthesis);
  window.speechSynthesis.speak = (...args) => { window.__browserTtsCalls += 1; return origSpeak(...args); };
}
if (window.AudioContext) {
  const origCreate = AudioContext.prototype.createBufferSource;
  AudioContext.prototype.createBufferSource = function(...args) {
    const node = origCreate.apply(this, args);
    const origStart = node.start.bind(node);
    node.start = (...sArgs) => { window.__audioSourceStarts += 1; return origStart(...sArgs); };
    return node;
  };
}
"""

ANDROID_NOSPEECH_RECOGNITION = """
class AndroidOfflineNoSpeechRecognition {
  start() {
    setTimeout(() => {
      this.onstart?.();
      setTimeout(() => {
        this.onerror?.({ error: "no-speech" });
        this.onend?.();
      }, 120);
    }, 30);
  }
  stop() { setTimeout(() => this.onend?.(), 20); }
  abort() {}
}
window.SpeechRecognition = window.webkitSpeechRecognition = AndroidOfflineNoSpeechRecognition;
"""


def make_hindi_wav(dest: Path) -> Path:
    """Convert a baked Bulbul Hindi MP3 to 16 kHz mono WAV for Chrome's fake mic; fallback to speech-band WAV."""
    mp3s = sorted((ROOT / "backend" / "app" / "data" / "speech").glob("*.mp3"))
    ffmpeg = shutil.which("ffmpeg")
    if mp3s and ffmpeg:
        longest = max(mp3s, key=lambda p: p.stat().st_size)
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(longest), "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", str(dest)],
            check=True, timeout=20,
        )
        return dest
    # Pure-Python fallback: 3 s of modulated voice-band energy so VAD & MediaRecorder capture real signal.
    rate = 16000
    n = rate * 3
    samples = [
        int(9000 * math.sin(2 * math.pi * (240 + 60 * math.sin(i / 800)) * i / rate) * (0.4 + 0.6 * abs(math.sin(i / 2200))))
        for i in range(n)
    ]
    with wave.open(str(dest), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(struct.pack(f"<{n}h", *samples))
    return dest


def start_server(temp):
    env = {**os.environ, "STATIC_DIR": str(ROOT / "web" / "dist"), "DB_DIR": temp,
           "SARVAM_API_KEY": "", "SARVAM_API_KEY_2": "", "SARVAM_API_KEY_3": "", "SARVAM_API_KEY_4": "", "SARVAM_API_KEY_5": "",
           "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": "", "GEMINI_API_KEY_3": "", "GEMINI_API_KEY_4": "", "GEMINI_API_KEY_5": ""}
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)],
        cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(60):
        try:
            urllib.request.urlopen(f"{BASE}/api/health", timeout=1)
            return server
        except OSError:
            time.sleep(0.25)
    server.kill()
    raise SystemExit("server did not start")


async def run_checks():
    with tempfile.TemporaryDirectory() as temp:
        hindi_wav = make_hindi_wav(Path(temp) / "hindi_voice.wav")
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(args=[
                    "--use-fake-device-for-media-stream",
                    "--use-fake-ui-for-media-stream",
                    f"--use-file-for-fake-audio-capture={hindi_wav}",
                    "--autoplay-policy=no-user-gesture-required",
                ])

                # --- TEST 1: /api/tts returns 502 -> stitched Bulbul clips play via AudioContext, 0 speechSynthesis ---
                ctx1 = await browser.new_context(**PHONE, permissions=["microphone"])
                await ctx1.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hinglish'); } catch {}")
                await ctx1.add_init_script(SPY_SCRIPT)
                clip_fetches = []
                tts_calls = 0

                async def fail_tts(route):
                    nonlocal tts_calls
                    tts_calls += 1
                    await route.fulfill(status=502, content_type="application/json", body='{"error":"speech synthesis unavailable"}')

                async def fake_ok_health(route):
                    await route.fulfill(status=200, content_type="application/json",
                                        body='{"ok":true,"sarvam":"ok","keys":{"sarvam":true,"gemini":false},"version":"0.1"}')

                ctx1.on("request", lambda req: clip_fetches.append(req.url) if "/audio/offline/" in req.url else None)
                await ctx1.route("**/api/health", fake_ok_health)
                await ctx1.route("**/api/tts", fail_tts)

                page1 = await ctx1.new_page()
                await page1.goto(f"{BASE}/?demo=quota-qa")
                await page1.wait_for_selector(".brand")
                # Open typing sheet and send a visit that triggers an unbaked readback.
                type_btn = page1.locator("button", has_text="Likhein").or_(page1.locator("button", has_text="लिखिए")).first
                await type_btn.click()
                textarea = page1.locator("#visit-text")
                await textarea.fill("Lalita, chaar mahine, BP 130/85, iron ki goli di")
                await page1.locator(".transcript-form button[type='submit']").click()
                # Wait for readback card + clip playback.
                await page1.wait_for_timeout(3000)
                stats = await page1.evaluate("() => ({ tts: window.__browserTtsCalls, sources: window.__audioSourceStarts, clips: window.__ashaClipPlays || 0 })")
                assert tts_calls >= 1, "expected /api/tts to be attempted when health=ok"
                assert stats["tts"] == 0, f"browser speechSynthesis must NEVER be called: {stats}"
                assert stats["sources"] > 0 and stats["clips"] > 0, f"expected Bulbul offline clips to play via AudioContext: {stats}"
                assert any(u.endswith(".mp3") for u in clip_fetches), f"expected /audio/offline/*.mp3 fetches: {clip_fetches}"
                print(f"OK TEST 1 (502 TTS fallback): tts_502={tts_calls}, clip_sources={stats['sources']}, speechSynthesis=0")
                await ctx1.close()

                # --- TEST 2: Offline Android Chrome `no-speech` -> MediaRecorder captures real Hindi WAV -> sync posts audio ---
                ctx2 = await browser.new_context(**PHONE, permissions=["microphone"])
                await ctx2.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hinglish'); } catch {}")
                await ctx2.add_init_script(SPY_SCRIPT)
                await ctx2.add_init_script(ANDROID_NOSPEECH_RECOGNITION)

                synced_payloads = []
                async def capture_sync(route):
                    body = route.request.post_data_json
                    synced_payloads.append(body)
                    await route.continue_()

                await ctx2.route("**/api/visits/offline", capture_sync)
                page2 = await ctx2.new_page()
                await page2.goto(f"{BASE}/?demo=android-mic-qa&debug=1")
                await page2.wait_for_selector(".brand")
                await page2.wait_for_selector("#asha-voice-debug")
                await expect(page2.locator("#asha-voice-debug button", has_text="Copy log")).to_be_visible()
                await page2.evaluate("navigator.serviceWorker.ready.then(() => true)")
                await page2.reload()
                await page2.wait_for_selector(".brand")
                await page2.wait_for_timeout(1200)

                await ctx2.set_offline(True)
                await page2.reload()
                await page2.wait_for_selector(".brand")
                await page2.wait_for_selector("#asha-voice-debug")

                # Tap mic: AndroidOfflineNoSpeechRecognition fires `no-speech` + empty `onend`.
                # MediaRecorder must take over immediately without showing "Theek se sunai nahi diya".
                await page2.locator(".mic-button").click()
                # A tap opens orb mode: it shows the notice, and a tap on the orb stops the recording.
                await expect(page2.get_by_text("awaaz phone mein rakh rahi hoon").first).to_be_visible(timeout=10_000)
                await page2.wait_for_timeout(2000)
                await page2.locator(".mic-button").dispatch_event("click")  # a tap is plain listening; a second tap stops (the debug panel may cover it)

                # Checklist must open with the audio recording attached.
                await expect(page2.get_by_role("button", name="Sirf ghar chuna, baaki awaaz se net aane par")).to_be_visible(timeout=10_000)
                await page2.select_option("#household", label="Mamta Devi")
                await page2.locator(".symptom-pick", has_text="BP zyada").click()
                await page2.get_by_role("button", name="Phone mein save karein").click()
                await expect(page2.get_by_role("alert")).to_contain_text("Mamta Devi")

                debug_log = await page2.evaluate("() => window.__ashaDebugLog || []")
                assert any(e["event"] == "recog:disabled" for e in debug_log), f"missing recog:disabled in debug log: {debug_log}"
                rec_stops = [e for e in debug_log if e["event"] == "rec:stop"]
                assert rec_stops and rec_stops[-1]["data"]["bytes"] > 0 and rec_stops[-1]["data"]["kept"] is True, rec_stops
                assert "Mamta" not in str(debug_log), "PHI leaked into debug log!"

                # Go back online: verify sync posts the recorded audio to /api/visits/offline!
                await ctx2.set_offline(False)
                await page2.wait_for_timeout(4000)
                assert synced_payloads, "expected POST /api/visits/offline after reconnect"
                assert synced_payloads[0].get("audio") and len(synced_payloads[0]["audio"]) > 100, "synced visit missing base64 audio"
                assert await page2.evaluate("() => window.__browserTtsCalls") == 0, "speechSynthesis called offline"
                print(
                    f"OK TEST 2 (Android offline no-speech mic): bytes={rec_stops[-1]['data']['bytes']}, "
                    f"peakRms={rec_stops[-1]['data']['peakRms']}, synced_audio_b64_len={len(synced_payloads[0]['audio'])}"
                )
                await ctx2.close()
                await browser.close()
        finally:
            server.kill()


if __name__ == "__main__":
    asyncio.run(run_checks())
