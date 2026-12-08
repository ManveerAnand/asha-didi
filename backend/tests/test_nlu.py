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
        ("हिसाब बताओ", "hisaab"), ("paisa kahan atka hai", "hisaab"), ("kitna atka hai", "hisaab"),
        ("pending kyun hai", "hisaab"), ("पैसा कहाँ अटका है", "hisaab"), ("kitna paisa baaki hai", "hisaab"),
        ("paisa kyun nahi aaya", "hisaab"), ("hamar paisa kahe atkal ba", "hisaab"),
        ("Sunita ka BP check baaki hai", "log_visit"), ("haan", "yes"), ("ha", "yes"), ("sahi", "yes"),
        ("theek hai", "yes"), ("हाँ", "yes"), ("सही", "yes"), ("जी", "yes"),
        ("haan haan, darj kar do", "yes"), ("haan submit kar do", "yes"),
        ("haan sahi hai, likh lo", "yes"), ("हाँ दर्ज करो", "yes"),
        ("haan, likh lijiye", "yes"), ("हाँ दर्ज कर लीजिए", "yes"),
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
        "text": "Achha, Sunita ji ko pairon mein sujan aur sir dard hai. Garbhavastha mein sujan aur sir dard khatre ka sanket hai, unhe aaj hi PHC le jaiye. Aur wo saat (7) mahine ki garbhvati hain. Yahi likh doon?",
        "speech": "अच्छा, सुनीता जी को पैरों में सूजन और सिर दर्द है। गर्भावस्था में सूजन और सिर दर्द ख़तरे का संकेत है, उन्हें आज ही पीएचसी ले जाइए। और वो सात महीने की गर्भवती हैं। यही लिख दूँ?",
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
    model_output = json.dumps({**{k: v for k, v in known.items() if k not in ("readings", "other")}, "symptoms": ["swelling"]})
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


def test_voice_routes_keyed_round_trip_without_network(voice_client, monkeypatch, tmp_path):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setenv("TTS_CACHE_DIR", str(tmp_path))
    mp3_header = b"ID3\x03\x00\x00\x00\x00\x00\x00fake-mp3"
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
            "speaker": "simran_hi_conversation", "output_audio_codec": "mp3",
            "pace": 1.0, "temperature": 0.5,
        }
        return httpx.Response(200, json={"audios": [b64encode(mp3_header).decode()]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: async_client(
        transport=httpx.MockTransport(provider), **options
    ))
    stt = voice_client.post("/api/stt", files={"audio": ("visit.webm", b"fake audio", "audio/webm")})
    assert stt.json() == {"transcript": "सुनीता सात महीने"}
    tts = voice_client.post("/api/tts", json={"text": "ठीक है", "lang": "hi-IN"})
    assert tts.headers["content-type"] == "audio/mpeg"
    assert tts.content == mp3_header


@pytest.mark.parametrize(
    "transcript, beneficiary, kind, month, symptoms, services",
    [
        ("Matlab Sunita, woh pehla mahina hai abhi, BP naap liya",
         1, "ANC", 1, [], ["bp_check"]),
        ("दीदी सुनीता ने बताया दूसरा महीना लगा है। कल फिर जाऊँगी।",
         1, "ANC", 2, [], []),
        ("Ramesh ki patni ke ghar gayil rahal, teesra mahina ba, लोहे की गोली दी",
         1, "ANC", 3, [], ["ifa_tablets"]),
        ("हाँ, सुनीता को चौथा मास लगा है, कह रही थीं कि कोई दिक्कत नहीं",
         1, "ANC", 4, [], []),
        ("सुनीता दीदी, पाँचवाँ महिना चलत बा, माथा दुख रहा है",
         1, "ANC", 5, ["headache"], []),
        ("Kal gayi thi, Sunita ka chhatha mahina chal raha hau, pet me bahut dard",
         1, "ANC", 6, ["severe_abdominal_pain"], []),
        ("सुनिता के घर गए थे ना, सातवें महीने में पेट में बच्चा हिल नहीं रहा",
         1, "ANC", 7, ["reduced_fetal_movement"], []),
        ("Ramesh ki patni ka aathwaan mahina chal raha ba, pair suj gail",
         1, "ANC", 8, ["swelling"], []),
        ("वो सुनीता का नौवाँ महीना है न। सर दुखता है और पाँव फूलल बा।",
         1, "ANC", 9, ["headache", "swelling"], []),
        ("Are woh सुनिता ke पैर सूज गए हैं आज subah se",
         1, "ANC", 7, ["swelling"], []),
        ("Woh Sunita ko daure pad rahe hain didi, abhi ghar se aa rahi hoon",
         1, "ANC", 7, ["fits"], []),
        ("Sunita ko dekhne gayi thi na, aankhon se saaf nahi dikh raha",
         1, "ANC", 7, ["blurred_vision"], []),
        ("हाँ दीदी, सुनीता के यहाँ गई थी, खून भी निकला",
         1, "ANC", 7, ["bleeding"], []),
        ("Woh Sunita bolat rahal halchal kam ba abahi",
         1, "ANC", 7, ["reduced_fetal_movement"], []),
        ("सुनीता कह रही थी ना, पेट में बहुत तेज़ दर्द उठा",
         1, "ANC", 7, ["severe_abdominal_pain"], []),
        ("रेखा का नवजात बच्चा दू दिन का है, उसको झटके आए",
         3, "HBNC", None, ["fits"], []),
        ("Rekha ke baby ki saans tej chal rahi ba, do din ka hai",
         3, "HBNC", None, ["fast_breathing"], []),
        ("Are Rekha Kumari ka baby hai na, dudh naikhe piyat",
         3, "HBNC", None, ["not_feeding"], []),
        ("Rekha ka bachcha, अरे ठंडा है, बुखार बिल्कुल नहीं बा",
         3, "HBNC", None, ["cold_body"], []),
        ("Anjli ke ghar gayi thi, पोलियो का टीका लगवा दिया",
         5, "IMMUNISATION", None, [], ["vaccine_given"]),
        ("Pooja didi se nas bandi ke khatir baat ki, kal phir dekhungi",
         4, "FP_REFERRAL", None, [], ["fp_counselling"]),
        ("पूजा ने कहा ना, कॉपर टी आज लग गया बा",
         4, "FP_REFERRAL", None, [], ["fp_service_done"]),
        ("रमेश की पत्नी के घर जा के आए, आज सातवां महीना है, कपार दुखता बा",
         1, "ANC", 7, ["headache"], []),
        ("Didi Sunita ke ghar gayi thi, झटके नहीं आए aur baaki theek",
         None, None, None, [], []),
    ],
)
def test_conversational_visit_transcripts(transcript, beneficiary, kind, month, symptoms, services, households):
    result = extract(transcript, households)
    fields = result["fields"]
    assert (fields["beneficiary_id"], fields["visit_type"], fields["pregnancy_month"]) == (beneficiary, kind, month)
    assert fields["symptoms"] == symptoms
    assert fields["services_given"] == services
    if beneficiary is None:
        assert [h["id"] for h in result["candidates"]] == [1, 2]


@pytest.mark.parametrize(
    "transcript, expected",
    [
        ("दीदी, हां जी, सही है।", "yes"),
        ("Bilkul sahi ji!", "yes"),
        ("Haan didi, bilkul sahi hai", "yes"),
        ("ठीक है, दीदी", "yes"),
        ("हाँ, जी", "yes"),
        ("दीदी, हो गया।", "yes"),
        ("जी, सही बात।", "yes"),
        ("हँ, ठीक बाटे।", "yes"),
        ("दीदी, आज किस घर जाना है पहले?", "today_list"),
        ("Didi jara aaj ki list bata do", "today_list"),
        ("Matlab kahan jana hai abhi didi", "today_list"),
        ("हाँ दीदी, मगर रेखा कुमारी", "log_visit"),
        ("Haan lekin mera matlab Sunita Kumari tha", "log_visit"),
        ("दीदी हमार हिसाब आज बताईं", "hisaab"),
    ],
)
def test_conversational_intents(transcript, expected):
    assert classify(transcript) == expected


@pytest.mark.parametrize(
    "answer",
    ["Haan ji, lekin aathvan mahina chal raha ba", "हाँ मगर आठवाँ महीना चल रहा है दीदी"],
)
def test_ordinal_after_assent_is_a_correction(answer, households):
    draft = extract("सुनीता को सात महीने हैं और पैर में सूजन है", households)
    assert classify(answer) == "log_visit"
    assert apply_correction(draft["fields"], answer, households)["fields"] == {
        **draft["fields"], "pregnancy_month": 8,
    }


@pytest.mark.parametrize(
    "transcript, expected",
    [
        ("आठवां महीना है हाथ पैर में सूजन है माथा भी दुखता है",
         {"pregnancy_month": 8, "symptoms": ["swelling", "headache"]}),
        ("सुनीता का पैर सूजल बा, कपार दुखाता",
         {"beneficiary_id": 1, "symptoms": ["swelling", "headache"]}),
        ("ललिता देवी पांचवा महीना", {"pregnancy_month": 5}),
        ("ललिता देवी पाँचवाँ महीना", {"pregnancy_month": 5}),
        ("ललिता देवी पांचवां महीना", {"pregnancy_month": 5}),
        ("ललिता देवी पंचवा महीना", {"pregnancy_month": 5}),
        ("naal mein pus hai", {"symptoms": ["umbilical_infection"]}),
        ("बच्चा ठंडा पड़ गया है सांस जल्दी जल्दी ले रहा है", {"symptoms": ["cold_body", "fast_breathing"]}),
        ("ना सूजन ना बुखार", {"symptoms": []}),
        ("पूजा को अंतरा का इंजेक्शन लगा", {"beneficiary_id": 4, "services_given": ["fp_service_done"]}),
        # Additional conversational visits.
        ("सुनीता सात महिने, कपार कल से दुखात बा", {"pregnancy_month": 7, "symptoms": ["headache"]}),
        ("Ramesh ki patni ka saatwaan mahina, sir zyada dukhta raha",
         {"beneficiary_id": 1, "pregnancy_month": 7, "symptoms": ["headache"]}),
        ("ललिता को माथा बिल्कुल नहीं दुख रहा लेकिन खून भी आया", {"symptoms": ["bleeding"]}),
        ("सुनीता के पाँव सूजने लगे जब से घर आई हैं", {"visit_type": "ANC", "symptoms": ["swelling"]}),
        ("ललिता का पचहत्तर महीना चल रहा है", {"pregnancy_month": None}),
        ("ललिता का सड़वा महीना बताया", {"pregnancy_month": None}),
        ("Lalita panch ya chhe mahine pregnant hai", {"pregnancy_month": None}),
        ("ललिता ५-६ महीने की गर्भवती है", {"pregnancy_month": None}),
        ("Lallita 5.5 months pregnant", {"pregnancy_month": None}),
        ("रेखा के नवजात की naal से पीप आ रहा है", {"symptoms": ["umbilical_infection"]}),
        ("रेखा का बच्चा साँस बहुत तेज़ तेज़ ले रहा है", {"symptoms": ["fast_breathing"]}),
        ("रेखा का बच्चा साँसें एकदम जल्दी जल्दी खींचता है", {"symptoms": ["fast_breathing"]}),
        ("Sunita ke yahan koi sujan ya bukhar kuch bhi nahi hai", {"symptoms": [], "beneficiary_id": None}),
        ("Sunita Devi ko na sujan thi na bukhar tha lekin kapar ab dukhata hai", {"symptoms": ["headache"]}),
        ("Rekha ke newborn ko bukharr hai abhi", {"symptoms": ["fever"]}),
        ("रेखा के नवजात को बुखार है और नाल में मवाद नहीं", {"symptoms": ["fever"]}),
        ("Pooja ka antara ka injection abhi nahi laga", {"services_given": []}),
    ],
)
def test_morphology_and_scope_in_visit_transcripts(transcript, expected, households):
    result = extract(transcript, households)
    assert {key: result["fields"][key] for key in expected} == expected
    if "pregnancy_month" in expected and expected["pregnancy_month"] is None:
        assert "pregnancy_month" in result["missing"]


@pytest.mark.parametrize(
    "transcript, expected",
    [
        ("हाँ बिल्कुल ठीक है", "yes"),
        ("सब सही है", "yes"),
        ("theek", "yes"),
        ("nahi nahi", "no"),
        ("नहीं महीना गलत है", "no"),
        ("आज किसके घर जाना है", "today_list"),
        ("इस महीने कितने रुपये बने", "hisaab"),
        # Additional conversational intents.
        ("हां जी सब एकदम सही", "yes"),
        ("Haan didi, bilkul thik ba", "yes"),
        ("दीदी, सब सही है लेकिन सातवाँ महीना", "log_visit"),
        ("Haan lekin kapar bahut dukhat ba", "log_visit"),
        ("नहीं ये नाम सही नहीं है दीदी", "no"),
        ("नहीं दीदी छठा महीना चल रहा है", "log_visit"),
        ("दिदी बताइए आज किनके घर जाऊँ", "today_list"),
        ("Kitni kamai is month ki hui didi", "hisaab"),
        ("कपार आज से दुखात बा", "log_visit"),
        ("हां पता नहीं शायद", "unknown"),
    ],
)
def test_compositional_intent_scoring(transcript, expected):
    assert classify(transcript) == expected


@pytest.mark.parametrize(("transcript", "expected"), [
    ("mark kar do", "yes"), ("mark it as done", "yes"), ("done", "yes"), ("डन", "yes"),
    ("ho gaya", "yes"), ("kar do", "yes"), ("कर दो", "yes"), ("jod do", "yes"), ("जोड़ दो", "yes"),
    ("save", "yes"), ("सेव", "yes"), ("ok", "yes"), ("okay", "yes"), ("ओके", "yes"),
    ("theek hai", "yes"), ("haan mark kar do", "yes"), ("हाँ मार्क कर दो", "yes"),
    ("yes", "yes"), ("yes mark it as done", "yes"), ("ok mark it as done", "yes"), ("confirm", "yes"),
    ("mat karo", "no"), ("मत करो", "no"), ("rukko", "no"), ("ruko", "no"), ("cancel", "cancel"),
    ("ok mark it as done but BP check kiya", "log_visit"),
    ("हाँ मार्क कर दो लेकिन नौ महीने", "log_visit"),
])
def test_voice_save_and_stop_vocabulary(transcript, expected):
    assert classify(transcript) == expected


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("koi taklif nahi", {"symptoms": []}),
        ("सूजन या सिर दर्द जैसी कोई समस्या नहीं", {"symptoms": []}),
        ("दीदी माथा आज नहीं दुखा, पर हलचल कम बा", {"symptoms": ["reduced_fetal_movement"]}),
        ("चार नहीं, अठवा महीना चल रहा है", {"pregnancy_month": 8}),
    ],
)
def test_morphology_in_draft_corrections(answer, expected, households):
    draft = extract("ललिता चार महीने सूजन और सिर दर्द", households)
    result = apply_correction(draft["fields"], answer, households)
    assert result["fields"] == {**draft["fields"], **expected}


@pytest.mark.parametrize(
    "transcript, expected",
    [
        ("सुनीता के दोनों पैर फूले हुए हैं", ["swelling"]),
        ("ललिता का चेहरा फूला हुआ है", ["swelling"]),
        ("सुनिता की देह फूली है", ["swelling"]),
        ("फूले हुए", ["swelling"]),
        ("Sunita ke paon phoole nahin hain", []),
        ("रेखा के बच्चे की साँस फूली हुई है", ["fast_breathing"]),
        ("ललिता का सिर भारी है", ["headache"]),
        ("माथा भी भारीपन लग रहा है", ["headache"]),
        ("Kapaar ab bahut bhaari ba", ["headache"]),
        ("रेखा के बच्चे की देह गरम है", ["fever"]),
        ("बच्चे का बदन बहुत गर्म है", ["fever"]),
        ("Rekha ke bachche ka badan garam bate", ["fever"]),
        ("Didi, bachwa tapat ba", ["fever"]),
        ("देह बिल्कुल गरम नहीं है", []),
        ("रेखा ने गरम पानी दिया", []),
        ("रोटी फूली हुई है", []),
    ],
)
def test_inflected_swelling_discomfort_and_fever(transcript, expected, households):
    assert extract(transcript, households)["fields"]["symptoms"] == expected


@pytest.mark.parametrize(
    "transcript, expected",
    [
        ("सही लिखा है", "yes"),
        ("जी, एकदम सही लिखा है दीदी", "yes"),
        ("कर दो सेव", "yes"),
        ("save kar do", "yes"),
        ("darj karo", "yes"),
        ("दीदी सेव कर दीजिए", "yes"),
        ("ok", "yes"),
        ("okay", "yes"),
        ("thik hai", "yes"),
        ("save mat karo", "no"),
        ("Okay, lekin aath mahine", "log_visit"),
        ("सही नहीं लिखा है", "no"),
    ],
)
def test_readback_and_save_confirmations(transcript, expected):
    assert classify(transcript) == expected


def test_joined_and_misheard_save_commands_are_yes():
    from app.nlu.intent import classify
    for said in ["haan kardo darj", "हाँ करदो दर्ज", "हाँ, कर दूँ दर्ज?", "करदो", "haan kardo"]:
        assert classify(said) == "yes", said
    assert classify("haan kardo, lekin aath mahine") == "log_visit"


def test_child_age_uses_days_only_for_newborns():
    from app.nlu.speech import child_age
    assert child_age(7) == ("saat (7) din", "सात दिन")
    assert child_age(59)[0].endswith("din")
    assert child_age(60) == ("do (2) mahine", "दो महीने")
    assert child_age(405) == ("ek saal ek mahine", "एक साल एक महीने")
    assert child_age(365) == ("ek saal", "एक साल")
    back = readback({"beneficiary_name": "Khushi", "visit_type": "IMMUNISATION", "child_age_days": 405,
                     "services_given": ["vaccine_given"]}, None)
    assert "405" not in back["text"] and "ek saal ek mahine" in back["text"]
