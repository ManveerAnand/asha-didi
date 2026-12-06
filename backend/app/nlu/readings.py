"""Measured values an ASHA says aloud: temperature, BP, weight and Hb."""
import re

_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUM = r"(\d{1,3}(?:\s*(?:\.|point|पॉइंट|दशमलव)\s*\d)?)"
_TEMP_WORDS = r"bukhar|bukhaar|fever|temperature|temp|taapmaan|tapman|taap|degree|digri|बुखार|तापमान|ताप|डिग्री|टेम्परेचर"
_BP_WORDS = r"bp|b\.p\.?|bee pee|blood pressure|बीपी|बी\.पी\.?|बी पी|ब्लड प्रेशर"
_WEIGHT_UNITS = r"kg|kilo|kilogram|किलो|केजी|किलोग्राम"
_HB_WORDS = r"hb|hemoglobin|haemoglobin|himoglobin|एचबी|हीमोग्लोबिन|हिमोग्लोबिन"
_SEP = r"[^\d]{0,24}?"

TEMPERATURE = re.compile(rf"(?:(?:{_TEMP_WORDS}){_SEP}{_NUM}|{_NUM}\s*(?:(?:ka|ki|ke|का|की|के)\s+)?(?:{_TEMP_WORDS}))", re.I)
BP = re.compile(rf"(?:{_BP_WORDS}){_SEP}(\d{{2,3}})(?:\s*(?:/|by|bai|बाय|पर|over|से|-)\s*(\d{{2,3}}))?", re.I)
WEIGHT = re.compile(rf"{_NUM}\s*(?:{_WEIGHT_UNITS})(?![a-z])", re.I)
HB = re.compile(rf"(?:{_HB_WORDS}){_SEP}{_NUM}", re.I)


def _number(text: str) -> float:
    return float(re.sub(r"\s*(?:point|पॉइंट|दशमलव)\s*", ".", text.replace(" ", ""), flags=re.I))


def readings_in(transcript: str) -> dict:
    # shortcut: digits only ("103"), not spoken number words ("ek sau teen"); Saaras returns digits for readings.
    text = transcript.translate(_DIGITS)
    found = {}
    for match in TEMPERATURE.finditer(text):
        value = _number(match.group(1) or match.group(2))
        if 34 <= value <= 43:
            value = round(value * 9 / 5 + 32, 1)
        if 93 <= value <= 108:
            found["temp_f"] = value
    for match in BP.finditer(text):
        high = int(match.group(1))
        low = int(match.group(2)) if match.group(2) else None
        if 70 <= high <= 250 and (low is None or 40 <= low < high):
            found["bp_sys"] = high
            if low is not None:
                found["bp_dia"] = low
            else:
                found.pop("bp_dia", None)
    for match in WEIGHT.finditer(text):
        value = _number(match.group(1))
        if 0.5 <= value <= 150:
            found["weight_kg"] = value
    for match in HB.finditer(text):
        value = _number(match.group(1))
        if 3 <= value <= 20:
            found["hb"] = value
    return found


def reading_symptoms(readings: dict, visit_type: str | None) -> list[str]:
    """Danger codes implied by a measured value, so a spoken number triggers the same rules as the word."""
    temp, sys, dia = readings.get("temp_f"), readings.get("bp_sys"), readings.get("bp_dia")
    codes = []
    if visit_type in {"HBNC", "IMMUNISATION"} and temp is not None:
        if temp >= 99.5:
            codes.append("fever")
        elif temp < 95.9:
            codes.append("cold_body")
    elif temp is not None and temp >= 102:
        codes.append("high_fever")
    if visit_type == "ANC" and ((sys or 0) >= 140 or (dia or 0) >= 90):
        codes.append("high_bp")
    return codes


def reading_labels(readings: dict) -> list[tuple[str, str]]:
    def num(value):
        return f"{value:g}"

    labels = []
    if "temp_f" in readings:
        temp = num(readings["temp_f"])
        labels.append((f"{temp} degree bukhar", f"{temp} डिग्री बुखार") if readings["temp_f"] >= 99.5
                      else (f"taapmaan {temp} degree", f"तापमान {temp} डिग्री"))
    if "bp_sys" in readings:
        bp = f"{readings['bp_sys']}/{readings['bp_dia']}" if "bp_dia" in readings else str(readings["bp_sys"])
        labels.append((f"BP {bp}", f"बीपी {bp.replace('/', ' बाय ')}"))
    if "weight_kg" in readings:
        labels.append((f"wajan {num(readings['weight_kg'])} kilo", f"वज़न {num(readings['weight_kg'])} किलो"))
    if "hb" in readings:
        labels.append((f"Hb {num(readings['hb'])}", f"एचबी {num(readings['hb'])}"))
    return labels


def merge_readings(fields: dict, transcript: str, *, keep_symptoms: bool = False) -> dict:
    """Fields with readings and other observations from `transcript` merged in.

    Danger codes implied only by a replaced reading are dropped unless the speaker named symptoms this turn.
    """
    fields = dict(fields)
    found, denied = other_in(transcript)
    if found or denied:
        fields["other"] = [code for code in dict.fromkeys([*(fields.get("other") or []), *found]) if code not in denied]
    new = readings_in(transcript)
    if new:
        old = fields.get("readings") or {}
        stale = set() if keep_symptoms else set(reading_symptoms(old, fields.get("visit_type")))
        fields["readings"] = {**old, **new}
        fields["symptoms"] = [code for code in fields.get("symptoms", []) if code not in stale]
    return fields


# Things an ASHA reports that no danger rule covers. Recorded and read back so nothing said is lost.
OTHER = {
    "dizziness": ("chakkar", "चक्कर", r"chakkar|chakar|चक्कर"),
    "vomiting": ("ulti", "उल्टी", r"ulti|ultee|ultiyan|vomit\w*|उल्टी|उल्टियां|उल्टियाँ"),
    "diarrhoea": ("dast", "दस्त", r"dast|loose motion\w*|diarrh?o?ea|दस्त"),
    "cough": ("khansi", "खाँसी", r"khansi|khaansi|khasi|cough|खांसी|खाँसी"),
    "cold": ("sardi-zukaam", "सर्दी-ज़ुकाम", r"zukaam|jukam|jukaam|sardi|ज़ुकाम|जुकाम|सर्दी"),
    "weakness": ("kamzori", "कमज़ोरी", r"kamzori|kamjori|weakness|कमज़ोरी|कमजोरी"),
    "anaemia": ("khoon ki kami", "खून की कमी", r"khoon ki kami|khun ki kami|anaemia|anemia|खून की कमी"),
    "rash": ("daane", "दाने", r"daane|dane|rash|दाने"),
    "ors_given": ("ORS diya", "ओआरएस दिया", r"ors|ओआरएस"),
    "zinc_given": ("zinc di", "ज़िंक दी", r"zinc|जिंक|ज़िंक"),
    "delivered": ("delivery ho gayi", "डिलीवरी हो गई",
                  r"delivery ho gayi|delivery hui|delivery ho gai|prasav ho gaya|bachcha hua|bachchi hui|"
                  r"डिलीवरी हो गई|डिलीवरी हुई|प्रसव हो गया|बच्चा हुआ|बच्ची हुई"),
    # Delivery type sets the HBNC schedule: home adds day 1, C-section starts at day 7.
    "home_delivery": ("ghar par delivery", "घर पर डिलीवरी",
                      r"(?:ghar|ghare|gher) (?:par|pe|mein|me|main) (?:delivery|prasav|janm)|home delivery|"
                      r"घर (?:पर|पे|में|मे) (?:डिलीवरी|प्रसव|जन्म)|घरे (?:डिलीवरी|प्रसव)"),
    "csection": ("operation se delivery", "ऑपरेशन से डिलीवरी",
                 r"operation se|operation (?:hua|hui|bhail)|c[ -]?section|cesarean|caesarean|sizerian|"
                 r"ऑपरेशन से|ऑपरेशन (?:हुआ|हुई|भइल)|सिजेरियन|सीजेरियन"),
}
_NOT = r"(?:\s+(?:nahi|nahin|nhi|na|no|नहीं|नही|ना)\b|\s+(?:\S+\s+){0,2}(?:nahi|nahin|नहीं)\s+(?:hai|hain|है|हैं|tha|थी|था|ho|हो|aa|आ|aaya|आया|di|दी|diya|दिया)\b)"
_OTHER_RE = {code: re.compile(rf"(?<![\w\u0900-\u097f])(?:{pattern})(?![\w\u0900-\u097f])({_NOT})?", re.I)
             for code, (_, _, pattern) in OTHER.items()}


def other_in(transcript: str) -> tuple[list[str], list[str]]:
    """(affirmed, denied) codes for observations outside the danger rules."""
    found, denied = [], []
    for code, pattern in _OTHER_RE.items():
        for match in pattern.finditer(transcript):
            (denied if match.group(1) else found).append(code)
    return list(dict.fromkeys(found)), [code for code in dict.fromkeys(denied) if code not in found]


def other_labels(codes: list[str]) -> list[tuple[str, str]]:
    return [OTHER[code][:2] for code in codes if code in OTHER]
