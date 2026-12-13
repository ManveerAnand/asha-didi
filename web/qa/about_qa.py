"""Before sign-in a new device sleeps and, once woken, tells the story with a Skip control; a device that knows someone only
wakes, greets once, listens, rests or goes to the camera. In the app she answers about herself as a
story of cards (one sentence, one card), with the state line, the speaker and mic toggles, and no replay on unmute.

Runs the first-open intro and the app (signed in as an ASHA) with a hand-driven Web Speech recogniser and instant fake
clips, so it checks which clip she plays rather than how it sounds. Screenshots at 390 px.

Run from asha-didi/ (after `npm run build` in web/): `../qa/.venv/Scripts/python.exe web/qa/about_qa.py <screenshot dir>`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright, expect

from free_port import free_port
ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "web" / "qa" / "about")
PORT = free_port()
BASE = f"http://localhost:{PORT}"
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
FAKE = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"]



def start_server(temp):
    """Its own uvicorn (all keys unset, throwaway DB) serving web/dist."""
    env = {**os.environ, "STATIC_DIR": str(ROOT / "web" / "dist"), "DB_DIR": temp, "ANM_PIN": "", "INDICF5_URL": "http://127.0.0.1:9",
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


# A recogniser the test drives: `live` = started and not yet stopped. __say(text) answers the one that is listening.
RECOGNISER = """
window.__recs = [];
class Rec {
  constructor() { this.live = false; window.__recs.push(this); }
  start() { this.live = true; setTimeout(() => this.live && this.onstart && this.onstart(), 10); }
  stop() { if (this.live) { this.live = false; setTimeout(() => this.onend && this.onend(), 10); } }
  abort() { this.live = false; }
}
window.webkitSpeechRecognition = window.SpeechRecognition = Rec;
window.__listening = () => window.__recs.some((r) => r.live);
window.__quiet = () => {  // nobody said anything
  const r = window.__recs.filter((x) => x.live).pop();
  r.live = false; r.onerror && r.onerror({ error: 'no-speech' }); r.onend && r.onend();
};
window.__say = (text) => {
  const r = window.__recs.filter((x) => x.live).pop();
  r.onspeechstart && r.onspeechstart();
  r.onresult({ results: Object.assign([Object.assign([{ transcript: text }], { isFinal: true })], { length: 1 }) });
  setTimeout(() => { r.live = false; r.onspeechend && r.onspeechend(); r.onend && r.onend(); }, 30);
};
"""
# Clips end at once (the story's four seconds each), and the ones she plays are listed by name.
CLIPS = """
window.__clips = [];
HTMLMediaElement.prototype.play = function () {
  const name = this.src.split('/').pop().replace('.mp3', '');
  window.__clips.push(name);
  setTimeout(() => this.onended && this.onended(), /^w\\d$/.test(name) ? 4000 : 250);
  return Promise.resolve();
};
HTMLMediaElement.prototype.pause = function () { setTimeout(() => this.onpause && this.onpause(), 0); };
"""
HI = "localStorage.setItem('asha-didi:lang', 'hi');"  # no tour-seen: that marks an old install, which skips the intro
ASHA = "localStorage.setItem('asha-didi:role', 'asha'); localStorage.setItem('asha-didi:tour-seen', '1');"
# a device that has signed someone in: it gets the greeting, not the story
KNOWN = HI + "localStorage.setItem('asha-didi:role', 'asha'); localStorage.setItem('asha-didi:user', JSON.stringify({ name: 'सुनीता', role: 'asha' }));"
MUTE = "माइक बंद करें"
SOUND = "आवाज़ बंद करें"
UNSOUND = "आवाज़ चालू करें"


async def open_page(browser, errors, demo, script=HI):
    context = await browser.new_context(**PHONE, permissions=["microphone"])
    for init in (script, RECOGNISER, CLIPS):
        await context.add_init_script(init)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(f"{demo}: {err}"))
    await page.goto(f"{BASE}/?demo={demo}")
    return context, page


async def hear(page, text):
    """She is listening: say it. (A second of waiting for the recogniser to open is allowed.)"""
    for _ in range(100):
        if await page.evaluate("window.__listening()"):
            break
        await page.wait_for_timeout(100)
    else:
        raise AssertionError(f"she never listened for: {text}")
    await page.evaluate("text => window.__say(text)", text)


async def listening(page):
    for _ in range(100):
        if await page.evaluate("window.__listening()"):
            return
        await page.wait_for_timeout(100)
    raise AssertionError("she never listened")


async def clips(page):
    return await page.evaluate("window.__clips")


async def played(page, prefix, after=0):
    for _ in range(100):
        got = [name for name in (await clips(page))[after:] if name.startswith(prefix)]
        if got:
            return got[0]
        await page.wait_for_timeout(100)
    raise AssertionError(f"no {prefix} clip after {after}: {await clips(page)}")


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def intro(browser, errors):
    context, page = await open_page(browser, errors, "about-intro", KNOWN)
    await expect(page.locator(".face--asleep")).to_be_visible()
    await expect(page.get_by_role("button", name="कैमरा चालू करें")).to_be_visible()
    await expect(page.locator(".intro-hint")).to_have_text("गोले को छुइए, या बोलिए नमस्ते दीदी")
    await shot(page, "intro-asleep")
    await page.wait_for_timeout(2500)
    assert await clips(page) == [] and await page.locator(".intro-line").count() == 0, "she spoke by herself"

    # her name wakes her: one greeting, then she listens
    await hear(page, "Namaste Didi")
    greet = await played(page, "greet-")
    await expect(page.locator(".face--awake")).to_be_visible()
    await expect(page.locator(".intro-line")).to_be_visible()
    await hear(page, "")  # she is listening now
    await page.wait_for_timeout(400)
    assert [n for n in await clips(page) if n.startswith("greet-")] == [greet], "more than one greeting"
    await shot(page, "intro-awake")

    # nothing about herself before the face: a plain "cannot say yet, let me know you first", never a card or a story
    for ask in ("aap par bharosa kyun karein", "thank you for your help Asha Didi"):
        before = len(await clips(page))
        await hear(page, ask)
        await played(page, "no-answer", before)
        assert not [n for n in (await clips(page))[before:] if n.startswith(("about-", "w", "thanks-"))], ask
    assert await page.locator(".about-slip, .intro-card, .gcard").count() == 0

    # rest: silence, nothing played
    before = len(await clips(page))
    await hear(page, "Didi ab so jao")
    await expect(page.locator(".face--asleep")).to_be_visible()
    await page.wait_for_timeout(500)
    assert len(await clips(page)) == before, "she said something while going to rest"

    # her name with a start: straight to the camera, no greeting
    before = len(await clips(page))
    await hear(page, "Hello Asha Didi, today we present you to the panelists. Shall we begin?")
    await expect(page.locator(".intro-line")).to_have_count(0, timeout=5_000)
    await expect(page.locator(".face-oval, .face h1").first).to_be_visible()
    assert not [n for n in (await clips(page))[before:] if n.startswith("greet-")], "greeted before the camera"
    await context.close()

    # a short "chaliye shuru karein" after the greeting goes to the camera too
    context, page = await open_page(browser, errors, "about-intro-start", KNOWN)
    await page.locator(".intro-hint").click()
    await played(page, "greet-")
    await hear(page, "chaliye shuru karein")
    await expect(page.locator(".intro-line")).to_have_count(0, timeout=5_000)
    await context.close()

    # asked to show what she does, she tells the story (on a device that knows someone too), then the camera ask
    for ask in ("Didi, dikhao aap kya karti ho", "aap kya karti ho", "apne baare mein batao", "demo dikhao", "kaise kaam karti ho",
                "show me what you can do", "what do you do", "दिखाओ आप क्या करती हो", "अपने बारे में बताओ"):
        context, page = await open_page(browser, errors, "about-intro-show", KNOWN)
        await page.locator(".intro-hint").click()
        await played(page, "greet-")
        await hear(page, ask)
        await played(page, "w1")
        await expect(page.get_by_role("button", name="कहानी छोड़ें और कैमरे पर जाएँ")).to_be_visible()
        assert not await page.evaluate("window.__listening()"), f"she listened during the story: {ask}"
        await page.get_by_role("button", name="कहानी छोड़ें और कैमरे पर जाएँ").click()
        await expect(page.get_by_role("button", name="कैमरा चालू करें")).to_be_visible()
        await context.close()

    # asleep, the ask comes in the same breath as her name: the story at once, no greeting
    for ask in ("Namaste Didi, apne baare mein batao", "दीदी, दिखाओ आप क्या करती हो"):
        context, page = await open_page(browser, errors, "about-intro-show-wake", KNOWN)
        await hear(page, ask)
        await played(page, "w1")
        assert not [n for n in await clips(page) if n.startswith("greet-")], f"greeted before the story: {ask}"
        await context.close()


async def story(browser, errors):
    """A device that has never signed anyone in: asleep with the wake hint and no camera button; a tap tells the story
    (w1, w2, ...) with Skip on screen, and Skip ends it at the camera ask. No greeting and no listening before the face."""
    context, page = await open_page(browser, errors, "about-story")
    await expect(page.locator(".face--asleep")).to_be_visible()
    await expect(page.locator(".intro-hint")).to_have_text("गोले को छुइए, या बोलिए नमस्ते दीदी")
    assert await page.locator(".face .button--gold, .intro-skip").count() == 0, "a way past the story while asleep"
    await page.wait_for_timeout(2500)
    assert await clips(page) == [], "she spoke by herself"
    await page.locator(".intro-hint").click()
    await played(page, "w1")
    skip = page.get_by_role("button", name="कहानी छोड़ें और कैमरे पर जाएँ")
    await expect(skip).to_be_visible()
    await played(page, "w2")
    await expect(skip).to_be_visible()
    assert not [n for n in await clips(page) if n.startswith(("greet-", "wake-"))], "the greeting played before the story"
    assert not await page.evaluate("window.__listening()"), "she listened during the story"
    await shot(page, "story-asleep-to-w2")
    await skip.click()
    await played(page, "w7")
    await expect(page.get_by_role("button", name="कैमरा चालू करें")).to_be_visible()
    assert await page.locator(".intro-skip").count() == 0
    await shot(page, "story-end")
    await context.close()


async def silence(browser, errors):
    """Two silences in a row and she rests, without a word."""
    context, page = await open_page(browser, errors, "about-quiet", KNOWN)
    await page.locator(".intro-hint").click()
    await played(page, "greet-")
    for _ in range(2):
        await listening(page)
        await page.evaluate("window.__quiet()")
    await expect(page.locator(".face--asleep")).to_be_visible(timeout=10_000)
    assert len(await clips(page)) == 1, await clips(page)
    # in Devanagari too: her name with a question is just the one greeting, not an answer about herself
    await hear(page, "हेलो आशा दीदी, आप कौन हैं")
    await played(page, "greet-", 1)
    assert not [n for n in await clips(page) if n.startswith("about-")], "she presented herself before sign-in"
    await context.close()


async def app(browser, errors):
    context, page = await open_page(browser, errors, "about-app", HI + ASHA)
    await page.locator(".mic-button").wait_for()
    await page.wait_for_timeout(800)

    # an answer about herself opens orb mode as a story: one card per spoken sentence, dealt in, the last one on top
    await page.locator(".mic-button").click()
    await hear(page, "aap par bharosa kyun karein")
    await expect(page.locator(".stage .gcard--beat").first).to_be_attached(timeout=15_000)
    count = await page.locator(".stage .gcard--beat").count()
    assert count >= 2, count
    await page.wait_for_timeout(300)
    await shot(page, "app-about-card")
    await page.wait_for_timeout(3500)  # she listens again by now: the stack must stay, the last card in front
    assert await page.locator(".stage .gcard--beat").count() == count, "the cards went when she started listening"
    await expect(page.locator(".stage .gcard--beat").nth(count - 1)).to_have_class(re.compile("is-front"))
    await expect(page.locator(".stage-state")).to_have_text(re.compile("सुन रही हूँ|बोलिए"))
    await shot(page, "app-about-settled")

    # the speaker toggle: off and on again does not make her say the reply again
    sound = page.get_by_role("button", name=SOUND)
    spoken = await clips(page)
    await sound.click()
    await expect(page.locator(".stage-toggle.is-off").first).to_be_visible()
    await shot(page, "app-speaker-muted")
    await page.get_by_role("button", name=UNSOUND).click()
    await page.wait_for_timeout(1200)
    assert await clips(page) == spoken, "unmuting played the reply again"
    assert await page.locator(".stage .gcard--beat").count() == count

    # mute: no more listening; the state is clear
    mute = page.locator(".stage-mic")
    await expect(mute).to_have_accessible_name(MUTE)
    await mute.click()
    await expect(mute).to_have_class(re.compile("is-off"))
    await expect(page.locator(".stage-muted")).to_be_visible()
    await page.wait_for_timeout(1500)
    assert not await page.evaluate("window.__listening()"), "she kept listening while muted"
    await shot(page, "app-muted")
    await page.get_by_role("button", name="माइक चालू करें").click()
    await expect(page.locator(".stage-mic")).not_to_have_class(re.compile("is-off"))

    # rest: stage closes, the sleeping orb stays; her name wakes her with a short yes and she listens again
    await hear(page, "Didi ab so jao")
    await expect(page.locator(".face--sleeping")).to_be_visible(timeout=15_000)
    await expect(page.locator(".stage")).to_have_count(0)
    before = len(await clips(page))
    await page.wait_for_timeout(500)
    assert len(await clips(page)) == before, "she said something while going to rest"
    await page.wait_for_timeout(800)  # the orb settles
    await shot(page, "app-asleep")
    await hear(page, "Didi")
    await played(page, "wake-", before)
    await expect(page.locator(".face--sleeping")).to_have_count(0)
    for _ in range(50):
        if await page.evaluate("window.__listening()"):
            break
        await page.wait_for_timeout(100)
    else:
        raise AssertionError("she did not listen after waking")

    await context.close()


async def local(browser, errors):
    """No server at all (local-only mode): the phone answers from its own copy, with the card and a baked clip."""
    context, page = await open_page(browser, errors, "about-local&engine=local", HI + ASHA)
    await page.locator(".mic-button").wait_for()
    await page.wait_for_timeout(800)
    await page.get_by_role("button", name="लिखिए").click()
    await page.get_by_role("textbox").fill("aap par bharosa kyun karein")
    await page.locator("form button[type=submit]").click()
    await played(page, "about-reliable-")
    await page.wait_for_timeout(1500)  # she listens again by now: the card must stay
    await expect(page.locator(".stage .gcard--beat").first).to_be_attached(timeout=15_000)
    assert await page.locator(".stage .gcard--beat").count() >= 2
    await shot(page, "app-about-offline")
    await context.close()


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(args=FAKE)
                await intro(browser, errors)
                await story(browser, errors)
                await silence(browser, errors)
                await app(browser, errors)
                await local(browser, errors)
                await browser.close()
            assert not errors, f"page errors: {errors}"
            print("OK about: new-device story with Skip, known-device intro (greeting, rest, camera), app story cards, state line, speaker/mic toggles, no replay on unmute")
        finally:
            server.terminate()
            server.wait()


asyncio.run(main())
