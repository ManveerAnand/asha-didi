"""Playwright E2E proof for the Capacitor Android native speech & settings bridge:
1. Hindi mic permission rationale appears on first native mic tap; declining/denying degrades cleanly to the tap checklist form without crashing.
2. Airplane mode (offline) on native Android uses OfflineSpeech plugin (hi-IN, preferOffline=true), streams partial text, feeds final Hindi transcript into the existing TypeScript NLU to populate the visit card, plays Bulbul clips (0 speechSynthesis), and makes 0 /api/stt or /api/converse calls.
Gemini mode records with getUserMedia (not the plugin), sends /api/stt engine=gemini and plays the streamed reply.
3. Online auto mode on native Android uses OfflineSpeech plugin before Sarvam / MediaRecorder.
4. Native Settings shows Offline Hindi voice pack button (invokes openOfflinePackSettings) and configurable Server URL (saves/resets custom tunnel URL).

Run:
    uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/native_android_qa.py
"""
import asyncio
import json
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
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}

NATIVE_CAPACITOR_MOCK = f"""
window.__nativeState = {{
  permission: "prompt",
  grantOnRequest: false,
  nextPartials: [],
  nextFinal: "",
  nextQueue: [],
  starts: [],
  stops: [],
  timers: [],
  packOpens: 0,
  listeners: {{ partial: [], final: [], error: [], end: [] }},
  browserTtsCalls: 0,
}};

if (window.speechSynthesis) {{
  const origSpeak = window.speechSynthesis.speak.bind(window.speechSynthesis);
  window.speechSynthesis.speak = (...args) => {{
    window.__nativeState.browserTtsCalls += 1;
    return origSpeak(...args);
  }};
}}

// Point native API base URL at our local QA uvicorn server so online/preload calls succeed.
try {{
  localStorage.setItem("asha-didi:api-base-url", "{BASE}");
}} catch (e) {{}}

window.androidBridge = {{}};
// the real app also has a Notice plugin (Do Not Disturb, background watch); this page stands in for it
window.__noticeStub = {{
  state: () => Promise.resolve({{ dnd: false, permission: "granted" }}),
  requestPermission: () => Promise.resolve({{ permission: "granted" }}),
  watch: () => Promise.resolve(),
  addListener: () => Promise.resolve({{ remove: () => Promise.resolve() }}),
}};
window.Capacitor = {{
  PluginHeaders: [
    {{
      name: "OfflineSpeech",
      methods: [
        {{ name: "isAvailable", rtype: "promise" }},
        {{ name: "checkPermissions", rtype: "promise" }},
        {{ name: "requestMicPermission", rtype: "promise" }},
        {{ name: "start", rtype: "promise" }},
        {{ name: "stop", rtype: "promise" }},
        {{ name: "whenUnmuted", rtype: "promise" }},
        {{ name: "openOfflinePackSettings", rtype: "promise" }},
        {{ name: "addListener", rtype: "callback" }},
        {{ name: "removeListener", rtype: "callback" }},
      ],
    }},
  ],
  nativePromise(pluginName, methodName, options) {{
    const st = window.__nativeState;
    if (pluginName !== "OfflineSpeech") return Promise.reject(new Error("unknown plugin"));
    if (methodName === "isAvailable") {{
      return Promise.resolve({{
        available: true,
        onDevice: true,
        hindiInstalled: true,
        hindiSupported: true,
        permission: st.permission,
        sdkInt: 34,
      }});
    }}
    if (methodName === "checkPermissions") {{
      return Promise.resolve({{ microphone: st.permission }});
    }}
    if (methodName === "requestMicPermission") {{
      st.permission = st.grantOnRequest ? "granted" : "denied";
      return Promise.resolve({{ granted: st.grantOnRequest, permission: st.permission }});
    }}
    if (methodName === "openOfflinePackSettings") {{
      st.packOpens += 1;
      return Promise.resolve({{ opened: true, triggeredDownload: true, target: "google_offline_pack" }});
    }}
    if (methodName === "whenUnmuted") return Promise.resolve();
    if (methodName === "stop") {{
      st.stops.push(options || {{}});
      while (st.timers.length) clearTimeout(st.timers.pop());
      return Promise.resolve();
    }}
    if (methodName === "start") {{
      if (st.permission !== "granted") {{
        return Promise.reject(new Error("not-allowed"));
      }}
      while (st.timers.length) clearTimeout(st.timers.pop());
      st.starts.push(options || {{}});
      const nextItem = st.nextQueue.length ? st.nextQueue.shift() : {{ partials: [...st.nextPartials], finalText: st.nextFinal }};
      st.nextPartials = [];
      st.nextFinal = "";
      const partials = nextItem.partials || [];
      const finalText = nextItem.finalText || "";
      const t1 = setTimeout(() => {{
        for (const p of partials) {{
          for (const cb of [...st.listeners.partial]) cb({{ text: p }});
        }}
        const t2 = setTimeout(() => {{
          if (finalText) {{
            for (const cb of [...st.listeners.final]) cb({{ text: finalText, alternatives: [finalText] }});
          }} else {{
            for (const cb of [...st.listeners.error]) cb({{ code: "no-speech", nativeCode: 7, message: "No speech" }});
          }}
          for (const cb of [...st.listeners.end]) cb({{ reason: finalText ? "results" : "no-speech" }});
        }}, 120);
        st.timers.push(t2);
      }}, 80);
      st.timers.push(t1);
      return Promise.resolve({{ started: true, onDevice: true }});
    }}
    return Promise.reject(new Error("unimplemented: " + methodName));
  }},
  nativeCallback(pluginName, methodName, options, callback) {{
    const st = window.__nativeState;
    if (pluginName === "OfflineSpeech" && methodName === "addListener") {{
      const ev = options && options.eventName;
      if (ev && st.listeners[ev]) st.listeners[ev].push(callback);
      return "cb_" + Math.random().toString(36).slice(2);
    }}
    if (pluginName === "OfflineSpeech" && methodName === "removeListener") {{
      const ev = options && options.eventName;
      if (ev && st.listeners[ev]) {{
        const idx = st.listeners[ev].indexOf(callback);
        if (idx >= 0) st.listeners[ev].splice(idx, 1);
      }}
      return "";
    }}
    return "";
  }},
  addListener(pluginName, eventName, callback) {{
    const st = window.__nativeState;
    if (pluginName === "OfflineSpeech" && st.listeners[eventName]) {{
      st.listeners[eventName].push(callback);
    }}
    return Promise.resolve({{
      remove() {{
        const list = st.listeners[eventName];
        if (!list) return Promise.resolve();
        const idx = list.indexOf(callback);
        if (idx >= 0) list.splice(idx, 1);
        return Promise.resolve();
      }},
    }});
  }},
}};
"""


def start_server(temp: str):
    env = {
        **os.environ,
        "STATIC_DIR": str(ROOT / "web" / "dist"),
        "DB_DIR": temp,
        "INDICF5_URL": "http://127.0.0.1:9",  # a sidecar running on this laptop must not answer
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


async def run_checks():
    with tempfile.TemporaryDirectory() as temp:
        server = start_server(temp)
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(args=[
                    "--use-fake-device-for-media-stream",
                    "--use-fake-ui-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required",
                ])

                context = await browser.new_context(**PHONE, bypass_csp=True)
                await context.add_init_script(NATIVE_CAPACITOR_MOCK)
                await context.add_init_script(
                    "localStorage.setItem('asha-didi:tour-seen','1'); localStorage.setItem('asha-didi:lang','hi');"
                )

                page = await context.new_page()
                page_errors = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                stt_calls = []
                converse_calls = []
                page.on("request", lambda req: (
                    stt_calls.append(req.url) if "/api/stt" in req.url else None,
                    converse_calls.append(req.url) if "/api/converse" in req.url else None,
                ))

                await page.goto(f"{BASE}/?demo=native-qa", wait_until="networkidle")
                await expect(page.get_by_text("आज के घर")).to_be_visible(timeout=10000)

                # --- TEST 1: Native mic permission rationale in Hindi & denial degrades to tap form ---
                mic = page.locator('[data-tour="orb"]')
                await mic.click()
                await expect(page.get_by_role("heading", name="माइक की अनुमति चाहिए")).to_be_visible(timeout=5000)
                await expect(page.get_by_text("आवाज़ से घर की जाँच लिखने के लिए माइक की अनुमति दीजिए")).to_be_visible()

                # Deny mic permission when requested -> must degrade to offline tap form without crash
                await page.get_by_role("button", name="माइक की अनुमति दें").click()
                await expect(page.get_by_text("ऑफ़लाइन घर की जाँच")).to_be_visible(timeout=5000)
                await expect(page.get_by_text("घर का नाम चुनिए")).to_be_visible(timeout=5000)
                assert not page_errors, f"Unexpected page errors on mic denial: {page_errors}"
                print("OK TEST 1 (Hindi mic rationale + denial degrades cleanly to tap form)")

                # Close checklist sheet
                await page.get_by_role("button", name="बंद करें").click()

                # --- TEST 2: Airplane mode -> OfflineSpeechPlugin -> TS NLU -> visit fills in ---
                await context.set_offline(True)
                await page.evaluate("""() => {
                  window.__nativeState.permission = "granted";
                  window.__nativeState.nextQueue = [
                    {
                      partials: ["ललिता देवी, चार महीने"],
                      finalText: "ललिता देवी, चार महीने की गर्भवती, बीपी 130/85, आयरन की गोली दी",
                    },
                  ];
                }""")
                stt_before = len(stt_calls)
                converse_before = len(converse_calls)

                await mic.click()
                dialog = page.get_by_role("dialog", name="ऑफ़लाइन घर की जाँच")
                await expect(dialog).to_be_visible(timeout=8000)
                await expect(dialog.get_by_role("heading", name="ललिता देवी")).to_be_visible(timeout=5000)
                await expect(dialog.get_by_text("4 महीने")).to_be_visible(timeout=5000)
                await expect(dialog.locator(".reading").filter(has_text="130/85")).to_be_visible(timeout=5000)
                await expect(dialog.locator(".tag").filter(has_text="आयरन की गोली")).to_be_visible(timeout=5000)

                starts = await page.evaluate("() => window.__nativeState.starts")
                assert len(starts) >= 1, f"Expected OfflineSpeech.start call, got {starts}"
                assert starts[0]["lang"] == "hi-IN" and starts[0]["preferOffline"] is True, f"Unexpected start opts: {starts[0]}"
                assert len(stt_calls) == stt_before, f"Unexpected /api/stt call in airplane mode: {stt_calls}"
                assert len(converse_calls) == converse_before, f"Unexpected /api/converse call in airplane mode: {converse_calls}"
                browser_tts = await page.evaluate("() => window.__nativeState.browserTtsCalls")
                assert browser_tts == 0, f"Browser speechSynthesis must remain 0, got {browser_tts}"
                print("OK TEST 2 (Airplane mode: OfflineSpeechPlugin hi-IN -> TS NLU -> visit populated, 0 API/TTS calls)")

                await dialog.get_by_role("button", name="बंद करें").click()

                # --- TEST 3: Online auto mode uses OfflineSpeechPlugin FIRST before Sarvam /api/stt ---
                await context.set_offline(False)
                starts_before = await page.evaluate("() => window.__nativeState.starts.length")
                await page.evaluate("""() => {
                  window.__nativeState.nextQueue = [
                    {
                      partials: ["ललिता देवी का बीपी"],
                      finalText: "ललिता देवी, चार महीने की गर्भवती, बीपी 120/80, आयरन की गोली दी",
                    },
                  ];
                }""")
                stt_before = len(stt_calls)
                await mic.click()
                draft_region = page.get_by_role("region", name="घर की जाँच")
                await expect(draft_region).to_be_visible(timeout=10000)
                await expect(draft_region.get_by_role("heading", name="ललिता देवी")).to_be_visible(timeout=5000)
                await expect(draft_region.get_by_text("4 महीने")).to_be_visible(timeout=5000)
                await expect(draft_region.get_by_text("आयरन की गोली")).to_be_visible(timeout=5000)
                starts_after = await page.evaluate("() => window.__nativeState.starts.length")
                assert starts_after > starts_before, f"Expected native plugin in auto online mode too ({starts_before} -> {starts_after})"
                assert len(stt_calls) == stt_before, f"Auto mode on native should use plugin before /api/stt, got {stt_calls}"
                print("OK TEST 3 (Online auto mode: uses OfflineSpeechPlugin before /api/stt)")

                # --- TEST 4: Native Settings -> Offline Hindi pack button & Server URL config ---
                await page.route(
                    "https://demo-tunnel.trycloudflare.com/api/health",
                    lambda route: route.fulfill(
                        status=200,
                        headers={"Access-Control-Allow-Origin": "*"},
                        content_type="application/json",
                        body='{"ok":true}',
                    ),
                )
                await page.route(
                    "https://dead-tunnel.trycloudflare.com/api/health",
                    lambda route: route.abort("failed"),
                )

                if await page.locator(".stage-close").count():  # orb mode opens only on a hold; a tap leaves the plain screen
                    await page.locator(".stage-close").click()
                await page.get_by_role("button", name="सेटिंग्स और भाषा").click()
                await expect(page.get_by_role("heading", name="ऑफ़लाइन हिंदी आवाज़ पैक")).to_be_visible(timeout=5000)
                await page.get_by_role("button", name="हिंदी पैक डाउनलोड खोलें").click()
                await expect(page.get_by_text("फ़ोन की भाषा सेटिंग खुल गई है")).to_be_visible(timeout=5000)
                pack_opens = await page.evaluate("() => window.__nativeState.packOpens")
                assert pack_opens == 1, f"Expected 1 openOfflinePackSettings call, got {pack_opens}"

                await expect(page.get_by_role("heading", name="सर्वर का पता")).to_be_visible(timeout=5000)
                url_input = page.get_by_role("textbox", name="सर्वर का पता")
                # Short Cloudflare slug expands automatically & validates /api/health
                await url_input.fill("demo-tunnel")
                await expect(page.get_by_text("पूरा पता: https://demo-tunnel.trycloudflare.com")).to_be_visible(timeout=5000)
                await page.get_by_role("button", name="पता सुरक्षित करें").click()
                await expect(page.get_by_text("सर्वर का पता बदल गया।")).to_be_visible(timeout=5000)
                saved_url = await page.evaluate("() => localStorage.getItem('asha-didi:api-base-url')")
                assert saved_url == "https://demo-tunnel.trycloudflare.com", f"Unexpected saved URL: {saved_url}"

                # Unreachable URL is rejected and keeps the working saved URL intact
                await url_input.fill("dead-tunnel")
                await page.get_by_role("button", name="पता सुरक्षित करें").click()
                await expect(page.get_by_text("इस पते पर सर्वर नहीं मिला")).to_be_visible(timeout=5000)
                still_saved = await page.evaluate("() => localStorage.getItem('asha-didi:api-base-url')")
                assert still_saved == "https://demo-tunnel.trycloudflare.com", f"Unreachable URL overwrote saved URL: {still_saved}"

                # --- TEST 5: Local-only mode -> "View earning" opens Hisaab screen, never asks "किसके घर से आ रही हैं?" ---
                await page.locator('[data-engine-mode="local"]').click()
                await page.get_by_role("button", name="बंद करें").click()
                await page.get_by_role("link", name="आशा दीदी").click()
                await page.locator('[data-tour="earnings"]').click()
                await expect(page.get_by_role("heading", name="मेरा हिसाब")).to_be_visible(timeout=5000)
                assert await page.get_by_text("किसके घर से आ रही हैं").count() == 0, "View earning should not trigger visit missing-name prompt"
                assert not page_errors, f"Unexpected page errors: {page_errors}"
                print("OK TEST 4 & 5 (Native Settings: tunnel slug + /api/health validation + local-only View earnings)")

                await context.close()

                # --- TEST 6: True Local mode on native Android -> keeps engine-mode='local', talks to free register APIs with 0 AI/voice calls ---
                context6 = await browser.new_context(**PHONE, bypass_csp=True)
                await context6.add_init_script(NATIVE_CAPACITOR_MOCK)
                await context6.add_init_script(
                    """
                    if (!localStorage.getItem('asha-didi:test6-init')) {
                      localStorage.setItem('asha-didi:test6-init', '1');
                      localStorage.setItem('asha-didi:tour-seen', '1');
                      localStorage.setItem('asha-didi:lang', 'hi');
                      localStorage.setItem('asha-didi:engine-mode', 'local');
                      localStorage.setItem('asha-didi:api-base-url', 'http://127.0.0.1:9');
                    }
                    """
                )
                page6 = await context6.new_page()
                page6_errors = []
                page6.on("pageerror", lambda err: page6_errors.append(str(err)))
                forbidden6 = []
                page6.on("request", lambda req: (
                    forbidden6.append(f"{req.method} {req.url}")
                    if any(ep in req.url for ep in ("/api/stt", "/api/tts", "/api/converse"))
                    else None
                ))

                await page6.goto(f"{BASE}/?demo=native-qa-local-mode", wait_until="domcontentloaded")
                await expect(page6.locator(".brand")).to_be_visible(timeout=10000)
                await expect(page6.get_by_text("सिर्फ़ फ़ोन मोड। कोई ऑनलाइन कॉल नहीं")).to_be_visible(timeout=5000)

                await page6.get_by_role("button", name="सेटिंग्स और भाषा").click()
                url_input6 = page6.get_by_role("textbox", name="सर्वर का पता")
                await url_input6.fill(BASE)
                await page6.get_by_role("button", name="पता सुरक्षित करें").click()
                await expect(page6.get_by_text("सर्वर का पता बदल गया।")).to_be_visible(timeout=8000)
                mode_after = await page6.evaluate("() => localStorage.getItem('asha-didi:engine-mode')")
                assert mode_after == "local", f"Saving Server URL must preserve engine-mode='local', got {mode_after}"

                await page6.get_by_role("button", name="बंद करें").click()
                await expect(page6.get_by_text("सुनीता देवी").first).to_be_visible(timeout=10000)
                await expect(page6.locator('[data-tour="earnings"]')).to_contain_text("₹", timeout=10000)

                await page6.locator('a[href="#/ghar/1"]').first.click()
                await expect(page6.get_by_role("heading", name="सुनीता देवी", level=1)).to_be_visible(timeout=10000)
                await expect(page6.get_by_text("अगली जाँच")).to_be_visible(timeout=10000)

                # The claims link needs a supervisor: sign in as one (already scanned this session) and open it.
                await page6.evaluate("localStorage.setItem('asha-didi:role', 'supervisor'); sessionStorage.setItem('asha-didi:greeted', '1'); history.replaceState(null, '', location.pathname + location.search + '#/anm')")
                await page6.reload()
                await expect(page6.get_by_role("heading", name="महीने के दावे")).to_be_visible(timeout=10000)
                await expect(page6.locator(".anm-card").first).to_be_visible(timeout=10000)

                assert forbidden6 == [], f"Local mode made forbidden AI/voice calls: {forbidden6}"
                assert not page6_errors, f"Unexpected page errors in TEST 6: {page6_errors}"
                print("OK TEST 6 (Local mode keeps engine-mode='local', loads Today/Hisaab/Household/Supervisor live, 0 AI/voice calls)")

                await context6.close()

                # --- TEST 7: Gemini mode on native Android records in the WebView, never starts the plugin ---
                manifest = (ROOT / "web/android/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
                for permission in ("RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS"):  # the WebView needs both for getUserMedia
                    assert f'"android.permission.{permission}"' in manifest, f"AndroidManifest lacks {permission}"

                speech = Path(temp) / "speech.wav"
                subprocess.run(["ffmpeg", "-v", "error", "-i",
                                str(next((ROOT / "backend" / "app" / "data" / "speech").glob("*.mp3"))),
                                "-af", "apad=pad_dur=4", "-ac", "1", "-ar", "16000", str(speech)], check=True)
                talker = await p.chromium.launch(args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                    f"--use-file-for-fake-audio-capture={speech}", "--autoplay-policy=no-user-gesture-required",
                ])
                context7 = await talker.new_context(
                    **PHONE, bypass_csp=True, permissions=["microphone"], service_workers="block")
                await context7.add_init_script(NATIVE_CAPACITOR_MOCK)
                await context7.add_init_script(
                    "window.__nativeState.permission = 'granted'; localStorage.setItem('asha-didi:tour-seen','1');"
                    "localStorage.setItem('asha-didi:lang','hi'); localStorage.setItem('asha-didi:engine-mode','gemini');"
                )
                stt_bodies, tts_bodies, voices = [], [], []

                async def gemini_stt(route):
                    stt_bodies.append(route.request.post_data_buffer or b"")
                    await route.fulfill(status=200, content_type="application/json", body=json.dumps(
                        {"transcript": "ललिता देवी, चार महीने की गर्भवती, बीपी 130/85, आयरन की गोली दी"}))

                async def gemini_tts(route):
                    tts_bodies.append(route.request.post_data_json)
                    await route.fulfill(status=200, content_type="audio/pcm;rate=24000", body=bytes(24000))

                await context7.route("**/api/stt", gemini_stt)
                await context7.route("**/api/tts", gemini_tts)
                page7 = await context7.new_page()
                page7.on("console", lambda msg: voices.append(msg.text) if msg.text.startswith("[voice]") else None)
                await page7.goto(f"{BASE}/?demo=native-qa-gemini", wait_until="networkidle")
                await page7.wait_for_timeout(1000)
                await page7.locator('[data-tour="orb"]').click()
                draft7 = page7.get_by_role("region", name="घर की जाँच")
                await expect(draft7.get_by_role("heading", name="ललिता देवी")).to_be_visible(timeout=30_000)
                await page7.wait_for_timeout(1500)

                assert stt_bodies and all(b'name="engine"\r\n\r\ngemini' in b for b in stt_bodies), "STT not tagged gemini"
                assert tts_bodies and all(b.get("engine") == "gemini" and b.get("stream") for b in tts_bodies), tts_bodies
                assert await page7.evaluate("() => window.__nativeState.starts.length") == 0, "plugin ran in Gemini mode"
                assert "[voice] gemini (stream)" in voices, f"streamed reply not played: {voices}"
                print("OK TEST 7 (Gemini mode: getUserMedia -> /api/stt engine=gemini -> streamed Gemini voice, no plugin)")

                await talker.close()
                await browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    asyncio.run(run_checks())
