"""Replaying the demo: a page reload on the website puts Didi back to sleep and tells the story again (a tap, Skip, the camera),
and the same face then goes straight back in as the same person, with the same village and nothing deleted. A first open of a
known device in a new tab keeps the greeting and no story. Checked for an ASHA on a phone and a Supervisor on the #/anm board.

Needs headed Chrome so the WebGL orb renders. Run from asha-didi/ (after `npm run build` in web/):
`uv run --no-project --with playwright --with pillow --with-requirements backend/requirements.txt python web/qa/replay_qa.py <screenshot dir>`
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

from free_port import free_port

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "web" / "qa" / "replay")
PORT = free_port()
BASE = f"http://localhost:{PORT}"
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
DESK = {"viewport": {"width": 1440, "height": 900}}
PHOTOS = {p.stem: "data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode()
          for p in (ROOT / "web" / "qa" / "fixtures" / "faces").glob("*.jpg")}
# The camera shows a real portrait, so the real face models run. Clips end at once and are listed by name.
INIT = """
localStorage.setItem('asha-didi:lang', 'hi');
localStorage.setItem('asha-didi:supervisor-tour-seen', '1');
const PHOTOS = %s;
navigator.mediaDevices.getUserMedia = async (c) => {
  if (!c.video) throw new DOMException('no mic', 'NotFoundError');
  const canvas = Object.assign(document.createElement('canvas'), { width: 320, height: 420 });
  const g = canvas.getContext('2d'), image = new Image();
  image.src = PHOTOS.collins1; await image.decode();
  const draw = () => { g.fillStyle = '#888'; g.fillRect(0, 0, 320, 420); g.drawImage(image, 0, 0, 320, 320 * image.naturalHeight / image.naturalWidth); };
  draw(); setInterval(draw, 100);
  return canvas.captureStream(10);
};
window.__clips = [];
const realPlay = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function () {
  if (this instanceof HTMLVideoElement) return realPlay.call(this);  // the camera really plays
  const name = this.src.split('/').pop().replace('.mp3', '');
  window.__clips.push(name);
  setTimeout(() => this.onended && this.onended(), 250);
  return Promise.resolve();
};
HTMLMediaElement.prototype.pause = function () { setTimeout(() => this.onpause && this.onpause(), 0); };
""" % json.dumps(PHOTOS)
FACES = """() => new Promise((resolve) => {
  const open = indexedDB.open('asha-didi-faces', 1);
  open.onsuccess = () => {
    const request = open.result.transaction('faces').objectStore('faces').getAll();
    request.onsuccess = () => { open.result.close(); resolve(request.result.map((f) => [f.name, f.role])); };
  };
})"""
SKIP = "कहानी छोड़ें और कैमरे पर जाएँ"
CAMERA_BUTTON = "कैमरा चालू करें"
errors = []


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


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def clips(page):
    return await page.evaluate("window.__clips")


async def state(page):
    """What a reload must not change."""
    cookies = {c["name"]: c["value"] for c in await page.context.cookies() if c["name"] == "asha_ws"}
    return {"cookies": cookies, "faces": await page.evaluate(FACES),
            "local": await page.evaluate("[localStorage.getItem('asha-didi:role'), localStorage.getItem('asha-didi:user')]")}


async def sign_in(page, name, role, app):
    """A device that has never signed anyone in: wake, Skip, camera, the new face is named and picks a role."""
    await page.locator(".intro-hint").click()
    await page.get_by_role("button", name=SKIP).click()
    await page.get_by_role("button", name=CAMERA_BUTTON).click()
    await page.get_by_role("button", name="लिखकर बताएँ").click(timeout=40_000)
    await page.get_by_role("textbox", name="आपका नाम").fill(name)
    await page.get_by_role("button", name="आगे", exact=True).click()
    await page.locator(f'[data-role="{role}"]').click()
    await expect(page.locator(app)).to_be_visible(timeout=30_000)


async def replay(browser, who, options, hash, name, role, app, tag):
    context = await browser.new_context(**options)
    await context.add_init_script(INIT)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(f"{tag}: {err}"))
    await page.goto(f"{BASE}/?demo=replay-{who}{hash}")
    await expect(page.locator(".intro-hint")).to_be_visible(timeout=30_000)
    await sign_in(page, name, role, app)
    before = await state(page)
    assert before["cookies"] and before["faces"] == [[name, role]] and before["local"][0] == role, before
    assert await page.evaluate("sessionStorage.getItem('asha-didi:greeted')") == "1"
    print(f"{tag}: signed in as {role}", before["cookies"])

    # A new tab on a known device is a first open: asleep, a greeting on waking, never the story.
    other = await context.new_page()
    other.on("pageerror", lambda err: errors.append(f"{tag} first open: {err}"))
    await other.goto(f"{BASE}/?demo=replay-{who}{hash}")
    await expect(other.locator(".intro-hint")).to_be_visible(timeout=30_000)
    assert await other.locator(".face--asleep").count() == 1
    await expect(other.get_by_role("button", name=CAMERA_BUTTON)).to_be_visible()  # a known device has the camera button
    await other.locator(".intro-hint").click()
    for _ in range(50):
        if any(n.startswith("greet-") for n in await clips(other)):
            break
        await other.wait_for_timeout(100)
    got = await clips(other)
    assert any(n.startswith("greet-") for n in got) and not any(n.startswith("w") and n[1:].isdigit() for n in got), got
    assert await other.locator(".intro-skip").count() == 0, "a first open of a known device got the story"
    await shot(other, f"{tag}-first-open-greeting")
    await other.close()

    # Reload: she sleeps again, as on a new device. The story is one tap away; nothing is deleted.
    await page.reload()
    await expect(page.locator(".intro-hint")).to_be_visible(timeout=30_000)
    await expect(page.locator(".face--asleep")).to_be_visible()
    assert await page.evaluate("sessionStorage.getItem('asha-didi:greeted')") is None, "still signed in for this session"
    assert await page.locator(".face .button--gold, .intro-skip").count() == 0, "a way past the story while asleep"
    assert await state(page) == before, "the reload changed the data"
    await page.wait_for_timeout(1500)
    assert await clips(page) == [], "she spoke by herself"
    await shot(page, f"{tag}-after-reload-asleep")
    await page.locator(".intro-hint").click()
    for _ in range(80):
        if "w3" in await clips(page):
            break
        await page.wait_for_timeout(250)
    assert "w1" in await clips(page) and "w3" in await clips(page), await clips(page)
    assert not [n for n in await clips(page) if n.startswith(("greet-", "wake-"))], "greeted before the story"
    await page.wait_for_timeout(4_000)  # the cards build on w3
    skip = page.get_by_role("button", name=SKIP)
    await expect(skip).to_be_visible()
    await shot(page, f"{tag}-story-after-reload")
    await skip.click()
    await expect(page.get_by_role("button", name=CAMERA_BUTTON)).to_be_visible()
    await page.wait_for_timeout(1500)  # the ask fades in
    await shot(page, f"{tag}-camera-ask")
    await page.get_by_role("button", name=CAMERA_BUTTON).click()

    # The same face goes straight back in, as the same person, in the same village.
    await expect(page.locator(app)).to_be_visible(timeout=60_000)
    assert await state(page) == before, "signing back in changed the data"
    assert await page.evaluate("sessionStorage.getItem('asha-didi:greeted')") == "1"
    if hash:
        assert page.url.endswith(hash), page.url
    await shot(page, f"{tag}-back-in")
    print(f"{tag}: reload -> asleep -> story -> camera -> back in as the same {role}; village, role, user and faces unchanged")

    # Reloading again replays it again.
    await page.reload()
    await expect(page.locator(".intro-hint")).to_be_visible(timeout=30_000)
    assert await page.locator(".face--asleep").count() == 1
    assert await state(page) == before
    await context.close()


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="chrome", headless=bool(os.environ.get("HEADLESS")))
                await replay(browser, "asha", PHONE, "", "सुनीता", "asha", ".mic-button", "asha-390")
                await replay(browser, "anm", DESK, "#/anm", "सुशीला", "supervisor", ".supervisor-nav", "anm-1440")
                await browser.close()
        finally:
            server.kill()
    assert not errors, f"page errors: {errors}"
    print("OK replay")


asyncio.run(main())
