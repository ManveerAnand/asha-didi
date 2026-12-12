import re
import unicodedata

from .lexicon import normalize_token, normalized_set


HINDI = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस "
    "चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस "
    "छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन "
    "उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर "
    "तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी अस्सी इक्यासी बयासी तिरासी चौरासी "
    "पचासी छियासी सतासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे "
    "सत्तानवे अट्ठानवे निन्यानवे सौ"
).split()
ROMAN = (
    "shunya ek do teen chaar paanch chhe saat aath nau das gyarah baarah terah chaudah pandrah solah "
    "satrah atharah unnees bees ikkees baees teis chaubees pachchees chhabbees sattaees atthaees "
    "untees tees iktees battees taintees chauntees paintees chhattees saintees adtees untaalees "
    "chaalees iktaalees bayaalees taintaalees chavaalees paintaalees chhiyaalees saintaalees "
    "adtaalees unchaas pachaas ikyavan baavan tirpan chauvan pachpan chhappan sattaavan atthaavan "
    "unsath saath iksath baasath tirsath chaunsath painsath chhiyaasath sadsath adsath unhattar "
    "sattar ikhattar bahattar tihattar chauhattar pachhattar chhihattar satahattar athahattar unaasi "
    "assee ikyaasee bayaasee tiraasee chauraasee pachaasee chhiyaasee sataasee atthaasee navaasee "
    "nabbe ikyaanave baanave tiraanave chauraanave pachaanave chhiyaanave sattaanave atthaanave ninyaanave sau"
).split()

_VALUES = {unicodedata.normalize("NFKC", word): n for words in (HINDI, ROMAN) for n, word in enumerate(words)}
for value, forms in {
    0: "zero जीरो", 1: "aik एगो एगो one", 2: "du dui दू दुई two", 3: "tin तिन तीनों three",
    4: "char चारि four", 5: "panch panchh पांच पाँचे five", 6: "chah che chhah chha छ छः six",
    7: "sat seven", 8: "ath eight", 9: "nav nao nava नव nine", 10: "dus ten", 11: "gyaarah giyarah igarah एगारह eleven",
    12: "barah twelve", 13: "tera", 14: "chouda chauda", 15: "pandara पन्द्रह पंदरह", 16: "sola",
    17: "satra सतरह", 18: "attharah athara", 19: "unnis unis उनिस", 20: "bis",
    21: "ikkis ekees एकीस", 22: "bais baais", 23: "teees तेइस", 24: "chaubis choubis",
    25: "pachis pacchis", 26: "chabbis chhabbis", 27: "sattais satais सताईस",
    28: "atthais athais अट्ठाइस", 29: "untis unatis उन्तीस", 30: "tis", 31: "iktis ikattis इकत्तीस",
}.items():
    _VALUES.update(dict.fromkeys(forms.split(), value))

_FOLDED_VALUES: dict[str, set[int]] = {}
for word, value in _VALUES.items():
    _FOLDED_VALUES.setdefault(normalize_token(word), set()).add(value)

_ORDINALS = {
    normalize_token(word): value
    for value, forms in enumerate((
        "pehla pahla pehle pahle pehli पहला पहले पहली first",
        "doosra dusra doosre dusre doosri दूसरा दूसरे दूसरी second",
        "teesra tisra teesre tisre teesri तीसरा तीसरे तीसरी third",
        "chautha chauthaa chauthe chauthi चौथा चौथे चौथी fourth",
        "paanchvan paanchva paanchwan panchvan panchva paanchve पांचवां पाँचवां पांचवाँ पाँचवाँ पांचवें पाँचवें पांचवीं पाँचवीं fifth",
        "chhatha chhata chhathaa chhattha chhathe chhathi छठा छठे छठी sixth",
        "saatvan satvan saatva satva saatwan saatwaan saatve saatven सातवां सातवाँ सातवें सातवीं seventh",
        "aathvan athvan aathva aathwan aathwaan aathve aathven आठवां आठवाँ आठवें आठवीं eighth",
        "nauvan nauva nauwan nauwaan nauve nauven navan नौवां नौवाँ नौवें नौवीं ninth",
    ), 1)
    for word in forms.split()
}

_ORDINAL_STEMS = {
    stem: value
    for value, forms in ((4, "chauth चौथ"), (5, "paanch panch पाँच पंच"), (7, "saat सात सत"),
                         (8, "aath आठ अठ"), (9, "nau nav नौ नव"))
    for stem in normalized_set(forms)
}

MONTH_UNITS = normalized_set("mahina mahine mahinaon mahino maheena maheene mahinaa mahinae month months महीना महीने महीनों महिना महिने माह मास मासा")
DAY_UNITS = normalized_set("din dino days day दिन दिनों दिनवा दिवस")


def parse_number(word: str, *, allow_ordinal: bool = False) -> int | None:
    word = unicodedata.normalize("NFKC", word).casefold()
    if word.isdecimal() and len(word) <= 5:
        return int(word)
    if word in _VALUES:
        return _VALUES[word]
    word = normalize_token(word)
    values = _FOLDED_VALUES.get(word)
    if values:
        return next(iter(values)) if len(values) == 1 else None
    if not allow_ordinal:
        return None
    if word in _ORDINALS:
        return _ORDINALS[word]
    # Strip the inflected ordinal ending after folding nasal marks and Roman vowel length.
    root = re.sub(r"(?:व[ाेी]|v[aei]n?)$", "", word)
    return _ORDINAL_STEMS.get(root) if root != word else None


def number_words_hi(n: int) -> str:
    if 0 <= n < len(HINDI):
        return HINDI[n]
    if 100 < n <= 999:
        hundreds, remainder = divmod(n, 100)
        return f"{HINDI[hundreds]} सौ" + (f" {HINDI[remainder]}" if remainder else "")
    return str(n).translate(str.maketrans("0123456789", "०१२३४५६७८९"))


def number_words_roman(n: int) -> str:
    if 0 <= n < len(ROMAN):
        return ROMAN[n]
    if 100 < n <= 999:
        hundreds, remainder = divmod(n, 100)
        return f"{ROMAN[hundreds]} sau" + (f" {ROMAN[remainder]}" if remainder else "")
    return str(n)
