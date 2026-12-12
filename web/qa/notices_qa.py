"""The ASHA's inbox: bell, banner, grouped approvals, answering a question, Do Not Disturb, busy screens, offline. Headed Chrome at 390 and 1280.

Run from asha-didi/: `cd web && npm run build && cd .. && uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/notices_qa.py web/qa/notices`
Starts its own uvicorn (keys unset, throwaway DB) serving web/dist on a free port.
The notice endpoints are stood in for by this script (worker M's backend is tested by backend/tests): it keeps a list of notices, a live change feed,
and the claims' state, and answers /api/notices, /api/notices/read, /api/claims/{id}/reply, /api/changes, /api/events and /api/hisaab's lines.
Everything else is the real server. The Android plugin is stubbed with window.__noticeStub.
"""
import asyncio
import json
import os
import re
import urllib.request
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright, expect

from engine_mode_qa import BASE, PHONE, start_server

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "notices").resolve()
DESKTOP = {"viewport": {"width": 1280, "height": 800}, "device_scale_factor": 1}
ASHA = "localStorage.setItem('asha-didi:role', 'asha'); localStorage.setItem('asha-didi:lang', 'hi'); localStorage.setItem('asha-didi:tour-seen', '1');"
# The page's speech engine: says what window.__fakeSpeech holds, or waits forever while window.__hang is set.
SPEECH = """
window.__fakeSpeech = [];
window.__played = 0;
const start = AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start = function (...args) { window.__played += 1; return start.apply(this, args); };
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function (...args) { window.__played += 1; return play.apply(this, args); };
if (window.speechSynthesis) window.speechSynthesis.speak = () => { window.__played += 1; };
class FakeRecognition {
  start() {
    setTimeout(() => {
      this.onstart?.();
      if (window.__hang) return;
      const text = window.__fakeSpeech.shift();
      if (text === undefined) { this.onerror?.({ error: "no-speech" }); this.onend?.(); return; }
      setTimeout(() => { this.onspeechstart?.(); this.onresult?.({ results: [{ 0: { transcript: text }, isFinal: true }] }); this.onspeechend?.(); }, 150);
    }, 40);
  }
  stop() { setTimeout(() => this.onend?.(), 20); }
  abort() {}
}
window.SpeechRecognition = window.webkitSpeechRecognition = FakeRecognition;
"""
# The Android plugin, as the page sees it. __dnd and __permission can be changed while the page runs.
STUB = """
window.__dnd = false; window.__permission = 'granted'; window.__watched = [];
window.__noticeStub = {
  state: async () => ({ dnd: window.__dnd, permission: window.__permission }),
  requestPermission: async () => { window.__permission = 'granted'; return { permission: 'granted' }; },
  watch: async (options) => { window.__watched.push(options); },
  addListener: async () => ({ remove() {} }),
};
"""
PEOPLE = [("Lalita Devi", "ललिता देवी", 1), ("Neelam Devi", "नीलम देवी", 2), ("Kavita Kumari", "कविता कुमारी", 3)]


class Fake:
    """The server's notice side, in a dict."""

    def __init__(self):
        self.items, self.events, self.cursor, self.next_id = [], [], 0, 1
        self.reads, self.replies = [], []
        self.lines = {}  # claim line id -> overrides for /api/hisaab
        self.reply_status = 200
        self.down = False  # the network is gone: routes stand in for the server, so they must fail too

    def arrive(self, kind, person=0, amount=225, note=None, line=None, visit_type="ANC", at=None):
        name, name_hi, household = PEOPLE[person]
        line = line or 9000 + self.next_id
        self.items.append({
            "id": self.next_id, "kind": kind, "visit_id": self.next_id, "household_id": household, "name": name, "name_hi": name_hi,
            "visit_type": visit_type, "line_ids": [line], "amount": amount, "note": note, "reply": None,
            "created_at": at or datetime.now().isoformat(timespec="seconds"), "read": False,
        })
        self.lines[line] = {"status": "queried" if kind == "query" else "approved", "note": note, "reply": None}
        for kind_ in ("notice", "claim"):
            self.cursor += 1
            self.events.append({"cursor": self.cursor, "type": kind_, "id": self.next_id if kind_ == "notice" else line,
                                "at": datetime.now().isoformat(timespec="seconds")})
        self.next_id += 1

    def feed(self):
        items = sorted(self.items, key=lambda item: -item["id"])
        return {"unread": sum(not item["read"] for item in items), "items": items}


async def wire(context, fake):
    async def notices(route):
        await route.fulfill(json=fake.feed())

    async def read(route):
        ids = json.loads(route.request.post_data)["ids"]
        fake.reads.append(ids)
        for item in fake.items:
            item["read"] = item["read"] or item["id"] in ids
        await route.fulfill(json={"unread": fake.feed()["unread"]})

    async def reply(route):
        if fake.down:
            await route.abort("internetdisconnected")
            return
        line = int(re.search(r"/claims/(\d+)/reply", route.request.url).group(1))
        text = json.loads(route.request.post_data)["text"]
        if fake.reply_status != 200 or fake.lines.get(line, {}).get("status") != "queried":
            await route.fulfill(status=fake.reply_status if fake.reply_status != 200 else 409, json={"error": "not queried"})
            return
        fake.replies.append((line, text))
        fake.lines[line].update(status="awaiting_anm", reply=text)
        for item in fake.items:
            if line in item["line_ids"]:
                item["reply"] = text
        fake.cursor += 1
        fake.events.append({"cursor": fake.cursor, "type": "claim", "id": line, "at": datetime.now().isoformat(timespec="seconds")})
        await route.fulfill(json={"id": line, "status": "awaiting_anm", "reply": text})

    async def changes(route):
        since = re.search(r"since=(\d+)", route.request.url)
        events = [e for e in fake.events if since and e["cursor"] > int(since.group(1))]
        await route.fulfill(json={"cursor": fake.cursor, "events": [{k: e[k] for k in ("type", "id", "at")} for e in events]})

    async def hisaab(route):
        try:
            data = await (await route.fetch()).json()
        except Exception:  # the page closed while the real server was answering
            return
        template = {"visit_id": 1, "code": "JSY_ANC", "amount": 225, "created_at": datetime.now().isoformat(timespec="seconds")}
        shown = [{**template, "id": line, "household_id": PEOPLE[i % 3][2], "name": PEOPLE[i % 3][0], **state}
                 for i, (line, state) in enumerate(fake.lines.items())]
        data["lines"] = shown + data["lines"]
        await route.fulfill(json=data)

    await context.route(re.compile(r"/api/notices(\?.*)?$"), notices)
    await context.route("**/api/notices/read", read)
    await context.route("**/api/claims/*/reply", reply)
    await context.route(re.compile(r"/api/changes"), changes)
    await context.route(re.compile(r"/api/events"), lambda route: route.fulfill(status=404, body=""))
    await context.route("**/api/hisaab", hisaab)


async def open_app(browser, fake, errors, name, options=PHONE, path="", before=None):
    context = await browser.new_context(**options, permissions=["microphone"])
    for script in (ASHA, SPEECH, STUB):
        await context.add_init_script(script)
    await wire(context, fake)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(f"{name}: {err}"))
    if before:
        await before(page)
    await page.goto(f"{BASE}/?demo={name}{path}")
    await page.wait_for_selector(".mic-button, .desktop-voice", timeout=20_000)
    await page.wait_for_timeout(800)
    return context, page


async def shot(page, name):
    await page.wait_for_timeout(300)
    await page.screenshot(path=str(OUT / f"{name}.png"))
    print("screenshot", name)


async def no_banner(page, ms=2500):
    """Long enough for the live feed's poll to have found the notice."""
    await page.wait_for_timeout(ms)
    assert await page.locator(".notice-banner").count() == 0, "a banner appeared"


async def arrival(browser, errors):
    """An approval and a question arrive live: one banner each, the bell counts them, a tap opens them. Nothing is spoken."""
    fake = Fake()
    fake.arrive("approved", 0, 225, at="2026-12-01T09:00:00")  # already there on load, read
    fake.items[0]["read"] = True
    fake.arrive("query", 1, 0, note="BP kitna tha? Kya khoon ki jaanch hui?", at="2026-12-01T10:00:00")  # unread on load: never a banner
    context, page = await open_app(browser, fake, errors, "arrival")
    await expect(page.locator(".notice-count")).to_have_text("1")
    await no_banner(page, 1500)
    await expect(page.locator(".notice-bell")).to_have_attribute("aria-label", re.compile("1"))

    fake.arrive("approved", 2, 450)
    await expect(page.locator(".notice-banner")).to_contain_text("₹450", timeout=8000)
    await expect(page.locator(".notice-count")).to_have_text("2")
    await shot(page, "01-banner-approved")
    box = await page.locator(".notice-banner").bounding_box()
    dock = await page.locator(".mic-button").bounding_box()
    assert box["y"] + box["height"] < dock["y"], "the banner reaches the mic"
    await page.locator(".notice-banner").click()
    await expect(page.locator("dialog.sheet[open]")).to_be_visible()
    await expect(page.locator(".notice-row")).to_have_count(3)
    await expect(page.locator(".notice-tag--approved").first).to_be_visible()
    await shot(page, "02-inbox")
    await expect(page.locator(".notice-count")).to_have_count(0)  # opening it reads them
    await page.wait_for_timeout(500)
    assert fake.reads, "nothing was marked read"
    await page.keyboard.press("Escape")
    await expect(page.locator("dialog.sheet[open]")).to_have_count(0)

    fake.arrive("query", 0, 225, note="Haemoglobin ki report kahan hai?", visit_type="ANC")
    await expect(page.locator(".notice-banner")).to_contain_text("ललिता देवी", timeout=8000)
    await expect(page.locator(".notice-banner")).to_contain_text("सवाल")
    assert await page.evaluate("window.__played") == 0, "a notice was spoken"
    await page.locator(".notice-banner").click()
    await expect(page.locator("#notice-answer")).to_be_visible()
    await expect(page.locator(".notice-quote")).to_contain_text("Haemoglobin")
    await context.close()


async def answering(browser, errors):
    """Answer a question by typing and by voice; a failed send keeps the words; the hisaab follows without a reload."""
    fake = Fake()
    fake.arrive("query", 0, 225, note="Kya BP dobara naapa gaya?", line=9101, at="2026-12-01T10:00:00")
    fake.items[0]["read"] = True
    context, page = await open_app(browser, fake, errors, "answering", path="#/hisaab")
    await expect(page.locator(".claim-query")).to_have_count(1, timeout=10_000)
    await expect(page.locator(".claim-list .status--queried")).to_be_visible()
    await page.locator(".claim-query").scroll_into_view_if_needed()
    await page.evaluate("window.scrollBy(0, 120)")
    await shot(page, "03-hisaab-queried")
    await page.get_by_role("button", name="जवाब दीजिए").click()
    await expect(page.locator("#notice-answer")).to_be_visible()
    await expect(page.locator(".notice-quote")).to_contain_text("Kya BP")
    await expect(page.get_by_role("button", name="हाँ", exact=True)).to_be_visible()  # a yes or no question
    await shot(page, "04-answer-empty")

    # a tap on the mic listens right here, no orb
    await page.evaluate("window.__fakeSpeech.push('haan dobara naapa tha')")
    await page.get_by_role("button", name="बोलकर लिखिए").click()
    await expect(page.locator("#notice-answer")).to_have_value("haan dobara naapa tha", timeout=8000)
    assert await page.locator(".stage, .orb-stage").count() == 0
    # a one-tap answer fills the box
    await page.get_by_role("button", name="देखकर बताऊँगी").click()
    await expect(page.locator("#notice-answer")).to_have_value("देखकर बताऊँगी")
    await page.locator("#notice-answer").fill("Haan, 130/90 aaya, report kal dungi")

    # the send fails: the words stay, in the box and after closing the sheet
    fake.reply_status = 500
    await page.get_by_role("button", name="जवाब भेजिए").click()
    await expect(page.locator(".notice-error")).to_be_visible()
    await expect(page.locator("#notice-answer")).to_have_value("Haan, 130/90 aaya, report kal dungi")
    await shot(page, "05-answer-failed")
    await page.keyboard.press("Escape")
    await page.get_by_role("button", name="जवाब दीजिए").click()
    await expect(page.locator("#notice-answer")).to_have_value("Haan, 130/90 aaya, report kal dungi")

    fake.reply_status = 200
    await page.get_by_role("button", name="जवाब भेजिए").click()
    await expect(page.locator(".notice-sent")).to_contain_text("जवाब भेज दिया")
    assert fake.replies == [(9101, "Haan, 130/90 aaya, report kal dungi")], fake.replies
    await shot(page, "06-answer-sent")
    await page.keyboard.press("Escape")
    await expect(page.locator(".claim-query")).to_have_count(0)  # no reload
    await expect(page.locator(".claim-list .status--queried")).to_have_count(0)
    await expect(page.locator(".claim-reply")).to_contain_text("130/90")

    # an approval moves the hisaab line without a reload
    before = await page.locator(".claim-list .status--approved").count()
    fake.arrive("approved", 1, 300, line=9102)
    await expect(page.locator(".claim-list .status--approved")).to_have_count(before + 1, timeout=8000)
    await context.close()


async def grouped(browser, errors):
    """Three approvals together are one banner and one row, which opens to the names."""
    fake = Fake()
    context, page = await open_app(browser, fake, errors, "grouped")
    for person, amount in ((0, 225), (1, 225), (2, 225)):
        fake.arrive("approved", person, amount)
    await expect(page.locator(".notice-banner")).to_have_text("3 दावे मंज़ूर, ₹675", timeout=8000)
    await shot(page, "07-banner-group")
    await page.locator(".notice-banner").click()
    await expect(page.locator(".notice-row")).to_have_count(1)
    await expect(page.locator(".notice-row")).to_contain_text("3 दावे मंज़ूर, ₹675")
    await page.get_by_role("button", name="नाम देखिए").click()
    await expect(page.locator(".notice-names li")).to_have_count(3)
    await expect(page.locator(".notice-names")).to_contain_text("ललिता देवी")
    await shot(page, "08-group-open")
    await context.close()


async def quiet(browser, errors):
    """Do Not Disturb and a busy screen: only the bell count changes."""
    fake = Fake()
    context, page = await open_app(browser, fake, errors, "quiet")
    await page.evaluate("window.__dnd = true")
    fake.arrive("query", 0, 225, note="Report bhejiye")
    await expect(page.locator(".notice-count")).to_have_text("1", timeout=8000)
    await no_banner(page, 1500)
    await shot(page, "09-dnd-count-only")
    assert await page.evaluate("window.__played") == 0, "Do Not Disturb: something was spoken"
    await page.evaluate("window.__dnd = false")

    # listening
    await page.evaluate("window.__hang = true")
    await page.locator(".mic-button").click()
    await expect(page.locator(".mic-button")).to_have_attribute("aria-pressed", "true", timeout=8000)
    fake.arrive("approved", 1, 225)
    await expect(page.locator(".notice-count")).to_have_text("2", timeout=8000)
    await no_banner(page, 1500)
    await page.locator(".mic-button").click()  # stop listening
    await page.evaluate("window.__hang = false")

    # an example open (the sheet also covers the screen)
    await page.get_by_role("button", name="बोलने के उदाहरण देखिए").click()
    await expect(page.locator("dialog.sheet[open]")).to_be_visible()
    fake.arrive("approved", 2, 225)
    await page.wait_for_timeout(2500)
    assert await page.locator(".notice-banner").count() == 0
    await page.keyboard.press("Escape")
    await expect(page.locator(".notice-count")).to_have_text("3", timeout=8000)
    await context.close()


async def draft_quiet(browser, errors):
    """A visit draft left open on screen is busy too."""
    fake = Fake()
    context, page = await open_app(browser, fake, errors, "draft-quiet")
    await page.get_by_role("button", name="अपनी बात लिखिए").click()
    await page.locator("#visit-text").fill("Lalita ko aaj dekha, chaar mahine, BP 120/80")
    await page.locator("form.transcript-form button[type=submit]").click()
    await expect(page.locator(".readback, .draft-question").first).to_be_visible(timeout=15_000)
    await page.wait_for_timeout(1500)
    fake.arrive("approved", 0, 225)
    await expect(page.locator(".notice-count")).to_have_text("1", timeout=8000)
    await no_banner(page, 1500)
    await shot(page, "10-draft-open-count-only")
    await context.close()


async def offline(browser, errors):
    """Offline: the cached inbox opens; an answer that cannot go is kept."""
    fake = Fake()
    fake.arrive("query", 0, 225, note="Weight kitna tha?", line=9201)
    fake.arrive("approved", 1, 300)
    context, page = await open_app(browser, fake, errors, "offline")
    await expect(page.locator(".notice-count")).to_have_text("2", timeout=8000)
    await context.set_offline(True)
    fake.down = True
    await page.wait_for_timeout(600)
    await page.locator(".notice-bell").click()
    await expect(page.locator(".notice-row")).to_have_count(2)
    await expect(page.locator(".notice-note")).to_contain_text("इंटरनेट बंद")
    await shot(page, "11-offline-inbox")
    await page.locator("button.notice-row-main").first.click()
    await page.locator("#notice-answer").fill("Teen kilo chaar sau")
    await page.get_by_role("button", name="जवाब भेजिए").click()
    await expect(page.locator(".notice-error")).to_be_visible()
    await expect(page.locator("#notice-answer")).to_have_value("Teen kilo chaar sau")
    await shot(page, "12-offline-answer-kept")
    await context.set_offline(False)
    fake.down = False
    await page.wait_for_timeout(500)
    await page.get_by_role("button", name="जवाब भेजिए").click()
    await expect(page.locator(".notice-sent")).to_be_visible()
    assert fake.replies == [(9201, "Teen kilo chaar sau")], fake.replies
    await context.close()


async def native(browser, errors):
    """The Android plugin: told what to watch, offers the notification permission only from the inbox, and a catch-up raises no banners."""
    fake = Fake()
    fake.arrive("approved", 0, 225)
    fake.items[0]["read"] = True

    async def ask(page):
        await page.add_init_script("window.__permission = 'prompt'; window.__asked = 0;")

    context, page = await open_app(browser, fake, errors, "native", before=ask)
    await page.evaluate("window.__permission = 'prompt'")
    await page.wait_for_timeout(800)
    watched = await page.evaluate("window.__watched")
    assert watched and watched[-1]["known"] == 1 and watched[-1]["url"].endswith("/api/notices"), watched
    assert "{count}" in watched[-1]["labels"]["approved"], watched[-1]["labels"]
    assert await page.evaluate("window.__permission") == "prompt", "permission asked before the inbox"
    await page.locator(".notice-bell").click()
    button = page.get_by_role("button", name="फ़ोन पर भी सूचना पाइए")
    await expect(button).to_be_visible()
    await shot(page, "13-inbox-phone-ask")
    await button.click()
    await expect(button).to_have_count(0)
    await page.keyboard.press("Escape")

    # back from the background: what arrived meanwhile is counted, not announced
    await page.evaluate("Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' }); document.dispatchEvent(new Event('visibilitychange'))")
    for person in (0, 1, 2):
        fake.arrive("approved", person, 225)
    await page.evaluate("Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' }); document.dispatchEvent(new Event('visibilitychange'))")
    await expect(page.locator(".notice-count")).to_have_text("3", timeout=8000)
    await no_banner(page, 5000)
    fake.arrive("approved", 0, 100)
    await expect(page.locator(".notice-banner")).to_be_visible(timeout=15_000)  # the next one is announced again
    await context.close()


async def screens(browser, errors):
    """Desktop and Hinglish and English at 390, for the eye."""
    fake = Fake()
    fake.arrive("approved", 0, 225, at="2026-12-01T09:00:00")
    fake.arrive("query", 1, 0, note="Kya BP dobara naapa gaya? Report bhi bhejiye.", at="2026-12-01T10:00:00")
    context, page = await open_app(browser, fake, errors, "desktop", options=DESKTOP)
    await expect(page.locator(".notice-count")).to_have_text("2")
    fake.arrive("approved", 2, 450)
    await expect(page.locator(".notice-banner")).to_be_visible(timeout=8000)
    await shot(page, "14-desktop-banner")
    await page.locator(".notice-banner").click()
    await shot(page, "15-desktop-inbox")
    await context.close()

    for lang in ("en", "hinglish"):
        fake = Fake()
        fake.arrive("query", 1, 0, note="Kya BP dobara naapa gaya?")
        fake.arrive("approved", 0, 225)
        context = await browser.new_context(**PHONE, permissions=["microphone"])
        await context.add_init_script(ASHA.replace("'hi'", f"'{lang}'"))
        await context.add_init_script(SPEECH)
        await wire(context, fake)
        page = await context.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        await page.goto(f"{BASE}/")
        await page.wait_for_selector(".mic-button")
        await page.locator(".notice-bell").click()
        await shot(page, f"16-inbox-{lang}")
        await context.close()


async def real_backend(browser, errors):
    """No stand-ins: the supervisor's approve and query go through the real server and reach the ASHA live; her answer reaches the supervisor."""
    def call(path, body=None):
        request = urllib.request.Request(
            f"{BASE}/api{path}", data=None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST",
            headers={"X-Demo-Workspace": "real", "Content-Type": "application/json", "X-ANM-PIN": os.environ.get("ANM_PIN", "")})
        return json.load(urllib.request.urlopen(request))

    context = await browser.new_context(**PHONE, permissions=["microphone"])
    for script in (ASHA, SPEECH, STUB):
        await context.add_init_script(script)
    page = await context.new_page()
    page.on("pageerror", lambda err: errors.append(f"real: {err}"))
    await page.goto(f"{BASE}/?demo=real")
    await page.wait_for_selector(".mic-button")
    await page.wait_for_timeout(1000)
    assert await page.locator(".notice-count").count() == 0
    waiting = [line for line in call("/anm/claims")["lines"] if line["status"] == "awaiting_anm"]
    assert len({line["visit_id"] for line in waiting}) >= 2, "the seeded village has no two visits waiting"
    one, two = waiting[0], next(line for line in waiting if line["visit_id"] != waiting[0]["visit_id"])
    call(f"/anm/claims/{one['id']}/approve", {})
    call(f"/anm/claims/{two['id']}/query", {"note": "BP kitna tha? Kya dobara naapa?"})
    await expect(page.locator(".notice-count")).to_have_text("2", timeout=10_000)
    await expect(page.locator(".notice-banner")).to_contain_text("सवाल", timeout=5000)  # the later of the two
    await page.locator(".notice-banner").click()  # a single question opens straight on its answer
    await expect(page.locator(".notice-quote")).to_contain_text("BP kitna tha")
    await page.get_by_role("button", name="हाँ", exact=True).click()
    await page.get_by_role("button", name="जवाब भेजिए").click()
    await expect(page.locator(".notice-sent")).to_be_visible(timeout=10_000)
    answered = [item for item in call("/anm/notices")["items"] if item["kind"] == "answered"]
    assert answered and answered[0]["reply"] == "हाँ", answered
    line = next(line for line in call("/anm/claims")["lines"] if line["id"] == two["id"])
    assert line["status"] == "awaiting_anm" and line["reply"] == "हाँ", line
    await page.get_by_role("button", name="सूचनाओं पर वापस").click()
    await expect(page.locator(".notice-tag--answered")).to_have_count(1)
    await expect(page.locator(".notice-tag--approved")).to_have_count(1)
    await shot(page, "17-real-inbox-answered")
    await context.close()


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="chrome", headless=False, args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                ])
                for check in (arrival, answering, grouped, quiet, draft_quiet, offline, native, real_backend, screens):
                    print("==", check.__name__)
                    await check(browser, errors)
                await browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
    assert not errors, errors
    print("notices_qa passed")


if __name__ == "__main__":
    asyncio.run(main())
