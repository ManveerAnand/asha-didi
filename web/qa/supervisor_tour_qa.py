"""Supervisor tour on phone and laptop: role-lobe sign-in, every step, practice approve, once only, replay from Settings.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/supervisor_tour_qa.py [shots-dir]`
With a shots-dir it runs headed in Chrome and saves each step at 390 and 1440 wide.
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
"""
import asyncio
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
from free_port import free_port

PORT = free_port()
BASE = f"http://localhost:{PORT}"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None
SIZES = [(390, 844), (1280, 720), (1440, 900), (1920, 1080)]
SETUP = """
localStorage.setItem('asha-didi:lang', 'hi');
navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('none', 'NotFoundError'));
window.__played = [];
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function () { window.__played.push(this.src.split('/').pop()); return play.call(this); };
"""
CLIPS = ["greet", "totals", "danger", "claim", "approved", "bulk", "live", "form", "finish"]
STARTS = ["नमस्ते जी!", "सबसे पहले ये तीन रकम", "और जिस घर में ख़तरा", "अब एक सामान्य दावा", "और जब सारे सामान्य दावे",
          "इधर आशा के फ़ोन", "फिर महीने के आख़िर", "बस इतना ही जी"]
# the card stays on screen and off the lit element (the 12 px is the lit ring: on a 720 px laptop the card may touch it)
PLACED = """() => {
  const card = document.querySelector('.tour-card').getBoundingClientRect();
  const hole = document.querySelector('.tour-spotlight');
  const inside = card.left >= 0 && card.top >= 0 && card.right <= innerWidth && card.bottom <= innerHeight;
  if (hole.hidden) return inside;
  const lit = hole.getBoundingClientRect();
  return inside && (card.right <= lit.left + 12 || card.left >= lit.right - 12 || card.bottom <= lit.top + 12 || card.top >= lit.bottom - 12);
}"""
# the button she is asked to press is on top where it sits
PRESSABLE = """(el) => { const r = el.getBoundingClientRect();
  return el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }"""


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


async def sign_in(page):
    """Intro, no camera, then the Supervisor lobe."""
    await page.locator(".face-orb").wait_for()
    size, ask = page.viewport_size, page.locator(".face .button--gold")
    while not await ask.is_visible():
        await page.mouse.click(size["width"] // 2, size["height"] - 40)
        await page.wait_for_timeout(250)
    await ask.click()
    await page.get_by_role("button", name="बिना कैमरा आगे बढ़ें").click()
    await page.locator('[data-role="supervisor"]').click()


async def run(browser, width, height, errors):
    phone = width < 600
    context = await browser.new_context(viewport={"width": width, "height": height}, has_touch=phone, is_mobile=phone,
                                        device_scale_factor=2 if phone else 1)
    await context.add_init_script(SETUP)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    spoken = []
    page.on("request", lambda req: spoken.append(req.url) if "/api/tts" in req.url else None)
    await page.goto(f"{BASE}/?demo=sup-tour-{width}")
    await sign_in(page)
    tour, title, card = page.locator("dialog.tour"), page.locator("#tour-title"), page.locator(".tour-card")
    primary = card.locator(".tour-controls .button--gold")

    async def check(step, name):
        await expect(title).to_contain_text(STARTS[step])
        await page.wait_for_timeout(400)  # arrival and scroll settle
        assert await page.evaluate(PLACED), f"{width}: card off screen or over the lit element at {name}"
        if step not in (0, 7):
            assert await page.locator(".tour-spotlight").is_visible(), f"{width}: nothing lit at {name}"
        if OUT and width in (390, 1440):
            await page.screenshot(path=str(OUT / f"{width}-{step}-{name}.png"))

    await expect(tour).to_be_visible(timeout=15_000)
    await check(0, "greeting")
    spoken.clear()  # the sign-in greeting speaks through the server; the tour must not
    await primary.click()
    await expect(title).to_contain_text(STARTS[1], timeout=20_000)  # the greeting is spoken first
    await check(1, "totals")
    await primary.click()
    await check(2, "danger")
    await primary.click()
    await check(3, "claim")

    approve = page.locator('[data-tour="row-routine"] .button--ok').first
    total = page.locator('[data-tour="total-approved"] strong')
    assert await approve.evaluate(PRESSABLE), f"{width}: the approve button is covered"
    assert await page.locator('[data-tour="row-routine"] .button--outline').first.evaluate("e => !!e.closest('[inert]')")
    before = await total.inner_text()
    await approve.click()
    await expect(title).to_contain_text("हो गया जी!")
    await expect(total).not_to_have_text(before)
    await page.wait_for_timeout(400)
    assert await page.evaluate(PLACED), f"{width}: card over the new total"
    if OUT and width in (390, 1440):
        await page.screenshot(path=str(OUT / f"{width}-3-claim-approved.png"))

    await primary.click()
    await check(4, "bulk")
    assert await page.locator('[data-tour="bulk"]').evaluate("e => !!e.closest('[inert]')"), "bulk can be pressed"
    await page.keyboard.press("ArrowRight")
    await check(5, "live")
    await page.keyboard.press("ArrowRight")
    await check(6, "claim-form")
    await page.keyboard.press("ArrowLeft")
    await expect(title).to_contain_text(STARTS[5])
    await page.keyboard.press("ArrowRight")
    await primary.click()
    await check(7, "finish")
    played = await page.evaluate("window.__played")
    missing = [name for name in CLIPS if f"sup-{name}.mp3" not in played]
    assert not missing, f"{width}: not spoken: {missing}"
    await primary.click()
    await expect(tour).to_have_count(0)
    assert not await page.locator("[inert]").count(), "board left locked"
    assert not spoken, f"the tour called the speech service: {spoken}"

    # once only, then replay from Settings
    await page.reload()
    await expect(page.locator(".anm-stats")).to_be_visible(timeout=10_000)
    await page.wait_for_timeout(500)
    await expect(tour).to_have_count(0)
    await page.get_by_role("button", name="सेटिंग्स और भाषा").click()
    await page.get_by_role("button", name="ऐप का परिचय फिर से देखें").click()
    await expect(title).to_contain_text(STARTS[0])
    await expect(page.locator(".sheet")).to_have_count(0)
    await page.keyboard.press("Escape")
    await expect(tour).to_have_count(0)

    # the bare claims link (#/anm, nobody signed in) shows the scan intro: no board, so no tour
    bare = await (await browser.new_context(viewport={"width": width, "height": height})).new_page()
    await bare.goto(f"{BASE}/?demo=sup-tour-link-{width}#/anm")
    await expect(bare.locator(".face")).to_be_visible(timeout=10_000)
    await bare.wait_for_timeout(500)
    assert await bare.locator(".anm-stats, .supervisor-nav").count() == 0, "the bare link showed the claims"
    await expect(bare.locator("dialog.tour")).to_have_count(0)
    await context.close()
    print("OK supervisor tour", width)


async def main():
    if OUT:
        OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(**({"channel": "chrome", "headless": False} if OUT else {}),
                                                  args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
                for width, height in SIZES:
                    await run(browser, width, height, errors)
                await browser.close()
            assert not errors, f"page errors: {errors}"
        finally:
            server.terminate()
            server.wait()


asyncio.run(main())
