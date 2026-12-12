"""Fixed replies for conversation openers and "what next" questions.

These are answered by rules, never by the model, so that the same question always gets the same
shape of answer. The answer is built from the same /api/today list the screen shows, in the same order.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import routes
from app.claims import number_words_hi as rupees_words_hi
from app.db import connect
from app.nlu import lexicon as lex
from app.nlu.intent import TALKING, classify

from .tools import hi_name, household_question, number, pair


IST = timezone(timedelta(hours=5, minutes=30))  # the server may run in UTC; ASHAs are in India
GREETING = lex.normalized_set(
    "namaste namaskar namskar pranam parnam pranaam hello helo hi hey ram radhe jai shri sita suprabhat "
    "good morning evening afternoon shubh sandhya din "
    "नमस्ते नमस्कार प्रणाम परनाम हेलो हैलो हाय राम राधे जय श्री सीता सुप्रभात गुड मॉर्निंग शुभ संध्या"
)
HOW_ARE_YOU = (
    "kaise ho|kaisi ho|kaise hain|kaisi hain|kaisan ba|kaisan baadu|kya haal|kya hal|haal chaal|hal chal|"
    "how are you|कैसे हो|कैसी हो|कैसे हैं|कैसी हैं|कइसन बा|कैसन बा|कइसन बाड़ू|क्या हाल|हाल चाल"
)
NEXT_WORK = (
    "aage kya|aage kaun|aage kaunsa|aage kahan|age kya|ab kya karna|ab kya karu|ab kya karun|ab kya karoon|"
    "kya karna chahiye|kya karu ab|kya karun ab|ab kahan|agla ghar kaun|agla ghar kaunsa|agla ghar kya|"
    "agle ghar|kya baaki|kya baki|kitna baaki|kitna baki|kaam baaki|kam baki|bacha hai|bache hain|"
    "aaj ka kaam|aaj kya karna|aaj kya kaam|next kya|what next|what should i do|sabse zaroori|sabse jaruri|"
    "pehle kahan|pahle kahan|pehle kis|pahle kis|"
    "आगे क्या|आगे कौन|आगे कहाँ|अब क्या करना|अब क्या करूँ|अब क्या करूं|क्या करना चाहिए|अब कहाँ|अब कहां|"
    "अगला घर कौन|अगला घर कौनसा|अगले घर|क्या बाकी|कितना बाकी|काम बाकी|बचा है|बचे हैं|आज का काम|"
    "आज क्या करना|आज क्या काम|सबसे ज़रूरी|सबसे जरूरी|पहले कहाँ|पहले कहां|पहले किस|का करे के बा|अब का करीं"
)
THANKS = "dhanyawad|dhanyavad|shukriya|thank you|thanks|thank u|धन्यवाद|शुक्रिया|थैंक यू|थैंक्यू"
GOODBYE = (
    "bye|alvida|phir milte|fir milte|kal milte|aaj itna hi|aaj bas|chalo bas|band karo|"
    "बाय|अलविदा|फिर मिलते|कल मिलते|आज इतना ही|आज बस|चलो बस|बंद करो"
)
HELP = (
    "kya kar sakti|kya kar sakte|madad|help|kaise use|kaise chalaun|kaise chalate|kya kya kar|"
    "nahi pata|nahin pata|pata nahi|samajh nahi|kya bolna|kya bolun|kya boloon|kaise bolun|"
    "क्या कर सकती|क्या कर सकते|मदद|हेल्प|कैसे चलाऊं|कैसे चलाएं|क्या क्या कर|"
    "नहीं पता|पता नहीं|समझ नहीं|क्या बोलना|क्या बोलूं|क्या बोलूँ|कैसे बोलूं"
)
HOLD = (
    "ek minute|ek min|ek second|ek sec|ruko|ruk jao|rukiye|thoda ruko|zara ruko|jara ruko|wait|hold on|"
    "chup|chup raho|chup ho jao|shant|stop talking|be quiet|quiet|just a second|just a minute|just a sec|one second|"
    "one minute|give us a second|give us a minute|please wait|you wait|abhi ruko|"
    "एक मिनट|एक सेकंड|रुको|रुक जाओ|रुकिए|थोड़ा रुको|ज़रा रुको|जरा रुको|चुप|चुप रहो|चुप हो जाओ|शांत|ठहरो|जस्ट अ सेकंड|जस्ट अ मिनट|वन सेकंड|वन मिनट|प्लीज़ वेट|वेट|अभी रुको"
)
HOLD_WORDS = lex.normalized_set(
    "ek min minute sec second ruko ruk jao rukiye thoda zara jara wait hold on "
    "chup raho ho shant stop talking be quiet please thahro just a one us give you abhi "
    "एक मिनट सेकंड रुको रुक जाओ रुकिए थोड़ा ज़रा जरा चुप रहो हो शांत ठहरो प्लीज़ जस्ट अ वन वेट अभी"
)
WAIT_IDLE = "abhi nahi|abhi nahin|not now|अभी नहीं|अभी नही"  # a bare "not now" is a "no" to a question, so only when nothing was asked
WAIT_WORDS = lex.normalized_set("abhi nahi nahin not now please अभी नहीं नही प्लीज़")
# "How are you built" is about her, not a greeting.
BUILT_WORDS = lex.normalized_set(
    "built made make work works working banaya banayi bani bana banai architecture tech technology stack "
    "बनी बनाया बनायी बनाई बना आर्किटेक्चर टेक"
)
# Words that may surround an opener without turning it into a request ("hello didi, kaise ho aap?").
SMALL = lex.normalized_set(
    "didi ji aap tum tu sab theek thik hai hain ho ba bate aur or acha achha bahut accha ok okay to toh "
    "दीदी जी आप तुम तू सब ठीक है हैं हो बा बाटे और अच्छा बहुत ओके तो"
)
OPEN_STATES = ("duplicate", "switch_visit", "pending", "new_household")
ASKING_STATES = ("awaiting_next_house", "remaining_visits", "adding_household", "correcting_identity", "asked_report")
_ABOUT_FILE = json.loads((Path(__file__).parents[1] / "data" / "about.json").read_text(encoding="utf-8"))
ABOUT = _ABOUT_FILE["topics"]
# Most specific first: "kahan galti ho sakti hai" is limits, not an introduction.
ABOUT_ORDER = ("medicine", "limits", "reliable", "offline", "privacy", "danger", "money", "supervisor", "how", "intro")
SLEEP = (
    "so jao|so jaiye|so jaao|sojao|aaram karo|aaram kijiye|aram karo|aaram kar lo|rest now|rest karo|you can rest|"
    "take rest|go to sleep|sleep now|good night|सो जाओ|सो जाइए|सो जाइये|आराम करो|आराम कीजिए|आराम कर लो|गुड नाइट"
)
# "Thank you for your help, Asha Didi": thanks plus only these words is still just thanks.
THANKS_WORDS = lex.normalized_set(
    "thank thanks you u for your help so much very bahut dhanyawad dhanyavad shukriya asha aasha madad ke liye "
    "aapki apki aapka karne aaj sab आशा मदद के लिए आपकी आपका करने आज सब बहुत धन्यवाद शुक्रिया थैंक यू"
)


def about_topic(transcript, households=()):
    """A question about Didi herself, an ask to rest, or plain thanks; None for anything about the work."""
    words = lex.tokenize(transcript)
    tokens = {lex.normalize_token(word) for word in words if word != "|"}
    names = {lex.normalize_token(word) for h in households for key in ("name", "name_hi")
             for word in lex.tokenize(h.get(key) or "")} - SMALL
    if not tokens or tokens & names or any(ch.isdigit() for ch in transcript):
        return None
    if lex.contains(words, SLEEP):
        return "sleep"
    if lex.contains(words, THANKS) and tokens <= THANKS_WORDS | SMALL:
        return "thanks"
    if classify(transcript) in {"log_visit", "hisaab", "cancel"} or household_question(transcript):
        return None
    return next((topic for topic in ABOUT_ORDER if lex.contains(words, ABOUT[topic]["match"])), None)


THANKS_REPLIES = tuple(tuple(reply) for reply in _ABOUT_FILE["thanks"])  # the phone plays baked clips of the same lines


SENTENCE = re.compile(r"(?<=[.!?:।])\s+")  # the same cut as sentences() in web/src/nlu/about.ts


def about_beats(entry, index):
    """The chosen variant as a story: each sentence with the card it shows (icon, title, line, or a big stat)."""
    text, speech, order = entry["variants"][index]
    beats = []
    for said, spoken, at in zip(SENTENCE.split(text), SENTENCE.split(speech), order, strict=True):
        card = entry["beats"][at]
        beats.append({"say": pair(said, spoken), "icon": card["icon"], "title": pair(*card["title"]), "line": pair(*card["line"]),
                      **({"stat": card["stat"]} if "stat" in card else {})})
    return beats


def houses_beat(schedule):
    """Today's houses as one live sentence and a big number; None when there is nothing on the list."""
    total, done, pending = progress(schedule["items"])
    if not total:
        return None
    left = len(pending)
    say, _ = summary(schedule)
    title = pair("ghar aaj", "घर आज") if left else pair("ghar ho gaye", "घर हो गए")
    line = (pair("Sab baaki", "सब बाकी") if not done else pair("Bahut badhiya", "बहुत बढ़िया") if not left
            else pair(f"{done} ho gaya, {left} baaki", f"{done} हो गया, {left} बाकी"))
    return {"say": say, "icon": "home", "title": title, "line": line, "stat": str(total)}


def stuck_beat():
    """The month's stuck money as one live sentence and a big amount; None when nothing is stuck (or it cannot be read)."""
    try:
        stuck = int(routes.hisaab().get("pending_followup_total") or 0)
    except Exception:
        return None
    if stuck <= 0:
        return None
    return {"say": pair(f"Is mahine ₹{stuck:,} atke hain.", f"इस महीने {rupees_words_hi(stuck)} रुपये अटके हैं।"),
            "icon": "purse", "title": pair("atka hua", "अटका हुआ"), "line": pair("", ""), "stat": f"₹{stuck:,}"}


def about_reply(turn, topic):
    if topic == "sleep":
        turn.say_silent(expect_reply=False)
        turn.actions.append({"type": "sleep"})
        return
    used = turn.state.setdefault("about_used", {})
    if topic == "thanks":
        last = used.get("thanks", -1)
        used["thanks"] = (last + 1) % len(THANKS_REPLIES)
        turn.say(pair(*THANKS_REPLIES[used["thanks"]]), {"type": "nod"})
        return
    entry = ABOUT[topic]
    used[topic] = (used.get(topic, -1) + 1) % len(entry["variants"])  # rotate: never the same line twice running
    line = pair(*entry["variants"][used[topic]][:2])
    beats = about_beats(entry, used[topic])
    live = houses_beat(routes.today()) if topic == "intro" else stuck_beat() if topic == "money" else None  # one live fact
    if live:
        line = join(line, live["say"])
        beats.append(live)
    turn.say(line, {"type": "show_about", "topic": topic, "card": entry["card"], "points": entry["points"], "beats": beats},
             expect_reply=True)


def pause_kind(transcript, households=()):
    """"hold" for people talking among themselves or an ask to wait, "wait_idle" for a bare "abhi nahi", else None.
    Mirrored by web/src/nlu/pause.ts."""
    words = lex.tokenize(transcript)
    tokens = {lex.normalize_token(word) for word in words if word != "|"}
    names = {lex.normalize_token(word) for h in households for key in ("name", "name_hi")
             for word in lex.tokenize(h.get(key) or "")} - SMALL
    if not tokens or tokens & names or any(ch.isdigit() for ch in transcript):
        return None
    if lex.contains(words, TALKING) or (lex.contains(words, HOLD) and len(tokens) <= 5 and tokens <= HOLD_WORDS | SMALL):
        return "hold"
    return "wait_idle" if lex.contains(words, WAIT_IDLE) and tokens <= WAIT_WORDS | SMALL else None


def kind(transcript, households=()):
    """Opener or "what next" kind for a transcript that is only that, else None."""
    words = lex.tokenize(transcript)
    tokens = {lex.normalize_token(word) for word in words if word != "|"}
    names = {lex.normalize_token(word) for h in households for key in ("name", "name_hi")
             for word in lex.tokenize(h.get(key) or "")} - SMALL
    if not tokens or tokens & names:
        return None
    pause = pause_kind(transcript, households)
    if pause == "wait_idle":
        return pause
    intent = classify(transcript)
    # Visits, earnings, cancels and questions about one household keep their existing handling.
    if intent in {"log_visit", "hisaab", "cancel", "no"} or household_question(transcript):
        return None
    if lex.contains(words, NEXT_WORK):
        return "next_work"
    if intent == "today_list":
        return None
    if lex.contains(words, HELP):
        return "help"
    if pause == "hold":
        return "hold"
    how = lex.contains(words, HOW_ARE_YOU) and not tokens & BUILT_WORDS and len(tokens) <= 8
    if how or (tokens & GREETING and tokens <= GREETING | SMALL):
        return "how_are_you" if how else "greeting"
    if lex.contains(words, THANKS) and len(tokens) <= 5:
        return "thanks"
    if lex.contains(words, GOODBYE) and len(tokens) <= 5:
        return "goodbye"
    return None


def applies(found, state, draft):
    # Greetings and "what next" answer over an open draft and then resume it; the rest wait for it.
    if not found or any(state.get(key) for key in OPEN_STATES):
        return False
    if found == "wait_idle":  # otherwise "abhi nahi" is the answer to a question she asked
        return draft is None and not any(state.get(key) for key in ASKING_STATES)
    return found in {"greeting", "how_are_you", "next_work", "hold"} or draft is None


def salutation(now=None):
    hour = (now or datetime.now(IST)).hour
    return ("Suprabhat", "सुप्रभात") if hour < 12 else ("Namaste", "नमस्ते") if hour < 17 else ("Shubh sandhya", "शुभ संध्या")


def asha_name():
    with connect() as db:
        # A phone that joined the sector has no profile yet ("Nayi ASHA"): her enrolled face carries her name.
        face = db.execute("SELECT name FROM faces WHERE role = 'asha' ORDER BY rowid DESC LIMIT 1").fetchone()
        name = (face["name"] if face else routes.asha_from(db)["name"]).split()[0]
    return name, hi_name(name)


def progress(items):
    pending = [item for item in items if not item["done_today"]]
    return len(items), len(items) - len(pending), pending


def first_stop(item, lead):
    text, speech = lead
    reason_text, reason_speech = item["reason_text"].rstrip(" .।"), item["reason_speech"].rstrip(" .।")
    return pair(f"{text} {item['name']} ke ghar jaiye: {reason_text}.", f"{speech} {item['name_hi']} के घर जाइए: {reason_speech}।")


def summary(schedule):
    total, done, pending = progress(schedule["items"])
    if not total:
        return pair("Aaj koi ghar baaki nahi hai.", "आज कोई घर बाकी नहीं है।"), pending
    if not pending:
        count = number(total)
        return pair(f"Aaj ke sab {count['text']} ghar ho gaye. Bahut badhiya!",
                    f"आज के सब {count['speech']} घर हो गए। बहुत बढ़िया!"), pending
    total_n, done_n, left_n = number(total), number(done), number(len(pending))
    if not done:
        return pair(f"Aaj {total_n['text']} ghar baaki hain.", f"आज {total_n['speech']} घर बाकी हैं।"), pending
    return pair(f"Aaj {total_n['text']} ghar hain: {done_n['text']} ho gaye, {left_n['text']} baaki.",
                f"आज {total_n['speech']} घर हैं: {done_n['speech']} हो गए, {left_n['speech']} बाकी।"), pending


def join(*parts):
    return pair(" ".join(part["text"] for part in parts if part["text"]),
                " ".join(part["speech"] for part in parts if part["speech"]))


def reply(turn, found, now=None):
    if found in {"hold", "wait_idle"}:
        # "Ruko" / "ek minute" / people talking among themselves: no words, no listening loop. With no visit open she
        # rests, so only her name or a tap wakes her.
        turn.say_silent(expect_reply=False)
        if turn.draft is None:
            turn.actions.append({"type": "sleep"})
        return
    if found in {"thanks", "goodbye", "help"}:
        if found == "help":
            turn.say(pair(
                "Main visit likhti hoon, khatre ke lakshan pakadti hoon, aur hisaab rakhti hoon. Boliye jaise: "
                "'Sunita ke ghar gayi, BP check kiya', 'naya ghar jodo', 'aage kya kaam hai', ya 'mera hisaab'.",
                "मैं विज़िट लिखती हूँ, ख़तरे के लक्षण पकड़ती हूँ, और हिसाब रखती हूँ। बोलिए जैसे: "
                "सुनीता के घर गई, बी पी चेक किया; नया घर जोड़ो; आगे क्या काम है; या मेरा हिसाब।"), expect_reply=True)
            return
        if found == "thanks":
            turn.say(pair("Koi baat nahi! Aur kuch?", "कोई बात नहीं! और कुछ?"), expect_reply=True)
            return
        status, _ = summary(routes.today())
        turn.state.pop("awaiting_next_house", None)
        turn.say(join(pair("Theek hai, phir milte hain.", "ठीक है, फिर मिलते हैं।"), status))
        return
    schedule = routes.today()
    status, pending = summary(schedule)
    turn.state.pop("awaiting_next_house", None)
    if found == "next_work":
        if not pending:
            tail = pair("Kal ki list sunni ho to boliye 'kal kahan jaana hai'.",
                        "कल की सूची सुननी हो तो बोलिए: कल कहाँ जाना है।") if schedule["items"] else pair("", "")
            turn.say(join(status, tail), {"type": "show_today", "today": schedule})
            return
        steps = [first_stop(pending[0], ("Ab", "अब"))]
        later = pending[1:3]
        if later:
            steps.append(pair("Uske baad " + ", phir ".join(item["name"] for item in later) + ".",
                              "उसके बाद " + ", फिर ".join(item["name_hi"] for item in later) + "।"))
        count = number(len(pending))
        steps.append(pair(f"Aaj {count['text']} ghar baaki.", f"आज {count['speech']} घर बाकी।"))
        turn.say(join(*steps), {"type": "show_today", "today": schedule}, expect_reply=True)
        return
    hello_text, hello_speech = salutation(now)
    name, name_hi = asha_name()
    opener = pair(f"{hello_text}, {name} didi!", f"{hello_speech}, {name_hi} दीदी!")
    if found == "how_are_you":
        opener = join(opener, pair("Main theek hoon.", "मैं ठीक हूँ।"))
    parts = [opener, status]
    if pending:
        urgent = pending[0].get("urgency") == "danger"
        parts.append(first_stop(pending[0], ("Sabse pehle", "सबसे पहले") if urgent else ("Pehle", "पहले")))
    parts.append(pair("Kahan se shuru karein?", "कहाँ से शुरू करें?") if pending
                 else pair("Kisi visit ki baat karni ho to boliye.", "किसी विज़िट की बात करनी हो तो बोलिए।"))
    turn.say(join(*parts), {"type": "show_today", "today": schedule}, expect_reply=True)
