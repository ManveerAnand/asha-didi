import unicodedata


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
    0: "zero जीरो", 1: "aik एगो एगो", 2: "du dui दू दुई", 3: "tin तिन तीनों",
    4: "char चारि", 5: "panch panchh पांच पाँचे", 6: "chah che chhah chha छ छः",
    7: "sat", 8: "ath", 9: "nav nao nava नव", 10: "dus", 11: "gyaarah giyarah igarah एगारह",
    12: "barah", 13: "tera", 14: "chouda chauda", 15: "pandara पन्द्रह पंदरह", 16: "sola",
    17: "satra सतरह", 18: "attharah athara", 19: "unnis unis उनिस", 20: "bis",
    21: "ikkis ekees एकीस", 22: "bais baais", 23: "teees तेइस", 24: "chaubis choubis",
    25: "pachis pacchis", 26: "chabbis chhabbis", 27: "sattais satais सताईस",
    28: "atthais athais अट्ठाइस", 29: "untis unatis उन्तीस", 30: "tis", 31: "iktis ikattis इकत्तीस",
}.items():
    _VALUES.update(dict.fromkeys(forms.split(), value))

MONTH_UNITS = frozenset("mahina mahine mahinaon mahino maheena maheene mahinaa mahinae month months महीना महीने महीनों महिना महिने माह मास मासा".split())
DAY_UNITS = frozenset("din dino days day दिन दिनों दिनवा दिवस".split())


def parse_number(word: str) -> int | None:
    if word.isdecimal() and len(word) <= 5:
        return int(word)
    return _VALUES.get(word)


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
