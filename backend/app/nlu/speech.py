"""Natural Hindi + Hinglish sentence realiser for ASHA Didi readbacks, questions,
short correction confirmations, save confirmations, and honest non-understanding replies.

Mirrored in web/src/nlu/speech.ts and checked by backend/tests/test_nlu_parity.py.
"""
from app import age_estimate as ages

from .numbers import number_words_hi, number_words_roman
from .readings import OTHER, other_labels, reading_labels, reading_symptoms


# Legacy short labels kept exported for visit summaries, tooltips, and bake_speech compatibility.
_SYMPTOM_LABELS = {
    "swelling": ("sujan", "सूजन"),
    "headache": ("sir dard", "सिर दर्द"),
    "blurred_vision": ("dhundhla dikhna", "धुंधला दिखना"),
    "bleeding": ("khoon aana", "खून आना"),
    "fits": ("jhatke", "झटके"),
    "high_fever": ("tez bukhar", "तेज़ बुखार"),
    "severe_abdominal_pain": ("pet mein tez dard", "पेट में तेज़ दर्द"),
    "reduced_fetal_movement": ("pet mein bachche ki kam halchal", "पेट में बच्चे की कम हलचल"),
    "high_bp": ("BP zyada", "बीपी ज़्यादा"),
    "fever": ("bukhar", "बुखार"),
    "not_feeding": ("doodh nahi pee raha", "दूध नहीं पी रहा"),
    "fast_breathing": ("tez saans", "तेज़ साँस"),
    "cold_body": ("thanda badan", "ठंडा बदन"),
    "jaundice": ("peelapan", "पीलापन"),
    "lethargy": ("susti", "सुस्ती"),
    "umbilical_infection": ("naabhi mein sankraman", "नाभि में संक्रमण"),
    "excess_pads": ("5 se zyada pad", "पाँच से ज़्यादा पैड"),
    "foul_discharge": ("badboodar srav", "बदबूदार स्राव"),
    "maternal_fever": ("maa ko bukhar", "माँ को बुखार"),
    "low_feeding": ("7 se kam baar doodh", "सात से कम बार दूध"),
    "low_urine": ("6 se kam baar peshab", "छह से कम बार पेशाब"),
    "very_low_weight": ("wajan 1.8 kilo se kam", "वज़न एक पॉइंट आठ किलो से कम"),
    "chest_indrawing": ("pasli chalna", "पसली चलना"),
    "low_bp": ("BP bahut kam", "बीपी बहुत कम"),
    "severe_anaemia": ("Hb 7 se kam", "एचबी सात से कम"),
    "breathlessness": ("saans lene mein takleef", "साँस लेने में तकलीफ़"),
    "persistent_vomiting": ("baar baar ulti", "बार बार उल्टी"),
    "water_leaking": ("paani toot kar behna", "पानी टूटकर बहना"),
    "heavy_bleeding": ("bahut zyada khoon", "बहुत ज़्यादा खून"),
    "baby_fits": ("bachche ko daure", "बच्चे को दौरे"),
    "weak_cry": ("rona kamzor", "रोना कमज़ोर"),
    "baby_bleeding": ("naak, munh ya potty se khoon", "नाक, मुँह या पॉटी से खून"),
    "cord_bleeding": ("naal se khoon", "नाल से खून"),
    "many_pustules": ("bahut phunsiyan", "बहुत फुंसियाँ"),
    "eye_pus": ("aankh mein peep", "आँख में पीप"),
}
_SERVICE_LABELS = {
    "ifa_tablets": ("iron ki goli di", "आयरन की गोली दी"),
    "tt_injection": ("TT ka tika lagaya", "टीटी का टीका लगाया"),
    "bp_check": ("BP check kiya", "बीपी जाँचा"),
    "weight_check": ("vajan liya", "वज़न लिया"),
    "vaccine_given": ("tika lagaya", "टीका लगाया"),
    "fp_counselling": ("parivar niyojan samjhaya", "परिवार नियोजन समझाया"),
    "fp_service_done": ("parivar niyojan ki seva ho gayi", "परिवार नियोजन की सेवा हो गई"),
    "referral_slip": ("referral ki parchi di", "रेफ़रल की पर्ची दी"),
}
_VISIT_LABELS = {
    "ANC": ("pregnancy ki jaanch", "गर्भावस्था की जाँच"),
    "HBNC": ("navjaat ki ghar par jaanch", "नवजात की घर पर जाँच"),
    "IMMUNISATION": ("tika lagane ki visit", "टीकाकरण की मुलाकात"),
    "FP_REFERRAL": ("parivar niyojan ki visit", "परिवार नियोजन की मुलाकात"),
    "OTHER": ("aam mulaqat", "सामान्य मुलाकात"),
}

# Context-chosen openers, rotated so the same opener never appears twice in a row.
READBACK_OPENERS = (
    ("Theek hai.", "ठीक है।"),
    ("Achha,", "अच्छा,"),
    ("", ""),
)

# Closing confirmation questions, rotated so the same closer never repeats twice in a row.
READBACK_CLOSERS = (
    ("Yahi likh doon?", "यही लिख दूँ?"),
    ("Likh doon?", "लिख दूँ?"),
    ("Sahi hai na?", "सही है न?"),
)

# Backwards-compatible defaults for callers that import READBACK_ASK / READBACK_LEAD.
READBACK_LEAD = ("Theek hai.", "ठीक है।")
READBACK_ASK = READBACK_CLOSERS[0]

_ADULT_SURNAMES = frozenset({
    "devi", "kumari", "bai", "bibi", "khatoon", "begum", "sharma", "verma", "singh", "yadav",
    "देवी", "कुमारी", "बाई", "बीबी", "खातून", "बेगम", "शर्मा", "वर्मा", "सिंह", "यादव",
})

_DAY_ORDINALS = {
    1: ("pehla", "पहला"),
    2: ("doosra", "दूसरा"),
    3: ("teesra", "तीसरा"),
    4: ("chautha", "चौथा"),
    5: ("paanchvan", "पाँचवाँ"),
    6: ("chhatha", "छठा"),
    7: ("saatvan", "सातवाँ"),
    14: ("chaudahvan", "चौदहवाँ"),
    21: ("ikkeesvan", "इक्कीसवाँ"),
    28: ("atthaeesvan", "अट्ठाईसवाँ"),
    42: ("bayaaleesvan", "बयालीसवाँ"),
}

# Symptom realisations: (base_ro, base_hi, bhi_ro, bhi_hi, neg_ro, neg_hi, subject_form)
# subject_form: "ko" (mother/person takes को), "baby" (starts with बच्चा/बच्चे), "mother" (starts with माँ), "bare"
_SYMPTOM_CLAUSES = {
    "swelling": (
        "pairon mein sujan hai", "पैरों में सूजन है",
        "pairon mein sujan bhi hai", "पैरों में सूजन भी है",
        "sujan nahi hai", "सूजन नहीं है", "bare",
    ),
    "headache": (
        "sir dard hai", "सिर दर्द है",
        "sir dard bhi hai", "सिर दर्द भी है",
        "sir dard nahi hai", "सिर दर्द नहीं है", "ko",
    ),
    "blurred_vision": (
        "dhundhla dikh raha hai", "धुंधला दिख रहा है",
        "dhundhla bhi dikh raha hai", "धुंधला भी दिख रहा है",
        "dhundhla nahi dikh raha", "धुंधला नहीं दिख रहा", "ko",
    ),
    "bleeding": (
        "khoon aa raha hai", "खून आ रहा है",
        "khoon bhi aa raha hai", "खून भी आ रहा है",
        "khoon nahi aa raha", "खून नहीं आ रहा", "ko",
    ),
    "fits": (
        "daure pade hain", "दौरे पड़े हैं",
        "daure bhi pade hain", "दौरे भी पड़े हैं",
        "daure nahi pade", "दौरे नहीं पड़े", "ko",
    ),
    "high_fever": (
        "tez bukhar hai", "तेज़ बुखार है",
        "tez bukhar bhi hai", "तेज़ बुखार भी है",
        "tez bukhar nahi hai", "तेज़ बुखार नहीं है", "ko",
    ),
    "severe_abdominal_pain": (
        "pet mein tez dard hai", "पेट में तेज़ दर्द है",
        "pet mein tez dard bhi hai", "पेट में तेज़ दर्द भी है",
        "pet mein dard nahi hai", "पेट में दर्द नहीं है", "ko",
    ),
    "reduced_fetal_movement": (
        "bachche ki halchal kam hai", "बच्चे की हलचल कम है",
        "bachche ki halchal bhi kam hai", "बच्चे की हलचल भी कम है",
        "bachche ki halchal theek hai", "बच्चे की हलचल ठीक है", "bare",
    ),
    "high_bp": (
        "BP zyada hai", "बीपी ज़्यादा है",
        "BP zyada bhi hai", "बीपी ज़्यादा भी है",
        "BP theek hai", "बीपी ठीक है", "bare",
    ),
    "fever": (
        "bukhar hai", "बुखार है",
        "bukhar bhi hai", "बुखार भी है",
        "bukhar nahi hai", "बुखार नहीं है", "ko",
    ),
    "not_feeding": (
        "bachcha doodh nahi pee raha hai", "बच्चा दूध नहीं पी रहा है",
        "bachcha doodh bhi nahi pee raha hai", "बच्चा दूध भी नहीं पी रहा है",
        "bachcha theek se doodh pee raha hai", "बच्चा ठीक से दूध पी रहा है", "baby",
    ),
    "fast_breathing": (
        "bachcha tez saans le raha hai", "बच्चा तेज़ साँस ले रहा है",
        "bachcha tez saans bhi le raha hai", "बच्चा तेज़ साँस भी ले रहा है",
        "saans theek chal rahi hai", "साँस ठीक चल रही है", "baby",
    ),
    "cold_body": (
        "bachche ka badan thanda hai", "बच्चे का बदन ठंडा है",
        "bachche ka badan bhi thanda hai", "बच्चे का बदन भी ठंडा है",
        "badan thanda nahi hai", "बदन ठंडा नहीं है", "baby",
    ),
    "jaundice": (
        "bachche mein peelapan hai", "बच्चे में पीलापन है",
        "peelapan bhi hai", "पीलापन भी है",
        "peelapan nahi hai", "पीलापन नहीं है", "baby",
    ),
    "lethargy": (
        "bachcha bahut sust hai", "बच्चा बहुत सुस्त है",
        "bachcha sust bhi hai", "बच्चा सुस्त भी है",
        "susti nahi hai", "सुस्ती नहीं है", "baby",
    ),
    "umbilical_infection": (
        "naabhi mein sankraman hai", "नाभि में संक्रमण है",
        "naabhi mein sankraman bhi hai", "नाभि में संक्रमण भी है",
        "naabhi theek hai", "नाभि ठीक है", "bare",
    ),
    "excess_pads": (
        "din mein paanch se zyada pad bheeg rahe hain", "दिन में पाँच से ज़्यादा पैड भीग रहे हैं",
        "paanch se zyada pad bhi bheeg rahe hain", "पाँच से ज़्यादा पैड भी भीग रहे हैं",
        "zyada khoon nahi aa raha", "ज़्यादा खून नहीं आ रहा", "mother",
    ),
    "foul_discharge": (
        "badboodar srav hai", "बदबूदार स्राव है",
        "badboodar srav bhi hai", "बदबूदार स्राव भी है",
        "badboodar srav nahi hai", "बदबूदार स्राव नहीं है", "mother",
    ),
    "maternal_fever": (
        "maa ko bukhar hai", "माँ को बुखार है",
        "maa ko bukhar bhi hai", "माँ को बुखार भी है",
        "maa ko bukhar nahi hai", "माँ को बुखार नहीं है", "mother",
    ),
    "low_feeding": (
        "bachcha saat se kam baar doodh pee raha hai", "बच्चा सात से कम बार दूध पी रहा है",
        "saat se kam baar doodh bhi pee raha hai", "सात से कम बार दूध भी पी रहा है",
        "bachcha theek se doodh pee raha hai", "बच्चा ठीक से दूध पी रहा है", "baby",
    ),
    "low_urine": (
        "bachcha chhe se kam baar peshab kar raha hai", "बच्चा छह से कम बार पेशाब कर रहा है",
        "peshab bhi kam kar raha hai", "पेशाब भी कम कर रहा है",
        "peshab theek ho raha hai", "पेशाब ठीक हो रहा है", "baby",
    ),
    "very_low_weight": (
        "bachche ka wajan bahut kam hai", "बच्चे का वज़न बहुत कम है",
        "wajan bhi bahut kam hai", "वज़न भी बहुत कम है",
        "wajan theek hai", "वज़न ठीक है", "baby",
    ),
    "chest_indrawing": (
        "bachche ki pasli chal rahi hai", "बच्चे की पसली चल रही है",
        "pasli bhi chal rahi hai", "पसली भी चल रही है",
        "pasli nahi chal rahi", "पसली नहीं चल रही", "baby",
    ),
    "low_bp": (
        "BP bahut kam hai", "बीपी बहुत कम है",
        "BP bhi bahut kam hai", "बीपी भी बहुत कम है",
        "BP theek hai", "बीपी ठीक है", "bare",
    ),
    "severe_anaemia": (
        "khoon ki bahut kami hai", "खून की बहुत कमी है",
        "khoon ki bahut kami bhi hai", "खून की बहुत कमी भी है",
        "khoon ki kami nahi hai", "खून की कमी नहीं है", "mother",
    ),
    "breathlessness": (
        "saans lene mein takleef hai", "साँस लेने में तकलीफ़ है",
        "saans lene mein takleef bhi hai", "साँस लेने में तकलीफ़ भी है",
        "saans lene mein takleef nahi hai", "साँस लेने में तकलीफ़ नहीं है", "ko",
    ),
    "persistent_vomiting": (
        "baar baar ulti ho rahi hai", "बार बार उल्टी हो रही है",
        "baar baar ulti bhi ho rahi hai", "बार बार उल्टी भी हो रही है",
        "baar baar ulti nahi ho rahi", "बार बार उल्टी नहीं हो रही", "ko",
    ),
    "water_leaking": (
        "paani toot kar beh raha hai", "पानी टूटकर बह रहा है",
        "paani toot kar bhi beh raha hai", "पानी टूटकर भी बह रहा है",
        "paani nahi beh raha", "पानी नहीं बह रहा", "ko",
    ),
    "heavy_bleeding": (
        "bahut zyada khoon aa raha hai", "बहुत ज़्यादा खून आ रहा है",
        "bahut zyada khoon bhi aa raha hai", "बहुत ज़्यादा खून भी आ रहा है",
        "zyada khoon nahi aa raha", "ज़्यादा खून नहीं आ रहा", "ko",
    ),
    "baby_fits": (
        "bachche ko daure pad rahe hain", "बच्चे को दौरे पड़ रहे हैं",
        "bachche ko daure bhi pad rahe hain", "बच्चे को दौरे भी पड़ रहे हैं",
        "daure nahi pad rahe", "दौरे नहीं पड़ रहे", "baby",
    ),
    "weak_cry": (
        "bachche ka rona kamzor hai", "बच्चे का रोना कमज़ोर है",
        "rona bhi kamzor hai", "रोना भी कमज़ोर है",
        "rona theek hai", "रोना ठीक है", "baby",
    ),
    "baby_bleeding": (
        "bachche ki naak, munh ya potty se khoon aa raha hai", "बच्चे की नाक, मुँह या पॉटी से खून आ रहा है",
        "naak, munh ya potty se khoon bhi aa raha hai", "नाक, मुँह या पॉटी से खून भी आ रहा है",
        "khoon nahi aa raha", "खून नहीं आ रहा", "baby",
    ),
    "cord_bleeding": (
        "naal se khoon aa raha hai", "नाल से खून आ रहा है",
        "naal se khoon bhi aa raha hai", "नाल से खून भी आ रहा है",
        "naal se khoon nahi aa raha", "नाल से खून नहीं आ रहा", "bare",
    ),
    "many_pustules": (
        "bachche ke badan par bahut phunsiyan hain", "बच्चे के बदन पर बहुत फुंसियाँ हैं",
        "bahut phunsiyan bhi hain", "बहुत फुंसियाँ भी हैं",
        "phunsiyan nahi hain", "फुंसियाँ नहीं हैं", "baby",
    ),
    "eye_pus": (
        "bachche ki aankh mein peep hai", "बच्चे की आँख में पीप है",
        "aankh mein peep bhi hai", "आँख में पीप भी है",
        "aankh mein peep nahi hai", "आँख में पीप नहीं है", "baby",
    ),
}

# Service clauses with grammatical gender agreement (गोली f -> दी है, टीका m -> दिया है, सलाह f -> दी है, पर्ची f -> दी है).
# Each entry: (kind, item_ro, item_hi, verb_ro, verb_hi, verb_short_ro, verb_short_hi)
# kind: "dative" ("aapne <obj> <item> <verb>"), "poss_m" ("aapne <poss_m> <item> <verb>"), "state_f" ("<poss_f> <item> <verb>")
_SERVICE_GRAMMAR = {
    "ifa_tablets": ("dative", "iron ki goli", "आयरन की गोली", "di hai", "दी है", "bhi di hai", "भी दी है"),
    "tt_injection": ("dative", "TT ka tika", "टीटी का टीका", "diya hai", "दिया है", "bhi diya hai", "भी दिया है"),
    "vaccine_given": ("dative", "tika", "टीका", "diya hai", "दिया है", "bhi diya hai", "भी दिया है"),
    "bp_check": ("poss_m", "BP", "बीपी", "check kiya hai", "जाँचा है", "bhi check kiya hai", "भी जाँचा है"),
    "weight_check": ("poss_m", "wajan", "वज़न", "liya hai", "लिया है", "bhi liya hai", "भी लिया है"),
    "fp_counselling": ("dative", "parivar niyojan ki salah", "परिवार नियोजन की सलाह", "di hai", "दी है", "bhi di hai", "भी दी है"),
    "fp_service_done": ("state_f", "parivar niyojan ki seva", "परिवार नियोजन की सेवा", "ho gayi hai", "हो गई है", "bhi ho gayi hai", "भी हो गई है"),
    "referral_slip": ("dative", "referral ki parchi", "रेफ़रल की पर्ची", "di hai", "दी है", "bhi di hai", "भी दी है"),
}

_OTHER_CLAUSES = {
    "dizziness": ("chakkar aa rahe hain", "चक्कर आ रहे हैं", "chakkar bhi aa rahe hain", "चक्कर भी आ रहे हैं"),
    "vomiting": ("ulti ho rahi hai", "उल्टी हो रही है", "ulti bhi ho rahi hai", "उल्टी भी हो रही है"),
    "diarrhoea": ("dast ho rahe hain", "दस्त हो रहे हैं", "dast bhi ho rahe hain", "दस्त भी हो रहे हैं"),
    "cough": ("khansi hai", "खाँसी है", "khansi bhi hai", "खाँसी भी है"),
    "cold": ("sardi-zukaam hai", "सर्दी-ज़ुकाम है", "sardi-zukaam bhi hai", "सर्दी-ज़ुकाम भी है"),
    "weakness": ("kamzori hai", "कमज़ोरी है", "kamzori bhi hai", "कमज़ोरी भी है"),
    "anaemia": ("khoon ki kami hai", "खून की कमी है", "khoon ki kami bhi hai", "खून की कमी भी है"),
    "rash": ("shareer par daane hain", "शरीर पर दाने हैं", "daane bhi hain", "दाने भी हैं"),
    "ors_given": ("aapne ORS diya hai", "आपने ओआरएस दिया है", "ORS bhi diya hai", "ओआरएस भी दिया है"),
    "zinc_given": ("aapne zinc ki goli di hai", "आपने ज़िंक की गोली दी है", "zinc ki goli bhi di hai", "ज़िंक की गोली भी दी है"),
    "delivered": ("delivery ho gayi hai", "डिलीवरी हो गई है", "delivery bhi ho gayi hai", "डिलीवरी भी हो गई है"),
    "home_delivery": ("delivery ghar par hui hai", "डिलीवरी घर पर हुई है", "delivery ghar par hui hai", "डिलीवरी घर पर हुई है"),
    "csection": ("delivery operation se hui hai", "डिलीवरी ऑपरेशन से हुई है", "delivery operation se hui hai", "डिलीवरी ऑपरेशन से हुई है"),
}

# Varied missing-field questions (respectful "aap" register, never repeat identical wording twice in a row).
_QUESTION_VARIANTS = {
    "beneficiary": (
        ("Kiske ghar se aa rahi hain?", "किसके घर से आ रही हैं?"),
        ("Ye kis mahila ya parivar ki jaanch hai?", "ये किस महिला या परिवार की जाँच है?"),
        ("Kripaya naam bataiye, kiske ghar gayi thin?", "कृपया नाम बताइए, किसके घर गई थीं?"),
    ),
    "visit_type": (
        ("Wahan kya jaanch ya seva di gayi?", "वहाँ क्या जाँच या सेवा दी गई?"),
        ("Is ghar mein kya kaam hua — jaanch, tika ya salah?", "इस घर में क्या काम हुआ — जाँच, टीका या सलाह?"),
        ("Aapne wahan kya dekha ya kya seva di?", "आपने वहाँ क्या देखा या क्या सेवा दी?"),
    ),
    "pregnancy_month": (
        ("Unka kaunsa mahina chal raha hai?", "उनका कौन सा महीना चल रहा है?"),
        ("Wo kitne mahine se garbhvati hain?", "वो कितने महीने से गर्भवती हैं?"),
        ("Garbh ka kaunsa mahina hai, bataiye?", "गर्भ का कौन सा महीना है, बताइए?"),
    ),
    "child_age_days": (
        ("Bachcha abhi kitne din ka hai?", "बच्चा अभी कितने दिन का है?"),
        ("Bachche ka janm kitne din pehle hua tha?", "बच्चे का जन्म कितने दिन पहले हुआ था?"),
        ("Aaj bachche ka kaunsa din hai?", "आज बच्चे का कौन सा दिन है?"),
    ),
}
_QUESTIONS = {key: variants[0] for key, variants in _QUESTION_VARIANTS.items()}

# Varied honest "samjhi nahi" replies (respectful "aap" register).
UNCLEAR_VARIANTS = (
    (
        "Samjhi nahi. Kiske ghar ki baat hai? Ek baar phir bataiye.",
        "समझी नहीं। किसके घर की बात है? एक बार फिर बताइए।",
    ),
    (
        "Maaf kijiye, theek se samjhi nahi. Kiske ghar gayi thin?",
        "माफ़ कीजिए, ठीक से समझी नहीं। किसके घर गई थीं?",
    ),
    (
        "Awaaz saaf samjhi nahi. Kripaya naam aur jaanch phir se bataiye.",
        "आवाज़ साफ़ समझी नहीं। कृपया नाम और जाँच फिर से बताइए।",
    ),
)

# Varied save confirmations (plain, claim-added, condition-pending).
_VISIT_KIND_PLAIN = {
    "ANC": ("garbh ki jaanch", "गर्भ की जाँच"),
    "HBNC": ("navjaat ki dekhbhal", "नवजात की देखभाल"),
    "IMMUNISATION": ("tikakaran", "टीकाकरण"),
    "FP_REFERRAL": ("parivar niyojan", "परिवार नियोजन"),
    "OTHER": ("ghar ki jaanch", "घर की जाँच"),
}

SAVE_PLAIN_VARIANTS = (
    ("Theek hai, register mein likh liya.", "ठीक है, रजिस्टर में लिख लिया।"),
    ("Ji, ye jaanch darj ho gayi hai.", "जी, ये जाँच दर्ज हो गई है।"),
    ("Achha, likh liya hai.", "अच्छा, लिख लिया है।"),
)
SAVE_CLAIM_VARIANTS = (
    ("Likh liya, {kind_ro} ka claim bhi jud gaya hai.", "लिख लिया, {kind_hi} का क्लेम भी जुड़ गया है।"),
    ("Ji, darj ho gaya. {kind_ro} ki rashi claim mein jud gayi.", "जी, दर्ज हो गया। {kind_hi} की राशि क्लेम में जुड़ गई।"),
    ("Theek hai, likh liya. Aapka {kind_ro} claim lag gaya hai.", "ठीक है, लिख लिया। आपका {kind_hi} क्लेम लग गया है।"),
)
SAVE_PENDING_VARIANTS = (
    ("Likh liya. {name} {cond_ro}.", "लिख लिया। {name_hi} {cond_hi}।"),
    ("Ji, darj kar diya. {name} {cond_ro}.", "जी, दर्ज कर दिया। {name_hi} {cond_hi}।"),
    ("Theek hai, likh liya. Yaad rakhiye, {name} {cond_ro}.", "ठीक है, लिख लिया। याद रखिए, {name_hi} {cond_hi}।"),
)


def _pair(text: str, speech: str) -> dict:
    return {"text": text, "speech": speech}


def pick_variant(variants: tuple[tuple[str, str], ...], *, last_text: str | None = None,
                 last_speech: str | None = None, preferred: int = 0) -> tuple[str, str]:
    """Choose a variant from `variants` that never matches the immediately preceding wording."""
    if not variants:
        return ("", "")
    start = preferred % len(variants)
    for offset in range(len(variants)):
        cand = variants[(start + offset) % len(variants)]
        if (last_text is not None and cand[0] == last_text) or (last_speech is not None and cand[1] == last_speech):
            continue
        return cand
    return variants[start]


def unclear_reply(*, last_reply: dict | None = None, index: int = 0) -> dict:
    last_text = (last_reply or {}).get("text")
    last_speech = (last_reply or {}).get("speech")
    text, speech = pick_variant(UNCLEAR_VARIANTS, last_text=last_text, last_speech=last_speech, preferred=index)
    return _pair(text, speech)


def save_confirmation(visit_type: str, lines: list[dict], *, last_reply: dict | None = None, index: int = 0) -> dict:
    last_text = (last_reply or {}).get("text")
    last_speech = (last_reply or {}).get("speech")
    kind_ro, kind_hi = _VISIT_KIND_PLAIN.get(visit_type, _VISIT_KIND_PLAIN["OTHER"])
    if any(line.get("status") == "awaiting_anm" for line in lines):
        candidates = tuple(
            (t.format(kind_ro=kind_ro), s.format(kind_hi=kind_hi))
            for t, s in SAVE_CLAIM_VARIANTS
        )
    elif lines:
        line = lines[0]
        candidates = tuple(
            (
                t.format(name=line["name"], cond_ro=line.get("condition") or ""),
                s.format(name_hi=line["name_hi"], cond_hi=line.get("condition_hi") or ""),
            )
            for t, s in SAVE_PENDING_VARIANTS
        )
    else:
        candidates = SAVE_PLAIN_VARIANTS
    text, speech = pick_variant(candidates, last_text=last_text, last_speech=last_speech, preferred=index)
    return _pair(text, speech)


def strip_readback_closer(reply: dict) -> dict:
    text, speech = reply["text"], reply["speech"]
    for closer_ro, closer_hi in READBACK_CLOSERS:
        if text.endswith(" " + closer_ro):
            text = text[:-(len(closer_ro) + 1)]
        elif text.endswith(closer_ro):
            text = text[:-len(closer_ro)].rstrip()
        if speech.endswith(" " + closer_hi):
            speech = speech[:-(len(closer_hi) + 1)]
        elif speech.endswith(closer_hi):
            speech = speech[:-len(closer_hi)].rstrip()
    return _pair(text, speech)


def detect_readback_parts(reply: dict) -> tuple[str, str]:
    """Return (opener_speech, closer_speech) detected from a rendered readback for no-repeat rotation."""
    speech = (reply or {}).get("speech") or ""
    opener = ""
    for _, op_hi in READBACK_OPENERS:
        if op_hi and speech.startswith(op_hi):
            opener = op_hi
            break
    closer = ""
    for _, cl_hi in READBACK_CLOSERS:
        if cl_hi and speech.endswith(cl_hi):
            closer = cl_hi
            break
    return opener, closer


def enforce_single_question(reply: dict) -> dict:
    """Guarantee at most one question mark per turn (replace earlier '?' with sentence stops)."""
    def trim(s: str, stop: str) -> str:
        if s.count("?") <= 1:
            return s
        parts = s.split("?")
        return stop.join(parts[:-1]) + "?" + parts[-1]

    return _pair(trim(reply["text"], "."), trim(reply["speech"], "।"))


def _spoken_number(value: int | float) -> tuple[str, str]:
    """Natural spoken Hindi & Hinglish numbers: 2.5 -> ढाई, 1.5 -> डेढ़, 9.5 -> साढ़े नौ, 130 -> एक सौ तीस."""
    fval = float(value)
    if fval == int(fval):
        n = int(fval)
        return str(n), number_words_hi(n)
    whole = int(fval)
    tenth = round((fval - whole) * 10)
    if tenth == 5:
        if whole == 1:
            return "dedh (1.5)", "डेढ़"
        if whole == 2:
            return "dhai (2.5)", "ढाई"
        if 3 <= whole <= 99:
            return f"saade {number_words_roman(whole)} ({whole}.5)", f"साढ़े {number_words_hi(whole)}"
    return f"{fval:g}", f"{number_words_hi(whole)} पॉइंट {number_words_hi(tenth)}"


def _bp_spoken(readings: dict) -> tuple[str, str]:
    sys = readings["bp_sys"]
    if "bp_dia" in readings:
        dia = readings["bp_dia"]
        return f"{sys}/{dia}", f"{number_words_hi(sys)} बाय {number_words_hi(dia)}"
    return str(sys), number_words_hi(sys)


def _temp_spoken(temp: float) -> tuple[str, str]:
    fval = float(temp)
    if fval == int(fval):
        n = int(fval)
        return str(n), number_words_hi(n)
    whole = int(fval)
    tenth = round((fval - whole) * 10)
    return f"{fval:g}", f"{number_words_hi(whole)} पॉइंट {number_words_hi(tenth)}"


def child_age(days: int) -> tuple[str, str]:
    """Age for "... ka bachcha": newborns (< 60 days) in days, older children in months/years."""
    if days < 60:
        return f"{number_words_roman(days)} ({days}) din", f"{number_words_hi(days)} दिन"
    years, months = divmod(round(days * 12 / 365), 12)
    if not years:
        return f"{number_words_roman(months)} ({months}) mahine", f"{number_words_hi(months)} महीने"
    text = [f"{number_words_roman(years)} saal"] + ([f"{number_words_roman(months)} mahine"] if months else [])
    speech = [f"{number_words_hi(years)} साल"] + ([f"{number_words_hi(months)} महीने"] if months else [])
    return " ".join(text), " ".join(speech)


def _join(items: list[str], conjunction: str) -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {conjunction} {items[-1]}"


def _person_ref(fields: dict, household: dict | None) -> dict:
    """Resolve first name + honorific 'जी' and whether the household itself is a child."""
    raw_ro = (fields.get("beneficiary_name") or (household or {}).get("name") or "").strip()
    raw_hi = ((household or {}).get("name_hi") or raw_ro).strip()
    first_ro = raw_ro.split()[0] if raw_ro else ""
    first_hi = raw_hi.split()[0] if raw_hi else ""
    tokens_lower = {w.casefold() for w in raw_ro.split()} | set(raw_hi.split())
    has_adult_surname = bool(tokens_lower & _ADULT_SURNAMES)
    category = (household or {}).get("category")
    visit_type = fields.get("visit_type")
    is_child_named = bool(
        first_ro and not has_adult_surname and (
            category == "child"
            or (household is None and visit_type == "IMMUNISATION" and fields.get("child_age_days") is not None)
        )
    )
    if not first_ro:
        return {"has_name": False, "is_child_named": False, "ref_ro": "", "ref_hi": ""}
    if is_child_named:
        return {"has_name": True, "is_child_named": True, "ref_ro": first_ro, "ref_hi": first_hi}
    return {"has_name": True, "is_child_named": False, "ref_ro": f"{first_ro} ji", "ref_hi": f"{first_hi} जी"}


def _active_danger(fields: dict) -> tuple[str | None, list[str], str]:
    """Identify the primary clinical danger lead for readback ordering.

    Returns (primary_kind, consumed_symptoms, target) where target is 'phc' | 'sncu' | 'counsel'.
    """
    visit_type = fields.get("visit_type")
    symptoms = list(fields.get("symptoms") or ())
    readings = fields.get("readings") or {}
    sym_set = set(symptoms)
    age = fields.get("child_age_days")

    if visit_type == "ANC":
        if "high_bp" in sym_set:
            return "high_bp", ["high_bp"], "phc"
        if "bleeding" in sym_set:
            return "bleeding", ["bleeding"], "phc"
        if "fits" in sym_set:
            return "fits", ["fits"], "phc"
        if "swelling" in sym_set and "headache" in sym_set:
            return "swelling_headache", ["swelling", "headache"], "phc"
        if "swelling" in sym_set and "blurred_vision" in sym_set:
            return "swelling_blurred", ["swelling", "blurred_vision"], "phc"
        if "high_fever" in sym_set:
            return "high_fever", ["high_fever"], "phc"
        if "severe_abdominal_pain" in sym_set:
            return "severe_abdominal_pain", ["severe_abdominal_pain"], "phc"
        if "reduced_fetal_movement" in sym_set:
            return "reduced_fetal_movement", ["reduced_fetal_movement"], "phc"
        if "low_bp" in sym_set:
            return "low_bp", ["low_bp"], "phc"
        if "headache" in sym_set and "blurred_vision" in sym_set:
            return "headache_blurred", ["headache", "blurred_vision"], "phc"
        for code in ("severe_anaemia", "breathlessness", "persistent_vomiting", "water_leaking"):
            if code in sym_set:
                return code, [code], "phc"
    elif visit_type in {"HBNC", "IMMUNISATION"}:
        # Postpartum mother danger rules (HBNC checks both mother and baby).
        if visit_type == "HBNC":
            if "fits" in sym_set:
                return "pnc_fits", ["fits"], "phc"
            if "high_fever" in sym_set or (readings.get("mother_temp_f") or 0) > 102:
                consumed = [c for c in ("high_fever", "maternal_fever") if c in sym_set]
                return "pnc_high_fever", consumed, "phc"
            if "excess_pads" in sym_set:
                return "excess_pads", ["excess_pads"], "phc"
            if "foul_discharge" in sym_set and (sym_set & {"maternal_fever", "high_fever", "fever"}):
                consumed = [c for c in ("foul_discharge", "maternal_fever", "high_fever", "fever") if c in sym_set]
                return "pnc_sepsis", consumed, "phc"
            if "heavy_bleeding" in sym_set:
                return "heavy_bleeding", ["heavy_bleeding"], "phc"
            if "high_bp" in sym_set:
                return "pnc_high_bp", ["high_bp"], "phc"
            for code in ("low_bp", "severe_anaemia", "breathlessness"):
                if code in sym_set:
                    return code, [code], "phc"
            if "severe_abdominal_pain" in sym_set:
                return "pnc_abdominal_pain", ["severe_abdominal_pain"], "phc"
            if "headache" in sym_set and "blurred_vision" in sym_set:
                return "headache_blurred", ["headache", "blurred_vision"], "phc"
        # Newborn danger signs that have no reading behind them.
        for code in ("baby_fits", "weak_cry", "baby_bleeding", "cord_bleeding"):
            if code in sym_set:
                return code, [code], "phc"
        # Newborn danger rules.
        if "chest_indrawing" in sym_set:
            return "chest_indrawing", ["chest_indrawing"], "sncu"
        if "very_low_weight" in sym_set:
            return "very_low_weight", ["very_low_weight"], "sncu"
        if "low_feeding" in sym_set:
            return "low_feeding", ["low_feeding"], "sncu"
        if "fever" in sym_set:
            return "newborn_fever", ["fever"], "phc"
        if "not_feeding" in sym_set:
            return "not_feeding", ["not_feeding"], "phc"
        if "fast_breathing" in sym_set:
            return "fast_breathing", ["fast_breathing"], "phc"
        if "cold_body" in sym_set:
            return "cold_body", ["cold_body"], "phc"
        if "lethargy" in sym_set:
            return "lethargy", ["lethargy"], "phc"
        if "umbilical_infection" in sym_set:
            return "umbilical_infection", ["umbilical_infection"], "phc"
        if "jaundice" in sym_set and age is not None and (age <= 1 or 14 <= age <= 42):
            return "jaundice", ["jaundice"], "phc"
        if "persistent_vomiting" in sym_set:
            return "baby_vomiting", ["persistent_vomiting"], "phc"
        for code in ("many_pustules", "eye_pus"):
            if code in sym_set:
                return code, [code], "phc"
        if "low_urine" in sym_set:
            return "low_urine", ["low_urine"], "counsel"
    return None, [], ""


# Danger kinds that need no reading: (the rule's first sentence, without "khatre ka sanket hai", who is sent to the PHC).
# The finding is word for word the first sentence of the rule in data/danger_rules.json, so the baked clip is reused.
_RULE_LEADS = {
    "low_bp": ("BP bahut kam hona", "बीपी बहुत कम होना", "mother"),
    "pnc_high_bp": ("Prasav ke baad BP zyada hona", "प्रसव के बाद बीपी ज़्यादा होना", "mother"),
    "severe_anaemia": ("Hb 7 se kam hona", "एचबी सात से कम होना", "mother"),
    "breathlessness": ("Saans lene mein takleef", "साँस लेने में तकलीफ़", "mother"),
    "persistent_vomiting": ("Har baar ulti ho jana", "हर बार उल्टी हो जाना", "mother"),
    "water_leaking": ("Pregnancy mein paani toot kar behna", "गर्भावस्था में पानी टूटकर बहना", "mother"),
    "headache_blurred": ("Sir dard ke saath dhundhla dikhna", "सिर दर्द के साथ धुंधला दिखना", "mother"),
    "pnc_abdominal_pain": ("Prasav ke baad pet mein tez dard", "प्रसव के बाद पेट में तेज़ दर्द", "mother"),
    "heavy_bleeding": ("Prasav ke baad bahut zyada khoon aana", "प्रसव के बाद बहुत ज़्यादा खून आना", "mother"),
    "baby_fits": ("Bachche ko daure padna", "बच्चे को दौरे पड़ना", "baby"),
    "weak_cry": ("Bachche ka rona kamzor ya band hona", "बच्चे का रोना कमज़ोर या बंद होना", "baby"),
    "baby_vomiting": ("Bachche ko baar baar ulti hona", "बच्चे को बार बार उल्टी होना", "baby"),
    "baby_bleeding": ("Bachche ki naak munh ya potty se khoon aana", "बच्चे की नाक मुँह या पॉटी से खून आना", "baby"),
    "cord_bleeding": ("Naal se khoon aana", "नाल से खून आना", "baby"),
    "many_pustules": ("Bachche ke badan par bahut phunsiyan ya bada phoda", "बच्चे के बदन पर बहुत फुंसियाँ या बड़ा फोड़ा", "baby"),
    "eye_pus": ("Bachche ki aankh mein peep", "बच्चे की आँख में पीप", "baby"),
}


def _danger_lead(kind: str, person: dict, readings: dict) -> tuple[tuple[str, str], tuple[str, str], set[str]]:
    """Build (finding_sentence, reason_and_action_sentence, consumed_reading_keys) for a danger lead."""
    has_name = person["has_name"]
    ref_ro, ref_hi = person["ref_ro"], person["ref_hi"]
    is_child = person["is_child_named"]
    consumed_readings: set[str] = set()

    def mother_ka():
        return (f"{ref_ro} ka", f"{ref_hi} का") if has_name else ("Unka", "उनका")

    def mother_ko():
        return (f"{ref_ro} ko", f"{ref_hi} को") if has_name else ("Unhe", "उन्हें")

    def baby_ko():
        if not has_name:
            return ("Bachche ko", "बच्चे को")
        return (f"{ref_ro} ko", f"{ref_hi} को") if is_child else (f"{ref_ro} ke bachche ko", f"{ref_hi} के बच्चे को")

    def baby_ka():
        if not has_name:
            return ("Bachche ka", "बच्चे का")
        return (f"{ref_ro} ka", f"{ref_hi} का") if is_child else (f"{ref_ro} ke bachche ka", f"{ref_hi} के बच्चे का")

    def baby_ki():
        if not has_name:
            return ("Bachche ki", "बच्चे की")
        return (f"{ref_ro} ki", f"{ref_hi} की") if is_child else (f"{ref_ro} ke bachche ki", f"{ref_hi} के बच्चे की")

    def baby_nom():
        if not has_name:
            return ("Bachcha", "बच्चा")
        return (ref_ro, ref_hi) if is_child else (f"{ref_ro} ka bachcha", f"{ref_hi} का बच्चा")

    if kind in _RULE_LEADS:
        cond_ro, cond_hi, who = _RULE_LEADS[kind]
        sign = (" khatre ka sanket hai", " ख़तरे का संकेत है")
        ko_ro, ko_hi = mother_ko() if who == "mother" else baby_ko()
        action = (f"{ko_ro} aaj hi PHC le jaiye", f"{ko_hi} आज ही पीएचसी ले जाइए")
        return (f"{cond_ro}{sign[0]}", f"{cond_hi}{sign[1]}"), action, consumed_readings

    if kind == "high_bp":
        ka_ro, ka_hi = mother_ka()
        if "bp_sys" in readings:
            consumed_readings.update({"bp_sys", "bp_dia"})
            bp_ro, bp_hi = _bp_spoken(readings)
            finding = (f"{ka_ro} BP {bp_ro} aaya hai", f"{ka_hi} बीपी {bp_hi} आया है")
            action = ("Ye zyada hai, khatre ka sanket hai, unhe aaj hi PHC le jaiye",
                      "ये ज़्यादा है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए")
        else:
            finding = (f"{ka_ro} BP zyada hai", f"{ka_hi} बीपी ज़्यादा है")
            action = ("Garbhavastha mein BP zyada hona khatre ka sanket hai, unhe aaj hi PHC le jaiye",
                      "गर्भावस्था में बीपी ज़्यादा होना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए")
        return finding, action, consumed_readings

    if kind == "bleeding":
        ko_ro, ko_hi = mother_ko()
        return (
            (f"{ko_ro} khoon aa raha hai", f"{ko_hi} खून आ रहा है"),
            ("Garbhavastha mein khoon aana khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "गर्भावस्था में खून आना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "fits":
        ko_ro, ko_hi = mother_ko()
        return (
            (f"{ko_ro} daure pade hain", f"{ko_hi} दौरे पड़े हैं"),
            ("Garbhavastha mein daure padna khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "गर्भावस्था में दौरे पड़ना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "swelling_headache":
        ko_ro, ko_hi = mother_ko()
        return (
            (f"{ko_ro} pairon mein sujan aur sir dard hai", f"{ko_hi} पैरों में सूजन और सिर दर्द है"),
            ("Garbhavastha mein sujan aur sir dard khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "गर्भावस्था में सूजन और सिर दर्द ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "swelling_blurred":
        ko_ro, ko_hi = mother_ko()
        return (
            (f"{ko_ro} pairon mein sujan aur dhundhla dikh raha hai", f"{ko_hi} पैरों में सूजन और धुंधला दिख रहा है"),
            ("Garbhavastha mein ye khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "गर्भावस्था में ये ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "high_fever":
        ko_ro, ko_hi = mother_ko()
        if "temp_f" in readings:
            consumed_readings.add("temp_f")
            t_ro, t_hi = _temp_spoken(readings["temp_f"])
            finding = (f"{ko_ro} bukhar {t_ro} tha", f"{ko_hi} बुखार {t_hi} था")
            action = ("Ye tez bukhar hai, khatre ka sanket hai, unhe aaj hi PHC le jaiye",
                      "ये तेज़ बुखार है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए")
        else:
            finding = (f"{ko_ro} tez bukhar hai", f"{ko_hi} तेज़ बुखार है")
            action = ("Garbhavastha mein tez bukhar khatre ka sanket hai, unhe aaj hi PHC le jaiye",
                      "गर्भावस्था में तेज़ बुखार ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए")
        return finding, action, consumed_readings

    if kind == "severe_abdominal_pain":
        ko_ro, ko_hi = mother_ko()
        return (
            (f"{ko_ro} pet mein tez dard hai", f"{ko_hi} पेट में तेज़ दर्द है"),
            ("Garbhavastha mein pet mein tez dard khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "गर्भावस्था में पेट में तेज़ दर्द ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "reduced_fetal_movement":
        ka_ro, ka_hi = (f"{ref_ro} ke", f"{ref_hi} के") if has_name else ("Unke", "उनके")
        return (
            (f"{ka_ro} pet mein bachche ki halchal kam hai", f"{ka_hi} पेट में बच्चे की हलचल कम है"),
            ("Ye khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "ये ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "pnc_fits":
        ko_ro, ko_hi = mother_ko()
        return (
            (f"{ko_ro} daure pade hain", f"{ko_hi} दौरे पड़े हैं"),
            ("Prasav ke baad daure padna khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "प्रसव के बाद दौरे पड़ना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "pnc_high_fever":
        ko_ro, ko_hi = mother_ko()
        if "mother_temp_f" in readings:
            consumed_readings.add("mother_temp_f")
            t_ro, t_hi = _temp_spoken(readings["mother_temp_f"])
            finding = (f"{ko_ro} bukhar {t_ro} tha", f"{ko_hi} बुखार {t_hi} था")
        else:
            finding = (f"{ko_ro} tez bukhar hai", f"{ko_hi} तेज़ बुखार है")
        return (
            finding,
            ("Prasav ke baad tez bukhar khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "प्रसव के बाद तेज़ बुखार ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "excess_pads":
        ke_ro, ke_hi = (f"{ref_ro} ke", f"{ref_hi} के") if has_name else ("Maa ke", "माँ के")
        if "pads_per_day" in readings:
            consumed_readings.add("pads_per_day")
            n = readings["pads_per_day"]
            finding = (f"{ke_ro} din mein {n} pad bheeg rahe hain", f"{ke_hi} दिन में {number_words_hi(n)} पैड भीग रहे हैं")
        else:
            finding = (f"{ke_ro} din mein paanch se zyada pad bheeg rahe hain", f"{ke_hi} दिन में पाँच से ज़्यादा पैड भीग रहे हैं")
        return (
            finding,
            ("Ye zyada hai, khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "ये ज़्यादा है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "pnc_sepsis":
        ko_ro, ko_hi = mother_ko()
        if "mother_temp_f" in readings:
            consumed_readings.add("mother_temp_f")
        return (
            (f"{ko_ro} badboodar srav aur bukhar hai", f"{ko_hi} बदबूदार स्राव और बुखार है"),
            ("Ye khatre ka sanket hai, unhe aaj hi PHC le jaiye",
             "ये ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "chest_indrawing":
        ki_ro, ki_hi = baby_ki()
        return (
            (f"{ki_ro} pasli chal rahi hai", f"{ki_hi} पसली चल रही है"),
            ("Ye khatre ka sanket hai, bachche ko aaj hi SNCU le jaiye",
             "ये ख़तरे का संकेत है, बच्चे को आज ही एसएनसीयू ले जाइए"),
            consumed_readings,
        )

    if kind == "very_low_weight":
        ka_ro, ka_hi = baby_ka()
        if "weight_kg" in readings:
            consumed_readings.add("weight_kg")
            w_ro, w_hi = _spoken_number(readings["weight_kg"])
            finding = (f"{ka_ro} wajan {w_ro} kilo hai", f"{ka_hi} वज़न {w_hi} किलो है")
        else:
            finding = (f"{ka_ro} wajan bahut kam hai", f"{ka_hi} वज़न बहुत कम है")
        return (
            finding,
            ("Ye bahut kam hai, khatre ka sanket hai, bachche ko aaj hi SNCU le jaiye",
             "ये बहुत कम है, ख़तरे का संकेत है, बच्चे को आज ही एसएनसीयू ले जाइए"),
            consumed_readings,
        )

    if kind == "low_feeding":
        nom_ro, nom_hi = baby_nom()
        if "feeds_per_day" in readings:
            consumed_readings.add("feeds_per_day")
            n = readings["feeds_per_day"]
            finding = (f"{nom_ro} din mein sirf {n} baar doodh pee raha hai",
                       f"{nom_hi} दिन में सिर्फ़ {number_words_hi(n)} बार दूध पी रहा है")
        else:
            finding = (f"{nom_ro} saat se kam baar doodh pee raha hai", f"{nom_hi} सात से कम बार दूध पी रहा है")
        return (
            finding,
            ("Ye kam hai, khatre ka sanket hai, bachche ko aaj hi SNCU le jaiye",
             "ये कम है, ख़तरे का संकेत है, बच्चे को आज ही एसएनसीयू ले जाइए"),
            consumed_readings,
        )

    if kind == "newborn_fever":
        ko_ro, ko_hi = baby_ko()
        if "temp_f" in readings:
            consumed_readings.add("temp_f")
            t_ro, t_hi = _temp_spoken(readings["temp_f"])
            finding = (f"{ko_ro} bukhar {t_ro} tha", f"{ko_hi} बुखार {t_hi} था")
        else:
            finding = (f"{ko_ro} bukhar hai", f"{ko_hi} बुखार है")
        return (
            finding,
            ("Navjaat ko bukhar khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
             "नवजात को बुखार ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "not_feeding":
        nom_ro, nom_hi = baby_nom()
        return (
            (f"{nom_ro} doodh nahi pee raha hai", f"{nom_hi} दूध नहीं पी रहा है"),
            ("Doodh na peena khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
             "दूध न पीना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "fast_breathing":
        if "rr" in readings:
            consumed_readings.add("rr")
            ki_ro, ki_hi = baby_ki()
            n = readings["rr"]
            finding = (f"{ki_ro} saans {n} prati minute hai", f"{ki_hi} साँस {number_words_hi(n)} प्रति मिनट है")
            action = ("Ye tez hai, khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
                      "ये तेज़ है, ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए")
        else:
            nom_ro, nom_hi = baby_nom()
            finding = (f"{nom_ro} tez saans le raha hai", f"{nom_hi} तेज़ साँस ले रहा है")
            action = ("Tez saans lena khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
                      "तेज़ साँस लेना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए")
        return finding, action, consumed_readings

    if kind == "cold_body":
        ka_ro, ka_hi = baby_ka()
        if "temp_f" in readings:
            consumed_readings.add("temp_f")
            t_ro, t_hi = _temp_spoken(readings["temp_f"])
            finding = (f"{ka_ro} taapmaan {t_ro} tha", f"{ka_hi} तापमान {t_hi} था")
        else:
            finding = (f"{ka_ro} badan thanda hai", f"{ka_hi} बदन ठंडा है")
        return (
            finding,
            ("Badan thanda hona khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
             "बदन ठंडा होना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "lethargy":
        nom_ro, nom_hi = baby_nom()
        return (
            (f"{nom_ro} bahut sust hai", f"{nom_hi} बहुत सुस्त है"),
            ("Bachche ka bahut sust hona khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
             "बच्चे का बहुत सुस्त होना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "umbilical_infection":
        ki_ro, ki_hi = baby_ki()
        return (
            (f"{ki_ro} naabhi mein sankraman hai", f"{ki_hi} नाभि में संक्रमण है"),
            ("Naabhi mein sankraman khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
             "नाभि में संक्रमण ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    if kind == "jaundice":
        nom_ro, nom_hi = baby_nom()
        return (
            (f"{nom_ro} peela pad gaya hai", f"{nom_hi} पीला पड़ गया है"),
            ("Ye peelapan khatre ka sanket hai, bachche ko aaj hi PHC le jaiye",
             "ये पीलापन ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए"),
            consumed_readings,
        )

    # low_urine -> counselling action
    nom_ro, nom_hi = baby_nom()
    if "urine_per_day" in readings:
        consumed_readings.add("urine_per_day")
        n = readings["urine_per_day"]
        finding = (f"{nom_ro} din mein {n} baar peshab kar raha hai",
                   f"{nom_hi} दिन में {number_words_hi(n)} बार पेशाब कर रहा है")
    else:
        finding = (f"{nom_ro} chhe se kam baar peshab kar raha hai", f"{nom_hi} छह से कम बार पेशाब कर रहा है")
    return (
        finding,
        ("Ye kam hai, unhe har do ghante doodh pilane ki salah dijiye",
         "ये कम है, उन्हें हर दो घंटे दूध पिलाने की सलाह दीजिए"),
        consumed_readings,
    )


def _join_clauses(clauses: list[tuple[str, str]], *, use_aur: bool = True) -> tuple[str, str]:
    if not clauses:
        return "", ""
    if len(clauses) == 1:
        return clauses[0]
    if not use_aur:
        return ", ".join(c[0] for c in clauses), ", ".join(c[1] for c in clauses)
    if len(clauses) == 2:
        return f"{clauses[0][0]}, aur {clauses[1][0]}", f"{clauses[0][1]}, और {clauses[1][1]}"
    head_ro = ", ".join(c[0] for c in clauses[:-1])
    head_hi = ", ".join(c[1] for c in clauses[:-1])
    return f"{head_ro}, aur {clauses[-1][0]}", f"{head_hi}, और {clauses[-1][1]}"


def _word_count(text: str) -> int:
    return len([w for w in text.replace(",", " ").split() if w])


def _capitalize_first(text: str) -> str:
    return text[0].upper() + text[1:] if text else text


def _chunk_sentences(clauses: list[tuple[str, str]], *, prefix_aur: bool = False,
                     omit_aur_for_bhi: bool = False, max_words: int = 24) -> list[tuple[str, str]]:
    """Group clauses into natural spoken sentences keeping each sentence under ~20 words."""
    if not clauses:
        return []
    use_aur = not omit_aur_for_bhi
    combined_ro, combined_hi = _join_clauses(clauses, use_aur=use_aur)
    if prefix_aur:
        combined_ro = f"Aur {combined_ro}"
        combined_hi = f"और {combined_hi}"
    if len(clauses) <= 1 or _word_count(combined_hi) <= max_words:
        return [(_capitalize_first(combined_ro), combined_hi)]

    # Split greedily into balanced sentences of <= 20 Hindi words each.
    sentences: list[tuple[str, str]] = []
    idx = 0
    while idx < len(clauses):
        group = [clauses[idx]]
        idx += 1
        while idx < len(clauses):
            cand = [*group, clauses[idx]]
            _, cand_hi = _join_clauses(cand, use_aur=True)
            extra = 1 if (prefix_aur and not sentences) else 0
            if _word_count(cand_hi) + extra <= 20:
                group = cand
                idx += 1
            else:
                break
        ro, hi = _join_clauses(group, use_aur=True)
        if prefix_aur and not sentences:
            ro = f"Aur {ro}"
            hi = f"और {hi}"
        sentences.append((_capitalize_first(ro), hi))
    return sentences


def readback(
    fields: dict,
    household: dict | None,
    *,
    opener: tuple[str, str] | None = None,
    closer: tuple[str, str] | None = None,
    last_opener: str | None = None,
    last_closer: str | None = None,
    negated_symptoms: list[str] | None = None,
    suppress_danger: bool = False,
) -> dict:
    """Realise a visit draft into warm, grammatical Hindi + Hinglish readback sentences.

    `suppress_danger` leaves out the danger lead she has already heard: its reading and symptoms are read as plain facts."""
    person = _person_ref(fields, household)
    has_name = person["has_name"]
    is_child_named = person["is_child_named"]
    ref_ro, ref_hi = person["ref_ro"], person["ref_hi"]

    visit_type = fields.get("visit_type")
    month = fields.get("pregnancy_month")
    days = fields.get("child_age_days")
    readings = fields.get("readings") or {}
    symptoms = list(fields.get("symptoms") or ())
    services = list(fields.get("services_given") or ())
    other = list(fields.get("other") or ())
    negated = list(negated_symptoms if negated_symptoms is not None else (fields.get("negated_symptoms") or ()))

    is_baby_visit = visit_type == "HBNC" or (
        visit_type == "IMMUNISATION" and (not has_name or not is_child_named)
    )

    danger_kind, consumed_danger_symptoms, _ = (None, [], "") if suppress_danger else _active_danger(fields)
    has_danger = danger_kind is not None

    # Context-chosen opener & closer, rotated if last_opener / last_closer would repeat.
    if opener is None:
        preferred_op = 1 if has_danger else (2 if visit_type == "HBNC" else 0)
        opener = pick_variant(READBACK_OPENERS, last_speech=last_opener, preferred=preferred_op)
    if closer is None:
        closer = pick_variant(READBACK_CLOSERS, last_speech=last_closer, preferred=0)

    sentences: list[tuple[str, str]] = []
    mentioned = False
    consumed_readings: set[str] = set()

    # 1. Danger lead comes FIRST (own finding sentence + reason/action sentence).
    if has_danger:
        finding, reason_action, consumed_readings = _danger_lead(danger_kind, person, readings)
        mentioned = has_name
        sentences.append(finding)
        sentences.append(reason_action)

    # Helpers for subject / pronoun selection after first mention.
    def poss_m(for_baby: bool = False) -> tuple[str, str]:
        nonlocal mentioned
        if for_baby:
            if not mentioned and has_name:
                mentioned = True
                return (f"{ref_ro} ka", f"{ref_hi} का") if is_child_named else (f"{ref_ro} ke bachche ka", f"{ref_hi} के बच्चे का")
            return ("uska", "उसका")
        if not mentioned and has_name:
            mentioned = True
            return (f"{ref_ro} ka", f"{ref_hi} का")
        return ("uska", "उसका") if is_child_named else ("unka", "उनका")

    def poss_f(for_baby: bool = False) -> tuple[str, str]:
        nonlocal mentioned
        if for_baby:
            if not mentioned and has_name:
                mentioned = True
                return (f"{ref_ro} ki", f"{ref_hi} की") if is_child_named else (f"{ref_ro} ke bachche ki", f"{ref_hi} के बच्चे की")
            return ("uski", "उसकी")
        if not mentioned and has_name:
            mentioned = True
            return (f"{ref_ro} ki", f"{ref_hi} की")
        return ("uski", "उसकी") if is_child_named else ("unki", "उनकी")

    def dative_obj(for_baby: bool = False) -> tuple[str, str]:
        nonlocal mentioned
        if for_baby:
            if not mentioned and has_name:
                mentioned = True
                return (f"{ref_ro} ko", f"{ref_hi} को") if is_child_named else (f"{ref_ro} ke bachche ko", f"{ref_hi} के बच्चे को")
            return ("use", "उसे") if is_child_named else ("bachche ko", "बच्चे को")
        if not mentioned and has_name:
            mentioned = True
            return (f"{ref_ro} ko", f"{ref_hi} को")
        return ("use", "उसे") if is_child_named else ("unhe", "उन्हें")

    # 2. Life-stage / visit-identity clause.
    rest_clauses: list[tuple[str, str]] = []
    hbnc_lead_sentence: tuple[str, str] | None = None

    if visit_type == "ANC" and month is not None:
        span_ro, span_hi = f"{number_words_roman(month)} ({month}) mahine", f"{number_words_hi(month)} महीने"
        tail_ro = tail_hi = ""
        projection = ages.pregnancy_projection(household) if household else None
        if projection and projection[2] and projection[0] == month:
            # The month is the register's projection, not something she said: say so, so her haan confirms it.
            extra = projection[1]
            said = household["pregnancy_month"]
            if extra:
                span_ro, span_hi = f"{span_ro} {number_words_roman(extra)} ({extra}) din", f"{span_hi} {number_words_hi(extra)} दिन"
            span_ro, span_hi = f"lagbhag {span_ro}", f"लगभग {span_hi}"
            tail_ro = f", pichhli baar {number_words_roman(said)} ({said}) mahine bataya tha"
            tail_hi = f", पिछली बार {number_words_hi(said)} महीने बताया था"
        if not mentioned and has_name:
            mentioned = True
            rest_clauses.append((f"{ref_ro} {span_ro} se garbhvati hain{tail_ro}", f"{ref_hi} {span_hi} से गर्भवती हैं{tail_hi}"))
        elif has_name:
            rest_clauses.append((f"wo {span_ro} ki garbhvati hain{tail_ro}", f"वो {span_hi} की गर्भवती हैं{tail_hi}"))
        else:
            rest_clauses.append((f"{span_ro} ki garbhvati hain{tail_ro}", f"{span_hi} की गर्भवती हैं{tail_hi}"))
    elif visit_type == "HBNC" and days is not None:
        if days in _DAY_ORDINALS:
            ord_ro, ord_hi = _DAY_ORDINALS[days]
            if not mentioned and has_name:
                mentioned = True
                clause = (f"{ref_ro} ke bachche ka aaj {ord_ro} ({days}) din hai", f"{ref_hi} के बच्चे का आज {ord_hi} दिन है")
            else:
                clause = (f"bachche ka aaj {ord_ro} ({days}) din hai", f"बच्चे का आज {ord_hi} दिन है")
        elif days < 60:
            d_ro, d_hi = f"{number_words_roman(days)} ({days})", number_words_hi(days)
            if not mentioned and has_name:
                mentioned = True
                clause = (f"{ref_ro} ka bachcha {d_ro} din ka hai", f"{ref_hi} का बच्चा {d_hi} दिन का है")
            else:
                clause = (f"bachcha {d_ro} din ka hai", f"बच्चा {d_hi} दिन का है")
        else:
            a_ro, a_hi = child_age(days)
            if not mentioned and has_name:
                mentioned = True
                clause = (f"{ref_ro} ka bachcha {a_ro} ka hai", f"{ref_hi} का बच्चा {a_hi} का है")
            else:
                clause = (f"bachcha {a_ro} ka hai", f"बच्चा {a_hi} का है")
        if not has_danger:
            hbnc_lead_sentence = clause
        else:
            rest_clauses.append(clause)
    elif visit_type == "IMMUNISATION" and days is not None:
        a_ro, a_hi = child_age(days)
        if not mentioned and has_name:
            mentioned = True
            if is_child_named:
                rest_clauses.append((f"{ref_ro} ki umar {a_ro} hai", f"{ref_hi} की उम्र {a_hi} है"))
            else:
                rest_clauses.append((f"{ref_ro} ke bachche ki umar {a_ro} hai", f"{ref_hi} के बच्चे की उम्र {a_hi} है"))
        else:
            rest_clauses.append((f"bachche ki umar {a_ro} hai", f"बच्चे की उम्र {a_hi} है"))
        if "vaccine_given" not in services:
            rest_clauses.append(("tikakaran ki jaanch hai", "टीकाकरण की जाँच है"))

    # 3. Negated symptoms (e.g. "बच्चा ठीक से दूध पी रहा है", "सिर दर्द नहीं है").
    for code in negated:
        if code in _SYMPTOM_CLAUSES and code not in symptoms:
            neg_ro, neg_hi = _SYMPTOM_CLAUSES[code][4], _SYMPTOM_CLAUSES[code][5]
            rest_clauses.append((neg_ro, neg_hi))

    # 4. Non-danger readings.
    if "bp_sys" in readings and "bp_sys" not in consumed_readings:
        bp_ro, bp_hi = _bp_spoken(readings)
        pm_ro, pm_hi = poss_m(for_baby=False)
        rest_clauses.append((f"{pm_ro} BP {bp_ro} aaya", f"{pm_hi} बीपी {bp_hi} आया"))

    if "temp_f" in readings and "temp_f" not in consumed_readings:
        t_ro, t_hi = _temp_spoken(readings["temp_f"])
        if readings["temp_f"] > 99:
            if not mentioned and has_name:
                ko_ro, ko_hi = dative_obj(for_baby=is_baby_visit)
                rest_clauses.append((f"{ko_ro} bukhar {t_ro} tha", f"{ko_hi} बुखार {t_hi} था"))
            else:
                rest_clauses.append((f"bukhar {t_ro} tha", f"बुखार {t_hi} था"))
        else:
            pm_ro, pm_hi = poss_m(for_baby=is_baby_visit)
            rest_clauses.append((f"{pm_ro} taapmaan {t_ro} degree tha", f"{pm_hi} तापमान {t_hi} डिग्री था"))

    if "mother_temp_f" in readings and "mother_temp_f" not in consumed_readings:
        t_ro, t_hi = _temp_spoken(readings["mother_temp_f"])
        if readings["mother_temp_f"] > 100:
            rest_clauses.append((f"maa ko bukhar {t_ro} tha", f"माँ को बुखार {t_hi} था"))
        else:
            rest_clauses.append((f"maa ka taapmaan {t_ro} degree tha", f"माँ का तापमान {t_hi} डिग्री था"))

    if "feeds_per_day" in readings and "feeds_per_day" not in consumed_readings:
        n = readings["feeds_per_day"]
        rest_clauses.append((f"bachcha din mein {n} baar doodh pee raha hai",
                             f"बच्चा दिन में {number_words_hi(n)} बार दूध पी रहा है"))

    if "urine_per_day" in readings and "urine_per_day" not in consumed_readings:
        n = readings["urine_per_day"]
        rest_clauses.append((f"bachcha din mein {n} baar peshab kar raha hai",
                             f"बच्चा दिन में {number_words_hi(n)} बार पेशाब कर रहा है"))

    if "pads_per_day" in readings and "pads_per_day" not in consumed_readings:
        n = readings["pads_per_day"]
        rest_clauses.append((f"maa ko din mein {n} pad lag rahe hain",
                             f"माँ को दिन में {number_words_hi(n)} पैड लग रहे हैं"))

    if "rr" in readings and "rr" not in consumed_readings:
        n = readings["rr"]
        pf_ro, pf_hi = poss_f(for_baby=True)
        rest_clauses.append((f"{pf_ro} saans {n} prati minute hai", f"{pf_hi} साँस {number_words_hi(n)} प्रति मिनट है"))

    if "weight_kg" in readings and "weight_kg" not in consumed_readings:
        w_ro, w_hi = _spoken_number(readings["weight_kg"])
        pm_ro, pm_hi = poss_m(for_baby=is_baby_visit)
        rest_clauses.append((f"{pm_ro} wajan {w_ro} kilo hai", f"{pm_hi} वज़न {w_hi} किलो है"))

    if "hb" in readings and "hb" not in consumed_readings:
        hb_ro, hb_hi = _spoken_number(readings["hb"])
        pm_ro, pm_hi = poss_m(for_baby=False)
        rest_clauses.append((f"{pm_ro} Hb {hb_ro} aaya", f"{pm_hi} एचबी {hb_hi} आया"))

    # 5. Remaining positive symptoms (skip ones already covered by danger lead or reading).
    implied = set(reading_symptoms(readings, visit_type))
    extra_symptoms = [
        code for code in symptoms
        if code in _SYMPTOM_CLAUSES and code not in consumed_danger_symptoms and code not in implied
    ]
    used_bhi = False
    for code in extra_symptoms:
        base_ro, base_hi, bhi_ro, bhi_hi, _, _, form = _SYMPTOM_CLAUSES[code]
        add_bhi = bool(sentences or rest_clauses)
        if not mentioned and has_name and form == "ko":
            ko_ro, ko_hi = dative_obj(for_baby=is_baby_visit)
            rest_clauses.append((f"{ko_ro} {base_ro}", f"{ko_hi} {base_hi}"))
        elif add_bhi:
            rest_clauses.append((bhi_ro, bhi_hi))
            used_bhi = True
        else:
            if not mentioned and has_name and form == "bare":
                ko_ro, ko_hi = dative_obj(for_baby=is_baby_visit)
                rest_clauses.append((f"{ko_ro} {base_ro}", f"{ko_hi} {base_hi}"))
            else:
                rest_clauses.append((base_ro, base_hi))

    # 6. Other observations (split clinical notes vs ORS/zinc services).
    other_services = []
    for code in other:
        if code not in _OTHER_CLAUSES:
            continue
        if code in {"ors_given", "zinc_given"}:
            other_services.append(code)
            continue
        base_ro, base_hi, bhi_ro, bhi_hi = _OTHER_CLAUSES[code]
        add_bhi = bool(sentences or rest_clauses)
        if not mentioned and has_name:
            if code == "delivered":
                pf_ro, pf_hi = poss_f(for_baby=False)
                rest_clauses.append((f"{pf_ro} {base_ro}", f"{pf_hi} {base_hi}"))
            elif code in {"home_delivery", "csection"}:
                pf_ro, pf_hi = poss_f(for_baby=False)
                rest_clauses.append((f"{pf_ro} {base_ro}", f"{pf_hi} {base_hi}"))
            else:
                ko_ro, ko_hi = dative_obj(for_baby=is_baby_visit)
                rest_clauses.append((f"{ko_ro} {base_ro}", f"{ko_hi} {base_hi}"))
        elif add_bhi and code not in {"home_delivery", "csection"}:
            rest_clauses.append((bhi_ro, bhi_hi))
            used_bhi = True
        else:
            rest_clauses.append((base_ro, base_hi))

    # 7. Services given (with proper grammatical gender agreement).
    # Don't repeat bp_check / weight_check when the measured reading was already spoken.
    filtered_services = [
        code for code in services
        if code in _SERVICE_GRAMMAR
        and not (code == "bp_check" and "bp_sys" in readings)
        and not (code == "weight_check" and "weight_kg" in readings)
    ]
    aapne_started = False
    for code in filtered_services:
        kind, item_ro, item_hi, verb_ro, verb_hi, verb_bhi_ro, verb_bhi_hi = _SERVICE_GRAMMAR[code]
        service_for_baby = code == "vaccine_given" or (is_baby_visit and code in {"weight_check", "referral_slip"})
        if kind == "state_f":
            pf_ro, pf_hi = poss_f(for_baby=False)
            rest_clauses.append((f"{pf_ro} {item_ro} {verb_ro}", f"{pf_hi} {item_hi} {verb_hi}"))
        elif kind == "poss_m":
            pm_ro, pm_hi = poss_m(for_baby=service_for_baby)
            if aapne_started:
                rest_clauses.append((f"{pm_ro} {item_ro} {verb_bhi_ro}", f"{pm_hi} {item_hi} {verb_bhi_hi}"))
            else:
                aapne_started = True
                rest_clauses.append((f"aapne {pm_ro} {item_ro} {verb_ro}", f"आपने {pm_hi} {item_hi} {verb_hi}"))
        else:  # dative
            if aapne_started:
                rest_clauses.append((f"{item_ro} {verb_bhi_ro}", f"{item_hi} {verb_bhi_hi}"))
            else:
                obj_ro, obj_hi = dative_obj(for_baby=service_for_baby)
                aapne_started = True
                rest_clauses.append((f"aapne {obj_ro} {item_ro} {verb_ro}", f"आपने {obj_hi} {item_hi} {verb_hi}"))

    for code in other_services:
        base_ro, base_hi, bhi_ro, bhi_hi = _OTHER_CLAUSES[code]
        if aapne_started:
            rest_clauses.append((bhi_ro, bhi_hi))
        else:
            aapne_started = True
            rest_clauses.append((base_ro, base_hi))

    if fields.get("referral_made") and "referral_slip" not in services:
        obj_ro, obj_hi = dative_obj(for_baby=is_baby_visit)
        if aapne_started:
            rest_clauses.append(("PHC refer bhi kiya hai", "पीएचसी रेफ़र भी किया है"))
        else:
            rest_clauses.append((f"aapne {obj_ro} PHC refer kiya hai", f"आपने {obj_hi} पीएचसी रेफ़र किया है"))

    # Fallback when only visit_type (or only household name) is present.
    if not sentences and not hbnc_lead_sentence and not rest_clauses:
        if visit_type == "FP_REFERRAL":
            if has_name:
                rest_clauses.append((f"{ref_ro} ke yahan parivar niyojan ki baat hui hai",
                                     f"{ref_hi} के यहाँ परिवार नियोजन की बात हुई है"))
            else:
                rest_clauses.append(("parivar niyojan ki jaanch hai", "परिवार नियोजन की जाँच है"))
        elif visit_type in _VISIT_LABELS:
            v_ro, v_hi = _VISIT_LABELS[visit_type]
            if has_name:
                rest_clauses.append((f"{ref_ro} ki {v_ro} hui hai", f"{ref_hi} की {v_hi} हुई है"))
            else:
                rest_clauses.append((f"{v_ro} hui hai", f"{v_hi} हुई है"))
        elif has_name:
            rest_clauses.append((f"{ref_ro} ke ghar ki jaanch hai", f"{ref_hi} के घर की जाँच है"))
        else:
            return _pair("Wahan kya hua?", "वहाँ क्या हुआ?")

    # 8. Assemble sentences cleanly.
    if hbnc_lead_sentence is not None:
        sentences.append((_capitalize_first(hbnc_lead_sentence[0]), hbnc_lead_sentence[1]))
        if rest_clauses:
            sentences.extend(_chunk_sentences(rest_clauses))
    elif has_danger:
        if rest_clauses:
            # Sample B style: "और वो सात महीने की गर्भवती हैं, पैरों में सूजन भी है।"
            omit_aur = len(rest_clauses) == 2 and used_bhi
            sentences.extend(_chunk_sentences(rest_clauses, prefix_aur=True, omit_aur_for_bhi=omit_aur))
    else:
        sentences.extend(_chunk_sentences(rest_clauses))

    # Apply opener to first sentence.
    op_ro, op_hi = opener
    out_ro: list[str] = []
    out_hi: list[str] = []
    if op_ro.endswith(".") and op_hi.endswith("।"):
        out_ro.append(op_ro)
        out_hi.append(op_hi)
    elif op_ro.endswith(",") and op_hi.endswith(",") and sentences:
        first_ro, first_hi = sentences[0]
        sentences[0] = (f"{op_ro} {first_ro}", f"{op_hi} {first_hi}")

    for s_ro, s_hi in sentences:
        out_ro.append(s_ro if s_ro.endswith((".", "?", "!")) else f"{s_ro}.")
        out_hi.append(s_hi if s_hi.endswith(("।", "?", "!")) else f"{s_hi}।")

    out_ro.append(closer[0])
    out_hi.append(closer[1])
    return _pair(" ".join(out_ro), " ".join(out_hi))


def correction_confirmation(
    old_fields: dict,
    new_fields: dict,
    household: dict | None,
    *,
    last_closer: str | None = None,
) -> dict | None:
    """Confirm ONLY the changed part after a small correction on an already-complete draft.

    Returns None when a full readback is safer (e.g. new danger sign appeared, household/visit_type changed,
    or multiple fields changed at once).
    """
    if not old_fields or not new_fields:
        return None
    if old_fields.get("beneficiary_id") != new_fields.get("beneficiary_id"):
        return None
    if old_fields.get("visit_type") != new_fields.get("visit_type"):
        return None
    # If the correction introduces a new clinical danger sign, always run full danger-first readback!
    old_danger, _, _ = _active_danger(old_fields)
    new_danger, _, _ = _active_danger(new_fields)
    if new_danger and new_danger != old_danger:
        return None

    closer = pick_variant(READBACK_CLOSERS, last_speech=last_closer, preferred=1)
    changes: list[tuple[str, str]] = []

    if old_fields.get("pregnancy_month") != new_fields.get("pregnancy_month") and new_fields.get("pregnancy_month") is not None:
        m = new_fields["pregnancy_month"]
        changes.append((f"{number_words_roman(m)} ({m}) mahine kar diya", f"{number_words_hi(m)} महीने कर दिया"))

    if old_fields.get("child_age_days") != new_fields.get("child_age_days") and new_fields.get("child_age_days") is not None:
        a_ro, a_hi = child_age(new_fields["child_age_days"])
        changes.append((f"bachche ki umar {a_ro} kar di", f"बच्चे की उम्र {a_hi} कर दी"))

    old_r = old_fields.get("readings") or {}
    new_r = new_fields.get("readings") or {}
    if old_r != new_r:
        if old_r.get("temp_f") != new_r.get("temp_f") and "temp_f" in new_r:
            t_ro, t_hi = _temp_spoken(new_r["temp_f"])
            changes.append((f"bukhar {t_ro} kar diya", f"बुखार {t_hi} कर दिया"))
        if old_r.get("mother_temp_f") != new_r.get("mother_temp_f") and "mother_temp_f" in new_r:
            t_ro, t_hi = _temp_spoken(new_r["mother_temp_f"])
            changes.append((f"maa ka bukhar {t_ro} kar diya", f"माँ का बुखार {t_hi} कर दिया"))
        if (old_r.get("bp_sys"), old_r.get("bp_dia")) != (new_r.get("bp_sys"), new_r.get("bp_dia")) and "bp_sys" in new_r:
            bp_ro, bp_hi = _bp_spoken(new_r)
            changes.append((f"BP {bp_ro} kar diya", f"बीपी {bp_hi} कर दिया"))
        if old_r.get("weight_kg") != new_r.get("weight_kg") and "weight_kg" in new_r:
            w_ro, w_hi = _spoken_number(new_r["weight_kg"])
            changes.append((f"wajan {w_ro} kilo kar diya", f"वज़न {w_hi} किलो कर दिया"))
        if old_r.get("hb") != new_r.get("hb") and "hb" in new_r:
            hb_ro, hb_hi = _spoken_number(new_r["hb"])
            changes.append((f"Hb {hb_ro} kar diya", f"एचबी {hb_hi} कर दिया"))
        for key, ro_lbl, hi_lbl in (
            ("feeds_per_day", "doodh {} baar kar diya", "दूध {} बार कर दिया"),
            ("urine_per_day", "peshab {} baar kar diya", "पेशाब {} बार कर दिया"),
            ("pads_per_day", "{} pad kar diya", "{} पैड कर दिया"),
            ("rr", "saans {} kar di", "साँस {} कर दी"),
        ):
            if old_r.get(key) != new_r.get(key) and key in new_r:
                n = new_r[key]
                changes.append((ro_lbl.format(n), hi_lbl.format(number_words_hi(n))))

    # Check symptom/service changes only if no reading change already explains it.
    old_imp = set(reading_symptoms(old_r, old_fields.get("visit_type")))
    new_imp = set(reading_symptoms(new_r, new_fields.get("visit_type")))
    old_sym = [s for s in (old_fields.get("symptoms") or ()) if s not in old_imp]
    new_sym = [s for s in (new_fields.get("symptoms") or ()) if s not in new_imp]
    if old_sym != new_sym:
        added = [s for s in new_sym if s not in old_sym and s in _SYMPTOM_LABELS]
        removed = [s for s in old_sym if s not in new_sym and s in _SYMPTOM_LABELS]
        if len(added) == 1 and not removed:
            s_ro, s_hi = _SYMPTOM_LABELS[added[0]]
            changes.append((f"{s_ro} bhi jod diya", f"{s_hi} भी जोड़ दिया"))
        elif len(removed) == 1 and not added:
            s_ro, s_hi = _SYMPTOM_LABELS[removed[0]]
            changes.append((f"{s_ro} hata diya", f"{s_hi} हटा दिया"))
        else:
            return None

    old_srv = list(old_fields.get("services_given") or ())
    new_srv = list(new_fields.get("services_given") or ())
    if old_srv != new_srv:
        added = [s for s in new_srv if s not in old_srv and s in _SERVICE_GRAMMAR]
        removed = [s for s in old_srv if s not in new_srv and s in _SERVICE_GRAMMAR]
        if len(added) == 1 and not removed:
            _, item_ro, item_hi, _, _, _, _ = _SERVICE_GRAMMAR[added[0]]
            changes.append((f"{item_ro} jod diya", f"{item_hi} जोड़ दिया"))
        elif len(removed) == 1 and not added:
            _, item_ro, item_hi, _, _, _, _ = _SERVICE_GRAMMAR[removed[0]]
            changes.append((f"{item_ro} hata diya", f"{item_hi} हटा दिया"))
        else:
            return None

    if len(changes) != 1:
        return None
    ro, hi = changes[0]
    return _pair(f"Theek hai, {ro}. {closer[0]}", f"ठीक है, {hi}। {closer[1]}")


def question_for(
    missing: list[str],
    candidates: list[dict],
    *,
    last_question: dict | None = None,
    index: int = 0,
) -> dict | None:
    if not missing:
        return None
    if missing[0] == "beneficiary" and len(candidates) > 1:
        text = _join([candidate["name"] for candidate in candidates], "ya")
        speech = _join([candidate.get("name_hi") or candidate["name"] for candidate in candidates], "या")
        return _pair(f"{text}?", f"{speech}?")
    if missing[0].startswith("misheard:"):
        from app.bounds import misheard_question
        return misheard_question(missing[0].split(":", 1)[1])
    if missing[0].startswith(ages.CHECK):
        return ages.check_question(missing[0])
    variants = _QUESTION_VARIANTS.get(missing[0])
    if not variants:
        return None
    text, speech = pick_variant(
        variants,
        last_text=(last_question or {}).get("text"),
        last_speech=(last_question or {}).get("speech"),
        preferred=index,
    )
    return _pair(text, speech)
