![ASHA Didi](brand/readme-banner.png)

# ASHA Didi

**Voice-first visit register for India's ASHA health workers. She speaks the visit; the app flags danger signs and makes sure she gets paid for it.**

Built for *India Runs on Voice* (Scaler × Wispr Flow), Healthcare track.

## The problem

Close to 10 lakh ASHAs (accredited social health activists) visit pregnant women, newborns and families every day. They are paid per task, not a salary, so their paper registers decide two things: whether a mother in danger gets referred in time, and whether the ASHA gets paid for work she already did. In one published survey, 72% of ASHAs said getting their incentive was difficult, and family planning incentives were the least claimed even though they pay the most ([PMC9242609](https://pmc.ncbi.nlm.nih.gov/articles/PMC9242609/)).

## What it does

1. **Speak the visit at the doorstep**, in Hindi, Bhojpuri or Hinglish: *"Sunita, saat mahine, pairon mein sujan, sir dard bhi hai."*
2. **Read-back**: *"Sunita Devi, saat (7) mahine pregnant, sujan aur sir dard. Sahi hai?"* She says *haan*, or corrects one detail by voice (*"nahi, aath mahine"*). Nothing is saved until she confirms.
3. **Danger signs** are checked by a fixed rule table summarised from ASHA/HBNC training material. The app always says "danger sign, refer to PHC" and never diagnoses.
4. **Every confirmed visit becomes a claim line.** Family planning referrals stay pending until the follow-up is done, so they are never forgotten.
5. **"Mera hisaab"** speaks her month's earnings and what she can still claim. Her ANM approves or queries each line in the ANM view and gets a printable claim form.
6. **Works with no signal**: a tap-icon danger checklist still raises alerts offline, and visits sync when she is back in range.

## Run it

```bash
docker compose up --build
```

Open http://localhost:3000 in Chrome. No `.env` and no API keys are needed:

| Step | Without keys (default) | With optional keys (`.env`, see `.env.example`) |
|---|---|---|
| Speech to text | Chrome's built-in Hindi recognition | Sarvam Saaras (better with Bhojpuri and code-mixing) |
| Understanding the visit | Our own rule-based Hinglish/Devanagari extractor | Gemini free tier, only for sentences the rules cannot parse |
| Speaking back | Best Hindi voice in the browser | Sarvam Bulbul natural Hindi voice |
| Danger signs and money | Rule tables (never an AI model) | Same |

Don't speak Hindi? Tap **Sample bolo** to run eight labelled sample visits through the same pipeline, or **Likhein** to type one.

Views: ASHA app at `/`, ANM view at `/#/anm`, monthly claim form at `/api/claim-form`.

## How it is built

- `backend/` FastAPI + SQLite. `app/nlu/` is the language layer (lexicons in both scripts, number words, fuzzy name matching against the household register, negation, intents). `app/danger.py` + `app/data/danger_rules.json` are the safety rules. `app/claims.py` is the incentive maths.
- `web/` React + Vite PWA, mobile first. `src/voice/` handles speech in and out.
- `CONTRACT.md` is the full spec the app was built against.

Tests: `cd backend && pip install -r requirements.txt && python -m pytest -q` (141 tests, including the seven scenarios in `CONTRACT.md`).

## Honest labels

- Incentive rates are **SAMPLE** values (ANC ₹100, HBNC ₹50, immunisation ₹50, FP referral ₹300). Real rates differ by state, which is why they live in one table.
- The 20 households and their visits are invented demo data for a village in Gaya district.
- Danger-sign rules are summarised from standard ASHA/HBNC training material and would need review by health officials before any real use.

Built by voice with Wispr Flow, Claude Code and Codex.
