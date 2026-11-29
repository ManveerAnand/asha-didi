import os
import re
from calendar import monthrange
from datetime import date

from app.nlu import lexicon as lex
from app.nlu.extract import _CATEGORY_VISIT, _household_age, _result, apply_correction, extract
from app.nlu.intent import classify
from app.nlu.numbers import DAY_UNITS, MONTH_UNITS, parse_number
from app.nlu.speech import question_for

from .tools import (
    EMPTY_FIELDS, HOUSE_SCHEMA, find_matches, hi_name, household_question, lookup_matches, object_schema,
    pair, split_visits, validate, words,
)


ASK = pair("Didi, visit ya ghar ke baare mein thoda aur bataiye.", "दीदी, मुलाकात या घर के बारे में थोड़ा और बताइए।")
ASK_SAVE = pair("Didi, save kar doon? Haan boliye, ya batayein kya badalna hai.",
                "दीदी, दर्ज कर दूँ? हाँ बोलिए, या बताइए क्या बदलना है।")
CANCEL = "cancel|cancel draft|draft hata do|visit hata do|mat jodo|save mat karo|कैंसल|रद्द करो|मसौदा हटा दो|दर्ज मत करो"
ADD = (
    r"^\s*(?:didi[ ,]+|दीदी[ ,]+)?"
    r"(?:naya ghar jodo|naya ghar add karo|ghar jodo|add household|नया घर जोड़(?:ो| दीजिए)|घर जोड़ो)\s*[:,-]?\s*(.*)"
)
NEGATION = "|".join(map(re.escape, sorted(lex.NEGATIONS)))
NEGATION_SEPARATOR = r"[\s,;.!?।॥]"
REPEATED_NEGATION = re.compile(
    rf"^\s*(?:(?:{NEGATION}){NEGATION_SEPARATOR}+)+(?=(?:{NEGATION})(?:{NEGATION_SEPARATOR}|$))", re.I,
)
RELATION = re.compile(
    r"^(?P<names>.+?)\s+(?:(?:ji|जी)\s+)?"
    r"(?P<relation>ki\s+patni|की\s+पत्नी|ki\s+beti|की\s+बेटी|ka\s+beta|का\s+बेटा)(?=$|[\s,;।.])",
    re.I,
)
AGE_PHRASE = re.compile(
    r"(?P<amount>[^\s,;।.]+)\s+(?P<unit>[^\s,;।.]+)\s+"
    r"(?:(?P<pregnant>pregnant|garbh(?:v|w)ati|गर्भवती)|"
    r"(?:ka|ki|का|की)\s+(?:bachch?[ai]|बच्चा|बच्ची|baby))(?=$|[\s,;।.])",
    re.I,
)
TOLA = re.compile(r"(?P<place>[^\s,;।.]+)\s+(?:tola|टोला)(?=$|[\s,;।.])", re.I)
LANDMARK = re.compile(r"(?P<place>[^,;।.]+?)\s+(?:ke\s+paas|के\s+पास)(?=$|[\s,;।.])", re.I)


def command(transcript):
    tokens = tuple(token for token in lex.tokenize(transcript) if token not in ("|", "didi", "दीदी", "ji", "जी"))
    if lex.contains(tokens, CANCEL):
        return "cancel"
    if " ".join(tokens) in {
        "sab sahi hai", "sab theek hai", "sab thik hai", "save kar do", "save kar dijiye", "kar do save",
        "darj kar do", "likh lo", "jod do", "haan save kar do", "haan jod do", "haan darj karo",
        "सब सही है", "सब ठीक है", "सेव कर दो", "सेव कर दीजिए", "दर्ज कर दो", "दर्ज कर दीजिए",
        "लिख लो", "जोड़ दो", "हाँ सेव कर दो", "हाँ जोड़ दो", "हाँ दर्ज करो",
    }:
        return "yes"
    return classify(transcript)


def rule_extract(transcript, households):
    if not os.getenv("GEMINI_API_KEY", "").strip():
        return extract(transcript, households)
    # An LLM failure must never invoke the legacy one-shot Gemini request.
    result = apply_correction(EMPTY_FIELDS, transcript, households)
    fields = result["fields"]
    household = next((h for h in households if h["id"] == fields["beneficiary_id"]), None)
    if household and fields["visit_type"] is None:
        fields["visit_type"] = _CATEGORY_VISIT.get(household["category"])
    return complete_fields(fields, household, result)


def complete_fields(fields, household, result):
    if household:
        if fields["visit_type"] == "ANC" and fields["pregnancy_month"] is None:
            fields["pregnancy_month"] = household["pregnancy_month"]
        if fields["visit_type"] in ("HBNC", "IMMUNISATION") and fields["child_age_days"] is None:
            fields["child_age_days"] = _household_age(household)
    return _result(fields, result["candidates"], bool(result["low_confidence"]))


def correct_spoken_draft(fields, transcript, households):
    # Keep one initial negation for NLU and leave negations inside the actual correction intact.
    return apply_correction(fields, REPEATED_NEGATION.sub("", transcript), households)


def roman_name(name):
    if re.search(r"[\u0900-\u097f]", name):
        name = " ".join(words(re.sub(r"([क-ह])ं", r"\1न्", name)))
    return name.title()


def parse_household(text):
    relation = RELATION.match(text)
    if not relation:
        return None
    names = re.split(r"[,;।]", relation["names"], maxsplit=1)
    if len(names) == 1:
        names = names[0].rsplit(maxsplit=1)
    if len(names) != 2 or not all(part.strip() for part in names):
        return None
    name, relative = (part.strip() for part in names)
    relative_key = "husband_name" if relation["relation"].casefold().split()[-1] in ("patni", "पत्नी") else "father_name"
    result = {
        "name": roman_name(name), "name_hi": hi_name(name), relative_key: roman_name(relative),
        "category": "eligible_couple",
    }
    tail = text[relation.end():].strip(" ,;।.")
    age = AGE_PHRASE.search(tail)
    if age:
        unit = lex.normalize_token(age["unit"])
        value = parse_number(age["amount"], allow_ordinal=bool(age["pregnant"]))
        if value is None:
            return None
        if age["pregnant"] and unit in MONTH_UNITS:
            result.update(category="pregnant", pregnancy_month=value)
        elif not age["pregnant"] and unit in DAY_UNITS:
            result.update(category="child", child_age_days=value)
        elif not age["pregnant"] and unit in MONTH_UNITS and 0 <= value <= 33:
            today = date.today()
            year, month = divmod(today.year * 12 + today.month - 1 - value, 12)
            birth = date(year, month + 1, min(today.day, monthrange(year, month + 1)[1]))
            result.update(category="child", child_age_days=(today - birth).days)
        else:
            return None
        tail = tail[:age.start()] + " " + tail[age.end():]
    elif lex.contains(lex.tokenize(tail), lex.PREGNANCY):
        result["category"] = "pregnant"
    tola = TOLA.search(tail)
    if tola:
        result["tola"] = f"{roman_name(tola['place'])} tola"
        tail = tail[:tola.start()] + " " + tail[tola.end():]
    landmark = LANDMARK.search(tail.strip(" ,;।."))
    if landmark:
        place = re.sub(r"^(?:aur|और)\s+", "", landmark["place"].strip(), flags=re.I)
        result["landmark"] = f"{roman_name(place)} ke paas"
    return result


def pending_turn(turn, intent):
    if intent == "cancel":
        turn.cancel_draft()
        return True
    if turn.state.get("new_household"):
        if intent == "yes":
            turn.write = ("add", turn.state.pop("new_household"))
            return True
        if intent == "no":
            turn.cancel_draft()
            return True
    if intent == "yes" and turn.state.get("duplicate") and turn.state.get("confirm_offered"):
        turn.confirm_draft(force=True)
        return True
    pending = turn.state.get("pending")
    if pending and intent in ("unknown", "log_visit", "yes", "no"):
        pool = [h for h in turn.households if h["id"] in pending["ids"]]
        matches = find_matches(turn.transcript, pool, in_candidates=True)
        if len(matches) != 1:
            return False
        household = matches[0]
        if pending["purpose"] == "draft" and turn.draft:
            fields = turn.draft["fields"]
            result = correct_spoken_draft(fields, turn.transcript, [household])
            result["fields"].update(beneficiary_id=household["id"], beneficiary_name=household["name"])
            if not result["fields"]["visit_type"]:
                result["fields"]["visit_type"] = rule_extract(household["name"], [household])["fields"]["visit_type"]
            turn.stage_draft(complete_fields(result["fields"], household, result))
        else:
            turn.get_household(household["id"])
        return True
    return False


def rules_turn(turn):
    intent = command(turn.transcript)
    if pending_turn(turn, intent):
        return
    add = re.match(ADD, turn.transcript, re.I)
    if add:
        fields = parse_household(add[1])
        try:
            validate(fields, object_schema(HOUSE_SCHEMA, "name", "name_hi", "category"), "fields")
            turn.add_household(fields)
        except ValueError:
            turn.say(pair("Didi, naye ghar ka naam aur pehchaan bataiye.",
                          "दीदी, नए घर का नाम और पहचान बताइए।"), expect_reply=True)
        return
    if intent == "hisaab":
        month = re.search(r"\b[0-9]{4}-(?:0[1-9]|1[0-2])\b", turn.transcript)
        turn.get_hisaab(month[0] if month else None)
        return
    tokens = lex.tokenize(turn.transcript)
    if intent == "today_list" or lex.contains(tokens, "kitne teeke|kitne tike|kitna teeka|कितने टीके|कितना टीका"):
        turn.get_today()
        return
    purpose = household_question(turn.transcript)
    if purpose:
        matches = lookup_matches(turn.transcript, turn.households)
        if len(matches) > 1:
            turn.clarify(matches, purpose)
        elif matches:
            turn.get_household(matches[0]["id"])
        else:
            turn.say(question_for(["beneficiary"], []), expect_reply=True)
        return
    pending = turn.state.get("pending")
    if pending:
        turn.clarify([h for h in turn.households if h["id"] in pending["ids"]], pending["purpose"])
        return
    if turn.draft:
        if intent == "yes" and not turn.draft["missing"] and turn.state.get("confirm_offered"):
            turn.confirm_draft()
            return
        result = correct_spoken_draft(turn.draft["fields"], turn.transcript, turn.households)
        if result["fields"] != turn.draft["fields"] or result["candidates"]:
            turn.stage_draft(result)
        else:
            matches = find_matches(turn.transcript, turn.households) if not turn.draft["missing"] else []
            if [h["id"] for h in matches] == [turn.draft["fields"]["beneficiary_id"]]:
                turn.say(turn.draft["readback"], expect_reply=True)
                turn.awaiting_confirmation = True
                return
            reply = turn.draft["question"] or (pair("Didi, kya badalna hai?", "दीदी, क्या बदलना है?")
                                                if intent == "no" else ASK_SAVE)
            if intent == "yes" and not turn.state.get("confirm_offered") and not turn.draft["missing"]:
                reply = turn.draft["readback"]
            turn.say(reply, expect_reply=turn.state.get("last_reply") != reply)
            turn.awaiting_confirmation = not turn.draft["missing"] and intent != "no"
        return
    parts = split_visits(turn.transcript, turn.households)
    if len(parts) > 1:
        turn.state["remaining_visits"] = parts[1:]
        turn.transcript = parts[0]
    result = rule_extract(turn.transcript, turn.households)
    if intent == "log_visit" or result["fields"]["beneficiary_id"] is not None or result["candidates"]:
        turn.stage_draft(result)
    else:
        turn.say(ASK, expect_reply=turn.state.get("last_reply") != ASK)
