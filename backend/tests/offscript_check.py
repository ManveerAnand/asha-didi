"""Off-script battery: what a mentor might say, through /api/converse with no paid keys (the rules brain, the offline path).

Run from backend/:  PYTHONUTF8=1 python tests/offscript_check.py
Each case is a list of turns in one session; the check looks at the last reply. Prints failures and a score.
"""
import json
import time
import os
import sys
import tempfile

for key in list(os.environ):
    if key.startswith(("SARVAM_API_KEY", "GEMINI_API_KEY")):
        os.environ[key] = ""
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["INDICF5_URL"] = "http://127.0.0.1:9"
sys.path.insert(0, ".")
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
client.__enter__()


def types(r):
    return [a["type"] for a in r.get("actions", [])]


def draft(r):
    return next((a["draft"] for a in r.get("actions", []) if a["type"] == "show_draft"), None)


def is_draft(name=None, month=None, symptoms=(), bp=None, visit_type=None):
    def check(r):
        d = draft(r)
        if not d:
            return f"no draft ({types(r)})"
        f = d["fields"]
        if name and name.lower() not in (f.get("beneficiary_name") or "").lower():
            return f"name {f.get('beneficiary_name')!r} candidates={[c.get('name') for c in d.get('candidates', [])]}"
        if month and f.get("pregnancy_month") != month:
            return f"month {f.get('pregnancy_month')}"
        missing = set(symptoms) - set(f.get("symptoms", []))
        if missing:
            return f"symptoms {f.get('symptoms')} missing {missing}"
        if bp and (f["readings"].get("bp_sys"), f["readings"].get("bp_dia")) != bp:
            return f"bp {f['readings']}"
        if visit_type and f.get("visit_type") != visit_type:
            return f"type {f.get('visit_type')}"
        return None
    return check


def no_draft(r):
    return f"made a draft: {draft(r)['fields']}" if draft(r) else None


def has(action):
    return lambda r: None if action in types(r) else f"no {action} ({types(r)})"


def not_saved(r):
    return "saved" if "confirmed" in types(r) else None


def asks_or_lists(r):
    # an unknown name must not silently become someone else
    d = draft(r)
    if not d:
        return None if ("disambiguate" in types(r) or "household_added" in types(r) or r["reply"]["text"]) else "silent"
    f = d["fields"]
    return None if not f.get("beneficiary_id") or d.get("candidates") else f"matched to {f.get('beneficiary_name')}"


V = "Lalita"  # a seeded ANC household
CASES = [
    # --- well-formed visits, many ways of saying them ---
    (["Lalita chaar mahine BP 130 by 85"], is_draft(V, 4, bp=(130, 85))),
    (["Lalita ke ghar gayi thi, chautha mahina chal raha hai, BP ek sau tees by pachaasi"], is_draft(V, 4, bp=(130, 85))),
    (["ललिता के यहाँ गई, चार महीने की गर्भवती है, बीपी 130/85"], is_draft(V, 4, bp=(130, 85))),
    (["I visited Lalita, she is four months pregnant, BP 130 over 85"], is_draft(V, 4, bp=(130, 85))),
    (["Lalita Devi, 4 months, blood pressure 130/85, gave iron tablets"], is_draft(V, 4, bp=(130, 85))),
    (["haan toh Lalita, uska BP tha 130 aur 85, aur chaar mahine"], is_draft(V, 4, bp=(130, 85))),
    (["lalitha four month bp one thirty eighty five"], is_draft(V, 4)),
    (["umm... Lalita... BP... 120 by 80... chaar mahine"], is_draft(V, 4, bp=(120, 80))),
    (["Sunita ka saatvan mahina hai sab theek hai"], is_draft("Sunita", 7)),
    (["sunita 7 month normal checkup done"], is_draft("Sunita", 7)),
    (["Rekha ke bacche ko dekha, teen din ka hai, doodh pee raha hai"], is_draft("Rekha", visit_type="HBNC")),
    (["Anjali ko aaj teeka lagaya"], is_draft("Anjali", visit_type="IMMUNISATION")),
    (["Pooja ka copper T lag gaya"], is_draft("Pooja", visit_type="FP_REFERRAL")),
    # --- danger signs, said loosely ---
    (["Sunita aath mahine, sir mein bahut tez dard aur aankhon ke aage andhera"], is_draft("Sunita", 8, symptoms={"headache"})),
    (["Sunita ko khoon aa raha hai"], is_draft("Sunita", symptoms={"bleeding"})),
    (["Sunita bleeding ho rahi hai eighth month"], is_draft("Sunita", symptoms={"bleeding"})),
    (["Sunita ke pair bahut sooj gaye hain"], is_draft("Sunita", symptoms={"swelling"})),
    (["Rekha ka baby doodh nahi pee raha aur bukhar hai"], is_draft("Rekha", symptoms={"not_feeding", "fever"})),
    (["Rekha ke bacche ki saans tez chal rahi hai"], is_draft("Rekha", symptoms={"fast_breathing"})),
    (["Sunita ko daure pad rahe hain"], is_draft("Sunita", symptoms={"fits"})),
    (["Lalita BP 160 by 110"], is_draft(V, bp=(160, 110))),
    # --- negation must not invent danger ---
    (["Lalita ko sir dard nahi hai, bukhar bhi nahi, sab theek"],
     lambda r: is_draft(V)(r) or (f"invented {draft(r)['fields']['symptoms']}" if draft(r)["fields"]["symptoms"] else None)),
    # --- questions and navigation ---
    # --- she is not done yet: listen, don't push to save ---
    (["Pooja chaar mahine", "nahi ruko, abhi aur batana hai"], lambda r: None if "sun rahi" in r["reply"]["text"] else r["reply"]["text"]),
    (["mera hisaab batao"], has("show_hisaab")),
    (["is mahine kitna paisa bana"], has("show_hisaab")),
    (["how much money did I earn this month"], has("show_hisaab")),
    (["aaj kahan kahan jaana hai"], has("show_today")),
    (["aage kya kaam hai"], has("show_today")),
    (["what do I have to do today"], has("show_today")),
    # two Sunita Devis are in the register, so "which one?" is right
    (["Sunita Devi ka ghar kholo"], lambda r: None if {"show_household", "navigate", "disambiguate"} & set(types(r)) else f"no open ({types(r)})"),
    (["Lalita ka ghar kholo"], lambda r: None if {"show_household", "navigate"} & set(types(r)) else f"no open ({types(r)})"),
    # --- off-domain, small talk, nonsense: must not make a visit ---
    (["aap kya kar sakti ho"], no_draft),
    (["what can you do"], no_draft),
    (["namaste didi"], no_draft),
    (["aaj mausam kaisa hai"], no_draft),
    (["mujhe ek joke sunao"], no_draft),
    (["asdf qwerty blah"], no_draft),
    (["hello hello mic testing one two three"], no_draft),
    (["who made you"], no_draft),
    (["thank you didi"], no_draft),
    (["Modi ji ke baare mein batao"], no_draft),
    (["…"], no_draft),
    # --- unknown or new person ---
    (["Kavita Sharma, paanch mahine, BP 120 by 80"], asks_or_lists),
    (["Priyanka ke ghar gayi, teen mahine"], asks_or_lists),
    # --- multi-turn: confirm, refuse, correct ---
    (["Lalita chaar mahine BP 130 by 85", "haan"], has("confirmed")),
    (["Mamta teen mahine BP 120 by 80", "haan likh do"], has("confirmed")),
    (["Kavita paanch mahine BP 110 by 70", "yes save it"], has("confirmed")),
    (["Geeta chhe mahine", "nahi"], not_saved),
    (["Manju saat mahine", "ना दीदी, अभी मत लिखीं"], not_saved),
    (["Neelam aath mahine", "no don't save"], not_saved),
    (["Seema teen mahine BP 130 by 85", "nahi, BP 140 by 90 tha"], is_draft("Seema", bp=(140, 90))),
    (["Sangeeta chaar mahine BP 130 by 85", "mahina paanch hai chaar nahi"], is_draft("Sangeeta", 5)),
    (["Renu chaar mahine BP 130 by 85", "aur iron ki goli bhi di"], is_draft("Renu", 4, bp=(130, 85))),
    (["Lalita chaar mahine", "mera hisaab batao"], has("show_hisaab")),
    # --- two people at once ---
    (["Lalita chaar mahine aur Sunita saat mahine"], lambda r: None if draft(r) or r["reply"]["text"] else "silent"),
]


def run():
    fails = []
    for turns, check in CASES:
        session = None
        for n, turn in enumerate(turns):
            if n:
                time.sleep(1.1)  # she has finished speaking; a reply over her read-back is asked again on purpose
            body = {"transcript": turn, "engine_mode": "local", **({"session_id": session} if session else {})}
            response = client.post("/api/converse", json=body)
            if response.status_code != 200:
                fails.append((turns, f"HTTP {response.status_code}: {response.text[:200]}", ""))
                break
            r = response.json()
            session = r.get("session_id")
        else:
            problem = check(r)
            if problem:
                fails.append((turns, problem, r["reply"]["text"][:160]))
    for turns, problem, said in fails:
        print(f"FAIL {' / '.join(turns)!r}\n     {problem}\n     said: {said}")
    print(f"\n{len(CASES) - len(fails)}/{len(CASES)} passed")
    return len(fails)


if __name__ == "__main__":
    sys.exit(1 if run() else 0)
