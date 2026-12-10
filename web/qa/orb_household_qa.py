"""Orb mode stays open through a turn, headed Chrome at 390 with real touch long presses.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/orb_household_qa.py ../research/design/o`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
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

    # A short tap opens orb mode too, and listens hands-free.
    context, page, touch = await open_app(browser, "orb-tap", errors)
    await page.evaluate("t => window.__fakeSpeech.push(t)", VISIT)
    await finger(touch, page, ".mic-button", 100)
    await expect(page.locator(".stage")).to_be_visible()
    await page.wait_for_timeout(2500)
    await expect(page.locator(".stage-footer .button--gold")).to_be_visible()
    await shot(page, "5-orb-tap")
    await context.close()

    # A release just after the hold threshold, and a pointer the system takes away, both leave the orb up.
    context, page, touch = await open_app(browser, "orb-edges", errors)
    await finger(touch, page, ".mic-button", 380)
    await page.wait_for_timeout(1500)
    await expect(page.locator(".stage")).to_be_visible()
    await page.locator(".stage-close").click()
    await expect(page.locator(".stage")).to_have_count(0)
    box = await page.locator(".mic-button").bounding_box()
    await touch.send("Input.dispatchTouchEvent",
                     {"type": "touchStart", "touchPoints": [{"x": box["x"] + 40, "y": box["y"] + 40}]})
    await page.wait_for_timeout(600)
    await touch.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
    await page.wait_for_timeout(1500)
    await expect(page.locator(".stage")).to_be_visible()
    await context.close()
    print("OK orb mode: held turn, nothing heard, tap, short hold, cancelled touch")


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
                await browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
