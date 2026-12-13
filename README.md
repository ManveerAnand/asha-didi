![ASHA Didi](brand/readme-banner.png)

# ASHA Didi

Voice-first home-visit register and incentive tracker for India's ASHA (Accredited Social Health Activist) health workers and their ANM supervisors.

Built for *India Runs on Voice* (Scaler × Wispr Flow), Healthcare track.

| Resource | Link |
|---|---|
| Live app | https://asha-didi.onrender.com (Render free tier: first load after idle takes ~50 s) |
| Demo video (3 min) | https://youtu.be/gLcjyfe-vo0 |
| Pitch deck | [docs/ASHA-Didi-pitch.pdf](docs/ASHA-Didi-pitch.pdf) |
| Demo runbook | [docs/DEMO-RUNBOOK.md](docs/DEMO-RUNBOOK.md) |
| Android app | [docs/ANDROID.md](docs/ANDROID.md) |
| Privacy notice | [docs/PRIVACY.md](docs/PRIVACY.md) |

## Screens

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/home.png" width="220" alt="Home screen showing today's households sorted by urgency"><br><sub>Home (Hindi)</sub></td>
    <td align="center"><img src="docs/screenshots/visit-readback.png" width="220" alt="Visit read-back with tappable field chips before saving"><br><sub>Visit read-back</sub></td>
    <td align="center"><img src="docs/screenshots/danger-alert.png" width="220" alt="Danger alert with 108 ambulance and PHC referral button"><br><sub>Danger alert</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/hisaab.png" width="220" alt="Mera Hisaab monthly earnings and payments on hold"><br><sub>Mera Hisaab</sub></td>
    <td align="center"><img src="docs/screenshots/offline.png" width="220" alt="Offline mode banner and phone-local voice capture"><br><sub>Offline mode</sub></td>
    <td align="center"><img src="docs/screenshots/english-ui.png" width="220" alt="Home screen in English UI"><br><sub>English UI</sub></td>
  </tr>
</table>

## What it is and who it is for

Roughly 10 lakh ASHAs make daily home visits to pregnant women, newborns, and young children across India. They are paid per verified task under the National Health Mission (NHM), not a fixed salary. Their paper registers determine two practical outcomes: whether a mother or newborn with danger signs is referred to a Primary Health Centre (PHC) in time, and whether the ASHA receives the incentives she earned.

ASHA Didi replaces manual register entry with a spoken loop:

- **For ASHAs (`/`):** speak home visits in Hindi, Bhojpuri, or Hinglish; hear a clear read-back before saving; get immediate PHC referral alerts from a fixed clinical rule table; and track monthly earnings and pending follow-ups.
- **For ANM supervisors (`/#/anm`):** the link asks for a supervisor face once per browser session (a reload keeps you in; an ASHA face is sent to the ASHA app). Review danger-flagged visits pinned at the top, track PHC referral status, approve routine claims, and open the printable monthly claim form (`/api/claim-form`).

## 30-second demo flow

1. Open the app at `/` (the seeded demo village is Bakraur, Bihar). Today's homes are sorted by urgency, with open danger follow-ups at the top.
2. Tap the microphone button (or **Type** / **Examples** if you prefer not to speak Hindi) and report a visit, for example:
   - Routine visit: *"Lalita, chaar mahine, BP 130/85, iron ki goli di"*
   - Danger visit: *"Sunita Devi, saat mahine, pair mein sujan aur sar dard hai"*
3. Didi reads back every captured field in natural Hindi and shows editable chips. Change any field by voice (*"nahi, paanch mahine"*) or by tapping its chip, then confirm (*"Haan, likh dijiye"*). Nothing is saved until you confirm.
4. If a danger sign matches the rule table, a red PHC referral banner appears with a 108 ambulance call button and referral tracker.
5. Tap the earnings card or say *"Mera hisaab"* to see monthly totals, supervisor-approved amounts, and payments held up on pending follow-ups.
6. Switch to **Supervisor** (`/#/anm`, scan a supervisor face once) to see the logged danger visit and claims in the same village workspace.

## Features

- **Voice visit logging:** handles natural Hindi, Bhojpuri, and Hinglish with pauses, fillers, and spoken vitals (BP, temperature, weight, Hb). Disambiguates households that share a first name using husband's name, tola, or life stage. Hands-free turn-taking reopens the mic after Didi asks a question; tap the orb to interrupt.
- **Natural read-back:** a Hindi sentence realiser reads back the draft cleanly before saving. Short voice corrections update only the corrected field, and visits save only after an explicit yes to a fresh read-back.
- **Danger alerts:** 44 deterministic rules in `backend/app/data/danger_rules.json` for pregnancy, after delivery and newborns (bleeding, high or very low BP, Hb below 7, convulsions, fast breathing, cord bleeding, etc.), each citing its source (HBNC, NHM ASHA modules, ANC guidelines, IMNCI; see [research/danger-signs.md](research/danger-signs.md)). Never decided by a generative model; 189 edge-case tests cover the thresholds, negation and wrong-person readings. The app flags danger signs for PHC referral and never diagnoses or prescribes.
- **Talk to Didi:** say her name to wake her, ask what she can do, or hold the mic for orb mode, where the visit builds as cards while you speak. "Didi, so jao" puts her to rest.
- **Face sign-in:** the ASHA and the supervisor sign in by face. Only a 128-number face descriptor is stored, never a photo, and one person keeps one identity. Names can be fixed by voice or in **Settings**.
- **Supervisor board:** every ASHA in the sector on one screen, with danger homes first, claims to approve or question, and an inbox that updates live as ASHAs log visits on their phones.
- **Hisaab (NHM 2025-26 incentives):** computes task claims from `backend/app/data/incentives.json` (JSY ANC/delivery, high-risk pregnancy visits and outcomes, HBNC, HBYC, immunisation, and family planning, alongside routine monthly pay). Spoken money figures are rendered strictly from tool outputs and validated so models cannot invent numbers. Shows pending follow-ups holding up payment (*"paisa kahan atka hai"*).
- **Offline mode:** installs as a PWA and keeps working with no internet after the first load. Runs on-device NLU (tested for parity with the backend), plays stitched pre-baked Hindi Bulbul audio clips (`web/public/audio/offline/`), fires local danger alerts, and queues visits (or recorded voice memos + checklist fallback) in IndexedDB until connectivity returns.
- **Engine modes:** switchable in **Settings** or via `?engine=auto|online|local`:
  - `auto` (default): local-first deterministic rules and pre-baked/cached audio, calling cloud APIs only when needed and degrading silently if credits or network drop.
  - `online`: forces online STT/TTS and LLM calls to test cloud quality.
  - `local`: makes zero calls to `/api/stt`, `/api/tts`, or `/api/converse`, matching airplane mode while online.
- **3 UI languages:** full **Hindi (हिंदी)**, **Hinglish**, and **English** interfaces built on one shared glossary, checked in CI by a zero-mixing guard (`web/qa/check_i18n.mjs`), with adjustable text size and a high-contrast light theme.
- **Android packaging:** for the Capacitor Android app setup and build steps, see [docs/ANDROID.md](docs/ANDROID.md).

## Architecture

```text
Voice / Tap (PWA or Android)
  ├── Offline or ?engine=local ──► Browser NLU + danger_rules.json + IndexedDB queue
  │                                + stitched Bulbul clips (syncs via /api/offline/sync)
  └── Online or ?engine=auto   ──► FastAPI + per-workspace SQLite (backend/)
                                     ├─ Voice: Sarvam Saaras STT / Bulbul TTS + bundled MP3 cache
                                     ├─ Understanding: local rules fast-path → Gemini → Sarvam LLM → local rules
                                     └─ Safety & money: fixed danger_rules.json + incentives.json (never the LLM)
```

Language models are limited to parsing colloquial speech and phrasing conversation. Clinical danger rules, incentive arithmetic, and spoken money figures are deterministic code covered by automated tests.

## Run locally

No `.env` file and no API keys are required. Without keys, ASHA Didi runs end-to-end using browser speech, pre-baked Hindi audio clips, and the local rule engine.

1. Build the frontend bundle (install dependencies first if `web/node_modules` is not present):

```bash
cd web
npm run build
```

2. Start the backend server (from `backend/`, it automatically serves `../web/dist` at `/` and `/api/*` on the same port):

```bash
cd backend
uv run --no-project --with-requirements requirements.txt python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

3. Open `http://127.0.0.1:8000` in Chrome.
   - ASHA app: `/`
   - ANM supervisor view: `/#/anm`
   - Monthly claim form: `/api/claim-form`
   - Health check: `/api/health`

To enable cloud voice and free-form LLM understanding, copy `.env.example` to `.env` and set any of:

| Environment variable | Purpose |
|---|---|
| `SARVAM_API_KEY` (+ optional `SARVAM_API_KEY_2`) | Hindi/Bhojpuri speech-to-text (Saaras), Hindi voice (Bulbul), and backup LLM (`sarvam-105b`) |
| `GEMINI_API_KEY` (+ optional `GEMINI_API_KEY_2`) | Free-form speech understanding (`gemini-3.5-flash-lite`, fallback `gemini-3.5-flash`) |
| `ANM_PIN` | Optional 4+ digit PIN protecting `/api/anm/*` endpoints |
| `DATA_RETENTION_DAYS` | Idle demo workspace retention in days (default `1`) |

For stage demos using a local server plus a free HTTPS Cloudflare Quick Tunnel (and Render backup details), see [docs/DEMO-RUNBOOK.md](docs/DEMO-RUNBOOK.md). A `docker-compose.yml` is also included for running the built container on port `3000`.

## Tests

All automated checks below run keyless (no Sarvam or Gemini calls):

1. Backend suite (1150+ tests, including NLU/danger TS-Python parity, grounded money replies, engine modes, offline sync, and security/privacy checks):

```bash
cd backend
uv run --no-project --with-requirements requirements.txt python -m pytest -q
```

2. Frontend i18n zero-mixing guard, TypeScript check, and production build:

```bash
cd web
node qa/check_i18n.mjs
npm run build
```

3. Headless Playwright offline PWA end-to-end proof (writes screenshots to the gitignored `web/qa/offline/` folder):

```bash
uv run --no-project --with playwright --with-requirements backend/requirements.txt python web/qa/offline_qa.py web/qa/offline
```

GitHub Actions (`.github/workflows/ci.yml`) runs the backend suite, web typecheck/i18n/build, and Playwright E2E scripts (`offline_qa.py`, `quota_and_offline_mic_qa.py`, `engine_mode_qa.py`) on pushes and pull requests.

## Privacy and clinical boundaries

- **Data minimisation:** stores only fields needed for home-visit registers and NHM claims (name, relative's name, tola, and only the last 4 digits of a phone number — no Aadhaar or full phone number). Server logs emit structured metadata and redact transcripts, names, audio, and keys.
- **Retention and erasure:** idle demo workspaces are automatically purged after `DATA_RETENTION_DAYS` (default 1 day), and users can immediately erase their workspace via **Settings → Delete my data** or `DELETE /api/workspace`.
- **Data residency:** voice STT/TTS uses Sarvam AI (India data residency). In the public hackathon demo, optional Gemini fallback uses the global Developer API; any real-patient clinical pilot must run Sarvam-only or India-pinned Vertex AI (`asia-south1`).
- **Demo data and clinical disclaimer:** households and visits in the demo village (Bakraur, Gaya) are invented. Danger-sign rules are summarised from standard ASHA/HBNC training material and require health-department review before clinical use. Do not enter real patient identities on the public demo server.

Read the full Hindi + English privacy notice in [docs/PRIVACY.md](docs/PRIVACY.md).

## License

[Apache License 2.0](LICENSE).
