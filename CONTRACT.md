# ASHA Didi — build contract (read fully before writing code)

ASHA Didi is a mobile-first voice web app for ASHA health workers in rural Bihar/UP.
She speaks a home visit in Hindi/Bhojpuri/Hinglish as she leaves the house. The app reads it
back, she says "haan" or corrects one field, a FIXED RULE TABLE flags danger signs ("refer to
PHC", never a diagnosis), and each confirmed visit becomes an incentive claim line. At month end
she says "mera hisaab" and hears her earnings. Her ANM approves claims in a separate view.

Hackathon rules that are HARD constraints:
- `docker compose up` from a fresh clone must start the app on http://localhost:3000 and show the
  main screen with NO .env file and NO API keys. Every key-based feature degrades gracefully.
- The core flow (speak → read-back → confirm → danger alert → claim → hisaab) must work with zero
  keys: browser Web Speech API (hi-IN) for speech-to-text, browser speechSynthesis for speech,
  and our own rule-based Hinglish extractor. Keys only make it better.
- Never commit real keys. Never call a paid API without its key being set.

## Stack and layout

One container. FastAPI (Python 3.12) serves the JSON API under `/api/*` and the built React app
(Vite + TypeScript, no UI library) as static files at `/`. SQLite file at `/data/asha.db`
(env `DB_PATH`, default `./asha.db`). Port 3000.

```
asha-didi/
  docker-compose.yml, Dockerfile, .env.example, README.md, CONTRACT.md   ← coordinator owns
  backend/
    requirements.txt                       ← coordinator owns (ask before adding deps)
    app/main.py, db.py, seed.py, danger.py, claims.py, routes.py, data/*   ← AGENT A
    app/nlu/*  (extract.py, intent.py, lexicon.py, numbers.py, speech.py, llm.py)   ← AGENT C
    app/voice/* (sarvam.py, routes.py)     ← AGENT C
    tests/test_api.py, tests/test_rules.py ← AGENT A
    tests/test_nlu.py                      ← AGENT C
  web/
    src/voice/*, src/samples.ts            ← AGENT C
    everything else under web/             ← AGENT B
```

Only edit files you own. If you need a change in someone else's file or in this contract, stop
and say so in your final report instead of editing it.

## Domain codes (use exactly these strings)

visit_type: `ANC` (pregnancy check), `HBNC` (home-based newborn care), `IMMUNISATION`,
`FP_REFERRAL` (family planning referral or its follow-up), `OTHER`.

symptoms (pregnancy): `swelling`, `headache`, `blurred_vision`, `bleeding`, `fits`, `high_fever`,
`severe_abdominal_pain`, `reduced_fetal_movement`.
symptoms (newborn/child): `fever`, `not_feeding`, `fast_breathing`, `cold_body`, `jaundice`,
`lethargy`, `umbilical_infection`.

services_given: `ifa_tablets`, `tt_injection`, `bp_check`, `weight_check`, `vaccine_given`,
`fp_counselling`, `fp_service_done` (e.g. "Copper-T lag gaya", "nasbandi ho gayi", "antara
injection lag gaya"), `referral_slip`.

Claim codes and SAMPLE rates (label them "SAMPLE" everywhere in UI; real rates differ by state):
`ANC_VISIT` ₹100, `HBNC_VISIT` ₹50, `IMMUNISATION` ₹50, `FP_REFERRAL` ₹300.

Claim line status: `pending_followup` (FP referral not yet done) → `awaiting_anm` → `approved` |
`queried`. Month "earned" total = sum of lines with status `awaiting_anm` or `approved`.
`pending_followup` lines are reported separately as money she can still claim.

FP rule: a confirmed `FP_REFERRAL` visit creates a `FP_REFERRAL` line with `pending_followup`
unless `fp_service_done` is in services_given. A later confirmed visit for the same beneficiary
with `fp_service_done` flips the oldest pending line to `awaiting_anm` (no new line).
Every other confirmed visit creates exactly one line for its type (`OTHER` creates none).

## Danger rules (AGENT A owns `app/data/danger_rules.json`; the LLM never decides these)

Evaluated on every confirmed visit AND served to the client for offline use. Rule shape:
```json
{"id":"ANC-02","applies_to":"pregnancy","all_of":["swelling","headache"],"any_of":[],
 "max_child_age_days":null,
 "text":"Pregnancy mein sujan aur sir dard danger sign hai. {name} ko aaj PHC refer kijiye.",
 "speech":"गर्भावस्था में सूजन और सिर दर्द खतरे का संकेत है। {name} को आज ही PHC रेफर कीजिए।"}
```
`applies_to`: `pregnancy` (visit_type ANC) or `newborn` (HBNC or IMMUNISATION).
Rule fires when all `all_of` are present AND (`any_of` empty OR any present) AND the age limit
holds. Minimum set: ANC-01 bleeding · ANC-02 swelling+headache · ANC-03 swelling+blurred_vision ·
ANC-04 fits · ANC-05 high_fever · ANC-06 severe_abdominal_pain · ANC-07 reduced_fetal_movement ·
HBNC-01 fever · HBNC-02 not_feeding · HBNC-03 fast_breathing · HBNC-04 cold_body ·
HBNC-05 jaundice with child_age_days ≤ 1 · HBNC-06 lethargy · HBNC-07 umbilical_infection.
Wording is always "danger sign, refer". Never a diagnosis, never a drug or dose.
A fired alert puts that household at the top of tomorrow's list (priority `red`).

## Bilingual strings

Every user-facing sentence the API returns comes as a pair:
- `text`: Roman Hinglish for the screen ("Sunita, 7 mahine pregnant, sujan aur sir dard. Sahi hai?")
- `speech`: Devanagari Hindi for text-to-speech ("सुनीता, सात महीने की गर्भवती, ...")
Numbers in speech are words; on screen show word + digit ("saat (7) mahine").

## Seed data (AGENT A, `seed.py`, runs automatically when the DB is empty)

ASHA: `Sunita Devi`, village `Bakraur`, block `Bodh Gaya`, district `Gaya`, Bihar. ANM: `Sushila Kumari`.
20 households, each with `name` (Latin), `name_hi` (Devanagari), `aliases` (list, both scripts,
e.g. husband-name form "Ramesh ki patni"), `category` (`pregnant`|`newborn`|`child`|
`eligible_couple`), `pregnancy_month` or `child_dob` where relevant, `phone_last4`.
Must include: `Sunita Devi` (pregnant, 7 months), `Sunita Kumari` (eligible couple — the
duplicate-name test), `Rekha Kumari` (newborn, born 2 days ago), `Pooja Devi` (eligible couple,
FP referral pending), `Anjali` (child, due for vaccine today), `Lalita Devi` (pregnant, 4 months).
Seeded visits in the CURRENT month dated before today: 20 ANC, 15 HBNC, 6 IMMUNISATION confirmed
(mix of approved/awaiting_anm), 1 FP_REFERRAL done, 2 FP_REFERRAL pending_followup (one is Pooja
Devi). Earned total before the demo = ₹3,350. Pending FP = ₹600.
`today` list must contain at least: Rekha Kumari (HBNC day 3 due), Anjali (vaccine due), Sunita
Devi (ANC due), Pooja Devi (FP follow-up due).

## HTTP API (AGENT A implements routes; AGENT B calls them; all JSON unless noted)

```
GET  /api/health      → {"ok":true,"keys":{"sarvam":bool,"gemini":bool},"version":"0.1"}
GET  /api/asha        → {"id":1,"name","village","block","district","anm_name"}
GET  /api/households  → [Household]
GET  /api/today       → {"date":"YYYY-MM-DD","items":[TodayItem],"speech":str,"text":str}
       TodayItem = {"household_id","name","name_hi","reason_text","reason_speech",
                    "priority":"red"|"due","kind":"ANC"|"HBNC"|"IMMUNISATION"|"FP_REFERRAL"}
       red items first. speech reads the list aloud.
POST /api/intent {"transcript"} → {"intent":"log_visit"|"today_list"|"hisaab"|"yes"|"no"|"unknown"}
POST /api/visits/draft {"transcript"} → Draft
POST /api/visits/draft/{draft_id}/correct {"utterance"} → Draft   (only mentioned fields change;
       an utterance that picks a candidate, e.g. "Sunita Devi", resolves beneficiary)
POST /api/visits/draft/{draft_id}/confirm → ConfirmResult   (409 if beneficiary unresolved;
       409 {"error":"duplicate","existing_visit_id"} if same beneficiary + visit_type already
       confirmed today, unless body {"force":true})
POST /api/visits/sync {"client_id","household_id","visit_type","symptoms":[],"services_given":[],
       "recorded_at"} → ConfirmResult   (offline queue; idempotent on client_id: same result twice)
GET  /api/rules       → {"danger_rules":[...],"rates":{"ANC_VISIT":100,...},"sample":true}
GET  /api/hisaab?month=YYYY-MM (default current) →
       {"month","earned","approved","awaiting_anm","pending_followup_total","pending_followup":[Line],
        "lines":[Line],"text","speech"}
GET  /api/anm/claims?month= → {"lines":[Line + "visit":Visit + "alerts":[Alert]]}
POST /api/anm/claims/{line_id}/approve → Line
POST /api/anm/claims/{line_id}/query {"note"} → Line
POST /api/claims/{line_id}/reply {"text"} → Line   (1-500 chars; only from `queried`, else 409)
GET  /api/anm/visits/{visit_id} → {"visit":Visit,"household":Household,"alerts":[Alert],"lines":[Line],"earlier":[Visit]}
GET  /api/notices, /api/anm/notices → {"unread":int,"items":[Notice]}   (ASHA side, supervisor side; max 50)
POST /api/notices/read, /api/anm/notices/read {"ids":[int]} → {"unread":int}
GET  /api/claim-form?month= → text/html printable monthly claim form (SAMPLE rates)
POST /api/stt (multipart "audio") → {"transcript"}  | 503 {"error":"key not set"}   (AGENT C)
POST /api/tts {"text","lang":"hi-IN"} → audio/wav    | 503 {"error":"key not set"}   (AGENT C)

Draft = {"draft_id","transcript",
  "fields":{"beneficiary_id":int|null,"beneficiary_name":str|null,"visit_type":str|null,
            "pregnancy_month":int|null,"child_age_days":int|null,"symptoms":[],"services_given":[],
            "referral_made":bool},
  "candidates":[{"id","name","name_hi","category"}],   // non-empty when the name is ambiguous
  "missing":["beneficiary"|"visit_type"|...],           // what to ask for next
  "low_confidence":[field names],
  "question":{"text","speech"}|null,                    // the one thing to ask next, if any
  "readback":{"text","speech"},                         // "...Sahi hai?"
  "source":"rules"|"llm"}
ConfirmResult = {"visit":Visit,"alerts":[Alert],"claim_lines":[Line],"earned_total":int,
  "text","speech"}   // e.g. "Yeh ANC visit aapke claim mein jud gayi." + alert first if any
Alert = {"rule_id","household_id","text","speech","created_at"}
Line  = {"id","visit_id","household_id","name","code","amount","status","note","reply","created_at"}
Notice = {"id","kind","visit_id","household_id","name","name_hi","visit_type","line_ids","amount","note","reply",
          "created_at","read"}   // supervisor: danger|approval|answered; ASHA: approved|query. created_at is UTC ("...Z").
          // Claims of one visit decided alike share one unread notice: reply to each id in line_ids.
Visit = {"id","household_id","visit_type","pregnancy_month","child_age_days","symptoms",
         "services_given","referral_made","transcript","visit_date","client_id"}
Errors: {"error": "<message>"} with a 4xx/5xx status.
```

## Python interfaces between AGENT A and AGENT C

```python
# app/nlu/extract.py
def extract(transcript: str, households: list[dict]) -> dict:
    """Returns {"fields": {...as Draft.fields}, "candidates": [...], "missing": [...],
    "low_confidence": [...], "source": "rules"|"llm"}. Deterministic rules first; calls
    app.nlu.llm only if GEMINI_API_KEY is set AND rules could not find beneficiary or visit_type."""
def apply_correction(fields: dict, utterance: str, households: list[dict]) -> dict:
    """Same return shape; only fields mentioned in utterance change."""
# app/nlu/intent.py
def classify(transcript: str) -> str   # one of the /api/intent values
# app/nlu/speech.py
def readback(fields: dict, household: dict | None) -> dict        # {"text","speech"}
def question_for(missing: list[str], candidates: list[dict]) -> dict | None
def number_words_hi(n: int) -> str     # 7 -> "सात"
# app/voice/routes.py
router: fastapi.APIRouter              # /api/stt and /api/tts; AGENT A includes it in main.py
```
households dicts have keys: id, name, name_hi, aliases, category, pregnancy_month, child_dob.

## TypeScript interface between AGENT B and AGENT C (`web/src/voice/index.ts`)

```ts
export type VoiceMode = "sarvam" | "browser" | "none";
export function voiceStatus(): Promise<{ stt: VoiceMode; tts: VoiceMode }>;
export function listenOnce(opts?: { onPartial?: (text: string) => void; signal?: AbortSignal }): Promise<string>;
export function stopListening(): void;          // push-to-talk release: finish and resolve
export function speak(speech: string): Promise<void>;  // resolves when audio ends; never throws
export function cancelSpeech(): void;
// web/src/samples.ts
export const SAMPLE_UTTERANCES: { label: string; transcript: string }[];
```
listenOnce rejects with Error("no-speech" | "not-allowed" | "unsupported" | "network").
The coordinator has put a working minimal stub there so AGENT B can build immediately.

## Test scenarios (must pass before done)

1. Normal ANC: "Lalita, chaar mahine, BP check kiya, iron ki goli di" → ANC, month 4, services
   bp_check + ifa_tablets, no alert, ₹100 line.
2. Danger: "Sunita, saat mahine, pairon mein sujan, sir dard bhi hai" → resolves to Sunita Devi
   (pregnancy words + only pregnant Sunita; category breaks name ties). Symptoms
   swelling+headache → ANC-02 alert, ₹100 line.
3. Newborn: "Rekha ke bachche ko bukhar hai, doodh nahi pi raha" → HBNC, fever + not_feeding →
   HBNC-01 and HBNC-02 alerts.
4. Correction: draft month 7 then "nahi, aath mahine" → month 8, nothing else changes.
5. Offline: POST /api/visits/sync twice with the same client_id → one visit, same result.
6. Duplicate name: "Sunita ko Copper-T ke liye bataya" (FP context) → resolves to Sunita Kumari;
   "Sunita aayi thi" with no context → two candidates, question asks "Sunita Devi ya Sunita Kumari?"
7. Month end: hisaab.earned equals the exact sum of awaiting_anm + approved lines.
Also Devanagari input must work: "सुनीता सात महीने पैरों में सूजन सिर दर्द" → same as #2
(Chrome hi-IN speech recognition returns Devanagari).

---

# v2 — Conversation brain (supersedes the one-shot draft flow in the UI)

Principle: **AI listens, rules decide.** An LLM interprets free, natural speech (any phrasing, Hindi/
Bhojpuri/Hinglish, several facts in one breath, corrections, questions). Danger rules and money stay
deterministic (danger.py, claims.py) and every LLM output is validated against the code lists before
use. Provider order: `GEMINI_API_KEY` (Gemini free tier, function calling) → `SARVAM_API_KEY` (Sarvam
LLM chat completions, if its tool calling is verified) → keyless fallback = the existing rule engine
(app/nlu) wrapped into the same response shape. The app must still start and work with no keys.

## One endpoint for every spoken turn
```
POST /api/converse {"session_id": str|null, "transcript": str, "screen": "home"|"draft"|"result"|"hisaab"|"household"}
→ {"session_id": str,
   "reply": {"text": Roman Hinglish, "speech": Devanagari},     // what Didi says back, short and warm
   "actions": [Action],                                          // zero or more UI updates, in order
   "expect_reply": bool,                                         // true → UI auto-listens after speaking
   "brain": "gemini"|"sarvam"|"rules"}
Action =
  {"type":"show_draft","draft":Draft}                // new or updated visit read-back (Draft as v1)
  {"type":"confirmed","result":ConfirmResult}         // visit saved; alerts + claim lines (as v1)
  {"type":"disambiguate","candidates":[HouseholdCard],"question":{"text","speech"}}
  {"type":"show_today","today":Today}
  {"type":"show_hisaab","hisaab":Hisaab,"focus"?:"approvals"}  // "supervisor wala": mark what waits for approval
  {"type":"navigate","to":"settings"|"back"}         // home is show_today
  {"type":"show_household","household":HouseholdCard,"recent_visits":[Visit],"open_claims":[Line]}
  {"type":"household_added","household":HouseholdCard}
  {"type":"cancelled"}
HouseholdCard = Household + {"husband_name","father_name","tola","landmark","age","summary_text"}
```
Session state (server-side, SQLite table `sessions`, keyed by session_id, 2 h TTL): current draft_id,
pending disambiguation, last 12 turns. The brain must handle, by voice alone:
- Free narration of a visit in any order, with filler and context; multiple symptoms/services.
- Corrections in natural language at any point ("nahi nahi, aath mahine", "Sunita nahi, Savita").
- Confirmation in any natural form ("haan", "sab sahi hai", "save kar do"); unclear → ask once.
- **Same names:** never guess between people. Disambiguate by what an ASHA actually knows: husband or
  father name, tola/ward, landmark, life stage ("Ramesh ji wali Sunita, jo pregnant hai"). The question
  names the distinguishing detail: "Kaun si Sunita — Ramesh ji ki patni (Purab tola) ya Suresh ji ki
  patni (Mandir ke paas)?" Answers like "Ramesh wali", "mandir wali", "pregnant wali" resolve it.
- Questions about her work: "Sunita ka kaun sa mahina chal raha hai?", "Pooja ka follow-up hua?",
  "kal kahan jaana hai?", "is hafte kitne teeke baaki hain?", "mera hisaab".
- Adding a new household by voice when a name is unknown ("naya ghar jodo: Kavita, Mohan ki patni,
  Uttar tola, teen mahine pregnant").
- Several visits in one breath ("Sunita aur Lalita dono ke yahan gayi…") → one draft at a time, says
  "pehle Sunita, phir Lalita".
Tools the LLM may call (implemented in Python, validated): find_households(query), get_household(id),
upsert_draft(fields), confirm_draft(force?), get_today(), get_hisaab(month?), add_household(fields),
cancel_draft(). The LLM never computes money, never decides danger signs, never diagnoses.
Register additions (seed): every household gets husband_name or father_name, tola (Purab/Paschim/
Uttar/Dakshin tola, Mandir tola), landmark, age. Seed at least 3 Sunitas (Sunita Devi pregnant 7m
Ramesh ki patni Purab tola; Sunita Kumari eligible couple Suresh ki patni Mandir ke paas; Sunita
Devi with a 4-month-old child, Mahesh ki patni, Paschim tola) and 2 Rekhas.
