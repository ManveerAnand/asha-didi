"""Offline proof: load once, go offline, reload, record a visit, confirm, see it queued, reconnect, see it synced.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/offline_qa.py web/qa/offline`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
from free_port import free_port

PORT = free_port()
BASE = f"http://localhost:{PORT}"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "web" / "qa" / "offline")
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
UTTERANCE = "Lalita, chaar mahine, BP 130/85, iron ki goli di, sir dard nahi hai"
# Stand-in for the phone's recogniser: says each queued phrase, or fails with "network" like Android Chrome offline.
FAKE_RECOGNITION = """
window.__fakeSpeech = [];
window.__browserTtsCalls = 0;
if (window.speechSynthesis) {
  const origSpeak = window.speechSynthesis.speak.bind(window.speechSynthesis);
  window.speechSynthesis.speak = (...args) => { window.__browserTtsCalls += 1; return origSpeak(...args); };
}
class FakeRecognition {
  start() {
    setTimeout(() => {
      this.onstart?.();
      const text = window.__fakeSpeech.shift();
      if (text === undefined) { this.onerror?.({ error: "network" }); this.onend?.(); return; }
      setTimeout(() => {
        this.onspeechstart?.();
        this.onresult?.({ results: [{ 0: { transcript: text }, isFinal: true }] });
        this.onspeechend?.();
      }, 200);
    }, 50);
  }
  stop() { setTimeout(() => this.onend?.(), 20); }
  abort() {}
}
window.SpeechRecognition = window.webkitSpeechRecognition = FakeRecognition;
"""


def start_server(temp):
    env = {**os.environ, "STATIC_DIR": str(ROOT / "web" / "dist"), "DB_DIR": temp,
           "INDICF5_URL": "http://127.0.0.1:9", "SARVAM_API_KEY": "", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": ""}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)],
                              cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            urllib.request.urlopen(f"{BASE}/api/health", timeout=1)
            return server
        except OSError:
            time.sleep(0.5)
    server.kill()
    raise SystemExit("server did not start")


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                                                        "--autoplay-policy=no-user-gesture-required"])
                context = await browser.new_context(**PHONE, permissions=["microphone"])
                await context.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi') } catch {}")
                await context.add_init_script(FAKE_RECOGNITION)
                clips = []
                context.on("request", lambda request: clips.append(request.url) if "/audio/offline/" in request.url else None)
                page = await context.new_page()
                sample_mp3 = next((ROOT / "web" / "public" / "audio" / "offline").glob("*.mp3")).read_bytes()
                await context.route("**/api/tts", lambda route: route.fulfill(status=200, content_type="audio/mpeg", body=sample_mp3))
                await page.goto(f"{BASE}/?demo=offline-qa")
                await page.wait_for_selector(".brand")
                await page.evaluate("navigator.serviceWorker.ready.then(() => true)")
                # Second online load runs through the service worker, so it also caches today/households/rules.
                await page.reload()
                await page.wait_for_selector(".brand")
                await page.wait_for_timeout(1500)
                cached_names = await page.evaluate("""async () => {
                    const cache = await caches.open('asha-names');
                    const keys = (await cache.keys()).map((r) => decodeURIComponent(new URL(r.url).pathname.slice('/name-audio/'.length)));
                    await cache.delete('/name-audio/' + encodeURIComponent('ममता देवी'));
                    return keys;
                }""")
                assert "ललिता देवी" in cached_names, f"household names were not cached: {cached_names}"
                await context.unroute("**/api/tts")
                await shot(page, "1-online")

                await context.set_offline(True)
                await page.reload()
                await page.wait_for_selector(".brand")
                await expect(page.get_by_text("इंटरनेट बंद है")).to_be_visible()
                await expect(page.get_by_text("ललिता देवी").first).to_be_visible()
                await shot(page, "2-offline-reload")
                print("OK app opens offline with cached today list")

                # Speak a visit offline; Didi reads it back, then hears "haan likh do" and queues it.
                await page.evaluate("(texts) => { window.__fakeSpeech.push(...texts) }", [UTTERANCE, "haan likh do"])
                await page.locator(".mic-button").click()
                review = page.locator(".offline-review")
                await expect(review.locator(".reading").filter(has_text="130/85")).to_be_visible()
                await expect(review.get_by_role("heading", name="ललिता देवी")).to_be_visible()
                await shot(page, "3-offline-readback")
                await expect(page.get_by_text("फ़ोन में 1 जाँच। नेट आते ही भेजूँगी")).to_be_visible(timeout=30_000)
                await shot(page, "4-queued-by-voice")
                print("OK offline voice turn: readback, voice confirm, queued")

                # No offline recogniser: the recording is kept and the tap checklist opens.
                await page.locator(".mic-button").click()
                await expect(page.get_by_text("आवाज़ फ़ोन में रख रही हूँ").first).to_be_visible(timeout=10_000)
                await page.wait_for_timeout(2500)
                await page.locator(".stage-orb").click()  # orb mode covers the mic; tapping the orb stops
                await expect(page.get_by_role("button", name="सिर्फ़ घर चुना, बाकी आवाज़ से नेट आने पर")).to_be_visible(timeout=10_000)
                await page.select_option("#household", label="ममता देवी")
                await page.locator(".symptom-pick", has_text="बीपी ज़्यादा").click()
                await shot(page, "5-recorded-checklist")
                await page.get_by_role("button", name="फ़ोन में सुरक्षित करें").click()
                await expect(page.get_by_text("फ़ोन में 2 जाँच। नेट आते ही भेजूँगी")).to_be_visible()
                await expect(page.get_by_role("alert")).to_be_visible()
                await expect(page.get_by_role("alert")).to_contain_text("ममता देवी")
                await shot(page, "6-queued-with-alert")
                print("OK recording fallback: checklist, local danger alert, queued with audio")
                assert any(url.endswith("manifest.json") for url in clips), "offline clips were not requested"
                assert await page.evaluate("window.__browserTtsCalls") == 0, "speechSynthesis was called offline"

                await context.set_offline(False)
                await expect(page.locator(".offline-status", has_text="2 जाँच भेज दी गई।")).to_be_visible(timeout=20_000)
                await shot(page, "7-synced")
                visits = await page.evaluate("""async () => {
                    const headers = {'X-Demo-Workspace': 'offline-qa'};
                    const all = await (await fetch('/api/households', {headers})).json();
                    const get = async (name) => (await (await fetch('/api/households/' + all.find((h) => h.name === name).id, {headers})).json()).recent_visits[0];
                    return [await get('Lalita Devi'), await get('Mamta Devi')];
                }""")
                lalita, mamta = visits
                assert lalita["transcript"] == UTTERANCE and lalita["readings"] == {"bp_sys": 130, "bp_dia": 85}, lalita
                assert lalita["services_given"] == ["ifa_tablets"] and lalita["pregnancy_month"] == 4, lalita
                assert "high_bp" in mamta["symptoms"], mamta
                print("OK reconnect synced both visits:", lalita["visit_date"], len(clips), "offline clip requests")
                await browser.close()
        finally:
            server.kill()


asyncio.run(main())
