import os
import re
from calendar import monthrange
from datetime import date

from fastapi import HTTPException

from app.age_estimate import CHECK
from app.nlu import lexicon as lex
from app.nlu.extract import _CATEGORY_VISIT, _result, apply_correction, extract
from app.nlu.intent import classify, is_no_symptoms
from app.nlu.numbers import DAY_UNITS, MONTH_UNITS, parse_number
from app.nlu.speech import READBACK_ASK, READBACK_CLOSERS, question_for, strip_readback_closer, unclear_reply
from app.nlu.symptoms import symptoms_in

from .tools import (
    DRAFT_STATE_KEYS, EMPTY_FIELDS, HOUSE_SCHEMA, NAME_VISIT_TYPES, correct_spoken_draft, duplicate_choice,
    fill_register_ages, find_matches, hi_name,
    household_question, lookup_matches, object_schema, pair, split_visits, validate, words,
)


# Only for a turn Didi really did not understand; missing fields get their own specific question.
ASK = unclear_reply(index=0)
_MORE_TO_SAY = re.compile(
    r"\b(?:aur|abhi|baaki|baki)\s+(?:bhi\s+)?(?:bol|bata|cheez|chiz|kuch|baat|hai\s+baaki)|"
    r"\b(?:ruko|ruk\s+jao|rukiye|ek\s+minute|ek\s+min|wait|abhi\s+nahi\s+(?:likh|likho)|poora\s+suno|pura\s+suno|"
    r"suno\s+toh|i\s+have\s+more|not\s+done)\b|"
    r"(?:और|अभी|बाकी)\s+(?:भी\s+)?(?:बोल|बता|चीज़|चीज|कुछ|बात)|रुको|रुकिए|एक\s+मिनट|पूरा\s+सुनो",
    re.I,
)
_DONE_TALKING = re.compile(
    r"(?:bas|bus|itna\s+hi|bas\s+itna(?:\s+hi)?|bas\s+itna\s+hi\s+hai|ho\s+gaya|ho\s+gya|that'?s\s+all|done|"
    r"बस|इतना\s+ही|बस\s+इतना(?:\s+ही)?(?:\s+है)?|हो\s+गया)",
    re.I,
)
ASK_SAVE = pair("Likh doon? Haan boliye, ya bataiye kya badalna hai.", "लिख दूँ? हाँ बोलिए, या बताइए क्या बदलना है।")
ADD = (
    r"^\s*(?:didi[ ,]+|दीदी[ ,]+)?(?:ek\s+|एक\s+)?"
    r"(?:(?:naya|nayi|nai|new)\s+(?:ghar|entry|mahila|parivar|household|naam|beneficiary)"
    r"|(?:नया|नई|नयी)\s+(?:घर|एंट्री|महिला|परिवार|नाम))"
    r"(?:\s+(?:jodo|jod do|jodna hai|jodni hai|add karo|add karna hai|banao|banani hai|banana hai|"
    r"register karo|register karna hai|register karni hai|darj karo|likho|"
    r"जोड़ो|जोड़ दो|जोड़ दीजिए|जोड़ना है|जोड़नी है|बनाओ|बनानी है|बनाना है|दर्ज करो|रजिस्टर करो|रजिस्टर करनी है))?"
    r"\s*(?:hai|है)?\s*[:,.-]?\s*(.*)"
    r"|^\s*(?:ghar jodo|add household|घर जोड़ो)\s*[:,-]?\s*(.*)"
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
VACCINE_QUERY = "kitne teeke|kitne tike|kitna teeka|कितने टीके|कितना टीका"
PRONOUN_REF = "uska|uski|uske|usko|unka|unki|unke|unko|unhe|unhein|उसका|उसकी|उसके|उसको|उनका|उनकी|उनके|उनको|उन्हें|उन्हे|उनकर|ओकर"


def _core(transcript):
    text = re.sub(r"ए\s*एन\s*एम|\ba\.?\s*n\.?\s*m\b", "anm", transcript, flags=re.I)
    return [lex.normalize_token(word) for word in lex.tokenize(text) if word != "|"]


def nav_target(transcript):
    """The screen she asked for, only when the whole utterance is a navigation command."""
    tokens = set(_core(transcript))
    fillers = lex.normalized_set(lex.NAV_FILLERS)
    targets = {name: lex.normalized_set(words) for name, words in lex.NAV_TARGETS.items()}
    if not tokens or tokens - fillers.union(*targets.values()):
        return None
    return next((name for name, words in targets.items() if tokens & words), None)


def report_request(transcript):
    """She wants to see a house's report or last visit, not to narrate one."""
    words = lex.tokenize(transcript)
    if not lex.contains(words, lex.REPORT_CUES) or classify(transcript) in {"hisaab", "today_list", "cancel"}:
        return False
    if symptoms_in(words)[1] or any(lex.contains(words, forms) for forms in lex.SERVICES.values()):
        return False
    if re.match(ADD, transcript, re.I):
        return False
    return ("?" in transcript or lex.contains(words, lex.ASK_CUES)
            or (len(_core(transcript)) <= 5 and not lex.contains(words, lex.TOLD_VERBS)))


def has_visit_facts(transcript):
    """Symptoms, services, ages or numbers: something to record, so never answered as a plain lookup."""
    words = lex.tokenize(transcript)
    return bool(symptoms_in(words)[1] or any(lex.contains(words, forms) for forms in lex.SERVICES.values())
                or set(_core(transcript)) & (MONTH_UNITS | DAY_UNITS) or any(char.isdigit() for char in transcript))


def open_request(transcript):
    """Asking to open a house ("X ke ghar ko khol dijiye"), with no visit facts in it."""
    words = lex.tokenize(transcript)
    if not (lex.contains(words, lex.OPEN_CUES) or lex.contains(words, lex.HOUSE_SHOW)):
        return False
    if len(_core(transcript)) > 10 or re.match(ADD, transcript, re.I):
        return False
    return not (symptoms_in(words)[1] or any(lex.contains(words, forms) for forms in lex.SERVICES.values()))


def names_nobody(transcript):
    """No unrecognised word is left over, so "pichli visit" can mean the house already open."""
    return not set(_core(transcript)) - lex.normalized_set(lex.REPORT_FILLERS)


def is_work_query(transcript, intent):
    return (intent in {"hisaab", "today_list"} or household_question(transcript)
            or lex.contains(lex.tokenize(transcript), VACCINE_QUERY))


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
        fill_register_ages(fields, household)
    return _result(fields, result["candidates"], bool(result["low_confidence"]))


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


def resolve_household(turn, household, *, by_id=False):
    pending = turn.state.get("pending")
    if not turn.draft or (pending and pending["purpose"] != "draft"):
        turn.get_household(household["id"])
        return

    fields = turn.draft["fields"]
    result = _result(fields.copy(), [], False) if by_id else correct_spoken_draft(fields, turn.transcript, [household])
    facts = result["fields"]
    if (turn.state.get("name_visit") or (by_id and not pending)) and not (
        facts["symptoms"] or facts["services_given"] or facts["pregnancy_month"] is not None
        or facts["child_age_days"] is not None or facts["referral_made"]
    ):
        turn.start_household_visit([household])
        return
    facts.update(beneficiary_id=household["id"], beneficiary_name=household["name"])
    if not facts["visit_type"]:
        facts["visit_type"] = (NAME_VISIT_TYPES[household["category"]] if by_id
                               else rule_extract(household["name"], [household])["fields"]["visit_type"])
    turn.stage_draft(complete_fields(facts, household, result))


def select_household(turn, household_id):
    pending = turn.state.get("pending")
    if pending and household_id not in pending["ids"]:
        raise HTTPException(422, "household_id is not a pending candidate")
    household = next((h for h in turn.households if h["id"] == household_id), None)
    if not household:
        raise HTTPException(422, "unknown household_id")
    if turn.draft and isinstance(turn.state.get("duplicate"), dict):
        turn.ask_duplicate()
        return

    turn.state.pop("new_household", None)
    beneficiary_id = turn.draft["fields"]["beneficiary_id"] if turn.draft else None
    if pending or (turn.draft and beneficiary_id is None):
        resolve_household(turn, household, by_id=True)
    elif not turn.draft:
        turn.start_household_visit([household])
    elif beneficiary_id != household_id:
        turn.ask_to_switch_visit({"household_id": household_id})
    else:
        turn.state.pop("switch_visit", None)
        turn.actions.append({"type": "show_draft", "draft": turn.draft})
        if turn.draft["missing"]:
            turn.say(turn.draft["question"], expect_reply=True)
        else:
            turn.review_draft()


def pending_turn(turn, intent):
    if turn.draft and isinstance(turn.state.get("duplicate"), dict):
        choice = duplicate_choice(turn.transcript)
        if choice == "view":
            turn.get_household(turn.draft["fields"]["beneficiary_id"])
            for key in DRAFT_STATE_KEYS:
                turn.state.pop(key, None)
            turn.draft = None
        elif choice == "new":
            turn.authorized = True
            turn.confirm_draft(force=True)
        else:
            turn.ask_duplicate(unclear=True)
        return True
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
    pending = turn.state.get("pending")
    if pending and intent in ("unknown", "log_visit", "yes", "no"):
        pool = [h for h in turn.households if h["id"] in pending["ids"]]
        matches = find_matches(turn.transcript, pool, in_candidates=True)
        if len(matches) != 1:
            return False
        resolve_household(turn, matches[0])
        return True
    return False


def rules_turn(turn, intent=None, *, skip_pending=False):
    intent = intent or classify(turn.transcript, draft_open=turn.draft is not None)
    tokens = lex.tokenize(turn.transcript)
    if turn.draft and is_no_symptoms(turn.transcript):
        draft = turn.draft
        if turn.guard_draft_identity(find_matches(turn.transcript, turn.households)):
            return
        result = correct_spoken_draft(draft["fields"], turn.transcript, turn.households)
        result["fields"]["symptoms"] = []
        updated = turn.stage_draft(_result(result["fields"], result["candidates"] or draft["candidates"],
                                          bool(result["low_confidence"]), draft["source"]))
        if not updated["missing"]:
            base_rb = strip_readback_closer(updated["readback"])
            closer_ro = updated["readback"]["text"][len(base_rb["text"]):].strip() or READBACK_CLOSERS[0][0]
            closer_hi = updated["readback"]["speech"][len(base_rb["speech"]):].strip() or READBACK_CLOSERS[0][1]
            updated["readback"] = pair(
                f"{base_rb['text']} Koi dikkat nahi. {closer_ro}",
                f"{base_rb['speech']} कोई दिक्कत नहीं। {closer_hi}",
            )
            turn.reply = pair(updated["readback"]["text"], updated["readback"]["speech"])
        return
    if not skip_pending and pending_turn(turn, intent):
        return
    add = re.match(ADD, turn.transcript, re.I)
    retry = turn.state.pop("add_retry", None)
    if add:
        details = (add[1] or add[2] or "").strip(" ,.।")
        fields = parse_household(details)
        try:
            validate(fields, object_schema(HOUSE_SCHEMA, "name", "name_hi", "category"), "fields")
            turn.add_household(fields)
        except ValueError:
            if not retry:  # ask once more; a second unclear answer drops back to normal talk
                turn.state["adding_household"] = details or True
            turn.say(pair("Naya ghar kiska hai? Naam aur pati ka naam bataiye, jaise "
                          "'Geeta Devi, Mohan ji ki patni, paanch mahine pregnant'.",
                          "नया घर किसका है? नाम और पति का नाम बताइए, जैसे गीता देवी, मोहन जी की पत्नी, पाँच महीने की गर्भवती।"),
                     expect_reply=True)
        return
    if intent == "hisaab":
        month = re.search(r"\b[0-9]{4}-(?:0[1-9]|1[0-2])\b", turn.transcript)
        turn.get_hisaab(month[0] if month else None)
        return
    if intent == "today_list" or lex.contains(tokens, VACCINE_QUERY):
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
        turn.clarify([h for h in turn.households if h["id"] in pending["ids"]], pending["purpose"], unclear=True)
        return
    if turn.draft:
        more_to_say = bool(_MORE_TO_SAY.search(turn.transcript))  # "nahi, abhi aur batana hai"
        if _DONE_TALKING.fullmatch(turn.transcript.strip(" .!।")):
            turn.review_draft()
            return
        if intent == "yes" and not turn.draft["missing"]:
            turn.confirm_draft()
            return
        if intent == "no" and not turn.draft["missing"] and not more_to_say:
            turn.say(pair("Theek hai, abhi nahi likha. Kya badalna hai, ya hata doon?",
                          "ठीक है, अभी नहीं लिखा। क्या बदलना है, या हटा दूँ?"))
            return
        result = correct_spoken_draft(turn.draft["fields"], turn.transcript, turn.households)
        named = next((h for h in turn.households if h["id"] == result["fields"]["beneficiary_id"]), None)
        if named and named["id"] != turn.draft["fields"]["beneficiary_id"]:  # just identified: the register knows her age
            result = complete_fields(result["fields"], named, result)
        ids = {h["id"] for h in result["candidates"]} or {result["fields"]["beneficiary_id"]}
        if turn.guard_draft_identity([h for h in turn.households if h["id"] in ids]):
            return
        asked_age = turn.draft["missing"][:1] and turn.draft["missing"][0].startswith(CHECK)  # her haan or the same number again accepts it
        if (result["fields"] != turn.draft["fields"] or result["candidates"] or symptoms_in(tokens)[1]
                or (asked_age and intent != "no")):
            turn.stage_draft(result)
        elif more_to_say:  # nothing new yet: keep listening, don't push her to save
            turn.say(pair("Ji, boliye. Main sun rahi hoon.", "जी, बोलिए। मैं सुन रही हूँ।"), expect_reply=True)
        else:
            matches = find_matches(turn.transcript, turn.households) if not turn.draft["missing"] else []
            if [h["id"] for h in matches] == [turn.draft["fields"]["beneficiary_id"]]:
                turn.review_draft()
                return
            reply = turn.draft["question"] or (pair("Kya badalna hai?", "क्या बदलना है?")
                                                if intent == "no" else ASK_SAVE)
            turn.say(reply, expect_reply=True, unclear=intent not in {"yes", "no"})
            turn.awaiting_confirmation = not turn.draft["missing"] and intent != "no"
        return
    parts = split_visits(turn.transcript, turn.households)
    if len(parts) > 1:
        turn.state["remaining_visits"] = parts[1:]
        turn.transcript = parts[0]
    result = rule_extract(turn.transcript, turn.households)
    # Session memory of the last household: "uska BP 140/90" resolves to the last discussed household.
    last_id = turn.state.get("last_household_id")
    if (result["fields"]["beneficiary_id"] is None and not result["candidates"]
            and last_id is not None
            and (turn.state.get("open_house") == last_id or lex.contains(tokens, PRONOUN_REF))):
        household = next((h for h in turn.households if h["id"] == last_id), None)
        fields = result["fields"]
        has_facts = bool(fields["symptoms"] or fields["services_given"] or fields.get("readings") or fields.get("other")
                         or fields["pregnancy_month"] is not None or fields["child_age_days"] is not None)
        if household and (has_facts or intent == "log_visit"
                          or (turn.state.get("open_house") == last_id and is_no_symptoms(turn.transcript))):
            fields = {**fields, "beneficiary_id": household["id"], "beneficiary_name": household["name"]}
            if not fields["visit_type"]:
                fields["visit_type"] = _CATEGORY_VISIT.get(household["category"])
            result = complete_fields(fields, household, result)
    if intent == "log_visit" or result["fields"]["beneficiary_id"] is not None or result["candidates"]:
        turn.stage_draft(result)
    elif last_id is not None and len([w for w in tokens if w != "|"]) <= 4:
        household = next((h for h in turn.households if h["id"] == last_id), None)
        if household:
            turn.say(pair(
                f"Kya aap {household['name']} ke ghar ki baat kar rahi hain, ya kisi aur ghar ki?",
                f"क्या आप {household['name_hi']} के घर की बात कर रही हैं, या किसी और घर की?",
            ), unclear=True)
            return
        turn.say(unclear_reply(last_reply=turn.state.get("last_reply")), unclear=True)
    else:
        turn.say(unclear_reply(last_reply=turn.state.get("last_reply")), unclear=True)
