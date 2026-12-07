from .numbers import number_words_hi, number_words_roman
from .readings import other_labels, reading_labels, reading_symptoms


_SYMPTOM_LABELS = {
    "swelling": ("sujan", "सूजन"),
    "headache": ("sir dard", "सिर दर्द"),
    "blurred_vision": ("dhundhla dikhna", "धुंधला दिखना"),
    "bleeding": ("khoon aana", "खून आना"),
    "fits": ("jhatke", "झटके"),
    "high_fever": ("tez bukhar", "तेज़ बुखार"),
    "severe_abdominal_pain": ("pet mein tez dard", "पेट में तेज़ दर्द"),
    "reduced_fetal_movement": ("pet mein bachche ki kam halchal", "पेट में बच्चे की कम हलचल"),
    "high_bp": ("BP zyada", "बीपी ज़्यादा"),
    "fever": ("bukhar", "बुखार"),
    "not_feeding": ("doodh nahi pee raha", "दूध नहीं पी रहा"),
    "fast_breathing": ("tez saans", "तेज़ साँस"),
    "cold_body": ("thanda badan", "ठंडा बदन"),
    "jaundice": ("peelapan", "पीलापन"),
    "lethargy": ("susti", "सुस्ती"),
    "umbilical_infection": ("naabhi mein sankraman", "नाभि में संक्रमण"),
    "excess_pads": ("5 se zyada pad", "पाँच से ज़्यादा पैड"),
    "foul_discharge": ("badboodar srav", "बदबूदार स्राव"),
    "maternal_fever": ("maa ko bukhar", "माँ को बुखार"),
    "low_feeding": ("7 se kam baar doodh", "सात से कम बार दूध"),
    "low_urine": ("6 se kam baar peshab", "छह से कम बार पेशाब"),
    "very_low_weight": ("wajan 1.8 kilo se kam", "वज़न एक पॉइंट आठ किलो से कम"),
    "chest_indrawing": ("pasli chalna", "पसली चलना"),
}
_SERVICE_LABELS = {
    "ifa_tablets": ("iron ki goli di", "आयरन की गोली दी"),
    "tt_injection": ("TT ka tika lagaya", "टीटी का टीका लगाया"),
    "bp_check": ("BP check kiya", "बीपी जाँचा"),
    "weight_check": ("vajan liya", "वज़न लिया"),
    "vaccine_given": ("tika lagaya", "टीका लगाया"),
    "fp_counselling": ("parivar niyojan samjhaya", "परिवार नियोजन समझाया"),
    "fp_service_done": ("parivar niyojan ki seva ho gayi", "परिवार नियोजन की सेवा हो गई"),
    "referral_slip": ("referral ki parchi di", "रेफ़रल की पर्ची दी"),
}
_VISIT_LABELS = {
    "ANC": ("pregnancy ki jaanch", "गर्भावस्था की जाँच"),
    "HBNC": ("navjaat ki ghar par jaanch", "नवजात की घर पर जाँच"),
    "IMMUNISATION": ("tika lagane ki visit", "टीकाकरण की मुलाकात"),
    "FP_REFERRAL": ("parivar niyojan ki visit", "परिवार नियोजन की मुलाकात"),
    "OTHER": ("aam mulaqat", "सामान्य मुलाकात"),
}
_QUESTIONS = {
    "beneficiary": ("Kiske ghar se aa rahi hain?", "किसके घर से आ रही हैं?"),
    "visit_type": ("Kaunsi visit thi? Jaanch, teeka ya kuch aur?", "कौन सी मुलाकात थी? जाँच, टीका या कुछ और?"),
    "pregnancy_month": ("Kaunsa mahina chal raha hai?", "कौन सा महीना चल रहा है?"),
    "child_age_days": ("Bachcha kitne din ka hai?", "बच्चा कितने दिन का है?"),
}


def _pair(text: str, speech: str) -> dict:
    return {"text": text, "speech": speech}


def child_age(days: int) -> tuple[str, str]:
    """Age for "... ka bachcha": newborns (< 60 days) in days, older children in months/years."""
    if days < 60:
        return f"{number_words_roman(days)} ({days}) din", f"{number_words_hi(days)} दिन"
    years, months = divmod(round(days * 12 / 365), 12)
    if not years:
        return f"{number_words_roman(months)} ({months}) mahine", f"{number_words_hi(months)} महीने"
    text = [f"{number_words_roman(years)} saal"] + ([f"{number_words_roman(months)} mahine"] if months else [])
    speech = [f"{number_words_hi(years)} साल"] + ([f"{number_words_hi(months)} महीने"] if months else [])
    return " ".join(text), " ".join(speech)


def _join(items: list[str], conjunction: str) -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {conjunction} {items[-1]}"


# Lead with what Didi heard, end by asking the ASHA, so it never sounds like Didi vouching for the report.
READBACK_LEAD = ("Maine likha:", "मैंने लिखा:")
READBACK_ASK = ("Theek hai, likh doon?", "ठीक है, लिख दूँ?")


def readback(fields: dict, household: dict | None) -> dict:
    parts = []
    name = fields.get("beneficiary_name") or (household or {}).get("name")
    if name:
        parts.append((name, (household or {}).get("name_hi") or name))
    visit_type = fields.get("visit_type")
    month, days = fields.get("pregnancy_month"), fields.get("child_age_days")
    readings = fields.get("readings") or {}
    if visit_type == "ANC" and month is not None:
        parts.append((f"{number_words_roman(month)} ({month}) mahine pregnant",
                      f"{number_words_hi(month)} महीने की गर्भवती"))
    elif visit_type in {"HBNC", "IMMUNISATION"} and days is not None:
        age, age_hi = child_age(days)
        parts.append((f"{age} ka bachcha", f"{age_hi} का बच्चा"))
        if visit_type == "IMMUNISATION" and "vaccine_given" not in fields.get("services_given", ()):
            parts.append(_VISIT_LABELS[visit_type])
    elif visit_type in _VISIT_LABELS:
        parts.append(_VISIT_LABELS[visit_type])

    for labels in (
        # A measured value already says "bukhar"/"BP"; don't repeat the symptom it implies.
        [_SYMPTOM_LABELS[code] for code in fields.get("symptoms", ())
         if code in _SYMPTOM_LABELS and code not in reading_symptoms(readings, visit_type)],
        reading_labels(readings),
        other_labels(fields.get("other") or []),
        [_SERVICE_LABELS[code] for code in fields.get("services_given", ()) if code in _SERVICE_LABELS],
    ):
        if labels:
            parts.append((_join([label[0] for label in labels], "aur"),
                          _join([label[1] for label in labels], "और")))
    if fields.get("referral_made") and "referral_slip" not in fields.get("services_given", ()):
        parts.append(("refer kiya", "रेफ़र किया"))
    if not parts:
        return _pair("Wahan kya hua?", "वहाँ क्या हुआ?")
    text, speech = (", ".join(part[i] for part in parts) for i in (0, 1))
    return _pair(f"{READBACK_LEAD[0]} {text}. {READBACK_ASK[0]}", f"{READBACK_LEAD[1]} {speech}। {READBACK_ASK[1]}")


def question_for(missing: list[str], candidates: list[dict]) -> dict | None:
    if not missing:
        return None
    if missing[0] == "beneficiary" and len(candidates) > 1:
        text = _join([candidate["name"] for candidate in candidates], "ya")
        speech = _join([candidate.get("name_hi") or candidate["name"] for candidate in candidates], "या")
        return _pair(f"{text}?", f"{speech}?")
    return _pair(*_QUESTIONS[missing[0]]) if missing[0] in _QUESTIONS else None
