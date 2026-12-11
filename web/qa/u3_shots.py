"""Owner-review screenshots and videos in headed Chrome (GPU on).

Also asserts the two modes (no orb on normal screens, hold opens orb mode) and that the orb canvas is transparent.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with pillow --with-requirements backend/requirements.txt python web/qa/u3_shots.py ../research/design/u4`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port. The camera is stubbed as blocked and
the speech recogniser as one that "hears" window.__utter word by word; everything else is the real app.
"""
import asyncio
import base64
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[2]
from free_port import free_port

PORT = free_port()
BASE = f"http://localhost:{PORT}"
OUT = Path(sys.argv[1]).resolve()
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
DESK = {"viewport": {"width": 1440, "height": 900}}
UTTERANCE = "Lalita, chaar mahine, BP 130 by 85, iron ki goli di, pairon mein sujan"
STUBS = """
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = (c) => c.video ? Promise.reject(new DOMException('blocked', 'NotAllowedError')) : real(c);
class Heard {
  start() {
    const words = (window.__utter || '').split(' ').filter(Boolean);
    window.__utter = '';
    this.timers = [setTimeout(() => {
      this.onstart?.();
      if (words.length) this.onspeechstart?.();
      words.forEach((_, i) => this.timers.push(setTimeout(() => {
        const result = [{ transcript: words.slice(0, i + 1).join(' ') }];
        result.isFinal = i === words.length - 1;
        this.onresult?.({ results: [result] });
        if (result.isFinal) this.onspeechend?.();
      }, 1700 + i * 450)));
    }, 50)];
  }
  stop() { this.timers?.forEach(clearTimeout); setTimeout(() => this.onend?.(), 30); }
  abort() { this.stop(); }
}
window.SpeechRecognition = window.webkitSpeechRecognition = Heard;
"""
errors = []
# A real face she has never seen, from the face QA fixtures.
FACE = (ROOT / "web" / "qa" / "fixtures" / "faces" / "collins1.jpg").read_bytes()
CAMERA = """
const photo = 'data:image/jpeg;base64,%s';
navigator.mediaDevices.getUserMedia = async (c) => {
  if (!c.video) throw new DOMException('no mic', 'NotFoundError');
  const canvas = Object.assign(document.createElement('canvas'), { width: 320, height: 420 });
  const g = canvas.getContext('2d'), image = new Image();
  image.src = photo; await image.decode();
  const draw = () => g.drawImage(image, 0, 0, 320, 320 * image.naturalHeight / image.naturalWidth);
  draw(); setInterval(draw, 100);
  return canvas.captureStream(10);
};
""" % base64.b64encode(FACE).decode()


def start_server(temp):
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


async def open_page(browser, options, path, init="", video=None):
    extra = {"record_video_dir": str(OUT / "_video"), "record_video_size": options["viewport"]} if video else {}
    context = await browser.new_context(**options, **extra, permissions=["microphone"])
    await context.add_init_script(STUBS + init)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    await page.goto(BASE + path)
    return context, page


async def close(context, page, video=None):
    await context.close()
    if video:
        shutil.move(await page.video.path(), OUT / f"{video}.webm")


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def check_transparent(page, label):
    """Near its corners an orb canvas must add nothing: the pixels are the same with the canvas hidden."""
    boxes = await page.evaluate("[...document.querySelectorAll('.orb canvas')].map(c => c.getBoundingClientRect().toJSON())")
    hide = "v => document.querySelectorAll('.orb canvas').forEach(c => c.style.visibility = v)"
    # still page: entrance animations would move other things between the two screenshots
    style = await page.add_style_tag(content=".stage-wave, .stage-body { visibility: hidden }")
    shown = Image.open(io.BytesIO(await page.screenshot())).convert("RGB")
    await page.evaluate(hide, "hidden")
    hidden = Image.open(io.BytesIO(await page.screenshot())).convert("RGB")
    await page.evaluate(hide, "")
    scale = shown.width / page.viewport_size["width"]
    worst = 0
    for box in boxes:
        for fx, fy in ((0.02, 0.02), (0.98, 0.02), (0.02, 0.98), (0.98, 0.98)):
            x, y = box["x"] + box["width"] * fx, box["y"] + box["height"] * fy
            if box["width"] < 20 or not (0 <= x < page.viewport_size["width"] and 0 <= y < page.viewport_size["height"]):
                continue
            a, b = (image.getpixel((int(x * scale), int(y * scale))) for image in (shown, hidden))
            worst = max(worst, *(abs(i - j) for i, j in zip(a, b)))
    await style.evaluate("node => node.remove()")
    print(f"  transparency {label}: {len(boxes)} orb(s), worst corner difference {worst}/255")
    assert boxes and worst <= 3, f"orb canvas shows on the paper ({label}): {worst}"


CROSSINGS = """(selector) => {
  const targets = [...document.querySelectorAll(selector)];
  const words = [...document.querySelectorAll('.face > h1, .face > p, .stage-words p, .fact.is-born > .fact-chip, .born')];
  const paths = [...document.querySelectorAll('.threads path')].filter(p => p.getAttribute('d') && +p.style.opacity > 0.05);
  const hits = [];
  document.querySelectorAll('.threads path').forEach((path, i) => {
    if (!path.getAttribute('d') || +path.style.opacity <= 0.05) return;
    const at = path.ownerSVGElement.getBoundingClientRect(), length = path.getTotalLength();
    for (let step = 0; step <= 120; step++) {
      const point = path.getPointAtLength(length * step / 120), x = point.x + at.x, y = point.y + at.y;
      const hit = words.find(el => { if (el === targets[i] || +getComputedStyle(el).opacity < 0.05) return false;
        const r = el.getBoundingClientRect(); return x > r.left + 3 && x < r.right - 3 && y > r.top + 3 && y < r.bottom - 3; });
      if (hit) { hits.push(i + ' crosses ' + hit.textContent.slice(0, 30)); break; }
    }
  });
  return { threads: paths.length, chips: targets.length, hits };
}"""
LIVE_CHIPS = ".stage .live--orbit .fact.is-born > .fact-chip"


async def check_threads(page, label, chips):
    found = await page.evaluate(CROSSINGS, chips)
    print(f"  threads {label}: {found['threads']} for {found['chips']} chips, crossings {found['hits']}".encode("ascii", "replace").decode())
    assert found["chips"] and found["threads"] == found["chips"] and not found["hits"], f"threads ({label}): {found}"


async def no_orb(page, label):
    assert await page.locator(".orb, .stage").count() == 0, f"an orb on a normal screen ({label})"


async def hold_mic(page, utterance):
    """Press and keep holding the plain mic; the recogniser stub then hears the utterance."""
    box = await page.locator('[data-tour="orb"] .mic-face').bounding_box()
    await page.evaluate("u => { window.__utter = u; }", utterance)
    await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    await page.mouse.down()
    await page.wait_for_selector(".stage")


async def silent_hold(page, label, name):
    """Hold the mic and say nothing: the big listening orb, and a still screen for the transparency check."""
    await hold_mic(page, "")
    await page.wait_for_timeout(1400)
    await shot(page, name)
    await check_transparent(page, label)
    await page.mouse.up()
    await page.keyboard.press("Escape")
    if await page.locator(".stage").count():
        await page.mouse.click(8, 420)
    await page.wait_for_selector(".stage", state="detached")
    await page.wait_for_timeout(900)


async def frames(page):
    return await page.evaluate("""() => new Promise((done) => { let n = 0; const start = performance.now();
      const tick = (now) => { n++; if (now - start < 2000) requestAnimationFrame(tick); else done(Math.round(n / ((now - start) / 1000))); };
      requestAnimationFrame(tick); })""")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="chrome", headless=False, args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"])

                # --- phone: first open ---
                context, page = await open_page(browser, PHONE, "/?demo=u3", video="intro")
                await page.wait_for_selector(".orb canvas")
                print("GPU:", await page.evaluate("""() => { const gl = document.createElement('canvas').getContext('webgl');
                  return gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL); }"""))
                await page.wait_for_timeout(5500)
                await shot(page, "01-intro-hello-390")
                await check_transparent(page, "hello")
                await page.wait_for_selector(".intro-chips .is-money", timeout=20_000)
                await page.wait_for_timeout(1500)
                await shot(page, "02-intro-slips-390")
                await check_threads(page, "intro 390", ".face .born")
                await page.wait_for_selector(".face .button--gold", timeout=15_000)
                await page.wait_for_timeout(1500)
                await shot(page, "03-camera-ask-390")
                await page.locator(".face .button--gold").click()
                await page.wait_for_selector("text=Camera band hai")
                await page.wait_for_timeout(1200)
                await shot(page, "04-denied-390")
                await page.get_by_role("button", name="Dobara koshish karein").click()
                await page.wait_for_selector('[data-role="asha"]')
                await page.wait_for_timeout(2000)
                await shot(page, "05-role-picker-390")
                await check_transparent(page, "picker")
                await page.evaluate("localStorage.setItem('asha-didi:tour-seen', '1')")
                await page.locator('[data-role="asha"]').click()
                await page.wait_for_selector(".voice-dock")
                await page.wait_for_timeout(2500)
                await close(context, page, "intro")

                # --- a face she does not know: name by voice into a chip, then the two lobes ---
                for options, size, demo in ((PHONE, 390, "u4new"), (DESK, 1440, "u4judge")):
                    context, page = await open_page(browser, options, f"/?demo={demo}", CAMERA)
                    await page.wait_for_selector(".orb canvas")
                    await page.mouse.click(options["viewport"]["width"] // 2, options["viewport"]["height"] - 40)
                    await page.locator(".face .button--gold").click()
                    await page.wait_for_selector(".face-oval--scanning")
                    await page.wait_for_timeout(900)
                    await shot(page, f"19-scan-{size}")
                    await page.wait_for_selector(".face-choices", timeout=30_000)
                    await page.evaluate("window.__utter = 'mera naam Ravi Kumar hai'")
                    await page.wait_for_selector(".face-heard", timeout=15_000)
                    await page.wait_for_timeout(2300)
                    await shot(page, f"20-name-listening-{size}")
                    await page.wait_for_selector(".face-chip", timeout=20_000)
                    await page.wait_for_timeout(1200)
                    await shot(page, f"21-name-chip-{size}")
                    await page.get_by_role("button", name="Likhkar batayein").click()
                    await page.wait_for_timeout(500)
                    await shot(page, f"22-name-typed-{size}")
                    await page.locator('[data-role="supervisor"]').click()
                    await page.wait_for_selector(".face-chip small")
                    await page.wait_for_timeout(1100)
                    await shot(page, f"23-result-{size}")
                    await close(context, page)

                # --- phone: one voice visit ---
                seen = "localStorage.setItem('asha-didi:role','asha'); localStorage.setItem('asha-didi:tour-seen','1');"
                context, page = await open_page(browser, PHONE, "/?demo=u3", seen, video="voice-visit")
                await page.wait_for_selector(".triage-card")
                await page.wait_for_timeout(2500)
                await shot(page, "06-home-390")
                await no_orb(page, "home")
                await silent_hold(page, "orb mode", "07-listening-390")
                await hold_mic(page, UTTERANCE)
                await page.wait_for_timeout(100)
                await shot(page, "07a-mic-morphing-390")
                print("listening fps", await frames(page))
                await page.wait_for_selector(".fact--warn > .fact-chip, .fact--done > .fact-chip", timeout=15_000)
                await page.wait_for_timeout(900)
                await shot(page, "08-live-mid-390")
                await check_threads(page, "live mid 390", LIVE_CHIPS)
                await page.wait_for_selector(".fact--warn > .fact-chip", timeout=15_000)
                await page.wait_for_timeout(1400)
                await shot(page, "09-live-resorted-390")
                await check_threads(page, "live 390", LIVE_CHIPS)
                await page.mouse.up()
                await page.wait_for_selector(".live--card", timeout=20_000)
                await page.wait_for_timeout(2500)
                await shot(page, "10-readback-390")
                await page.locator(".stage-footer .button--gold").click()
                await page.wait_for_selector(".live--sealed", timeout=20_000)
                await page.wait_for_timeout(1200)
                await shot(page, "11-seal-390")
                await page.wait_for_timeout(2600)
                await shot(page, "12-saved-390")
                # the card has landed: the orb drops back into the mic (a danger reply keeps its slips until a tap)
                await page.wait_for_selector(".orb-flight", timeout=8_000)
                await page.wait_for_timeout(250)
                await shot(page, "13a-orb-returning-390")
                await page.wait_for_timeout(1500)
                await shot(page, "13-back-in-ui-390")
                await no_orb(page, "after the visit")
                # a question is answered as cards in orb mode; a tap outside leaves
                await hold_mic(page, "mera hisaab batao")
                await page.wait_for_timeout(2200)
                await page.mouse.up()
                await page.wait_for_selector(".stage-cards .slip", timeout=20_000)
                await page.wait_for_timeout(1800)
                await shot(page, "13b-question-cards-390")
                await page.mouse.click(8, 420)
                await page.wait_for_selector(".stage", state="detached")
                await close(context, page, "voice-visit")

                context, page = await open_page(browser, PHONE, "/?demo=u3#/hisaab", seen)
                await page.wait_for_selector(".hisaab-hero")
                await page.wait_for_timeout(2000)
                await shot(page, "14-hisaab-390")
                await no_orb(page, "hisaab")
                await close(context, page)

                # --- desktop ---
                context, page = await open_page(browser, DESK, "/?demo=u3desk", video="intro-1440")
                await page.wait_for_selector(".orb canvas")
                await page.wait_for_timeout(5500)
                await shot(page, "15-intro-hello-1440")
                await check_transparent(page, "desk intro")
                await page.wait_for_selector(".intro-chips .is-money", timeout=20_000)
                await page.wait_for_timeout(1500)
                await shot(page, "16-intro-slips-1440")
                await check_threads(page, "intro 1440", ".face .born")
                await page.wait_for_selector(".face .button--gold", timeout=15_000)
                await page.wait_for_timeout(1500)
                await shot(page, "16a-camera-ask-1440")
                await close(context, page, "intro-1440")
                context, page = await open_page(browser, DESK, "/?demo=u3video", seen, video="voice-visit-1440")
                await page.wait_for_selector(".desktop-focus h2")
                await page.wait_for_timeout(2000)
                await hold_mic(page, UTTERANCE)
                await page.wait_for_selector(".fact--warn > .fact-chip", timeout=15_000)
                await page.wait_for_timeout(1500)
                await page.mouse.up()
                await page.wait_for_selector(".live--card", timeout=20_000)
                await page.wait_for_timeout(2500)
                await page.locator(".stage-footer .button--gold").click()
                await page.wait_for_selector(".live--sealed", timeout=20_000)
                await page.wait_for_timeout(1200)
                await shot(page, "17d-seal-1440")
                await page.wait_for_timeout(2600)
                await shot(page, "17e-saved-1440")
                await close(context, page, "voice-visit-1440")
                context, page = await open_page(browser, DESK, "/?demo=u3", seen)
                await page.wait_for_selector(".desktop-focus h2")
                await page.wait_for_timeout(3000)
                await shot(page, "17-home-1440")
                await no_orb(page, "desk home")
                await silent_hold(page, "desk orb mode", "17a-orb-listening-1440")
                await hold_mic(page, "Kavita, chhe mahine, BP 120 by 80, iron ki goli di, pairon mein sujan")
                await page.wait_for_selector(".fact--warn > .fact-chip", timeout=15_000)
                await page.wait_for_timeout(1400)
                await shot(page, "17b-orb-live-1440")
                await check_threads(page, "live 1440", LIVE_CHIPS)
                await page.mouse.up()
                await page.wait_for_selector(".live--card", timeout=20_000)
                await page.wait_for_timeout(2500)
                await shot(page, "17c-orb-readback-1440")
                await page.keyboard.press("Escape")
                await page.wait_for_selector(".stage", state="detached")
                await page.reload()
                await page.wait_for_selector("#desktop-transcript")
                # a danger visit, typed on the desktop, so the Supervisor has an urgent case
                await page.fill("#desktop-transcript", "Neelam Devi, 7 mahine, BP check kiya, khoon beh raha hai")
                await page.keyboard.press("Enter")
                await page.locator('[data-tour="confirm"]').click(timeout=15_000)
                await page.wait_for_selector(".result-card")
                # the claims link needs a supervisor: sign in as one (already scanned this session), then open it
                await page.evaluate("localStorage.setItem('asha-didi:role','supervisor'); sessionStorage.setItem('asha-didi:greeted','1')")
                await page.goto(f"{BASE}/?demo=u3#/anm")
                await page.reload()
                await page.wait_for_selector(".anm-group")
                await page.wait_for_timeout(2000)
                await shot(page, "18-supervisor-1440")
                await close(context, page)
                await browser.close()
        finally:
            server.terminate()
            server.wait()
    shutil.rmtree(OUT / "_video", ignore_errors=True)
    assert not errors, f"page errors: {errors}"
    print("done")


if __name__ == "__main__":
    asyncio.run(main())
