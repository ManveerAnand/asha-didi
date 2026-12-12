import asyncio
import json
import logging
import time
import ssl
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.brain import agent
from app.brain import llm
from app.brain import routes as brain_routes
from app.brain import tools as brain_tools
from app.brain.llm import GEMINI_MODEL, SARVAM_MODEL, SARVAM_URL
from app.db import connect
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_MODEL", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


def turn(client, transcript, previous=None, screen="home", engine_mode="auto"):
    response = client.post("/api/converse", json={
        "session_id": previous["session_id"] if previous else None, "transcript": transcript,
        "screen": screen, "engine_mode": engine_mode,
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert {"session_id", "reply", "actions", "expect_reply", "brain"} <= set(data) <= {
        "session_id", "reply", "actions", "expect_reply", "brain", "silent",
    }
    assert set(data["reply"]) == {"text", "speech"}
    # Tone: "didi" at most once in any reply, across every conversation these tests drive.
    assert data["reply"]["text"].lower().count("didi") <= 1 and data["reply"]["speech"].count("दीदी") <= 1, data["reply"]
    return data


def action(response, kind):
    return next(item for item in response["actions"] if item["type"] == kind)


def mock_provider(monkeypatch, responses, provider="gemini"):
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", "test-key")
    sequence = iter(responses)
    requests = []

    async def handle(request):
        body = json.loads(request.content)
        requests.append((request, body))
        next_response = next(sequence)
        if isinstance(next_response, tuple) and isinstance(next_response[0], float):
            delay, next_response = next_response
            await asyncio.sleep(delay)
        if isinstance(next_response, Exception):
            raise next_response
        if isinstance(next_response, int):
            return httpx.Response(next_response)
        if request.url.host == "generativelanguage.googleapis.com":
            if isinstance(next_response, tuple):
                name, args = next_response
                parts = [{"functionCall": {"name": name, "args": args}, "thoughtSignature": "test-signature"}]
            else:
                text = next_response if isinstance(next_response, str) else json.dumps(next_response, ensure_ascii=False)
                parts = [{"text": text}]
            return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": parts}}]})
        if isinstance(next_response, tuple):
            name, args = next_response
            message = {"role": "assistant", "content": None,
                       "tool_calls": [{"id": "call-1", "type": "function",
                                       "function": {"name": name, "arguments": json.dumps(args)}}]}
        else:
            message = {"role": "assistant", "content": json.dumps(next_response, ensure_ascii=False)}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(agent, "httpx", SimpleNamespace(
        AsyncClient=lambda: httpx.AsyncClient(transport=transport), HTTPError=httpx.HTTPError,
        HTTPStatusError=httpx.HTTPStatusError, TimeoutException=httpx.TimeoutException,
    ))
    return requests


FINAL = {"text": "Didi, sahi hai?", "speech": "दीदी, सही है?"}


def test_gemini_narration_correction_and_save(client, monkeypatch):
    requests = mock_provider(monkeypatch, [
        ("upsert_draft", {"fields": {"beneficiary_id": 1, "visit_type": "ANC", "pregnancy_month": 7,
                                    "symptoms": ["swelling", "headache"], "services_given": ["ifa_tablets"]}}),
        ("upsert_draft", {"fields": {"pregnancy_month": 8}}),
    ])
    first = turn(client, "Are Sunita, Ramesh ji wali, uske pair phool se gaye aur sir phat raha tha. Saat mahine. Iron de aaye.")
    draft = action(first, "show_draft")["draft"]
    assert (first["brain"], first["expect_reply"], draft["source"]) == ("gemini", True, "llm")
    assert draft["fields"]["symptoms"] == ["swelling", "headache"]
    assert draft["fields"]["services_given"] == ["ifa_tablets"]
    assert str(requests[0][0].url).endswith(f"/{GEMINI_MODEL}:generateContent")
    assert requests[0][0].headers["x-goog-api-key"] == "test-key"
    declaration = requests[0][1]["tools"][0]["functionDeclarations"][0]
    assert "parametersJsonSchema" in declaration
    context = json.loads(requests[0][1]["contents"][0]["parts"][0]["text"])
    assert len([h for h in context["households"] if h["name"].startswith("Sunita")]) == 3
    assert "phone_last4" not in context["households"][0]
    assert len(requests) == 1  # the software reads the draft back; no extra model round

    second = turn(client, "Nahi nahi, aath mahine", first, "draft")
    corrected = action(second, "show_draft")["draft"]
    assert corrected["draft_id"] == draft["draft_id"]
    assert corrected["fields"] == {**draft["fields"], "pregnancy_month": 8}
    assert second["session_id"] == first["session_id"]

    third = turn(client, "sab sahi hai", second, "draft")
    result = action(third, "confirmed")["result"]
    assert third["brain"] == "rules"
    assert len(requests) == 2
    assert result["visit"]["pregnancy_month"] == 8
    assert [alert["rule_id"] for alert in result["alerts"]] == ["ANC-02"]
    assert third["reply"]["speech"].startswith(result["alerts"][0]["speech"])
    assert result["claim_lines"][0]["amount"] == 300


def test_three_sunitas_and_husband_disambiguation(client, monkeypatch):
    mock_provider(monkeypatch, [
        ("upsert_draft", {"fields": {"beneficiary_id": 1, "visit_type": "OTHER"}}), FINAL,
    ])
    first = turn(client, "Sunita ke ghar bas milne gayi thi")
    choices = action(first, "disambiguate")
    assert len(choices["candidates"]) == 3
    assert {"Ramesh", "Suresh", "Mahesh"} == {h["husband_name"] for h in choices["candidates"]}
    assert first["reply"] == choices["question"] == {
        "text": "Kaun si Sunita? Ramesh ji wali, Suresh ji wali, ya Mahesh ji wali?",
        "speech": "कौन सी सुनीता? रमेश जी वाली, सुरेश जी वाली, या महेश जी वाली?",
    }
    assert choices["candidates"][0]["tola"] == "Purab tola"
    assert choices["candidates"][0]["landmark"] == "Peepal ke paas"
    assert "Ramesh" in choices["candidates"][0]["summary_text"]
    second = turn(client, "Ramesh ji wali", first, "draft")
    assert action(second, "show_draft")["draft"]["fields"]["beneficiary_id"] == 1
    assert not any(item["type"] == "disambiguate" for item in second["actions"])


def test_disambiguation_uses_tola_only_for_shared_relative(client):
    with connect(write=True) as db:
        db.execute("UPDATE households SET husband_name = 'Ramesh' WHERE id = 2")
        db.execute("UPDATE households SET father_name = husband_name, husband_name = NULL WHERE id = 17")
    first = turn(client, "Sunita aayi thi")
    assert first["reply"] == {
        "text": "Kaun si Sunita? Purab tola wali, Mandir tola wali, ya Mahesh ji wali?",
        "speech": "कौन सी सुनीता? पूरब टोला वाली, मंदिर टोला वाली, या महेश जी वाली?",
    }
    picked = turn(client, "Mandir tola wali", first, "draft")
    assert action(picked, "show_draft")["draft"]["fields"]["beneficiary_id"] == 2


def test_gemini_household_question_without_draft(client, monkeypatch):
    mock_provider(monkeypatch, [("get_household", {"id": 1}), FINAL])
    reply = turn(client, "Sunita ka kaun sa mahina chal raha hai?")
    assert [item["type"] for item in reply["actions"]] == ["show_household"]
    assert "saat (7)" in reply["reply"]["text"]
    assert "सात" in reply["reply"]["speech"]


def test_sarvam_add_household_after_confirmation(client, monkeypatch):
    fields = {"name": "Kavita", "name_hi": "कविता", "husband_name": "Mohan", "tola": "Uttar tola",
              "category": "pregnant", "pregnancy_month": 3}
    requests = mock_provider(monkeypatch, [("add_household", {"fields": fields})], provider="sarvam")
    first = turn(client, "Naya ghar jodo: Kavita, Mohan ki patni, Uttar tola, teen mahine pregnant")
    assert first["brain"] == "sarvam"
    assert first["expect_reply"] and not first["actions"]
    assert not any(h["name"] == "Kavita" for h in client.get("/api/households").json())
    assert str(requests[0][0].url) == SARVAM_URL
    assert requests[0][1]["model"] == SARVAM_MODEL

    second = turn(client, "haan", first)
    h = action(second, "household_added")["household"]
    assert {key: h[key] for key in fields} == fields
    assert h["summary_text"]


def test_invalid_llm_codes_are_tool_errors(client, monkeypatch):
    requests = mock_provider(monkeypatch, [
        ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "symptoms": ["bogus_code"]}}),
        ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "symptoms": []}}),
        FINAL,
    ])
    result = turn(client, "Lalita ke ghar pregnancy dekhne gayi")
    error = requests[1][1]["contents"][-1]["parts"][0]["functionResponse"]["response"]["error"]
    assert "unknown code" in error and "bogus_code" in error
    assert action(result, "show_draft")["draft"]["fields"]["symptoms"] == []


def test_model_cannot_save_without_confirmation(client, monkeypatch):
    requests = mock_provider(monkeypatch, [
        ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC"}}),
        ("confirm_draft", {"force": True}),
        FINAL,
    ])
    first = turn(client, "Lalita ke ghar visit ki")
    result = turn(client, "Lalita ke yahan BP bhi dekha", first, "draft")
    error = requests[2][1]["contents"][-1]["parts"][0]["functionResponse"]["response"]["error"]
    assert "explicit assent" in error
    assert "confirmed" not in [item["type"] for item in result["actions"]]
    assert client.get("/api/hisaab").json()["earned"] == 1675


def test_provider_rate_limit_goes_directly_to_rules_with_one_provider(client, monkeypatch):
    requests = mock_provider(monkeypatch, [429])
    # Colloquial phrasing ("sir phat raha tha") invokes the provider, then 429 falls straight back to rules.
    result = turn(client, "Lalita, chaar mahine, sir phat raha tha, BP check kiya, iron ki goli di")
    assert result["brain"] == "rules"
    assert len(requests) == 1
    assert set(action(result, "show_draft")["draft"]["fields"]["services_given"]) == {"bp_check", "ifa_tablets"}


def test_keyless_correction_save_and_work_questions(client):
    first = turn(client, "सुनीता सात महीने पैरों में सूजन सिर दर्द")
    assert first["brain"] == "rules"
    draft = action(first, "show_draft")["draft"]
    corrected = turn(client, "नहीं, आठ महीने", first, "draft")
    assert action(corrected, "show_draft")["draft"]["fields"] == {**draft["fields"], "pregnancy_month": 8}
    result = turn(client, "हाँ सही है", corrected, "draft")
    assert action(result, "confirmed")["result"]["alerts"][0]["rule_id"] == "ANC-02"

    month = turn(client, "Sunita ka kaun sa mahina chal raha hai?")
    assert "aath (8)" in month["reply"]["text"]  # the saved visit said eight
    assert action(month, "show_household")
    assert action(turn(client, "mera hisaab"), "show_hisaab")["hisaab"]["earned"] == 1975
    assert action(turn(client, "kal kahan jaana hai"), "show_today")
    assert "teeke" in turn(client, "is hafte kitne teeke baaki hain?")["reply"]["text"]


def test_rules_handle_two_visits_one_at_a_time(client):
    first = turn(client, "Lalita ke ghar BP check kiya phir Rekha Kumari ke bachche ka vajan liya")
    assert action(first, "show_draft")["draft"]["fields"]["beneficiary_name"] == "Lalita Devi"
    saved = turn(client, "haan save karo", first, "draft")
    assert [item["type"] for item in saved["actions"]] == ["confirmed"]
    assert not saved["expect_reply"]  # quiet after save confirmation
    second = turn(client, "agla ghar", saved, "result")
    assert action(second, "show_draft")["draft"]["fields"]["beneficiary_name"] == "Rekha Kumari"


def test_hisaab_reply_does_not_authorize_saving_a_draft(client):
    draft = turn(client, "Lalita, chaar mahine, BP check kiya")
    summary = turn(client, "mera hisaab", draft, "draft")
    assert action(summary, "show_hisaab")
    reread = turn(client, "haan", summary, "hisaab")
    assert reread["reply"] == {"text": "Likh doon?", "speech": "लिख दूँ?"}
    assert not reread["actions"]
    assert client.get("/api/hisaab").json()["earned"] == 1675


def test_keyless_phone_replay_in_one_session(client):
    first = turn(client, "सुनीता देवी सात महीने पैरों में सूजन है और सिर दर्द है")
    before = action(first, "show_draft")["draft"]
    assert before["fields"]["beneficiary_id"] == 1
    assert before["fields"]["pregnancy_month"] == 7

    corrected = turn(client, "नहीं नहीं आठ महीने", first, "draft")
    after = action(corrected, "show_draft")["draft"]
    assert after["draft_id"] == before["draft_id"]
    assert after["fields"] == {**before["fields"], "pregnancy_month": 8}
    # Small single-field correction confirms only the changed month instead of re-reading the whole visit.
    assert "आठ महीने कर दिया" in corrected["reply"]["speech"]
    assert corrected["expect_reply"]

    identity = turn(client, "रमेश जी वाली", corrected, "draft")
    assert identity["reply"] != corrected["reply"]
    assert "सुनीता जी" in identity["reply"]["speech"] and "आठ महीने" in identity["reply"]["speech"]
    assert identity["expect_reply"]
    saved = turn(client, "हाँ सही है", identity, "draft")
    result = action(saved, "confirmed")["result"]
    assert result["visit"]["pregnancy_month"] == 8
    assert [alert["rule_id"] for alert in result["alerts"]] == ["ANC-02"]
    assert result["claim_lines"][0]["code"] == "JSY_ANC"

    due = turn(client, "आज कहाँ जाना है", saved, "result")
    schedule = client.get("/api/today").json()
    assert action(due, "show_today")["today"] == schedule
    items = schedule["items"]
    assert len(items) > 3
    assert due["reply"]["text"] == "Aaj ki visit list. " + " ".join(
        f"{item['name']}. {item['reason_text'].replace(' — ', ', ')}" for item in items[:3]
    ) + " Baaki list screen par hai."  # the screen text carries no em dashes
    assert due["reply"]["speech"] == schedule["speech"] + " बाकी सूची स्क्रीन पर है।"

    added = turn(client, "नया घर जोड़ो कविता मोहन की पत्नी उत्तर टोला तीन महीने गर्भवती", due)
    assert added["expect_reply"]
    assert "नया घर जोड़ दूँ?" in added["reply"]["speech"]
    assert "मोहन की पत्नी, उत्तर टोला, तीन महीने" in added["reply"]["speech"]
    assert added["actions"] == []
    assert not any(h["name"] == "Kavita" for h in client.get("/api/households").json())
    confirmed = turn(client, "हाँ सही है", added)
    household = action(confirmed, "household_added")["household"]
    assert household["name"] == "Kavita"
    assert household["name_hi"] == "कविता"
    assert household["husband_name"] == "Mohan"
    assert household["tola"] == "Uttar tola"
    assert household["category"] == "pregnant"
    assert household["pregnancy_month"] == 3
    assert all(t["session_id"] == first["session_id"] and t["brain"] == "rules"
               for t in (corrected, identity, saved, due, added, confirmed))


@pytest.mark.parametrize(("transcript", "name", "person", "landmark", "age_days"), [
    ("नया घर जोड़ो राधा सोहन की बेटी पूरब टोला मंदिर के पास बीस दिन की बच्ची",
     "Radha", "Sohan", "Mandir ke paas", 20),
    ("naya ghar jodo Ravi Mukesh ka beta Dakshin tola school ke paas do mahine ka bachcha",
     "Ravi", "Mukesh", "School ke paas", None),
])
def test_keyless_register_child_with_father_and_landmark(client, transcript, name, person, landmark, age_days):
    first = turn(client, transcript)
    assert first["expect_reply"]
    assert first["actions"] == []
    saved = turn(client, "haan", first)
    household = action(saved, "household_added")["household"]
    assert household["name"] == name
    assert household["father_name"] == person
    assert household["landmark"] == landmark
    assert household["category"] == "child"
    assert household["pregnancy_month"] is None
    if age_days is not None:
        assert household["child_dob"] == (date.today() - timedelta(days=age_days)).isoformat()
    else:
        birth = date.fromisoformat(household["child_dob"])
        assert (date.today() - birth).days in range(59, 63)


@pytest.mark.parametrize("with_provider", [False, True])
@pytest.mark.parametrize("decision", ["हाँ सही है", "नहीं"])
def test_new_household_preserves_previous_draft_until_decision(client, monkeypatch, with_provider, decision):
    if with_provider:
        requests = mock_provider(monkeypatch, [
            ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5,
                                        "services_given": ["ifa_tablets"]}}),
        ])
    first = turn(client, "ललिता देवी पांच महीने की गर्भवती है और आयरन की गोली दी")
    lalita = action(first, "show_draft")["draft"]
    switch = turn(client, "सुनीता आई थी", first, "home")
    assert switch["actions"] == []
    assert switch["reply"]["text"].startswith("Lalita ki visit abhi save nahi hui.")
    assert switch["reply"]["text"].endswith("Pehle use likh doon?")
    assert "iron ki goli di" in switch["reply"]["text"]
    assert switch["expect_reply"]
    assert client.get("/api/hisaab").json()["earned"] == 1675

    decision_reply = turn(client, decision, switch)
    if decision == "हाँ सही है":
        confirmed = action(decision_reply, "confirmed")["result"]["visit"]
        assert (confirmed["household_id"], confirmed["pregnancy_month"]) == (6, 5)
        assert confirmed["services_given"] == ["ifa_tablets"]
        assert [a["type"] for a in decision_reply["actions"]] == ["confirmed", "disambiguate"]
        assert "Likh liya" in decision_reply["reply"]["text"] and "Kaun si Sunita?" in decision_reply["reply"]["text"]
        assert client.get("/api/hisaab").json()["earned"] == 1975
    else:
        assert [a["type"] for a in decision_reply["actions"]] == ["cancelled", "disambiguate"]
        assert client.get("/api/hisaab").json()["earned"] == 1675
    assert decision_reply["expect_reply"]
    assert len(action(decision_reply, "disambiguate")["candidates"]) == 3
    resolved = turn(client, "रमेश जी वाली", decision_reply, "draft")
    sunita = action(resolved, "show_draft")["draft"]
    assert sunita["draft_id"] != lalita["draft_id"]
    assert sunita["fields"]["beneficiary_id"] == 1
    assert sunita["fields"]["pregnancy_month"] == 7
    assert sunita["fields"]["services_given"] == []
    if with_provider:
        assert len(requests) <= 1


@pytest.mark.parametrize("with_provider", [False, True])
def test_explicit_name_correction_uses_fresh_identity_and_registry_age(client, monkeypatch, with_provider):
    if with_provider:
        mock_provider(monkeypatch, [
            ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5,
                                        "child_age_days": 11, "symptoms": ["swelling", "headache"],
                                        "services_given": ["ifa_tablets", "tt_injection"]}}),
        ])
    first = turn(client, "Lalita Devi paanch mahine, sujan thi aur iron ki goli di")
    original = action(first, "show_draft")["draft"]
    correction = turn(client, "nahi Sunita thi", first, "draft")
    draft = action(correction, "show_draft")["draft"]
    assert draft["draft_id"] == original["draft_id"]
    assert len(action(correction, "disambiguate")["candidates"]) == 3
    assert draft["fields"]["beneficiary_id"] is None
    assert draft["fields"]["pregnancy_month"] is None
    assert draft["fields"]["child_age_days"] is None
    assert draft["fields"]["symptoms"] == ["swelling"]
    assert draft["fields"]["services_given"] == ["ifa_tablets"]
    picked = turn(client, "Ramesh ji wali", correction, "draft")
    fields = action(picked, "show_draft")["draft"]["fields"]
    assert fields["beneficiary_id"] == 1
    assert fields["pregnancy_month"] == 7


def test_unrecognized_identity_change_from_model_cannot_replace_draft(client, monkeypatch):
    mock_provider(monkeypatch, [
        ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5}}),
        ("upsert_draft", {"fields": {"beneficiary_id": 1}}),
    ])
    first = turn(client, "Lalita Devi paanch mahine")
    switched = turn(client, "Us doosre ghar gayi thi", first, "home")
    assert switched["brain"] == "gemini"
    assert switched["actions"] == []
    assert switched["reply"]["text"].startswith("Lalita ki visit abhi save nahi hui.")


def test_provider_fallback_logs_exception_without_key(client, monkeypatch, caplog):
    monkeypatch.setenv("GEMINI_API_KEY", "private-test-key")

    async def failed_provider(*args, **kwargs):
        raise ValueError("No content parts for private-test-key")

    monkeypatch.setattr(agent, "run_model", failed_provider)
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        reply = turn(client, "Lalita Devi paanch mahine")
    assert reply["brain"] == "rules"
    lines = [record.message for record in caplog.records if '"event":"converse"' in record.message]
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["brain"] == "rules" and parsed["rounds"] == 0 and isinstance(parsed["total_ms"], int)
    assert parsed["fallback_reason"] == "gemini_ValueError"
    assert parsed["request_id"]
    assert "private-test-key" not in caplog.text
    assert "Lalita Devi paanch mahine" not in lines[0]


@pytest.mark.parametrize(("raw", "expected"), [
    ("दीदी, किस घर की बात है?", agent.GENERIC),
    ("Didi, kis ghar ki baat hai?", agent.GENERIC),
    ("{incomplete", agent.GENERIC),
    ({"text": "unsupported", "speech": "गलत"}, agent.GENERIC),
    (agent.CLARIFICATIONS[-1], agent.CLARIFICATIONS[-1]),
])
def test_gemini_final_has_safe_clarification_without_fallback(client, monkeypatch, caplog, raw, expected):
    mock_provider(monkeypatch, [raw])
    reply = turn(client, "Aaj mausam accha hai")
    assert reply["brain"] == "gemini"
    assert reply["reply"] == expected
    assert reply["actions"] == []
    assert "JSONDecodeError" not in caplog.text


def test_switch_only_advances_after_old_visit_saves_and_speaks_alert_first(client):
    narration = "Lalita Devi paanch mahine, sujan aur sir dard"
    draft = turn(client, narration)
    switch = turn(client, "सुनीता आई थी", draft, "home")
    another_session = turn(client, narration)
    turn(client, "haan save karo", another_session, "draft")

    duplicate = turn(client, "haan save karo", switch)
    assert [item["type"] for item in duplicate["actions"]] == ["duplicate"]
    assert "pehle se darj hai" in duplicate["reply"]["text"]
    assert duplicate["expect_reply"]

    saved = turn(client, "haan nayi", duplicate)
    assert [a["type"] for a in saved["actions"]] == ["confirmed", "disambiguate"]
    result = action(saved, "confirmed")["result"]
    assert result["alerts"][0]["rule_id"] == "ANC-02"
    assert saved["reply"]["speech"].startswith(result["alerts"][0]["speech"])
    assert saved["reply"]["speech"].endswith(action(saved, "disambiguate")["question"]["speech"])


@pytest.mark.parametrize("first", [429, httpx.ReadTimeout("slow")])
def test_gemini_rate_limit_or_timeout_tries_sarvam_once(client, monkeypatch, first):
    requests = mock_provider(monkeypatch, [
        first, ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5}}),
    ])
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test-key")
    reply = turn(client, "Lalita Devi paanch mahine")
    assert reply["brain"] == "sarvam"
    assert [request.url.host for request, _ in requests] == ["generativelanguage.googleapis.com", "api.sarvam.ai"]
    assert all(request.extensions["timeout"]["read"] <= 4 for request, _ in requests)


@pytest.mark.parametrize("first", [500, 502, 503, 403, 404, httpx.ConnectError("connection reset"), ssl.SSLError(1, "bad record mac")])
def test_provider_fails_over_on_5xx_403_404_and_http_error(client, monkeypatch, first):
    requests = mock_provider(monkeypatch, [
        first, ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5}}),
    ])
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test-key")
    reply = turn(client, "Lalita Devi paanch mahine")
    assert reply["brain"] == "sarvam"
    assert [request.url.host for request, _ in requests] == ["generativelanguage.googleapis.com", "api.sarvam.ai"]


def test_bad_request_400_does_not_try_sarvam(client, monkeypatch):
    requests = mock_provider(monkeypatch, [400])
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test-key")
    reply = turn(client, "Lalita Devi paanch mahine")
    assert reply["brain"] == "rules"
    assert len(requests) == 1


def test_agent_reuses_shared_http_client():
    async def check():
        first = agent._http_client()
        second = agent._http_client()
        assert first is second
        await agent.close_clients()
        assert first.is_closed

    asyncio.run(check())


def test_per_call_wall_clock_cancels_slow_provider(client, monkeypatch):
    monkeypatch.setattr(llm, "CALL_SECONDS", 0.06)
    requests = mock_provider(monkeypatch, [
        (0.5, FINAL),
        ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5}}),
    ])
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test-key")
    reply = turn(client, "Lalita Devi paanch mahine")
    assert reply["brain"] == "sarvam"
    assert requests[0][0].extensions["timeout"]["read"] <= 0.06
    assert len(requests) == 2


def test_whole_turn_budget_cancels_repeated_rounds(client, monkeypatch, caplog):
    monkeypatch.setattr(llm, "MODEL_SECONDS", 0.22)
    monkeypatch.setattr(llm, "CALL_SECONDS", 0.17)
    lookup = ("find_households", {"query": "Lalita Devi"})
    requests = mock_provider(monkeypatch, [(0.12, lookup), (0.12, lookup)])
    started = time.monotonic()
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        reply = turn(client, "Lalita Devi paanch mahine")
    assert reply["brain"] == "rules"
    assert len(requests) == 2
    assert requests[1][0].extensions["timeout"]["read"] < 0.12
    assert time.monotonic() - started < 0.6
    entry = json.loads([r.message for r in caplog.records if '"event":"converse"' in r.message][-1])
    assert entry["rounds"] == 2 and entry["fallback_reason"] == "gemini_timeout"


def test_endpoint_deadline_also_covers_slow_deterministic_work(client, monkeypatch, caplog):
    monkeypatch.setattr(brain_routes, "SERVER_SECONDS", 0.2)

    def slow_rules(*args, **kwargs):
        time.sleep(0.8)

    monkeypatch.setattr(agent, "rules_turn", slow_rules)
    started = time.monotonic()
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = client.post("/api/converse", json={"transcript": "mera hisaab", "screen": "home"})
    assert response.status_code == 503
    assert response.json()["error"] == "conversation deadline exceeded"
    assert time.monotonic() - started < 0.7
    entry = json.loads([r.message for r in caplog.records if '"event":"converse"' in r.message][-1])
    assert entry["rounds"] == 0 and entry["fallback_reason"] == "server_deadline"


@pytest.mark.parametrize("confirmation", ["हाँ मार्क कर दो", "ok mark it as done"])
def test_confirm_vocabulary_fast_path_never_calls_provider(client, monkeypatch, confirmation):
    draft = turn(client, "सुनीता रमेश वाली नौ महीने")
    requests = mock_provider(monkeypatch, [])
    saved = turn(client, confirmation, draft, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["pregnancy_month"] == 9
    assert saved["brain"] == "rules" and requests == []


def test_no_cancel_today_and_hisaab_run_without_provider(client, monkeypatch):
    draft = turn(client, "Lalita Devi paanch mahine")
    requests = mock_provider(monkeypatch, [])
    corrected = turn(client, "rukko", draft, "draft")
    assert corrected["expect_reply"] and "kya badalna" in corrected["reply"]["text"].lower()
    assert action(turn(client, "cancel", corrected, "draft"), "cancelled")
    # In local-only mode, today/hisaab questions stay strictly on deterministic rules (0 LLM calls).
    assert action(turn(client, "aaj kahan jaana hai", engine_mode="local"), "show_today")
    assert action(turn(client, "mera hisaab", engine_mode="local"), "show_hisaab")
    assert requests == []


@pytest.mark.parametrize("question", ["paisa kahan atka hai", "pending kyun hai", "पैसा कहाँ अटका है"])
def test_stuck_money_question_explains_each_pending_amount(client, monkeypatch, question):
    requests = mock_provider(monkeypatch, [])
    reply = turn(client, question, engine_mode="local")
    hisaab = action(reply, "show_hisaab")["hisaab"]
    assert hisaab["earned"] == 1675
    assert hisaab["awaiting_anm"] == 675
    assert hisaab["pending_followup_total"] == 1500
    assert "₹1,675" in reply["reply"]["text"]
    assert "₹1,500" in reply["reply"]["text"]
    assert "₹675" in reply["reply"]["text"]
    assert "Supervisor" in reply["reply"]["text"]
    assert "Pooja Devi" in reply["reply"]["text"] and "₹300" in reply["reply"]["text"]
    assert "सुपरवाइज़र" in reply["reply"]["speech"]
    assert "ए एन एम" not in reply["reply"]["speech"]
    assert not any(char.isdecimal() for char in reply["reply"]["speech"])
    assert requests == []


def test_clear_answer_to_generic_question_does_not_call_provider(client, monkeypatch):
    requests = mock_provider(monkeypatch, [agent.GENERIC])
    first = turn(client, "Aaj mausam accha hai")
    assert first["expect_reply"]
    second = turn(client, "ok", first)
    assert second["brain"] == "rules"
    assert len(requests) == 1


def test_gemini_misrouted_narration_reads_back_stated_month(client, monkeypatch):
    requests = mock_provider(monkeypatch, [("get_household", {"id": 1, "question": "month"})])
    reply = turn(client, "सुनीता रमेश वाली नौ महीने")
    prompt = requests[0][1]["systemInstruction"]["parts"][0]["text"]
    assert "no question marker (kya, kaun, kitna, or ?) is a visit narration." in prompt
    assert "Call upsert_draft for that statement." in prompt
    assert [a["type"] for a in reply["actions"]] == ["show_draft"]
    assert action(reply, "show_draft")["draft"]["fields"]["pregnancy_month"] == 9


def test_keyless_statement_uses_stated_month(client):
    reply = turn(client, "सुनीता रमेश वाली नौ महीने")
    fields = action(reply, "show_draft")["draft"]["fields"]
    assert (fields["beneficiary_id"], fields["pregnancy_month"]) == (1, 9)


def test_model_cannot_omit_anc_type_or_use_register_month_for_explicit_statement(client, monkeypatch):
    mock_provider(monkeypatch, [("upsert_draft", {"fields": {"beneficiary_id": 1, "pregnancy_month": 7}})])
    reply = turn(client, "सुनीता रमेश वाली नौ महीने")
    fields = action(reply, "show_draft")["draft"]["fields"]
    assert (fields["visit_type"], fields["pregnancy_month"]) == ("ANC", 9)
    saved = turn(client, "हाँ मार्क कर दो", reply, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["pregnancy_month"] == 9


@pytest.mark.parametrize("configured", [False, True])
def test_name_only_uses_open_alerts_due_items_and_category(client, monkeypatch, configured):
    requests = mock_provider(monkeypatch, []) if configured else []
    cases = [
        ("Mamta Devi", "ANC", "Kya aaj bhi yahi dikkat hai?"),
        ("Rekha Kumari", "HBNC", "teesra (3) din"),
        ("Anjali", "IMMUNISATION", "Aaj teeka laga"),
        ("Pooja Devi", "FP_REFERRAL", "follow-up baaki"),
    ]
    for name, kind, fragment in cases:
        reply = turn(client, name)
        draft = action(reply, "show_draft")["draft"]
        assert draft["fields"]["visit_type"] == kind
        assert draft["fields"]["symptoms"] == []
        assert draft["fields"]["services_given"] == []
        assert "visit_details" in draft["missing"]
        assert fragment in reply["reply"]["text"]
        assert reply["expect_reply"]
    sunita = turn(client, "Sunita")
    assert len(action(sunita, "disambiguate")["candidates"]) == 3
    resolved = turn(client, "Ramesh ji wali", sunita, "draft")
    assert action(resolved, "show_draft")["draft"]["fields"]["beneficiary_id"] == 1
    assert "visit_details" in action(resolved, "show_draft")["draft"]["missing"]
    assert resolved["expect_reply"]
    assert requests == []


def test_missing_month_question_names_the_household(client):
    with connect(write=True) as db:
        db.execute("UPDATE households SET pregnancy_month = NULL WHERE id = 6")
    reply = turn(client, "Lalita Devi")
    assert reply["reply"]["text"] == "Lalita ka kaunsa mahina chal raha hai?"
    assert reply["expect_reply"]


@pytest.mark.parametrize("configured", [False, True])
def test_clarifications_escalate_and_filler_does_not_count(client, monkeypatch, configured):
    if configured:
        requests = mock_provider(monkeypatch, [agent.GENERIC] * 4)
    first = turn(client, "xyzzy")
    assert first["expect_reply"]
    assert first["reply"]["text"].startswith("Samjhi nahi.") and "kiske ghar" in first["reply"]["text"].lower()
    filler = turn(client, "haan to... matlab", first)
    assert filler.get("silent") is True and filler["reply"] == {"text": "", "speech": ""}
    assert filler["expect_reply"] and not filler["actions"]
    second = turn(client, "xyzzy", filler)
    assert "Jaise" in second["reply"]["text"] and "Rekha Kumari" in second["reply"]["text"]
    assert second["expect_reply"]
    third = turn(client, "xyzzy", second)
    assert third["reply"]["text"] == "Neeche likh bhi sakti hain."
    assert not third["expect_reply"]
    fourth = turn(client, "xyzzy", third)
    assert fourth["reply"] != third["reply"]
    assert fourth["expect_reply"] and fourth["reply"] != first["reply"]
    if configured:
        assert len(requests) == 4


def test_keyless_clear_reply_recovers_after_touch_fallback(client, monkeypatch):
    first = turn(client, "Mamta Devi")
    assert "Kya aaj bhi yahi dikkat hai?" in first["reply"]["text"]
    second = turn(client, "aaj mausam accha hai", first, "draft")
    assert "Jaise" in second["reply"]["text"] and second["expect_reply"]
    third = turn(client, "aaj mausam accha hai", second, "draft")
    assert third["reply"]["text"] == "Neeche likh bhi sakti hain."
    assert not third["expect_reply"]
    fourth = turn(client, "matlab woh", third, "draft")
    assert fourth.get("silent") is True and fourth["reply"] == {"text": "", "speech": ""} and fourth["expect_reply"]
    fifth = turn(client, "aaj koi dikkat nahi, sab theek hai", fourth, "draft")
    draft = action(fifth, "show_draft")["draft"]
    assert draft["draft_id"] == action(first, "show_draft")["draft"]["draft_id"]
    assert draft["fields"]["symptoms"] == [] and draft["missing"] == []
    assert "Koi dikkat nahi." in fifth["reply"]["text"]
    assert any(fifth["reply"]["text"].endswith(q) for q in ("Yahi likh doon?", "Likh doon?", "Sahi hai na?")) and fifth["expect_reply"]
    # Simulate assent spoken after the read-back, outside the rapid one-word guard.
    monkeypatch.setattr(brain_tools, "time", SimpleNamespace(time=lambda: time.time() + 2))
    sixth = turn(client, "haan", fifth, "draft")
    saved = action(sixth, "confirmed")["result"]
    assert saved["visit"]["household_id"] == draft["fields"]["beneficiary_id"]
    assert saved["visit"]["symptoms"] == [] and saved["alerts"] == []
    assert "likh liya" in sixth["reply"]["text"].lower() and not sixth["expect_reply"]
    seventh = turn(client, "nahi bas", sixth, "result")
    assert "yahin tak" in seventh["reply"]["text"]
    assert not seventh["expect_reply"] and seventh["actions"] == []
    assert all(turn["session_id"] == first["session_id"]
               for turn in (second, third, fourth, fifth, sixth, seventh))


def test_household_id_resolves_the_selected_duplicate_name_without_rematching(client, monkeypatch):
    first = turn(client, "Sunita aayi thi, BP check kiya")
    original = action(first, "show_draft")["draft"]
    assert {h["id"] for h in action(first, "disambiguate")["candidates"]} == {1, 2, 17}
    requests = mock_provider(monkeypatch, [])

    def unexpected_rematch(*args, **kwargs):
        pytest.fail("text matching is prohibited for a household_id selection")

    monkeypatch.setattr(agent, "find_matches", unexpected_rematch)
    monkeypatch.setattr("app.brain.rules_brain.find_matches", unexpected_rematch)
    response = client.post("/api/converse", json={
        "session_id": first["session_id"], "household_id": 17, "transcript": "रमेश जी वाली",
    })
    assert response.status_code == 200, response.text
    resolved = response.json()
    draft = action(resolved, "show_draft")["draft"]
    assert resolved["session_id"] == first["session_id"]
    assert draft["draft_id"] == original["draft_id"]
    assert draft["fields"]["beneficiary_id"] == 17
    assert draft["fields"]["services_given"] == ["bp_check"]
    assert resolved["expect_reply"] and requests == []


def test_non_candidate_id_is_rejected_and_leaves_disambiguation_pending(client):
    first = turn(client, "Sunita")
    invalid = client.post("/api/converse", json={"session_id": first["session_id"], "household_id": 6})
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "household_id is not a pending candidate"}
    valid = client.post("/api/converse", json={"session_id": first["session_id"], "household_id": 1})
    assert valid.status_code == 200
    draft = action(valid.json(), "show_draft")["draft"]
    assert draft["fields"]["beneficiary_id"] == 1 and "visit_details" in draft["missing"]


def test_household_id_preserves_the_purpose_of_disambiguated_lookup(client):
    first = turn(client, "Sunita ka follow up hua?")
    assert len(action(first, "disambiguate")["candidates"]) == 3
    response = client.post("/api/converse", json={"session_id": first["session_id"], "household_id": 2})
    assert response.status_code == 200
    assert [a["type"] for a in response.json()["actions"]] == ["show_household"]
    assert action(response.json(), "show_household")["household"]["id"] == 2


def test_household_id_starts_and_resumes_a_visit_with_no_transcript(client):
    response = client.post("/api/converse", json={"household_id": 3, "screen": "household"})
    assert response.status_code == 200
    started = response.json()
    draft = action(started, "show_draft")["draft"]
    assert draft["fields"]["beneficiary_id"] == 3 and draft["fields"]["visit_type"] == "HBNC"
    assert "Doodh pee raha hai?" in started["reply"]["text"] and started["expect_reply"]
    narrated = turn(client, "bachche ko bukhar hai", started, "draft")
    response = client.post("/api/converse", json={
        "session_id": narrated["session_id"], "household_id": 3, "transcript": "", "screen": "household",
    })
    assert response.status_code == 200
    resumed = response.json()
    draft = action(resumed, "show_draft")["draft"]
    assert draft["draft_id"] == action(started, "show_draft")["draft"]["draft_id"]
    assert draft["fields"]["symptoms"] == ["fever"]
    assert resumed["expect_reply"]


@pytest.mark.parametrize("decision", ["haan save karo", "nahi"])
def test_household_id_switch_keeps_other_draft_and_then_uses_exact_id(client, decision):
    first = turn(client, "Lalita Devi paanch mahine, BP check kiya")
    response = client.post("/api/converse", json={"session_id": first["session_id"], "household_id": 17})
    assert response.status_code == 200
    switching = response.json()
    assert switching["actions"] == [] and switching["reply"]["text"].endswith("Pehle use likh doon?")
    assert switching["expect_reply"]
    selected = turn(client, decision, switching)
    draft = action(selected, "show_draft")["draft"]
    assert draft["fields"]["beneficiary_id"] == 17 and draft["fields"]["services_given"] == []
    assert [a["type"] for a in selected["actions"]] == [
        "confirmed" if decision == "haan save karo" else "cancelled", "show_draft",
    ]
    if decision == "haan save karo":
        assert action(selected, "confirmed")["result"]["visit"]["household_id"] == 6


@pytest.mark.parametrize("payload", [{}, {"transcript": " "}, {"household_id": True},
                                      {"household_id": "3"}, {"household_id": 9999}])
def test_converse_invalid_without_valid_household_id_or_text(client, payload):
    assert client.post("/api/converse", json=payload).status_code == 422


def test_qa_danger_pauses_sarvam_confirmation(client):
    draft = turn(client, "हाँ, तो रमेश वाली सुनीता 7 महीने की गर्भवती है। उसके पैरों में सूजन है और सिर में दर्द भी है।")
    reply = turn(client, "हाँ, कद दर्ज?", draft, "draft")
    result = action(reply, "confirmed")["result"]
    assert result["visit"]["household_id"] == 1
    assert result["visit"]["symptoms"] == ["swelling", "headache"]
    assert [a["rule_id"] for a in result["alerts"]] == ["ANC-02"]
    assert result["claim_lines"][0]["amount"] == 300


@pytest.mark.parametrize("text", ["Entry पक्की कर दो।", "pakka kar do", "entry kar do", "likh lo"])
def test_qa_entry_pakki_affirmatives(client, text):
    draft = turn(client, "सीमा देवी के नवजात का वज़न लिया।")
    confirmed = turn(client, text, draft, "draft")
    visit = action(confirmed, "confirmed")["result"]["visit"]
    assert visit["household_id"] == 12 and visit["services_given"] == ["weight_check"]


@pytest.mark.parametrize("text", [
    "नहीं, अभी दर्ज मत करो। ये visit रद्द कर दो।",
    "नहीं, अभी दर्ज मत करो। यह विजिट रद्द कर दो",
    "nahi, draft hata do",
    "nahi, ise hata do",
])
def test_qa_explicit_cancellation_returns_next_house(client, text):
    draft = turn(client, "नीलम देवी 5 महीने की गर्भवती है, iron की गोली दी।")
    cancelled = turn(client, text, draft, "draft")
    assert cancelled["actions"] == [{"type": "cancelled"}]
    assert cancelled["reply"]["text"] == "Theek hai, Neelam ki visit hata di. Agla ghar kaunsa hai?"
    assert cancelled["expect_reply"]
    assert client.get("/api/hisaab").json()["earned"] == 1675


@pytest.mark.parametrize("text", [
    "ना दीदी, अभी मत लिखें।",
    "ना दीदी, अभी मत लिखीं",
    "nahi abhi mat likho",
    "nahi mat likho",
    "mat karo darj",
    "ना दीदी, अब भी मत लिखें",
    "अब भी लिखो मत।",
    "दर्ज अभी नहीं करना।",
    "didi, ab bhi save mat karo?",
    "na didi jod do",
    "अभी जोड़ना नहीं।",
])
def test_qa_temporary_denial_preserves_draft(client, text):
    first = turn(client, "ललिता देवी 4 महीने से गर्भवती है, BP check किया?")
    draft = action(first, "show_draft")["draft"]
    denied = turn(client, text, first, "draft")
    assert denied["actions"] == []
    assert denied["reply"]["text"] == "Theek hai, abhi nahi likha. Kya badalna hai, ya hata doon?"
    assert denied["expect_reply"]
    corrected = turn(client, "पाँच महीने", denied, "draft")
    assert action(corrected, "show_draft")["draft"]["draft_id"] == draft["draft_id"]
    assert client.get("/api/hisaab").json()["earned"] == 1675


def test_negation_in_another_clause_does_not_deny_writing(client):
    draft = turn(client, "ललिता देवी 4 महीने से गर्भवती है, BP check किया?")
    correction = turn(client, "सूजन नहीं। पाँच महीने दर्ज करो।", draft, "draft")
    assert action(correction, "show_draft")["draft"]["fields"]["pregnancy_month"] == 5


@pytest.mark.parametrize(("narration", "denial"), [
    ("मुकेश की पत्नी रेखा देवी 6 महीने की गर्भवती हैं, BP check किया।", "नहीं, अभी नहीं।"),
    ("ललिता देवी 4 महीने से गर्भवती है, BP check किया?", "nahi"),
])
def test_qa_deny_save_switches_to_queued_pooja(client, narration, denial):
    first = turn(client, narration)
    asked = turn(client, "पूजा देवी को copper tea के लिए पर्ची दी।", first, "draft")
    assert "Pehle use likh doon?" in asked["reply"]["text"]
    switched = turn(client, denial, asked, "draft")
    assert [a["type"] for a in switched["actions"]] == ["cancelled", "show_draft"]
    fields = action(switched, "show_draft")["draft"]["fields"]
    assert (fields["beneficiary_id"], fields["visit_type"], fields["services_given"]) == (4, "FP_REFERRAL", ["referral_slip"])
    assert switched["expect_reply"]
    assert client.get("/api/hisaab").json()["earned"] == 1675


def test_qa_work_queries_answer_then_resume_rekhas_open_draft(client):
    previous = turn(client, "मुकेश की पत्नी रेखा देवी छह महीने की गर्भवती हैं, BP check किया।")
    original = action(previous, "show_draft")["draft"]
    for text, kind in [
        ("मेरा हिसाब।", "show_hisaab"),
        ("आज कहाँ जाना है?", "show_today"),
        ("आज कहाँ जाया के बा?", "show_today"),
        ("पूजा का follow-up हुआ?", "show_household"),
    ]:
        previous = turn(client, text, previous, "draft")
        assert [a["type"] for a in previous["actions"]] == [kind, "show_draft"], previous["reply"]["text"]
        assert action(previous, "show_draft")["draft"]["draft_id"] == original["draft_id"]
        assert action(previous, "show_draft")["draft"]["fields"] == original["fields"]
        assert "Ab Rekha Devi ki visit." in previous["reply"]["text"]
        assert previous["reply"]["text"].endswith(original["readback"]["text"]) and previous["expect_reply"]
    assert client.get("/api/hisaab").json()["earned"] == 1675


def test_work_query_returns_to_open_visit_question_without_offering_save(client):
    first = turn(client, "Rekha Kumari")
    original = action(first, "show_draft")["draft"]
    assert "visit_details" in original["missing"]
    looked_up = turn(client, "मेरा हिसाब।", first, "draft")
    assert [a["type"] for a in looked_up["actions"]] == ["show_hisaab", "show_draft"]
    assert action(looked_up, "show_draft")["draft"] == original
    assert looked_up["reply"]["text"].endswith(first["reply"]["text"])
    assert looked_up["expect_reply"]


@pytest.mark.parametrize("text", [
    "हाँ, नहीं दर्ज?", "हाँ, 8 दर्ज?", "हाँ, BP दर्ज?", "हाँ, रेखा दर्ज?",
    "हाँ, कद कह दर्ज?", "हाँ, सूजन दर्ज?", "हाँ, आठ दर्ज?",
])
def test_unclear_readback_assent_never_saves_fields_or_names(client, text):
    draft = turn(client, "ललिता देवी 4 महीने से गर्भवती है, BP check किया?")
    reply = turn(client, text, draft, "draft")
    assert not any(action["type"] == "confirmed" for action in reply["actions"])
    assert client.get("/api/hisaab").json()["earned"] == 1675


@pytest.mark.parametrize("configured", [False, True])
def test_pause_split_narration_is_one_visit(client, monkeypatch, configured):
    if configured:
        requests = mock_provider(monkeypatch, [
            ("upsert_draft", {"fields": {"pregnancy_month": 6, "symptoms": ["high_bp"]}}),
        ])
    beginning = turn(client, "Lalita ke yahan...")
    opened = action(beginning, "show_draft")["draft"]
    assert "visit_details" in opened["missing"]
    pause = turn(client, "woh... matlab...", beginning, "draft")
    assert pause.get("silent") is True and pause["reply"] == {"text": "", "speech": ""} and pause["expect_reply"]
    update = turn(client, "...chhatha mahina BP zyada", pause, "draft")
    draft = action(update, "show_draft")["draft"]
    assert draft["draft_id"] == opened["draft_id"]
    assert draft["fields"]["pregnancy_month"] == 6
    assert draft["fields"]["symptoms"] == ["high_bp"]
    assert update["expect_reply"]
    if configured:
        assert len(requests) <= 1


@pytest.mark.parametrize(("configured", "all_clear"), [(False, "koi dikkat nahi"), (True, "sab theek hai")])
def test_all_clear_reads_back_and_requires_separate_save_then_offers_next_house(client, monkeypatch, configured, all_clear):
    if configured:
        requests = mock_provider(monkeypatch, [
            ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5,
                                        "symptoms": ["headache"], "services_given": ["bp_check"]}}),
        ])
    draft = turn(client, "Lalita Devi paanch mahine, sir dard, BP check kiya")
    assert action(draft, "show_draft")["draft"]["fields"]["symptoms"] == ["headache"]
    clear = turn(client, all_clear, draft, "draft")
    fields = action(clear, "show_draft")["draft"]["fields"]
    assert fields["symptoms"] == [] and fields["services_given"] == ["bp_check"]
    assert clear["expect_reply"] and any(clear["reply"]["text"].endswith(q) for q in ("Yahi likh doon?", "Likh doon?", "Sahi hai na?"))
    assert client.get("/api/hisaab").json()["earned"] == 1675
    pause = turn(client, "haan to...", clear, "draft")
    assert pause["expect_reply"] and pause["actions"] == []
    reread = turn(client, "हाँ सही है", pause, "draft")
    assert reread["actions"] == [] and reread["expect_reply"]
    assert any(reread["reply"]["text"].endswith(q) for q in ("Yahi likh doon?", "Likh doon?", "Sahi hai na?"))
    saved = turn(client, "हाँ सही है", reread, "draft")
    assert "claim" in saved["reply"]["text"].lower() and not saved["expect_reply"]
    assert action(saved, "confirmed")["result"]["visit"]["symptoms"] == []
    stop = turn(client, "bas", saved, "result")
    assert not stop["expect_reply"] and not stop["actions"]
    assert "yahin tak" in stop["reply"]["text"]
    if configured:
        assert len(requests) <= 1


@pytest.mark.parametrize(("ending", "referred", "slip"), [
    ("", False, False),
    ("। रेफर कीजिए", False, False),
    (". refer kiya", True, False),
    ("। पीएचसी भेजा", True, False),
    ("। पर्ची दी", True, True),
])
@pytest.mark.parametrize("configured", [False, True])
def test_referral_requires_spoken_completed_action(client, monkeypatch, configured, ending, referred, slip):
    if configured:
        mock_provider(monkeypatch, [
            ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 6,
                                        "symptoms": ["high_bp", "swelling"], "services_given": ["referral_slip"],
                                        "referral_made": True}}),
        ])
    reply = turn(client, "ललिता के यहाँ गई थी, छठा महीना, बीपी ज़्यादा था और पैर सूजे हैं" + ending)
    fields = action(reply, "show_draft")["draft"]["fields"]
    assert fields["referral_made"] is referred
    assert ("referral_slip" in fields["services_given"]) is slip
    if not referred:
        assert "रेफ़र किया" not in reply["reply"]["speech"]


def test_model_cannot_invent_high_bp_from_a_normal_reading(client, monkeypatch):
    requests = mock_provider(monkeypatch, [
        ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 4,
                                    "readings": {"bp_sys": 130}, "symptoms": ["high_bp"]}}),
        "ठीक है।", "ठीक है।",
    ])
    reply = turn(client, "ललिता जी के यहाँ से आई हूँ, चौथा महीना चल रहा, बीपी एक सौ तीस निकला, सब ठीक लगा")
    assert requests, "the model path must run for this check to mean anything"
    fields = action(reply, "show_draft")["draft"]["fields"]
    assert "high_bp" not in fields["symptoms"]


def test_spoken_bp_in_words_keeps_both_numbers(client):
    reply = turn(client, "ललिता के घर गई, चार महीने, बीपी एक सौ तीस बटा पचासी")
    readings = action(reply, "show_draft")["draft"]["fields"]["readings"]
    assert readings == {"bp_sys": 130, "bp_dia": 85}


def test_preexisting_unconfirmed_draft_cannot_save_an_invented_referral(client):
    first = turn(client, "Lalita Devi paanch mahine, BP check kiya")
    draft = action(first, "show_draft")["draft"]
    stale = {**draft["fields"], "referral_made": True, "services_given": ["bp_check", "referral_slip"]}
    with connect(write=True) as db:
        db.execute("UPDATE drafts SET fields = ? WHERE draft_id = ?", (json.dumps(stale), draft["draft_id"]))
    saved = turn(client, "haan save karo", first, "draft")
    visit = action(saved, "confirmed")["result"]["visit"]
    assert not visit["referral_made"] and visit["services_given"] == ["bp_check"]


def test_all_clear_while_switching_households_still_requires_confirmation(client):
    first = turn(client, "Lalita Devi paanch mahine, sir dard")
    switching = turn(client, "सुनीता आई थी", first)
    clear = turn(client, "sab theek hai", switching)
    assert [item["type"] for item in clear["actions"]] == ["show_draft"]
    assert action(clear, "show_draft")["draft"]["fields"]["symptoms"] == []
    saved = turn(client, "haan save karo", clear)
    assert [item["type"] for item in saved["actions"]] == ["confirmed", "disambiguate"]
    assert action(saved, "confirmed")["result"]["visit"]["symptoms"] == []


def test_fast_bare_yes_asks_short_question_and_next_yes_saves(client, monkeypatch):
    first = turn(client, "Lalita Devi paanch mahine, BP check kiya")
    monkeypatch.setattr(brain_tools, "time", SimpleNamespace(time=lambda: time.time() - 0.9))
    rapid = turn(client, "हाँ", first, "draft")
    assert rapid["actions"] == [] and rapid["expect_reply"]
    assert rapid["reply"] == {"text": "Likh doon?", "speech": "लिख दूँ?"}
    assert client.get("/api/hisaab").json()["earned"] == 1675
    # Even a quick follow-up "haan" right after the short "Likh doon?" prompt saves.
    saved = turn(client, "हाँ", rapid, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["household_id"] == 6


@pytest.mark.parametrize("phrase", [
    "haan haan, darj kar do",
    "haan submit kar do",
    "haan sahi hai, likh lo",
    "हाँ दर्ज करो",
    "हाँ सबमिट कर दो",
    "haan, likh lijiye",
    "haan, darj",
    "haan, submit",
])
def test_explicit_barge_in_confirmation_saves_within_one_second(client, monkeypatch, phrase):
    first = turn(client, "Lalita Devi paanch mahine, BP check kiya")
    monkeypatch.setattr(brain_tools, "time", SimpleNamespace(time=lambda: time.time() - 0.9))
    saved = turn(client, phrase, first, "draft")
    assert action(saved, "confirmed")["result"]["visit"]["household_id"] == 6


def test_respectful_aap_register_and_specific_questions(client):
    first = turn(client, "Lalita Devi paanch mahine, BP check kiya")
    saved = turn(client, "haan submit kar do", first, "draft")
    assert action(saved, "confirmed")
    next_house = turn(client, "haan", saved, "result")
    assert next_house["reply"] == {
        "text": "Kiske ghar ja rahi hain? Naam bataiye.",
        "speech": "किसके घर जा रही हैं? नाम बताइए।",
    }
    # Missing beneficiary uses the specific aap question, not the generic "Samjhi nahi." fallback.
    missing_name = turn(client, "saat mahine pregnant, BP check kiya")
    assert missing_name["reply"] == {
        "text": "Kiske ghar se aa rahi hain?",
        "speech": "किसके घर से आ रही हैं?",
    }
    # Genuine non-understanding uses the honest "Samjhi nahi." fallback.
    unclear = turn(client, "xyzzy")
    assert unclear["reply"]["text"].startswith("Samjhi nahi.")
    assert unclear["reply"]["speech"].startswith("समझी नहीं।")


@pytest.mark.parametrize(("decision", "expected"), [
    ("pehli visit dekhein", "show_household"),
    ("nayi visit darj karein", "confirmed"),
])
def test_duplicate_choice_is_bound_and_bare_yes_never_forces(client, decision, expected):
    narration = "सुनीता रमेश वाली नौ महीने"
    first = turn(client, narration)
    original = action(turn(client, "haan save karo", first, "draft"), "confirmed")["result"]["visit"]
    second = turn(client, narration)
    duplicate = turn(client, "haan save karo", second, "draft")
    item = action(duplicate, "duplicate")
    assert item["existing_visit"] == {key: original[key] for key in ("id", "visit_date", "visit_type")}
    assert item["draft"]["draft_id"] == action(second, "show_draft")["draft"]["draft_id"]
    assert duplicate["reply"]["text"] == (
        "Aaj Sunita Devi ki yeh visit pehle se darj hai. Pehli visit dekhein ya nayi visit darj karein?"
    )
    ambiguous = turn(client, "haan", duplicate, "draft")
    assert ambiguous["expect_reply"] and ambiguous["reply"] != duplicate["reply"]
    assert action(ambiguous, "duplicate")["existing_visit"]["id"] == original["id"]
    assert client.get("/api/hisaab").json()["earned"] == 1975
    selected = turn(client, decision, ambiguous, "draft")
    assert [item["type"] for item in selected["actions"]] == [expected]
    assert client.get("/api/hisaab").json()["earned"] == 1975  # a second ANC visit adds no new JSY line


def test_backup_gemini_key_is_tried_after_the_first(monkeypatch):
    from app.brain import llm
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY_2", "k2")
    monkeypatch.setenv("SARVAM_API_KEY", "s1")
    assert list(llm.providers()) == [("gemini", "k1"), ("gemini", "k2"), ("sarvam", "s1")]


def test_new_entry_asks_once_then_adds_from_the_answer(client):
    ask = turn(client, "nayi entry banani hai")
    assert ask["reply"]["text"].startswith("Naya ghar kiska hai?") and ask["expect_reply"]
    ready = turn(client, "Geeta Devi, Mohan ji ki patni, paanch mahine pregnant", ask)
    assert "Geeta Devi" in ready["reply"]["text"] and ready["expect_reply"]
    vague = turn(client, "nayi entry banani hai")
    again = turn(client, "Geeta", vague)
    assert "Naya ghar kiska hai?" in again["reply"]["text"]
    assert "Naya ghar kiska" not in turn(client, "Geeta", again)["reply"]["text"]


def test_hold_and_help_phrases(client):
    hold = turn(client, "ek minute ruko")
    assert hold.get("silent") is True and hold["reply"] == {"text": "", "speech": ""} and not hold["expect_reply"]
    quiet = turn(client, "chup")
    assert quiet.get("silent") is True and quiet["reply"] == {"text": "", "speech": ""} and not quiet["expect_reply"]
    assert "naya ghar jodo" in turn(client, "mujhe nahi pata kya bolna hai")["reply"]["text"]


def test_new_entry_without_husband_keeps_what_was_said(client):
    ask = turn(client, "ek nayi mahila register karni hai, Geeta Devi, 5 mahine pregnant")
    assert "pati ka naam" in ask["reply"]["text"]
    ready = turn(client, "Mohan ji ki patni", ask)
    assert "Geeta Devi" in ready["reply"]["text"] and "Mohan" in ready["reply"]["text"]
