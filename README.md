<p align="center"><img src="brand/readme-banner.png" alt="ASHA Didi: Visit boliye. Hisaab rakhiye. A voice-first register for India's ASHA health workers."></p>

<p align="center">
  <a href="https://asha.foldback.tech"><b>Try the web app</b></a> ·
  <a href="https://github.com/ManveerAnand/asha-didi/releases/latest"><b>Download for Android</b></a> ·
  <a href="https://youtu.be/gLcjyfe-vo0">Demo video (3 min)</a> ·
  <a href="docs/ASHA-Didi-pitch.pdf">Pitch deck</a>
</p>

<p align="center">
  <a href="https://github.com/ManveerAnand/asha-didi/actions/workflows/ci.yml"><img src="https://github.com/ManveerAnand/asha-didi/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://github.com/ManveerAnand/asha-didi/releases/latest"><img src="https://img.shields.io/github/v/release/ManveerAnand/asha-didi?label=Android&color=f97316" alt="Android release"></a>
  <img src="https://img.shields.io/badge/languages-Hindi%20·%20Hinglish%20·%20Bhojpuri-0f766e" alt="Hindi, Hinglish, Bhojpuri">
  <img src="https://img.shields.io/badge/works-offline-1f2a37" alt="Works offline">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue" alt="Apache 2.0"></a>
</p>

**ASHA Didi** is a voice assistant for India's ~10 lakh ASHA (Accredited Social Health Activist) workers and their ANM supervisors. The ASHA speaks a home visit the way she would tell a colleague, in Hindi, Hinglish or Bhojpuri. Didi fills the register, reads it back, flags danger signs for a PHC referral from a fixed clinical rule table, and keeps the NHM incentive account (*hisaab*) so no earned rupee is lost. It works without internet.

Built for *India Runs on Voice* (Scaler × Wispr Flow), Healthcare track.

## Screens

<table>
  <tr>
    <td align="center" width="20%"><img src="docs/screenshots/home.png" alt="Home: today's homes sorted by urgency, with this month's earnings"><br><sub><b>Today's homes</b><br>urgent first, earnings on top</sub></td>
    <td align="center" width="20%"><img src="docs/screenshots/orb-live.png" alt="Orb mode: the visit becomes cards while the ASHA speaks"><br><sub><b>Speak the visit</b><br>cards form as she talks</sub></td>
    <td align="center" width="20%"><img src="docs/screenshots/readback.png" alt="Read-back card asking Yahi likh doon before saving"><br><sub><b>Read-back</b><br>nothing saves without "haan"</sub></td>
    <td align="center" width="20%"><img src="docs/screenshots/danger-alert.png" alt="Danger visit: Didi says take her to the PHC today"><br><sub><b>Danger sign</b><br>PHC referral, said out loud</sub></td>
    <td align="center" width="20%"><img src="docs/screenshots/hisaab.png" alt="Mera hisaab: earned, approved, and money held up"><br><sub><b>Mera hisaab</b><br>where the money is stuck</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td align="center" width="50%"><img src="docs/screenshots/desktop-home.png" alt="ASHA workspace on desktop"><br><sub><b>ASHA workspace on desktop</b></sub></td>
    <td align="center" width="50%"><img src="docs/screenshots/supervisor.png" alt="Supervisor board with every ASHA in the sector"><br><sub><b>Supervisor board:</b> every ASHA, danger homes first, live inbox</sub></td>
  </tr>
</table>

## The problem

ASHAs are paid per verified task under the National Health Mission, not a fixed salary, and they record everything in paper registers after long days of walking village to village. Those registers decide two things: whether a mother or newborn with a danger sign reaches a PHC in time, and whether the ASHA is paid for the work she did. Typing forms in English on a phone does not fit that day. Speaking does.

## What it does

**For the ASHA**
- **Speak a visit, naturally.** *"Lalita, chaar mahine, BP 130 by 85, iron ki goli di, pairon mein sujan."* Pauses, fillers, Hindi numbers and spoken vitals (BP, temperature, weight, Hb) are understood. Same first names are told apart by husband's name, tola or life stage.
- **Read-back before saving.** Didi reads the visit back in plain Hindi with tappable chips. Fix one field by voice (*"nahi, paanch mahine"*) or by tap. Nothing is saved until she says yes.
- **Danger signs, never guessed.** 44 fixed rules for pregnancy, after delivery and newborns (bleeding, high or very low BP, Hb below 7, convulsions, fast breathing, cord bleeding and more), each citing its source: HBNC, NHM ASHA modules, ANC guidelines, IMNCI. See [research/danger-signs.md](research/danger-signs.md). A match raises a red PHC referral with a 108 call button.
- **Mera hisaab.** NHM 2025-26 incentive rates for JSY, ANC, HBNC, HBYC, immunisation and family planning, with what the supervisor approved and which pending follow-up is holding money up (*"paisa kahan atka hai"*).
- **Talk to Didi.** Say her name to wake her, ask what she can do, or hold the mic for orb mode. *"Didi, so jao"* puts her to rest.
- **Works offline.** On-device understanding (kept in parity with the server by tests), the same danger rules, pre-recorded Hindi voice clips, and a queue that syncs when the network returns.

**For the supervisor (ANM)**
- **One board for the sector:** every ASHA, danger homes pinned first, claims to approve in bulk or question, and an inbox that updates live as ASHAs log visits.
- **Printable monthly claim form** at `/api/claim-form`.

**For both:** face sign-in that stores only a 128-number face descriptor (never a photo, one identity per person), names fixable by voice or in Settings, and full **Hindi**, **Hinglish** and **English** interfaces.

## Get the app

| | |
|---|---|
| **Web** | Open **[asha.foldback.tech](https://asha.foldback.tech)** in Chrome. Each visitor gets a private sample village (Bakraur, Bihar), so try anything. Install it from the browser menu to use it offline. |
| **Android** | Download the APK from **[Releases](https://github.com/ManveerAnand/asha-didi/releases/latest)**, allow "Install unknown apps" for your browser, and open it. Android 6.0 or newer. Offline Hindi speech recognition needs Google's Hindi offline speech pack ([docs/ANDROID.md](docs/ANDROID.md)). |

**Try saying:** *"Sunita Devi, saat mahine, pair mein sujan aur sar dard hai"* (a danger visit) or *"Mera hisaab batao"*. Prefer typing? Use **Likhein** or the **Udaharan** examples.

## How it works

```text
Voice or tap (web app or Android)
  ├── Offline, or ?engine=local ──► on-device NLU + danger_rules.json + IndexedDB queue
  │                                 + pre-recorded Hindi clips   (syncs via /api/offline/sync)
  └── Online                    ──► FastAPI + one SQLite file per village (backend/)
                                      ├─ Voice: Sarvam Saaras (speech-to-text), Bulbul (Hindi voice) + clip cache
                                      ├─ Understanding: local rules first → Gemini → Sarvam LLM → local rules
                                      └─ Safety and money: danger_rules.json + incentives.json, never the LLM
```

**The language model never decides anything clinical or financial.** It only helps parse colloquial speech and phrase conversation. Danger rules, incentive arithmetic and every spoken rupee figure come from deterministic code; replies that mention a number the code did not produce are thrown away.

| Layer | Stack |
|---|---|
| Web app | React + TypeScript + Vite, installable PWA, WebGL orb |
| Android | Capacitor 7 + a Kotlin plugin for on-device Hindi speech recognition |
| Backend | Python 3.12, FastAPI, SQLite per village |
| Voice and language | Sarvam AI (Saaras, Bulbul), Gemini, face-api.js for face sign-in |

## Run locally

No API keys are needed. Without keys it runs end to end on browser speech, pre-recorded clips and the local rule engine.

```bash
# 1. build the web app
cd web && npm ci && npm run build

# 2. start the server (serves web/dist at / and the API at /api)
cd ../backend
uv run --no-project --with-requirements requirements.txt python -m uvicorn app.main:app --port 8000
```

Open `http://127.0.0.1:8000`. The supervisor board is at `/#/anm`, the claim form at `/api/claim-form`.

For cloud voice and free-form understanding, copy `.env.example` to `.env` and set any of:

| Variable | Purpose |
|---|---|
| `SARVAM_API_KEY` (+ `_2`) | Hindi and Bhojpuri speech-to-text, Hindi voice, backup LLM |
| `GEMINI_API_KEY` (+ `_2`) | Free-form speech understanding |
| `DATA_RETENTION_DAYS` | Days an idle demo village is kept (default `1`) |

Android build steps are in [docs/ANDROID.md](docs/ANDROID.md); stage-demo setup is in [docs/DEMO-RUNBOOK.md](docs/DEMO-RUNBOOK.md). A `Dockerfile` and `docker-compose.yml` are included.

## Tests

Everything runs keyless, and GitHub Actions runs all of it on every push.

| Check | Command |
|---|---|
| Backend: 1150+ tests (NLU, danger rules and their edge cases, Python and on-device parity, money grounding, offline sync, privacy) | `cd backend && python -m pytest -q` |
| Web: typecheck, Hindi/Hinglish/English mixing guard, build | `cd web && npx tsc --noEmit && node qa/check_i18n.mjs && npm run build` |
| End to end (Playwright): offline PWA, cloud quota fallback, engine modes | `python web/qa/offline_qa.py web/qa/offline` |

README screenshots are regenerated by `web/qa/readme_shots.py`.

## Privacy and clinical boundaries

- **Minimal data:** only the fields an ASHA register and NHM claim need; only the last 4 digits of a phone number; no Aadhaar. Logs redact transcripts, names, audio and keys.
- **Faces:** a 128-number descriptor per person, never an image.
- **Erasure:** idle demo villages are deleted after `DATA_RETENTION_DAYS`; **Settings → Delete my data** erases yours immediately.
- **Residency:** speech runs on Sarvam AI (India). A real clinical pilot must run Sarvam-only or India-pinned Vertex AI.
- **Not a medical device:** the sample village is invented. Danger rules are summarised from official ASHA and HBNC training material and need health-department review before field use. Didi flags and refers; she never diagnoses or prescribes.

Full Hindi and English notice: [docs/PRIVACY.md](docs/PRIVACY.md).

## License

[Apache License 2.0](LICENSE)
