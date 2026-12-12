"""Voice navigation, the recap of a house opened by voice, and the orb step in the tour. Headed Chrome at 390.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/voice_nav_qa.py ../research/design/v2`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from engine_mode_qa import BASE, FAKE_RECOGNITION, PHONE, start_server
from orb_household_qa import finger

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "voice-nav").resolve()
ASHA = "localStorage.setItem('asha-didi:role', 'asha'); localStorage.setItem('asha-didi:lang', 'hi');"
SEEN = "localStorage.setItem('asha-didi:tour-seen', '1');"
# Counts the sound that really reaches the speaker from a streamed (Gemini) reply.
PLAYED = """
window.__played = 0;
window.__clips = [];
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function (...args) {
  return play.apply(this, args).then(() => { window.__clips.push(this.src); });
};
const start = AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start = function (...args) {
  window.__played += this.buffer?.duration ?? 0;
  return start.apply(this, args);
};
"""
RECAP_END = "आज क्या हुआ"


async def open_app(browser, name, errors, path="", script=SEEN):
    context = await browser.new_context(**PHONE, permissions=["microphone"])
    await context.add_init_script(ASHA + script)
    await context.add_init_script(FAKE_RECOGNITION)
    await context.add_init_script(PLAYED)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(f"{name}: {err}"))
    await page.goto(f"{BASE}/?demo={name}{path}")
    await page.wait_for_selector(".mic-button")
    await page.wait_for_timeout(800)
    return context, page, await context.new_cdp_session(page)


async def say(page, touch, *heard, button=".mic-button"):
    await page.evaluate("t => window.__fakeSpeech.push(...t)", list(heard))

    # Hold until she has been heard: the first orb of a page compiles its shader for a second or two.
    async def until_heard():
        for _ in range(150):  # the page forbids eval, so no wait_for_function
            if await page.evaluate("n => window.__fakeSpeech.length < n", len(heard)):
                break
            await page.wait_for_timeout(100)
        await page.wait_for_timeout(500)

    await finger(touch, page, button, 600, until_heard)


async def shot(page, name):
    await page.wait_for_timeout(1200)  # let the orb and the slips settle
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def expect_own_approvals(page):
    """An ASHA who asks for the supervisor lands on her own hisaab: nothing there approves a claim."""
    await expect(page.locator(".stat--focus")).to_contain_text("मंज़ूरी बाकी", timeout=15_000)
    assert page.url.endswith("#/hisaab"), page.url
    await expect(page.locator(".app--anm")).to_have_count(0)
    await expect(page.get_by_role("button", name="मंज़ूर करें")).to_have_count(0)


async def navigation(browser, errors):
    context, page, touch = await open_app(browser, "nav-hisaab", errors)
    await say(page, touch, "हिसाब दिखाओ")
    await expect(page.locator(".stage .slip--money").first).to_be_visible(timeout=15_000)
    await shot(page, "orb-hisaab-card")
    await page.locator(".stage-close").click()
    await expect(page).to_have_url(f"{BASE}/?demo=nav-hisaab#/hisaab")
    await context.close()

    context, page, touch = await open_app(browser, "nav-anm", errors)
    await say(page, touch, "supervisor wala dikhao")
    await expect(page.locator(".stage")).to_contain_text("मंज़ूरी बाकी", timeout=15_000)
    await shot(page, "orb-anm-card")
    await page.locator(".stage-close").click()
    await expect_own_approvals(page)
    await shot(page, "anm-landed")
    await context.close()

    # The supervisor's own sign-in is the only way to the approvals screen, and it has no mic to ask with.
    context = await browser.new_context(**PHONE)
    await context.add_init_script("localStorage.setItem('asha-didi:role', 'supervisor'); localStorage.setItem('asha-didi:lang', 'hi'); sessionStorage.setItem('asha-didi:greeted', '1');")
    page = await context.new_page()
    await page.goto(f"{BASE}/?demo=nav-sup")
    await expect(page.locator(".app--anm")).to_be_visible(timeout=20_000)
    await expect(page.locator(".mic-button")).to_have_count(0)
    await context.close()

    # Back returns to the screen before; home goes home.
    context, page, touch = await open_app(browser, "nav-back", errors)
    await page.locator('a[href="#/ghar/6"]').first.click()
    await expect(page.locator(".household-recap")).to_be_visible()
    await say(page, touch, "हिसाब दिखाओ")
    await expect(page).to_have_url(f"{BASE}/?demo=nav-back#/hisaab", timeout=15_000)
    await page.locator(".stage-close").click()
    await say(page, touch, "wapas jao")
    await expect(page).to_have_url(f"{BASE}/?demo=nav-back#/ghar/6", timeout=15_000)
    await expect(page.locator(".stage")).to_have_count(0)
    await say(page, touch, "home pe jao")
    await expect(page).to_have_url(f"{BASE}/?demo=nav-back#/", timeout=15_000)
    await context.close()
    print("OK navigation: hisaab card, supervisor stays on her own hisaab, settings, back, home")


async def recap_by_voice(browser, errors):
    """The reported bug: the house opened and Didi said nothing about her."""
    context, page, touch = await open_app(browser, "house-voice", errors, "&engine=gemini")
    spoken = []

    async def tts(route):
        text = json.loads(route.request.post_data)["text"]
        spoken.append(text)
        # four seconds of streamed PCM, the shape the Gemini voice answers with
        await route.fulfill(status=200, content_type="audio/pcm;rate=24000", body=b"\x00\x00" * 96_000)

    # Gemini mode records and uploads, so the words come back from the server's ears.
    heard = ["ममता देवी का घर खोलो"]

    async def stt(route):
        await route.fulfill(json={"transcript": heard.pop(0) if heard else ""})

    await page.route("**/api/tts", tts)
    await page.route("**/api/stt", stt)
    households = await page.evaluate("async () => (await (await fetch('/api/households' + location.search)).json())")
    mamta = next(h["id"] for h in households if h["name"] == "Mamta Devi")
    # A hold opens orb mode; she lets go, talks, and a tap on the orb ends her turn (the fake mic never falls silent).
    await finger(touch, page, ".mic-button", 800)
    await page.wait_for_timeout(1500)
    await finger(touch, page, ".stage-orb", 80)
    stage = page.locator(".stage")
    await expect(stage).to_contain_text("पिछली", timeout=20_000)
    await expect(stage.locator(".slip--danger")).to_be_visible()
    await expect(stage).to_contain_text("अगली जाँच")
    assert page.url.endswith(f"#/ghar/{mamta}"), page.url
    await shot(page, "orb-house-recap")
    assert any(RECAP_END in text for text in spoken), spoken
    assert await page.evaluate("window.__played") >= 3.9, "the recap audio never played"
    # Then she listens: the visit builds like any orb visit, and nothing was proposed before she spoke.
    await expect(stage.locator(".stage-footer .button--gold")).to_have_count(0)
    await expect(page.locator(".stage--listening")).to_be_visible(timeout=15_000)
    heard.append("BP 130/85, iron ki goli di")
    # Chrome's fake mic never counts as speech hands-free, so she holds the orb to say it.
    await finger(touch, page, ".stage-orb", 3000)
    await expect(stage).to_contain_text("130/85", timeout=30_000)
    await expect(stage).to_contain_text("ममता")
    await expect(stage.locator(".stage-footer .button--gold")).to_be_visible(timeout=20_000)
    await shot(page, "orb-house-visit")
    await context.close()
    print("OK voice-opened house: recap spoken, recap cards, then the visit")


async def offline_phrases(browser, errors):
    context, page, touch = await open_app(browser, "nav-local", errors, "&engine=local")
    await say(page, touch, "ललिता की रिपोर्ट दिखाओ")
    await expect(page).to_have_url(f"{BASE}/?demo=nav-local&engine=local#/ghar/6", timeout=15_000)
    await expect(page.locator(".offline-review, .readback")).to_have_count(0)
    await expect(page.locator(".stage")).to_have_count(0)
    await say(page, touch, "settings kholo")
    await expect(page.get_by_role("dialog", name="सेटिंग्स")).to_be_visible(timeout=15_000)
    await page.keyboard.press("Escape")
    await say(page, touch, "supervisor wala dikhao")
    await expect_own_approvals(page)
    await context.close()
    print("OK phone-only mode: report opens the house with no draft, settings, her approvals")


async def tour(browser, errors):
    context, page, _ = await open_app(browser, "tour-orb", errors, script="")
    card = page.locator(".tour-card")
    forward = page.locator(".tour-controls .button--gold")

    async def step(number):
        await expect(card.locator(".tour-step-number")).to_have_text(f"{number}/6")

    await expect(card).to_be_visible(timeout=15_000)
    await forward.click()
    await step(1)
    await forward.click()
    await step(2)
    await forward.click()
    await step(3)
    await expect(card.locator("h2")).to_contain_text("मैं सुनकर कार्ड भर दूँगी")
    await expect(page.locator(".tour-spotlight")).to_be_visible()
    await shot(page, "tour-orb-step")
    played = await page.evaluate("window.__clips")
    assert any(src.endswith("/audio/tour/orb-intro.mp3") for src in played), played  # the baked line, not a live voice
    await forward.click()
    await step(4)
    await page.locator(".tour-controls .button--outline", has_text="पीछे").click()
    await step(3)
    await forward.click()
    await step(4)
    await page.locator(".tour-example").click()
    await step(5)
    await page.locator('[data-tour="confirm"]').click(timeout=20_000)
    await step(6)
    await expect(forward).to_be_enabled(timeout=20_000)
    await forward.click()  # past the saved claim, back home
    await step(6)
    await page.locator('[data-tour="earnings"]').click(timeout=20_000)
    await expect(forward).to_be_enabled(timeout=20_000)
    await forward.click()
    await expect(card.locator(".tour-step-number")).to_have_count(0)
    await forward.click()
    await expect(page.locator("dialog.tour")).to_have_count(0)
    await context.close()
    print("OK tour: six steps, the orb step shown and said, practice, readback, earnings, finish")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="chrome", headless=False, args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required",
                ])
                for check in (navigation, recap_by_voice, offline_phrases, tour):
                    await check(browser, errors)
                await browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
