import re

from . import lexicon as lex


_HEAD = lex.normalized_set("sir sar matha mathe kapar kapaar kapal head सिर सर माथा माथे मत्था कपार कपाल")
_HEAD_DISCOMFORT = re.compile(
    r"(?:दर्द|दरद|पीडा|pain|dard|darad|heavy|bhari(?:pan)?|भार(?:ा|े|ी)(?:पन)?|"
    r"dukh(?:t|at|ta|ata|ti|ati|te|ate|a|i|e)?|दुख(?:त|ात|ता|ाता|ती|ाती|ते|ाते|ा|ी|े)?)"
)
_SWELLING = re.compile(r"(?:सूज|सुज|suj)(?:न|ना|ने|ा|ी|े|ल|लन|लवा|an|na|ne|a|e|i|al|la)?")
_PUFFED = re.compile(r"(?:फूल(?:ा|ी|े|ल|ना|ने)?|(?:phul|ful)(?:a|i|e|al|na|ne)?)")
_BODY = lex.normalized_set("deh badan tan sharir body देह देहिया बदन तन शरीर")
_SWOLLEN_PART = _BODY | lex.normalized_set(
    "haath hathon pair pairon paon pav panv chehra chehre takhna takhne lips honth "
    "हाथ हाथों पैर पैरों पैरवा पाँव पाँवों चेहरा चेहरे टखना टखने होंठ"
)
_WARM = re.compile(r"(?:गरम|गर्म|गरमा(?:इल)?|garam|garm|garma(?:il)?|तप|tap)")
_FEVER_VERB = re.compile(r"(?:तपत(?:ा|ी|े)?|tapat(?:a|i|e)?)")
_CORD = lex.normalized_set("naal nal nabhi naabhi navel umbilicus नाल नाभि")
_INFECTION = lex.normalized_set("pus peep pip mawaad mavaad laal lal लाल लाली पीप पस मवाद")
_BREATH = lex.normalized_set("saans sans saansein svaas swas साँस सांस साँसें सांसें श्वास breathing breath")
_QUICK = lex.normalized_set("jaldi jalde जल्दी फटाफट fatafat")
_FAST = lex.normalized_set("tez tej tezi तेज तेज़ तेजी fast")
_LINKS = lex.normalized_set(
    "me mein se par ki ka ke ko bhi bahut bilkul thoda abhi ho chal hai lag men aaj kal zyada jyada ab hua hui hue "
    "में से पर की का के को भी बहुत बिल्कुल थोड़ा अभी हो चल है लग एकदम बहुतै आज कल ज्यादा ज़्यादा अब हुआ हुई हुए "
    # how bad it is sits between the body part and the complaint: "sir mein bahut tez dard"
    "tez tej taiz bhayankar zor jor zordar jordar severe bad very तेज तेज़ भयंकर ज़ोर जोर ज़ोरदार जोरदार"
)
_LIST_LINKS = lex.normalized_set("aur or and ya tatha bhi na naa और या तथा भी ना न")
_NEGATORS = lex.normalized_set(" ".join(lex.NEGATIONS))
_MORPHOLOGY_LINKS = _LINKS | _NEGATORS
_SHORT_NEGATORS = lex.normalized_set("na naa ना न")
_ASPECT = lex.normalized_set("hai hain ba bate hua hui hue the tha thi gaya gayi gaye है हैं बा बाटे हुआ हुई हुए थे था थी गया गई गए")
_SYMPTOM_FILLERS = lex.NEGATION_FILLERS | frozenset(
    "jaisa jaisi koi taklif takleef dikkat pareshani hua hue aata ati jaise samasya होता हुआ "
    "होती जैसी जैसे तकलीफ परेशानी दिक्कत समस्या आया आए आता आती".split()
)


def _near(
    words: tuple[str, ...], left: set[tuple[int, int]], right: set[tuple[int, int]], *,
    both_orders: bool = False,
) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    matches, denied = set(), set()
    pairs = [(left, right), (right, left)] if both_orders else [(left, right)]
    for before, after in pairs:
        for start, left_end in before:
            for right_start, end in after:
                gap = words[left_end:right_start]
                if not 0 <= right_start - left_end <= 4 or any(w not in _MORPHOLOGY_LINKS for w in gap):
                    continue
                matches.add((start, end))
                if _NEGATORS.intersection(gap):
                    denied.add((start, end))
    return matches, denied


def _tokens(words: tuple[str, ...], stems: frozenset[str]) -> set[tuple[int, int]]:
    return {(i, i + 1) for i, word in enumerate(words) if any(lex.token_matches(word, stem) for stem in stems)}


def _span_matches(words: tuple[str, ...], pattern: re.Pattern) -> set[tuple[int, int]]:
    return {(i, i + 1) for i, word in enumerate(words) if pattern.fullmatch(word)}


def _denied_groups(words: tuple[str, ...], spans: set[tuple[int, int]]) -> set[tuple[int, int]]:
    normalized = tuple(map(lex.normalize_token, words))
    groups: list[list[tuple[int, int]]] = []
    for start, end in sorted(spans):
        if groups and all(w in _LIST_LINKS for w in normalized[groups[-1][-1][1]:start]):
            groups[-1].append((start, end))
        else:
            groups.append([(start, end)])

    denied = set()
    previous_end = 0
    previous_denial = None
    for i, group in enumerate(groups):
        start, end = group[0][0], max(right for _, right in group)
        stop = groups[i + 1][0][0] if i + 1 < len(groups) else len(words)
        tail = lex.trailing_negation(words, end, stop, fillers=_SYMPTOM_FILLERS, window=7)
        if tail == stop - 1 and stop < len(words) and normalized[tail] in _SHORT_NEGATORS:
            tail = None
        prefix = False
        for j in range(start - 1, max(previous_end - 1, start - 5), -1):
            if normalized[j] in _NEGATORS:
                prefix = j != previous_denial
                break
            if words[j] not in lex.NEGATION_FILLERS:
                break
        list_negated = any(
            _NEGATORS.intersection(normalized[left_end:right_start])
            for (_, left_end), (right_start, _) in zip(group, group[1:])
        )
        if prefix or tail is not None or list_negated:
            denied.update(group)
        previous_end, previous_denial = end, tail
    return denied


def symptoms_in(words: tuple[str, ...]) -> tuple[list[str], bool]:
    normalized = tuple(map(lex.normalize_token, words))
    mentions = {code: lex.mentions(words, forms, fuzzy=True) for code, forms in lex.SYMPTOMS.items()}
    mentions["swelling"].update(_span_matches(normalized, _SWELLING))
    puffed = _span_matches(normalized, _PUFFED)
    if puffed and any(word not in {"फूल", "phul", "ful", "|"} for word in normalized) and all(
        word in _ASPECT | _NEGATORS | {"|"} or _PUFFED.fullmatch(word) for word in normalized
    ):
        mentions["swelling"].update(puffed)
    mentions["fever"].update(_span_matches(normalized, _FEVER_VERB))

    tempo = _tokens(normalized, _FAST) | {
        (i, i + 2) for i in range(len(words) - 1)
        if normalized[i] in _QUICK and normalized[i + 1] in _QUICK
    }
    breath = _tokens(normalized, _BREATH)
    inside_denials = set()
    for code, (matches, denied) in (
        ("swelling", _near(normalized, _tokens(normalized, _SWOLLEN_PART), puffed, both_orders=True)),
        ("headache", _near(normalized, _tokens(normalized, _HEAD), _span_matches(normalized, _HEAD_DISCOMFORT))),
        ("fever", _near(normalized, _tokens(normalized, _BODY), _span_matches(normalized, _WARM), both_orders=True)),
        ("umbilical_infection", _near(normalized, _tokens(normalized, _CORD), _tokens(normalized, _INFECTION))),
        ("fast_breathing", _near(normalized, breath, tempo | puffed, both_orders=True)),
    ):
        mentions[code].update(matches)
        inside_denials.update(denied)

    all_spans = set().union(*mentions.values())
    longest = {
        (start, end) for start, end in all_spans
        if not any(left <= start and end <= right and (left, right) != (start, end) for left, right in all_spans)
    }
    accepted = longest - inside_denials - _denied_groups(words, longest)
    ordered = {code: min(start for start, _ in spans & accepted) for code, spans in mentions.items() if spans & accepted}
    clear = lex.contains(
        words, "koi lakshan nahi|koi dikkat nahi|no symptoms|koi taklif nahi|koi takleef nahi|"
        "कोई लक्षण नहीं|कोई दिक्कत नहीं|कोई तकलीफ नहीं|कोई परेशानी नहीं",
    )
    return sorted(ordered, key=ordered.get), bool(all_spans) or clear
