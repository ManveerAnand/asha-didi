"""Screenshots for the README (docs/screenshots/), on the same local keyless server and stubs as u3_shots.py.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with pillow
--with-requirements backend/requirements.txt python web/qa/readme_shots.py docs/screenshots`
"""
import asyncio
import tempfile

from playwright.async_api import async_playwright

from u3_shots import BASE, DESK, PHONE, close, errors, hold_mic, open_page, shot, start_server

ASHA = "localStorage.setItem('asha-didi:role','asha'); localStorage.setItem('asha-didi:tour-seen','1');"
SUPERVISOR = ("localStorage.setItem('asha-didi:role','supervisor'); localStorage.setItem('asha-didi:tour-seen','1');"
              "localStorage.setItem('asha-didi:user', JSON.stringify({name: 'Meena', role: 'supervisor'}));"
              "sessionStorage.setItem('asha-didi:greeted','1');")
VISIT = "Lalita, chaar mahine, BP 130 by 85, iron ki goli di, pairon mein sujan"
DANGER = "Neelam Devi, saat mahine, BP 150 by 100, khoon beh raha hai"


async def voice_visit(page, utterance, live=None, readback=None):
    await hold_mic(page, utterance)
    await page.wait_for_selector(".fact--warn > .fact-chip, .fact--done > .fact-chip", timeout=15_000)
    await page.wait_for_timeout(2200)
    if live:
        await shot(page, live)
    await page.mouse.up()
    await page.wait_for_selector(".live--card", timeout=20_000)
    await page.wait_for_timeout(2500)
    if readback:
        await shot(page, readback)


async def main():
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="chrome", headless=False, args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"])

                # phone: home, a visit spoken in orb mode, the read-back, saved
                context, page = await open_page(browser, PHONE, "/?demo=readme", ASHA)
                await page.wait_for_selector(".triage-card")
                await page.wait_for_timeout(2500)
                await shot(page, "home")
                await voice_visit(page, VISIT, live="orb-live", readback="readback")
                await page.locator(".stage-footer .button--gold").click()
                await page.wait_for_selector(".live--sealed", timeout=20_000)
                await page.wait_for_timeout(4000)
                if await page.locator(".stage").count():
                    await page.mouse.click(8, 420)
                await page.wait_for_selector(".stage", state="detached", timeout=15_000)
                await page.wait_for_timeout(2500)

                # a danger visit: the referral alert
                await voice_visit(page, DANGER)
                await page.locator(".stage-footer .button--gold").click()
                await page.wait_for_selector(".live--sealed", timeout=20_000)
                await page.wait_for_timeout(3500)
                await shot(page, "danger-alert")
                await close(context, page)

                context, page = await open_page(browser, PHONE, "/?demo=readme#/hisaab", ASHA)
                await page.wait_for_selector(".hisaab-hero")
                await page.wait_for_timeout(2000)
                await shot(page, "hisaab")
                await close(context, page)

                # desktop: the ASHA workspace and the supervisor board of the same sector
                context, page = await open_page(browser, DESK, "/?demo=readme", ASHA)
                await page.wait_for_selector(".desktop-focus h2")
                await page.wait_for_timeout(3000)
                await shot(page, "desktop-home")
                await close(context, page)
                context, page = await open_page(browser, DESK, "/?demo=readme#/anm", SUPERVISOR)
                await page.wait_for_selector(".anm-group", timeout=20_000)
                await page.wait_for_timeout(2500)
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(800)
                await shot(page, "supervisor")
                await close(context, page)
                await browser.close()
        finally:
            server.terminate()
            server.wait()
    assert not errors, errors


asyncio.run(main())
