import os
from datetime import date
from difflib import SequenceMatcher

from app.age_estimate import register_month

from . import lexicon as lex
from .numbers import DAY_UNITS, MONTH_UNITS, parse_number
from .readings import MOTHER, merge_readings, other_in, readings_in
from .symptoms import symptoms_in


VISIT_TYPES = ("ANC", "HBNC", "IMMUNISATION", "FP_REFERRAL", "OTHER")
_CATEGORY_VISIT = {"pregnant": "ANC", "newborn": "HBNC", "child": "OTHER", "eligible_couple": "FP_REFERRAL"}
_VISIT_CATEGORY = {"ANC": {"pregnant"}, "HBNC": {"newborn"}, "IMMUNISATION": {"child", "newborn"}, "FP_REFERRAL": {"eligible_couple"}}
_CONSONANTS = dict(zip(
    "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह",
    "k kh g gh ng ch chh j jh ny t th d dh n t th d dh n p ph b bh m y r l v sh sh s h".split(),
))
_VOWELS = dict(zip("अआइईउऊऋएऐओऔ", "a a i i u u ri e ai o au".split()))
_SIGNS = dict(zip("ािीुूृेैोौंँः", "a i i u u ri e ai o au n n h".split()))
_CALENDAR_MONTH = lex.normalized_set("is iss us har last next this every pichle agle mera uska इस उस हर पिछले अगले मेरा उसका")
_NUMBER_ALTERNATIVES = lex.normalized_set("ya or se to या से")
_AGE_ENDINGS = lex.normalized_set("ka ki ke old का की के")


def _name_token(word: str) -> str:
    fragments = []
    inherent = False
    for char in word:
        if char in _CONSONANTS:
            fragments.extend((_CONSONANTS[char], "a"))
            inherent = True
        elif char in _SIGNS or char == "्":
            if inherent:
                fragments.pop()
            fragments.append(_SIGNS.get(char, ""))
            inherent = False
        elif char != "़":
            fragments.append(_VOWELS.get(char, char))
            inherent = False
    if inherent:
        fragments.pop()
    return lex.normalize_token("".join(fragments))


# A first name followed by one of these, when the register has another surname, is someone else: "Kavita Sharma" is not Kavita Kumari.
# Devi and Kumari are left out on purpose: they are used for the same woman interchangeably.
_SURNAMES = frozenset(_name_token(word) for word in "sharma verma varma singh yadav gupta mishra pandey tiwari tripathi dubey shukla khatoon begum bano prasad paswan mahto manjhi kumar jha thakur sah sahu choudhary chaudhary rai sinha srivastava patel das mandal ansari khan".split())


def _beneficiary(words: tuple[str, ...], households: list[dict], visit_type: str | None) -> tuple[list[dict], bool]:
    roman = tuple(map(_name_token, words))
    ranked = []
    for household in households:
        score = (0, 0, 0.0)
        names = [household["name"], household.get("name_hi") or ""]
        full_names = [tuple(map(_name_token, lex.tokenize(name))) for name in names if name]
        variants = set(full_names)
        variants.update(name[:1] for name in full_names)
        variants.update(tuple(map(_name_token, lex.tokenize(alias))) for alias in household.get("aliases") or [])
        own = {token for name in full_names for token in name}

        def other_surname(end: int, width: int) -> bool:
            return width == 1 and end < len(roman) and roman[end] in _SURNAMES and roman[end] not in own

        exact = {
            (i, i + len(variant))
            for variant in variants if variant
            for i in range(len(roman) - len(variant) + 1)
            if roman[i:i + len(variant)] == variant
        }
        for i, end in exact:
            if any(left <= i and end <= right and (left, right) != (i, end) for left, right in exact):
                continue
            if lex.affirmed(words, (i, end), exact) and not other_surname(end, end - i):
                score = max(score, (end - i, 2, 1.0))
        for variant in variants:
            width = len(variant)
            if not width or width < score[0] or (width == score[0] and score[1] == 2):
                continue
            for i in range(len(roman) - width + 1):
                span = (i, i + width)
                if span in exact or not lex.affirmed(words, span, exact) or other_surname(i + width, width):
                    continue
                ratios = []
                for token, expected in zip(roman[i:i + width], variant):
                    if token == expected:
                        ratios.append(1.0)
                    elif min(len(token), len(expected)) >= 4 and token[0] == expected[0]:
                        ratios.append(SequenceMatcher(None, token, expected, autojunk=False).ratio())
                    else:
                        break
                if len(ratios) == width and min(ratios) >= 0.82:
                    score = max(score, (width, 1, sum(ratios) / width))
        if score[0]:
            ranked.append((score, household))
    if not ranked:
        return [], False
    best = max(score for score, _ in ranked)
    matches = [h for score, h in ranked if score[:2] == best[:2] and best[2] - score[2] < 0.05]
    by_category = [h for h in matches if h.get("category") in _VISIT_CATEGORY.get(visit_type, ())]
    return by_category or matches, best[1] == 1


def _quantity(
    words: tuple[str, ...], units: frozenset[str], minimum: int, maximum: int, *, correction: bool = False,
) -> tuple[int | None, bool]:
    values = set()
    mentioned = False
    unknown = False
    is_month = units == MONTH_UNITS
    for i, unit in enumerate(words):
        if lex.normalize_token(unit) not in units:
            continue
        if not is_month and words[i + 1:i + 2] in {("se",), ("से",), ("since",), ("tak",), ("तक",)}:
            continue
        previous = words[i - 1] if i else ""
        if is_month and (lex.normalize_token(previous) in _CALENDAR_MONTH or correction and previous in {"", "|"}):
            continue
        value = parse_number(previous, allow_ordinal=is_month)
        age_context = any(char.isdecimal() for char in previous) or (
            i + 1 < len(words) and lex.normalize_token(words[i + 1]) in _AGE_ENDINGS
        )
        if value is None and not is_month and not age_context:
            continue
        mentioned = True
        if not lex.affirmed(words, (max(0, i - 1), i + 1), set()):
            continue
        range_start = i - 2
        if range_start >= 0 and lex.normalize_token(words[range_start]) in _NUMBER_ALTERNATIVES:
            range_start -= 1
        is_range = range_start >= 0 and parse_number(words[range_start], allow_ordinal=is_month) is not None
        if value is None or not minimum <= value <= maximum or is_range:
            unknown = True
        else:
            values.add(value)
    return (next(iter(values)) if len(values) == 1 and not unknown else None), mentioned


def _visit_type(
    words: tuple[str, ...], month_mentioned: bool, days_mentioned: bool, symptoms: list[str],
) -> str | None:
    if lex.contains(words, lex.FP_CONTEXT):
        return "FP_REFERRAL"
    if lex.contains(words, lex.PREGNANCY + "|" + lex.SERVICES["tt_injection"]):
        return "ANC"
    newborn = lex.contains(words, lex.NEWBORN)
    if month_mentioned and not days_mentioned and (
        not newborn or "reduced_fetal_movement" in symptoms
    ):
        return "ANC"
    if lex.contains(words, lex.IMMUNISATION):
        return "IMMUNISATION"
    if days_mentioned or newborn:
        return "HBNC"
    if lex.contains(words, lex.OTHER):
        return "OTHER"
    if lex.PREGNANCY_DANGER_CUES.intersection(symptoms):
        return "ANC"
    return None


def _find_codes(words: tuple[str, ...], forms: dict[str, str]) -> tuple[list[str], list[str]]:
    spans = {code: lex.mentions(words, phrases) for code, phrases in forms.items()}
    all_spans = set().union(*spans.values())
    positive = {}
    for code, occurrences in spans.items():
        matches = [
            start for start, end in occurrences
            if not any(left <= start and end <= right and (left, right) != (start, end) for left, right in all_spans)
            and lex.affirmed(words, (start, end), all_spans)
        ]
        if matches:
            positive[code] = min(matches)
    return sorted(positive, key=positive.get), [code for code in spans if spans[code]]


def _symptoms_for_visit(codes: list[str], visit_type: str | None, mother: bool = False) -> list[str]:
    newborn_visit = visit_type in {"HBNC", "IMMUNISATION"}
    # At a newborn visit "tez bukhar" is the baby's unless the mother is named ("maa ko tez bukhar").
    if "high_fever" in codes and newborn_visit and not mother:
        codes = list(dict.fromkeys("fever" if code == "high_fever" else code for code in codes))
    visit_codes = []
    for code in codes:
        if code == "reduced_fetal_movement" and visit_type != "ANC":
            # A newborn that hardly moves is a lethargic newborn (IMNCI: less than normal movements).
            code = "lethargy" if newborn_visit else None
        elif code == "fast_breathing" and (visit_type == "ANC" or (visit_type == "HBNC" and mother)):
            code = "breathlessness"  # the mother's breathing, not the baby's
        elif code == "heavy_bleeding" and visit_type == "ANC":
            code = "bleeding"
        elif code == "persistent_vomiting" and newborn_visit and mother:
            code = None  # the mother's vomiting at a newborn visit has no rule; the baby's does
        if code:
            visit_codes.append(code)
    return list(dict.fromkeys(visit_codes))


def _clause_end(words: tuple[str, ...], start: int, limit: int, spans: set[tuple[int, int]]) -> int:
    end = min(start + limit, len(words))
    stop = next((i for i in range(start, end) if words[i] in lex.BOUNDARY), end)
    return min((left for left, _ in spans if start <= left < stop), default=stop)


def _services(words: tuple[str, ...], visit_type: str | None) -> tuple[list[str], list[str], bool | None]:
    codes, mentioned = _find_codes(words, lex.SERVICES)
    if "vaccine_given" in mentioned and (visit_type == "ANC" or "tt_injection" in mentioned):
        mentioned = list(dict.fromkeys("tt_injection" if code == "vaccine_given" else code for code in mentioned))
        codes = list(dict.fromkeys("tt_injection" if code == "vaccine_given" else code for code in codes))

    other_services = set().union(*(lex.mentions(words, forms) for forms in lex.SERVICES.values()))
    for code in ("vaccine_given", "tt_injection", "ifa_tablets", "bp_check", "weight_check", "fp_counselling", "referral_slip"):
        if code not in codes:
            continue
        forms = lex.SERVICES[code]
        if code == "tt_injection":
            forms += "|" + lex.SERVICES["vaccine_given"]
        spans = lex.mentions(words, forms)
        if spans and all(lex.contains(words[end:_clause_end(words, end, 5, other_services)], lex.PLANNED)
                         for _, end in spans):
            codes.remove(code)

    methods = lex.mentions(words, lex.FP_METHOD)
    completed = lex.mentions(words, lex.FP_DONE)
    completed = {(start, end) for start, end in completed
                 if not any(start == left and end < right for left, right in completed)}
    advised = lex.mentions(words, lex.COUNSELLED)
    fp_mentions = lex.mentions(words, lex.FP_CONTEXT)
    fp_fillers = lex.NEGATION_FILLERS | {
        "injection", "aaj", "kal", "already", "successfully", "operation", "hi", "ho", "इंजेक्शन", "आज", "कल",
        "ऑपरेशन", "ही", "पहले", "सफलतापूर्वक",
    }
    for start, end in fp_mentions:
        stop = _clause_end(words, end, 8, other_services | fp_mentions)
        if (start, end) in methods and any(end <= left < right <= stop for left, right in completed):
            mentioned.append("fp_service_done")
            if any(end <= left < right <= stop and lex.affirmed(words, (left, right), completed | advised)
                   and all(word in fp_fillers for word in words[end:left]) for left, right in completed):
                codes.append("fp_service_done")
        if any(end <= left < right <= stop for left, right in advised):
            mentioned.append("fp_counselling")
            if any(end <= left < right <= stop and lex.affirmed(words, (left, right), completed | advised)
                   for left, right in advised):
                codes.append("fp_counselling")
    referral = lex.mentions(words, lex.REFERRAL_DONE)
    if "referral_slip" in mentioned or referral:
        referred = "referral_slip" in codes or any(lex.affirmed(words, span, referral) for span in referral)
    else:
        referred = None
    return list(dict.fromkeys(codes)), list(dict.fromkeys(mentioned)), referred


def _household_age(household: dict) -> int | None:
    dob = household.get("child_dob")
    try:
        age = (date.today() - date.fromisoformat(str(dob))).days
    except ValueError:
        return None
    return age if age >= 0 else None


def _result(fields: dict, matches: list[dict], fuzzy: bool, source: str = "rules") -> dict:
    missing = []
    if fields["beneficiary_id"] is None:
        missing.append("beneficiary")
    if fields["visit_type"] is None:
        missing.append("visit_type")
    elif fields["visit_type"] == "ANC" and fields["pregnancy_month"] is None:
        missing.append("pregnancy_month")
    elif fields["visit_type"] == "HBNC" and fields["child_age_days"] is None:
        missing.append("child_age_days")
    return {
        "fields": fields,
        "candidates": [
            {key: h.get(key) for key in ("id", "name", "name_hi", "category")} for h in matches
        ] if len(matches) > 1 and fields["beneficiary_id"] is None else [],
        "missing": missing,
        "low_confidence": ["beneficiary_id"] if fuzzy else [],
        "source": source,
    }


def spoken_child_days(words: tuple[str, ...], days: int | None, days_mentioned: bool) -> int | None:
    """A child's age as spoken: "10 din ka" or "6 mahine ka" (months counted as 30 days)."""
    if days_mentioned:
        return days
    months, _ = _quantity(words, MONTH_UNITS, 1, 24)
    return months * 30 if months is not None else None


def extract(transcript: str, households: list[dict]) -> dict:
    words = lex.tokenize(transcript)
    month, month_mentioned = _quantity(words, MONTH_UNITS, 1, 9)
    days, days_mentioned = _quantity(words, DAY_UNITS, 0, 366)
    symptom_codes, _ = symptoms_in(words)
    visit_type = _visit_type(words, month_mentioned, days_mentioned, symptom_codes)
    matches, fuzzy = _beneficiary(words, households, visit_type)
    household = matches[0] if len(matches) == 1 else None
    source = "rules"
    if household and visit_type is None:
        visit_type = _CATEGORY_VISIT.get(household.get("category"))
    if (household and household.get("category") == "pregnant" and visit_type == "IMMUNISATION"
            and not days_mentioned and not lex.contains(words, lex.NEWBORN)):
        visit_type = "ANC"
    if len(matches) <= 1 and (not household or visit_type is None) and os.getenv("GEMINI_API_KEY", "").strip():
        from .llm import extract_fields

        model = extract_fields(transcript, households)
        if model:
            if visit_type is None and model["visit_type"]:
                visit_type = model["visit_type"]
                source = "llm"
            if household is None and not matches and model["beneficiary_id"] is not None:
                household = next((h for h in households if h["id"] == model["beneficiary_id"]), None)
                if household:
                    fuzzy, source = True, "llm"

    symptoms = _symptoms_for_visit(symptom_codes, visit_type, bool(MOTHER.search(transcript)))
    services, _, referred = _services(words, visit_type)
    fields = {
        "beneficiary_id": household["id"] if household else None,
        "beneficiary_name": household["name"] if household else None,
        "visit_type": visit_type,
        "pregnancy_month": (register_month(household) if household and not month_mentioned else month)
        if visit_type == "ANC" else None,
        "child_age_days": (spoken_child_days(words, days, days_mentioned)
                           if days_mentioned or month_mentioned or not household else _household_age(household))
        if visit_type in {"HBNC", "IMMUNISATION"} else None,
        "symptoms": symptoms,
        "services_given": services,
        "referral_made": bool(referred),
        "readings": readings_in(transcript),
        "other": other_in(transcript)[0],
    }
    return _result(fields, matches, fuzzy, source)


def apply_correction(fields: dict, utterance: str, households: list[dict]) -> dict:
    revised = fields.copy()
    words = lex.tokenize(utterance)
    # Leading "nahi" / "nahi nahi" often rejects the readback without punctuation in speech transcripts.
    start = 0
    while start < len(words) and (words[start] in lex.NEGATIONS or (start > 0 and words[start] == "|")):
        start += 1
    correction = words[start:] if start else words
    month, month_mentioned = _quantity(correction, MONTH_UNITS, 1, 9, correction=True)
    days, days_mentioned = _quantity(correction, DAY_UNITS, 0, 366, correction=True)
    if fields.get("visit_type") == "ANC" and month is None and not month_mentioned and not days_mentioned:
        # Spoken Hindi often omits "mahina": "nahi nahi, aathvan chal raha hai" / "आठवाँ चल रहा है".
        clean_corr = [w for w in correction if w != "|"]
        for idx, tok in enumerate(clean_corr):
            ord_val = parse_number(tok, allow_ordinal=True)
            if ord_val is not None and 1 <= ord_val <= 9 and parse_number(tok, allow_ordinal=False) is None:
                if idx + 1 < len(clean_corr) and lex.normalize_token(clean_corr[idx + 1]) in {"chal", "चल", "hai", "है", "tha", "था"}:
                    month = ord_val
                    break
                if len(clean_corr) == 1:
                    month = ord_val
                    break
    answer = [word for word in words if word != "|"]
    if len(answer) == 1:
        number = parse_number(answer[0], allow_ordinal=fields.get("visit_type") == "ANC")
        if number is not None:
            if fields.get("visit_type") == "ANC" and 1 <= number <= 9 and fields.get("pregnancy_month") is None:
                month = number
            if fields.get("visit_type") == "HBNC" and 0 <= number <= 366 and fields.get("child_age_days") is None:
                days = number
    # A duration correction must not reclassify an already identified visit.
    known_type = bool(fields.get("visit_type"))
    symptom_codes, symptom_mentioned = symptoms_in(words)
    visit_type = _visit_type(
        words, month_mentioned and not known_type, days_mentioned and not known_type, [] if known_type else symptom_codes,
    )
    if visit_type == "IMMUNISATION" and fields.get("visit_type") == "ANC" and not lex.contains(words, lex.NEWBORN):
        visit_type = "ANC"
    matches, fuzzy = _beneficiary(words, households, visit_type or revised.get("visit_type"))
    if len(matches) == 1:
        revised["beneficiary_id"], revised["beneficiary_name"] = matches[0]["id"], matches[0]["name"]
    elif matches:
        revised["beneficiary_id"] = revised["beneficiary_name"] = None
    if visit_type:
        revised["visit_type"] = visit_type
    if month is not None or month_mentioned:
        revised["pregnancy_month"] = month
    if days is not None or days_mentioned:
        revised["child_age_days"] = days
    elif month_mentioned and revised.get("visit_type") in {"HBNC", "IMMUNISATION"}:
        revised["child_age_days"] = spoken_child_days(correction, None, False)
        revised["pregnancy_month"] = None
    if symptom_mentioned:
        revised["symptoms"] = _symptoms_for_visit(symptom_codes, revised.get("visit_type"), bool(MOTHER.search(utterance)))
    services, mentioned, referred = _services(words, revised.get("visit_type"))
    if mentioned:
        revised["services_given"] = list(dict.fromkeys(
            [code for code in fields["services_given"] if code not in mentioned or code in services] + services
        ))
    if referred is not None:
        revised["referral_made"] = referred
    revised = merge_readings(revised, utterance, keep_symptoms=symptom_mentioned)
    return _result(revised, matches, fuzzy)
