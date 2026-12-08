![ASHA Didi](brand/readme-banner.png)

# ASHA Didi

**Voice-first visit register for India's ASHA health workers. She speaks the visit; the app flags danger signs and makes sure she gets paid for it.**

Built for *India Runs on Voice* (Scaler × Wispr Flow), Healthcare track.

| | |
|---|---|
| ▶ **Demo video** (3 min) | https://youtu.be/gLcjyfe-vo0 |
| 🌐 **Live app** | https://asha-didi.onrender.com (free server: first open after idle takes ~50 s) |
| 📄 **Pitch deck** | [docs/ASHA-Didi-pitch.pdf](docs/ASHA-Didi-pitch.pdf) |

<p>
  <img src="web/qa/today-390.png" width="19%" alt="Today: homes sorted by urgency">
  <img src="web/qa/draft.png" width="19%" alt="Read-back before saving">
  <img src="web/qa/result.png" width="19%" alt="Danger sign and claim">
  <img src="web/qa/same-name-390.png" width="19%" alt="Choosing between households with the same name">
  <img src="web/qa/anm-390.png" width="19%" alt="ANM review">
</p>

## The problem

Close to 10 lakh ASHAs (accredited social health activists) visit pregnant women, newborns and families every day. They are paid per task, not a salary, so their paper registers decide two things: whether a mother in danger gets referred in time, and whether the ASHA gets paid for work she already did. In one published survey, 72% of ASHAs said getting their incentive was difficult, and family planning incentives were the least claimed even though they pay the most ([PMC9242609](https://pmc.ncbi.nlm.nih.gov/articles/PMC9242609/)).

## What it does

She talks; Didi listens, asks back, and keeps the register.

- **Speak the visit naturally**, in Hindi, Bhojpuri or Hinglish, with pauses and fillers: *"Haan to… Ramesh wali Sunita… aath mahina… pair bahut sooje hain, aur BP zyada tha."*
- **Read-back before saving**: *"Sunita Devi, aath (8) mahine pregnant, sujan aur BP zyada. Sahi hai?"* Corrections work in plain speech (*"nahi nahi, saatvan chal raha hai"*) and change only what she corrected. A visit saves only after an explicit yes to a fresh read-back.
- **Danger signs from a fixed rule table** (bleeding, high BP, swelling with headache, newborn fever, not feeding…), summarised from ASHA/HBNC training material. The app says "danger sign, refer to PHC" and never diagnoses.
- **Every confirmed visit becomes a claim line**; family planning referrals stay pending until the follow-up, so they are never forgotten. *"Mera hisaab"* speaks the month's total.
- **Same names, handled the way an ASHA thinks**: *"Kaun si Sunita? Ramesh ji wali, Suresh ji wali, ya Mahesh ji wali?"* — answered by husband's name, tola, landmark or life stage.
- **Hands-free loop**: after Didi asks something the mic reopens by itself; tap the orb to interrupt her. *"Agla ghar?"* moves to the next house.
- **Today sorted by urgency**, each card with its own reason (*"Kal (28 Nov) khoon aaya tha"*), and a household screen with history, open alerts and claims.
- **No signal**: an icon checklist still fires danger alerts offline; visits sync later.
- **ANM view**: danger visits pinned on top, referral status on each card, one tap approves routine claims, printable claim form.
- **Guided tour** (Hinglish + English) on first visit, replay with **?**; **Samples** runs labelled example visits for people who don't speak Hindi.

## AI listens. Rules decide.

```
voice → speech-to-text → understanding → validated fields → fixed danger rules → claim engine → voice reply
        (Sarvam Saaras    (Gemini, then     (only known codes)  (never the model)   (exact maths)   (Sarvam Bulbul
         or browser)       Sarvam LLM, then                                                           or browser)
                           local Hinglish rules)
```

- The model only turns speech into fields and conversation. Safety and money are deterministic code with tests.
- A turn never waits more than ~7 s on a model: Gemini → backup Gemini key → Sarvam LLM → local rules.
- Yes / no / cancel, today's list and earnings are answered instantly in code, without a model call.
- Audio with no detected speech is never uploaded, so silence can't become a false "haan".

## Run it

```bash
docker compose up --build
```

Open http://localhost:3000 in Chrome. **No `.env` and no API keys are needed**: the whole flow runs on browser speech and the local rule engine. Keys only make it better (copy `.env.example` to `.env`):

| Key | Adds |
|---|---|
| `GEMINI_API_KEY` (+ optional `GEMINI_API_KEY_2`) | Free-tier model that understands free, natural speech |
| `SARVAM_API_KEY` | Better Hindi/Bhojpuri speech recognition and a natural Hindi voice; backup LLM |

Views: ASHA app at `/`, ANM view at `/#/anm`, monthly claim form at `/api/claim-form`.

## Deploy

Production deploys to Render **only from `main` after GitHub Actions CI passes**:

1. `render.yaml` pins `branch: main` with `autoDeployTrigger: "off"`, so pushing a branch or untested commit never triggers a Render build.
2. `.github/workflows/ci.yml` runs three keyless jobs (`backend` pytest + TS/Python parity, `web` typecheck + build, `e2e` headless Playwright offline & quota fallback proofs). Only after all three pass on a push to `main` does the `deploy` job call Render's deploy hook (`RENDER_DEPLOY_HOOK_URL?ref=<sha>`).
3. One-time setup by the repo owner: copy the service's **Deploy Hook URL** from Render → **Settings → Deploy Hook** into GitHub → **Settings → Secrets and variables → Actions** as `RENDER_DEPLOY_HOOK_URL`.
4. Optional production environment variables on Render:
   - `ANM_PIN`: 4+ digit PIN to protect `/api/anm/*` endpoints (`X-ANM-Pin` header); unset keeps demo mode open.
   - `DATA_RETENTION_DAYS`: idle workspace retention in days (default `1` for public demos; set e.g. `30` for pilots).
   - `SARVAM_API_KEY`, `GEMINI_API_KEY`, `GEMINI_API_KEY_2`: optional voice/LLM keys; `/api/health` exposes provider status (`version`, `git_sha`, `sarvam: "ok" | "no_credits" | "missing"`) without ever leaking keys.
5. **Privacy & data handling**: see [docs/PRIVACY.md](docs/PRIVACY.md) (Hindi + English).

## How it is built

- `backend/` FastAPI + SQLite. `app/brain/` is the conversation layer (`POST /api/converse`, provider failover, validated tools). `app/nlu/` is the keyless language layer (both scripts, number words and ordinals, fuzzy names, negation scope, intents). `app/danger.py` + `app/data/danger_rules.json` are the safety rules; `app/claims.py` is the incentive maths.
- `web/` React + Vite PWA, mobile first. `src/voice/` handles capture (pause-tolerant, one mic stream for hands-free) and playback.
- `brand/` identity, icons and guidelines. `CONTRACT.md` is the spec the app was built against.

**Tests**: `cd backend && pip install -r requirements.txt && python -m pytest -q` — 411 tests, including the contract scenarios and the exact Sarvam transcripts that failed during real-audio QA. Beyond unit tests, the app was exercised with a real-audio rig: synthesised Hindi/Bhojpuri clips with leading silence, mid-sentence pauses, fillers and background noise fed through Chrome's fake microphone into hands-free conversations.

## Honest labels

- Incentive rates are **SAMPLE** values (ANC ₹100, HBNC ₹50, immunisation ₹50, FP referral ₹300). Real rates differ by state, which is why they live in one table.
- The households and their visits are invented demo data for a village in Gaya district.
- Danger-sign rules are summarised from standard ASHA/HBNC training material and need review by health officials before any real use.
- Voices in the demo video are synthesised with Sarvam AI.

## License

[Apache License 2.0](LICENSE). Anyone, including health departments and NGOs, may use, change and deploy ASHA Didi.

Built by voice with Wispr Flow, Claude Code and Codex.
