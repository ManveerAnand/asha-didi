"""Golden tests, grammatical gender agreement tests, no-immediate-repeat tests,
sentence-length & aap-register checks, and Python/TS parity tests for the natural Hindi realiser.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.nlu.speech import (
    READBACK_CLOSERS,
    READBACK_OPENERS,
    correction_confirmation,
    detect_readback_parts,
    enforce_single_question,
    question_for,
    readback,
    save_confirmation,
    unclear_reply,
)

ROOT = Path(__file__).resolve().parents[2]

LALITA = {"id": 6, "name": "Lalita Devi", "name_hi": "ललिता देवी", "category": "pregnant"}
MAMTA = {"id": 10, "name": "Mamta Devi", "name_hi": "ममता देवी", "category": "pregnant"}
REKHA_NB = {"id": 3, "name": "Rekha Kumari", "name_hi": "रेखा कुमारी", "category": "newborn"}
SUNITA = {"id": 1, "name": "Sunita Devi", "name_hi": "सुनीता देवी", "category": "pregnant"}
KAVITA = {"id": 8, "name": "Kavita Kumari", "name_hi": "कविता कुमारी", "category": "pregnant"}
RANI = {"id": 11, "name": "Rani Kumari", "name_hi": "रानी कुमारी", "category": "newborn"}
RITU = {"id": 14, "name": "Ritu Kumari", "name_hi": "ऋतु कुमारी", "category": "newborn"}
ANJALI = {"id": 5, "name": "Anjali", "name_hi": "अंजलि", "category": "child"}
RAHUL = {"id": 15, "name": "Rahul", "name_hi": "राहुल", "category": "child"}
POOJA = {"id": 4, "name": "Pooja Devi", "name_hi": "पूजा देवी", "category": "eligible_couple"}
SANGEETA = {"id": 18, "name": "Sangeeta Devi", "name_hi": "संगीता देवी", "category": "eligible_couple"}


def _draft(**overrides):
    base = {
        "beneficiary_id": None,
        "beneficiary_name": None,
        "visit_type": None,
        "pregnancy_month": None,
        "child_age_days": None,
        "symptoms": [],
        "services_given": [],
        "referral_made": False,
        "readings": {},
        "other": [],
    }
    return {**base, **overrides}


GOLDEN_CASES = [
    # 1. Sample A (owner target, exact verbatim match)
    (
        "A_anc_normal",
        _draft(beneficiary_id=6, beneficiary_name="Lalita Devi", visit_type="ANC", pregnancy_month=4,
               readings={"bp_sys": 130, "bp_dia": 85}, services_given=["ifa_tablets"]),
        LALITA,
        None,
        "ठीक है। ललिता जी चार महीने से गर्भवती हैं, उनका बीपी एक सौ तीस बाय पचासी आया, और आपने उन्हें आयरन की गोली दी है। यही लिख दूँ?",
    ),
    # 2. Sample B (owner target, exact verbatim match)
    (
        "B_anc_danger_bp_swelling",
        _draft(beneficiary_id=10, beneficiary_name="Mamta Devi", visit_type="ANC", pregnancy_month=7,
               readings={"bp_sys": 150, "bp_dia": 95}, symptoms=["high_bp", "swelling"]),
        MAMTA,
        None,
        "अच्छा, ममता जी का बीपी एक सौ पचास बाय पचानवे आया है। ये ज़्यादा है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और वो सात महीने की गर्भवती हैं, पैरों में सूजन भी है। यही लिख दूँ?",
    ),
    # 3. Sample C (owner target, exact verbatim match)
    (
        "C_hbnc_newborn_normal",
        _draft(beneficiary_id=3, beneficiary_name="Rekha Kumari", visit_type="HBNC", child_age_days=3,
               readings={"weight_kg": 2.5}),
        REKHA_NB,
        ["not_feeding"],
        "रेखा जी के बच्चे का आज तीसरा दिन है। बच्चा ठीक से दूध पी रहा है, और उसका वज़न ढाई किलो है। यही लिख दूँ?",
    ),
    # 4. ANC bleeding danger
    (
        "anc_danger_bleeding",
        _draft(beneficiary_id=8, beneficiary_name="Kavita Kumari", visit_type="ANC", pregnancy_month=8,
               symptoms=["bleeding"]),
        KAVITA,
        None,
        "अच्छा, कविता जी को खून आ रहा है। गर्भावस्था में खून आना ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और वो आठ महीने की गर्भवती हैं। यही लिख दूँ?",
    ),
    # 5. ANC swelling + headache (pre-eclampsia)
    (
        "anc_danger_swelling_headache",
        _draft(beneficiary_id=1, beneficiary_name="Sunita Devi", visit_type="ANC", pregnancy_month=7,
               symptoms=["swelling", "headache"]),
        SUNITA,
        None,
        "अच्छा, सुनीता जी को पैरों में सूजन और सिर दर्द है। गर्भावस्था में सूजन और सिर दर्द ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और वो सात महीने की गर्भवती हैं। यही लिख दूँ?",
    ),
    # 6. ANC high fever reading (103 F)
    (
        "anc_danger_high_fever_temp",
        _draft(beneficiary_id=10, beneficiary_name="Mamta Devi", visit_type="ANC", pregnancy_month=3,
               readings={"temp_f": 103}, symptoms=["high_fever"]),
        MAMTA,
        None,
        "अच्छा, ममता जी को बुखार एक सौ तीन था। ये तेज़ बुखार है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और वो तीन महीने की गर्भवती हैं। यही लिख दूँ?",
    ),
    # 7. ANC normal with TT injection (masculine agreement: टीका दिया है) + weight check
    (
        "anc_tt_and_weight",
        _draft(beneficiary_id=6, beneficiary_name="Lalita Devi", visit_type="ANC", pregnancy_month=4,
               services_given=["tt_injection", "weight_check"]),
        LALITA,
        None,
        "ठीक है। ललिता जी चार महीने से गर्भवती हैं, आपने उन्हें टीटी का टीका दिया है, और उनका वज़न भी लिया है। यही लिख दूँ?",
    ),
    # 8. ANC normal with negated headache & swelling
    (
        "anc_negated_symptoms",
        _draft(beneficiary_id=6, beneficiary_name="Lalita Devi", visit_type="ANC", pregnancy_month=4,
               services_given=["ifa_tablets"]),
        LALITA,
        ["headache"],
        "ठीक है। ललिता जी चार महीने से गर्भवती हैं, सिर दर्द नहीं है, और आपने उन्हें आयरन की गोली दी है। यही लिख दूँ?",
    ),
    # 9. ANC with Hb 9.5 (साढ़े नौ) + BP check (no reading)
    (
        "anc_hb_and_bp_check",
        _draft(beneficiary_id=10, beneficiary_name="Mamta Devi", visit_type="ANC", pregnancy_month=3,
               readings={"hb": 9.5}, services_given=["bp_check"]),
        MAMTA,
        None,
        "ठीक है। ममता जी तीन महीने से गर्भवती हैं, उनका एचबी साढ़े नौ आया, और आपने उनका बीपी जाँचा है। यही लिख दूँ?",
    ),
    # 10. HBNC newborn danger: fever 103
    (
        "hbnc_newborn_fever_danger",
        _draft(beneficiary_id=11, beneficiary_name="Rani Kumari", visit_type="HBNC", child_age_days=14,
               readings={"temp_f": 103}, symptoms=["fever"]),
        RANI,
        None,
        "अच्छा, रानी जी के बच्चे को बुखार एक सौ तीन था। नवजात को बुखार ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए। और बच्चे का आज चौदहवाँ दिन है। यही लिख दूँ?",
    ),
    # 11. HBNC newborn danger: very low weight 1.6 kg -> SNCU
    (
        "hbnc_very_low_weight_sncu",
        _draft(beneficiary_id=11, beneficiary_name="Rani Kumari", visit_type="HBNC", child_age_days=7,
               readings={"weight_kg": 1.6}, symptoms=["very_low_weight"]),
        RANI,
        None,
        "अच्छा, रानी जी के बच्चे का वज़न एक पॉइंट छह किलो है। ये बहुत कम है, ख़तरे का संकेत है, बच्चे को आज ही एसएनसीयू ले जाइए। और बच्चे का आज सातवाँ दिन है। यही लिख दूँ?",
    ),
    # 12. HBNC newborn danger: not feeding + cold body
    (
        "hbnc_not_feeding_and_cold_body",
        _draft(beneficiary_id=3, beneficiary_name="Rekha Kumari", visit_type="HBNC", child_age_days=2,
               symptoms=["not_feeding", "cold_body"]),
        REKHA_NB,
        None,
        "अच्छा, रेखा जी का बच्चा दूध नहीं पी रहा है। दूध न पीना ख़तरे का संकेत है, बच्चे को आज ही पीएचसी ले जाइए। और बच्चे का आज दूसरा दिन है, बच्चे का बदन भी ठंडा है। यही लिख दूँ?",
    ),
    # 13. HBNC newborn danger: low urine -> counselling action (not PHC)
    (
        "hbnc_low_urine_counselling",
        _draft(beneficiary_id=14, beneficiary_name="Ritu Kumari", visit_type="HBNC", child_age_days=28,
               readings={"urine_per_day": 4}, symptoms=["low_urine"]),
        RITU,
        None,
        "अच्छा, ऋतु जी का बच्चा दिन में चार बार पेशाब कर रहा है। ये कम है, उन्हें हर दो घंटे दूध पिलाने की सलाह दीजिए। और बच्चे का आज अट्ठाईसवाँ दिन है। यही लिख दूँ?",
    ),
    # 14. HBNC postpartum mother danger: excess pads (7 pads/day)
    (
        "hbnc_mother_excess_pads",
        _draft(beneficiary_id=3, beneficiary_name="Rekha Kumari", visit_type="HBNC", child_age_days=3,
               readings={"pads_per_day": 7}, symptoms=["excess_pads"]),
        REKHA_NB,
        None,
        "अच्छा, रेखा जी के दिन में सात पैड भीग रहे हैं। ये ज़्यादा है, ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और बच्चे का आज तीसरा दिन है। यही लिख दूँ?",
    ),
    # 15. HBNC postpartum mother danger: high fever 103
    (
        "hbnc_mother_high_fever",
        _draft(beneficiary_id=3, beneficiary_name="Rekha Kumari", visit_type="HBNC", child_age_days=7,
               readings={"mother_temp_f": 103}, symptoms=["high_fever"]),
        REKHA_NB,
        None,
        "अच्छा, रेखा जी को बुखार एक सौ तीन था। प्रसव के बाद तेज़ बुखार ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और बच्चे का आज सातवाँ दिन है। यही लिख दूँ?",
    ),
    # 16. HBNC normal day 21 with feeds and normal weight
    (
        "hbnc_normal_day21_feeds_weight",
        _draft(beneficiary_id=14, beneficiary_name="Ritu Kumari", visit_type="HBNC", child_age_days=21,
               readings={"feeds_per_day": 8, "weight_kg": 3.5}),
        RITU,
        None,
        "ऋतु जी के बच्चे का आज इक्कीसवाँ दिन है। बच्चा दिन में आठ बार दूध पी रहा है, और उसका वज़न साढ़े तीन किलो है। यही लिख दूँ?",
    ),
    # 17. Child immunisation (Anjali, 9 months, vaccine given -> टीका दिया है)
    (
        "child_immunisation_anjali",
        _draft(beneficiary_id=5, beneficiary_name="Anjali", visit_type="IMMUNISATION", child_age_days=270,
               services_given=["vaccine_given"]),
        ANJALI,
        None,
        "ठीक है। अंजलि की उम्र नौ महीने है, और आपने उसे टीका दिया है। यही लिख दूँ?",
    ),
    # 18. Child OTHER visit with diarrhoea + ORS + Zinc (gender agreement: ओआरएस दिया है, ज़िंक की गोली भी दी है)
    (
        "child_other_ors_zinc",
        _draft(beneficiary_id=15, beneficiary_name="Rahul", visit_type="OTHER",
               other=["diarrhoea", "ors_given", "zinc_given"]),
        RAHUL,
        None,
        "ठीक है। राहुल को दस्त हो रहे हैं, आपने ओआरएस दिया है, और ज़िंक की गोली भी दी है। यही लिख दूँ?",
    ),
    # 19. FP counselling (feminine agreement: सलाह दी है)
    (
        "fp_counselling_sangeeta",
        _draft(beneficiary_id=18, beneficiary_name="Sangeeta Devi", visit_type="FP_REFERRAL",
               services_given=["fp_counselling"]),
        SANGEETA,
        None,
        "ठीक है। आपने संगीता जी को परिवार नियोजन की सलाह दी है। यही लिख दूँ?",
    ),
    # 20. FP service done (feminine agreement: सेवा हो गई है)
    (
        "fp_service_done_pooja",
        _draft(beneficiary_id=4, beneficiary_name="Pooja Devi", visit_type="FP_REFERRAL",
               services_given=["fp_service_done"]),
        POOJA,
        None,
        "ठीक है। पूजा जी की परिवार नियोजन की सेवा हो गई है। यही लिख दूँ?",
    ),
]


@pytest.mark.parametrize(("name", "fields", "household", "negated", "expected_speech"), GOLDEN_CASES)
def test_golden_natural_readbacks(name, fields, household, negated, expected_speech):
    out = readback(fields, household, negated_symptoms=negated)
    assert out["speech"] == expected_speech, f"{name}:\n  got:  {out['speech']}\n  want: {expected_speech}"
    assert out["text"] and not re.search(r"[\u0900-\u097f]", out["text"]), f"Devanagari leaked into Roman text: {out['text']}"
    assert not re.search(r"[A-Za-z]", out["speech"]), f"Latin leaked into Hindi speech: {out['speech']}"
    # Every spoken sentence stays concise (around/under 20-24 Hindi words).
    for sentence in re.split(r"[।?]", out["speech"]):
        words = [w for w in sentence.replace(",", " ").split() if w]
        assert len(words) <= 24, f"{name} sentence too long ({len(words)} words): {sentence}"
    # Respectful aap register only (never rude imperatives).
    for bad in ("बोलो", "बताओ", "करो", "लिख दो", "ले जाओ"):
        assert bad not in out["speech"], f"Non-aap register in {name}: {out['speech']}"


def test_grammatical_gender_agreement():
    # गोली (f) -> दी है
    ifa = readback(_draft(beneficiary_id=6, beneficiary_name="Lalita Devi", visit_type="ANC",
                          pregnancy_month=4, services_given=["ifa_tablets"]), LALITA)
    assert "आयरन की गोली दी है" in ifa["speech"]
    assert "आयरन की गोली दिया" not in ifa["speech"]

    # टीका (m) -> दिया है
    tt = readback(_draft(beneficiary_id=6, beneficiary_name="Lalita Devi", visit_type="ANC",
                         pregnancy_month=4, services_given=["tt_injection"]), LALITA)
    assert "टीटी का टीका दिया है" in tt["speech"]
    assert "टीका दी है" not in tt["speech"]

    # सलाह (f) -> दी है
    fp = readback(_draft(beneficiary_id=18, beneficiary_name="Sangeeta Devi", visit_type="FP_REFERRAL",
                         services_given=["fp_counselling"]), SANGEETA)
    assert "परिवार नियोजन की सलाह दी है" in fp["speech"]
    assert "सलाह दिया" not in fp["speech"]

    # पर्ची (f) -> दी है
    slip = readback(_draft(beneficiary_id=8, beneficiary_name="Kavita Kumari", visit_type="ANC",
                           pregnancy_month=8, symptoms=["bleeding"], services_given=["referral_slip"]), KAVITA)
    assert "रेफ़रल की पर्ची दी है" in slip["speech"]

    # सेवा (f) -> हो गई है
    seva = readback(_draft(beneficiary_id=4, beneficiary_name="Pooja Devi", visit_type="FP_REFERRAL",
                           services_given=["fp_service_done"]), POOJA)
    assert "सेवा हो गई है" in seva["speech"]

    # ओआरएस (m) -> दिया है; ज़िंक की गोली (f) -> दी है
    ors_zinc = readback(_draft(beneficiary_id=15, beneficiary_name="Rahul", visit_type="OTHER",
                               other=["ors_given", "zinc_given"]), RAHUL)
    assert "ओआरएस दिया है" in ors_zinc["speech"]
    assert "ज़िंक की गोली भी दी है" in ors_zinc["speech"]


def test_small_correction_confirms_only_changed_field():
    old_temp = _draft(beneficiary_id=11, beneficiary_name="Rani Kumari", visit_type="HBNC",
                      child_age_days=14, readings={"temp_f": 103}, symptoms=["fever"])
    new_temp = _draft(beneficiary_id=11, beneficiary_name="Rani Kumari", visit_type="HBNC",
                      child_age_days=14, readings={"temp_f": 102}, symptoms=["fever"])
    corr = correction_confirmation(old_temp, new_temp, RANI)
    assert corr is not None
    assert corr["speech"] == "ठीक है, बुखार एक सौ दो कर दिया। लिख दूँ?"
    assert corr["text"] == "Theek hai, bukhar 102 kar diya. Likh doon?"

    old_month = _draft(beneficiary_id=1, beneficiary_name="Sunita Devi", visit_type="ANC",
                       pregnancy_month=7, symptoms=["swelling"])
    new_month = _draft(beneficiary_id=1, beneficiary_name="Sunita Devi", visit_type="ANC",
                       pregnancy_month=8, symptoms=["swelling"])
    corr_m = correction_confirmation(old_month, new_month, SUNITA)
    assert corr_m is not None
    assert corr_m["speech"] == "ठीक है, आठ महीने कर दिया। लिख दूँ?"

    # If a correction introduces a NEW danger sign (BP 120/80 -> 150/95), return None so full danger readback plays!
    safe_bp = _draft(beneficiary_id=10, beneficiary_name="Mamta Devi", visit_type="ANC",
                     pregnancy_month=7, readings={"bp_sys": 120, "bp_dia": 80}, symptoms=[])
    danger_bp = _draft(beneficiary_id=10, beneficiary_name="Mamta Devi", visit_type="ANC",
                       pregnancy_month=7, readings={"bp_sys": 150, "bp_dia": 95}, symptoms=["high_bp"])
    assert correction_confirmation(safe_bp, danger_bp, MAMTA) is None


def test_no_immediate_repeats_across_openers_closers_questions_saves_and_unclear():
    # Openers and closers rotate so the same one never appears twice in a row.
    f = _draft(beneficiary_id=6, beneficiary_name="Lalita Devi", visit_type="ANC", pregnancy_month=4,
               readings={"bp_sys": 130, "bp_dia": 85}, services_given=["ifa_tablets"])
    last_op, last_cl = None, None
    for _ in range(6):
        out = readback(f, LALITA, last_opener=last_op, last_closer=last_cl)
        op, cl = detect_readback_parts(out)
        if last_op is not None:
            assert op != last_op, f"opener repeated twice in a row: {op!r}"
        if last_cl is not None:
            assert cl != last_cl, f"closer repeated twice in a row: {cl!r}"
        last_op, last_cl = op, cl

    # Missing-field questions never repeat twice in a row.
    for field in ("beneficiary", "visit_type", "pregnancy_month", "child_age_days"):
        prev = None
        for _ in range(5):
            q = question_for([field], [], last_question=prev)
            if prev is not None:
                assert q != prev, f"question repeated for {field}: {q}"
            prev = q

    # Save confirmations never repeat twice in a row.
    for lines in ([], [{"status": "awaiting_anm", "name": "Lalita", "name_hi": "ललिता"}],
                  [{"status": "condition_pending", "name": "Pooja", "name_hi": "पूजा",
                    "condition": "ka follow-up baaki hai", "condition_hi": "का फ़ॉलो-अप बाकी है"}]):
        prev = None
        for _ in range(5):
            s = save_confirmation("ANC", lines, last_reply=prev)
            if prev is not None:
                assert s != prev, f"save confirmation repeated: {s}"
            prev = s

    # "Samjhi nahi" never repeats twice in a row.
    prev = None
    for _ in range(5):
        u = unclear_reply(last_reply=prev)
        assert "समझी नहीं" in u["speech"] and "samjhi nahi" in u["text"].lower()
        if prev is not None:
            assert u != prev, f"unclear reply repeated: {u}"
        prev = u

    # Single-question enforcement.
    multi = enforce_single_question({"text": "Kya hua? Kiske ghar?", "speech": "क्या हुआ? किसके घर?"})
    assert multi["text"].count("?") == 1 and multi["speech"].count("?") == 1


@pytest.mark.skipif(not shutil.which("node"), reason="node is needed for TS parity check")
def test_golden_readbacks_python_typescript_parity():
    payload = [
        {"name": name, "fields": fields, "household": household, "negated": negated}
        for name, fields, household, negated, _ in GOLDEN_CASES
    ]
    script = """
import { readback } from './web/src/nlu/speech.ts';
let raw = '';
process.stdin.on('data', (c) => { raw += c; });
process.stdin.on('end', () => {
  const cases = JSON.parse(raw);
  const out = cases.map((c) => ({
    name: c.name,
    result: readback(c.fields, c.household, c.negated ? { negatedSymptoms: c.negated } : {}),
  }));
  process.stdout.write(JSON.stringify(out));
});
"""
    run = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", "--input-type=module", "-e", script],
        cwd=ROOT,
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    ts_results = {row["name"]: row["result"] for row in json.loads(run.stdout)}
    for name, fields, household, negated, _ in GOLDEN_CASES:
        py_res = readback(fields, household, negated_symptoms=negated)
        assert ts_results[name] == py_res, f"TS/Python readback mismatch on {name}:\n  TS: {ts_results[name]}\n  PY: {py_res}"
