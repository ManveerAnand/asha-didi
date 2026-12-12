"""Playwright E2E proof for Engine Mode toggle (auto / online / local) & silent 429 degradation:
1. Local-only mode (?engine=local and Settings toggle) with network UP makes ZERO /api/stt, /api/tts, /api/converse calls
   during voice visit, typed visit, and readback, while playing stitched Bulbul clips (0 speechSynthesis).
2. Debug view shows the active engine mode label (?debug=1).
3. Online mode (?engine=online) sends engine_mode="online" on /api/converse.
4. In auto mode, a 429 from /api/converse or /api/tts degrades silently to local rules + stitched clips (zero 429 UI error).
5. Gemini mode (?engine=gemini, even with ?duplex=1) never asks for Sarvam: every voice request is tagged for
   Gemini, the duplex socket stays closed, and a failed Gemini voice falls back to the baked clips.
6. Local-only mode speaks through the IndicF5 sidecar, before stitched clips, when /api/health says it is up.

Run:
    uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/engine_mode_qa.py
"""
import asyncio
import json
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
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}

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
      if (text === undefined) { this.onerror?.({ error: "no-speech" }); this.onend?.(); return; }
      setTimeout(() => {
        this.onspeechstart?.();
        this.onresult?.({ results: [{ 0: { transcript: text }, isFinal: true }] });
        this.onspeechend?.();
      }, 150);
    }, 40);
  }
  stop() { setTimeout(() => this.onend?.(), 20); }
  abort() {}
}
window.SpeechRecognition = window.webkitSpeechRecognition = FakeRecognition;
"""


def start_server(temp: str):
    env = {
        **os.environ,
        "STATIC_DIR": str(ROOT / "web" / "dist"),
        "DB_DIR": temp,
        "INDICF5_URL": "http://127.0.0.1:9",  # a sidecar running on this laptop must not answer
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
    raise SystemExit("server did not start")


async def run_checks():
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(args=[
                    "--use-fake-device-for-media-stream",
                    "--use-fake-ui-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required",
                ])

                # --- TEST 1: Local-only mode with network UP makes ZERO /api/stt, /api/tts, /api/converse calls ---
                ctx = await browser.new_context(**PHONE, permissions=["microphone"])
                await ctx.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}")
                await ctx.add_init_script(FAKE_RECOGNITION)
                page = await ctx.new_page()

                # Prime village cache once online (normal startup), then switch to Local only via Settings AND test ?engine=local.
                await page.goto(f"{BASE}/?demo=engine-qa&debug=1")
                await page.wait_for_selector(".brand")
                await page.wait_for_timeout(1200)
                await expect(page.locator("#asha-voice-debug")).to_contain_text("engine=auto")

                # Switch to Local only in Settings UI.
                await page.locator("button[aria-label*='सेटिंग्स'], button[aria-label*='Settings']").first.click()
                await page.locator("button[data-engine-mode='local']").click()
                await page.locator(".sheet-close, button[aria-label='बंद करें'], button[aria-label='Close']").first.click()
                await expect(page.locator("#asha-voice-debug")).to_contain_text("engine=local")

                # Now attach request spy and reload with ?engine=local&debug=1 (network stays UP!).
                forbidden_calls = []
                def spy(req):
                    if any(ep in req.url for ep in ("/api/stt", "/api/tts", "/api/converse")):
                        forbidden_calls.append(f"{req.method} {req.url}")

                ctx.on("request", spy)

                await page.goto(f"{BASE}/?demo=engine-qa&engine=local&debug=1")
                await page.wait_for_selector(".brand")
                await expect(page.locator("#asha-voice-debug")).to_contain_text("engine=local")
                await expect(page.get_by_text("सिर्फ़ फ़ोन मोड। कोई ऑनलाइन कॉल नहीं")).to_be_visible()

                # Local mode talks to free register endpoints (Today, Hisaab, Household, Supervisor) with 0 AI/voice calls.
                await expect(page.get_by_text("सुनीता देवी").first).to_be_visible(timeout=10_000)
                await expect(page.locator('[data-tour="earnings"]')).to_contain_text("₹", timeout=10_000)
                await page.locator('a[href="#/ghar/1"]').first.click()
                await expect(page.get_by_role("heading", name="सुनीता देवी", level=1)).to_be_visible(timeout=10_000)
                await expect(page.get_by_text("अगली जाँच")).to_be_visible(timeout=10_000)
                # The claims link needs a supervisor: sign in as one (already scanned this session), then back to the ASHA app.
                await page.evaluate("localStorage.setItem('asha-didi:role', 'supervisor'); sessionStorage.setItem('asha-didi:greeted', '1'); history.replaceState(null, '', location.pathname + location.search + '#/anm')")
                await page.reload()
                await expect(page.get_by_role("heading", name="महीने के दावे")).to_be_visible(timeout=10_000)
                await expect(page.locator(".anm-card").first).to_be_visible(timeout=10_000)
                await page.evaluate("localStorage.setItem('asha-didi:role', 'asha'); history.replaceState(null, '', location.pathname + location.search + '#/')")
                await page.reload()
                await expect(page.locator(".brand")).to_be_visible(timeout=10_000)

                # Check debug summary inside Examples sheet also shows the mode.
                await page.get_by_role("button", name="उदाहरण").click()
                await page.locator(".samples-providers summary").click()
                await expect(page.locator(".samples-providers")).to_contain_text("सिर्फ़ फ़ोन")
                await page.locator("button[aria-label='बंद करें']").click()

                # Voice visit in local-only mode with network UP.
                await page.evaluate(
                    "(texts) => { window.__fakeSpeech.push(...texts) }",
                    ["Lalita, chaar mahine, BP 130/85, iron ki goli di", "haan likh do"],
                )
                await page.locator(".mic-button").click()
                review = page.locator(".offline-review")
                await expect(review.get_by_role("heading", name="ललिता देवी")).to_be_visible(timeout=10_000)
                await expect(page.get_by_text("1 जाँच भेज दी गई।")).to_be_visible(timeout=20_000)

                # Typed visit in local-only mode with network UP.
                await page.get_by_role("button", name="लिखिए").click()
                await page.locator("#visit-text").fill("Mamta Devi, teen mahine, BP 150/95")
                await page.locator(".transcript-form button[type='submit']").click()
                await expect(page.locator(".offline-review").get_by_role("heading", name="ममता देवी")).to_be_visible(timeout=10_000)
                await page.locator(".offline-review").get_by_role("button", name="हाँ, लिख दीजिए", exact=True).click()
                await expect(page.get_by_role("alert")).to_contain_text("ममता देवी")

                assert forbidden_calls == [], f"Local-only mode made forbidden API calls: {forbidden_calls}"
                assert await page.evaluate("window.__browserTtsCalls") == 0, "speechSynthesis was called in local mode"
                print("OK TEST 1 (local-only request spy): 0 /api/stt, 0 /api/tts, 0 /api/converse calls with network UP!")
                await ctx.close()

                # --- TEST 2: Online mode (?engine=online) sends engine_mode="online" on /api/converse ---
                ctx2 = await browser.new_context(**PHONE)
                await ctx2.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'en'); } catch {}")
                converse_bodies = []

                async def capture_converse(route):
                    converse_bodies.append(route.request.post_data_json)
                    await route.continue_()

                await ctx2.route("**/api/converse", capture_converse)
                page2 = await ctx2.new_page()
                await page2.goto(f"{BASE}/?demo=engine-online-qa&engine=online&debug=1")
                await page2.wait_for_selector(".brand")
                await expect(page2.locator("#asha-voice-debug")).to_contain_text("engine=online")
                await page2.get_by_role("button", name="Type").click()
                await page2.locator("#visit-text").fill("Lalita, chaar mahine, BP check kiya")
                await page2.locator(".transcript-form button[type='submit']").click()
                await page2.wait_for_timeout(1500)
                assert converse_bodies and converse_bodies[0].get("engine_mode") == "online", converse_bodies
                print("OK TEST 2 (?engine=online): debug label + engine_mode='online' sent on /api/converse")
                await ctx2.close()

                # --- TEST 3: Silent 429 degradation in auto mode (never shows 429 or try-later error) ---
                ctx3 = await browser.new_context(**PHONE)
                await ctx3.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}")
                await ctx3.add_init_script(FAKE_RECOGNITION)
                page3 = await ctx3.new_page()
                await page3.goto(f"{BASE}/?demo=engine-429-qa")
                await page3.wait_for_selector(".brand")
                await page3.wait_for_timeout(1000)

                await ctx3.route("**/api/converse", lambda route: route.fulfill(
                    status=429, content_type="application/json",
                    body=json.dumps({"error": "rate_limited", "text": "Try later", "speech": "बाद में"}),
                ))
                await ctx3.route("**/api/tts", lambda route: route.fulfill(
                    status=429, content_type="application/json",
                    body=json.dumps({"error": "rate_limited"}),
                ))

                await page3.get_by_role("button", name="लिखिए").click()
                await page3.locator("#visit-text").fill("Lalita, chaar mahine, BP 130/85, iron ki goli di")
                await page3.locator(".transcript-form button[type='submit']").click()
                await expect(page3.locator(".offline-review").get_by_role("heading", name="ललिता देवी")).to_be_visible(timeout=10_000)
                body_text = await page3.locator("body").inner_text()
                assert "429" not in body_text and "Try later" not in body_text, "429 surfaced to user!"
                assert await page3.evaluate("window.__browserTtsCalls") == 0
                print("OK TEST 3 (silent 429 degradation): degraded to local rules + stitched clips with 0 error UI!")
                await ctx3.close()

                # --- TEST 4: Online + auto stitching spy (novel readback -> 1 whole-reply /api/tts, 0 /audio/offline/*) ---
                # Block SW background precaching so the spy catches ONLY page-initiated /audio/offline/* fetches.
                ctx4 = await browser.new_context(**PHONE, service_workers="block")
                await ctx4.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}")
                await ctx4.add_init_script(FAKE_RECOGNITION)
                sample_mp3 = next((ROOT / "web" / "public" / "audio" / "offline").glob("*.mp3")).read_bytes()
                offline_fetches = []
                tts_texts = []
                recording_tts = False

                def spy_offline(req):
                    if "/audio/offline/" in req.url:
                        offline_fetches.append(req.url)

                async def mock_ok_health(route):
                    await route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps({
                            "ok": True,
                            "sarvam": "ok",
                            "providers": {"sarvam": "ok", "sarvam_backup": True, "gemini": False, "gemini_backup": False, "rules": True},
                            "keys": {"sarvam": True, "gemini": False},
                            "version": "0.2.0",
                        }),
                    )

                async def spy_tts(route):
                    payload = route.request.post_data_json or {}
                    if recording_tts:
                        tts_texts.append(payload.get("text", ""))
                    await route.fulfill(status=200, content_type="audio/mpeg", body=sample_mp3)

                ctx4.on("request", spy_offline)
                await ctx4.route("**/api/health", mock_ok_health)
                await ctx4.route("**/api/tts", spy_tts)

                page4 = await ctx4.new_page()
                await page4.goto(f"{BASE}/?demo=engine-whole-tts-qa&debug=1")
                await page4.wait_for_selector(".brand")
                await expect(page4.locator("#asha-voice-debug")).to_contain_text("engine=auto")
                await page4.wait_for_timeout(1200)

                # Clear any startup fetches, then submit a novel multi-sentence visit readback.
                offline_fetches.clear()
                tts_texts.clear()
                recording_tts = True
                await page4.get_by_role("button", name="लिखिए").click()
                await page4.locator("#visit-text").fill("Lalita, chaar mahine, BP 138/88, vajan 54 kilo, iron ki goli di")
                await page4.locator(".transcript-form button[type='submit']").click()
                await expect(page4.get_by_role("heading", name="ललिता देवी")).to_be_visible(timeout=10_000)
                await page4.wait_for_timeout(1500)

                # Filter out any background household-name cache calls (short <= 2 words) just in case.
                reply_tts = [t for t in tts_texts if len(t.split()) >= 4]
                assert offline_fetches == [], f"Online auto mode fetched /audio/offline/*: {offline_fetches}"
                assert len(reply_tts) == 1, f"Expected 1 whole-reply /api/tts call, got {len(reply_tts)}: {reply_tts}"
                assert "ललिता" in reply_tts[0] and ("।" in reply_tts[0] or "?" in reply_tts[0]), f"Expected whole multi-sentence reply: {reply_tts}"
                assert await page4.evaluate("() => (window.__ashaClipPlays || 0)") == 0, "Offline clip player ran online!"
                assert await page4.evaluate("() => window.__browserTtsCalls") == 0, "speechSynthesis ran online!"
                print(f"OK TEST 4 (online auto stitching spy): 1 whole-reply /api/tts ({len(reply_tts[0])} chars), 0 /audio/offline/* fetches!")
                await ctx4.close()

                # --- TEST 5: Gemini mode makes zero Sarvam calls (duplex flag included) ---
                # The default fake mic only beeps (ignored as noise), so feed it a Hindi clip followed by silence.
                speech = Path(temp) / "speech.wav"
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(next((ROOT / "backend" / "app" / "data" / "speech").glob("*.mp3"))),
                                "-af", "apad=pad_dur=4", "-ac", "1", "-ar", "16000", str(speech)], check=True)
                talker = await p.chromium.launch(args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                    f"--use-file-for-fake-audio-capture={speech}", "--autoplay-policy=no-user-gesture-required",
                ])
                ctx5 = await talker.new_context(**PHONE, permissions=["microphone"], service_workers="block")
                await ctx5.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}")
                stt_bodies, tts_bodies, engines, sockets = [], [], [], []

                async def gemini_stt(route):
                    stt_bodies.append(route.request.post_data_buffer or b"")
                    await route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps({"transcript": "Lalita, chaar mahine, BP 130/85, iron ki goli di"}))

                async def gemini_tts_down(route):
                    tts_bodies.append(route.request.post_data_json)
                    await route.fulfill(status=502, content_type="application/json",
                                        body=json.dumps({"error": "speech synthesis unavailable"}))

                async def record_engine(route):
                    engines.append(route.request.post_data_json.get("engine_mode"))
                    await route.continue_()

                await ctx5.route("**/api/stt", gemini_stt)
                await ctx5.route("**/api/tts", gemini_tts_down)
                await ctx5.route("**/api/converse", record_engine)
                page5 = await ctx5.new_page()
                page5.on("websocket", lambda ws: sockets.append(ws.url))
                await page5.goto(f"{BASE}/?demo=engine-gemini-qa&engine=gemini&duplex=1&debug=1")
                await page5.wait_for_selector(".brand")
                await expect(page5.locator("#asha-voice-debug")).to_contain_text("engine=gemini")
                await page5.wait_for_timeout(1500)
                await page5.locator(".mic-button").click()
                await page5.wait_for_function("() => (window.__ashaClipPlays || 0) > 0", timeout=30_000)

                assert stt_bodies and all(b'name="engine"\r\n\r\ngemini' in body for body in stt_bodies), "STT not tagged gemini"
                assert tts_bodies and all(body.get("engine") == "gemini" for body in tts_bodies), tts_bodies
                assert engines and set(engines) == {"gemini"}, engines
                assert not [url for url in sockets if "/api/voice/stream" in url], f"duplex (Sarvam) socket opened: {sockets}"
                assert await page5.evaluate("() => window.__browserTtsCalls || 0") == 0
                usage = json.load(urllib.request.urlopen(f"{BASE}/api/health"))["usage"]["totals"]
                assert usage["stt_calls"] == 0 and usage["tts_calls"] == 0, usage
                print(f"OK TEST 5 (gemini mode): {len(stt_bodies)} STT + {len(tts_bodies)} TTS tagged gemini, 0 Sarvam calls, clips played")
                await talker.close()

                # --- TEST 6: local-only mode uses the IndicF5 voice, before stitched clips, when it is up ---
                ctx6 = await browser.new_context(**PHONE, permissions=["microphone"], service_workers="block")
                await ctx6.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}")
                await ctx6.add_init_script(FAKE_RECOGNITION)
                f5_bodies = []

                async def f5_health(route):
                    await route.fulfill(status=200, content_type="application/json", body=json.dumps(
                        {"ok": True, "sarvam": "missing", "providers": {"indicf5": True}, "tts_providers": ["cache", "indicf5", "clips"]}))

                async def f5_tts(route):
                    f5_bodies.append(route.request.post_data_json)
                    await route.fulfill(status=200, content_type="audio/mpeg", body=sample_mp3)

                await ctx6.route("**/api/health", f5_health)
                await ctx6.route("**/api/tts", f5_tts)
                page6 = await ctx6.new_page()
                await page6.goto(f"{BASE}/?demo=engine-f5-qa&engine=local")
                await page6.wait_for_selector(".brand")
                await page6.wait_for_timeout(1200)
                await page6.evaluate("(texts) => { window.__fakeSpeech.push(...texts) }", ["Lalita, chaar mahine, BP 130/85, iron ki goli di"])
                await page6.locator(".mic-button").click()
                await expect(page6.locator(".offline-review").get_by_role("heading", name="ललिता देवी")).to_be_visible(timeout=10_000)
                await page6.wait_for_timeout(2000)
                assert f5_bodies and all(body.get("engine") == "local" for body in f5_bodies), f5_bodies
                assert await page6.evaluate("() => window.__ashaClipPlays || 0") == 0, "stitched clips played although IndicF5 was up"
                print(f"OK TEST 6 (local-only + IndicF5): {len(f5_bodies)} sidecar readback(s), 0 stitched clips")
                await ctx6.close()

                await browser.close()
        finally:
            server.kill()
            server.wait()


if __name__ == "__main__":
    asyncio.run(run_checks())
