from . import lexicon as lex
from .numbers import DAY_UNITS, MONTH_UNITS, parse_number
from .symptoms import symptoms_in


_ASSENT = lex.normalized_set(
    "haan han ha yes ji sahi theek thik bilkul ok okay done save sev confirm "
    "हाँ हां हँ हा जी सही ठीक बिल्कुल बिलकुल ओके डन सेव कन्फर्म"
)
_NEGATION = lex.normalized_set(" ".join(lex.NEGATIONS) + " mat मत")
_DENIAL = _NEGATION | lex.normalized_set("galat wrong गलत")
_COURTESY = lex.normalized_set("ji didi जी दीदी")
_ACK_SUPPORT = lex.normalized_set(
    "re hai hain ba bate hau ho gaya gayi gail sab baat bilkul ekdam exactly yahi ye yeh vo woh likha likhi likhe "
    "रे है हैं बा बाटे हउ हो गया गई गइल सब बात बिल्कुल बिलकुल एकदम यही ये यह वो लिखा लिखी लिखे"
)
_WRITE = lex.normalized_set(
    "save sev submit sabmit darj darz jod jodo jodna jode joden likh likho likhe likhen likhin likhi likha likhna likhiye "
    "सेव सेब सबमिट दर्ज जोड़ जोड़ो जोड़ना जोड़े जोड़ें लिख लिखो लिखे लिखें लिखीं लिखी लिखा लिखना लिखिए"
)
_SAVE = _WRITE | lex.normalized_set("record mark confirm entry pakka pakki मार्क कन्फर्म एंट्री पक्का पक्की")
_STRONG_YES = lex.normalized_set("haan han ha yes ji ok okay theek thik sahi हाँ हां हँ हा जी ओके ठीक सही")
_DEFER = lex.normalized_set("abhi abahi filhal अभी अभिए फिलहाल")
_IMPERATIVE = lex.normalized_set(
    "kar karo kariye kijiye do dijiye lo lijiye please kardo kardijiye kardena doon dun "
    "कर करो करें करिए कीजिए दो दीजिए लो लीजिए करदो करदीजिए करदें दूँ दूं"
)
_SAVE_PHRASES = "mark it as done|mark as done|kar do|kardo|kar dijiye|कर दो|करदो|कर दीजिए|jod do|जोड़ दो|likh lo|लिख लो"
_SAVE_SUPPORT = lex.normalized_set("mark it as done likh lo लिख लो")
_STOP = lex.normalized_set("ruko rukko wait bas enough रुको रुकिए बस")
_FILLERS = lex.normalized_set(
    "matlab woh vo to toh um umm ummm uh uhh uhhh hmm hm hmmm er err acha achha achaa acchaa ahem actually basically "
    "मतलब वो वह तो अं ह्म्म हम्म हम्मम अच्छा"
)
_FILLER_ASSENT = lex.normalized_set("haan han ha हाँ हां हँ हा")
# Exclamations and stray copulas the streaming recogniser emits on their own; never a request.
_EXCLAIM = lex.normalized_set("arre are arey oye oh o ae hey अरे अरी ओए ओह ओ ए हे")
_COPULA = lex.normalized_set("hai hain है हैं")
# Little words that carry no content of their own: a turn made only of these is a fragment, never a request.
_FUNCTION_WORDS = lex.normalized_set(
    "to toh phir fir hum ham log aur bhi ka ki ke ko mein me se par pe tab ab jab yaar yar "
    "तो फिर हम लोग और भी ही का की के को में से पर पे तब अब जब यार"
)
# What may surround a save command ("I know na, khatam karo yaar, submit karo ise") without being content.
_SAVE_TALK = lex.normalized_set(
    "i know it this just now please plz do done finish finished khatam khatm khtm khatm yaar yar bas jaldi fatafat "
    "chalo chaliye na naa ise isko isse yeh ye ab toh to hi bhi bhai arre aur "
    "ख़त्म खत्म ख़तम खतम यार बस जल्दी फटाफट चलो चलिए ना इसे इसको इससे ये यह अब तो ही भी भाई अरे और"
)
_NO_SYMPTOMS = {
    tuple(lex.normalize_token(word) for word in lex.tokenize(phrase))
    for phrase in (
        "sab theek hai", "sab thik hai", "sab theek ba", "koi dikkat nahi", "koi dikkat nahin",
        "koi dikkat nahi hai", "koi pareshani nahi", "kuch dikkat nahi", "no symptoms",
        "सब ठीक है", "सब ठीक बा", "कोई दिक्कत नहीं", "कोई दिक्कत नहीं है", "कोई परेशानी नहीं",
    )
}
_UNCERTAIN = {
    tuple(lex.normalize_token(word) for word in lex.tokenize(phrase))
    for phrase in ("pata nahi", "pata nahin", "maloom nahi", "not sure", "पता नहीं", "मालूम नहीं")
}
_CANCEL = "cancel|radd|rad|draft hata do|visit hata do|कैंसल|रद्द|रद|मसौदा हटा दो|विजिट हटा दो"
_CANCEL_DENIED = "do not cancel|dont cancel|don't cancel|cancel mat karo|radd mat karo|कैंसल मत करो|रद्द मत करो"
_DRAFT_DISCARD = "hata do|हटा दो"
_DISCARD_SUPPORT = lex.normalized_set("hata ise isko isse हटा इसे इसको इससे")
_FIELD_WORDS = lex.normalized_set(
    "mahina mahine month months age umar naam nam name symptom seva service number bp tika "
    "महीना महीने माह उम्र नाम लक्षण सेवा संख्या बीपी टीका"
) | MONTH_UNITS | DAY_UNITS
_CONTRAST = lex.normalized_set("lekin magar par but lakini लेकिन मगर पर परंतु परन्तु")
_WHERE = lex.normalized_set("kahan kahaan kaha kidhar kis kiske kiska kin kaun where कहाँ कहां किधर किस किसके किसका किनके कौन")
_DESTINATION = lex.normalized_set("jana jaana jaai jaaye jaye jaun jaaun go janae visit जाना जाए जाऊं जाएँ जाएब विजिट")
_EARNINGS = lex.normalized_set("rupaye rupye rupiya rupee rupees paisa paise kamai rakam earned earn earning earnings money income salary payment incentive रुपये रुपया रुपए पैसा पैसे कमाई रकम पेमेंट")
# "Paisa kahan atka hai", "pending kyun hai": money held back by an unmet claim condition.
_STUCK = lex.normalized_set("atka atki atke atak atkal atkel अटका अटकी अटके अटक अटकल")
_PENDING = lex.normalized_set("pending पेंडिंग baaki baki bacha बाकी बचा")
_WHY_WHERE = lex.normalized_set("kyun kyon kyu kahan kahaan kaha kitna kitne kitni क्यों क्यूँ कहाँ कहां कितना कितने कितनी")
_AMOUNT = lex.normalized_set("kitna kitne kitni kata ketna how much many total kul कितना कितने कितनी कुल टोटल")
_TODAY_LIST = (
    "aaj kahan jaana|aaj kahan jana|aaj kahaan jana|aaj kidhar jana|aaj kidhar jaana|aaj kaha jana|"
    "aaj kis ghar jana|aaj kis ghar jaana|aaj kaun se ghar|list batao|aaj ki list|kahan jaana hai|"
    "kahan jana hai|kahaan jana hai|today list|आज कहाँ जाना|आज कहां जाना|आज किधर जाना|आज किस घर जाना|"
    "आज कौन से घर|कहाँ जाना है|कहां जाना है|लिस्ट बताओ|आज की लिस्ट|आज की सूची|आज कहाँ जाएँ|"
    "आज कहाँ जाएं|आज कहाँ जाए|aaj ke ghar|आज कहाँ जाएब|aaj kahan jaai|aaj kis ghar jaai|"
    "आज कहाँ जाया के बा|आज कहां जाया के बा|aaj kahan jaya ke ba|"
    "what do i have to do today|what should i do today|where do i go today|where should i go today|"
    "which houses today|my visits today|today's visits|todays visits|visits for today|"
    "aaj kya kaam hai|aaj ka kaam|आज क्या काम है|आज का काम"
)
_VISIT_CUES = "|".join((
    lex.PREGNANCY, lex.NEWBORN, lex.IMMUNISATION, lex.FP_CONTEXT, lex.OTHER, lex.REFERRAL_DONE,
    *lex.SYMPTOMS.values(), *lex.SERVICES.values(),
    "visit|mulaqat|ghar gayi|ghar gaya|aayi thi|aai thi|mili thi|भेंट|मुलाकात|घर गई|घर गयी|आई थी|आयी थी",
))


_SIDE_TALK = (
    "beta ruko|beti ruko|chai le aao|chai lao|paani lao|pani lao|paani le aao|darwaza band|chup raho beta|"
    "andar jao|abhi aati hoon|aa rahi hoon ruko|bachche ko pakdo|"
    "बेटा रुको|बेटी रुको|चाय लाओ|चाय ले आओ|पानी लाओ|पानी ले आओ|दरवाज़ा बंद|दरवाजा बंद|"
    "चुप रहो बेटा|अंदर जाओ|अभी आती हूँ|आ रही हूँ रुको|बच्चे को पकड़ो"
)
# People talking among themselves, or "not you": she waits quietly instead of answering (mirrored in web/src/nlu/pause.ts).
TALKING = (
    "hum log baat kar|hum log baat kr|hum log aapas|hum aapas|hum apas|hum baat kar rahe|hum baat kar rahi|"
    "aapas mein baat|apas mein baat|aapas me baat|apas me baat|we are talking|we re talking|we were talking|"
    "talking among|talking to each other|not you|not talking to you|not for you|aapse nahi baat|aap se nahi baat|"
    "aapse baat nahi|aapko nahi bol|"
    "हम लोग बात कर|हम लोग आपस|हम आपस|हम बात कर रहे|हम बात कर रही|आपस में बात|वी आर टॉकिंग|नॉट यू|"
    "आपसे नहीं बात|आप से नहीं बात|आपसे बात नहीं|आपको नहीं बोल"
)
_NOISE_TAGS = frozenset({"[cough]", "(cough)", "cough", "ahem", "hmm", "hmmm", "uh", "um", "अं", "ह्म्म", "हम्म"})


def is_filler(transcript: str) -> bool:
    stripped = transcript.strip().casefold()
    if stripped in _NOISE_TAGS:
        return True
    tokens = {lex.normalize_token(word) for word in lex.tokenize(transcript) if word != "|"}
    noise = _EXCLAIM | _COPULA
    return (not tokens or tokens <= noise
            or (bool(tokens & _FILLERS) and tokens <= _FILLERS | _FILLER_ASSENT | _COURTESY | noise)
            or (bool(tokens & _EXCLAIM) and tokens <= noise | _COURTESY))


def is_fragment(transcript: str) -> bool:
    """Only function words ("to phir hum log"): nothing was asked, said or answered, so Didi stays quiet."""
    tokens = {lex.normalize_token(word) for word in lex.tokenize(transcript) if word != "|"}
    return (bool(tokens & _FUNCTION_WORDS) and not tokens & _ASSENT  # "ji" alone is a yes
            and tokens <= _FUNCTION_WORDS | _FILLERS | _COURTESY | _EXCLAIM | _COPULA)


def is_side_talk(transcript: str) -> bool:
    """Detect brief side remarks to family members so Didi stays silent instead of interrupting."""
    words = lex.tokenize(transcript)
    if not words:
        return False
    return lex.contains(words, _SIDE_TALK) or lex.contains(words, TALKING)


def is_incomplete_thought(transcript: str) -> bool:
    """Detect trailing unfinished half-sentences ('Lalita ji ke yahan...') while she is still thinking."""
    stripped = transcript.strip()
    if not stripped.endswith(("...", "…")):
        return False
    words = lex.tokenize(stripped)
    # If clinical facts, numbers, or a question are already present, do NOT treat as incomplete.
    if "?" in stripped or any(ch.isdigit() for ch in stripped):
        return False
    if symptoms_in(words)[1]:
        return False
    for forms in lex.SERVICES.values():
        if lex.contains(words, forms):
            return False
    tokens = [w for w in words if w != "|"]
    return len(tokens) <= 5


def is_silent_turn(transcript: str, *, draft_open: bool = False, expecting_answer: bool = False) -> bool:
    """True when Didi should stay completely silent (fillers, coughs, side talk, half-sentences)."""
    if is_filler(transcript) or is_side_talk(transcript) or is_incomplete_thought(transcript):
        return True
    # Bare "haan" / "हाँ" with no open draft or pending question is a thinking breath, not a command.
    tokens = {lex.normalize_token(w) for w in lex.tokenize(transcript) if w != "|"}
    if not draft_open and not expecting_answer and tokens and tokens <= _FILLER_ASSENT:
        return True
    return is_fragment(transcript)


def is_no_symptoms(transcript: str) -> bool:
    words = lex.tokenize(transcript)
    core = tuple(lex.normalize_token(word) for word in words if word != "|")
    core = tuple(word for word in core if word not in _COURTESY | _FILLER_ASSENT | _FILLERS)
    if core in _NO_SYMPTOMS:
        return True
    if any(core[-len(answer):] == answer for answer in _NO_SYMPTOMS):
        positive, mentioned = symptoms_in(words)
        return mentioned and not positive
    return False


def is_uncertain(transcript: str) -> bool:
    return tuple(lex.normalize_token(word) for word in lex.tokenize(transcript) if word != "|") in _UNCERTAIN


def readback_assent(transcript: str, name_tokens: set[str]) -> bool:
    words = lex.tokenize(transcript)
    core = tuple(lex.normalize_token(word) for word in words if word != "|")
    tokens = set(core)
    if not core or core[0] not in _STRONG_YES or not tokens & _SAVE:
        return False
    if (tokens & (_DENIAL | _FIELD_WORDS | _CONTRAST | name_tokens)
            or any(char.isnumeric() for word in core for char in word)
            or lex.contains(words, _VISIT_CUES) or symptoms_in(words)[1]):
        return False
    known = _ASSENT | _ACK_SUPPORT | _COURTESY | _SAVE | _IMPERATIVE | _SAVE_SUPPORT | _DEFER | _FILLERS
    noise = [word for word in core if word not in known]
    return len(noise) <= 1 and all(len(word) <= 3 and parse_number(word, allow_ordinal=True) is None for word in noise)


def explicit_save(transcript: str, name_tokens: set[str]) -> bool:
    """A save command with nothing else in it ("submit karo", "khatam karo, darj karo ise"), said to an open readback.

    Wider than readback_assent (which needs a leading haan) but just as strict about content: no number, field,
    name, symptom, denial or question, and every word must be a known save word or conversational filler."""
    words = lex.tokenize(transcript)
    core = tuple(lex.normalize_token(word) for word in words if word != "|")
    tokens = set(core)
    if not tokens & _SAVE or "?" in transcript or _denies_write(words):
        return False
    if (tokens & (_DENIAL - _SAVE_TALK | _STOP - _SAVE_TALK | _FIELD_WORDS | _CONTRAST | name_tokens)
            or any(char.isnumeric() for word in core for char in word)
            or lex.contains(words, _VISIT_CUES) or symptoms_in(words)[1]):
        return False
    known = _ASSENT | _ACK_SUPPORT | _COURTESY | _SAVE | _IMPERATIVE | _SAVE_SUPPORT | _DEFER | _FILLERS | _SAVE_TALK
    return tokens <= known


def _denies_write(words: tuple[str, ...]) -> bool:
    clause = set()
    for word in map(lex.normalize_token, words):
        if word in lex.BOUNDARY:
            clause.clear()
        else:
            clause.add(word)
            if clause & _NEGATION and clause & _WRITE:
                return True
    return False


def asks_stuck_money(transcript: str) -> bool:
    """'paisa kahan atka hai', 'kitna atka hai', 'pending kyun hai', 'kitna paisa baaki hai'."""
    words = lex.tokenize(transcript)
    tokens = {lex.normalize_token(word) for word in words}
    return bool(tokens & _STUCK and (tokens & (_EARNINGS | _WHY_WHERE) or len(tokens) <= 3)
                or tokens & _PENDING and tokens & _WHY_WHERE and (tokens & _EARNINGS or "pending" in tokens or "पेंडिंग" in tokens)
                or tokens & _EARNINGS and lex.contains(words, "nahi aaya|nahi mila|nahin aaya|nahin mila|नहीं आया|नहीं मिला|ना आइल|नहीं आइल"))


def classify(transcript: str, *, draft_open: bool = False) -> str:
    words = lex.tokenize(transcript)
    if is_filler(transcript):
        return "unknown"
    core = tuple(lex.normalize_token(word) for word in words if word != "|")
    tokens = set(core)
    if lex.contains(words, _CANCEL) and not lex.contains(words, _CANCEL_DENIED):
        return "cancel"
    if (draft_open and lex.contains(words, _DRAFT_DISCARD)
            and tokens <= _DENIAL | _COURTESY | _IMPERATIVE | _SAVE | _ACK_SUPPORT | _DISCARD_SUPPORT):
        return "cancel"
    if draft_open and _denies_write(words):
        return "no"
    short_bonus = 1 if len(core) <= 4 else 0
    assent = sum(2 if word not in _COURTESY else 1 for word in core if word in _ASSENT)
    assent += 2 if lex.contains(words, "ho gaya|ho gayi|ho gail|हो गया|हो गई|हो गइल") else 0
    save_request = bool(tokens & _SAVE and tokens & _IMPERATIVE) or lex.contains(words, _SAVE_PHRASES)
    denial = sum(2 for word in core if word in _DENIAL or word in _STOP)
    scaffolding = _ASSENT | _ACK_SUPPORT | _COURTESY
    if save_request:
        assent += 2
        scaffolding |= _SAVE | _IMPERATIVE | _SAVE_SUPPORT
    if denial >= 2 and tokens <= scaffolding | _DENIAL | _FIELD_WORDS | _STOP | _IMPERATIVE | _SAVE | _DEFER:
        return "no"
    if assent + short_bonus >= 2 and assent and tokens <= scaffolding:
        if tokens - _COURTESY or len(core) == 1:
            return "yes"
    if core and core[0] in _ASSENT and _CONTRAST.intersection(core[1:-1]):
        return "log_visit"
    if asks_stuck_money(transcript) or (tokens & _EARNINGS and tokens & _AMOUNT) or lex.contains(
        words, "hisaab|hisab|kitna kamaya|earnings|हिसाब|कितना कमाया|my income|my earnings|my money|my payment|"
        "meri kamai|mera paisa|mere paise|मेरी कमाई|मेरा पैसा|मेरे पैसे",
    ):
        return "hisaab"
    if (tokens & _WHERE and tokens & _DESTINATION) or lex.contains(words, _TODAY_LIST):
        return "today_list"
    if lex.contains(words, _VISIT_CUES) or tokens & (MONTH_UNITS | DAY_UNITS) or symptoms_in(words)[1]:
        return "log_visit"
    return "unknown"
