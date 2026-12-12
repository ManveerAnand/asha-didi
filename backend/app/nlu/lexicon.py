import re
import unicodedata
from functools import lru_cache


SYMPTOMS = {
    "swelling": "sujan|soojan|sujjan|sujaan|sujal|sooj|suj gaya|suj gaye|suj gayi|suj gail|pair phool gaye|paon phool gaya|pair phoolal|pair sujal|god phoolal|phoolna|सूजन|सुजन|सूज|सूजा|सूजे|सूजल|फूलना|फूल गए|फूल गये|फूल गइल|पाँव फूलल|पाँव सूजल|पैर सूजल|पैर फूले|गोड़ फूलल",
    "headache": "sir dard|sar dard|sir mein dard|sar me dard|sar mein dard|mathe mein dard|sar dukh|sir dukh|matha dukh|sar dukhta|sir dukhta|sir dukhat|matha dukhat|kapar dukhat|kapar darad|kapaar darad|kapar dard|matha dukhata|headache|सिर दर्द|सर दर्द|सिर में दर्द|सर में दर्द|सिरदर्द|माथे में दर्द|सिर दुख|सर दुख|माथा दुख|सिर दुखता|सर दुखता|माथा दुखता|माथा दुखत|कपार दरद|कपार दर्द|कपार दुखता|कपार दुखत",
    "blurred_vision": "dhundhla|dhundla|dhundhali nazar|dhundhla dikh|aankhon se saaf nahi|blurred vision|धुंधला|धुँधला|धुंधली नज़र|धुंधलापन|साफ नहीं दिख|अँधेरा दिख|aankhon ke aage andhera|ankhon ke aage andhera|aankh ke aage andhera|aankhon ke samne andhera|aankhon mein andhera|andhera chha|andhera chhaa|aankhon ke aage dhundh|आँखों के आगे अँधेरा|आंखों के आगे अंधेरा|आँखों के सामने अँधेरा|आंखों के सामने अंधेरा|आँखों में अँधेरा|आंखों में अंधेरा|अंधेरा छा|अँधेरा छा|अंधेरा दिख",
    "bleeding": "khoon|khun|khon|bleeding|raktasrav|khoon girat|khoon aawat|खून|ख़ून|ब्लीडिंग|रक्तस्राव|खून गिरता|खून गिरत|खून आवत",
    "fits": "jhatka|jhatke|jhatakan|mirgi|daura|daure|fits|seizure|दौरा|दौरे|झटका|झटके|मिर्गी|फिट्स",
    "high_fever": "tez bukhar|tej bukhar|tez bukhaar|bahut bukhar|bahut tez bukhar|zyada bukhar|high fever|bahut taap|तेज बुखार|तेज़ बुखार|बहुत बुखार|बहुत तेज बुखार|बहुत तेज़ बुखार|ज़्यादा बुखार|तेज ताप|तेज़ ताप",
    "severe_abdominal_pain": "pet mein bahut dard|pet me bahut dard|pet mein tez dard|pet me tez dard|pet mein tej dard|pet mein bahut tez dard|pet mein zyada dard|bahut tez pet dard|tez pet dard|severe abdominal pain|पेट में तेज दर्द|पेट में तेज़ दर्द|पेट में बहुत दर्द|पेट में बहुत तेज दर्द|पेट में बहुत तेज़ दर्द|पेट में ज़्यादा दर्द|बहुत तेज पेट दर्द|जोर का पेट दर्द|पेट में जोर का दरद",
    "reduced_fetal_movement": "bachcha kam hil|baccha kam hil|bacha kam hil|bachha kam hil|bachcha nahi hil|bachcha nahin hil|baccha nahi hil|bacha nahi hil|bachcha hil nahi|bachwa hil nahi|bachcha hila nahi|bachcha ka hilna kam|pet mein bachcha nahi hil|pet mein hil nahi|pet mein nahi hil|pet me hil nahi|halchal kam|halchal nahi|movement kam|baby not moving|baby kam hil|हलचल कम|हलचल नहीं|बच्चा कम हिल|बच्चा नहीं हिल|बच्चा हिल नहीं|बच्चा हिला नहीं|पेट में बच्चा नहीं हिल|पेट में बच्चा हिल नहीं|पेट में हिल नहीं|पेट में नहीं हिल|बच्चे की हरकत कम|हरकत नहीं",
    "high_bp": "bp zyada|bp jyada|bp jada|bp badha|bp badh|bp high|high bp|bp bahut|bp upar|bp ucha|bp uncha|blood pressure zyada|blood pressure high|blood pressure badha|बीपी ज्यादा|बीपी ज़्यादा|बीपी जादा|बीपी बढ़|बीपी बढा|बीपी हाई|हाई बीपी|बीपी बहुत|बीपी ऊपर|बीपी ऊंचा|बीपी ऊँचा|ब्लड प्रेशर ज्यादा|ब्लड प्रेशर बढ़|ब्लड प्रेशर हाई|रक्तचाप अधिक|रक्तचाप ज्यादा",
    "fever": "bukhar|bukhaar|bukhara|bokhar|taap|tap|fever|deh garam|बुखार|बुख़ार|ताप|ज्वर|बोखार|देह गरम",
    "not_feeding": "doodh nahi pi|doodh nahi pee|doodh nahin pi|doodh nahin pee|dudh nahi pi|dudh nahi pee|doodh na pi|dudh na pi|doodh na piye|dudh na piye|doodh na piyat|dudh na piyat|doodh naikhe pi|dudh naikhe pi|doodh naikhe piyat|dudh naikhe piyat|doodh nahi le|doodh nahi pita|doodh nahi peeta|doodh nahi piti|doodh pi nahi|doodh pee nahi|stanpan nahi|not feeding|दूध नहीं पी|दूध नही पी|दूध नहीं पीता|दूध नहीं पीती|दूध नहीं पिया|दूध नहीं ले|दूध पी नहीं|दूध ना पी|दूध नइखे पी|दूध नइखे पियत|दूध नइखे पीत|दूध ना पियत|दूध नहीं पियत|दूध नाहीं पी|स्तनपान नहीं|दूध नहीं पी रहा",
    "fast_breathing": "tez saans|tej sans|tezi se saans|saans tez|saans tej|saans tez chalat|saans tej chalat|saans phool|sans ful|jaldi jaldi saans|fast breathing|तेज सांस|तेज साँस|तेज़ सांस|तेज़ साँस|सांस तेज|साँस तेज|साँस तेज चलत|सांस तेज चलत|सांस फूल|साँस फूल|जल्दी जल्दी सांस|जल्दी जल्दी साँस|साँस फूले",
    "cold_body": "thanda|thandi|thandaa|thandha|cold body|deh thanda|deh thandha|badan thandha|ठंडा|ठण्डा|ठंढा|ठंडी|ठण्डी|देह ठंढा|बदन ठंढा",
    "jaundice": "peela|pila|piliya|peeliya|peeli|pili|jaundice|पीलिया|पीला|पीली|पियर|पियराइल",
    "lethargy": "sust|susti|sustee|bahut sota|jag nahi raha|jaag nahi|lethargic|lethargy|सुस्त|सुस्ती|बहुत सोता|जाग नहीं रहा|जाग नहीं रही|जगता नहीं",
    "umbilical_infection": "naabhi mein pus|nabhi se pus|naal mein pus|naal se pus|nabhi mein mawaad|nabhi se mawad|नाभि से मवाद|नाल से मवाद|नाभि में पस|नाभि से पस|naabhi mein peep|nabhi mein peep|nabhi me peep|nabhi se peep|nabhi lal|nabhi mein pus|naal se peep|naal mein peep|naal pak|nabhi pak|navel infection|umbilical infection|नाभि में पीप|नाभि से पीप|नाभि लाल|नाभि में मवाद|नाल में मवाद|नाल से पीप|नाल पक|नाभि पक|नाभि में संक्रमण|नाल में संक्रमण",
    # Official HBNC home-visit form signs (asha-research.md 3.1-3.2); counts come from nlu/readings.py.
    "foul_discharge": "badboo|badbu|badboodar|badbudar|badbu wala|badboo wala|bad smell|foul discharge|smelly discharge|बदबू|बदबूदार|दुर्गंध|दुर्गन्ध",
    "excess_pads": "bahut pad|zyada pad|jyada pad|pad bheeg|pad bhig|bahut kapda|बहुत पैड|ज़्यादा पैड|ज्यादा पैड|पैड भीग|बहुत कपड़ा",
    "low_feeding": "kam doodh pi|doodh kam pi|doodh kam pee|kam doodh pee|dudh kam pi|kam feed|कम दूध पी|दूध कम पी|दूध कम पीता|दूध कम पीती",
    "low_urine": "peshab kam|kam peshab|pesab kam|susu kam|kam susu|पेशाब कम|कम पेशाब|पेसाब कम",
    "very_low_weight": "bahut kam vajan|bahut kam wajan|vajan bahut kam|wajan bahut kam|बहुत कम वजन|वजन बहुत कम|वज़न बहुत कम|बहुत कम वज़न",
    "chest_indrawing": "pasli chal|pasli chalna|pasli chalti|pasli chalat|pasli dhans|chhati andar|chhaati andar|chhati dhans|chest indrawing|पसली चल|पसली चलना|पसली चलती|पसली धंस|छाती अंदर|छाती धंस",
}

SERVICES = {
    "ifa_tablets": "iron ki goli|iron wali goli|iron goli|ifa|ifa tablets|lohe ki goli|iron ki goli dehni|goli de dehni|आयरन की गोली|आयरन वाली गोली|आयरन गोली|आइरन की गोली|आयरन की गोली देहनी|आईएफए|आई एफ ए|लोहे की गोली",
    "tt_injection": "tt injection|tt ka tika|tt ka teeka|tt teeka|tt tika|tt|tetanus|td injection|टीटी|टी टी|टिटनेस|टेटनस|टीडी",
    "bp_check": "bp check|bp naap|bp dekha|bp dekhni|bp jaanchal|bp liya|blood pressure check|blood pressure naap|बीपी चेक|बी पी चेक|बीपी नापा|बी पी नापा|बीपी लिया|बीपी देखनी|बीपी जाँचल|ब्लड प्रेशर चेक|ब्लड प्रेशर नापा|bp चेक|bp नापा",
    "weight_check": "vajan|wajan|vazan|wazan|weight check|weighed|वजन|वज़न|वेट चेक|तौल|वजन कइनी",
    "vaccine_given": "tika|teeka|tikakaran|tika lag gail|teeka lag gail|vaccine|vaccination|polio|bcg|टीका|टिका|टीकाकरण|टीका लग गइल|वैक्सीन|वैक्सिन|वेक्सीन|पोलियो|बीसीजी",
    "fp_counselling": "fp counselling|fp counseling|fp samjhaya|parivar niyojan samjhaya|family planning advice|परिवार नियोजन समझाया|एफपी सलाह",
    "fp_service_done": "fp service done|nirdharit seva ho gayi|परिवार नियोजन सेवा हो गई",
    "referral_slip": "referral slip|refer slip|refer ki parchi|refer parchi|referral parchi|referal slip|रेफरल स्लिप|रेफर स्लिप|रेफर की पर्ची|रेफरल पर्ची|रेफर पर्ची|रेफ़रल पर्ची",
}

# App navigation, only when the whole utterance is these words. Order matters: "wapas home jao" is home.
NAV_TARGETS = {
    "settings": "settings setting सेटिंग सेटिंग्स सैटिंग",
    "anm": "supervisor anm manzoori manjoori approval approvals सुपरवाइज़र सुपरवाइजर एएनएम मंज़ूरी मंजूरी",
    "home": "home होम",
    "back": "wapas vapas peeche piche pichhe back वापस वापिस पीछे",
}
NAV_FILLERS = (
    "didi ji please zara jara mujhe pe par ko me mein wala wali vala vali wale ka ki ke screen page jao jaiye jaana jana "
    "chalo chaliye chal kholo kholiye khol do dijiye de dikhao dikhaiye dikha le lo lijiye karo kar open go show the to "
    "दीदी जी प्लीज़ ज़रा जरा मुझे पे पर को में वाला वाली वाले का की के स्क्रीन पेज जाओ जाइए जाइये जाना चलो चलिए चल "
    "खोलो खोलिए खोल दो दीजिए दे दिखाओ दिखाइए दिखाइये दिखा ले लो लीजिए करो"
)
# "X ka ghar kholo / khol dijiye" or "X ke ghar ... dikhao".
OPEN_CUES = "kholo|kholiye|kholen|kholein|khol do|khol dijiye|khol|खोलो|खोलिए|खोलें|खोल दो|खोल दीजिए|खोल"
HOUSE_SHOW = "ghar dikhao|ghar dikhaiye|घर दिखाओ|घर दिखाइए"
# "Lalita ki report dikhao" asks to see a house. It never starts a draft.
REPORT_CUES = (
    "report|jaankari|jankari|detail|details|pichli visit|pichhli visit|pichle visit|pichli mulaqat|pichhli mulaqat|last visit|"
    "रिपोर्ट|जानकारी|डिटेल|डिटेल्स|पिछली विज़िट|पिछली विजिट|पिछली मुलाकात"
)
ASK_CUES = (
    "dikhao|dikhaiye|dikha|batao|bataiye|bata|sunao|sunaiye|kholo|kholiye|dekhna|dekhni|dekho|chahiye|kya|show|open|"
    "दिखाओ|दिखाइए|दिखा|बताओ|बताइए|बता|सुनाओ|सुनाइए|खोलो|खोलिए|देखना|देखनी|देखो|चाहिए|क्या"
)
TOLD_VERBS = "di|diya|diye|li|liya|kiya|gayi|gaya|thi|hui|दी|दिया|दिए|ली|लिया|किया|गई|गया|थी|हुई"
REPORT_FILLERS = NAV_FILLERS + (
    " report jaankari jankari detail details pichli pichhli pichle last visit mulaqat uska uski uske unka unki unke "
    "iska iski iske hai kya batao bataiye bata sunao sunaiye dekhna dekhni dekho chahiye mein "
    "रिपोर्ट जानकारी डिटेल डिटेल्स पिछली विज़िट विजिट मुलाकात उसका उसकी उसके उनका उनकी उनके इसका इसकी इसके है क्या "
    "बताओ बताइए बता सुनाओ सुनाइए देखना देखनी देखो चाहिए"
)

PREGNANCY_DANGER_CUES = frozenset({
    "fits", "bleeding", "blurred_vision", "reduced_fetal_movement", "swelling", "severe_abdominal_pain", "high_bp",
})
PREGNANCY = "pregnant|pregnancy|garbhavati|garbhvati|garbhwati|garbh|garbh se|hamil|anc|antenatal|baccha pet mein|bachcha pet mein|bachcha pet me|pet mein bachcha|pet me bachcha|pet mein bachwa|गर्भवती|गर्भवति|गर्भावस्था|गर्भ|हमिल|प्रेग्नेंट|प्रेगनेंट|प्रेग्नेंसी|एएनसी|ए एन सी|पेट में बच्चा|बच्चा पेट में|पेट में बच्चवा|बच्चवा पेट में|गाभिन"
NEWBORN = "bachcha|bachche|baccha|bacche|bacha|bache|bachha|bachhe|bachwa|bachchi|bacchi|bachi|baby|newborn|hbnc|navjaat|navjat|janam|बच्चा|बच्चे|बच्चवा|बच्ची|लइकी|बेबी|नवजात|नवजात शिशु|जन्म|एचबीएनसी|एच बी एन सी|लइका"
IMMUNISATION = SERVICES["vaccine_given"] + "|immunisation|immunization|टीकाकरण"
FP_METHOD = "copper t|coppert|koper t|कॉपर टी|कापर टी|कोपर टी|कॉपरटी|nasbandi|nas bandi|नसबंदी|नस बंदी|antara|antra|अंतरा|अन्तरा|अंतराल की गोली|garbh nirodhak goli|garbhnirodhak goli|गर्भनिरोधक गोली|spacing pill|spacing ki goli|chhaya goli|छाया गोली|iucd|आईयूसीडी"
FP_CONTEXT = FP_METHOD + "|fp|parivar niyojan|pariwaar niyojan|parivaar niyojan|family planning|spacing|परिवार नियोजन|फैमिली प्लानिंग|एफपी"
OTHER = "other visit|general visit|routine visit|aam mulaqat|सामान्य मुलाकात|सामान्य भेंट"
FP_DONE = "laga|lagi|lag gaya|lag gayi|lag gail|lagal|lagwa liya|lagwa li|lagwa diya|laga diya|ho gayi|ho gai|ho gaya|ho gail|karwa li|karwa liya|kara li|kara liya|kar diya|shuru ki|done|inserted|लगा|लगी|लग गया|लग गई|लग गयी|लग गइल|लगल|लगवा लिया|लगवा ली|लगवा दिया|लगा दिया|हो गई|हो गयी|हो गया|हो गइल|करवा ली|करा ली|करा लिया|कर दी|शुरू की"
COUNSELLED = "bataya|samjhaya|salah di|baat ki|counselled|counseled|batavle|बताया|समझाया|सलाह दी|बात की|बतवले"
REFERRAL_DONE = "refer kiya|refer ki|refer kar diya|referred|phc bheja|health centre bheja|रेफर किया|रेफ़र किया|रेफर कर दिया|पीएचसी भेजा|phc भेजा|स्वास्थ्य केंद्र भेजा"
PLANNED = "ke liye|liye|ke khatir|lagwana|lagwana hai|lagwana tha|lagana|lagana hai|lagna hai|karana|karani hai|karwana|karwana hai|karvani hai|dena hai|deni hai|dilana hai|due|pending|scheduled|lagne wala|के लिए|के खातिर|लगवाना|लगवानी|लगाना|लगना|कराना|करानी|करवाना|करवानी|देना है|देनी है|देना बा|लगने वाला|बाकी|देनी थी"
NEGATIONS = frozenset("nahi nahin nai na naa no not none without nahiin nhi nahee nahiye naikhe naikhi naikhan नहीं नही न ना नाही नाहीं नइखे नइखी नइखन बिना".split())
NEGATION_FILLERS = frozenset("hai hain tha thi the ba baa bate hau rahe raha rahi rahal gaya gayi gaye bhi bilkul koi ab abhi kuch ka ki ke ko mein me kauno abahi है हैं था थी थे बा बाटे हउ रहे रहा रही रहल गया गई गए गये भी बिल्कुल कोई अब अभी कुछ का की के को में कौनो".split())
BOUNDARY = frozenset("| aur or and par lekin magar but balki sirf only और या पर लेकिन मगर बल्कि सिर्फ केवल".split())
_COPULAS = frozenset("hai hain tha thi ba baa bate hau है हैं था थी बा बाटे हउ".split())
_DEVANAGARI_MARKS = str.maketrans("", "", "़ँं")
_LONG_VOWELS = {"a": "a", "e": "i", "i": "i", "o": "u", "u": "u"}


@lru_cache(maxsize=4096)
def normalize_token(token: str) -> str:
    token = unicodedata.normalize("NFKC", token).casefold().translate(_DEVANAGARI_MARKS)
    return re.sub(r"([aeiou])\1+", lambda match: _LONG_VOWELS[match[1]], token).replace("w", "v").replace("sh", "s")


def normalized_set(forms: str) -> frozenset[str]:
    return frozenset(map(normalize_token, forms.split()))


def tokenize(text: str) -> tuple[str, ...]:
    words = []
    text = unicodedata.normalize("NFKC", text).casefold()
    for i, char in enumerate(text):
        if unicodedata.category(char)[0] in "LMN":
            words.append(char)
        elif char in ".-/–" and 0 < i < len(text) - 1 and text[i - 1].isdecimal() and text[i + 1].isdecimal():
            words.append(char)
        elif char in ",;.!?।॥\n":
            words.append(" | ")
        elif char not in "\u200c\u200d":
            words.append(" ")
    return tuple("".join(words).split())


@lru_cache(maxsize=None)
def _phrases(forms: str) -> tuple[tuple[str, ...], ...]:
    phrases = {tuple(map(normalize_token, tokenize(form))) for form in forms.split("|")}
    return tuple(sorted(filter(None, phrases), key=len, reverse=True))


def token_matches(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    for i, (left, right) in enumerate(zip(a, b)):
        if left != right:
            return a[i + (len(a) == len(b)):] == b[i + 1:]
    return True


def mentions(words: tuple[str, ...], forms: str, *, fuzzy: bool = False) -> set[tuple[int, int]]:
    words = tuple(map(normalize_token, words))
    matches = set()
    for phrase in _phrases(forms):
        for i in range(len(words) - len(phrase) + 1):
            end = i + len(phrase)
            span = words[i:end]
            if span == phrase or (fuzzy and all(token_matches(a, b) for a, b in zip(span, phrase))):
                matches.add((i, end))
    return matches


def contains(words: tuple[str, ...], forms: str) -> bool:
    return bool(mentions(words, forms))


def trailing_negation(
    words: tuple[str, ...], end: int, stop: int, *, fillers: frozenset[str] = NEGATION_FILLERS, window: int = 4,
) -> int | None:
    for i in range(end, min(stop, end + window)):
        word = words[i]
        if word in NEGATIONS:
            # A clause-final "hai na" is a conversational tag. "Bukhar na ba" still denies fever.
            if (word in {"na", "naa", "न", "ना"} and i > end and words[i - 1] in _COPULAS
                    and (i + 1 == len(words) or words[i + 1] in BOUNDARY)):
                return None
            return i
        if word not in fillers:
            break
    return None


def affirmed(words: tuple[str, ...], span: tuple[int, int], other_mentions: set[tuple[int, int]]) -> bool:
    start, end = span
    stop = min((left for left, _ in other_mentions if left >= end), default=len(words))
    if trailing_negation(words, end, stop) is not None:
        return False
    stop = max((right for _, right in other_mentions if right <= start), default=0)
    for i in range(start - 1, max(stop - 1, start - 4), -1):
        word = words[i]
        if word in NEGATIONS:
            return i > 0 and words[i - 1] not in BOUNDARY
        if word not in NEGATION_FILLERS:
            break
    return True
