"""Live sync: a save in one browser context reaches another through web/src/live-sync.ts in under 3 s.

Run from asha-didi/: `uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/live_qa.py`
Bundles web/qa/live_harness.tsx, starts its own uvicorn (keys unset, throwaway DB) on a free port, and checks SSE,
the polling fallback and the hidden-tab pause. `--tunnel` repeats the run through a cloudflared quick tunnel.
"""
import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
from free_port import free_port

PORT = free_port()
LOCAL = f"http://localhost:{PORT}"


def bundle(out: Path):
    esbuild = WEB / "node_modules" / ".bin" / ("esbuild.cmd" if os.name == "nt" else "esbuild")
    subprocess.run([str(esbuild), "qa/live_harness.tsx", "--bundle", "--jsx=automatic",
                    f"--outfile={out / 'harness.js'}", "--log-level=warning"], cwd=WEB, check=True)
    (out / "index.html").write_text('<!doctype html><meta charset="utf-8"><body><script src="/harness.js"></script>',
                                    encoding="utf-8")


def wait_for(url, seconds=60):
    deadline = time.time() + seconds
    while True:
        try:
            return urllib.request.urlopen(url, timeout=5).read()
        except OSError:
            if time.time() > deadline:
                raise
            time.sleep(1)


def start_server(static, db):
    env = {**os.environ, "STATIC_DIR": str(static), "DB_DIR": str(db),
           "SARVAM_API_KEY": "", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": ""}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)],
                              cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_for(f"{LOCAL}/api/health")
    return server


def start_tunnel():
    tunnel = subprocess.Popen([shutil.which("cloudflared"), "tunnel", "--url", LOCAL, "--no-autoupdate"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    found = []

    def drain():
        for line in tunnel.stdout:
            if match := re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line):
                found.append(match.group())

    threading.Thread(target=drain, daemon=True).start()
    deadline = time.time() + 60
    while not found:
        assert time.time() < deadline and tunnel.poll() is None, "cloudflared gave no URL"
        time.sleep(0.5)
    time.sleep(8)  # let DNS catch up before the first lookup gets a cached miss
    wait_for(f"{found[0]}/api/health", 90)
    return tunnel, found[0]


async def save(page, client_id):
    """Save a visit the way the phone does, returning the moment the save was sent."""
    return await page.evaluate("""async (id) => {
        const sent = Date.now();
        await window.api.sync({client_id: id, household_id: 6, visit_type: 'ANC', symptoms: ['bleeding'],
            services_given: [], recorded_at: new Date(Date.now() - Number(id.split('-')[1]) * 864e5).toISOString()});
        return sent;
    }""", client_id)


async def until(page, expression, timeout=15):
    """wait_for_function would eval inside the page, which the app's CSP forbids."""
    deadline = time.time() + timeout
    while not await page.evaluate(expression):
        assert time.time() < deadline, expression
        await asyncio.sleep(0.05)


async def delay(listener, sent, count):
    await until(listener, f"window.seen.filter(c => c.type === 'visit').length > {count}")
    return (await listener.evaluate(f"window.seen.filter(c => c.type === 'visit')[{count}].received") - sent) / 1000


async def run(browser, base, label, block_sse=False):
    phone_ctx, pc_ctx = await browser.new_context(), await browser.new_context()
    if block_sse:  # a proxy that swallows the stream: the request hangs, so no hello ever arrives
        async def hang(route):
            pass
        await pc_ctx.route("**/api/events*", hang)
    phone, pc = await phone_ctx.new_page(), await pc_ctx.new_page()
    errors, requests = [], []
    pc.on("pageerror", lambda error: errors.append(str(error)))
    pc.on("request", lambda request: requests.append(request.url))
    url = f"{base}/?demo=finale"
    await phone.goto(url)
    await pc.goto(url)
    await phone.evaluate("window.api.resetWorkspace()")
    await pc.wait_for_timeout(4_500)  # long enough for the hello check to decide
    polls_before = sum("/api/changes" in u for u in requests)
    await pc.evaluate("window.seen.length = 0")

    times = []
    for index in range(3):
        sent = await save(phone, f"{label}-{index}")
        if index == 0:
            await until(pc, "document.getAnimations().length > 0")  # highlight
        times.append(await delay(pc, sent, index))
        await pc.wait_for_timeout(700)
    polled = sum("/api/changes" in u for u in requests) > polls_before
    types = set(await pc.evaluate("window.seen.map(c => c.type)"))
    assert {"visit", "alert", "claim"} <= types, types
    print(f"{label}: {'polling' if polled else 'SSE'}, save-to-screen {['%.2f s' % t for t in times]}")
    assert max(times) < 3, times

    # Hidden tab: the connection closes; on return it catches up from where it stopped.
    set_visibility = """state => {
        Object.defineProperty(document, 'visibilityState', {value: state, configurable: true});
        document.dispatchEvent(new Event('visibilitychange'));
    }"""
    await pc.evaluate(set_visibility, "hidden")
    await save(phone, f"{label}-3")
    await pc.wait_for_timeout(1_500)
    assert await pc.evaluate("window.seen.filter(c => c.type === 'visit').length") == 3, "hidden tab still listening"
    await pc.evaluate(set_visibility, "visible")
    await until(pc, "window.seen.filter(c => c.type === 'visit').length === 4")
    assert not errors, errors
    await phone_ctx.close()
    await pc_ctx.close()
    return polled


async def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        static, db = Path(temp) / "static", Path(temp) / "db"
        static.mkdir()
        bundle(static)
        server, tunnel = start_server(static, db), None
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                assert not await run(browser, LOCAL, "local"), "SSE should work on localhost"
                assert await run(browser, LOCAL, "blocked", block_sse=True), "fallback did not poll"
                if "--tunnel" in sys.argv:
                    tunnel, public = start_tunnel()
                    await run(browser, public, "tunnel")
                await browser.close()
        finally:
            for process in (tunnel, server):
                if process:
                    process.kill()
                    process.wait()
    print("live sync QA passed")


if __name__ == "__main__":
    asyncio.run(main())
