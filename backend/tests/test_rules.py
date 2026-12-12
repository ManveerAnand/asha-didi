import pytest

from app.claims import number_words_hi
from app.danger import RULES, evaluate


HOUSEHOLD = {"id": 1, "name": "Sunita Devi", "name_hi": "सुनीता देवी"}


@pytest.mark.parametrize(
    ("kind", "symptoms", "age", "expected"),
    [
        ("ANC", ["swelling"], None, []),
        ("ANC", ["headache"], None, []),
        ("ANC", ["bleeding", "swelling", "headache", "blurred_vision", "fits", "high_fever",
                 "severe_abdominal_pain", "reduced_fetal_movement"], None,
         [f"ANC-{n:02}" for n in range(1, 8)] + ["ANC-14"]),
        ("HBNC", ["fever", "not_feeding", "fast_breathing", "cold_body", "jaundice", "lethargy",
                  "umbilical_infection"], 1, [f"HBNC-{n:02}" for n in range(1, 8)]),
        ("HBNC", ["jaundice"], 0, ["HBNC-05"]),
        ("HBNC", ["jaundice"], None, []),
        ("HBNC", ["jaundice", "not_feeding"], 2, ["HBNC-02"]),
        ("IMMUNISATION", ["jaundice", "fever"], 280, ["HBNC-01"]),
        ("FP_REFERRAL", ["jaundice", "fever", "swelling", "headache"], 0, []),
    ],
)
def test_danger_requires_type_symptoms_and_age(kind, symptoms, age, expected):
    alerts = evaluate({"visit_type": kind, "symptoms": symptoms, "child_age_days": age}, HOUSEHOLD)
    assert [alert["rule_id"] for alert in alerts] == expected
    for alert in alerts:
        assert alert["household_id"] == HOUSEHOLD["id"]
        assert "danger sign" not in alert["text"].lower() and "refer" not in alert["text"].lower()
        assert "रेफर" not in alert["speech"] and "रेफ़र" not in alert["speech"]
        assert "khatre ka sanket hai." in alert["text"] and "le jaiye, der mat kijiye." in alert["text"]
        assert "ख़तरे का संकेत है।" in alert["speech"] and "ले जाइए, देर मत कीजिए।" in alert["speech"]
        if kind == "ANC":
            assert "Sunita Devi ko aaj hi PHC le jaiye, der mat kijiye." in alert["text"]
            assert "सुनीता देवी को आज ही पीएचसी ले जाइए, देर मत कीजिए।" in alert["speech"]
        else:
            assert "Sunita Devi ke bachche ko aaj hi PHC le jaiye, der mat kijiye." in alert["text"]
            assert "सुनीता देवी के बच्चे को आज ही पीएचसी ले जाइए, देर मत कीजिए।" in alert["speech"]


def test_rule_metadata_has_distinct_rules():
    assert len(RULES) == len({rule["id"] for rule in RULES}) == 44
    assert all("{name}" in rule["text"] and "{name}" in rule["speech"] for rule in RULES)
    for rule in RULES:
        assert "danger sign" not in rule["text"].lower() and "refer" not in rule["text"].lower()
        assert "रेफर" not in rule["speech"] and "रेफ़र" not in rule["speech"]
        if rule["id"] == "HBNC-09":
            assert "salah dijiye." in rule["text"] and "सलाह दीजिए।" in rule["speech"]
            continue
        assert "khatre ka sanket hai." in rule["text"] and "le jaiye, der mat kijiye." in rule["text"]
        assert "ख़तरे का संकेत है।" in rule["speech"] and "ले जाइए, देर मत कीजिए।" in rule["speech"]
        if rule["applies_to"] == "newborn":
            assert "{name} ke bachche ko aaj hi" in rule["text"]
            assert "{name} के बच्चे को आज ही" in rule["speech"]
        else:
            assert "{name} ko aaj hi PHC le jaiye, der mat kijiye." in rule["text"]
            assert "{name} को आज ही पीएचसी ले जाइए, देर मत कीजिए।" in rule["speech"]


@pytest.mark.parametrize(
    ("amount", "words"),
    [
        (0, "शून्य"),
        (99, "निन्यानवे"),
        (600, "छह सौ"),
        (3450, "तीन हज़ार चार सौ पचास"),
        (99999, "निन्यानवे हज़ार नौ सौ निन्यानवे"),
    ],
)
def test_hindi_amount_words(amount, words):
    assert number_words_hi(amount) == words
