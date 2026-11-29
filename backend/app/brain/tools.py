import re
from collections import Counter
from datetime import date, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException

from app import routes
from app.nlu import lexicon as lex
from app.nlu.extract import VISIT_TYPES, _CATEGORY_VISIT, _beneficiary, _household_age, _name_token, _quantity, apply_correction
from app.nlu.numbers import MONTH_UNITS, number_words_hi, number_words_roman, parse_number


CATEGORIES = {
    "pregnant": ("pregnant", "गर्भवती", "pregnancy|pregnant|garbhvati|गर्भवती|गर्भ"),
    "newborn": ("navjaat", "नवजात", "newborn|navjaat|नवजात"),
    "child": ("bachche wali", "बच्चे वाली", "child|bachche wali|bachcha wali|बच्चे वाली|बच्चे वालीं"),
    "eligible_couple": ("parivar niyojan", "परिवार नियोजन", "eligible couple|parivar niyojan|परिवार नियोजन"),
}
IDENTITY = ("husband_name", "father_name", "tola", "landmark")
PLACE_WORDS_HI = {
    "uttar": "उत्तर", "dakshin": "दक्षिण", "purab": "पूरब", "paschim": "पश्चिम",
    "mandir": "मंदिर", "tola": "टोला",
}
EMPTY_FIELDS = {
    "beneficiary_id": None, "beneficiary_name": None, "visit_type": None, "pregnancy_month": None,
    "child_age_days": None, "symptoms": [], "services_given": [], "referral_made": False,
}
DRAFT_STATE_KEYS = ("draft_id", "pending", "duplicate", "switch_visit", "correcting_identity",
                    "draft_utterances", "resume_after_confirmation")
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
    tool("get_hisaab", "Read exact sample earnings and pending claims. Optional month is YYYY-MM.",
         {"month": {"type": "string"}}),
    tool("add_household", "Prepare a new household for verbal confirmation. Include both scripts for the name.",
         {"fields": object_schema(HOUSE_SCHEMA, "name", "name_hi", "category")}, "fields"),
    tool("cancel_draft", "Discard the active draft after an explicit request to discard it.", {}),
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
        fields["pregnancy_month"] = household["pregnancy_month"]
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
    text, speech = "Kaun sa ghar?", "कौन सा घर?"
    if len({words(name) for name in first_names}) == 1:
        text = f"Kaun si {first_names[0]}?"
        speech = f"कौन सी {candidates[0]['name_hi'].split()[0]}?"

    relatives = [h.get("husband_name") or h.get("father_name") or "" for h in candidates]
    relative_counts = Counter(words(name) for name in relatives)
    tola_counts = Counter(words(h.get("tola") or "") for h in candidates)
    options = []
    for h, relative in zip(candidates, relatives, strict=True):
        if relative and relative_counts[words(relative)] == 1:
            options.append(pair(f"{relative} ji wali", f"{hi_name(relative)} जी वाली"))
        elif relative and (tola := h.get("tola")) and tola_counts[words(tola)] == 1:
            options.append(pair(f"{tola} wali", f"{hi_name(tola)} वाली"))
        else:
            return pair(f"{text} Screen par sahi ghar chuniye.", f"{speech} स्क्रीन पर सही घर चुनिए।")

    separator = ", " if len(options) > 2 else " "
    roman = ", ".join(option["text"] for option in options[:-1])
    hindi = ", ".join(option["speech"] for option in options[:-1])
    return pair(f"{text} {roman}{separator}ya {options[-1]['text']}?",
                f"{speech} {hindi}{separator}या {options[-1]['speech']}?")


def household_question(transcript):
    if lex.contains(lex.tokenize(transcript), "kaun sa mahina|kaunsa mahina|kitne mahine|kaunse mahine|कौन सा महीना|कौनसा महीना|कितने महीने"):
        return "month"
    if lex.contains(lex.tokenize(transcript), "follow up hua|follow-up hua|follow up baaki|फॉलो अप हुआ|फ़ॉलो अप हुआ|फॉलोअप हुआ"):
        return "followup"
    return None


def lookup_matches(transcript, households, *, in_candidates=False, purpose=None):
    matches = find_matches(transcript, households, in_candidates=in_candidates)
    if len(matches) > 1 and (purpose == "month" or household_question(transcript) == "month"):
        return [h for h in matches if h["category"] == "pregnant"] or matches
    return matches


def split_visits(transcript, households):
    parts = re.split(r"\s+(?:aur phir|phir|फिर|और फिर)\s+|[।;]\s*", transcript, flags=re.I)
    if len(parts) == 1:
        parts = re.split(r"\s+(?:aur|और)\s+", transcript, maxsplit=1, flags=re.I)
    groups = [{h["id"] for h in find_matches(part, households)} for part in parts]
    if len(parts) > 1 and all(groups) and sum(map(len, groups)) == len(set().union(*groups)):
        return parts
    return [transcript]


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
        self.write = None
        self.actions = []
        self.reply = None
        self.lookup_candidates = []
        self.expect_reply = False

    def say(self, reply, action=None, *, expect_reply=False):
        self.reply = pair(reply["text"], reply["speech"])
        self.expect_reply = expect_reply
        self.awaiting_confirmation = False
        if action:
            self.actions.append(action)

    def clarify(self, matches, purpose):
        candidates = matches
        question = disambiguation(candidates)
        self.state["pending"] = {"purpose": purpose, "ids": [h["id"] for h in matches]}
        self.say(question, {"type": "disambiguate", "candidates": candidates, "question": question}, expect_reply=True)
        return candidates

    def ask_to_switch_visit(self, narration):
        self.state["switch_visit"] = narration
        household = next(h for h in self.households if h["id"] == self.draft["fields"]["beneficiary_id"])
        name, name_hi = household["name"].split()[0], household["name_hi"].split()[0]
        self.say(pair(f"{name} ki visit abhi save nahi hui. Pehle use save karoon?",
                      f"{name_hi} की मुलाकात अभी दर्ज नहीं हुई। पहले उसे दर्ज करूँ?"), expect_reply=True)
        self.awaiting_confirmation = not self.draft["missing"]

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

    def stage_draft(self, result):
        narrated = (self.state.get("draft_utterances") or [self.draft["transcript"]]) if self.draft else []
        self.draft = routes.draft_details(
            {"draft_id": self.draft["draft_id"] if self.draft else uuid4().hex,
             "transcript": self.draft["transcript"] if self.draft else self.transcript, **result},
            self.households,
        )
        self.draft_dirty = True
        self.state["draft_utterances"] = [*narrated, self.transcript][-12:]
        self.state["draft_id"] = self.draft["draft_id"]
        self.state.pop("duplicate", None)
        self.state.pop("pending", None)
        if result["candidates"]:
            ids = {h["id"] for h in result["candidates"]}
            question = disambiguation([h for h in self.households if h["id"] in ids])
            self.draft["question"] = question
        self.actions = [action for action in self.actions if action["type"] not in ("show_draft", "disambiguate")]
        self.say(self.draft["question"] or self.draft["readback"],
                 {"type": "show_draft", "draft": self.draft}, expect_reply=True)
        if result["candidates"]:
            self.clarify([h for h in self.households if h["id"] in ids], "draft")
            if self.fresh_narration:
                self.actions = [action for action in self.actions if action["type"] != "show_draft"]
        if self.state.get("remaining_visits") and not self.draft["missing"]:
            upcoming = find_matches(self.state["remaining_visits"][0], self.households)
            first = next((h for h in self.households if h["id"] == result["fields"]["beneficiary_id"]), None)
            if first and len(upcoming) == 1:
                order = pair(f"Pehle {first['name']}, phir {upcoming[0]['name']}.",
                             f"पहले {first['name_hi']}, फिर {upcoming[0]['name_hi']}।")
            else:
                order = pair("Pehle yeh visit, phir agla ghar.", "पहले यह मुलाकात, फिर अगला घर।")
            self.reply = pair(
                f"{order['text']} {self.reply['text']}", f"{order['speech']} {self.reply['speech']}",
            )
        self.awaiting_confirmation = not self.draft["missing"]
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
        purpose = (self.state.get("pending") or {}).get("purpose") or household_question(self.transcript) or question
        detail = routes.household_detail(id)
        lines = detail["open_claims"]
        self.state.pop("pending", None)
        action = {"type": "show_household", **detail}
        name, name_hi = household["name"], household["name_hi"]
        reply = pair(f"Didi, {name} ka ghar khol diya.", f"दीदी, {name_hi} का घर खोल दिया।")
        if purpose == "month":
            month = household["pregnancy_month"]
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
            fill_register_ages(revised, household)
        for key in ("symptoms", "services_given"):
            revised[key] = list(dict.fromkeys(revised[key]))
        if queue is not None:
            self.state["remaining_visits"] = queue
        metadata = [{key: h[key] for key in ("id", "name", "name_hi", "category")} for h in candidates]
        return {"draft": self.stage_draft(routes.prepare_draft(
            revised, self.households, candidates=metadata if len(metadata) > 1 else [], source="llm",
        ))}

    def confirm_draft(self, force=False):
        if (not self.authorized or not self.state.get("confirm_offered") or not self.draft
                or self.draft_dirty or self.draft["missing"] or self.state.get("new_household")):
            raise ValueError("a completed, previously read-back draft and explicit assent are required")
        if force and not self.state.get("duplicate"):
            raise ValueError("force requires explicit assent to a duplicate prompt")
        self.write = ("confirm", force)
        return {"accepted": True}

    def get_today(self, period=None):
        schedule, reply = schedule_reply(self.transcript, period)
        self.say(reply, {"type": "show_today", "today": schedule})
        return schedule

    def get_hisaab(self, month=None):
        summary = routes.hisaab(month)
        self.say(summary, {"type": "show_hisaab", "hisaab": summary})
        return {key: value for key, value in summary.items() if key not in ("lines", "pending_followup")}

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
                                           ("child_age_days", "din ka bachcha", "दिन का बच्चा"),
                                           ("age", "saal", "साल")):
            if key in fields:
                count = number(fields[key])
                text.append(f"{count['text']} {text_unit}")
                speech.append(f"{count['speech']} {speech_unit}")
        self.say(pair(f"Didi, {', '.join(text)}. Naya ghar jod doon?",
                      f"दीदी, {', '.join(speech)}। नया घर जोड़ दूँ?"), expect_reply=True)
        return {"pending_confirmation": True}

    def cancel_draft(self):
        for key in (*DRAFT_STATE_KEYS, "remaining_visits", "new_household"):
            self.state.pop(key, None)
        self.draft = None
        self.draft_dirty = False
        self.say(pair("Theek hai didi, draft hata diya.", "ठीक है दीदी, मसौदा हटा दिया।"), {"type": "cancelled"})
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
            return getattr(self, name)(**args)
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
        return schedule, pair(f"Didi, is hafte {count['text']} teeke baaki hain.",
                              f"दीदी, इस हफ़्ते {count['speech']} टीके बाकी हैं।")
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
    reply = pair(f"Didi, kal ki list mein {text}.", f"दीदी, कल की सूची में {speech}।")
    return {"date": tomorrow.isoformat(), "items": items, "progress": {"done": 0, "total": len(items)}, **reply}, reply
