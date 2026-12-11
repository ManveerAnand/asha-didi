"""Orb mode stays open through a turn, and an opened house gets a recap before anything is written.

Headed Chrome at 390 with real touch long presses.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/orb_household_qa.py ../research/design/o`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from engine_mode_qa import BASE, FAKE_RECOGNITION, PHONE, start_server

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "orb-household").resolve()
SEEN = "try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi'); } catch {}"
VISIT = "Lalita, chaar mahine, BP 130/85, iron ki goli di"


async def open_app(browser, name, errors):
    context = await browser.new_context(**PHONE, permissions=["microphone"], record_video_dir=str(OUT),
                                        record_video_size={"width": 390, "height": 844})
    await context.add_init_script(SEEN)
    await context.add_init_script(FAKE_RECOGNITION)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    await page.goto(f"{BASE}/?demo={name}")
    await page.wait_for_selector(".mic-button")
    await page.wait_for_timeout(800)
    touch = await context.new_cdp_session(page)
    return context, page, touch


async def finger(touch, page, selector, ms, during=None):
    """A real touch: Chrome raises its own long press, contextmenu and tap from it."""
    box = await page.locator(selector).bounding_box()
    point = {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2}
    await touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
    await page.wait_for_timeout(ms)
    if during:
        await during()
    await touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def finish(context, page, name):
    video = page.video
    await context.close()
    await video.save_as(str(OUT / f"{name}.webm"))
    await video.delete()


async def drop(context, page):
    """Close a run whose video is not worth keeping."""
    video = page.video
    await context.close()
    await video.delete()


async def orb_checks(browser, errors):
    # A held press, a full turn, saved.
    context, page, touch = await open_app(browser, "orb-hold", errors)
    await page.evaluate("t => window.__fakeSpeech.push(t, 'haan likh do')", VISIT)
    stage = page.locator(".stage")

    async def held():
        await expect(stage).to_be_visible()
        await shot(page, "1-orb-held")

    await finger(touch, page, ".mic-button", 2000, held)
    await page.wait_for_timeout(1500)
    await expect(stage).to_be_visible()
    await shot(page, "2-orb-reply")
    await page.wait_for_timeout(9000)  # past the 8 s rule: a draft is something to show
    await expect(stage).to_be_visible()
    await page.locator(".stage-footer .button--gold").click()
    await expect(stage.locator(".live--sealed, .slip--money").first).to_be_visible(timeout=20_000)
    await shot(page, "3-orb-saved")
    await finish(context, page, "orb-full-turn")

    # Nothing heard: the orb stays and Didi says so, then leaves after about 8 s.
    context, page, touch = await open_app(browser, "orb-miss", errors)
    stage = page.locator(".stage")
    await finger(touch, page, ".mic-button", 1500)
    await expect(stage).to_contain_text("सुनाई नहीं दिया", timeout=5_000)
    await page.wait_for_timeout(5000)
    await expect(stage).to_be_visible()
    await shot(page, "4-orb-not-heard")
    await expect(stage).to_have_count(0, timeout=10_000)
    await finish(context, page, "orb-not-heard")

    # A tap listens right here on the screen: no orb. Only a hold opens orb mode.
    context, page, touch = await open_app(browser, "orb-tap", errors)
    await page.evaluate("t => window.__fakeSpeech.push(t)", VISIT)
    await finger(touch, page, ".mic-button", 100)
    await page.wait_for_timeout(2500)
    await expect(page.locator(".stage")).to_have_count(0)
    await expect(page.locator(".readback")).to_contain_text("130/85", timeout=15_000)
    await shot(page, "5-tap-in-place")
    await drop(context, page)

    # A release just after the hold threshold is a tap too: the orb that rose for the hold goes away again.
    context, page, touch = await open_app(browser, "orb-edges", errors)
    await finger(touch, page, ".mic-button", 380)
    await page.wait_for_timeout(1500)
    await expect(page.locator(".stage")).to_have_count(0)
    await drop(context, page)
    # A long hold that the system takes away still ends like a release, and the orb stays up.
    context, page, touch = await open_app(browser, "orb-cancel", errors)
    box = await page.locator(".mic-button").bounding_box()
    await touch.send("Input.dispatchTouchEvent",
                     {"type": "touchStart", "touchPoints": [{"x": box["x"] + 40, "y": box["y"] + 40}]})
    await page.wait_for_timeout(1500)
    await touch.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
    await page.wait_for_timeout(1500)
    await expect(page.locator(".stage")).to_be_visible()
    await drop(context, page)
    print("OK orb mode: held turn, nothing heard, tap in place, short hold is a tap, cancelled long hold")


async def household_checks(browser, errors):
    # The recap goes through /api/tts (Gemini mode asks the server for every line). Mic blocked: only the speaking is checked.
    context, page, touch = await open_app(browser, "house-tts", errors)
    await context.add_init_script(
        "navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('no', 'NotAllowedError'));")
    calls = []
    page.on("request", lambda r: calls.append((r.url.split("/api/")[1], r.post_data or "")) if "/api/" in r.url else None)
    await page.goto(f"{BASE}/?demo=house-tts&engine=gemini#/ghar/6")
    await expect(page.locator(".household-recap")).to_be_visible()
    await page.wait_for_timeout(3000)
    assert any(path == "tts" and "क्या हुआ" in json.loads(body)["text"] for path, body in calls), calls
    assert not [path for path, _ in calls if path.startswith("converse")], "drafted before she spoke"
    await drop(context, page)

    # Opening a house and staying silent writes nothing; the button opens the mic, not the register's month.
    context, page, touch = await open_app(browser, "house-quiet", errors)
    calls = []
    page.on("request", lambda r: calls.append(r.url) if "/api/converse" in r.url else None)
    await page.locator('a[href="#/ghar/6"]').first.click()
    await expect(page.locator(".household-recap")).to_be_visible()
    await page.wait_for_timeout(700)
    await shot(page, "6-house-recap")
    await page.wait_for_timeout(9000)
    assert not calls, "drafted before she spoke"
    await expect(page.locator(".readback, .stage")).to_have_count(0)
    await page.evaluate("t => window.__fakeSpeech.push(t)", "BP 130/85, iron ki goli di")
    # The button is a tap: she is heard right here, on the house screen, without the orb.
    await page.locator(".household-start").click()
    await expect(page.locator(".readback")).to_contain_text("130/85", timeout=10_000)
    await expect(page.locator(".readback")).to_contain_text("ललिता")
    await expect(page.locator(".stage")).to_have_count(0)
    await page.wait_for_timeout(1200)
    await shot(page, "7-house-after-button")
    await finish(context, page, "household-recap")

    # She just talks after the recap: the words land on the opened house.
    context, page, touch = await open_app(browser, "house-talk", errors)
    await page.evaluate("t => window.__fakeSpeech.push(t)", "BP 130/85, iron ki goli di")
    await page.locator('a[href="#/ghar/6"]').first.click()
    await expect(page.locator(".readback h2")).to_have_text("ललिता देवी", timeout=20_000)
    await shot(page, "8-house-spoken-draft")
    await drop(context, page)

    # Opened by voice from orb mode: the same recap, then her next words are that house's visit.
    context, page, touch = await open_app(browser, "house-voice", errors)
    await page.evaluate("t => window.__fakeSpeech.push(...t)", ["ललिता देवी का घर खोलो", "BP 130/85, iron ki goli di"])
    await finger(touch, page, ".mic-button", 1500)
    await expect(page.locator(".stage")).to_contain_text("130/85", timeout=30_000)
    await expect(page.locator(".stage")).to_contain_text("ललिता")
    assert page.url.endswith("#/ghar/6") or await page.locator(".readback h2").count(), page.url
    await drop(context, page)

    # A danger sign is said first and shown on the recap.
    context, page, touch = await open_app(browser, "house-danger", errors)
    await page.locator('button[aria-label="लिखकर बताइए"], .voice-side').first.click()
    await page.locator("#visit-text").fill("Lalita Devi, khoon aa raha hai")
    await page.locator(".transcript-form button[type='submit']").click()
    await page.locator('[data-tour="confirm"]').click()
    await expect(page.locator(".result-card")).to_be_visible(timeout=15_000)
    async with page.expect_response("**/api/households/6/recap") as recap:
        await page.evaluate("location.hash = '#/ghar/6'")
    speech = (await (await recap.value).json())["reply"]["speech"]
    assert speech.startswith("ध्यान दीजिए") and "खून" in speech, speech
    await expect(page.locator(".household-alert")).to_be_visible()
    await page.wait_for_timeout(1500)
    await page.set_viewport_size({"width": 390, "height": 1400})  # tall: the dock must not cover the recap
    await shot(page, "9-house-danger-recap")
    await drop(context, page)
    print("OK household: recap first, silent listen, button and speech draft for that house, danger first")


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
                await orb_checks(browser, errors)
                await household_checks(browser, errors)
                await browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
