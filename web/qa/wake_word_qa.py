"""Wake word: on the sleeping pre-sign-in screen she wakes when she hears her name, with a stubbed Web Speech recogniser.
The hint always reads the same (tap the orb, or say her name); its mic icon pulses only while she is really listening.

Covers: the name wakes her; other talk does not; it restarts after silence and after "no-speech"; the recogniser is
let go when the app is hidden and again before the intro's first clip plays; a refused mic stays tap-only; a tap still
works; and no /api/stt, /api/tts or WebSocket request is ever made.

Run from the repo root: `qa/.venv/Scripts/python.exe asha-didi/web/qa/wake_word_qa.py asha-didi/web/qa/wake` (after `npm run build` in web/).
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

from free_port import free_port

ROOT = Path(__file__).resolve().parents[2]
PORT = free_port()
BASE = f"http://localhost:{PORT}"
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "web" / "qa" / "wake")


def start_server(temp):
    """Its own uvicorn (all keys unset, throwaway DB) serving web/dist."""
    env = {**os.environ, "STATIC_DIR": str(ROOT / "web" / "dist"), "DB_DIR": temp, "ANM_PIN": "",
           "SARVAM_API_KEY": "", "SARVAM_API_KEY_2": "", "SARVAM_API_KEY_3": "", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": ""}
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


async def new_page(browser, errors, *scripts):
    context = await browser.new_context(**PHONE)
    for script in scripts:
        await context.add_init_script(script)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    return page


FAKE = ["--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"]
# A Web Speech recogniser the test drives by hand. `live` = started and not yet aborted or ended.
STUB = """
window.__rec = []; window.__starts = 0;
class Stub {
  constructor() { this.live = false; window.__rec.push(this); }
  start() { window.__starts++; this.live = true; setTimeout(() => this.live && this.onstart && this.onstart(), 10); }
  abort() { this.live = false; }
}
window.webkitSpeechRecognition = window.SpeechRecognition = Stub;
window.__live = () => window.__rec.filter((r) => r.live);
window.__say = (text) => { const r = window.__live()[0]; r.onresult({ results: [[{ transcript: text }]] }); };
window.__end = (error) => { const r = window.__live()[0]; r.live = false; if (error) r.onerror({ error }); r.onend(); };
window.__liveAtPlay = [];
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function () { window.__liveAtPlay.push(window.__live().length); return play.call(this); };
"""
HIDDEN = "Object.defineProperty(document, 'hidden', { configurable: true, get: () => %s }); document.dispatchEvent(new Event('visibilitychange'));"
HINT = "Orb ko chhuiye, ya boliye “Namaste Didi”"


def listening_hint(page):
    return page.locator(".intro-hint--listening")


# The browser's mic prompt, answered: counts the asks; "allow" hands back a silent stream, otherwise it is refused.
ASK = """
window.__asked = 0;
navigator.mediaDevices.getUserMedia = async () => {
  window.__asked++;
  if ('%s' !== 'allow') throw new DOMException('denied', 'NotAllowedError');
  return new MediaStream();
};
"""


async def idle_page(browser, errors, requests, grant=True, answer=None):
    page = await new_page(browser, errors, STUB)
    if answer:
        await page.add_init_script(ASK % answer)
    page.on("request", lambda req: requests.append(req.url) if "/api/stt" in req.url or "/api/tts" in req.url else None)
    page.on("websocket", lambda ws: requests.append(ws.url))
    if grant:
        await page.context.grant_permissions(["microphone"])
    await page.goto(f"{BASE}/?demo=first-run-asha")
    return page


async def starts(page):
    return await page.evaluate("window.__starts")


async def live(page):
    return await page.evaluate("window.__live().length")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors, requests = [], []
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(args=[*FAKE, "--use-fake-ui-for-media-stream"])

                # The name wakes her; other talk does not; silence and no-speech restart quietly.
                page = await idle_page(browser, errors, requests)
                await expect(listening_hint(page)).to_have_text(HINT, timeout=5_000)
                await expect(page.locator(".intro-hint--listening .intro-mic")).to_have_css("animation-name", "mic-pulse")
                await page.emulate_media(reduced_motion="reduce")
                await expect(page.locator(".intro-hint--listening .intro-mic")).to_have_css("animation-name", "none")
                await page.emulate_media(reduced_motion="no-preference")
                await page.screenshot(path=str(OUT / "idle-listening-390.png"))
                await page.evaluate("window.__say('hello, kya haal hai')")
                await page.evaluate("window.__say('आशा ने दवा दी')")
                await page.wait_for_timeout(300)
                assert await page.locator(".intro-line").count() == 0, "ordinary talk woke her"
                assert await live(page) == 1, "stopped listening on ordinary talk"
                await page.evaluate("window.__end()")  # silence ends the session
                await page.wait_for_function("() => window.__starts === 2", timeout=3_000)
                await page.evaluate("window.__end('no-speech')")
                await page.wait_for_function("() => window.__starts === 3", timeout=4_000)
                assert await live(page) == 1

                # Away: the mic is let go; back: she listens again.
                await page.evaluate(HIDDEN % "true")
                assert await live(page) == 0, "still listening while the app is hidden"
                await page.evaluate(HIDDEN % "false")
                await page.wait_for_function("() => window.__live().length === 1", timeout=3_000)

                # Her name wakes her, and the mic is free before the first clip plays.
                before = await starts(page)
                await page.evaluate("window.__say('namaste didi')")
                await expect(page.locator(".intro-line")).to_be_visible(timeout=3_000)
                assert await live(page) == 0, "still listening after the wake"
                await page.wait_for_function("() => window.__liveAtPlay.length > 0", timeout=5_000)
                assert set(await page.evaluate("window.__liveAtPlay")) == {0}, "the recogniser was live while a clip played"
                await page.wait_for_timeout(1_500)
                assert await starts(page) == before and await live(page) == 0, "listened again after the wake"
                await page.screenshot(path=str(OUT / "woken-390.png"))
                await page.context.close()

                # A mishearing of the name is enough, also from a partial that carries other words.
                page = await idle_page(browser, errors, requests)
                await page.wait_for_function("() => window.__live().length === 1")
                await page.evaluate("window.__say('अरे डीडी उठिए')")
                await expect(page.locator(".intro-line")).to_be_visible(timeout=3_000)
                await page.context.close()

                # A tap still wakes her, and stops the listening.
                page = await idle_page(browser, errors, requests)
                await expect(listening_hint(page)).to_be_visible(timeout=5_000)
                await page.locator(".intro-hint").click()
                await expect(page.locator(".intro-line")).to_be_visible(timeout=3_000)
                assert await live(page) == 0, "still listening after a tap"
                await page.context.close()

                # A recogniser that refuses (service-not-allowed) is dropped for good: the tap hint, no listening, no error text.
                page = await idle_page(browser, errors, requests)
                await expect(listening_hint(page)).to_be_visible(timeout=5_000)
                await page.evaluate("window.__end('not-allowed')")
                await expect(page.locator(".intro-hint")).to_have_text(HINT, timeout=4_000)
                await page.wait_for_timeout(1_200)
                assert await starts(page) == 1, "retried after a refusal"
                await page.locator(".intro-hint").click()
                await expect(page.locator(".intro-line")).to_be_visible(timeout=3_000)
                await page.context.close()

                # The mic not allowed yet: the idle screen asks once. Allowed: she listens.
                page = await idle_page(browser, errors, requests, grant=False, answer="allow")
                await expect(listening_hint(page)).to_be_visible(timeout=3_000)
                assert await page.evaluate("window.__asked") == 1, "did not ask for the mic"
                await page.context.close()

                # Asked and refused: no listening, the tap only.
                page = await idle_page(browser, errors, requests, grant=False, answer="refuse")
                await expect(page.locator(".intro-hint")).to_have_text(HINT)
                await page.wait_for_timeout(1_500)
                assert await page.evaluate("window.__asked") == 1, "did not ask for the mic"
                assert await starts(page) == 0 and await page.locator(".intro-hint--listening").count() == 0, "listened without the mic allowed"
                await page.screenshot(path=str(OUT / "idle-tap-390.png"))
                await page.locator(".intro-hint").click()
                await expect(page.locator(".intro-line")).to_be_visible(timeout=3_000)
                await page.context.close()

                # No recogniser at all (and no stub): the tap only, as today.
                context = await browser.new_context(**PHONE)
                await context.grant_permissions(["microphone"])
                bare = await context.new_page()
                await bare.add_init_script("delete window.webkitSpeechRecognition; delete window.SpeechRecognition;")
                await bare.goto(f"{BASE}/?demo=first-run-asha")
                await expect(bare.locator(".intro-hint")).to_have_text(HINT)
                await bare.wait_for_timeout(800)
                assert await bare.locator(".intro-hint--listening").count() == 0
                await context.close()
                await browser.close()
        finally:
            server.kill()
    assert not requests, f"a paid or server speech request was made: {requests}"
    assert not errors, f"page errors: {errors}"
    print("OK wake word")


asyncio.run(main())
