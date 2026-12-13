"""Measured values an ASHA says aloud: temperature, BP, weight, Hb, and HBNC counts (pads, feeds, urine, breaths)."""
import re

from .lexicon import normalize_token
from .numbers import DAY_UNITS, MONTH_UNITS, parse_number

_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUM = r"(\d{1,3}(?:\s*(?:\.|point|पॉइंट|दशमलव)\s*\d)?)"
_TEMP_WORDS = r"bukhar|bukhaar|fever|temperature|temp|taapmaan|tapman|taap|degree|digri|बुखार|तापमान|ताप|डिग्री|टेम्परेचर"
_BP_WORDS = r"bp|b\.p\.?|bee pee|blood pressure|बीपी|बी\.पी\.?|बी पी|ब्लड प्रेशर"
_WEIGHT_UNITS = r"kg|kilo|kilogram|किलो|केजी|किलोग्राम"
_HB_WORDS = r"hb|hemoglobin|haemoglobin|himoglobin|एचबी|हीमोग्लोबिन|हिमोग्लोबिन"
_SEP = r"[^\d]{0,24}?"

TEMPERATURE = re.compile(rf"(?:(?:{_TEMP_WORDS}){_SEP}{_NUM}|{_NUM}\s*(?:(?:ka|ki|ke|का|की|के)\s+)?(?:{_TEMP_WORDS}))", re.I)
BP = re.compile(
    rf"(?:{_BP_WORDS}){_SEP}(\d{{1,3}})(?:\.(?P<point>\d{{1,2}})(?!\d)|\.?\s*(?:(?P<by>/|by|bai|bata|batta|bate|बाय|बटा|बटे|over)"
    rf"|(?P<conj>पर|से|aur|और|-))\s*(?P<low>\d{{1,3}}))?", re.I,
)
# "diastole 90" or "neeche wala 90" names the one slot it fills; a BP cue before it must not take it for the systolic.
_DIA_WORDS = r"diastol\w*|diastolic|dia|lower|neeche\s+wala|neeche\s+wali|niche\s+wala|डायस्टोल\w*|डायस्टोलिक|लोअर|नीचे\s+वाला|नीचे\s+वाली|निचला"
_SYS_WORDS = r"systol\w*|systolic|sys|upper|upar\s+wala|upar\s+wali|सिस्टोल\w*|सिस्टोलिक|अपर|ऊपर\s+वाला|ऊपर\s+वाली|ऊपरी"
BP_SLOTS = {
    key: re.compile(rf"(?<![\wऀ-ॿ])(?:{words})(?![a-zऀ-ॿ]){_SEP}(\d{{2,3}})", re.I)
    for key, words in (("bp_dia", _DIA_WORDS), ("bp_sys", _SYS_WORDS))
}
BARE_BP = re.compile(r"(?<!\d)(\d{2,3})\s*(?:/|by|bai|bata|batta|bate|बाय|बटा|बटे|पर|over|से|-)\s*(\d{2,3})(?!\d)", re.I)
WEIGHT = re.compile(rf"{_NUM}\s*(?:{_WEIGHT_UNITS})(?![a-z])", re.I)
# Whole word only: "HBNC visit, 4 baar doodh" is not Hb 4.
HB = re.compile(rf"(?<![\wऀ-ॿ])(?:{_HB_WORDS})(?![a-zऀ-ॿ]){_SEP}{_NUM}", re.I)

# HBNC home-visit form counts (asha-research.md 3.1-3.2). A count is digits or one number word ("chaar").
_COUNT = r"(\d{1,3}|[^\s\d,.।?!]+)"
_TIMES = r"(?:baar|bar|times|dafa|daffa|ber|बार|दफा|दफ़ा|बेर|बेरी)"
_FEED_WORDS = r"(?:doodh|dudh|feed\w*|stanpan|breastfeed\w*|दूध|दुध|स्तनपान)"
_URINE_WORDS = r"(?:peshab|pesab|pishab|peshaab|susu|sussu|urine|पेशाब|पेसाब|सुसु|सू सू|मूत)"
_PAD_WORDS = r"(?:pads?|kapd[ae]|kapr[ae]|पैड|कपड़ा|कपड़े|कपडा|कपडे)"
_BREATH_WORDS = r"(?:saans|sans|saas|saanse|breath\w*|rr|respiratory rate|साँस|सांस|सास|श्वास)"
_GAP = r"\s+(?:\S+\s+){0,3}?"
COUNTS = {
    "feeds_per_day": re.compile(rf"(?:{_COUNT}\s*{_TIMES}\s+(?:\S+\s+)?{_FEED_WORDS}|{_FEED_WORDS}{_GAP}{_COUNT}\s*{_TIMES})", re.I),
    "urine_per_day": re.compile(rf"(?:{_COUNT}\s*{_TIMES}\s+(?:\S+\s+)?{_URINE_WORDS}|{_URINE_WORDS}{_GAP}{_COUNT}\s*{_TIMES})", re.I),
    "pads_per_day": re.compile(rf"(?:{_COUNT}\s*{_PAD_WORDS}(?![a-z])|{_PAD_WORDS}{_GAP}{_COUNT}(?!\s*(?:din|दिन|ghant|घंट)))", re.I),
    "rr": re.compile(rf"{_BREATH_WORDS}{_GAP}{_COUNT}", re.I),
}
COUNT_RANGES = {"feeds_per_day": (0, 30), "urine_per_day": (0, 30), "pads_per_day": (0, 30), "rr": (20, 120)}
# The mother's temperature at an HBNC visit: said with "maa ko" in the same clause.
MOTHER = re.compile(r"(?<![\w\u0900-\u097f])(?:maa|mummy|mataji|mahtari|prasuta|prasoota|mother|माँ|मां|माई|मम्मी|महतारी|प्रसूता)(?![\w\u0900-\u097f])", re.I)

_HUNDRED = {"sau", "सौ"}
_HALF_PREFIX = {"saade", "sadhe", "saadhe", "साढ़े", "साढे"}
_POINT_WORDS = {"point", "पॉइंट", "दशमलव"}
_READING_CUES = frozenset(
    "bp by bai over bukhar bukhaar fever temperature temp taapmaan tapman taap degree digri "
    "kg kilo kilogram wajan vajan wazan vazan weight hb hemoglobin haemoglobin himoglobin "
    "saans sans saas breath rr pad pads baar bar bata batta bate diastole diastolic systole systolic lower upper "
    "बीपी बाय बटा बटे पर से बुखार तापमान ताप डिग्री किलो केजी किलोग्राम वजन वज़न एचबी हीमोग्लोबिन हिमोग्लोबिन "
    "साँस सांस सास पैड बार".split()
)
_SPLIT_TOKENS = re.compile(r"[^\s,;.!?।॥/:-]+|[\s,;.!?।॥/:-]+")


def _is_word(tok: str) -> bool:
    return bool(tok) and not re.fullmatch(r"[\s,;.!?।॥/:-]+", tok)


def spoken_to_digits(text: str) -> str:
    """Convert spoken Hindi/Roman reading numbers ('ek sau teen', 'dhai', 'saade nau', 'nabbe') to ASCII digits."""
    tokens = _SPLIT_TOKENS.findall(text)
    word_idx = [i for i, tok in enumerate(tokens) if _is_word(tok)]
    if not word_idx:
        return text

    def norm(pos: int) -> str:
        return normalize_token(tokens[word_idx[pos]]) if 0 <= pos < len(word_idx) else ""

    def raw_low(pos: int) -> str:
        return tokens[word_idx[pos]].casefold() if 0 <= pos < len(word_idx) else ""

    def near_cue(pos: int) -> bool:
        for delta in (-2, -1, 1, 2):
            j = pos + delta
            if 0 <= j < len(word_idx):
                w = raw_low(j)
                if w in _READING_CUES or norm(j) in _READING_CUES:
                    return True
                # Check if an adjacent separator contains "/"
            if delta in (-1, 1) and 0 <= pos + delta < len(word_idx):
                lo, hi = sorted((word_idx[pos], word_idx[pos + delta]))
                if "/" in "".join(tokens[lo + 1:hi]):
                    return True
        return False

    # Pass 1: compound hundreds ("ek sau teen" -> "103"), fractions ("dhai" -> "2.5", "saade nau" -> "9.5"),
    # and decimals ("do point chaar" -> "2.4").
    pos = 0
    while pos < len(word_idx):
        w_raw = raw_low(pos)
        w_norm = norm(pos)
        # "dhai" / "dedh"
        if w_raw in {"dhai", "dhaai", "ढाई"}:
            tokens[word_idx[pos]] = "2.5"
            pos += 1
            continue
        if w_raw in {"dedh", "डेढ़"}:
            tokens[word_idx[pos]] = "1.5"
            pos += 1
            continue
        # "saade <N>" -> "<N>.5"
        if w_raw in _HALF_PREFIX or w_norm in _HALF_PREFIX:
            nxt = parse_number(tokens[word_idx[pos + 1]]) if pos + 1 < len(word_idx) else None
            if nxt is not None and 1 <= nxt <= 99:
                tokens[word_idx[pos]] = f"{nxt}.5"
                for k in range(word_idx[pos] + 1, word_idx[pos + 1] + 1):
                    tokens[k] = ""
                pos += 2
                continue
        # "<H> sau [R]" -> H*100 + R
        if pos + 1 < len(word_idx) and raw_low(pos + 1) in _HUNDRED:
            hundreds = parse_number(tokens[word_idx[pos]])
            if hundreds is not None and 1 <= hundreds <= 9:
                rem = parse_number(tokens[word_idx[pos + 2]]) if pos + 2 < len(word_idx) else None
                if rem is not None and 1 <= rem <= 99:
                    tokens[word_idx[pos]] = str(hundreds * 100 + rem)
                    for k in range(word_idx[pos] + 1, word_idx[pos + 2] + 1):
                        tokens[k] = ""
                    pos += 3
                    continue
                tokens[word_idx[pos]] = str(hundreds * 100)
                for k in range(word_idx[pos] + 1, word_idx[pos + 1] + 1):
                    tokens[k] = ""
                pos += 2
                continue
        # Lone "sau" near a reading cue -> "100"
        if w_raw in _HUNDRED and near_cue(pos):
            tokens[word_idx[pos]] = "100"
            pos += 1
            continue
        pos += 1

    # Re-index words after Pass 1 replacements, then Pass 2: decimal phrases & contextual single number words.
    tokens = _SPLIT_TOKENS.findall("".join(tokens))
    word_idx = [i for i, tok in enumerate(tokens) if _is_word(tok)]
    pos = 0
    while pos < len(word_idx):
        tok = tokens[word_idx[pos]]
        if pos + 2 < len(word_idx) and raw_low(pos + 1) in _POINT_WORDS:
            left = parse_number(tok)
            right = parse_number(tokens[word_idx[pos + 2]])
            if left is not None and right is not None and 0 <= right <= 9:
                tokens[word_idx[pos]] = f"{left}.{right}"
                for k in range(word_idx[pos] + 1, word_idx[pos + 2] + 1):
                    tokens[k] = ""
                pos += 3
                continue
        if not tok.isdecimal():
            val = parse_number(tok)
            if val is not None and near_cue(pos):
                # Do not convert month/day quantities like "saat mahine" or "do din".
                nxt_norm = norm(pos + 1)
                if nxt_norm not in MONTH_UNITS and nxt_norm not in DAY_UNITS:
                    tokens[word_idx[pos]] = str(val)
        pos += 1
    return "".join(tokens)


def _number(text: str) -> float:
    return float(re.sub(r"\s*(?:point|पॉइंट|दशमलव)\s*", ".", text.replace(" ", ""), flags=re.I))


def readings_in(transcript: str) -> dict:
    text = spoken_to_digits(transcript.translate(_DIGITS))
    found = {}
    for match in TEMPERATURE.finditer(text):
        value = _number(match.group(1) or match.group(2))
        if 34 <= value <= 43:
            value = round(value * 9 / 5 + 32, 1)
        if 93 <= value <= 108:
            found["temp_f"] = value
    slots = {}
    for key, pattern in BP_SLOTS.items():
        for match in pattern.finditer(text):
            slots[key] = int(match.group(1))
        text = pattern.sub(" ", text)
    for match in BP.finditer(text):
        high = int(match.group(1))
        low = int(match.group("point") or match.group("low") or 0) or None
        if match.group("point") or match.group("by"):
            # An explicit pair ("130 by 4", "1. by 90", STT's "130.4") is kept as heard: app/bounds.py asks again.
            found["bp_sys"] = high
            if low is not None:
                found["bp_dia"] = low
            continue
        if low is not None and not 40 <= low < high:
            low = None  # "BP 130 aur 28 hafte": keep the top number, drop the stray one
        if 70 <= high <= 400:  # above 260 is caught by app/bounds.py and asked again
            found["bp_sys"] = high
            if low is not None:
                found["bp_dia"] = low
            else:
                found.pop("bp_dia", None)
    found.update(slots)
    for match in WEIGHT.finditer(text):
        value = _number(match.group(1))
        if value > 0:  # an explicit "N kilo": out-of-range values are caught by app/bounds.py and asked again
            found["weight_kg"] = value
    for match in HB.finditer(text):
        value = _number(match.group(1))
        if value > 0:
            found["hb"] = value
    for key, pattern in COUNTS.items():
        low, high = COUNT_RANGES[key]
        for match in pattern.finditer(text):
            value = parse_number(next(group for group in match.groups() if group))
            if value is not None and low <= value <= high:
                found[key] = value
    if "temp_f" in found and any(MOTHER.search(clause) and TEMPERATURE.search(clause)
                                 for clause in re.split(r"[,.।?!|]| aur | और | lekin | लेकिन ", text)):
        found["mother_temp_f"] = found.pop("temp_f")
    return found


def _bare_reading_correction(transcript: str, old: dict) -> dict:
    """When a draft already has a reading, allow bare numeric corrections like 'nahi, 102 tha' or 'nahi 140/90 tha'."""
    if not old:
        return {}
    text = spoken_to_digits(transcript.translate(_DIGITS))
    # Ignore utterances that are correcting pregnancy month or child age in days.
    words_norm = {normalize_token(tok) for tok in _SPLIT_TOKENS.findall(text) if _is_word(tok)}
    if words_norm & (MONTH_UNITS | DAY_UNITS):
        return {}
    bp_match = BARE_BP.search(text)
    if bp_match and "bp_sys" in old:
        high, low = int(bp_match.group(1)), int(bp_match.group(2))
        if 70 <= high <= 250 and 40 <= low < high:
            return {"bp_sys": high, "bp_dia": low}
    nums = list(re.finditer(_NUM, text, re.I))
    if len(nums) != 1:
        return {}
    val = _number(nums[0].group(1))
    if "temp_f" in old:
        cand = round(val * 9 / 5 + 32, 1) if 34 <= val <= 43 else val
        if 93 <= cand <= 108:
            return {"temp_f": cand}
    if "mother_temp_f" in old:
        cand = round(val * 9 / 5 + 32, 1) if 34 <= val <= 43 else val
        if 93 <= cand <= 108:
            return {"mother_temp_f": cand}
    if "bp_sys" in old and 40 <= val <= 250 and val == int(val):
        return {"bp_sys": int(val)}  # merge_readings places it in the systolic or the diastolic slot
    if "weight_kg" in old and 0.5 <= val <= 150:
        return {"weight_kg": val}
    if "hb" in old and 3 <= val <= 20:
        return {"hb": val}
    return {}


def _place_lone_bp(new: dict, old: dict) -> dict:
    """A lone BP number updates the one slot it fits (the diastolic if it sits below the systolic), never both."""
    sys, old_sys, old_dia = new.get("bp_sys"), old.get("bp_sys"), old.get("bp_dia")
    if sys is None or "bp_dia" in new or old_sys is None:
        return new
    if 40 <= sys < old_sys and (old_dia is None or abs(sys - old_dia) < abs(sys - old_sys)):
        return {**{key: value for key, value in new.items() if key != "bp_sys"}, "bp_dia": sys}
    return new


def reading_symptoms(readings: dict, visit_type: str | None) -> list[str]:
    """Danger codes implied by a measured value, so a spoken number triggers the same rules as the word."""
    temp, sys, dia = readings.get("temp_f"), readings.get("bp_sys"), readings.get("bp_dia")
    newborn = visit_type in {"HBNC", "IMMUNISATION"}
    codes = []
    # HBNC form: newborn above 99 F or below 95.9 F is a sepsis/hypothermia sign; mother above 102 F is referred.
    if newborn and temp is not None:
        if temp > 99:
            codes.append("fever")
        elif temp < 95.9:
            codes.append("cold_body")
    elif temp is not None and temp > 102:
        codes.append("high_fever")
    mother_temp = readings.get("mother_temp_f")
    if mother_temp is not None and mother_temp > 102:
        codes.append("high_fever")
    elif mother_temp is not None and mother_temp > 100:
        codes.append("maternal_fever")
    # BP and Hb are the mother's: pregnant (ANC) or after delivery (HBNC visit). A newborn has neither reading.
    mother = visit_type in {"ANC", "HBNC"}
    if mother and ((sys or 0) >= 140 or (dia or 0) >= 90):  # CHO manual p.20: 140 and/or 90 mmHg
        codes.append("high_bp")
    if mother and sys is not None and sys < 90:  # shock: systolic below 90 mmHg (SBA guidelines p.73)
        codes.append("low_bp")
    if mother and readings.get("hb") is not None and readings["hb"] < 7:  # severe anaemia: Hb below 7 g/dl
        codes.append("severe_anaemia")
    if visit_type == "HBNC" and readings.get("pads_per_day", 0) > 5:
        codes.append("excess_pads")
    if newborn:
        if readings.get("feeds_per_day", 99) < 7:
            codes.append("low_feeding")
        if readings.get("urine_per_day", 99) < 6:
            codes.append("low_urine")
        if readings.get("weight_kg", 99) < 1.8:
            codes.append("very_low_weight")
        if readings.get("rr", 0) >= 60:  # the form says "more than 60"; training says 60 or more, the safer cut
            codes.append("fast_breathing")
    return codes


def reading_labels(readings: dict) -> list[tuple[str, str]]:
    def num(value):
        return f"{value:g}"

    labels = []
    if "temp_f" in readings:
        temp = num(readings["temp_f"])
        labels.append((f"{temp} degree bukhar", f"{temp} डिग्री बुखार") if readings["temp_f"] > 99
                      else (f"taapmaan {temp} degree", f"तापमान {temp} डिग्री"))
    if "mother_temp_f" in readings:
        temp = num(readings["mother_temp_f"])
        labels.append((f"maa ka taapmaan {temp} degree", f"माँ का तापमान {temp} डिग्री"))
    if "bp_sys" in readings:
        bp = f"{readings['bp_sys']}/{readings['bp_dia']}" if "bp_dia" in readings else str(readings["bp_sys"])
        labels.append((f"BP {bp}", f"बीपी {bp.replace('/', ' बाय ')}"))
    if "weight_kg" in readings:
        labels.append((f"wajan {num(readings['weight_kg'])} kilo", f"वज़न {num(readings['weight_kg'])} किलो"))
    if "hb" in readings:
        labels.append((f"Hb {num(readings['hb'])}", f"एचबी {num(readings['hb'])}"))
    for key, text, speech in (
        ("pads_per_day", "din mein {} pad", "दिन में {} पैड"),
        ("feeds_per_day", "{} baar doodh piya", "{} बार दूध पिया"),
        ("urine_per_day", "{} baar peshab", "{} बार पेशाब"),
        ("rr", "saans {} prati minute", "साँस {} प्रति मिनट"),
    ):
        if key in readings:
            labels.append((text.format(readings[key]), speech.format(readings[key])))
    return labels


def merge_readings(fields: dict, transcript: str, *, keep_symptoms: bool = False) -> dict:
    """Fields with readings and other observations from `transcript` merged in.

    Danger codes implied only by a replaced reading are dropped unless the speaker named symptoms this turn.
    """
    fields = dict(fields)
    found, denied = other_in(transcript)
    if found or denied:
        fields["other"] = [code for code in dict.fromkeys([*(fields.get("other") or []), *found]) if code not in denied]
    old = fields.get("readings") or {}
    new = _place_lone_bp(readings_in(transcript) or _bare_reading_correction(transcript, old), old)
    if new:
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
