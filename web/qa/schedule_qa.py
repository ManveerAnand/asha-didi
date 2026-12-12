"""Household schedule strip at 390 px: a newborn house and a pregnant house, chips, today's checklist, a done chip's record.

Run from asha-didi/: `cd web && npm run build && cd .. && ../qa/.venv/Scripts/python.exe web/qa/schedule_qa.py <out dir>`
Starts its own uvicorn (keys unset, throwaway seeded DB) serving web/dist. Seed: houses 11-14 are newborns with their
visits on schedule, houses 7-10 are pregnant with ANC visits.
"""
import asyncio
import json
import sys
import tempfile
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

from engine_mode_qa import BASE, PHONE, start_server

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "schedule").resolve()
SEEN = "try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hinglish'); } catch {}"


def api(path):
    return json.load(urllib.request.urlopen(f"{BASE}/api{path}", timeout=5))


async def check_house(browser, household_id, name, errors):
    detail = api(f"/households/{household_id}")
    entries = detail["schedule"]
    assert entries, f"{name}: no schedule"
    context = await browser.new_context(**PHONE)
    await context.add_init_script(SEEN)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    await page.goto(f"{BASE}/#/ghar/{household_id}")
    await page.wait_for_selector(".schedule-chip")
    chips = page.locator(".schedule-chip")
    assert await chips.count() == len(entries)
    for index in range(await chips.count()):
        box = await chips.nth(index).bounding_box()
        assert box["height"] >= 44 and box["width"] >= 44, (name, index, box)
        assert await chips.nth(index).get_attribute("aria-label")
    # The strip scrolls sideways inside the card; the page itself must not.
    assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{name}: page scrolls sideways"
    await page.screenshot(path=OUT / f"{name}-strip-390.png")
    # Today's chip is scrolled into view; if no chip is due, the first upcoming one shows its checklist.
    today = page.locator(".schedule-chip--due_today, .schedule-chip--upcoming")
    await today.first.click()
    await page.wait_for_selector(".schedule-items li")
    await page.screenshot(path=OUT / f"{name}-checklist-390.png")
    done = page.locator(".schedule-chip--done")
    if await done.count():
        await done.first.click()
        await page.wait_for_selector(".schedule-panel p")
        await page.screenshot(path=OUT / f"{name}-done-390.png")
    await context.close()


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        errors = []
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                for household_id, name in ((13, "newborn"), (14, "newborn-late"), (11, "newborn-young"), (7, "pregnant"), (9, "pregnant-b")):
                    await check_house(browser, household_id, name, errors)
                await browser.close()
        finally:
            server.kill()
        assert not errors, errors
    print("schedule QA ok:", OUT)


asyncio.run(main())
