"""First run: camera -> scan -> ASHA or Supervisor app -> tour, plus denied and missing camera.

Chromium's fake camera shows no face, so scans end at the role picker; face_qa.py covers real faces.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/first_run_qa.py web/qa/first-run`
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
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "web" / "qa" / "first-run")
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
# Remembers every camera stream so the test can prove the tracks were stopped.
TRACK_STREAMS = """
window.__streams = [];
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = async (c) => { const s = await real(c); window.__streams.push(s); return s; };
"""
NO_CAMERA = "navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('none', 'NotFoundError'));"
# Headless Chromium cannot produce a real permission denial, so the rejection is stubbed until the user "allows" it.
DENIED = """
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = (c) => window.__allow ? real(c) : Promise.reject(new DOMException('no', 'NotAllowedError'));
"""
# camera streams only: the role picker also listens, so a mic stream may be open
STOPPED = "window.__streams.some(s => s.getVideoTracks().length) && window.__streams.every(s => s.getVideoTracks().every(t => t.readyState === 'ended'))"
ROLE = "localStorage.getItem('asha-didi:role')"
# A device that has chosen Hindi.
HINDI = "localStorage.setItem('asha-didi:lang', 'hi')"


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


async def new_page(browser, errors, *scripts, options=PHONE):
    context = await browser.new_context(**options)
    for script in scripts:
        await context.add_init_script(script)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    return page


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def long_press_orb(page):
    await page.locator(".face-orb").hover(force=True)  # she breathes while asleep
    await page.mouse.down()
    await page.wait_for_timeout(1000)
    await page.mouse.up()


async def open_camera(page):
    """A new device tells her story when woken: wake her, press Skip, and the camera ask is there."""
    await expect(page.locator(".intro-hint")).to_be_visible(timeout=30_000)
    await page.locator(".intro-hint").click()
    await page.locator(".intro-skip").click()
    await page.locator(".face .button--gold").click()


async def supervisor_home(page):
    await expect(page.get_by_role("heading", name="महीने के दावे")).to_be_visible(timeout=10_000)
    await expect(page.locator(".anm-card, .anm-table tbody tr").first).to_be_visible(timeout=10_000)
    await expect(page.locator(".supervisor-nav")).to_be_visible()
    await expect(page.locator(".voice-dock")).to_have_count(0)


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                fake = ["--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"]
                browser = await p.chromium.launch(args=[*fake, "--use-fake-ui-for-media-stream"])

                # ASHA path: intro -> scan -> tour -> app without an ANM entry.
                page = await new_page(browser, errors, TRACK_STREAMS)
                posts = []
                page.on("request", lambda req: posts.append(req.url) if req.method != "GET" else None)
                await page.goto(f"{BASE}/?demo=first-run-asha")
                # Hinglish by default, with the three-way switch. A new device sleeps with one wake hint (tap or voice, tap first),
                # no camera button and no guest entry; a tap wakes her and she tells the story with its live cards.
                await expect(page.locator(".lang-switch [aria-pressed='true']")).to_have_text("Hinglish")
                await expect(page.locator(".intro-hint")).to_have_text("Orb ko chhuiye, ya boliye “Namaste Didi”")
                await page.locator(".lang-switch").get_by_role("button", name="हिं").click()
                await expect(page.locator(".intro-hint")).to_have_text("गोले को छुइए, या बोलिए “नमस्ते दीदी”")
                assert await page.locator(".face .button--gold, .intro-skip").count() == 0, "a sleeping new device offered a way past the story"
                await page.locator(".intro-hint").click()
                skip = page.get_by_role("button", name="कहानी छोड़ें और कैमरे पर जाएँ")
                await expect(skip).to_be_visible(timeout=5_000)
                await expect(page.locator(".intro-line")).to_be_visible(timeout=5_000)
                assert await page.evaluate("window.__streams.filter(s => s.getVideoTracks().length).length") == 0, "camera opened before she asked"
                # the live card builds as she speaks (w3 at 11.6 s), and Skip is still there
                await expect(page.locator(".intro-card .fact-chip").first).to_be_visible(timeout=20_000)
                await expect(skip).to_be_visible()
                await shot(page, "story-card-390")
                # a stray tap does not skip; Skip works from the keyboard and ends the story at the camera ask
                await page.mouse.click(200, 400)
                await expect(skip).to_be_visible()
                await skip.focus()
                await page.keyboard.press("Enter")
                await expect(page.get_by_role("button", name="कैमरा चालू करें")).to_be_visible()
                assert await page.locator(".intro-skip").count() == 0
                await shot(page, "story-end-390")
                await page.get_by_role("button", name="कैमरा चालू करें").click()
                await expect(page.get_by_role("heading", name="कैमरे की तरफ़ देखिए")).to_be_visible()
                await expect(page.locator(".face-privacy")).to_contain_text("फ़ोटो सहेजी नहीं जाती।")
                await shot(page, "scan-390")
                await expect(page.get_by_role("heading", name="आप कौन हैं?")).to_be_visible(timeout=30_000)  # cold scan: load, shader compile, then 6 s
                await shot(page, "picker-390")
                assert await page.evaluate(STOPPED), "camera still running after the scan"
                assert posts == [], f"the scan sent something: {posts}"
                await page.locator('[data-role="asha"]').click()
                await expect(page.locator("dialog.tour")).to_be_visible(timeout=10_000)
                await shot(page, "asha-tour-390")
                assert await page.evaluate(ROLE) == "asha"
                await page.locator(".tour-controls .button--outline").click()
                await expect(page.locator('a[href="#/anm"]')).to_have_count(0)
                await page.reload()
                await expect(page.locator(".voice-dock")).to_be_visible(timeout=10_000)

                # Switch user: scan again, presenter has long-pressed for the Supervisor.
                await page.get_by_role("button", name="सेटिंग्स और भाषा").click()
                await page.get_by_role("button", name="उपयोगकर्ता बदलें").click()
                await long_press_orb(page)
                # Someone who has heard her already goes straight to the camera: no welcome speech, no ask button.
                await expect(page.get_by_role("heading", name="कैमरे की तरफ़ देखिए")).to_be_visible(timeout=10_000)
                assert await page.locator(".face .button--gold, .intro-hint, .intro-line").count() == 0, "switch user replayed the intro"
                await expect(page.get_by_role("heading", name="नमस्ते सुशीला जी!")).to_be_visible(timeout=10_000)
                await supervisor_home(page)
                assert await page.evaluate(ROLE) == "supervisor"
                await page.reload()
                await supervisor_home(page)
                await shot(page, "supervisor-390")
                await page.get_by_role("button", name="सेटिंग्स और भाषा").click()
                await expect(page.get_by_role("button", name="उपयोगकर्ता बदलें")).to_be_visible()
                await expect(page.locator("[data-engine-mode]")).to_have_count(0)
                await shot(page, "supervisor-settings-390")

                # Supervisor path from the very first run.
                page = await new_page(browser, errors, HINDI, TRACK_STREAMS, options={"viewport": {"width": 1280, "height": 800}})
                await page.goto(f"{BASE}/?demo=first-run-anm")
                await long_press_orb(page)
                await open_camera(page)
                await expect(page.get_by_role("heading", name="नमस्ते सुशीला जी!")).to_be_visible(timeout=10_000)
                await supervisor_home(page)
                assert await page.evaluate(STOPPED)
                await shot(page, "supervisor-1280")

                # The claims link needs a supervisor face: bare it shows the intro, and a supervisor scan opens the board.
                page = await new_page(browser, errors, HINDI, TRACK_STREAMS)
                await page.goto(f"{BASE}/?demo=first-run-link#/anm")
                await expect(page.locator(".face")).to_be_visible()
                assert await page.locator(".supervisor-nav").count() == 0, "the bare link showed the claims"
                await long_press_orb(page)
                await open_camera(page)
                await expect(page.get_by_role("heading", name="नमस्ते सुशीला जी!")).to_be_visible(timeout=10_000)
                await supervisor_home(page)
                await page.reload()  # same session: no second scan
                await supervisor_home(page)
                assert await page.locator(".face").count() == 0

                # No camera: the denied line, then the role picker.
                page = await new_page(browser, errors, HINDI, NO_CAMERA)
                await page.goto(f"{BASE}/?demo=first-run-nocam")
                await open_camera(page)
                await page.get_by_role("button", name="बिना कैमरा आगे बढ़ें").click()
                await expect(page.get_by_role("heading", name="आप कौन हैं?")).to_be_visible()
                await page.locator('[data-role="supervisor"]').click()
                await supervisor_home(page)

                # Permission denied: explain, one retry, then the role picker.
                page = await new_page(browser, errors, HINDI, DENIED)
                await page.goto(f"{BASE}/?demo=first-run-denied")
                await open_camera(page)
                await expect(page.get_by_role("heading", name="कैमरा बंद है")).to_be_visible()
                await shot(page, "denied-390")
                await page.get_by_role("button", name="दोबारा कोशिश करें").click()
                await expect(page.get_by_role("heading", name="आप कौन हैं?")).to_be_visible()
                await page.locator('[data-role="asha"]').click()
                await expect(page.locator("dialog.tour")).to_be_visible(timeout=10_000)

                # Retry after allowing the camera scans normally.
                page = await new_page(browser, errors, HINDI, DENIED)
                await page.goto(f"{BASE}/?demo=first-run-retry")
                await open_camera(page)
                await expect(page.get_by_role("heading", name="कैमरा बंद है")).to_be_visible()
                await page.evaluate("window.__allow = true")
                await page.get_by_role("button", name="दोबारा कोशिश करें").click()
                await expect(page.get_by_role("heading", name="आप कौन हैं?")).to_be_visible(timeout=30_000)  # cold scan: load, shader compile, then 6 s
                await browser.close()

            assert not errors, f"page errors: {errors}"
            print("OK first run: ASHA, Supervisor, switch user, deep link, no camera, denied camera")
        finally:
            server.terminate()
            server.wait()


asyncio.run(main())
