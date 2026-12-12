"""The claim review loop in two browsers: the ASHA saves, the supervisor is told, opens the report, asks, is answered, approves.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/review_loop_qa.py [shots-dir]`
Starts its own uvicorn (keys unset, throwaway DB) serving this checkout's web/dist on a free port.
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
SETUP = """
localStorage.setItem('asha-didi:lang', 'hi');
localStorage.setItem('asha-didi:supervisor-tour-seen', '1');
// the claims link needs a supervisor: one already scanned this session
localStorage.setItem('asha-didi:role', 'supervisor');
sessionStorage.setItem('asha-didi:greeted', '1');
"""
# What the phone sends when it saves: run inside the ASHA's browser.
CALL = """async ([ws, path, body]) => {
  const response = await fetch('/api' + path, {method: body ? 'POST' : 'GET',
    headers: {'X-Demo-Workspace': ws, 'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
  if (!response.ok) throw new Error(path + ' ' + response.status + ' ' + await response.text());
  return response.json();
}"""
FULLY_VISIBLE = """(el) => { const r = el.getBoundingClientRect();
  return r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth
    && el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }"""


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


async def run(browser, width, height, errors):
    phone_size = width < 1024
    ws = f"review-{width}"
    asha_context = await browser.new_context(viewport={"width": 390, "height": 844})
    anm_context = await browser.new_context(viewport={"width": width, "height": height}, has_touch=phone_size, is_mobile=phone_size,
                                            device_scale_factor=2 if phone_size else 1)
    await anm_context.add_init_script(SETUP)
    asha, page = await asha_context.new_page(), await anm_context.new_page()
    page.on("pageerror", lambda err: errors.append(str(err)))
    await asha.goto(f"{BASE}/?demo={ws}")
    await page.goto(f"{BASE}/?demo={ws}#/anm")

    async def call(path, body=None):
        return await asha.evaluate(CALL, [ws, path, body])

    async def save(home, kind, transcript="", **fields):
        from datetime import datetime
        return await call("/visits/offline", {
            "client_id": f"qa-{home}-{kind}-{time.time()}", "recorded_at": datetime.now().isoformat(), "transcript": transcript,
            "fields": {"beneficiary_id": home, "visit_type": kind, **fields}})

    async def shot(name, full=False):
        if OUT:
            await page.wait_for_timeout(450)
            await page.screenshot(path=str(OUT / f"{width}-{name}.png"), full_page=full)

    entry = page.locator(".inbox-entry")
    rows = page.locator(".inbox-list .anm-row")
    report = page.locator("dialog.sheet:has(.report)" if phone_size else ".report-panel")
    heading = report.locator("h2")
    approve = report.locator(".report-actions .button--ok")

    async def open_inbox():
        if phone_size and not await page.locator("dialog.sheet:has(.inbox-list)").count():
            await entry.click()

    async def count(number):
        if phone_size:
            await expect(entry).to_contain_text(f"{number} बिना देखी", timeout=5_000)
        await expect(page).to_have_title(f"({number}) ASHA Didi" if number else "ASHA Didi", timeout=5_000)

    await expect(page.locator(".anm-stats")).to_be_visible(timeout=15_000)
    await count(0)
    await expect(page.locator(".supervisor-nav a")).to_have_count(1)  # only the voucher: the dead Claims button is gone
    await shot("01-board-empty-inbox")

    # A visit saved on the phone reaches the idle supervisor by itself, unread, saying why it is there.
    await save(6, "ANC", "Lalita ke yahan gayi, chauthe mahine mein hai, iron ki goli di",
               pregnancy_month=4, services_given=["ifa_tablets"])
    await count(1)
    await open_inbox()
    await expect(rows).to_have_count(1, timeout=5_000)
    for text in ("मंज़ूरी बाकी", "ललिता देवी", "गर्भ की जाँच", "₹300"):
        await expect(rows.first).to_contain_text(text)
    await rows.first.locator(".card-open").click()
    await expect(heading).to_have_text("ललिता देवी")
    await expect(heading).to_be_focused()
    await expect(report.locator(".report-missing")).to_contain_text("बीपी नहीं लिखा")
    await expect(report.locator("blockquote")).to_contain_text("iron ki goli di")
    await count(0)
    await expect(approve).to_have_text("₹300 मंज़ूर करें")
    assert await approve.evaluate(FULLY_VISIBLE), f"{width}: approve is not in view"
    await shot("02-report-missing-bp")

    # While she reads and types, two visits arrive: nothing moves, closes or takes the focus.
    await report.get_by_role("button", name="सवाल पूछें").click()
    question = report.locator("textarea")
    await question.fill("बीपी कितना था")
    danger = await save(1, "ANC", "Sunita ko khoon aa raha hai aur BP bahut zyada hai, PHC ki parchi di", pregnancy_month=7,
                        symptoms=["bleeding"], services_given=["bp_check", "referral_slip"], referral_made=True,
                        readings={"bp_sys": 150, "bp_dia": 95, "hb": 8.5})
    await save(2, "FP_REFERRAL", "Sunita Kumari ka Copper-T lag gaya", services_given=["fp_service_done"])
    await expect(report.locator(".inbox-new")).to_have_text("2 नई, देखिए", timeout=5_000)
    await count(2)
    await expect(question).to_be_focused()
    await expect(question).to_have_value("बीपी कितना था")
    await expect(heading).to_have_text("ललिता देवी")
    await shot("03-report-asking-2-new")
    await report.get_by_role("button", name="सवाल भेजें").click()

    # The next claim waiting is the danger one. She did not click it, so it stays unread.
    await expect(heading).to_have_text("सुनीता देवी")
    await expect(report.locator(".report-flash")).to_contain_text("सवाल भेज दिया")
    await expect(report.locator(".report-danger")).to_contain_text("पीएचसी भेजना दर्ज है")
    await expect(report.locator(".report-claims li")).to_have_count(2)
    await expect(approve).to_have_text("₹400 मंज़ूर करें")
    await count(2)
    await shot("04-report-danger")
    await report.locator(".sheet-header .icon-button").click()
    await expect(report).to_have_count(0)

    # In her hands the list holds still and offers the new ones.
    if not phone_size:
        await page.mouse.move(300, 500)
        await page.wait_for_timeout(1_500)
    await expect(rows).to_have_count(1)
    await shot("05-inbox-2-new")
    await page.locator(".inbox-new").click()
    if not phone_size:
        await expect(page.locator("#anm-live-title")).to_be_focused()
    await expect(rows).to_have_count(3)
    kinds = await rows.evaluate_all("items => items.map(item => item.dataset.kind)")
    assert kinds[0] == "danger", kinds
    await shot("06-inbox")

    # The ASHA answers: the claim is back in the inbox as answered, below the danger one.
    notice = (await call("/notices"))["items"][0]
    assert (notice["kind"], notice["note"]) == ("query", "बीपी कितना था"), notice
    await call(f"/claims/{notice['line_ids'][0]}/reply", {"text": "बीपी 118/76 था, लिखना भूल गई"})
    if phone_size:
        await page.locator("dialog.sheet .sheet-header .icon-button").click()
        await count(3)
        await open_inbox()
    else:
        await page.locator(".inbox-new").click(timeout=5_000)
    await expect(rows).to_have_count(4)
    assert await rows.evaluate_all("items => items.map(item => item.dataset.kind)") == ["danger", "answered", "approval", "approval"]
    await expect(rows.nth(1)).to_contain_text("118/76")
    await shot("07-inbox-answered")
    await rows.nth(1).locator(".card-open").click()
    await expect(heading).to_have_text("ललिता देवी")
    talk = report.locator(".report-talk")
    await expect(talk).to_contain_text("बीपी कितना था")
    await expect(talk).to_contain_text("118/76")
    await shot("08-report-answered")
    await talk.scroll_into_view_if_needed()
    await shot("09-report-answered-end")

    # Approve: the ASHA is told, and the danger report follows. One of its two claims first, then the other.
    await approve.click()
    await expect(report.locator(".report-flash")).to_contain_text("मंज़ूर हुआ")
    assert [item["kind"] for item in (await call("/notices"))["items"]][0] == "approved"
    await expect(heading).to_have_text("सुनीता देवी")
    await report.locator(".report-claims input").nth(1).uncheck()
    await expect(approve).to_have_text("₹300 मंज़ूर करें")
    await approve.click()
    await expect(approve).to_have_text("₹100 मंज़ूर करें")
    await expect(heading).to_have_text("सुनीता देवी")
    await approve.click()
    await count(1)  # deciding in the report read the danger notice; the family planning one is left
    await expect(heading).not_to_have_text("सुनीता देवी")
    await shot("10-report-plain")
    if not phone_size:
        await page.keyboard.press("Escape")
        await expect(report).to_have_count(0)
    else:
        await report.locator(".sheet-header .icon-button").click()
        await page.locator("dialog.sheet .sheet-header .icon-button").click()

    # A danger notice outlives approve-all and a card approval; everything routine is read by it.
    await save(8, "ANC", "Kavita ko khoon aaya", pregnancy_month=8, symptoms=["bleeding"])
    await page.mouse.move(0, 0)
    await count(2)
    await page.locator('[data-tour="bulk"]').click()
    await page.locator(".anm-confirm .button--ok").click()
    await expect(page.locator(".anm-feedback").first).to_be_visible(timeout=20_000)
    await count(1)
    left = [item for item in (await call("/anm/notices"))["items"] if not item["read"]]
    assert [item["kind"] for item in left] == ["danger"], left

    # A whole card opens its report, by mouse and by keyboard, and focus comes back to it.
    await page.mouse.move(0, 0)
    card = page.locator(".anm-queue .anm-row--danger").filter(has_text="कविता").first
    await expect(card).to_be_visible(timeout=10_000)
    await card.click(position={"x": 12, "y": 12})
    await expect(heading).to_have_text("कविता कुमारी")
    await count(0)
    await expect(report.locator(".report-danger")).to_contain_text("पीएचसी भेजना दर्ज नहीं है")
    if not phone_size:
        assert await card.locator(".card-open").evaluate(FULLY_VISIBLE), "the list is hidden behind the report"
        await shot("11-board-with-danger-report")
        await page.keyboard.press("Escape")
        await expect(card.locator(".card-open")).to_be_focused()
        await page.keyboard.press("Enter")
        await expect(heading).to_have_text("कविता कुमारी")
    # A claim that arrives now is offered as the next one; after it none are left, and she is told so.
    await save(5, "IMMUNISATION", "Anjali ko teeka laga", services_given=["vaccine_given"])
    await report.get_by_role("button", name="अगला दावा").click()
    await expect(heading).to_have_text("अंजलि")
    while await approve.count():
        await approve.click()
        await page.wait_for_timeout(400)
    await expect(report.locator(".report-flash")).to_contain_text("बाकी नहीं")
    await shot("12-none-left")
    await report.get_by_role("button", name="रिपोर्ट बंद करें").last.click()
    await expect(report).to_have_count(0)
    await shot("13-board", full=True)
    await asha_context.close()
    await anm_context.close()
    print("OK review loop", width)


async def main():
    if OUT:
        OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch()
                for width, height in ((1440, 900), (390, 844)):
                    await run(browser, width, height, errors)
                await browser.close()
            assert not errors, f"page errors: {errors}"
        finally:
            server.terminate()
            server.wait()


asyncio.run(main())
