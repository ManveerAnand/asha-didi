RATES = {"ANC_VISIT": 100, "HBNC_VISIT": 50, "IMMUNISATION": 50, "FP_REFERRAL": 300}
CODE_BY_TYPE = {
    "ANC": "ANC_VISIT",
    "HBNC": "HBNC_VISIT",
    "IMMUNISATION": "IMMUNISATION",
    "FP_REFERRAL": "FP_REFERRAL",
}
LINE_SELECT = """
SELECT c.id, c.visit_id, c.household_id, h.name, c.code, c.amount, c.status, c.note, c.created_at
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


def create_claim(db, visit_id, household_id, visit_type, services, created_at):
    code = CODE_BY_TYPE.get(visit_type)
    if code is None:
        return None

    status = "awaiting_anm"
    if code == "FP_REFERRAL":
        if "fp_service_done" in services:
            pending = db.execute(
                """
                SELECT id FROM claim_lines
                WHERE household_id = ? AND code = 'FP_REFERRAL' AND status = 'pending_followup'
                ORDER BY created_at, id LIMIT 1
                """,
                (household_id,),
            ).fetchone()
            if pending:
                db.execute("UPDATE claim_lines SET status = ? WHERE id = ?", (status, pending["id"]))
                return pending["id"]
        else:
            status = "pending_followup"

    return db.execute(
        """
        INSERT INTO claim_lines (visit_id, household_id, code, amount, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (visit_id, household_id, code, RATES[code], status, created_at),
    ).lastrowid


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


def month_summary(db, month):
    lines = month_lines(db, month)
    approved = sum(line["amount"] for line in lines if line["status"] == "approved")
    awaiting = sum(line["amount"] for line in lines if line["status"] == "awaiting_anm")
    pending = [line for line in lines if line["status"] == "pending_followup"]
    earned = approved + awaiting
    text = f"Didi, is mahine aapke ₹{earned:,} bante hain."
    speech = f"दीदी, इस महीने आपके {number_words_hi(earned)} रुपये बनते हैं।"
    count = len(pending)
    if count == 1:
        text += " Ek family planning referral pending hai."
        speech += " परिवार नियोजन का एक रेफरल बाकी है।"
    elif count > 1:
        count_text = "Do" if count == 2 else str(count)
        text += f" {count_text} family planning referral pending hain."
        speech += f" परिवार नियोजन के {number_words_hi(count)} रेफरल बाकी हैं।"
    return {
        "month": month,
        "earned": earned,
        "approved": approved,
        "awaiting_anm": awaiting,
        "pending_followup_total": sum(line["amount"] for line in pending),
        "pending_followup": pending,
        "lines": lines,
        "text": text,
        "speech": speech,
    }
