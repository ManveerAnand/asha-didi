"""Code-rendered grounded replies, UI-glossary normalization, and numeric grounding validation.

Rules enforced here:
- Money figures (earned, approved, awaiting supervisor approval, stuck amounts, counts, names)
  are ALWAYS rendered by code directly from tool output — never freely worded by an LLM.
- Any model reply following a tool call is validated so every number (Arabic, Devanagari,
  or spoken Hindi/English compound number) appears in the tool outputs; otherwise it is
  rejected and replaced with the deterministic tool reply.
- Spoken/screen glossary matches web/src/i18n.ts: "सुपरवाइज़र" (Hindi) / "Supervisor" (Roman),
  never letter-by-letter "ए एन एम".
"""
import re
import unicodedata

from app.claims import HINDI_UNDER_100, number_words_hi as rupees_words_hi
from app.nlu import lexicon as lex
from app.nlu.numbers import HINDI as NLU_HINDI, ROMAN as NLU_ROMAN

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DIGIT_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SPELLED_ANM_HI_RE = re.compile(r"ए\s*\.?\s*एन\s*\.?\s*एम\.?|एएनएम(?:\s+दीदी)?|\bANM\b", re.I)
_ANM_TEXT_RE = re.compile(r"\bANM\b", re.I)
_ANM_HI_TEXT_RE = re.compile(r"ए\s*\.?\s*एन\s*\.?\s*एम\.?|एएनएम(?:\s+दीदी)?")

# Skip non-clinical/non-money metadata fields when collecting whitelisted numbers from tool outputs.
_NON_QUANTITY_KEYS = frozenset({
    "id", "household_id", "visit_id", "beneficiary_id", "draft_id",
    "date", "due_date", "due_by", "payable_on", "created_at", "month", "phone_last4",
})

# What she may only say when it really happened this turn: that the visit was written down, or changed.
_SAVE_CLAIM = re.compile(
    r"\b(?:likh|darj|darz|save|sev|record|entry)\b[^.?!|]{0,14}?\b(?:liya|diya|li|di|kiya|ho\s+(?:gaya|gayi|gaye)|hua|hui)\b"
    r"|\b(?:saved|recorded)\b"
    r"|(?:लिख|दर्ज|सेव|रिकॉर्ड)[^।.?!|]{0,14}?(?:लिया|दिया|ली|दी|किया|हो\s*(?:गया|गई|गयी|गए)|हुआ|हुई)",
    re.I,
)
_CHANGE_CLAIM = re.compile(
    r"\b(?:kar|badal|jod|hata|bhar)\s+(?:diya|di|liya|li)\b|(?:कर|बदल|जोड़|हटा)\s+(?:दिया|दी|लिया|ली)", re.I,
)
_DENIED = re.compile(r"\b(?:nahi|nahin|nhi|not|abhi\s+tak)\b|नहीं|नही", re.I)


def claimed_actions(reply: dict) -> set[str]:
    """{"save", "change"} for what the reply says is already done; a negated claim ("save nahi hua") is no claim."""
    claims = set()
    for value in (reply.get("text") or "", reply.get("speech") or ""):
        if any(not _DENIED.search(match.group()) for match in _SAVE_CLAIM.finditer(value)):
            claims.add("save")
        if any(not _DENIED.search(value[max(0, match.start() - 14):match.end()]) for match in _CHANGE_CLAIM.finditer(value)):
            claims.add("change")
    return claims


# Build comprehensive Devanagari + Roman Hindi number word lookup for compound parsing.
_HI_CARDINALS: dict[str, int] = {}
for _n, _w in enumerate(HINDI_UNDER_100):
    _HI_CARDINALS[unicodedata.normalize("NFC", _w)] = _n
for _n, _w in enumerate(NLU_HINDI):
    _HI_CARDINALS[unicodedata.normalize("NFC", _w)] = _n
for _val, _forms in {
    0: ("जीरो", "ज़िरो", "शून्य"),
    1: ("एक",),
    2: ("दो",),
    3: ("तीन",),
    4: ("चार",),
    5: ("पांच", "पाँच"),
    6: ("छ", "छः", "छह", "छे"),
    7: ("सात",),
    8: ("आठ",),
    9: ("नौ", "नव"),
    10: ("दस",),
    15: ("पन्द्रह", "पंदरह", "पंद्रह"),
    16: ("सोलह",),
    17: ("सतरह", "सत्रह"),
    18: ("अठारह", "अट्ठारह"),
    19: ("उनिस", "उन्नीस"),
    21: ("एकीस", "इक्कीस"),
    25: ("पच्चीस", "पचीस"),
    28: ("अट्ठाइस", "अट्ठाईस"),
    42: ("बयालीस", "बयालिस"),
    75: ("पचहत्तर", "पचहतर"),
    79: ("उनासी", "उन्यासी"),
}.items():
    for _f in _forms:
        _HI_CARDINALS[unicodedata.normalize("NFC", _f)] = _val

_HI_ORDINALS: dict[str, int] = {
    "पहला": 1, "पहली": 1, "पहले": 1,
    "दूसरा": 2, "दूसरी": 2, "दूसरे": 2,
    "तीसरा": 3, "तीसरी": 3, "तीसरे": 3,
    "चौथा": 4, "चौथी": 4, "चौथे": 4,
    "पाँचवाँ": 5, "पांचवां": 5, "पाँचवें": 5, "पांचवें": 5, "पाँचवीं": 5,
    "छठा": 6, "छठी": 6, "छठे": 6,
    "सातवाँ": 7, "सातवां": 7, "सातवें": 7, "सातवीं": 7,
    "आठवाँ": 8, "आठवां": 8, "आठवें": 8, "आठवीं": 8,
    "नौवाँ": 9, "नौवां": 9, "नौवें": 9, "नौवीं": 9,
    "दसवाँ": 10, "दसवें": 10,
    "चौदहवाँ": 14, "चौदहवां": 14, "चौदहवें": 14,
    "इक्कीसवाँ": 21, "इक्कीसवां": 21, "इक्कीसवें": 21,
    "अट्ठाईसवाँ": 28, "अट्ठाईसवां": 28, "अट्ठाईसवें": 28,
    "बयालीसवाँ": 42, "बयालीसवां": 42, "बयालीसवें": 42,
}
_HI_MULTIPLIERS = {
    "सौ": 100,
    "हज़ार": 1000,
    "हजार": 1000,
    "लाख": 100_000,
    "करोड़": 10_000_000,
    "करोड": 10_000_000,
}
_HI_FRACTIONS = {"डेढ़": 1.5, "डेढ": 1.5, "ढाई": 2.5}
_HI_IDIOM_AFTER_EK = frozenset({"बार", "सेकंड", "मिनट", "ही", "साथ", "दम"})

_EN_CARDINALS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_EN_MULTIPLIERS = {"hundred": 100, "thousand": 1000, "lakh": 100_000}
_EN_IDIOM_AFTER_ONE = frozenset({"moment", "second", "minute", "time", "more"})

_ROMAN_CARDINALS: dict[str, int] = {w: n for n, w in enumerate(NLU_ROMAN)}
_ROMAN_MULTIPLIERS = {"sau": 100, "hazaar": 1000, "hazar": 1000, "lakh": 100_000}
_ROMAN_IDIOM_AFTER_EK = frozenset({"baar", "bar", "second", "sec", "minute", "min", "hi", "saath", "dam"})

_TOKEN_RE = re.compile(r"[\u0900-\u097f]+|[A-Za-z]+|\d[\d,]*(?:\.\d+)?")


def normalize_glossary_reply(reply: dict) -> dict:
    """Ensure spoken/screen replies match UI glossary ('सुपरवाइज़र' / 'Supervisor'), never 'ए एन एम'."""
    text = (reply.get("text") or "").strip()
    speech = (reply.get("speech") or "").strip()
    if speech:
        speech = _SPELLED_ANM_HI_RE.sub("सुपरवाइज़र", speech)
        speech = " ".join(speech.split())
    if text:
        text = _ANM_TEXT_RE.sub("Supervisor", text)
        text = _ANM_HI_TEXT_RE.sub("सुपरवाइज़र", text)
        text = " ".join(text.split())
    return {"text": text, "speech": speech}


def _possessive_condition(cond_ro: str, cond_hi: str) -> tuple[str, str]:
    """Turn 'ka Copper-T follow-up baaki hai' -> 'unka Copper-T follow-up baaki hai'."""
    ro = (cond_ro or "").strip().rstrip(".")
    hi = (cond_hi or "").strip().rstrip("।.")
    for src, dst in (("ka ", "unka "), ("ke ", "unke "), ("ki ", "unki ")):
        if ro.lower().startswith(src):
            ro = dst + ro[len(src):]
            break
    for src, dst in (("का ", "उनका "), ("के ", "उनके "), ("की ", "उनकी ")):
        if hi.startswith(src):
            hi = dst + hi[len(src):]
            break
    return ro, hi


def _top_stuck_household(pending: list[dict]) -> dict | None:
    """Deterministic top stuck household by total pending rupees (tie-broken by first appearance)."""
    if not pending:
        return None
    totals: dict[int | str, dict] = {}
    for item in pending:
        key = item.get("household_id") or item["name"]
        entry = totals.get(key)
        if entry is None:
            totals[key] = {
                "household_id": item.get("household_id"),
                "name": item["name"],
                "name_hi": item["name_hi"],
                "amount": int(item["amount"]),
                "condition": item.get("condition") or "",
                "condition_hi": item.get("condition_hi") or "",
            }
        else:
            entry["amount"] += int(item["amount"])
    return max(totals.values(), key=lambda x: x["amount"])


def _first_name_hi_with_ji(name_hi: str) -> str:
    return f"{name_hi.strip()} जी"


def render_hisaab_reply(summary: dict, transcript: str, households: list[dict], *, matched_household: dict | None = None) -> dict:
    """Deterministically render a warm, grounded Hindi + Hinglish money answer from tool output.

    Every rupee amount, count, and household name comes directly from `summary` — never from
    free-form LLM wording — so all general money phrasings produce identical totals.
    """
    pending = summary.get("pending_followup") or []
    lines = summary.get("lines") or []

    # 1. Household-specific money question (e.g. "Rani Kumari ka paisa kyun atka hai?").
    if matched_household is not None:
        hid = matched_household["id"]
        h_name = matched_household["name"]
        h_name_hi = matched_household["name_hi"]
        hh_pending = [item for item in pending if item.get("household_id") == hid or item.get("name") == h_name]
        hh_lines = [item for item in lines if item.get("household_id") == hid or item.get("name") == h_name]
        hh_stuck = sum(int(item["amount"]) for item in hh_pending)
        hh_awaiting = sum(int(item["amount"]) for item in hh_lines if item.get("status") == "awaiting_anm")
        hh_approved = sum(int(item["amount"]) for item in hh_lines if item.get("status") == "approved")

        if hh_pending:
            first = hh_pending[0]
            cond_ro, cond_hi = _possessive_condition(first.get("condition") or "", first.get("condition_hi") or "")
            text = f"{h_name} ji ke ₹{hh_stuck:,} abhi atke hain, kyunki {cond_ro}. Ye poora hote hi paisa mil jayega."
            speech = (
                f"{_first_name_hi_with_ji(h_name_hi)} के {rupees_words_hi(hh_stuck)} रुपये अभी अटके हैं, "
                f"क्योंकि {cond_hi}। ये पूरा होते ही पैसा मिल जाएगा।"
            )
            return normalize_glossary_reply({"text": text, "speech": speech})
        if hh_awaiting > 0:
            text = f"{h_name} ji ka koi paisa atka nahi hai. ₹{hh_awaiting:,} Supervisor ki manzoori ke liye baaki hain."
            speech = (
                f"{_first_name_hi_with_ji(h_name_hi)} का कोई पैसा अटका नहीं है। "
                f"{rupees_words_hi(hh_awaiting)} रुपये सुपरवाइज़र की मंज़ूरी के लिए बाकी हैं।"
            )
            return normalize_glossary_reply({"text": text, "speech": speech})
        if hh_approved > 0:
            text = f"{h_name} ji ke ₹{hh_approved:,} Supervisor ne manzoor kar diye hain. Koi paisa atka nahi hai."
            speech = (
                f"{_first_name_hi_with_ji(h_name_hi)} के {rupees_words_hi(hh_approved)} रुपये सुपरवाइज़र ने मंज़ूर कर दिए हैं। "
                f"कोई पैसा अटका नहीं है।"
            )
            return normalize_glossary_reply({"text": text, "speech": speech})
        text = f"{h_name} ji ka is mahine koi paisa atka nahi hai."
        speech = f"{_first_name_hi_with_ji(h_name_hi)} का इस महीने कोई पैसा अटका नहीं है।"
        return normalize_glossary_reply({"text": text, "speech": speech})

    # 2. General money / earnings / stuck / hisaab question: identical canonical totals across all phrasings.
    earned = int(summary.get("earned") or 0)
    awaiting = int(summary.get("awaiting_anm") or 0)
    stuck = int(summary.get("pending_followup_total") or 0)
    top = _top_stuck_household(pending)

    text_parts: list[str] = []
    speech_parts: list[str] = []

    if stuck > 0:
        text_parts.append(f"Is mahine aapke ₹{earned:,} ban chuke hain, aur ₹{stuck:,} atke hain.")
        speech_parts.append(
            f"इस महीने आपके {rupees_words_hi(earned)} रुपये बन चुके हैं, और {rupees_words_hi(stuck)} रुपये अटके हैं।"
        )
    else:
        text_parts.append(f"Is mahine aapke ₹{earned:,} ban chuke hain, aur koi paisa atka nahi hai.")
        speech_parts.append(
            f"इस महीने आपके {rupees_words_hi(earned)} रुपये बन चुके हैं, और कोई पैसा अटका नहीं है।"
        )

    if awaiting > 0:
        text_parts.append(f"Bane hue paison mein se ₹{awaiting:,} Supervisor ki manzoori ke liye baaki hain.")
        speech_parts.append(
            f"बने हुए पैसों में से {rupees_words_hi(awaiting)} रुपये सुपरवाइज़र की मंज़ूरी के लिए बाकी हैं।"
        )

    if top is not None:
        cond_ro, cond_hi = _possessive_condition(top["condition"], top["condition_hi"])
        text_parts.append(f"Sabse zyada {top['name']} ji ke ₹{top['amount']:,} atke hain, kyunki {cond_ro}.")
        speech_parts.append(
            f"सबसे ज़्यादा {_first_name_hi_with_ji(top['name_hi'])} के {rupees_words_hi(top['amount'])} रुपये अटके हैं, "
            f"क्योंकि {cond_hi}।"
        )

    return normalize_glossary_reply({
        "text": " ".join(text_parts),
        "speech": " ".join(speech_parts),
    })


def _add_number(out: set[float], value: float) -> None:
    if value == int(value):
        out.add(float(int(value)))
    else:
        out.add(round(float(value), 4))


def _parse_hi_ordinal(tok: str) -> int | None:
    if tok in _HI_ORDINALS:
        return _HI_ORDINALS[tok]
    stripped = re.sub(r"(?:वाँ|वां|वें|वीं)$", "", tok)
    if stripped != tok and stripped in _HI_CARDINALS:
        return _HI_CARDINALS[stripped]
    return None


def extract_numbers(text: str) -> set[float]:
    """Extract all numeric values from text/speech: Arabic/Devanagari digits and Hindi/English/Roman number phrases."""
    if not text:
        return set()
    norm = unicodedata.normalize("NFC", text).translate(_DEVANAGARI_DIGITS)
    found: set[float] = set()

    # 1. Explicit numeric literals (including Indian commas and decimals).
    for match in _DIGIT_RE.finditer(norm):
        raw = match.group(0).replace(",", "")
        try:
            _add_number(found, float(raw))
        except ValueError:
            pass

    # 2. Word-based number phrases (Devanagari Hindi, English, and Roman Hinglish).
    tokens = _TOKEN_RE.findall(norm)
    n = len(tokens)
    i = 0
    while i < n:
        tok = tokens[i]
        low = tok.casefold()

        # Skip pure digit tokens (already handled above).
        if tok[0].isdigit():
            i += 1
            continue

        # Devanagari Hindi compound numbers (e.g. "एक हज़ार छह सौ पचहत्तर", "सोलह सौ पचहत्तर", "साढ़े आठ", "ढाई सौ").
        if "\u0900" <= tok[0] <= "\u097f":
            # "साढ़े <num>" -> num + 0.5
            if tok in ("साढ़े", "साढे") and i + 1 < n and tokens[i + 1] in _HI_CARDINALS:
                _add_number(found, _HI_CARDINALS[tokens[i + 1]] + 0.5)
                i += 2
                continue
            # "डेढ़" / "ढाई" optionally followed by multiplier ("ढाई सौ" = 250, "डेढ़ हज़ार" = 1500)
            if tok in _HI_FRACTIONS:
                val = _HI_FRACTIONS[tok]
                if i + 1 < n and tokens[i + 1] in _HI_MULTIPLIERS:
                    val *= _HI_MULTIPLIERS[tokens[i + 1]]
                    i += 2
                else:
                    i += 1
                _add_number(found, val)
                continue
            # Ordinals ("इक्कीसवें", "अट्ठाईसवें", "तीसरा") — skip non-quantity "पहले" ("सबसे पहले")
            ord_val = _parse_hi_ordinal(tok)
            if ord_val is not None:
                if tok == "पहले" and i > 0 and tokens[i - 1] in ("सबसे", "दिन", "महीने", "साल"):
                    i += 1
                    continue
                if tok in ("पहले", "पहली", "पहला") and (i == 0 or tokens[i - 1] == "सबसे"):
                    i += 1
                    continue
                _add_number(found, float(ord_val))
                i += 1
                continue
            # Cardinal / compound chain
            if tok in _HI_CARDINALS or tok in _HI_MULTIPLIERS:
                # Ignore idiomatic "एक बार", "एक सेकंड", "एक मिनट", "एक ही" when NOT a compound number.
                if tok == "एक" and i + 1 < n and tokens[i + 1] in _HI_IDIOM_AFTER_EK:
                    i += 2
                    continue
                total = 0.0
                current = 0.0
                j = i
                seen_mult = False
                while j < n:
                    w = tokens[j]
                    if w in _HI_MULTIPLIERS:
                        mult = _HI_MULTIPLIERS[w]
                        seen_mult = True
                        if current == 0:
                            current = 1.0
                        if mult >= 1000:
                            total += current * mult
                            current = 0.0
                        else:
                            current *= mult
                            total += current
                            current = 0.0
                        j += 1
                    elif w in _HI_CARDINALS:
                        val = float(_HI_CARDINALS[w])
                        # Two adjacent cardinals without a multiplier (e.g. "दो तीन") are separate numbers.
                        if current > 0:
                            break
                        # If we already accumulated hundreds/thousands and next is a small remainder (<100), add it.
                        if seen_mult and val < 100 and (j + 1 >= n or tokens[j + 1] not in _HI_MULTIPLIERS):
                            total += val
                            j += 1
                            break
                        current = val
                        j += 1
                    else:
                        break
                total += current
                _add_number(found, total)
                i = j
                continue

        # English compound numbers (e.g. "fifteen hundred", "two thousand", "three").
        if low in _EN_CARDINALS or low in _EN_MULTIPLIERS:
            if low == "one" and i + 1 < n and tokens[i + 1].casefold() in _EN_IDIOM_AFTER_ONE:
                i += 2
                continue
            total = 0.0
            current = 0.0
            j = i
            while j < n:
                w = tokens[j].casefold()
                if w in _EN_MULTIPLIERS:
                    mult = _EN_MULTIPLIERS[w]
                    if current == 0:
                        current = 1.0
                    if mult >= 1000:
                        total += current * mult
                        current = 0.0
                    else:
                        total += current * mult
                        current = 0.0
                    j += 1
                elif w in _EN_CARDINALS:
                    val = float(_EN_CARDINALS[w])
                    if current >= 20 and val < 10:
                        current += val
                    elif current > 0:
                        break
                    else:
                        current = val
                    j += 1
                else:
                    break
            total += current
            _add_number(found, total)
            i = j
            continue

        # Roman Hinglish compound numbers (e.g. "ek hazaar paanch sau", "do sau pachaas").
        if low in _ROMAN_CARDINALS or low in _ROMAN_MULTIPLIERS:
            if low == "ek" and i + 1 < n and tokens[i + 1].casefold() in _ROMAN_IDIOM_AFTER_EK:
                i += 2
                continue
            # Avoid false positives on short English/Hinglish words like "do" ("likh do", "kar do", "do you").
            if low == "do" and (
                (i > 0 and tokens[i - 1].casefold() in ("likh", "kar", "jod", "hata", "bata", "de", "what", "how", "should"))
                or (i + 1 < n and tokens[i + 1].casefold() in ("you", "i", "we", "not", "today"))
            ):
                i += 1
                continue
            total = 0.0
            current = 0.0
            j = i
            seen_mult = False
            while j < n:
                w = tokens[j].casefold()
                if w in _ROMAN_MULTIPLIERS:
                    mult = _ROMAN_MULTIPLIERS[w]
                    seen_mult = True
                    if current == 0:
                        current = 1.0
                    total += current * mult
                    current = 0.0
                    j += 1
                elif w in _ROMAN_CARDINALS:
                    val = float(_ROMAN_CARDINALS[w])
                    if current > 0:
                        break
                    if seen_mult and val < 100 and (j + 1 >= n or tokens[j + 1].casefold() not in _ROMAN_MULTIPLIERS):
                        total += val
                        j += 1
                        break
                    current = val
                    j += 1
                else:
                    break
            total += current
            _add_number(found, total)
            i = j
            continue

        i += 1

    return found


def extract_tool_numbers(tool_outputs: list[dict]) -> set[float]:
    """Collect every legitimate number present in tool results (and list lengths/counts)."""
    allowed: set[float] = set()

    def walk(obj, key=None):
        if key in _NON_QUANTITY_KEYS:
            return
        if isinstance(obj, bool) or obj is None:
            return
        if isinstance(obj, (int, float)):
            _add_number(allowed, float(obj))
            return
        if isinstance(obj, str):
            allowed.update(extract_numbers(obj))
            return
        if isinstance(obj, list):
            _add_number(allowed, float(len(obj)))
            for item in obj:
                walk(item)
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, k)

    for entry in tool_outputs:
        walk(entry.get("result") if isinstance(entry, dict) and "result" in entry else entry)
    return allowed


def validate_tool_grounded_reply(
    reply: dict,
    tool_outputs: list[dict],
    *,
    fallback: dict | None = None,
) -> tuple[dict | None, list[float]]:
    """Validate that every number in `reply` is grounded in `tool_outputs` and normalize glossary terms.

    Returns `(accepted_or_fallback_reply, ungrounded_numbers)`.
    - If any number in `reply['text']` or `reply['speech']` is absent from `tool_outputs`,
      the reply is rejected and `fallback` (or `None`) is returned with the offending numbers.
    - If `get_hisaab` ran and `fallback` (the code-rendered money reply) is provided, `fallback`
      is always returned so money figures never come from model wording.
    """
    normalized = normalize_glossary_reply(reply)
    if not tool_outputs:
        return normalized, []

    tools_called = {entry.get("tool") for entry in tool_outputs if isinstance(entry, dict)}
    allowed = extract_tool_numbers(tool_outputs)
    mentioned = extract_numbers(normalized["text"]) | extract_numbers(normalized["speech"])
    ungrounded = sorted(num for num in mentioned if num not in allowed)

    if ungrounded:
        return (normalize_glossary_reply(fallback) if fallback else None), ungrounded

    # Money figures must NEVER come from model wording when a code-rendered hisaab reply exists.
    if "get_hisaab" in tools_called and fallback is not None:
        return normalize_glossary_reply(fallback), []

    return normalized, []
