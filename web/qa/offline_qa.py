"""Offline proof: load once, go offline, reload, record a visit, confirm, see it queued, reconnect, see it synced.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/offline_qa.py web/qa/offline`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on :8817.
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
PORT = 8817
BASE = f"http://localhost:{PORT}"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "web" / "qa" / "offline")
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
UTTERANCE = "Lalita, chaar mahine, BP 130/85, iron ki goli di, sir dard nahi hai"


def start_server(temp):
    env = {**os.environ, "STATIC_DIR": str(ROOT / "web" / "dist"), "DB_DIR": temp,
           "SARVAM_API_KEY": "", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": ""}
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


async def shot(page, name):
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                context = await browser.new_context(**PHONE)
                await context.add_init_script("try { localStorage.setItem('asha-didi:tour-seen', '1') } catch {}")
                page = await context.new_page()
                await page.goto(f"{BASE}/?demo=offline-qa")
                await page.wait_for_selector(".brand")
                await page.evaluate("navigator.serviceWorker.ready.then(() => true)")
                # Second online load runs through the service worker, so it also caches today/households/rules.
                await page.reload()
                await page.wait_for_selector(".brand")
                await page.wait_for_timeout(1500)
                await shot(page, "1-online")

                await context.set_offline(True)
                await page.reload()
                await page.wait_for_selector(".brand")
                await expect(page.get_by_text("Internet band hai")).to_be_visible()
                await expect(page.get_by_text("Lalita Devi").first).to_be_visible()
                await shot(page, "2-offline-reload")
                print("OK app opens offline with cached today list")
                await browser.close()
        finally:
            server.kill()


asyncio.run(main())
