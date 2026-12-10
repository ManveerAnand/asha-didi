"""Headless Playwright QA for the architecture-review hardening fixes:
1. Split SW precache (asha-shell-* + persistent per-file hashed asha-audio-v1), non-atomic audio caching.
2. Poison-pill offline queue isolation (one 404 item does not block a later healthy danger visit).
3. Delete My Data (DELETE /api/workspace) clears IndexedDB (asha-didi) and Cache Storage (asha-data, asha-names).
4. api.ts cold-start retry recovers when the initial /api/today fails once without dropping to offline mode.
5. cacheNameClips caps live /api/tts fetches to 20 even when 50 households are returned.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
from free_port import free_port

PORT = free_port()
BASE = f"http://localhost:{PORT}"


def start_server(temp_dir: str):
    env = {
        **os.environ,
        "STATIC_DIR": str(ROOT / "web" / "dist"),
        "DB_DIR": temp_dir,
        "TTS_CACHE_DIR": str(Path(temp_dir) / "tts-cache"),
        "SARVAM_API_KEY": "",
        "SARVAM_API_KEY_2": "",
        "GEMINI_API_KEY": "",
        "GEMINI_API_KEY_2": "",
    }
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(60):
        try:
            urllib.request.urlopen(f"{BASE}/api/health", timeout=1)
            return server
        except OSError:
            time.sleep(0.25)
    server.kill()
    raise SystemExit("server did not start")


def main():
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()

                # 1. Cold-start retry + Split SW precache (with 1 intentionally broken audio clip!)
                ctx = browser.new_context(viewport={"width": 390, "height": 844})
                ctx.add_init_script("localStorage.setItem('asha-didi:role', 'asha'); localStorage.setItem('asha-didi:lang', 'hi')")  # past the face scan
                page = ctx.new_page()
                today_attempts = {"count": 0}

                def fail_first_today(route):
                    today_attempts["count"] += 1
                    if today_attempts["count"] == 1:
                        route.abort("timedout")
                        return
                    route.continue_()

                ctx.route("**/api/today", fail_first_today)
                # Break 1 audio clip URL to prove non-atomic SW install still succeeds!
                ctx.route("**/audio/tour/anm.mp3", lambda route: route.abort("failed"))

                page.goto(f"{BASE}/?demo=arch-hardening", wait_until="domcontentloaded")
                # Wait for the 1s cold-start retry to fire and complete.
                for _ in range(40):
                    if today_attempts["count"] >= 2:
                        break
                    page.wait_for_timeout(150)
                # Dismiss language picker if shown.
                btn = page.locator(".lang-option").first
                if btn.is_visible():
                    btn.click()
                page.wait_for_selector(".today-card, .home-card, .orb-btn, main", timeout=10000)

                assert today_attempts["count"] >= 2, f"Expected cold-start retry on /api/today, got {today_attempts}"

                # Wait for SW to activate and populate split caches.
                sw_info = page.evaluate("""async () => {
                    const reg = await navigator.serviceWorker.ready;
                    for (let i = 0; i < 40; i++) {
                        const names = await caches.keys();
                        if (names.some(n => n.startsWith('asha-shell-')) && names.includes('asha-audio-v1')) {
                            const shellName = names.find(n => n.startsWith('asha-shell-'));
                            const shellKeys = (await (await caches.open(shellName)).keys()).map(r => r.url);
                            const audioKeys = (await (await caches.open('asha-audio-v1')).keys()).map(r => r.url);
                            return { active: Boolean(reg.active), shellCount: shellKeys.length, audioCount: audioKeys.length, sampleAudio: audioKeys[0] || '' };
                        }
                        await new Promise(r => setTimeout(r, 150));
                    }
                    return { active: Boolean(reg.active), names: await caches.keys() };
                }""")
                assert sw_info.get("active") is True, f"SW failed to activate: {sw_info}"
                assert sw_info.get("shellCount", 0) <= 25, f"Shell cache should only hold core files: {sw_info}"
                assert sw_info.get("audioCount", 0) >= 200, f"Audio cache should hold MP3 clips: {sw_info}"
                assert "?v=" in sw_info.get("sampleAudio", ""), f"Audio clips must be per-file hashed: {sw_info}"
                print("PASS 1 & 4: cold-start retry + non-atomic per-file versioned SW cache:", sw_info)

                # 2. Poison-pill offline queue isolation: bad item #1 (household 99999 -> 404) must NOT block item #2 (valid danger visit).
                page.evaluate("""async () => {
                    const db = await new Promise((resolve, reject) => {
                        const open = indexedDB.open('asha-didi', 1);
                        open.onupgradeneeded = () => open.result.createObjectStore('visits', { keyPath: 'client_id' });
                        open.onsuccess = () => resolve(open.result);
                        open.onerror = () => reject(open.error);
                    });
                    const tx = db.transaction('visits', 'readwrite');
                    const store = tx.objectStore('visits');
                    store.put({
                        client_id: 'poison-404',
                        household_id: 99999,
                        visit_type: 'ANC',
                        symptoms: [],
                        services_given: [],
                        recorded_at: new Date().toISOString().slice(0, 19),
                        confirmed: true,
                    });
                    store.put({
                        client_id: 'healthy-danger-visit',
                        household_id: 6,
                        visit_type: 'ANC',
                        pregnancy_month: 6,
                        symptoms: ['bleeding'],
                        services_given: ['bp_check'],
                        recorded_at: new Date().toISOString().slice(0, 19),
                        confirmed: true,
                    });
                    await new Promise((res, rej) => { tx.oncomplete = res; tx.onabort = rej; });
                    db.close();
                }""")

                # Reload online so syncQueue runs automatically against the two queued items.
                ctx.unroute("**/api/today")
                page.reload(wait_until="networkidle")
                page.wait_for_timeout(1500)

                # Verify healthy-danger-visit reached the server AND was removed from IndexedDB,
                # while poison-404 stayed in IndexedDB tagged with sync_error.
                remaining = page.evaluate("""async () => {
                    const db = await new Promise((resolve, reject) => {
                        const open = indexedDB.open('asha-didi', 1);
                        open.onsuccess = () => resolve(open.result);
                        open.onerror = () => reject(open.error);
                    });
                    const tx = db.transaction('visits', 'readonly');
                    const req = tx.objectStore('visits').getAll();
                    const items = await new Promise((res, rej) => { tx.oncomplete = () => res(req.result); tx.onabort = rej; });
                    db.close();
                    return items;
                }""")
                rem_ids = [item["client_id"] for item in remaining]
                assert "healthy-danger-visit" not in rem_ids, f"Healthy visit was blocked by poison pill! remaining={rem_ids}"
                assert "poison-404" in rem_ids, f"Poison pill should stay preserved for review: {rem_ids}"
                assert remaining[0].get("sync_error", {}).get("status") == 404, f"Missing sync_error tag: {remaining}"

                # Confirm server saved healthy-danger-visit with its bleeding alert!
                detail = page.evaluate("""async () => {
                    const r = await fetch('/api/households/6', { headers: { 'X-Demo-Workspace': 'arch-hardening' } });
                    return r.json();
                }""")
                assert any(v.get("client_id") == "healthy-danger-visit" for v in detail["recent_visits"]), "Danger visit not on server!"
                print("PASS 2: poison-pill 404 isolated; healthy danger visit synced cleanly!")

                # 3. Delete My Data (DELETE /api/workspace) clears IndexedDB and Cache Storage (asha-data + asha-names).
                page.evaluate("""async () => {
                    const names = await caches.open('asha-names');
                    await names.put('/__name__/test', new Response('audio'));
                    const data = await caches.open('asha-data');
                    await data.put('/api/households', new Response('[]'));
                }""")
                del_status = page.evaluate("""async () => {
                    const r = await fetch('/api/workspace', { method: 'DELETE', headers: { 'X-Demo-Workspace': 'arch-hardening' } });
                    return r.status;
                }""")
                assert del_status == 200
                page.wait_for_timeout(400)
                after_delete = page.evaluate("""async () => {
                    const cacheNames = await caches.keys();
                    const dbs = indexedDB.databases ? await indexedDB.databases() : [];
                    const idbCount = await new Promise((resolve) => {
                        const open = indexedDB.open('asha-didi', 1);
                        open.onupgradeneeded = () => open.result.createObjectStore('visits', { keyPath: 'client_id' });
                        open.onsuccess = () => {
                            const db = open.result;
                            const tx = db.transaction('visits', 'readonly');
                            const req = tx.objectStore('visits').getAll();
                            tx.oncomplete = () => { db.close(); resolve(req.result.length); };
                        };
                    });
                    return { hasData: cacheNames.includes('asha-data'), hasNames: cacheNames.includes('asha-names'), idbCount };
                }""")
                assert after_delete["hasData"] is False, f"asha-data cache survived Delete My Data: {after_delete}"
                assert after_delete["hasNames"] is False, f"asha-names cache survived Delete My Data: {after_delete}"
                assert after_delete["idbCount"] == 0, f"IndexedDB visits survived Delete My Data: {after_delete}"
                print("PASS 3: Delete My Data cleared IndexedDB + asha-data + asha-names caches!")

                # 5. cacheNameClips caps live /api/tts fetches to 20 when given 50 households.
                ctx2 = browser.new_context(viewport={"width": 390, "height": 844})
                ctx2.add_init_script("localStorage.setItem('asha-didi:role', 'asha'); localStorage.setItem('asha-didi:lang', 'hi')")  # past the face scan
                page2 = ctx2.new_page()
                tts_calls = {"count": 0}
                big_roster = [
                    {
                        "id": i + 1, "name": f"Mother {i + 1}", "name_hi": f"माता {i + 1}",
                        "aliases": [], "category": "pregnant", "pregnancy_month": 5,
                        "child_dob": None, "phone_last4": "1234",
                    }
                    for i in range(50)
                ]
                page2.route("**/api/households", lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(big_roster),
                ))

                def mock_tts(route):
                    tts_calls["count"] += 1
                    route.fulfill(status=200, content_type="audio/mpeg", body=b"ID3\x03\x00\x00\x00\x00\x00\x00ok")

                page2.route("**/api/tts", mock_tts)
                page2.route("**/api/health", lambda route: route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps({"ok": True, "sarvam": "ok", "keys": {"sarvam": True, "gemini": False}}),
                ))
                page2.goto(f"{BASE}/?demo=arch-cap-test", wait_until="networkidle")
                page2.wait_for_timeout(4500)
                assert 1 <= tts_calls["count"] <= 20, f"Expected cacheNameClips capped <= 20, got {tts_calls['count']}"
                print(f"PASS 5: cacheNameClips capped live /api/tts calls at {tts_calls['count']} for 50 households!")

                browser.close()
                print("ALL ARCHITECTURE HARDENING PLAYWRIGHT CHECKS PASSED!")
        finally:
            server.kill()
            server.wait()


if __name__ == "__main__":
    main()
