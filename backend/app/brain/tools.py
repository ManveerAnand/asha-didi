import hashlib
import json
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException

from app import routes
from app.age_estimate import register_month
from app.nlu import lexicon as lex
from app.nlu.extract import (VISIT_TYPES, _CATEGORY_VISIT, _beneficiary, _household_age, _name_token, _quantity,
                             apply_correction, spoken_child_days)
from app.nlu.numbers import DAY_UNITS, MONTH_UNITS, number_words_hi, number_words_roman, parse_number
from app.nlu.intent import asks_stuck_money, explicit_save
from app.nlu.readings import merge_readings, reading_symptoms
from app.nlu.speech import (
    _SERVICE_LABELS, _SYMPTOM_LABELS, _VISIT_LABELS, READBACK_ASK, child_age, correction_confirmation,
    _active_danger, detect_readback_parts, enforce_single_question, strip_readback_closer, unclear_reply,
)
from .grounding import claimed_actions, normalize_glossary_reply, render_hisaab_reply


CATEGORIES = {
    "pregnant": ("pregnant", "गर्भवती", "pregnancy|pregnant|garbhvati|गर्भवती|गर्भ"),
    "newborn": ("navjaat", "नवजात", "newborn|navjaat|नवजात"),
    "child": ("bachche wali", "बच्चे वाली", "child|bachche wali|bachcha wali|बच्चे वाली|बच्चे वालीं"),
    "eligible_couple": ("parivar niyojan", "परिवार नियोजन", "eligible couple|parivar niyojan|परिवार नियोजन"),
}
_STAGE_WALI = {
    "pregnant": ("garbhvati wali", "गर्भवती वाली"), "newborn": ("navjaat bachche wali", "नवजात बच्चे वाली"),
    "child": ("bachche wali", "बच्चे वाली"), "eligible_couple": ("parivar niyojan wali", "परिवार नियोजन वाली"),
}
IDENTITY = ("husband_name", "father_name", "tola", "landmark")
PLACE_WORDS_HI = {
    "uttar": "उत्तर", "dakshin": "दक्षिण", "purab": "पूरब", "paschim": "पश्चिम",
    "mandir": "मंदिर", "tola": "टोला",
}
EMPTY_FIELDS = {
    "beneficiary_id": None, "beneficiary_name": None, "visit_type": None, "pregnancy_month": None,
    "child_age_days": None, "symptoms": [], "services_given": [], "referral_made": False, "readings": {}, "other": [],
}
DRAFT_STATE_KEYS = ("draft_id", "pending", "duplicate", "switch_visit", "correcting_identity",
                    "draft_utterances", "resume_after_confirmation", "opening_question", "name_visit", "confirm_prompted",
                    "danger_spoken")
NAME_VISIT_TYPES = {**_CATEGORY_VISIT, "child": "IMMUNISATION"}
SLIP_GIVEN = (
    "parchi di|parchi de di|parchi diya|parcha diya|slip di|slip de di|slip diya|gave a referral slip|"
    "पर्ची दी|पर्ची दे दी|पर्ची दिया|परची दी|पर्चा दिया|स्लिप दी|स्लिप दे दी"
)
REFERRAL_COMPLETED = lex.REFERRAL_DONE.replace("|refer ki|", "|") + "|रेफ़र कर दिया|पी एच सी भेजा"
REFERRAL_DENIED = "refer nahi kiya|phc nahi bheja|रेफर नहीं किया|रेफ़र नहीं किया|पीएचसी नहीं भेजा"
SLIP_DENIED = "parchi nahi di|slip nahi di|पर्ची नहीं दी|परची नहीं दी|स्लिप नहीं दी"
DUPLICATE_CHOICES = {
    "view": ("pehli visit dekhein", "pehli visit dekhe", "पहली विजिट देखें", "पहली विज़िट देखें", "पहली मुलाकात देखें"),
    "new": ("nayi visit darj karein", "nayi visit darj kare", "haan nayi",
            "नई विज़िट दर्ज करें", "नई विजिट दर्ज करें", "नई मुलाकात दर्ज करें", "हाँ नई"),
}
NEGATION = "|".join(map(re.escape, sorted(lex.NEGATIONS)))
NEGATION_SEPARATOR = r"[\s,;.!?।॥]"
REPEATED_NEGATION = re.compile(
    rf"^\s*(?:(?:{NEGATION}){NEGATION_SEPARATOR}+)+(?=(?:{NEGATION})(?:{NEGATION_SEPARATOR}|$))", re.I,
)
WRONG_NAME = {("galat", "naam"), ("naam", "galat"), ("galat", "nam"), ("nam", "galat"),
              ("गलत", "नाम"), ("नाम", "गलत"), ("wrong", "name")}
DRAFT_SCHEMA = {
    "beneficiary_id": {"type": ["integer", "null"]},
    "beneficiary_name": {"type": ["string", "null"]},
    "visit_type": {"type": ["string", "null"], "enum": [*VISIT_TYPES, None]},
    "pregnancy_month": {"type": ["integer", "null"], "minimum": 1, "maximum": 9},
    "child_age_days": {"type": ["integer", "null"], "minimum": 0, "maximum": 366},
    "symptoms": {"type": "array", "items": {"type": "string", "enum": list(lex.SYMPTOMS)}},
    "services_given": {"type": "array", "items": {"type": "string", "enum": list(lex.SERVICES)}},
    "referral_made": {"type": "boolean"},
    "remaining_visits": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
}
HOUSE_SCHEMA = {
    **{key: {"type": "string"} for key in ("name", "name_hi", *IDENTITY)},
    "category": {"type": "string", "enum": list(CATEGORIES)},
    "age": {"type": "integer", "minimum": 0, "maximum": 120},
    "pregnancy_month": {"type": "integer", "minimum": 1, "maximum": 9},
    "child_age_days": {"type": "integer", "minimum": 0, "maximum": 999},
}


def object_schema(properties, *required):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def tool(name, description, properties, *required):
    return {"name": name, "description": description, "parameters": object_schema(properties, *required)}


TOOLS = [
    tool("find_households", "Find matching people using the name and stated family, place or life stage.",
         {"query": {"type": "string"}}, "query"),
    tool("get_household", "Open a uniquely identified household and its recent visits and open claims.",
         {"id": {"type": "integer"}, "question": {"type": "string", "enum": ["month", "followup", "household"]}}, "id"),
    tool("upsert_draft", "Read back a visit or correct only the fields mentioned. For multiple visits, "
         "draft the first and put each remaining visit as a separate faithful narration in remaining_visits.",
         {"fields": object_schema(DRAFT_SCHEMA)}, "fields"),
    tool("confirm_draft", "Save an unchanged draft after an explicit yes. Force is only for confirmation "
         "after Didi asks about a duplicate.", {"force": {"type": "boolean"}}),
    tool("get_today", "Read the deterministic schedule or outstanding vaccinations.",
         {"period": {"type": "string", "enum": ["today", "tomorrow", "vaccines_this_week"]}}),
    tool("get_hisaab", "Read exact earnings (NHM 2025-26 rates) and money still stuck, with the reason for each pending claim. "
         "Optional month is YYYY-MM.",
         {"month": {"type": "string"}}),
    tool("add_household", "Prepare a new household for verbal confirmation. Include both scripts for the name.",
         {"fields": object_schema(HOUSE_SCHEMA, "name", "name_hi", "category")}, "fields"),
    tool("cancel_draft", "Discard the active draft after an explicit request to discard it.", {}),
    tool("navigate", "Go to a screen when she asks: home, settings, anm (her claims waiting for the supervisor) or back. "
         "Money is get_hisaab and a house is get_household.",
         {"to": {"type": "string", "enum": ["home", "settings", "anm", "back"]}}, "to"),
]


def validate(value, schema, field):
    kind = schema["type"]
    kinds = kind if isinstance(kind, list) else [kind]
    types = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool, "null": type(None)}
    if type(value) not in {types[item] for item in kinds}:
        raise ValueError(f"{field}: expected {' or '.join(kinds)}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{field}: unknown code {value!r}")
    if isinstance(value, dict):
        properties = schema["properties"]
        if value.keys() - properties.keys() or set(schema["required"]) - value.keys():
            raise ValueError(f"{field}: unknown or missing fields")
        for key, item in value.items():
            validate(item, properties[key], key)
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", 24):
            raise ValueError(f"{field}: too many entries")
        for item in value:
            validate(item, schema["items"], field)
    if isinstance(value, str) and not 0 < len(value.strip()) <= schema.get("maxLength", 600):
        raise ValueError(f"{field}: invalid length")
    if type(value) is int and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        raise ValueError(f"{field}: out of range")


def pair(text, speech):
    return {"text": text, "speech": speech}


def no_dashes(reply):
    """No em or en dashes in anything she shows or says; a number range keeps its hyphen."""
    def clean(value):
        return re.sub(r"\s*[–—]\s*", ", ", re.sub(r"(?<=\d)\s*–\s*(?=\d)", "-", value))
    return pair(clean(reply["text"]), clean(reply["speech"]))


def number(n):
    return pair(f"{number_words_roman(n)} ({n})", number_words_hi(n))


def hi_name(text):
    if re.search(r"[\u0900-\u097f]", text):
        return text
    # Approximate names in the keyless path. The provider can supply the native spelling.
    vowels = {"a": ("अ", ""), "aa": ("आ", "ा"), "i": ("इ", "ि"), "ee": ("ई", "ी"),
              "u": ("उ", "ु"), "oo": ("ऊ", "ू"), "e": ("ए", "े"), "ai": ("ऐ", "ै"),
              "o": ("ओ", "ो"), "au": ("औ", "ौ")}
    consonants = dict(zip(
        "k kh g gh ch chh j jh t th d dh n p ph b bh m y r l v sh s h".split(),
        "क ख ग घ च छ ज झ त थ द ध न प फ ब भ म य र ल व श स ह".split(),
    ))
    result = []
    for word in re.findall(r"[a-z]+", text.lower().replace("w", "v")):
        if word in PLACE_WORDS_HI:
            result.append(PLACE_WORDS_HI[word])
            continue
        tokens = re.findall(r"chh|aa|ee|oo|ai|au|kh|gh|ch|jh|th|dh|ph|bh|sh|[a-z]", word)
        parts = []
        for index, token in enumerate(tokens):
            if token in vowels:
                dependent = index > 0 and tokens[index - 1] in consonants
                token = "aa" if token == "a" and index == len(tokens) - 1 and dependent else token
                parts.append(vowels[token][dependent])
            else:
                parts.append(consonants.get(token, ""))
        result.append("".join(parts))
    return " ".join(result) or "घर"


def words(value):
    return tuple(map(_name_token, lex.tokenize(value)))


def has_recent_readback(draft, state, *, explicit=False):
    """Her yes answers a readback she just heard. An explicit save command ("darj karo") also answers one she heard a
    few turns ago, if nothing in the draft changed since."""
    if state.get("last_readback_draft_id") != draft["draft_id"]:
        return False
    if state.get("last_readback_turn_index") == state.get("turn_index") and state.get("confirm_offered"):
        return True
    return (explicit and state.get("last_readback_digest") == draft_digest(draft)
            and state.get("turn_index", 0) - state.get("last_readback_turn_index", 0) <= 4)


def household_name_tokens(households):
    return {lex.normalize_token(word) for household in households for key in ("name", "name_hi", "husband_name", "father_name")
            for word in lex.tokenize(household.get(key) or "")}


def draft_digest(draft):
    """What was read back, as one value: the same digest later means nothing changed since she heard it."""
    return hashlib.md5(json.dumps([draft["draft_id"], draft["fields"]], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def duplicate_choice(transcript):
    tokens = tuple(lex.normalize_token(word) for word in lex.tokenize(transcript) if word != "|")
    return next((choice for choice, phrases in DUPLICATE_CHOICES.items() if tokens in {
        tuple(lex.normalize_token(word) for word in lex.tokenize(phrase)) for phrase in phrases
    }), None)


def name_visit_matches(transcript, households):
    tokens = words(transcript)
    tokens = tuple(token for token in tokens if token not in {"|", "didi", "ji"})
    if tokens[-2:] in {("ke", "yahan"), ("ke", "yaha"), ("ke", "ghar"), ("ke", "paas"), ("ke", "pas")}:
        tokens = tokens[:-2]
    if not tokens:
        return []
    return [h for h in households if tokens in {
        words(h["name"]), words(h["name_hi"]), words(h["name"])[0:1], words(h["name_hi"])[0:1],
        *(words(alias) for alias in h.get("aliases", [])),
    }]


def grounded_referral(fields, utterances):
    referred = slip = False
    for utterance in utterances:
        tokens = lex.tokenize(utterance)
        slips = lex.mentions(tokens, SLIP_GIVEN)
        referrals = lex.mentions(tokens, REFERRAL_COMPLETED)
        if slips or lex.contains(tokens, SLIP_DENIED):
            slip = any(lex.affirmed(tokens, span, slips | referrals) for span in slips)
        if referrals or lex.contains(tokens, REFERRAL_DENIED):
            referred = any(lex.affirmed(tokens, span, slips | referrals) for span in referrals)
    services = [code for code in fields["services_given"] if code != "referral_slip"]
    if slip:
        services.append("referral_slip")
    return {**fields, "services_given": services, "referral_made": referred or slip}


def specific_question(fields, household):
    if not household:
        return None
    name, name_hi = household["name"].split()[0], household["name_hi"].split()[0]
    if fields["visit_type"] == "ANC" and fields["pregnancy_month"] is None:
        return pair(f"{name} ka kaunsa mahina chal raha hai?", f"{name_hi} का कौन सा महीना चल रहा है?")
    if fields["visit_type"] == "HBNC" and fields["child_age_days"] is None:
        return pair(f"{name} ka bachcha kitne din ka hai?", f"{name_hi} का बच्चा कितने दिन का है?")
    return None


_MONTH_ORDINALS = {
    1: ("pehla", "पहला"), 2: ("doosra", "दूसरा"), 3: ("teesra", "तीसरा"), 4: ("chautha", "चौथा"), 5: ("paanchvan", "पाँचवाँ"),
    6: ("chhatha", "छठा"), 7: ("saatvan", "सातवाँ"), 8: ("aathvan", "आठवाँ"), 9: ("nauvan", "नौवाँ"),
}


def recap_line(detail):
    """What the ASHA hears on opening a house: danger first, else the last visit, then what is due.

    A template over household_detail(), so it is instant. It never proposes anything to write.
    """
    household = detail["household"]
    name, name_hi = household["name"].split()[0], household["name_hi"].split()[0]
    today = date.today()

    def when(iso):
        day = date.fromisoformat(iso)
        return ("aaj", "आज") if day == today else routes.day_labels(day)

    visits, alerts = detail["recent_visits"], detail["open_alerts"]
    if alerts:
        found = {label["code"]: label for alert in alerts if alert["visit_id"] == alerts[0]["visit_id"]
                 for label in alert["symptom_labels"]}
        day, day_hi = when(alerts[0]["date"])
        seen = " aur ".join(label["text"] for label in found.values()) or alerts[0]["text"]
        seen_hi = " और ".join(label["speech"] for label in found.values()) or alerts[0]["speech"]
        lines = [pair(f"Dhyan dijiye, {name} ji ko {day} {seen}.", f"ध्यान दीजिए, {name_hi} जी को {day_hi} {seen_hi}।")]
    elif visits:
        last = visits[0]
        readings, facts = last.get("readings") or {}, []
        if readings.get("bp_sys") and readings.get("bp_dia"):
            facts.append((f"BP {readings['bp_sys']}/{readings['bp_dia']} tha",
                          f"बी पी {number_words_hi(readings['bp_sys'])} बटा {number_words_hi(readings['bp_dia'])} था"))
        facts += [_SERVICE_LABELS[code] for code in last["services_given"]
                  if code in _SERVICE_LABELS and not (code == "bp_check" and facts)][:1]
        day, day_hi = when(last["visit_date"])
        said = ", ".join(text for text, _ in facts) or "mulaqat hui thi"
        said_hi = ", ".join(speech for _, speech in facts) or "मुलाकात हुई थी"
        lines = [pair(f"{name} ji, pichhli baar {day} ko {said}.", f"{name_hi} जी, पिछली बार {day_hi} को {said_hi}।")]
    else:
        lines = [pair(f"{name} ji, abhi koi mulaqat darj nahi hai.", f"{name_hi} जी, अभी कोई मुलाकात दर्ज नहीं है।")]

    due = detail["next_due"]
    if due and due["priority"] == "red":
        lines.append(pair("Aaj dobara dekhna hai.", "आज दोबारा देखना है।"))
    elif due:
        now = date.fromisoformat(due["due_by"]) <= today
        day, day_hi = when(due["due_by"])
        month = register_month(household)
        if due["kind"] == "ANC" and now and month in _MONTH_ORDINALS:
            ordinal, ordinal_hi = _MONTH_ORDINALS[month]
            lines.append(pair(f"{ordinal.capitalize()} mahina hai, jaanch baaki hai.",
                              f"{ordinal_hi} महीना है, जाँच बाकी है।"))
        else:
            label, label_hi = _VISIT_LABELS[due["kind"]]
            label = label[0].upper() + label[1:]
            lines.append(pair(f"{label} baaki hai.", f"{label_hi} बाकी है।") if now
                         else pair(f"{label} {day} tak hai.", f"{label_hi} {day_hi} तक है।"))
    lines.append(pair("Aaj kya hua?", "आज क्या हुआ?"))
    return pair(" ".join(line["text"] for line in lines), " ".join(line["speech"] for line in lines))


def opening_question(household, fields):
    if question := specific_question(fields, household):
        return question
    name, name_hi = household["name"], household["name_hi"]
    relative = household.get("husband_name") or household.get("father_name")
    if relative:
        name += f", {relative} ji wali"
        name_hi += f", {hi_name(relative)} जी वाली"
    today = next((item for item in routes.today()["items"] if item["household_id"] == household["id"]), None)
    previous = routes.household_detail(household["id"])["recent_visits"]
    if today and today["priority"] == "red" and previous:
        known = [code for code in previous[0]["symptoms"] if code in _SYMPTOM_LABELS]
        if "bleeding" in known:
            return pair(f"{name}. Pichhli visit mein khoon aaya tha. Aaj bhi khoon aa raha hai?",
                        f"{name_hi}। पिछली मुलाकात में खून आया था। आज भी खून आ रहा है?")
        if known:
            label, label_hi = _SYMPTOM_LABELS[known[0]]
            return pair(f"{name}. Pichhli visit mein {label} darj tha. Kya aaj bhi yahi dikkat hai?",
                        f"{name_hi}। पिछली मुलाकात में {label_hi} दर्ज था। क्या आज भी यही दिक्कत है?")
    kind = fields["visit_type"]
    if kind == "HBNC":
        day = fields["child_age_days"] + 1
        day_text, day_hi = routes.HBNC_DAYS.get(day, (number_words_roman(day), number_words_hi(day)))
        return pair(f"{name} ke bachche ka aaj {day_text} ({day}) din hai. Doodh pee raha hai? Bukhar to nahi?",
                    f"{name_hi} के बच्चे का आज {day_hi} दिन है। दूध पी रहा है? बुखार तो नहीं?")
    questions = {
        "ANC": pair("Aaj sujan, sir dard ya koi aur dikkat hai?", "आज सूजन, सिर दर्द या कोई और दिक्कत है?"),
        "IMMUNISATION": pair("Aaj teeka laga ya abhi baaki hai?", "आज टीका लगा या अभी बाकी है?"),
        "FP_REFERRAL": pair("Family planning ki seva ho gayi ya follow-up baaki hai?",
                            "परिवार नियोजन की सेवा हो गई या फ़ॉलो-अप बाकी है?"),
    }
    question = questions[kind]
    if today and not today["done_today"] and today["kind"] == kind:
        return pair(f"{name}. {today['reason_text']} {question['text']}",
                    f"{name_hi}। {today['reason_speech']} {question['speech']}")
    return pair(f"{name}. {question['text']}", f"{name_hi}। {question['speech']}")


def correct_spoken_draft(fields, transcript, households):
    # Keep one lead-in for NLU without removing negations inside the actual correction.
    return apply_correction(fields, REPEATED_NEGATION.sub("", transcript), households)


def identity_query(transcript):
    tokens = list(lex.tokenize(transcript))
    while tokens and tokens[0] in {"|", "didi", "दीदी", "ji", "जी"}:
        tokens.pop(0)
    explicit = bool(tokens and tokens[0] in lex.NEGATIONS)
    if explicit:
        while tokens and (tokens[0] in lex.NEGATIONS or tokens[0] == "|"):
            tokens.pop(0)
    wrong_name = tuple(tokens[:2]) in WRONG_NAME
    if wrong_name:
        tokens = tokens[2:]
    return explicit or wrong_name, wrong_name, " ".join(tokens).replace("|", ",")


def fill_register_ages(fields, household):
    if fields["visit_type"] == "ANC" and fields["pregnancy_month"] is None:
        fields["pregnancy_month"] = register_month(household)
    if fields["visit_type"] in ("HBNC", "IMMUNISATION") and fields["child_age_days"] is None:
        fields["child_age_days"] = _household_age(household)


def find_matches(query, households, *, in_candidates=False):
    query_tokens = lex.tokenize(query)
    matches, _ = _beneficiary(query_tokens, households, None)
    pool = matches or households
    normalized = " ".join(words(query))
    evidence = []
    for household in pool:
        details = {field: " ".join(words(household.get(field) or "")) for field in IDENTITY}
        scores = [len(value.split()) for value in details.values()
                  if value and re.search(rf"\b{re.escape(value)}\b", normalized)]
        for value in (details["tola"], details["landmark"]):
            key = value.split()[0] if value else None
            if key and re.search(rf"\b{re.escape(key)}\b", normalized):
                scores.append(1)
        stage = (bool(matches) or in_candidates) and lex.contains(query_tokens, CATEGORIES[household["category"]][2])
        if scores or stage:
            evidence.append((sum(scores) + int(stage), household))
    if not evidence:
        return matches
    best = max(score for score, _ in evidence)
    return [household for score, household in evidence if score == best]


def disambiguation(candidates):
    first_names = [h["name"].split()[0] for h in candidates]
    distinct_firsts = {words(name) for name in first_names}
    if len(distinct_firsts) > 1 and len(distinct_firsts) == len(candidates):
        # Multiple different households named in one utterance: ask clearly which one to record first.
        sep = ", " if len(candidates) > 2 else " "
        roman = ", ".join(h["name"] for h in candidates[:-1])
        hindi = ", ".join(h["name_hi"] for h in candidates[:-1])
        return pair(
            f"Pehle kiske ghar ki visit likhoon? {roman}{sep}ya {candidates[-1]['name']}?",
            f"पहले किसके घर की विज़िट लिखूँ? {hindi}{sep}या {candidates[-1]['name_hi']}?",
        )

    text, speech = "Kaun sa ghar?", "कौन सा घर?"
    if len(distinct_firsts) == 1:
        text = f"Kaun si {first_names[0]}?"
        speech = f"कौन सी {candidates[0]['name_hi'].split()[0]}?"

    relatives = [h.get("husband_name") or h.get("father_name") or "" for h in candidates]
    relative_counts = Counter(words(name) for name in relatives)
    tola_counts = Counter(words(h.get("tola") or "") for h in candidates)
    stage_counts = Counter(h["category"] for h in candidates)
    age_counts = Counter(h.get("age") or 0 for h in candidates)
    options = []
    for h, relative in zip(candidates, relatives, strict=True):
        tola, age = h.get("tola"), h.get("age") or 0
        if relative and relative_counts[words(relative)] == 1:
            options.append(pair(f"{relative} ji wali", f"{hi_name(relative)} जी वाली"))
        elif tola and tola_counts[words(tola)] == 1:
            options.append(pair(f"{tola} wali", f"{hi_name(tola)} वाली"))
        elif stage_counts[h["category"]] == 1:
            options.append(pair(*_STAGE_WALI[h["category"]]))
        elif age and age_counts[age] == 1:
            said = number(age)
            options.append(pair(f"{said['text']} saal wali", f"{said['speech']} साल वाली"))
        else:
            # Nothing tells them apart on the card: she can still say a relative's name or a tola aloud.
            return pair(f"{text} Pati ya pita ka naam, ya tola bataiye.", f"{speech} पति या पिता का नाम, या टोला बताइए।")

    separator = ", " if len(options) > 2 else " "
    roman = ", ".join(option["text"] for option in options[:-1])
    hindi = ", ".join(option["speech"] for option in options[:-1])
    return pair(f"{text} {roman}{separator}ya {options[-1]['text']}?",
                f"{speech} {hindi}{separator}या {options[-1]['speech']}?")


def household_question(transcript):
    if lex.contains(lex.tokenize(transcript), "kaun sa mahina|kaunsa mahina|kitne mahine|kaunse mahine|कौन सा महीना|कौनसा महीना|कितने महीने"):
        return "month"
    if lex.contains(lex.tokenize(transcript),
                    "follow up hua|follow up baaki|follow up हुआ|follow up बाकी|फॉलो अप हुआ|फॉलोअप हुआ"):
        return "followup"
    return None


def lookup_matches(transcript, households, *, in_candidates=False, purpose=None):
    matches = find_matches(transcript, households, in_candidates=in_candidates)
    if len(matches) > 1 and (purpose == "month" or household_question(transcript) == "month"):
        return [h for h in matches if h["category"] == "pregnant"] or matches
    return matches


def split_visits(transcript, households):
    parts = re.split(r"\s+(?:aur phir|phir|फिर|और फिर)\s+|[।;]\s*", transcript, flags=re.I)
    via_aur = False
    if len(parts) == 1:
        parts = re.split(r"\s+(?:aur|और)\s+", transcript, maxsplit=1, flags=re.I)
        via_aur = len(parts) > 1
    groups = [{h["id"] for h in find_matches(part, households)} for part in parts]
    if len(parts) > 1 and all(groups) and sum(map(len, groups)) == len(set().union(*groups)):
        # Only split on bare "aur" when the first part actually carries visit details (not "Lalita aur Mamta ka BP check kiya").
        if via_aur and len([w for w in lex.tokenize(parts[0]) if w != "|"]) <= 2:
            return [transcript]
        return parts
    return [transcript]


_REPHRASES = (
    ("Kiske ghar se aa rahi hain?", pair("Kripaya mahila ya parivar ka naam bataiye?", "कृपया महिला या परिवार का नाम बताइए?")),
    ("kaunsa mahina chal raha hai?", pair("Garbh ka kaunsa mahina chal raha hai, bataiye?", "गर्भ का कौन सा महीना चल रहा है, बताइए?")),
    ("kitne din ka hai?", pair("Bachche ka janm kitne din pehle hua tha?", "बच्चे का जन्म कितने दिन पहले हुआ था?")),
    ("Kaunsi visit thi?", pair("Is ghar mein kya jaanch ya seva di gayi?", "इस घर में क्या जाँच या सेवा दी गई?")),
    ("kya jaanch ya seva di gayi?", pair("Is ghar mein kya kaam hua — jaanch, tika ya salah?", "इस घर में क्या काम हुआ — जाँच, टीका या सलाह?")),
    ("Likh doon?", pair("Kya yeh jaankari register mein darj kar doon?", "क्या यह जानकारी रजिस्टर में दर्ज कर दूँ?")),
    ("Yahi likh doon?", pair("Sahi hai na?", "सही है न?")),
    ("Sahi hai na?", pair("Likh doon?", "लिख दूँ?")),
    ("Samjhi nahi.", pair("Maaf kijiye, theek se samjhi nahi. Kiske ghar gayi thin?", "माफ़ कीजिए, ठीक से समझी नहीं। किसके घर गई थीं?")),
)


def rephrase_question(reply):
    for cue, alt in _REPHRASES:
        if cue in reply["text"]:
            return alt
    return pair(f"Dobara poochh rahi hoon — {reply['text']}", f"दोबारा पूछ रही हूँ — {reply['speech']}")


class Turn:
    def __init__(self, transcript, screen, state, draft, households, brain="rules"):
        self.transcript = transcript
        self.screen = screen
        self.state = state
        self.draft = draft
        self.households = households
        self.brain = brain
        self.draft_dirty = False
        self.authorized = False
        self.cancel_authorized = False
        self.fresh_narration = False
        self.awaiting_confirmation = False
        self.readback_spoken = False
        self.write = None
        self.actions = []
        self.reply = None
        self.lookup_candidates = []
        self.expect_reply = False
        self.filler = False
        self.unclear = False
        self.silent = False
        self.navigated = False
        self.recapped = False
        self.tool_results = []

    def say(self, reply, action=None, *, expect_reply=False, unclear=False, silent=False):
        self.reply = normalize_glossary_reply(pair(reply["text"], reply["speech"]))
        self.silent = silent
        self.expect_reply = expect_reply or unclear or (not silent and any("?" in value for value in self.reply.values()))
        self.unclear = unclear
        self.awaiting_confirmation = False
        self.readback_spoken = False
        if action:
            self.actions.append(action)

    def say_silent(self, *, expect_reply=True):
        self.reply = pair("", "")
        self.silent = True
        self.expect_reply = expect_reply
        self.unclear = False
        self.awaiting_confirmation = False
        self.readback_spoken = False

    def danger_marker(self):
        kind = _active_danger(self.draft["fields"])[0]
        return [self.draft["draft_id"], kind] if kind else None

    def spoken_readback(self):
        """The full readback, without the danger lead once she has heard it for this draft (the card stays on screen)."""
        marker = self.danger_marker()
        if marker and self.state.get("danger_spoken") == marker:
            return routes.draft_details(
                self.draft, self.households, last_opener=self.state.get("last_readback_opener"),
                last_closer=self.state.get("last_readback_closer"), suppress_danger=True,
            )["readback"]
        return self.draft["readback"]

    def note_danger_spoken(self):
        if marker := self.danger_marker():
            self.state["danger_spoken"] = marker

    def review_draft(self, *, introduction=None, question=None, unclear=False):
        reply = self.spoken_readback()
        if question:
            base = strip_readback_closer(reply)
            reply = pair(f"{base['text']} {question['text']}", f"{base['speech']} {question['speech']}")
        if introduction:
            reply = pair(f"{introduction['text']} {reply['text']}", f"{introduction['speech']} {reply['speech']}")
        if not unclear and reply in (self.state.get("last_reply"), self.state.get("last_base_reply")):
            reply = pair(f"Ek baar phir suniye. {reply['text']}", f"एक बार फिर सुनिए। {reply['speech']}")
        self.say(reply, expect_reply=True, unclear=unclear)
        self.state.pop("confirm_prompted", None)
        self.awaiting_confirmation = self.readback_spoken = not self.draft["missing"]
        if self.readback_spoken:
            self.note_danger_spoken()

    def examples(self):
        if isinstance(self.state.get("duplicate"), dict):
            return pair("'Pehli visit dekhein' ya 'nayi visit darj karein' boliye?",
                        "'पहली मुलाकात देखें' या 'नई मुलाकात दर्ज करें' बोलिए?")
        fields = self.draft["fields"] if self.draft else EMPTY_FIELDS
        missing = self.draft["missing"] if self.draft else []
        household = next((h for h in self.households if h["id"] == fields["beneficiary_id"]), None)
        if pending := self.state.get("pending"):
            homes = [h for h in self.households if h["id"] in pending["ids"]][:2]
            labels = [h.get("husband_name") or h.get("father_name") or h.get("tola") for h in homes]
            if len(labels) == 2 and all(labels) and len(set(labels)) == 2:
                return pair(f"Jaise '{labels[0]} wali' ya '{labels[1]} wali' boliye.",
                            f"जैसे '{hi_name(labels[0])} वाली' या '{hi_name(labels[1])} वाली' बोलिए।")
        if "pregnancy_month" in missing:
            return pair("Mahina aise bataiye, jaise chhatha mahina ya nauvan mahina.",
                        "महीना ऐसे बताइए, जैसे छठा महीना या नौवाँ महीना।")
        if "child_age_days" in missing:
            return pair("Umar aise bataiye, jaise bachcha do din ka hai ya saat din ka hai.",
                        "उम्र ऐसे बताइए, जैसे बच्चा दो दिन का है या सात दिन का है।")
        if "visit_type" in missing and household:
            return pair("Visit aise bataiye, jaise pregnancy ki jaanch ya teeka lagane gayi thi.",
                        "मुलाकात ऐसे बताइए, जैसे गर्भावस्था की जाँच या टीका लगाने गई थी।")
        if self.awaiting_confirmation:
            return pair("Jaise 'haan, save karo' ya 'galat naam' boliye.",
                        "जैसे 'हाँ, दर्ज करो' या 'गलत नाम' बोलिए।")
        if household:
            name, name_hi = household["name"].split()[0], household["name_hi"].split()[0]
            if "khoon aa raha" in (self.state.get("opening_question") or {}).get("text", ""):
                return pair("Jaise 'abhi khoon aa raha hai' ya 'ab khoon nahi aa raha' boliye.",
                            "जैसे 'अभी खून आ रहा है' या 'अब खून नहीं आ रहा' बोलिए।")
            return pair(f"Jaise '{name} ko bukhar hai', 'BP check kiya', ya 'sab theek hai' boliye.",
                        f"जैसे '{name_hi} को बुखार है', 'बीपी जाँचा', या 'सब ठीक है' बोलिए।")
        names = {}
        for h in self.households:
            names.setdefault(words(h["name"])[0], h)
        examples = list(names.values())[:2]
        text = [h["name"] for h in examples] + ["BP check kiya"]
        speech = [h["name_hi"] for h in examples] + ["बीपी जाँचा"]
        if not examples:
            text.append("naya ghar jodo")
            speech.append("नया घर जोड़ो")
        return pair(f"Jaise {', '.join(text)} boliye.", f"जैसे {', '.join(speech)} बोलिए।")

    def finish_reply(self):
        if not self.reply or self.silent:
            return
        previous = self.state.get("last_reply")
        if self.filler:
            return
        original = self.reply
        repeats = 0
        if self.unclear and (self.state.get("last_reply_unclear") or original == self.state.get("last_base_reply")):
            repeats = (self.state.get("reply_repeats", 0) + 1) % 3
            if repeats == 0:
                idx = self.state.get("unclear_cycle", 0) + 1
                self.state["unclear_cycle"] = idx
                self.reply = unclear_reply(last_reply=original, index=idx)
            elif repeats == 1:
                self.reply = self.examples()
            elif isinstance(self.state.get("duplicate"), dict):
                touch = pair("Neeche bhi chun sakti hain. Pehli visit dekhein ya nayi visit darj karein?",
                             "नीचे भी चुन सकती हैं। पहली मुलाकात देखें या नई मुलाकात दर्ज करें?")
                self.reply = self.examples() if previous == touch else touch
            else:
                self.reply = pair("Neeche likh bhi sakti hain.", "नीचे लिख भी सकती हैं।")
                if self.reply == previous:
                    self.reply = pair("Neeche likhkar bhej dijiye.", "नीचे लिखकर भेज दीजिए।")
                self.expect_reply = False
            if repeats:
                self.readback_spoken = False
        elif original == previous:
            self.reply = rephrase_question(original)
        if not any(a["type"] == "disambiguate" for a in self.actions) and not self.state.get("opening_question"):
            self.reply = enforce_single_question(self.reply)
        self.state["reply_repeats"] = repeats
        self.state["last_base_reply"] = original
        self.state["last_reply_unclear"] = self.unclear
        if "?" in self.reply["text"]:
            self.state["last_question"] = self.reply

    def ground_reply(self):
        """She may say a visit was written, changed or removed only when it was, this turn; else she says where it stands."""
        if not self.reply or self.silent:
            return
        done = {a["type"] for a in self.actions}
        saved = bool(done & {"confirmed", "household_added"})
        changed = saved or self.draft_dirty or "cancelled" in done
        claims = claimed_actions(self.reply)
        if not (("save" in claims and not saved) or ("change" in claims and not changed)):
            return
        draft = self.draft
        if not draft:
            self.say(pair("Abhi kuch save nahi hua.", "अभी कुछ सेव नहीं हुआ।"))
        elif draft["missing"] or draft["candidates"]:
            self.say(pair(f"Abhi save nahi hua. {draft['question']['text']}" if draft["question"] else "Abhi save nahi hua.",
                          f"अभी सेव नहीं हुआ। {draft['question']['speech']}" if draft["question"] else "अभी सेव नहीं हुआ।"),
                     expect_reply=True)
        elif self.state.get("last_readback_digest") == draft_digest(draft):  # she already heard exactly this draft
            self.say(pair("Abhi save nahi hua. Likh doon?", "अभी सेव नहीं हुआ। लिख दूँ?"), expect_reply=True)
            self.awaiting_confirmation = self.readback_spoken = True
        else:
            self.review_draft(introduction=pair("Abhi save nahi hua.", "अभी सेव नहीं हुआ।"))

    def start_household_visit(self, matches):
        if len(matches) > 1:
            candidates = [{key: h[key] for key in ("id", "name", "name_hi", "category")} for h in matches]
            self.stage_draft(routes.prepare_draft(EMPTY_FIELDS, self.households, candidates=candidates))
            self.state["name_visit"] = True
            return
        household = matches[0]
        fields = {**EMPTY_FIELDS, "beneficiary_id": household["id"], "beneficiary_name": household["name"],
                  "visit_type": NAME_VISIT_TYPES[household["category"]]}
        fill_register_ages(fields, household)
        result = routes.prepare_draft(fields, self.households)
        result["missing"].append("visit_details")
        self.stage_draft(result, first_question=opening_question(household, fields))

    def clarify(self, matches, purpose, *, unclear=False):
        candidates = matches
        question = disambiguation(candidates)
        self.state["pending"] = {"purpose": purpose, "ids": [h["id"] for h in matches]}
        self.say(question, {"type": "disambiguate", "candidates": candidates, "question": question},
                 expect_reply=True, unclear=unclear)
        return candidates

    def ask_to_switch_visit(self, narration, *, unclear=False):
        self.state["switch_visit"] = narration
        household = next(h for h in self.households if h["id"] == self.draft["fields"]["beneficiary_id"])
        name, name_hi = household["name"].split()[0], household["name_hi"].split()[0]
        introduction = pair(f"{name} ki visit abhi save nahi hui.", f"{name_hi} की मुलाकात अभी दर्ज नहीं हुई।")
        question = pair("Pehle use likh doon?", "पहले उसे लिख दूँ?")
        self.review_draft(introduction=introduction, question=question, unclear=unclear)

    def ask_duplicate(self, *, unclear=False):
        household = next(h for h in self.households if h["id"] == self.draft["fields"]["beneficiary_id"])
        self.say(pair(
            f"Aaj {household['name']} ki yeh visit pehle se darj hai. Pehli visit dekhein ya nayi visit darj karein?",
            f"आज {household['name_hi']} की यह मुलाकात पहले से दर्ज है। पहली मुलाकात देखें या नई मुलाकात दर्ज करें?",
        ), {"type": "duplicate", "draft": self.draft, "existing_visit": self.state["duplicate"]["existing_visit"]},
                 expect_reply=True, unclear=unclear)

    def guard_draft_identity(self, matches):
        beneficiary = self.draft["fields"]["beneficiary_id"] if self.draft else None
        if beneficiary is None or not matches or {h["id"] for h in matches} == {beneficiary}:
            return False
        explicit, _, _ = identity_query(self.transcript)
        if not (explicit or self.state.get("correcting_identity")):
            self.ask_to_switch_visit(self.transcript)
            return True

        self.state.pop("correcting_identity", None)
        previous = self.draft["fields"]
        fields = {**EMPTY_FIELDS}
        narrated = self.state.get("draft_utterances") or [self.draft["transcript"]]
        evidence = [correct_spoken_draft(EMPTY_FIELDS, utterance, [])["fields"] for utterance in narrated]
        for key in ("symptoms", "services_given"):
            verified = {code for spoken in evidence for code in spoken[key]}
            fields[key] = [code for code in previous[key] if code in verified]
        fields["referral_made"] = previous["referral_made"] and any(spoken["referral_made"] for spoken in evidence)
        fields = correct_spoken_draft(fields, self.transcript, [])["fields"]
        if len(matches) == 1:
            household = matches[0]
            fields.update(beneficiary_id=household["id"], beneficiary_name=household["name"])
            if not fields["visit_type"]:
                fields["visit_type"] = _CATEGORY_VISIT.get(household["category"])
            fill_register_ages(fields, household)
        candidates = [{key: h[key] for key in ("id", "name", "name_hi", "category")} for h in matches]
        self.stage_draft(routes.prepare_draft(fields, self.households, candidates=candidates if len(candidates) > 1 else []))
        return True

    def stage_draft(self, result, *, first_question=None):
        result = routes.screen_result(result, self.households, self.draft and self.draft['fields'])
        prior_draft = self.draft
        narrated = (self.state.get("draft_utterances") or [self.draft["transcript"]]) if self.draft else []
        narrated = [*narrated, self.transcript][-12:]
        fields = grounded_referral(result["fields"], narrated)
        # Ensure reading-implied danger symptoms (e.g. high_bp from BP 150/95) are always merged into the draft.
        implied = reading_symptoms(fields.get("readings") or {}, fields.get("visit_type"))
        if implied:
            fields = {**fields, "symptoms": list(dict.fromkeys([*fields.get("symptoms", ()), *implied]))}
        # Safety: high BP comes only from a reading at 140/90 or above, or the ASHA's own words, never from the model.
        if "high_bp" in fields.get("symptoms", ()) and "high_bp" not in implied and not any(
                "high_bp" in correct_spoken_draft(EMPTY_FIELDS, said, [])["fields"]["symptoms"] for said in narrated):
            fields = {**fields, "symptoms": [code for code in fields["symptoms"] if code != "high_bp"]}
        result = {**result, "fields": fields}
        if fields.get("beneficiary_id") is not None:
            self.state["last_household_id"] = fields["beneficiary_id"]
        self.draft = routes.draft_details(
            {"draft_id": self.draft["draft_id"] if self.draft else uuid4().hex,
             "transcript": self.draft["transcript"] if self.draft else self.transcript, **result},
            self.households,
            last_opener=self.state.get("last_readback_opener"),
            last_closer=self.state.get("last_readback_closer"),
            last_question=self.state.get("last_question"),
        )
        self.draft_dirty = True
        self.state["draft_utterances"] = narrated
        self.state["draft_id"] = self.draft["draft_id"]
        self.state.pop("duplicate", None)
        self.state.pop("pending", None)
        self.state.pop("name_visit", None)
        self.state.pop("opening_question", None)
        self.state.pop("awaiting_next_house", None)
        self.state.pop("confirm_prompted", None)
        if first_question:
            self.state["opening_question"] = first_question
        household = next((h for h in self.households if h["id"] == result["fields"]["beneficiary_id"]), None)
        question = first_question or specific_question(result["fields"], household)
        if question:
            self.draft["question"] = question
        if result["candidates"]:
            ids = {h["id"] for h in result["candidates"]}
            question = disambiguation([h for h in self.households if h["id"] in ids])
            self.draft["question"] = question
        # For a small single-field correction on an already-complete draft (with no new danger),
        # confirm only the changed field instead of re-reading the entire visit aloud.
        spoken_reply = self.draft["question"] or self.spoken_readback()
        full_readback = not self.draft["question"]
        if (not self.draft["question"] and prior_draft and not prior_draft.get("missing")
                and not self.draft["missing"] and not result["candidates"]):
            short_corr = correction_confirmation(
                prior_draft["fields"],
                self.draft["fields"],
                household,
                last_closer=self.state.get("last_readback_closer"),
            )
            if short_corr:
                spoken_reply = short_corr
                full_readback = False
        op_hi, cl_hi = detect_readback_parts(spoken_reply)
        if not self.draft["missing"]:
            self.state["last_readback_opener"] = op_hi
            if cl_hi:
                self.state["last_readback_closer"] = cl_hi
        self.actions = [action for action in self.actions if action["type"] not in ("show_draft", "disambiguate")]
        self.say(spoken_reply, {"type": "show_draft", "draft": self.draft}, expect_reply=True)
        if result["candidates"]:
            self.clarify([h for h in self.households if h["id"] in ids], "draft")
            if self.fresh_narration:
                self.actions = [action for action in self.actions if action["type"] != "show_draft"]
        if self.state.get("remaining_visits") and not self.draft["missing"]:
            upcoming_entry = self.state["remaining_visits"][0]
            upcoming = ([h for h in self.households if h["id"] == upcoming_entry["household_id"]]
                        if isinstance(upcoming_entry, dict) else find_matches(upcoming_entry, self.households))
            first = next((h for h in self.households if h["id"] == result["fields"]["beneficiary_id"]), None)
            if first and len(upcoming) == 1:
                order = pair(f"Pehle {first['name']}, phir {upcoming[0]['name']}.",
                             f"पहले {first['name_hi']}, फिर {upcoming[0]['name_hi']}।")
            else:
                order = pair("Pehle yeh visit, phir agla ghar.", "पहले यह मुलाकात, फिर अगला घर।")
            self.reply = pair(
                f"{order['text']} {self.reply['text']}", f"{order['speech']} {self.reply['speech']}",
            )
        self.awaiting_confirmation = self.readback_spoken = not self.draft["missing"]
        if full_readback and not result["candidates"] and not self.draft["missing"]:
            self.note_danger_spoken()
        return self.draft

    def find_households(self, query):
        matches = find_matches(query, self.households)
        if len(matches) > 1:
            self.lookup_candidates = matches
        return {"households": [{key: value for key, value in h.items() if key != "phone_last4"} for h in matches]}

    def get_household(self, id, question=None):
        household = next((h for h in self.households if h["id"] == id), None)
        if not household:
            raise ValueError("unknown household id")
        purpose = household_question(self.transcript) or (self.state.get("pending") or {}).get("purpose") or question
        detail = routes.household_detail(id)
        lines = detail["open_claims"]
        self.state["last_household_id"] = id
        self.state.pop("pending", None)
        self.state.pop("awaiting_next_house", None)
        action = {"type": "show_household", **detail}
        name, name_hi = household["name"], household["name_hi"]
        reply = pair(f"{name} ka ghar khol diya.", f"{name_hi} का घर खोल दिया।")
        if purpose == "month":
            month = register_month(household)
            if month is None:
                reply = pair(f"{name} ka mahina register mein darj nahi hai.",
                             f"{name_hi} का महीना रजिस्टर में दर्ज नहीं है।")
            else:
                count = number(month)
                reply = pair(f"{name} ka {count['text']} mahina chal raha hai.",
                             f"{name_hi} का {count['speech']} महीना चल रहा है।")
        elif purpose == "followup":
            if any(line["code"] == "FP_REFERRAL" and line["status"] == "pending_followup" for line in lines):
                reply = pair(f"{name} ka follow-up baaki hai.", f"{name_hi} का फ़ॉलो-अप बाकी है।")
            else:
                reply = pair(f"{name} ka koi referral follow-up baaki nahi dikh raha.",
                             f"{name_hi} का कोई रेफ़रल फ़ॉलो-अप बाकी नहीं दिख रहा।")
        if purpose not in ("month", "followup"):
            # Opening a house by voice sounds the same as opening it by tap, and her next words are about it.
            reply = recap_line(detail)
            self.state["open_house"] = id
            self.recapped = True
        self.say(reply, action)
        detail["household"] = {key: value for key, value in household.items() if key != "phone_last4"}
        return detail

    def upsert_draft(self, fields):
        fields = fields.copy()
        queue = fields.pop("remaining_visits", None)
        if not fields:
            raise ValueError("visit fields are required")
        revised = {**(self.draft["fields"] if self.draft else EMPTY_FIELDS), **fields}
        pending = self.state.get("pending") or {}
        narration = split_visits(self.transcript, self.households)[0] if queue else self.transcript
        _, _, query = identity_query(narration)
        candidates = find_matches(query, self.households)
        selected = next((h for h in self.households if h["id"] == fields.get("beneficiary_id")), None)
        if self.guard_draft_identity(candidates or ([selected] if selected else [])):
            return {"draft": self.draft, "awaiting_prior_visit_confirmation": bool(self.state.get("switch_visit"))}
        if (self.draft and self.draft["fields"]["beneficiary_id"] is not None
                and "beneficiary_id" in fields and fields["beneficiary_id"] is None and not candidates):
            raise ValueError("a resolved beneficiary needs an explicit named correction or a new visit")
        if pending.get("purpose") == "draft":
            pool = [h for h in self.households if h["id"] in pending["ids"]]
            candidates = find_matches(self.transcript, pool, in_candidates=True) or pool
        elif len(candidates) > 1 and revised["visit_type"] == "ANC":
            tokens = lex.tokenize(narration)
            if any(lex.normalize_token(unit) in MONTH_UNITS and parse_number(tokens[i - 1], allow_ordinal=True)
                   for i, unit in enumerate(tokens) if i):
                candidates = [h for h in candidates if h["category"] == "pregnant"] or candidates
        if revised["beneficiary_id"] is not None and not any(
            h["id"] == revised["beneficiary_id"] for h in self.households
        ):
            raise ValueError("unknown beneficiary_id")
        if len(candidates) > 1:
            revised["beneficiary_id"] = revised["beneficiary_name"] = None
        elif len(candidates) == 1:
            revised["beneficiary_id"] = candidates[0]["id"]
            revised["beneficiary_name"] = candidates[0]["name"]
        else:
            revised["beneficiary_name"] = None
        household = next((h for h in self.households if h["id"] == revised["beneficiary_id"]), None)
        if household:
            if fields.get("beneficiary_name") and fields["beneficiary_name"] not in (household["name"], household["name_hi"]):
                raise ValueError("beneficiary_name does not match the household")
            revised["beneficiary_name"] = household["name"]
            if household["category"] == "pregnant" and revised["visit_type"] in (None, "ANC"):
                spoken_month, _ = _quantity(lex.tokenize(narration), MONTH_UNITS, 1, 9)
                if spoken_month is not None:
                    revised.update(visit_type="ANC", pregnancy_month=spoken_month)
            if revised["visit_type"] in ("HBNC", "IMMUNISATION"):
                tokens = lex.tokenize(narration)
                days, days_said = _quantity(tokens, DAY_UNITS, 0, 366)
                spoken = spoken_child_days(tokens, days, days_said)
                if spoken is not None:
                    revised["child_age_days"] = spoken
            fill_register_ages(revised, household)
        for key in ("symptoms", "services_given"):
            revised[key] = list(dict.fromkeys(revised[key]))
        # Measured values come from the words spoken, never from the model.
        revised = merge_readings(revised, narration)
        if queue is not None:
            self.state["remaining_visits"] = queue
        metadata = [{key: h[key] for key in ("id", "name", "name_hi", "category")} for h in candidates]
        return {"draft": self.stage_draft(routes.prepare_draft(
            revised, self.households, candidates=metadata if len(metadata) > 1 else [], source="llm",
        ))}

    def confirm_draft(self, force=False):
        if (not self.authorized or not self.draft
                or self.draft_dirty or self.draft["missing"] or self.state.get("new_household")):
            raise ValueError("a completed, previously read-back draft and explicit assent are required")
        if force:
            duplicate = self.state.get("duplicate")
            if (not isinstance(duplicate, dict) or duplicate["draft_id"] != self.draft["draft_id"]
                    or duplicate_choice(self.transcript) != "new"):
                raise ValueError("force requires an explicit new-visit choice for the duplicate")
            self.write = ("confirm", True)
            return {"accepted": True}
        replied_at = self.state.get("reply_sent_at")
        bare = len([word for word in lex.tokenize(self.transcript) if word != "|"]) == 1
        too_soon = (bare and not self.state.get("confirm_prompted")
                    and replied_at is not None and time.time() - replied_at < 1.0)
        if not has_recent_readback(self.draft, self.state,
                                   explicit=explicit_save(self.transcript, household_name_tokens(self.households))):
            self.review_draft()
            return {"accepted": False, "reason": "fresh_readback_required"}
        if too_soon:  # a lone "haan" may have been said over the readback; ask once, don't repeat it all
            self.state["confirm_prompted"] = True
            self.say(pair("Likh doon?", "लिख दूँ?"), expect_reply=True)
            self.awaiting_confirmation = self.readback_spoken = True
            return {"accepted": False, "reason": "confirm_again"}
        self.state.pop("confirm_prompted", None)
        self.write = ("confirm", force)
        return {"accepted": True}

    def navigate(self, to):
        self.navigated = True
        self.state.pop("open_house", None)
        self.state.pop("awaiting_next_house", None)
        if to == "home":
            self.say(pair("Home screen par aa gayi.", "होम स्क्रीन पर आ गई।"), {"type": "show_today", "today": routes.today()})
        elif to == "anm":
            # This voice is the ASHA's: the approvals screen is the supervisor's, so she gets her own hisaab.
            summary = routes.hisaab()
            waiting = len({line["visit_id"] for line in summary["lines"] if line["status"] == "awaiting_anm"})
            count = number(waiting)
            reply = pair("Supervisor ki manzoori ke liye abhi kuch baaki nahi.", "सुपरवाइज़र की मंज़ूरी के लिए अभी कुछ बाकी नहीं।")
            if waiting:
                one = waiting == 1
                reply = pair(f"Supervisor ki manzoori ke liye {count['text']} visit baaki {'hai' if one else 'hain'}.",
                             f"सुपरवाइज़र की मंज़ूरी के लिए {count['speech']} {'मुलाकात बाकी है' if one else 'मुलाकातें बाकी हैं'}।")
            self.say(reply, {"type": "show_hisaab", "hisaab": summary, "focus": "approvals"})
        else:
            reply = (pair("Settings khol rahi hoon.", "सेटिंग्स खोल रही हूँ।") if to == "settings"
                     else pair("Peeche ja rahi hoon.", "पीछे जा रही हूँ।"))
            self.say(reply, {"type": "navigate", "to": to})
        return {"opened": to}

    def get_today(self, period=None):
        schedule, reply = schedule_reply(self.transcript, period)
        self.state.pop("awaiting_next_house", None)
        self.say(reply, {"type": "show_today", "today": schedule})
        pending_items = [item for item in schedule["items"] if not item.get("done_today")]
        vaccine_items = [item for item in schedule["items"] if item.get("kind") == "IMMUNISATION"]
        return {
            "date": schedule["date"],
            "progress": schedule.get("progress"),
            "total_count": len(schedule["items"]),
            "pending_count": len(pending_items),
            "vaccine_count": len(vaccine_items),
            "items": [
                {
                    "name": item["name"],
                    "name_hi": item["name_hi"],
                    "urgency": item.get("urgency"),
                    "kind": item.get("kind"),
                    "reason": item.get("reason_text"),
                    "reason_hi": item.get("reason_speech"),
                    "why": item.get("why_text"),
                    "why_hi": item.get("why_speech"),
                    "rupees_at_stake": item.get("rupees_at_stake"),
                    "done_today": item.get("done_today"),
                }
                for item in schedule["items"][:10]
            ],
        }

    def get_hisaab(self, month=None):
        summary = routes.hisaab(month)
        self.state.pop("awaiting_next_house", None)
        matches = lookup_matches(self.transcript, self.households) if self.transcript else []
        matched = matches[0] if len(matches) == 1 else None
        reply = render_hisaab_reply(summary, self.transcript, self.households, matched_household=matched)
        self.say(reply, {"type": "show_hisaab", "hisaab": summary})
        pending = summary.get("pending_followup") or []
        by_household: dict[str, dict] = {}
        for item in pending:
            key = item["name"]
            entry = by_household.setdefault(key, {"name": item["name"], "name_hi": item["name_hi"], "amount": 0})
            entry["amount"] += item["amount"]
        top_stuck = max(by_household.values(), key=lambda x: x["amount"], default=None)
        return {
            "month": summary["month"],
            "earned": summary["earned"],
            "approved": summary["approved"],
            "awaiting_anm": summary["awaiting_anm"],
            "pending_followup_total": summary["pending_followup_total"],
            "stuck_count": len(pending),
            "routine_monthly": summary["routine_monthly"],
            "top_stuck": top_stuck,
            "stuck_items": [
                {
                    "name": item["name"],
                    "name_hi": item["name_hi"],
                    "amount": item["amount"],
                    "condition": item.get("condition"),
                    "condition_hi": item.get("condition_hi"),
                    "reason": item.get("reason_text"),
                    "reason_hi": item.get("reason_speech"),
                    "due_date": item.get("due_date"),
                }
                for item in pending[:8]
            ],
        }

    def resume_draft_after_query(self):
        if not self.draft or self.draft_dirty or not any(
            action["type"] in {"show_hisaab", "show_today", "show_household"} for action in self.actions
        ):
            return
        fields = self.draft["fields"]
        household = next((h for h in self.households if h["id"] == fields["beneficiary_id"]), None)
        name, name_hi = (household["name"], household["name_hi"]) if household else ("is ghar", "इस घर")
        answer = self.reply
        intro = pair(f"{answer['text']} Ab {name} ki visit.", f"{answer['speech']} अब {name_hi} की मुलाकात।")
        self.actions.append({"type": "show_draft", "draft": self.draft})
        if waiting := self.state.get("switch_visit"):
            self.ask_to_switch_visit(waiting)
        elif self.draft["candidates"]:
            ids = {h["id"] for h in self.draft["candidates"]}
            self.clarify([h for h in self.households if h["id"] in ids], "draft")
        elif not self.draft["missing"]:
            self.review_draft(introduction=intro)
            return
        else:
            question = self.draft["question"] or pair("Wahan kya hua?", "वहाँ क्या हुआ?")
            self.say(question, expect_reply=True)
        self.reply = pair(f"{intro['text']} {self.reply['text']}", f"{intro['speech']} {self.reply['speech']}")

    def add_household(self, fields):
        fields = {key: value.strip() if isinstance(value, str) else value for key, value in fields.items()}
        if not re.fullmatch(r"[^\W\d_]+(?:[ .'-][^\W\d_]+)*", fields["name"]):
            raise ValueError("invalid household name")
        if re.search(r"[\u0900-\u097f]", fields["name"]) or not re.fullmatch(r"[\u0900-\u097f\s]+", fields["name_hi"]):
            raise ValueError("provide a Roman name and its Devanagari spelling")
        if not (fields.get("husband_name") or fields.get("father_name")):
            raise ValueError("husband_name or father_name is required")
        if ("pregnancy_month" in fields) != (fields["category"] == "pregnant"):
            raise ValueError("pregnancy_month is required for pregnant households only")
        if ("child_age_days" in fields) != (fields["category"] in ("child", "newborn")):
            raise ValueError("child_age_days is required for child or newborn households only")
        routes.HouseholdInput.model_validate({key: value for key, value in fields.items() if key != "child_age_days"})
        self.state["new_household"] = fields
        self.state.pop("awaiting_next_house", None)
        name, name_hi = fields["name"], fields["name_hi"]
        text, speech = [name], [name_hi]
        if husband := fields.get("husband_name"):
            text.append(f"{husband} ki patni")
            speech.append(f"{hi_name(husband)} की पत्नी")
        if father := fields.get("father_name"):
            text.append(f"Pita {father}")
            speech.append(f"पिता {hi_name(father)}")
        for key in ("tola", "landmark"):
            if place := fields.get(key):
                text.append(place)
                speech.append(hi_name(place))
        for key, text_unit, speech_unit in (("pregnancy_month", "mahine pregnant", "महीने की गर्भवती"),
                                           ("child_age_days", "ka bachcha", "का बच्चा"),
                                           ("age", "saal", "साल")):
            if key in fields:
                count = pair(*child_age(fields[key])) if key == "child_age_days" else number(fields[key])
                text.append(f"{count['text']} {text_unit}")
                speech.append(f"{count['speech']} {speech_unit}")
        self.say(pair(f"{', '.join(text)}. Naya ghar jod doon?", f"{', '.join(speech)}। नया घर जोड़ दूँ?"), expect_reply=True)
        return {"pending_confirmation": True}

    def cancel_draft(self):
        household = next((h for h in self.households if self.draft and
                          h["id"] == self.draft["fields"]["beneficiary_id"]), None)
        for key in (*DRAFT_STATE_KEYS, "remaining_visits", "new_household", "awaiting_next_house"):
            self.state.pop(key, None)
        reply = pair("Theek hai, hata diya.", "ठीक है, हटा दिया।")
        if self.draft:
            self.state["awaiting_next_house"] = True
            reply = pair("Theek hai, hata diya. Agla ghar kaunsa hai?", "ठीक है, हटा दिया। अगला घर कौन सा है?")
            if household:
                name, name_hi = household["name"].split()[0], household["name_hi"].split()[0]
                reply = pair(f"Theek hai, {name} ki visit hata di. Agla ghar kaunsa hai?",
                             f"ठीक है, {name_hi} की मुलाकात हटा दी। अगला घर कौन सा है?")
        self.draft = None
        self.draft_dirty = False
        self.say(reply, {"type": "cancelled"})
        return {"cancelled": True}

    def dispatch(self, name, args):
        declaration = next((item for item in TOOLS if item["name"] == name), None)
        if not declaration:
            return {"error": "unknown tool"}
        try:
            validate(args, declaration["parameters"], name)
            if self.write:
                raise ValueError("the save is already scheduled for this turn")
            if name == "cancel_draft" and not self.cancel_authorized:
                raise ValueError("cancelling requires an explicit request to discard the draft")
            if name == "get_household":
                pending = self.state.get("pending") or {}
                pool = [h for h in self.households if h["id"] in pending["ids"]] if "ids" in pending else self.households
                purpose = pending.get("purpose") or household_question(self.transcript) or args.get("question")
                matches = lookup_matches(self.transcript, pool, in_candidates=bool(pending), purpose=purpose)
                if len(matches) > 1 or pending.get("ids") and not matches:
                    return {"households": self.clarify(matches or pool, purpose or "household"),
                            "error": "household identity is ambiguous"}
                if matches and matches[0]["id"] != args["id"]:
                    raise ValueError("household id does not match the user's description")
            result = getattr(self, name)(**args)
            if isinstance(result, dict) and "error" not in result:
                self.tool_results.append({"tool": name, "result": result})
            return result
        except (ValueError, HTTPException) as exc:
            return {"error": str(exc)}


def persist_draft(db, turn):
    draft = turn.draft
    db.execute(
        """
        INSERT INTO drafts (draft_id, transcript, fields, candidates, missing, low_confidence, source, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(draft_id) DO UPDATE SET fields = excluded.fields, candidates = excluded.candidates,
        missing = excluded.missing, low_confidence = excluded.low_confidence, source = excluded.source
        """,
        (draft["draft_id"], draft["transcript"], *routes.draft_values(draft), datetime.now().isoformat()),
    )


def schedule_reply(transcript, period):
    tokens = lex.tokenize(transcript)
    schedule = routes.today()
    if period == "vaccines_this_week" or lex.contains(tokens, "kitne teeke|kitne tike|kitna teeka|कितने टीके|कितना टीका"):
        end = (date.today() + timedelta(days=7)).isoformat()
        count = number(sum(item["kind"] == "IMMUNISATION" and item["due_by"] <= end
                           for item in schedule["items"]))
        return schedule, pair(f"Is hafte {count['text']} teeke baaki hain.",
                              f"इस हफ़्ते {count['speech']} टीके बाकी हैं।")
    if period != "tomorrow" and not lex.contains(tokens, "kal|tomorrow|कल"):
        remaining = schedule["items"][3:]
        if not remaining:
            return schedule, schedule
        # /api/today retains the full screen text and already speaks only the first three visits.
        tail = " ".join(f"{item['name']}. {item['reason_text']}" for item in remaining)
        return schedule, pair(
            schedule["text"].removesuffix(f" {tail}") + " Baaki list screen par hai.",
            schedule["speech"] + " बाकी सूची स्क्रीन पर है।",
        )
    tomorrow = date.today() + timedelta(days=1)
    items = [item for item in schedule["items"] if item["priority"] == "red"
             or (item["due_by"] <= tomorrow.isoformat() and not item["done_today"])]
    text = ", ".join(item["name"] for item in items[:3]) or "koi visit due nahi hai"
    speech = ", ".join(item["name_hi"] for item in items[:3]) or "कोई मुलाकात बाकी नहीं है"
    reply = pair(f"Kal ki list mein {text}.", f"कल की सूची में {speech}।")
    return {"date": tomorrow.isoformat(), "items": items, "progress": {"done": 0, "total": len(items)}, **reply}, reply
