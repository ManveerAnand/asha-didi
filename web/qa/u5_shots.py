"""U5 owner review in headed Chrome: the intro story, voice sign-up with spelling, and the tour's orb step.

Same server and stubs as u3_shots.py (stub recogniser "hears" window.__utter; /api/tts answers with a baked clip).
Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with pillow --with-requirements backend/requirements.txt python web/qa/u5_shots.py ../research/design/u5`
"""
import asyncio
import shutil
import tempfile
import time

from playwright.async_api import async_playwright

from u3_shots import (BASE, CAMERA, DESK, OUT, PHONE, ROOT, check_threads, check_transparent, close, errors, hold_mic,
                      open_page, shot, start_server)

# unlike the u3 stub, an open microphone hears words said after it opened
PATIENT = """
window.SpeechRecognition = window.webkitSpeechRecognition = class {
  start() {
    this.timers = [setTimeout(() => {
      this.onstart?.();
      this.poll = setInterval(() => {
        const words = (window.__utter || '').split(' ').filter(Boolean);
        if (!words.length) return;
        clearInterval(this.poll);
        window.__utter = '';
        this.onspeechstart?.();
        words.forEach((_, i) => this.timers.push(setTimeout(() => {
          const result = [{ transcript: words.slice(0, i + 1).join(' ') }];
          result.isFinal = i === words.length - 1;
          this.onresult?.({ results: [result] });
          if (result.isFinal) this.onspeechend?.();
        }, 900 + i * 350)));
      }, 100);
    }, 50)];
  }
  stop() { clearInterval(this.poll); this.timers?.forEach(clearTimeout); setTimeout(() => this.onend?.(), 30); }
  abort() { this.stop(); }
};
"""
PLAYED = """
window.__played = [];
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function () { window.__played.push(this.currentSrc || this.src); return play.call(this); };
"""
CHIPS = ".face .live .fact.is-born:not(.is-snapped) > .fact-chip"
CLIP = (ROOT / "web" / "public" / "audio" / "intro" / "w4.mp3").read_bytes()
tts = []


async def speech(route):
    tts.append(route.request.post_data_json["text"])
    await route.fulfill(body=CLIP, content_type="audio/mpeg")


async def intro(browser, options, size):
    context, page = await open_page(browser, options, f"/?demo=u5intro{size}", PLAYED, video=f"intro-{size}")
    await page.wait_for_selector(".face--asleep .orb canvas")
    await page.wait_for_timeout(2000)
    await shot(page, f"01-idle-{size}")
    await check_transparent(page, f"idle {size}")
    await page.mouse.click(options["viewport"]["width"] // 2, options["viewport"]["height"] - 40)
    woken = time.monotonic()

    async def at(seconds):
        await page.wait_for_timeout(max(0, (woken + seconds - time.monotonic()) * 1000))

    await at(2.6)
    await shot(page, f"02-wake-{size}")
    await check_transparent(page, f"wake {size}")
    await at(16.8)
    await shot(page, f"03-w3-chips-{size}")
    assert await page.locator(CHIPS).count() == 3, "name, month and BP should be chips by now"
    await check_threads(page, f"w3 {size}", CHIPS)
    await at(20.6)
    await shot(page, f"04-w4-card-{size}")
    await at(23.9)
    await shot(page, f"05-w5-danger-{size}")
    await at(26.2)
    await shot(page, f"06-w5-joined-{size}")
    await at(31.4)
    await shot(page, f"07-w6-finished-{size}")
    assert await page.locator(".live--sealed .fact.is-snapped").count() == 5, "the finished card has name, age, danger, BP, money"
    await at(35.4)
    await shot(page, f"08-camera-ask-{size}")
    played = [src.rsplit("/", 1)[-1] for src in await page.evaluate("window.__played")]
    assert played == [f"w{i}.mp3" for i in range(1, 8)], played
    await close(context, page, f"intro-{size}")


async def wake_by_voice(browser):
    context, page = await open_page(browser, PHONE, "/?demo=u5voice", "window.__utter = 'didi';" + PATIENT)
    await page.wait_for_selector(".face:not(.face--asleep) .intro-line", timeout=15_000)
    print("woken by voice")
    await context.close()


async def say(page, words):
    await page.evaluate("words => { window.__utter = words; }", words)


async def signup(browser, options, size, spelling, role_words, role):
    context, page = await open_page(browser, options, f"/?demo=u5new{size}", CAMERA + PLAYED + PATIENT, video=f"signup-{size}")
    await page.route("**/api/tts", speech)
    await page.wait_for_selector(".face-orb")
    ask = page.locator(".face .button--gold")
    while not await ask.is_visible():
        await page.mouse.click(options["viewport"]["width"] // 2, options["viewport"]["height"] - 40)
        await page.wait_for_timeout(250)
    await say(page, "mera naam Manvir")
    await ask.click()
    await page.wait_for_selector(".face-oval--new", state="attached", timeout=30_000)
    await page.wait_for_selector(".face-heard", timeout=15_000)
    assert await page.locator("[data-role]").count() == 0, "role asked together with the name"
    await page.wait_for_timeout(600)
    await shot(page, f"09-name-{size}")
    await page.get_by_text("Manvir", exact=True).wait_for(timeout=15_000)
    await say(page, spelling)
    await page.get_by_text("Manveer", exact=True).wait_for(timeout=30_000)
    await page.wait_for_timeout(900)
    await shot(page, f"10-spelling-{size}")
    await say(page, role_words)
    await page.wait_for_selector(".face-heard", timeout=15_000)
    await page.wait_for_timeout(900)
    await shot(page, f"11-role-by-voice-{size}")
    await page.wait_for_selector(".face-result", timeout=20_000)
    await page.wait_for_timeout(1000)
    await shot(page, f"12-greeting-{size}")
    expected = f"नमस्ते Manveer {'दीदी' if role == 'asha' else 'जी'}!"
    assert expected in tts, f"greeting never fetched: {tts}"
    assert any(src.startswith("blob:") for src in await page.evaluate("window.__played")), "greeting never played"
    print(f"  greeting spoken ({size}):", expected.encode("unicode_escape").decode())
    return context, page


async def tour(context, page, size):
    await page.wait_for_selector("dialog.tour", timeout=15_000)
    await page.locator(".tour-controls .button--gold").click()
    for step in (1, 2, 3):  # 3 is the orb step
        await page.wait_for_selector(f".tour-step-number:has-text('{step}/')", timeout=20_000)
        await page.locator(".tour-controls .button--gold:enabled").click()
    await page.wait_for_selector(".tour-step-number:has-text('4/')")
    await page.wait_for_selector(".tour-say", state="attached", timeout=15_000)
    line = await page.locator(".tour-say").inner_text()
    name = line.split("‘")[1].split(" ")[0]
    await page.wait_for_timeout(800)
    await shot(page, f"13-tour-mic-{size}")
    await hold_mic(page, f"{name} ke yahan gayi BP check kiya")
    await page.wait_for_timeout(1000)
    await shot(page, f"14-tour-orb-say-{size}")
    await page.wait_for_selector(".stage .fact.is-born > .fact-chip", timeout=15_000)
    await page.wait_for_timeout(2600)
    await shot(page, f"15-tour-orb-chips-{size}")
    await page.mouse.up()
    await say(page, "")
    await page.wait_for_selector(".stage .live--card", timeout=20_000)
    await say(page, "haan didi")
    await page.wait_for_timeout(1500)
    await shot(page, f"16-tour-readback-{size}")
    # her yes is heard by itself once the readback has been spoken
    await page.wait_for_selector(".stage .live--sealed", timeout=40_000)
    await page.wait_for_timeout(1300)
    await shot(page, f"17-tour-saved-{size}")
    await page.wait_for_selector(".stage", state="detached", timeout=30_000)
    await page.wait_for_selector(".tour-step-number:has-text('6/')")
    await page.wait_for_timeout(1500)
    await shot(page, f"18-tour-back-to-mic-{size}")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="chrome", headless=False, args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
                await wake_by_voice(browser)
                await intro(browser, PHONE, 390)
                await intro(browser, DESK, 1440)
                context, page = await signup(browser, PHONE, 390, "M A N V E E R", "main aasha hoon", "asha")
                await tour(context, page, 390)
                await close(context, page, "signup-390")
                context, page = await signup(browser, DESK, 1440, "एम ए एन वी डबल ई आर", "haan ji", "supervisor")
                await page.wait_for_selector(".supervisor-nav", timeout=15_000)
                await close(context, page, "signup-1440")
                # the same tour orb step on a PC
                context, page = await open_page(browser, DESK, "/?demo=u5tour", "localStorage.setItem('asha-didi:role','asha');" + PATIENT, video="tour-1440")
                await tour(context, page, 1440)
                await close(context, page, "tour-1440")
                await browser.close()
        finally:
            server.terminate()
            server.wait()
    shutil.rmtree(OUT / "_video", ignore_errors=True)
    assert not errors, f"page errors: {errors}"
    print("done")


if __name__ == "__main__":
    asyncio.run(main())
