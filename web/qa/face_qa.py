"""Real on-device face matching: enrol, recognise, unknown face, delete, offline, and scan timing.

The camera is a canvas showing a public-domain portrait (qa/fixtures/), so the real models run.
Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/face_qa.py web/qa/face`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
import base64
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
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "web" / "qa" / "face")
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
PHOTOS = {p.stem: "data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode()
          for p in (ROOT / "web" / "qa" / "fixtures" / "faces").glob("*.jpg")}
# localStorage 'test-face' picks who is in front of the camera; anything unknown is an empty room.
CAMERA = """
localStorage.setItem('asha-didi:lang', 'hi');
localStorage.setItem('asha-didi:supervisor-tour-seen', '1');  // supervisor_tour_qa.py covers the tour
const PHOTOS = %s;
window.__streams = [];
navigator.mediaDevices.getUserMedia = async (constraints) => {
  // a camera only: the name question's mic request must not count as a camera left running
  if (!constraints.video) throw new DOMException('no mic', 'NotFoundError');
  const canvas = Object.assign(document.createElement('canvas'), { width: 320, height: 420 });
  const ctx = canvas.getContext('2d');
  const image = new Image();
  image.src = PHOTOS[localStorage.getItem('test-face')] || '';
  await image.decode().catch(() => {});
  const draw = () => {
    ctx.fillStyle = '#888';
    ctx.fillRect(0, 0, 320, 420);
    if (image.naturalWidth) ctx.drawImage(image, 0, 0, 320, 320 * image.naturalHeight / image.naturalWidth);
  };
  draw();
  const timer = setInterval(draw, 100);
  const stream = canvas.captureStream(10);
  const track = stream.getTracks()[0];
  const stop = track.stop.bind(track);
  track.stop = () => { clearInterval(timer); stop(); };
  window.__streams.push(stream);
  return stream;
};
""" % json.dumps(PHOTOS)
STOPPED = "window.__streams.length > 0 && window.__streams.every(s => s.getTracks().every(t => t.readyState === 'ended'))"
LOCAL_FACES = """() => new Promise((resolve) => {
  const open = indexedDB.open('asha-didi-faces', 1);
  open.onupgradeneeded = () => open.result.createObjectStore('faces', { keyPath: ['name', 'role'] });
  open.onsuccess = () => {
    const request = open.result.transaction('faces').objectStore('faces').getAll();
    request.onsuccess = () => { open.result.close(); resolve(request.result); };
  };
})"""
def descriptor_of(face):
    return json.loads((ROOT / "web/qa/fixtures/face-descriptors.json").read_text())[face]


SERVER_FACES = "async () => (await fetch('/api/faces', { headers: { 'X-Demo-Workspace': 'face' } })).json()"
SCANNING = "कैमरे की तरफ़ देखिए"
NEW = "आप नई हैं। अपना नाम बताइए?"
PICK = "आप कौन हैं?"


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


def heading(page, name):
    return page.get_by_role("heading", name=name, exact=True)


WAKE_HINT = "गोले को छुइए, या बोलिए नमस्ते दीदी"


async def open_camera(page):
    """A launch always starts asleep. A device that knows someone has the camera button there; a new device tells its story,
    so wake her and press Skip, which ends at the same camera button."""
    await expect(page.locator(".intro-hint")).to_be_visible(timeout=30_000)
    gold = page.locator(".face .button--gold")
    if not await gold.is_visible():
        await page.locator(".intro-hint").click()
        await page.locator(".intro-skip").click()
    await gold.click()


async def type_name(page, name):
    await page.get_by_role("button", name="लिखकर बताएँ").click()
    await page.get_by_role("textbox", name="आपका नाम").fill(name)
    await page.get_by_role("button", name="आगे", exact=True).click()


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def open_page(browser, errors, face, demo="face", hash="", **kwargs):
    context = await browser.new_context(**PHONE, **kwargs)
    await context.add_init_script(CAMERA)
    await context.add_init_script(f"if (!localStorage.getItem('test-face')) localStorage.setItem('test-face', '{face}')")
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if "Content Security Policy" in msg.text else None)
    await page.goto(f"{BASE}/?demo={demo}{hash}")
    return page


async def rescan(page, face):
    await page.evaluate("face => localStorage.setItem('test-face', face)", face)
    await page.get_by_role("button", name="सेटिंग्स और भाषा").click()
    await page.get_by_role("button", name="उपयोगकर्ता बदलें").click()
    await no_intro(page)


async def no_intro(page):
    """Switch user goes straight to the camera: no welcome speech and no ask button."""
    await expect(heading(page, SCANNING)).to_be_visible(timeout=30_000)
    assert await page.locator(".face .button--gold, .intro-hint, .intro-line").count() == 0, "switch user replayed the intro"


async def scan_seconds(page, expected):
    await expect(heading(page, SCANNING)).to_be_visible(timeout=30_000)
    started = time.monotonic()
    await expect(heading(page, expected)).to_be_visible(timeout=30_000)
    return time.monotonic() - started


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors, posts = [], []
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()

                # First scan on a fresh device: nobody is known, so the face is new and the role choice enrols it.
                page = await open_page(browser, errors, "collins1")
                page.on("request", lambda req: posts.append(req.post_data) if req.method == "POST" and not req.url.endswith("/api/tts") else None)
                await open_camera(page)
                # the privacy note is words only: under the oval while the camera starts and while it scans
                await expect(page.locator(".face-privacy")).to_contain_text("फ़ोटो सहेजी नहीं जाती।")
                await expect(page.locator(".face-privacy")).to_contain_text("128")
                await expect(heading(page, SCANNING)).to_be_visible(timeout=30_000)
                await shot(page, "scan-privacy-390")
                await expect(heading(page, NEW)).to_be_visible(timeout=30_000)
                await expect(page.locator(".face-privacy")).to_have_count(0)
                assert await page.evaluate(STOPPED), "camera still running after the scan"
                assert await page.evaluate(LOCAL_FACES) == [], "saved before the user chose"
                await shot(page, "new-390")
                # the role is a second question: no lobes until the name is in
                assert await page.locator("[data-role]").count() == 0, "role asked with the name"
                await type_name(page, "सुशीला")
                await page.locator('[data-role="supervisor"]').click()
                await expect(page.locator(".supervisor-nav")).to_be_visible(timeout=10_000)
                local = await page.evaluate(LOCAL_FACES)
                assert [(f["name"], f["role"], len(f["descriptor"]), sorted(f)) for f in local] == \
                    [("सुशीला", "supervisor", 128, ["descriptor", "name", "role"])], local
                for _ in range(50):
                    if await page.evaluate(SERVER_FACES):
                        break
                    await page.wait_for_timeout(100)
                assert len(await page.evaluate(SERVER_FACES)) == 1
                await expect(page.locator(".supervisor-user")).to_have_text("सुशीला जी")
                assert [sorted(json.loads(body)) for body in posts if body] == [["descriptor", "name", "role"]], "only the descriptor is sent"

                # A different photo of the same person is recognised and routed by role.
                await rescan(page, "collins2")
                await expect(heading(page, "नमस्ते सुशीला जी!")).to_be_visible(timeout=15_000)
                await shot(page, "recognised-390")
                await expect(page.locator(".supervisor-nav")).to_be_visible(timeout=10_000)

                # Someone else is a new face, and can continue without being saved.
                await rescan(page, "jemison1")
                await expect(heading(page, NEW)).to_be_visible(timeout=15_000)
                await page.get_by_role("button", name="बिना सहेजे आगे बढ़ें").click()
                await expect(heading(page, PICK)).to_be_visible()
                await page.locator('[data-role="supervisor"]').click()
                assert len(await page.evaluate(LOCAL_FACES)) == 1

                # Nobody in front of the camera: the role picker after about 6 s.
                await rescan(page, "none")
                seconds = await scan_seconds(page, PICK)
                assert 5 < seconds < 9, seconds
                print(f"no face: role picker after {seconds:.1f} s")
                await page.locator('[data-role="supervisor"]').click()

                # Presenter override: long press beats the face, once.
                await rescan(page, "jemison1")
                await page.locator(".face-orb").hover(force=True)  # she breathes while asleep
                await page.mouse.down()
                await page.wait_for_timeout(1000)
                await page.mouse.up()
                await expect(heading(page, "नमस्ते सुशीला जी!")).to_be_visible(timeout=10_000)
                await expect(page.locator(".supervisor-nav")).to_be_visible(timeout=10_000)
                assert await page.evaluate("localStorage.getItem('asha-didi:face-next')") is None

                # Offline: shell, models and faces all come from the device.
                await page.evaluate("navigator.serviceWorker.ready.then(() => true)")
                await page.evaluate("localStorage.setItem('asha-didi:role', 'scan'); localStorage.setItem('test-face', 'collins1')")
                await page.context.set_offline(True)
                await page.reload()
                await open_camera(page)
                await expect(heading(page, "नमस्ते सुशीला जी!")).to_be_visible(timeout=30_000)
                await page.context.set_offline(False)
                await expect(page.locator(".supervisor-nav")).to_be_visible(timeout=10_000)

                # A face enrolled under the person's own name greets them by it and puts it in the Supervisor header.
                descriptor = json.loads((ROOT / "web/qa/fixtures/face-descriptors.json").read_text())["jemison1"]
                request = urllib.request.Request(f"{BASE}/api/faces", method="POST",
                                                 data=json.dumps({"name": "रवि", "role": "supervisor", "descriptor": descriptor}).encode(),
                                                 headers={"Content-Type": "application/json", "X-Demo-Workspace": "judge"})
                urllib.request.urlopen(request, timeout=10)
                judge = await open_page(browser, errors, "jemison1", demo="judge")
                await open_camera(judge)
                await expect(heading(judge, "नमस्ते रवि जी!")).to_be_visible(timeout=30_000)
                await expect(judge.locator(".supervisor-user")).to_have_text("रवि जी", timeout=10_000)
                await shot(judge, "judge-390")
                await judge.context.close()

                # Scan time with a throttled CPU. A second device has no local faces, so it also covers the server list.
                for rate in (4, 6):
                    slow = await open_page(browser, errors, "none", service_workers="block")
                    await open_camera(slow)
                    await heading(slow, SCANNING).wait_for()
                    cdp = await slow.context.new_cdp_session(slow)
                    await cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})
                    await slow.evaluate("localStorage.setItem('test-face', 'collins2')")
                    await slow.reload()
                    await open_camera(slow)
                    # Measured, not asserted: on a slow device the first scan can hit the 6 s timeout while models load.
                    await expect(heading(slow, SCANNING)).to_be_visible(timeout=30_000)
                    started = time.monotonic()
                    await expect(heading(slow, "नमस्ते सुशीला जी!").or_(heading(slow, PICK))).to_be_visible(timeout=30_000)
                    cold = time.monotonic() - started
                    first = "recognised"
                    if await heading(slow, PICK).is_visible():
                        first = "timed out to the picker"
                        await slow.locator('[data-role="supervisor"]').click()
                    await expect(slow.locator(".supervisor-nav")).to_be_visible(timeout=30_000)
                    await rescan(slow, "collins1")
                    warm = await scan_seconds(slow, "नमस्ते सुशीला जी!")
                    print(f"CPU {rate}x slower: cold models {first} after {cold:.1f} s, loaded models recognised in {warm:.1f} s; 2.0 s is the minimum scan")
                    await slow.context.close()

                # Delete saved faces: device and server, and the same face is new again.
                await page.get_by_role("button", name="सेटिंग्स और भाषा").click()
                await page.get_by_role("button", name="चेहरा हटाएँ").click()
                await expect(page.get_by_text("सहेजे गए चेहरे हटा दिए गए।")).to_be_visible()
                await shot(page, "deleted-390")
                assert await page.evaluate(LOCAL_FACES) == []
                assert await page.evaluate(SERVER_FACES) == []
                await page.get_by_role("button", name="उपयोगकर्ता बदलें").click()
                await no_intro(page)
                await expect(heading(page, NEW)).to_be_visible(timeout=15_000)

                # Voice sign-up: the name greets them, and the next launch recognises them with a quick scan.
                await type_name(page, "रवि")
                await page.locator('[data-role="supervisor"]').click()
                await expect(heading(page, "नमस्ते रवि जी!")).to_be_visible()
                await expect(page.locator(".supervisor-user")).to_have_text("रवि जी", timeout=10_000)
                later = await page.context.new_page()
                later.on("pageerror", lambda err: errors.append(str(err)))
                await later.goto(f"{BASE}/?demo=face")
                # a known device starts asleep every launch, then the quick scan recognises her
                await expect(later.locator(".intro-hint")).to_have_text(WAKE_HINT, timeout=30_000)
                assert await later.locator(".intro-skip").count() == 0, "a known device got the story"
                await shot(later, "known-asleep-390")
                await open_camera(later)
                await expect(heading(later, "नमस्ते रवि जी!")).to_be_visible(timeout=30_000)
                await expect(later.locator(".supervisor-nav")).to_be_visible(timeout=10_000)

                # Access control: a stranger on a later launch is scanned as a new face, not let into Ravi's app.
                await later.evaluate("localStorage.setItem('test-face', 'chawla1')")  # never enrolled
                stranger = await page.context.new_page()
                stranger.on("pageerror", lambda err: errors.append(str(err)))
                await stranger.goto(f"{BASE}/?demo=face")
                await expect(stranger.locator(".intro-hint")).to_have_text(WAKE_HINT, timeout=30_000)
                await open_camera(stranger)
                # she is already awake: the stranger goes on to the new-face questions without waking her a second time
                await expect(heading(stranger, NEW).or_(heading(stranger, PICK))).to_be_visible(timeout=30_000)
                assert await stranger.locator(".intro-hint").count() == 0, "a stranger was put back to sleep"
                assert await stranger.locator(".supervisor-nav").count() == 0, "a stranger got into the Supervisor app"

                # The claims link (#/anm) asks for a supervisor face. Two people are known on this workspace.
                for name, role, face in (("रवि", "supervisor", "collins1"), ("गीता", "asha", "jemison1")):
                    request = urllib.request.Request(f"{BASE}/api/faces", method="POST",
                                                     data=json.dumps({"name": name, "role": role, "descriptor": descriptor_of(face)}).encode(),
                                                     headers={"Content-Type": "application/json", "X-Demo-Workspace": "gate"})
                    urllib.request.urlopen(request, timeout=10)
                NO_BOARD = ".supervisor-nav, .anm-stats, .anm-card"

                # nobody signed in: the bare link shows the intro, and typing the hash by hand does not get round it
                bare = await open_page(browser, errors, "none", demo="gate", hash="#/anm")
                await expect(bare.locator(".intro-hint")).to_have_text(WAKE_HINT, timeout=30_000)
                await bare.evaluate("location.hash = '#/'")
                await bare.evaluate("location.hash = '#/anm'")
                await bare.wait_for_timeout(500)
                assert await bare.locator(NO_BOARD).count() == 0, "the bare link showed the claims"
                await shot(bare, "link-bare-390")
                await bare.context.close()

                # a stranger on the link is scanned as a new face and gets the intro, not the board
                stranger = await open_page(browser, errors, "jemison1", demo="nobody-known", hash="#/anm")
                await open_camera(stranger)
                await expect(heading(stranger, NEW)).to_be_visible(timeout=30_000)
                assert await stranger.locator(NO_BOARD).count() == 0, "a stranger got the claims through the link"
                await stranger.context.close()

                # a supervisor face opens the board; a website reload replays the demo (asleep, the story) and the same face is back in
                sup = await open_page(browser, errors, "collins1", demo="gate", hash="#/anm")
                await open_camera(sup)
                await expect(heading(sup, "नमस्ते रवि जी!")).to_be_visible(timeout=30_000)
                await expect(sup.locator(".supervisor-nav")).to_be_visible(timeout=10_000)
                assert await sup.evaluate("location.hash") == "#/anm"
                await shot(sup, "link-supervisor-390")
                await sup.reload()
                await expect(sup.locator(".intro-hint")).to_be_visible(timeout=30_000)
                assert await sup.locator(".supervisor-nav").count() == 0, "the reload kept her signed in"
                await open_camera(sup)  # replay_qa.py covers the story itself
                await expect(heading(sup, "नमस्ते रवि जी!")).to_be_visible(timeout=30_000)
                await expect(sup.locator(".supervisor-nav")).to_be_visible(timeout=10_000)
                assert await sup.evaluate("location.hash") == "#/anm"
                await sup.context.close()

                # an ASHA on the link is sent to her own app with the hash cleared, and keeps her sign-in
                asha = await open_page(browser, errors, "jemison1", demo="gate", hash="#/anm")
                await open_camera(asha)
                await expect(heading(asha, "नमस्ते गीता दीदी!")).to_be_visible(timeout=30_000)
                await expect(asha.locator(".app--has-dock")).to_be_visible(timeout=10_000)
                assert await asha.evaluate("location.hash") in ("", "#/"), "the link was not cleared"
                assert await asha.locator(NO_BOARD).count() == 0
                signed = await asha.evaluate("[localStorage.getItem('asha-didi:role'), localStorage.getItem('asha-didi:user')]")
                assert signed[0] == "asha" and "गीता" in signed[1], signed
                # opening the link from inside her app scans her again; back before the scan ends leaves her where she was
                await asha.evaluate("location.hash = '#/anm'")
                await expect(heading(asha, SCANNING)).to_be_visible(timeout=10_000)
                assert await asha.locator(NO_BOARD).count() == 0, "an ASHA saw the claims while scanned"
                await asha.evaluate("history.back()")
                await expect(asha.locator(".app--has-dock")).to_be_visible(timeout=10_000)
                assert await asha.evaluate("[localStorage.getItem('asha-didi:role'), localStorage.getItem('asha-didi:user')]") == signed
                await asha.evaluate("location.hash = '#/anm'")
                await expect(heading(asha, "नमस्ते गीता दीदी!")).to_be_visible(timeout=30_000)
                await expect(asha.locator(".app--has-dock")).to_be_visible(timeout=10_000)
                assert await asha.evaluate("location.hash") in ("", "#/")
                assert await asha.locator(NO_BOARD).count() == 0
                await shot(asha, "link-asha-390")
                await asha.context.close()
                await browser.close()

            assert not errors, f"page errors: {errors}"
            print("OK face: enrol, recognise, unknown, no face, override, offline, delete")
        finally:
            server.terminate()
            server.wait()


asyncio.run(main())
