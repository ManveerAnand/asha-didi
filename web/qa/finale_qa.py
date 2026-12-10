"""Two isolated demo villages, a shared ?demo link and Naya demo, against its own uvicorn (keys unset, throwaway DB, free port) serving web/dist."""
import asyncio
import sys
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright

from noise_qa import BASE, start_server

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent / "finale")
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}


async def new_page(browser, path="/", **options):
    context = await browser.new_context(**PHONE, **options)
    await context.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi') } catch {}")
    page = await context.new_page()
    await page.goto(BASE + path)
    await page.wait_for_selector(".brand")
    await page.wait_for_timeout(800)
    return page


async def earned(page):
    return await page.evaluate("""async () => {
        const ws = new URLSearchParams(location.search).get('demo') || document.cookie.match(/asha_ws=([^;]*)/)[1];
        const r = await fetch('/api/hisaab', {headers: {'X-Demo-Workspace': ws}});
        return (await r.json()).earned;
    }""")


async def type_turn(page, text):
    await page.get_by_role("button", name="अपनी बात लिखिए").click()
    await page.fill("#visit-text", text)
    await page.get_by_role("button", name="जानकारी देखें").click()
    await page.wait_for_timeout(2500)


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        a, b = await new_page(browser), await new_page(browser)
        base = await earned(a)
        assert await earned(b) == base
        await type_turn(a, "Lalita, chaar mahine, BP check kiya, iron ki goli di")
        await a.screenshot(path=OUT / "finale-draft-390.png")
        await a.get_by_role("button", name="हाँ, लिख दीजिए").click()
        await a.wait_for_timeout(2500)
        await a.screenshot(path=OUT / "finale-open-question-390.png")
        # One short confirmation, then quiet: no follow-up question and no quick-reply card.
        assert await a.locator(".result-card").count() == 1
        assert await a.locator(".quick-reply").count() == 0
        assert await earned(a) == base + 300, (await earned(a), base)
        assert await earned(b) == base, "village B saw village A's visit"
        await b.reload()
        await b.wait_for_timeout(1000)
        await b.screenshot(path=OUT / "finale-village-b-390.png")
        await a.goto(BASE + "/#/hisaab")
        await a.wait_for_timeout(1500)
        await a.screenshot(path=OUT / "finale-village-a-hisaab-390.png")

        j1, j2 = await new_page(browser, "/?demo=Jury-1"), await new_page(browser, "/?demo=jury-1")
        await type_turn(j1, "Lalita, chaar mahine, BP check kiya, iron ki goli di")
        await j1.get_by_role("button", name="हाँ, लिख दीजिए").click()
        await j1.wait_for_timeout(2500)
        assert await earned(j2) == base + 300, "shared ?demo link not shared"
        assert await earned(b) == base

        await a.goto(BASE + "/")
        await a.wait_for_timeout(1000)
        await a.get_by_role("button", name="सेटिंग्स और भाषा").click()
        await a.wait_for_timeout(300)
        await a.get_by_role("button", name="नया अभ्यास").click()
        await a.wait_for_timeout(300)
        await a.screenshot(path=OUT / "finale-naya-demo-confirm-390.png")
        async with a.expect_navigation():
            await a.get_by_role("button", name="हाँ, फिर से शुरू करें").click()
        await a.wait_for_timeout(1200)
        assert await earned(a) == base, "reset did not re-seed"
        assert await earned(j2) == base + 300, "reset leaked into another village"
        await a.screenshot(path=OUT / "finale-after-reset-390.png")

        desk = await browser.new_context(viewport={"width": 1440, "height": 900})
        await desk.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1'); localStorage.setItem('asha-didi:lang', 'hi') } catch {}")
        page = await desk.new_page()
        await page.goto(BASE + "/?demo=jury-1")
        await page.wait_for_timeout(1500)
        await page.get_by_role("button", name="सेटिंग्स और भाषा").click()
        await page.wait_for_timeout(300)
        await page.get_by_role("button", name="नया अभ्यास").click()
        await page.wait_for_timeout(300)
        await page.screenshot(path=OUT / "finale-desktop-naya-demo-1440.png")
        await browser.close()
    print("all checks passed")


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
    server = start_server(temp)
    try:
        asyncio.run(main())
    finally:
        server.kill()
        server.wait()
