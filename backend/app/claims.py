"""ASHA incentive claims: rates from data/incentives.json, stages computed from visits and household facts.

Stages: condition_pending (a named condition is still due) -> ready (conditions met, payable on a date)
-> awaiting_anm -> approved (or queried). Sources for every amount are in the data file and
research/asha-research.md.
"""
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

TABLE = json.loads((Path(__file__).parent / "data" / "incentives.json").read_text(encoding="utf-8"))
ITEMS = {(item["code"], item["state"]): item for item in TABLE["items"]}
RATES = {code: item["amount"] for (code, state), item in ITEMS.items() if state == "national"}
RATE_VERSION = TABLE["label"]
ROUTINE_MONTHLY = int(os.getenv("ROUTINE_MONTHLY_RUPEES") or TABLE["routine_monthly"]["amount"])
# Rupees a due-list item can unlock, by visit kind.
CODE_BY_TYPE = {"ANC": "JSY_ANC", "HBNC": "HBNC", "IMMUNISATION": "FULL_IMMUNISATION", "FP_REFERRAL": "FP_REFERRAL"}
OPEN = ("condition_pending", "ready")
ONCE = {"JSY_ANC", "JSY_DELIVERY", "HBNC", "HRP_OUTCOME", "FULL_IMMUNISATION", "COMPLETE_IMMUNISATION"}
FP_CODES = ("FP_REFERRAL", "FP_ANTARA", "FP_NSV")
ANTARA = re.compile(r"antara|antra|अंतरा|अन्तरा", re.I)
HBNC_ORDINAL_HI = {1: "पहले", 3: "तीसरे", 7: "सातवें", 14: "चौदहवें", 21: "इक्कीसवें", 28: "अट्ठाईसवें", 42: "बयालीसवें"}
FULL_IMMUNISATION_DAY = 270  # MR-1 at 9 months closes the first-year series
LINE_SELECT = """
SELECT c.id, c.visit_id, c.household_id, h.name, h.name_hi, c.code, c.amount, c.status, c.note, c.reply,
       c.condition, c.condition_hi, c.due_date, c.payable_on, c.created_at
FROM claim_lines c JOIN households h ON h.id = c.household_id
"""

HINDI_UNDER_100 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ "
    "दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस "
    "तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस "
    "चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास "
    "पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ "
    "साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर "
    "सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी "
    "अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी "
    "नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()


def number_words_hi(amount):
    if amount < 100:
        return HINDI_UNDER_100[amount]
    for unit, word in ((10_000_000, "करोड़"), (100_000, "लाख"), (1_000, "हज़ार"), (100, "सौ")):
        if amount >= unit:
            count, remainder = divmod(amount, unit)
            result = f"{number_words_hi(count)} {word}"
            return f"{result} {number_words_hi(remainder)}" if remainder else result


FP_METHODS = (
    (r"cop(?:per|ar)[ -]*t|कॉपर[ -]*टी|कापर[ -]*टी|कोपर[ -]*टी|iucd|आईयूसीडी", "Copper-T", "कॉपर-टी"),
    (r"antara|antra|अंतरा|अन्तरा", "Antara injection", "अंतरा इंजेक्शन"),
    (r"nas[ -]*bandi|नस ?बंदी", "Nasbandi", "नसबंदी"),
    (r"chhaya (?:ki )?goli|छाया (?:की )?गोली", "Chhaya goli", "छाया गोली"),
)


def rate(code, state=None):
    item = ITEMS.get((code, (state or "national").lower())) or ITEMS.get((code, "national"))
    return item["amount"] if item else 0


def hbnc_days(delivery_type):
    days = ITEMS[("HBNC", "national")]["schedule_days"]
    return days.get(delivery_type or "institutional", days["institutional"])


def hbnc_slot(days, dob, visit_date):
    """The scheduled day a visit counts for: the latest one on or before it, so a late visit still fills its slot."""
    reached = [day for day in days if day <= (visit_date - dob).days + 1]
    return reached[-1] if reached else None


def hbnc_missed(days, day, life_day):
    """A slot is missed once the next scheduled day (or day 45, when she is paid) has come."""
    later = [scheduled for scheduled in days if scheduled > day]
    return life_day >= (later[0] if later else 45)


def hbyc_due_dates(dob):
    return [(months, dob + timedelta(days=round(months * 30.4))) for months in ITEMS[("HBYC", "national")]["schedule_months"]]


def fp_method(transcript):
    """(text, speech) of the one FP method named in a referral, else a generic label."""
    methods = [
        (text, speech) for pattern, text, speech in FP_METHODS
        if re.search(rf"(?<!\w)(?:{pattern})(?!\w)", transcript or "", re.IGNORECASE)
    ]
    if len(methods) == 1 and not re.search(r"(?<!\w)(?:nahi+n?|not|no|नहीं|नही|ना|न)(?!\w)", transcript, re.IGNORECASE):
        return methods[0]
    return "Family planning referral", "परिवार नियोजन रेफ़रल"


def _latest(db, household_id, code, due_date=None):
    return db.execute(
        "SELECT * FROM claim_lines WHERE household_id = ? AND code = ? AND (? IS NULL OR due_date = ?) ORDER BY id DESC LIMIT 1",
        (household_id, code, due_date, due_date),
    ).fetchone()


def _put(db, household_id, code, visit_id, created_at, status, *, condition=(None, None), due_date=None,
         payable_on=None, existing=None):
    """Insert a line, or move an open one to its new stage. Returns the line id, or None if nothing changed."""
    values = (status, *condition, due_date, payable_on)
    if existing is not None:
        current = (existing["status"], existing["condition"], existing["condition_hi"], existing["due_date"], existing["payable_on"])
        if existing["status"] not in OPEN or current == values:
            return None
        # A line joins the claim form of the month it becomes claimable.
        claimed_at = (f"{payable_on}T00:00:00" if payable_on else created_at) if status == "awaiting_anm" else existing["created_at"]
        db.execute(
            "UPDATE claim_lines SET status = ?, condition = ?, condition_hi = ?, due_date = ?, payable_on = ?, created_at = ? WHERE id = ?",
            (*values, claimed_at, existing["id"]),
        )
        return existing["id"]
    return db.execute(
        """
        INSERT INTO claim_lines (visit_id, household_id, code, amount, status, condition, condition_hi, due_date, payable_on, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (visit_id, household_id, code, rate(code), *values, created_at),
    ).lastrowid


def hbnc_state(db, household_id, dob, delivery_type, today):
    """HBNC pays once on day 45, after every scheduled visit (HBNC guidelines 2014, p.11)."""
    days = hbnc_days(delivery_type)
    payable = dob + timedelta(days=ITEMS[("HBNC", "national")]["payable_day"] - 1)
    life_day = (today - dob).days + 1
    done = set()
    for (visit_date,) in db.execute(
        "SELECT visit_date FROM visits WHERE household_id = ? AND visit_type = 'HBNC' AND visit_date BETWEEN ? AND ?",
        (household_id, dob.isoformat(), today.isoformat()),
    ):
        if slot := hbnc_slot(days, dob, date.fromisoformat(visit_date)):
            done.add(slot)
    missing = [day for day in days if day not in done]
    if missing:
        day = missing[0]
        verb, verb_hi = ("chhoot gaya", "छूट गई") if hbnc_missed(days, day, life_day) else ("baaki hai", "बाकी है")
        return {
            "status": "condition_pending",
            "condition": (f"ke bachche ka day-{day} visit {verb}",
                          f"के बच्चे की {HBNC_ORDINAL_HI[day]} दिन की विज़िट {verb_hi}"),
            "due_date": (dob + timedelta(days=day - 1)).isoformat(),
            "payable_on": payable.isoformat(),
        }
    if today < payable:
        return {
            "status": "ready",
            "condition": ("ke bachche ke saare HBNC visit ho gaye, day 45 par claim banega",
                          "के बच्चे की सारी विज़िट हो गईं, पैंतालीसवें दिन क्लेम बनेगा"),
            "due_date": payable.isoformat(),
            "payable_on": payable.isoformat(),
        }
    return {"status": "awaiting_anm", "payable_on": payable.isoformat()}


def hrp_outcome_state(dob, today):
    payable = dob + timedelta(days=ITEMS[("HRP_OUTCOME", "national")]["payable_day"] - 1)
    if today >= payable:
        return {"status": "awaiting_anm", "payable_on": payable.isoformat()}
    return {
        "status": "condition_pending",
        "condition": ("ka HRP swasth parinaam day 45 par pakka hoga", "का स्वस्थ परिणाम पैंतालीसवें दिन पक्का होगा"),
        "due_date": payable.isoformat(),
        "payable_on": payable.isoformat(),
    }


def hrp_visit(db, visit, created_at):
    """E-PMSMA: Rs 100 each time a high-risk pregnancy is taken to a doctor, max 3."""
    if visit["visit_type"] != "ANC" or not visit["referral_made"]:
        return None
    if not db.execute("SELECT 1 FROM alerts WHERE visit_id = ?", (visit["id"],)).fetchone():
        return None
    done = db.execute(
        "SELECT COUNT(*), SUM(visit_id = ?) FROM claim_lines WHERE household_id = ? AND code = 'HRP_VISIT'",
        (visit["id"], visit["household_id"]),
    ).fetchone()
    if done[0] >= ITEMS[("HRP_VISIT", "national")]["max_count"] or done[1]:
        return None
    return _put(db, visit["household_id"], "HRP_VISIT", visit["id"], created_at, "awaiting_anm")


def on_visit(db, visit, household, created_at):
    """Claim lines this saved visit creates or moves forward; returns their ids."""
    household_id, kind, visit_id = visit["household_id"], visit["visit_type"], visit["id"]
    visit_day = date.fromisoformat(visit["visit_date"])
    other, services = visit.get("other") or [], visit["services_given"]
    touched = []

    def put(code, status, **stage):
        line_id = _put(db, household_id, code, visit_id, created_at, status, **stage)
        if line_id:
            touched.append(line_id)

    if kind == "ANC":
        if not _latest(db, household_id, "JSY_ANC"):
            put("JSY_ANC", "awaiting_anm")
        if line_id := hrp_visit(db, visit, created_at):
            touched.append(line_id)

    dob = date.fromisoformat(household["child_dob"]) if household["child_dob"] else None
    if dob and "delivered" in other:
        if household["delivery_type"] != "home" and not _latest(db, household_id, "JSY_DELIVERY"):
            put("JSY_DELIVERY", "awaiting_anm")
        if _latest(db, household_id, "HRP_VISIT") and not _latest(db, household_id, "HRP_OUTCOME"):
            put("HRP_OUTCOME", **hrp_outcome_state(dob, visit_day))
    if dob and (kind == "HBNC" or "delivered" in other) and 0 <= (visit_day - dob).days < 45:
        state = hbnc_state(db, household_id, dob, household["delivery_type"], visit_day)
        put("HBNC", **state, existing=_latest(db, household_id, "HBNC"))
    if dob and kind in ("HBNC", "OTHER"):
        due = hbyc_due_dates(dob)
        for index, (_, due_day) in enumerate(due):
            window_end = due[index + 1][1] if index + 1 < len(due) else due_day + timedelta(days=91)
            if due_day <= visit_day < window_end and not _latest(db, household_id, "HBYC", due_day.isoformat()):
                put("HBYC", "awaiting_anm", due_date=due_day.isoformat())

    age = visit.get("child_age_days")
    if kind == "IMMUNISATION" and "vaccine_given" in services and age is not None:
        if age < FULL_IMMUNISATION_DAY:
            if not _latest(db, household_id, "FULL_IMMUNISATION"):
                put("FULL_IMMUNISATION", "condition_pending",
                    condition=("ke bachche ka 9 mahine wala MR teeka baaki hai", "के बच्चे का नौ महीने वाला एम आर टीका बाकी है"),
                    due_date=(visit_day + timedelta(days=FULL_IMMUNISATION_DAY - age)).isoformat())
        elif age <= 365:
            put("FULL_IMMUNISATION", "awaiting_anm", existing=_latest(db, household_id, "FULL_IMMUNISATION"))
        elif age <= 730 and not _latest(db, household_id, "COMPLETE_IMMUNISATION"):
            put("COMPLETE_IMMUNISATION", "awaiting_anm")

    if kind == "FP_REFERRAL":
        code = "FP_ANTARA" if ANTARA.search(visit.get("transcript") or "") else "FP_REFERRAL"
        pending = db.execute(
            f"SELECT * FROM claim_lines WHERE household_id = ? AND code IN {FP_CODES} AND status IN {OPEN} ORDER BY created_at, id LIMIT 1",
            (household_id,),
        ).fetchone()
        if "fp_service_done" in services:
            if pending:
                put(pending["code"], "awaiting_anm", existing=pending)
            else:
                put(code, "awaiting_anm")
        else:
            method, method_hi = fp_method(visit.get("transcript"))
            put(code, "condition_pending", condition=(f"ka {method} follow-up baaki hai", f"का {method_hi} फ़ॉलो-अप बाकी है"))
    return touched


def refresh(db, today, household_id=None):
    """Move day-45 claims forward as the calendar passes; nothing else changes without a visit."""
    for line in db.execute(
        f"""
        SELECT c.*, h.child_dob, h.delivery_type FROM claim_lines c JOIN households h ON h.id = c.household_id
        WHERE c.status IN {OPEN} AND c.code IN ('HBNC', 'HRP_OUTCOME') AND h.child_dob IS NOT NULL
          AND (? IS NULL OR c.household_id = ?)
        """,
        (household_id, household_id),
    ).fetchall():
        dob = date.fromisoformat(line["child_dob"])
        if line["code"] == "HBNC":
            state = hbnc_state(db, line["household_id"], dob, line["delivery_type"], today)
        else:
            state = hrp_outcome_state(dob, today)
        _put(db, line["household_id"], line["code"], line["visit_id"], f"{today}T00:00:00", **state, existing=line)


def get_line(db, line_id):
    row = db.execute(LINE_SELECT + " WHERE c.id = ?", (line_id,)).fetchone()
    return dict(row) if row else None


def month_lines(db, month):
    return [
        dict(row)
        for row in db.execute(
            LINE_SELECT + " WHERE c.created_at >= ? AND c.created_at < ? ORDER BY c.created_at, c.id",
            (f"{month}-01", f"{month}-32"),
        )
    ]


def stuck_reason(line):
    """'Sunita Devi ke bachche ka day-14 visit baaki hai, ₹250 atka hai.' and its Devanagari pair."""
    amount = line["amount"]
    return (
        f"{line['name']} {line['condition']}, ₹{amount:,} atka hai.",
        f"{line['name_hi']} {line['condition_hi']}, {number_words_hi(amount)} रुपये अटके हैं।",
    )


def month_summary(db, month, today):
    lines = month_lines(db, month)
    if month == today.strftime("%Y-%m"):
        seen = {line["id"] for line in lines}
        lines += [
            dict(row) for row in db.execute(LINE_SELECT + f" WHERE c.status IN {OPEN} ORDER BY c.created_at, c.id")
            if row["id"] not in seen
        ]
    approved = sum(line["amount"] for line in lines if line["status"] == "approved")
    awaiting = sum(line["amount"] for line in lines if line["status"] == "awaiting_anm")
    pending = sorted((line for line in lines if line["status"] in OPEN),
                     key=lambda line: (line["due_date"] is None, line["due_date"] or "", line["id"]))
    for line in pending:
        line["reason_text"], line["reason_speech"] = stuck_reason(line)
    stuck = sum(line["amount"] for line in pending)
    earned = approved + awaiting
    text = f"Is mahine aapke ₹{earned:,} bante hain."
    speech = f"इस महीने आपके {number_words_hi(earned)} रुपये बनते हैं।"
    if pending:
        first = pending[0]
        text += f" ₹{stuck:,} atka hai. Sabse pehle: {first['name']} {first['condition']}."
        speech += f" {number_words_hi(stuck)} रुपये अटके हैं। सबसे पहले: {first['name_hi']} {first['condition_hi']}।"
    if pending:
        stuck_text = f"₹{stuck:,} atka hai. " + " ".join(line["reason_text"] for line in pending[:3])
        stuck_speech = f"{number_words_hi(stuck)} रुपये अटके हैं। " + " ".join(line["reason_speech"] for line in pending[:3])
        if len(pending) > 3:
            stuck_text += f" Aur {len(pending) - 3} claim baaki, list screen par hai."
            stuck_speech += f" और {number_words_hi(len(pending) - 3)} क्लेम बाकी हैं, सूची स्क्रीन पर है।"
    else:
        stuck_text, stuck_speech = "Koi paisa atka nahi hai.", "कोई पैसा अटका नहीं है।"
    return {
        "month": month,
        "earned": earned,
        "approved": approved,
        "awaiting_anm": awaiting,
        "pending_followup_total": stuck,
        "pending_followup": pending,
        "lines": lines,
        "routine_monthly": ROUTINE_MONTHLY,
        "rate_version": RATE_VERSION,
        "text": text,
        "speech": speech,
        "stuck_text": stuck_text,
        "stuck_speech": stuck_speech,
    }
