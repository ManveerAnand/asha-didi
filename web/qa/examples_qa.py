"""Examples she can watch, in orb mode and in normal mode. Headed Chrome at 390 and 1440.

Every page counts getUserMedia and SpeechRecognition.start: an example must never open the mic.
Every run compares the visits on the server before and after: an example must never save one.

Run from the repo's parent: `PYTHONPATH=<site-packages> qa/.venv/Scripts/python.exe asha-didi/web/qa/examples_qa.py <outdir>`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
import json
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright, expect

from engine_mode_qa import BASE, FAKE_RECOGNITION, PHONE, start_server
from orb_household_qa import finger

expect.set_options(timeout=20_000)  # the laptop is shared: the first orb can take seconds
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "examples").resolve()
SEEN = "localStorage.setItem('asha-didi:role', 'asha'); localStorage.setItem('asha-didi:lang', 'hi'); localStorage.setItem('asha-didi:tour-seen', '1');"
MIC_SPY = """
window.__mic = 0;
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = (c) => { window.__mic += 1; return real(c); };
const start = window.SpeechRecognition.prototype.start;
window.SpeechRecognition.prototype.start = function () { window.__mic += 1; return start.call(this); };
"""
YOUR_TURN = "अब आप बोलिए"
OWN = "Kavita Kumari, BP 120/80, iron ki goli di"


class App:
    def __init__(self, context, page, touch, name):
        self.context, self.page, self.touch, self.name = context, page, touch, name
        self.turns = []
        page.on("request", lambda r: self.turns.append(json.loads(r.post_data)) if r.url.split("?")[0].endswith("/api/converse") else None)

    def said(self):
        """What was submitted, without the quiet discard turns."""
        return [turn["transcript"] for turn in self.turns if turn["transcript"] != "cancel karo"]

    async def mic(self):
        return await self.page.evaluate("window.__mic")

    async def open_sheet(self):
        await self.page.locator('[data-tour="samples"]').click()
        await expect(self.page.locator(".example-modes")).to_be_visible()

    async def play(self, index, mode):
        await self.open_sheet()
        await self.page.locator(f'[data-example-mode="{mode}"]').click()
        await self.page.locator(".sample-choice").nth(index).click()
        await expect(self.page.locator("dialog[open]")).to_have_count(0)
        await expect(self.page.locator(f".gesture-cue--{mode} p")).to_be_visible()

    async def handed_over(self, timeout=45_000):
        await expect(self.page.locator(".example-handover")).to_contain_text(YOUR_TURN, timeout=timeout)

    async def shot(self, name):
        await self.page.screenshot(path=str(OUT / f"{name}.png"))
        print("screenshot", name)


async def open_app(browser, errors, name, query="", options=PHONE, script="", health=None):
    context = await browser.new_context(**options, permissions=["microphone"])
    for item in (SEEN, FAKE_RECOGNITION, MIC_SPY, script):
        if item:
            await context.add_init_script(item)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(f"{name}: {err}"))
    if health:
        async def patched(route):
            response = await route.fetch()
            await route.fulfill(response=response, json={**await response.json(), **health})
        await page.route("**/api/health*", patched)
    await page.goto(f"{BASE}/?demo={name}{query}")
    await page.wait_for_selector(".mic-button")
    await page.wait_for_timeout(900)
    return App(context, page, await context.new_cdp_session(page), name)


def visits(temp):
    """Visits in every workspace database."""
    counts = {}
    for path in Path(temp).rglob("*.db"):
        with sqlite3.connect(path) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'visits'").fetchone():
                counts[path.name] = db.execute("SELECT COUNT(*) FROM visits").fetchone()[0]
        db.close()
    return counts


async def both_modes(browser, errors, temp):
    app = await open_app(browser, errors, "ex-orb")
    page = app.page
    before = visits(temp)
    await app.open_sheet()
    await expect(page.locator('[data-example-mode="orb"]')).to_have_attribute("aria-pressed", "true")  # the default
    await app.shot("1-sheet")
    await page.locator(".sample-choice").nth(1).click()
    await expect(page.locator(".gesture-cue--orb p")).to_be_visible()
    await page.wait_for_timeout(900)
    await app.shot("2-orb-cue-hold")
    stage = page.locator(".stage")
    await expect(stage).to_contain_text("सुनीता,")
    await expect(stage).not_to_contain_text("सूजन")  # word by word, not all at once
    await expect(stage.locator(".fact.is-born .fact-chip").first).to_be_visible()
    await page.wait_for_timeout(900)
    await app.shot("3-orb-heard")
    await app.handed_over()
    await expect(stage.locator(".example-handover")).to_contain_text("गोला दबाकर रखिए")
    await expect(stage.locator(".stage-footer .button--gold")).to_be_visible()
    await page.wait_for_timeout(1_200)
    await app.shot("4-orb-handover")
    boxes = [await page.locator(sel).bounding_box() for sel in (".live-cluster", ".stage-footer", ".example-handover")]
    assert all(a["y"] + a["height"] <= b["y"] + 1 for a, b in zip(boxes, boxes[1:])), f"overlap {boxes}"
    assert boxes[-1]["y"] + boxes[-1]["height"] <= 844, boxes
    await page.wait_for_timeout(9_000)  # past the 8 s rule
    await expect(stage.locator(".example-handover")).to_be_visible()
    await page.locator('[data-example="done"]').click()
    await expect(page.locator(".stage, .example-handover, .draft-resume, .readback")).to_have_count(0)
    await page.wait_for_timeout(800)
    assert app.turns[-1]["transcript"] == "cancel karo", "the example's draft was left open on the server"
    assert len(app.said()) == 1 and await app.mic() == 0, (app.said(), await app.mic())

    # Normal mode: the dock, no orb. The choice is remembered.
    await app.play(0, "normal")
    await page.wait_for_timeout(700)
    await app.shot("5-normal-cue-tap")
    await expect(page.locator(".voice-caption")).to_contain_text("ललिता,")
    await page.wait_for_timeout(700)
    await app.shot("6-normal-heard")
    await expect(page.locator(".readback")).to_contain_text("ललिता", timeout=20_000)
    await app.handed_over()
    await expect(page.locator(".voice-dock .example-handover")).to_contain_text("एक बार दबाइए")
    await expect(page.locator(".stage")).to_have_count(0)
    await app.shot("7-normal-handover")
    await page.locator('[data-example="next"]').click()
    await expect(page.locator(".gesture-cue p")).to_be_visible()
    await app.handed_over()
    await page.locator('[data-example="done"]').click()
    await page.reload()
    await page.wait_for_selector(".mic-button")
    await app.open_sheet()
    await expect(page.locator('[data-example-mode="normal"]')).to_have_attribute("aria-pressed", "true")
    assert visits(temp) == before, "an example saved a visit"
    await app.context.close()
    print("OK both modes: cue, word by word, real reply, hand-over, draft discarded, mic closed, nothing saved")


async def cancels(browser, errors):
    app = await open_app(browser, errors, "ex-cancel")
    page = app.page

    async def quiet(label, mic=0):
        await page.wait_for_timeout(7_000)
        assert not app.said(), f"{label}: late submit {app.said()}"
        assert await app.mic() == mic, label
        await expect(page.locator(".example-handover, .gesture-cue")).to_have_count(0)

    await app.play(0, "orb")
    await page.mouse.click(195, 60)  # during the cue
    await expect(page.locator(".gesture-cue")).to_have_count(0)
    await quiet("tap outside in the cue")
    await app.play(0, "orb")
    await expect(page.locator(".stage")).to_contain_text("ललिता,")
    await page.locator(".stage-close").click()
    await expect(page.locator(".stage")).to_have_count(0)
    await quiet("close")
    await app.play(0, "orb")
    await expect(page.locator(".stage")).to_contain_text("ललिता,")
    await page.keyboard.press("Escape")
    await expect(page.locator(".stage")).to_have_count(0)
    await quiet("Escape")
    await app.play(0, "normal")
    await expect(page.locator(".voice-caption")).to_contain_text("ललिता,")
    await page.mouse.click(195, 300)
    await quiet("tap outside in normal mode")

    # A mic tap and a hold are her own turn at once.
    await page.evaluate("window.__fakeSpeech.push('मेरा हिसाब बताइए')")
    await app.play(0, "normal")
    await expect(page.locator(".voice-caption")).to_contain_text("ललिता,")
    await finger(app.touch, page, ".mic-button", 100)
    await expect(page).to_have_url(re.compile("#/hisaab$"), timeout=15_000)
    await page.wait_for_timeout(5_000)
    assert app.said() == ["मेरा हिसाब बताइए"], app.said()
    app.turns.clear()
    await page.evaluate("location.hash = '#/'")
    await page.wait_for_timeout(1_500)
    await page.evaluate("window.__fakeSpeech.length = 0; window.__fakeSpeech.push('मेरा हिसाब बताइए')")
    await app.play(0, "orb")
    await expect(page.locator(".stage")).to_contain_text("ललिता,")
    await finger(app.touch, page, ".stage-orb", 1_800)
    await expect(page.locator(".stage .slip--money").first).to_be_visible(timeout=15_000)
    assert app.said() == ["मेरा हिसाब बताइए"], app.said()
    await app.context.close()

    # Closed while Didi is thinking: the reply is dropped and its draft discarded.
    app = await open_app(browser, errors, "ex-late")
    page = app.page

    async def slow(route):
        await asyncio.sleep(2)
        await route.continue_()
    await page.route("**/api/converse*", slow)
    await app.play(0, "orb")
    await expect(page.locator(".stage--thinking")).to_be_visible(timeout=15_000)
    await page.locator(".stage-close").click()
    await page.wait_for_timeout(5_000)
    await expect(page.locator(".readback, .stage, .draft-resume, .example-handover")).to_have_count(0)
    assert [turn["transcript"] for turn in app.turns][-1] == "cancel karo", app.turns
    await app.context.close()
    print("OK cancel: cue, close, Escape, tap outside, mic tap, hold, and while thinking; no late submit")


async def own_draft(browser, errors, temp):
    app = await open_app(browser, errors, "ex-own")
    page = app.page
    await page.locator(".voice-side").first.click()
    await page.locator("#visit-text").fill(OWN)
    await page.locator(".transcript-form button[type='submit']").click()
    await expect(page.locator(".readback h2")).to_contain_text("कविता", timeout=20_000)
    before = visits(temp)
    await page.wait_for_timeout(500)
    mic = await app.mic()
    for mode in ("orb", "normal"):
        app.turns.clear()
        await app.play(0, mode)
        await app.handed_over()
        own = app.turns[0]
        assert own["session_id"] is None, "the example went into her own session"
        await page.locator('[data-example="done"]').click()
        await expect(page.locator(".readback h2")).to_contain_text("कविता")
    # Cancelled half-way, it is still there, and a hold from the hand-over starts her own turn in her own session.
    await app.play(0, "orb")
    await page.wait_for_timeout(2_500)
    await page.keyboard.press("Escape")
    await expect(page.locator(".readback h2")).to_contain_text("कविता")
    await app.play(0, "normal")
    await app.handed_over()
    assert await app.mic() == mic, "an example opened the mic"
    app.turns.clear()
    await page.evaluate("window.__fakeSpeech.push('haan darj karo')")
    await finger(app.touch, page, ".voice-dock .mic-button", 1_500)
    await expect(page.locator(".stage .live--sealed, .stage .slip--money").first).to_be_visible(timeout=20_000)
    assert sum(visits(temp).values()) == sum(before.values()) + 1
    with sqlite3.connect(next(p for p in Path(temp).rglob("*.db") if "ex-own" in p.name)) as db:
        saved = db.execute("SELECT h.name FROM visits v JOIN households h ON h.id = v.household_id ORDER BY v.id DESC LIMIT 1").fetchone()
    db.close()
    assert saved[0].startswith("Kavita"), saved
    await app.context.close()
    print("OK her own draft: never submitted into, back after done, Escape and a hold, and it saves as hers")


async def guided(browser, errors, temp):
    for name, query in (("ex-guided", ""), ("ex-local", "&engine=local")):
        app = await open_app(browser, errors, name, query)
        page = app.page
        before = visits(temp)
        await app.open_sheet()
        await page.locator('[data-example-mode="orb"]').click()
        await page.locator(".example-guided").click()
        for step in (1, 2, 3):
            await expect(page.locator(".stage")).to_be_visible(timeout=10_000)
            if step < 3:
                await expect(page.locator(".stage .fact.is-born .fact-chip").first).to_be_visible(timeout=10_000)
            await app.handed_over()
            await expect(page.locator(".example-handover")).to_contain_text(f"{step}/3")
            await page.wait_for_timeout(1_200)
            await app.shot(f"8-{name}-{step}")
            if step < 3:
                await page.locator('[data-example="next"]').click()
        await expect(page.locator('[data-example="next"]')).to_have_count(0)
        await expect(page.locator(".stage .slip--money").first).to_be_visible()
        await page.locator('[data-example="done"]').click()
        await expect(page.locator(".stage, .example-handover, dialog[open]")).to_have_count(0)
        assert await app.mic() == 0, name
        assert visits(temp) == before, f"{name} saved a visit"
        queued = await page.evaluate("""async () => (await indexedDB.databases()).length && await new Promise((resolve) => {
          const open = indexedDB.open('asha-didi'); open.onerror = () => resolve(0);
          open.onsuccess = () => { const names = [...open.result.objectStoreNames]; if (!names.length) return resolve(0);
            const all = open.result.transaction(names[0]).objectStore(names[0]).count(); all.onsuccess = () => resolve(all.result); }; })""")
        assert not queued, f"{name} queued a visit"
        if query:
            assert not app.turns, "local-only mode called /api/converse"
        await app.context.close()
    print("OK guided run: three examples in orb mode, online and local-only, mic closed, nothing saved")


async def extras(browser, errors, temp):
    # With Sarvam up, a real turn opens the duplex socket and the mic with it. An example must not.
    app = await open_app(browser, errors, "ex-duplex", health={"sarvam": "ok", "keys": {"sarvam": True, "gemini": False}})
    await app.play(0, "orb")
    await app.handed_over()
    assert await app.mic() == 0, "the example opened the duplex mic"
    await app.context.close()

    # Desktop: the same playback from the side panel, both modes.
    app = await open_app(browser, errors, "ex-desktop", options={"viewport": {"width": 1440, "height": 900}})
    page = app.page
    before = visits(temp)
    await app.shot("9-desktop")
    await page.locator(".desktop-samples li button").nth(1).click()
    await expect(page.locator(".gesture-cue--orb p")).to_be_visible()
    await expect(page.locator(".stage")).to_contain_text("सुनीता,", timeout=8_000)
    await app.handed_over()
    await page.wait_for_timeout(1_000)
    await app.shot("10-desktop-orb-handover")
    await page.locator('[data-example="done"]').click()
    await page.locator('[data-example-mode="normal"]').click()
    await page.locator(".desktop-samples li button").nth(0).click()
    await page.wait_for_timeout(3_300)
    await app.shot("11-desktop-normal-heard")
    await app.handed_over()
    await expect(page.locator(".readback")).to_contain_text("ललिता")
    await app.shot("12-desktop-normal-handover")
    await page.locator("#desktop-transcript").click()  # she starts typing her own
    await expect(page.locator(".example-handover, .readback")).to_have_count(0)
    assert await app.mic() == 0 and visits(temp) == before
    await app.context.close()

    # Reduced motion: the same steps, no moving cue.
    app = await open_app(browser, errors, "ex-still", options={**PHONE, "reduced_motion": "reduce"})
    await app.play(6, "orb")
    await app.page.wait_for_timeout(300)
    await app.shot("13-reduced-motion-cue")
    await app.handed_over()
    await app.context.close()
    print("OK duplex stays closed, desktop both modes, reduced motion")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                # A fresh Chrome per group: one long-lived headed Chrome crashes ("Target crashed") after dozens of contexts.
                for group in (both_modes, cancels, own_draft, guided, extras):
                    browser = await p.chromium.launch(channel="chrome", headless=False, args=[
                        "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                        "--autoplay-policy=no-user-gesture-required",
                    ])
                    await (group(browser, errors) if group is cancels else group(browser, errors, temp))
                    await browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
    assert not errors, errors


if __name__ == "__main__":
    asyncio.run(main())
