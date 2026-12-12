import json
from datetime import datetime
from pathlib import Path


RULES = json.loads(
    (Path(__file__).parent / "data" / "danger_rules.json").read_text(encoding="utf-8")
)
# An HBNC visit checks the mother too (post-partum signs on the HBNC home-visit form).
APPLIES_TO = {"ANC": {"pregnancy"}, "HBNC": {"newborn", "postpartum"}, "IMMUNISATION": {"newborn"}}
RULES_BY_ID = {rule["id"]: rule for rule in RULES}

OBSERVATIONS = {
    "swelling": ("sujan thi", "सूजन थी"),
    "headache": ("sir dard tha", "सिर दर्द था"),
    "blurred_vision": ("dhundhla dikh raha tha", "धुंधला दिख रहा था"),
    "bleeding": ("khoon aaya tha", "खून आया था"),
    "fits": ("daure pade the", "दौरे पड़े थे"),
    "high_fever": ("tez bukhar tha", "तेज़ बुखार था"),
    "severe_abdominal_pain": ("pet mein tez dard tha", "पेट में तेज़ दर्द था"),
    "reduced_fetal_movement": ("pet mein bachche ki halchal kam thi", "पेट में बच्चे की हलचल कम थी"),
    "high_bp": ("BP zyada tha", "बीपी ज़्यादा था"),
    "fever": ("bukhar tha", "बुखार था"),
    "not_feeding": ("bachcha doodh nahi pee raha tha", "बच्चा दूध नहीं पी रहा था"),
    "fast_breathing": ("bachcha tez saans le raha tha", "बच्चा तेज़ साँस ले रहा था"),
    "cold_body": ("badan thanda tha", "बदन ठंडा था"),
    "jaundice": ("bachcha peela pad gaya tha", "बच्चा पीला पड़ गया था"),
    "lethargy": ("bachcha bahut sust tha", "बच्चा बहुत सुस्त था"),
    "umbilical_infection": ("naabhi mein infection ke sanket the", "नाभि में इन्फेक्शन के संकेत थे"),
    "excess_pads": ("din mein 5 se zyada pad bheeg rahe the", "दिन में पाँच से ज़्यादा पैड भीग रहे थे"),
    "foul_discharge": ("badboodar srav tha", "बदबूदार स्राव था"),
    "maternal_fever": ("maa ko 100 se zyada bukhar tha", "माँ को सौ से ज़्यादा बुखार था"),
    "low_feeding": ("bachcha din mein 7 se kam baar doodh pee raha tha", "बच्चा दिन में सात से कम बार दूध पी रहा था"),
    "low_urine": ("bachcha 6 se kam baar peshab kar raha tha", "बच्चा छह से कम बार पेशाब कर रहा था"),
    "very_low_weight": ("bachche ka wajan 1.8 kilo se kam tha", "बच्चे का वज़न एक पॉइंट आठ किलो से कम था"),
    "chest_indrawing": ("bachche ki pasli chal rahi thi", "बच्चे की पसली चल रही थी"),
    "low_bp": ("BP bahut kam tha", "बीपी बहुत कम था"),
    "severe_anaemia": ("Hb 7 se kam tha", "एचबी सात से कम था"),
    "breathlessness": ("saans lene mein takleef thi", "साँस लेने में तकलीफ़ थी"),
    "persistent_vomiting": ("baar baar ulti ho rahi thi", "बार बार उल्टी हो रही थी"),
    "water_leaking": ("paani toot kar beh raha tha", "पानी टूटकर बह रहा था"),
    "heavy_bleeding": ("bahut zyada khoon aa raha tha", "बहुत ज़्यादा खून आ रहा था"),
    "baby_fits": ("bachche ko daure pade the", "बच्चे को दौरे पड़े थे"),
    "weak_cry": ("bachche ka rona kamzor tha", "बच्चे का रोना कमज़ोर था"),
    "baby_bleeding": ("bachche ki naak, munh ya potty se khoon aaya tha", "बच्चे की नाक, मुँह या पॉटी से खून आया था"),
    "cord_bleeding": ("naal se khoon aaya tha", "नाल से खून आया था"),
    "many_pustules": ("bachche ke badan par bahut phunsiyan thin", "बच्चे के बदन पर बहुत फुंसियाँ थीं"),
    "eye_pus": ("bachche ki aankh mein peep thi", "बच्चे की आँख में पीप थी"),
}


def alert_symptoms(rule_id, recorded_symptoms):
    rule = RULES_BY_ID.get(rule_id)
    if not rule:
        return [code for code in recorded_symptoms if code in OBSERVATIONS]
    return [code for code in (*rule["all_of"], *rule["any_of"]) if code in recorded_symptoms]


def evaluate(visit, household):
    applies_to = APPLIES_TO.get(visit["visit_type"], set())
    symptoms = set(visit["symptoms"])
    age = visit.get("child_age_days")
    created_at = datetime.now().isoformat(timespec="seconds")
    alerts = []
    for rule in RULES:
        if rule["applies_to"] not in applies_to:
            continue
        if not symptoms.issuperset(rule["all_of"]):
            continue
        if rule["any_of"] and symptoms.isdisjoint(rule["any_of"]):
            continue
        max_age = rule["max_child_age_days"]
        if max_age is not None and (age is None or not 0 <= age <= max_age):
            continue
        min_age = rule.get("min_child_age_days")
        if min_age is not None and (age is None or age < min_age):
            continue
        alerts.append({
            "rule_id": rule["id"],
            "household_id": household["id"],
            "text": rule["text"].format(name=household["name"]),
            "speech": rule["speech"].format(name=household["name_hi"]),
            "created_at": created_at,
        })
    return alerts
