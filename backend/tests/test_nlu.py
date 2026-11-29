import json
from base64 import b64encode
from datetime import date, timedelta

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from app.nlu import llm
from app.nlu.extract import apply_correction, extract
from app.nlu.intent import classify
from app.nlu.numbers import HINDI, ROMAN, parse_number
from app.nlu.speech import number_words_hi, question_for, readback
from app.voice import routes


@pytest.fixture(autouse=True)
def without_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)


@pytest.fixture
def households():
    dob = (date.today() - timedelta(days=2)).isoformat()
    rows = [
        (1, "Sunita Devi", "सुनीता देवी", "pregnant", 7, None, ["Ramesh ki patni", "रमेश की पत्नी"]),
        (2, "Sunita Kumari", "सुनीता कुमारी", "eligible_couple", None, None, []),
        (3, "Rekha Kumari", "रेखा कुमारी", "newborn", None, dob, []),
        (4, "Pooja Devi", "पूजा देवी", "eligible_couple", None, None, []),
        (5, "Anjali", "अंजलि", "child", None, None, []),
        (6, "Lalita Devi", "ललिता देवी", "pregnant", 4, None, []),
    ]
    keys = ("id", "name", "name_hi", "category", "pregnancy_month", "child_dob", "aliases")
    return [dict(zip(keys, row)) for row in rows]


@pytest.mark.parametrize(
    "transcript, expected",
    [
        ("Lalita, chaar mahine, BP check kiya, iron ki goli di",
         {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 4,
          "services_given": ["bp_check", "ifa_tablets"], "symptoms": []}),
        ("Sunita, saat mahine, pairon mein sujan, sir dard bhi hai",
         {"beneficiary_id": 1, "visit_type": "ANC", "pregnancy_month": 7, "symptoms": ["swelling", "headache"]}),
        ("सुनीता सात महीने पैरों में सूजन सिर दर्द",
         {"beneficiary_id": 1, "visit_type": "ANC", "pregnancy_month": 7, "symptoms": ["swelling", "headache"]}),
        ("Rekha ke bachche ko bukhar hai, doodh nahi pi raha",
         {"beneficiary_id": 3, "visit_type": "HBNC", "child_age_days": 2, "symptoms": ["fever", "not_feeding"]}),
        ("Sunita ko Copper-T ke liye bataya",
         {"beneficiary_id": 2, "visit_type": "FP_REFERRAL", "services_given": ["fp_counselling"]}),
        ("सुनीता ७ महीने, BP चेक किया, आयरन की गोली दी",
         {"beneficiary_id": 1, "visit_type": "ANC", "pregnancy_month": 7, "services_given": ["bp_check", "ifa_tablets"]}),
        ("पूजा देवी की नसबंदी हो गई",
         {"beneficiary_id": 4, "visit_type": "FP_REFERRAL", "services_given": ["fp_service_done"]}),
        ("Pooja Devi, antara injection lag gaya",
         {"beneficiary_id": 4, "visit_type": "FP_REFERRAL", "services_given": ["fp_service_done"]}),
        ("पूजा देवी को कॉपर टी लगवाना है",
         {"beneficiary_id": 4, "visit_type": "FP_REFERRAL", "services_given": []}),
        ("Pooja Devi, Copper-T nahi lag gaya",
         {"beneficiary_id": 4, "visit_type": "FP_REFERRAL", "services_given": []}),
        ("Pooja ne Copper-T ke baare mein baat ho gayi",
         {"beneficiary_id": 4, "visit_type": "FP_REFERRAL", "services_given": []}),
        ("Pooja ki nasbandi aaj karwa li",
         {"beneficiary_id": 4, "visit_type": "FP_REFERRAL", "services_given": ["fp_service_done"]}),
        ("पूजा देवी को अंतरा इंजेक्शन नहीं लग गया",
         {"beneficiary_id": 4, "visit_type": "FP_REFERRAL", "services_given": []}),
        ("अंजलि को टीका लगाया",
         {"beneficiary_id": 5, "visit_type": "IMMUNISATION", "services_given": ["vaccine_given"]}),
        ("Anjali ko tika lagana hai",
         {"beneficiary_id": 5, "visit_type": "IMMUNISATION", "services_given": []}),
        ("Lalita ko tika lagaya",
         {"beneficiary_id": 6, "visit_type": "ANC", "services_given": ["tt_injection"]}),
        ("Lalita garbhvati hai, TT tika diya, vajan liya",
         {"beneficiary_id": 6, "visit_type": "ANC", "services_given": ["tt_injection", "weight_check"]}),
        ("Lalita chaar mahine, iron ki goli di aur tika lagana hai",
         {"beneficiary_id": 6, "visit_type": "ANC", "services_given": ["ifa_tablets"]}),
        ("Rekha ke bachche ko bukhar nahi hai, doodh nahi pee rahi",
         {"beneficiary_id": 3, "symptoms": ["not_feeding"]}),
        ("Rekha ke bachche ko bukhar hai doodh nahi pi raha",
         {"beneficiary_id": 3, "symptoms": ["fever", "not_feeding"]}),
        ("Rekha ke bachche ko ek din se bukhar hai",
         {"beneficiary_id": 3, "child_age_days": 2, "symptoms": ["fever"]}),
        ("Rekha ki baby, 3 din ka, bukhar bilkul nahi hai, tez saans",
         {"child_age_days": 3, "symptoms": ["fast_breathing"]}),
        ("रेखा के बच्चे को तीन दिन हुए। बुखार नहीं है, शरीर ठंडा है",
         {"child_age_days": 3, "symptoms": ["cold_body"]}),
        ("रेखा के लइका दू दिन के बा, दूध नइखे पी और देह ठंढा",
         {"child_age_days": 2, "symptoms": ["not_feeding", "cold_body"]}),
        ("Rekha newborn, ek din, peela hai, sust hai aur naabhi mein peep",
         {"child_age_days": 1, "symptoms": ["jaundice", "lethargy", "umbilical_infection"]}),
        ("रेखा का बच्चा दस दिन का है, बहुत तेज बुखार है",
         {"child_age_days": 10, "symptoms": ["fever"]}),
        ("Sunita, सात महीने, कपार दरद बा, पाँव फूलल बा",
         {"beneficiary_id": 1, "symptoms": ["headache", "swelling"]}),
        ("Lalita chaar mahine, khoon aa raha aur dikh raha dhundhla",
         {"beneficiary_id": 6, "symptoms": ["bleeding", "blurred_vision"]}),
        ("ललिता चार महीने, पेट में बहुत तेज़ दर्द, बच्चा नहीं हिल रहा, दौरा, तेज़ बुखार",
         {"visit_type": "ANC", "symptoms": ["severe_abdominal_pain", "reduced_fetal_movement", "fits", "high_fever"]}),
        ("Lalita bahut tez bukhar nahi hai, phc bheja", {"symptoms": [], "referral_made": True}),
        ("Lalita ko refer ki parchi di", {"services_given": ["referral_slip"], "referral_made": True}),
        ("Lalita ko BP check nahi kiya", {"services_given": []}),
        ("रमेश की पत्नी, सात महीने, सूजन", {"beneficiary_id": 1}),
        ("Ramesh ki patni, saat mahine, sujan", {"beneficiary_id": 1}),
        ("सुनीता देवी सात महीने", {"beneficiary_id": 1, "pregnancy_month": 7}),
        ("Anjali ki general visit", {"beneficiary_id": 5, "visit_type": "OTHER"}),
    ],
)
def test_extract(transcript, expected, households):
    result = extract(transcript, households)
    assert result["source"] == "rules"
    assert not result["missing"]
    assert not result["candidates"]
    assert {key: result["fields"][key] for key in expected} == expected


def test_ambiguous_name_and_pick(households):
    draft = extract("Sunita aayi thi", households)
    assert [h["id"] for h in draft["candidates"]] == [1, 2]
    assert draft["fields"]["beneficiary_id"] is None
    assert draft["missing"] == ["beneficiary", "visit_type"]
    assert question_for(draft["missing"], draft["candidates"]) == {
        "text": "Sunita Devi ya Sunita Kumari?", "speech": "सुनीता देवी या सुनीता कुमारी?",
    }
    resolution = apply_correction(draft["fields"], "Sunita Devi", households)
    assert resolution["fields"]["beneficiary_id"] == 1
    assert resolution["fields"]["visit_type"] is None
    assert resolution["missing"] == ["visit_type"]
    assert resolution["candidates"] == []


def test_cross_script_without_name_hi_or_aliases(households):
    del households[0]["name_hi"]
    assert extract("सुनीता सात महीने", households)["fields"]["beneficiary_id"] == 1


def test_fuzzy_match_is_visible(households):
    draft = extract("Sunta, saat mahine, sujan", households)
    assert draft["fields"]["beneficiary_id"] == 1
    assert draft["low_confidence"] == ["beneficiary_id"]


@pytest.mark.parametrize("transcript", ["Sunta Kumari aayi thi", "सुनीता कुमाली आई थी"])
def test_a_fuzzy_full_name_can_resolve_a_duplicate_first_name(transcript, households):
    draft = extract(transcript, households)
    assert draft["fields"]["beneficiary_id"] == 2
    assert draft["low_confidence"] == ["beneficiary_id"]


@pytest.mark.parametrize("answer", ["nahi, aath mahine", "नहीं आठ महीने", "8 महीने"])
def test_only_pregnancy_month_is_corrected(answer, households):
    fields = extract("Sunita saat mahine sujan aur sir dard", households)["fields"]
    assert apply_correction(fields, answer, households)["fields"] == {**fields, "pregnancy_month": 8}


@pytest.mark.parametrize(
    "answer, symptoms",
    [("bukhar nahi, sirf sir dard", ["headache"]), ("बुखार नहीं सिर दर्द", ["headache"]), ("koi lakshan nahi", [])],
)
def test_only_symptoms_are_corrected(answer, symptoms, households):
    fields = extract("Lalita, chaar mahine, khun aa raha, BP check kiya", households)["fields"]
    assert apply_correction(fields, answer, households)["fields"] == {**fields, "symptoms": symptoms}


def test_correction_can_remove_service(households):
    fields = extract("Lalita, chaar mahine, BP check kiya, iron ki goli di", households)["fields"]
    assert apply_correction(fields, "BP check nahi kiya", households)["fields"] == {
        **fields, "services_given": ["ifa_tablets"],
    }


def test_missing_month_followup_accepts_a_single_number(households):
    draft = extract("Lalita 14 mahine", households)
    assert draft["missing"] == ["pregnancy_month"]
    corrected = apply_correction(draft["fields"], "चार", households)
    assert corrected["fields"]["pregnancy_month"] == 4
    assert not corrected["missing"]


@pytest.mark.parametrize("value", range(32))
def test_number_inputs_in_both_scripts(value):
    assert parse_number(ROMAN[value]) == value
    assert parse_number(HINDI[value]) == value
    assert parse_number(str(value).translate(str.maketrans("0123456789", "०१२३४५६७८९"))) == value


@pytest.mark.parametrize(
    "value, expected",
    [(0, "शून्य"), (7, "सात"), (31, "इकतीस"), (42, "बयालीस"), (81, "इक्यासी"), (99, "निन्यानवे"), (100, "सौ")],
)
def test_number_words_hi(value, expected):
    assert number_words_hi(value) == expected


@pytest.mark.parametrize(
    "transcript, intent",
    [
        ("aaj kahan jaana hai", "today_list"), ("आज कहाँ जाना है?", "today_list"),
        ("list batao", "today_list"), ("mera hisaab", "hisaab"), ("kitna paisa", "hisaab"),
        ("हिसाब बताओ", "hisaab"), ("haan", "yes"), ("ha", "yes"), ("sahi", "yes"),
        ("theek hai", "yes"), ("हाँ", "yes"), ("सही", "yes"), ("जी", "yes"),
        ("nahi", "no"), ("galat", "no"), ("नहीं", "no"),
        ("nahi, आठ महीने", "log_visit"), ("Rekha ke bachche ko bukhar nahi", "log_visit"),
        ("Sunita aayi thi", "log_visit"), ("Lalita chaar mahine", "log_visit"),
        ("", "unknown"), ("hello there", "unknown"),
    ],
)
def test_intents(transcript, intent):
    assert classify(transcript) == intent


def test_bilingual_readback(households):
    fields = extract("Sunita saat mahine sujan aur sir dard", households)["fields"]
    assert readback(fields, households[0]) == {
        "text": "Sunita Devi, saat (7) mahine pregnant, sujan aur sir dard. Sahi hai?",
        "speech": "सुनीता देवी, सात महीने की गर्भवती, सूजन और सिर दर्द। सही है?",
    }


def test_gemini_enabled_only_for_unresolved_draft_and_preserves_rules(households, monkeypatch):
    def response(url, *, headers, json: dict, timeout):
        assert url.endswith("/test-gemini:generateContent")
        assert headers["x-goog-api-key"] == "test-key"
        assert json["generationConfig"]["responseFormat"]["text"]["mimeType"] == "APPLICATION_JSON"
        assert timeout == 8.0
        assert "phone_last4" not in json["contents"][0]["parts"][0]["text"]
        return httpx.Response(
            200, request=httpx.Request("POST", url),
            json={"candidates": [{"content": {"parts": [{"text": model_output}]}}]},
        )

    known = extract("Lalita chaar mahine", households)["fields"]
    model_output = json.dumps({**known, "symptoms": ["swelling"]})
    monkeypatch.setattr(llm.httpx, "post", response)
    assert llm.extract_fields("unmatched chaar mahine", households) is None
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-gemini")
    draft = extract("anjaan chaar mahine", households)
    assert draft["fields"] == known
    assert draft["source"] == "llm"
    assert draft["low_confidence"] == ["beneficiary_id"]
    assert extract("Lalita chaar mahine", households)["source"] == "rules"
    assert len(extract("Sunita aayi thi", households)["candidates"]) == 2
    model_output = json.dumps({**known, "symptoms": ["invalid_code"]})
    assert llm.extract_fields("unmatched chaar mahine", households) is None


@pytest.fixture
def voice_client():
    app = FastAPI()
    app.include_router(routes.router)

    @app.exception_handler(HTTPException)
    async def errors(_: Request, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    with TestClient(app) as client:
        yield client


def test_voice_routes_without_key(voice_client):
    stt = voice_client.post("/api/stt", files={"audio": ("visit.webm", b"fake audio", "audio/webm")})
    tts = voice_client.post("/api/tts", json={"text": "ठीक है", "lang": "hi-IN"})
    for response in (stt, tts):
        assert response.status_code == 503
        assert response.json() == {"error": "key not set"}


def test_voice_routes_keyed_round_trip_without_network(voice_client, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    wav_header = b"RIFF\x00\x00\x00\x00WAVE"
    async_client = httpx.AsyncClient

    def provider(request):
        assert request.url.host == "api.sarvam.ai"
        assert request.headers["api-subscription-key"] == "test-key"
        if request.url.path == "/speech-to-text":
            assert b'name="file"; filename="visit.webm"' in request.content
            assert b"saaras:v4" in request.content
            return httpx.Response(200, json={"transcript": "सुनीता सात महीने"})
        assert request.url.path == "/text-to-speech"
        assert json.loads(request.content) == {
            "text": "ठीक है", "language_code": "hi-IN", "model": "bulbul:v4-flash",
            "speaker": "simran_hi_conversation", "output_audio_codec": "wav",
            "pace": 1.0, "temperature": 0.5,
        }
        return httpx.Response(200, json={"audios": [b64encode(wav_header).decode()]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: async_client(
        transport=httpx.MockTransport(provider), **options
    ))
    stt = voice_client.post("/api/stt", files={"audio": ("visit.webm", b"fake audio", "audio/webm")})
    assert stt.json() == {"transcript": "सुनीता सात महीने"}
    tts = voice_client.post("/api/tts", json={"text": "ठीक है", "lang": "hi-IN"})
    assert tts.headers["content-type"] == "audio/wav"
    assert tts.content == wav_header
