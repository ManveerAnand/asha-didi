from . import lexicon as lex
from .numbers import DAY_UNITS, MONTH_UNITS


def classify(transcript: str) -> str:
    words = lex.tokenize(transcript)
    command = " ".join(word for word in words if word != "|")
    if command in {"haan", "han", "ha", "haan didi", "haan ji", "haan sahi hai", "yes", "sahi", "sahi hai", "theek hai", "thik hai", "ji", "ji haan", "हाँ", "हां", "हाँ दीदी", "हाँ जी", "हाँ सही है", "सही", "सही है", "ठीक है", "जी", "जी हाँ", "हँ", "ठीक बा", "हँ दीदी"}:
        return "yes"
    if command in lex.NEGATIONS or command in {"galat", "galat hai", "nahi didi", "nahi ji", "nahi galat hai", "गलत", "गलत है", "नहीं दीदी", "नहीं जी", "नहीं गलत है"}:
        return "no"
    if lex.contains(words, "hisaab|hisab|mera hisaab|kitna paisa|kitne paise|kitna kamaya|kitni kamai|earnings|हिसाब|कितना पैसा|कितने पैसे|कितना कमाया|कितनी कमाई|हमार हिसाब"):
        return "hisaab"
    if lex.contains(words, "aaj kahan jaana|aaj kahan jana|aaj kahaan jana|aaj kidhar jana|aaj kidhar jaana|aaj kaha jana|list batao|aaj ki list|kahan jaana hai|today list|आज कहाँ जाना|आज कहां जाना|आज किधर जाना|लिस्ट बताओ|आज की लिस्ट|आज की सूची|आज कहाँ जाएँ|आज कहाँ जाएं|आज कहाँ जाए|aaj ke ghar|आज कहाँ जाएब"):
        return "today_list"
    visit_cues = "|".join((
        lex.PREGNANCY, lex.NEWBORN, lex.IMMUNISATION, lex.FP_CONTEXT, lex.OTHER, lex.REFERRAL_DONE,
        *lex.SYMPTOMS.values(), *lex.SERVICES.values(),
        "visit|mulaqat|ghar gayi|ghar gaya|aayi thi|aai thi|mili thi|भेंट|मुलाकात|घर गई|घर गयी|आई थी|आयी थी",
    ))
    if lex.contains(words, visit_cues) or any(word in MONTH_UNITS or word in DAY_UNITS for word in words):
        return "log_visit"
    return "unknown"
