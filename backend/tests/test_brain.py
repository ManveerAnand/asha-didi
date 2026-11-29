import json
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.brain import agent
from app.brain.llm import GEMINI_MODEL, SARVAM_MODEL, SARVAM_URL
from app.db import connect
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "asha.db"))
    for key in ("GEMINI_API_KEY", "GEMINI_MODEL", "SARVAM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as api:
        yield api


def turn(client, transcript, previous=None, screen="home"):
    response = client.post("/api/converse", json={
        "session_id": previous["session_id"] if previous else None, "transcript": transcript, "screen": screen,
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert set(data) == {"session_id", "reply", "actions", "expect_reply", "brain"}
    assert set(data["reply"]) == {"text", "speech"}
    return data


def action(response, kind):
    return next(item for item in response["actions"] if item["type"] == kind)


def mock_provider(monkeypatch, responses, provider="gemini"):
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", "test-key")
    sequence = iter(responses)
    requests = []

    def handle(request):
        body = json.loads(request.content)
        requests.append((request, body))
        next_response = next(sequence)
        if isinstance(next_response, int):
            return httpx.Response(next_response)
        if provider == "gemini":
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
        Client=lambda: httpx.Client(transport=transport), HTTPError=httpx.HTTPError,
    ))
    return requests


FINAL = {"text": "Didi, sahi hai?", "speech": "दीदी, सही है?"}


def test_gemini_narration_correction_and_save(client, monkeypatch):
    requests = mock_provider(monkeypatch, [
        ("upsert_draft", {"fields": {"beneficiary_id": 1, "visit_type": "ANC", "pregnancy_month": 7,
                                    "symptoms": ["swelling", "headache"], "services_given": ["ifa_tablets"]}}),
        ("upsert_draft", {"fields": {"pregnancy_month": 8}}),
        ("confirm_draft", {}),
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
    assert third["brain"] == "gemini"
    assert result["visit"]["pregnancy_month"] == 8
    assert [alert["rule_id"] for alert in result["alerts"]] == ["ANC-02"]
    assert third["reply"]["speech"].startswith(result["alerts"][0]["speech"])
    assert result["claim_lines"][0]["amount"] == 100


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
    assert client.get("/api/hisaab").json()["earned"] == 3350


def test_provider_retry_then_rules_fallback(client, monkeypatch):
    requests = mock_provider(monkeypatch, [429, 503])
    result = turn(client, "Lalita, chaar mahine, BP check kiya, iron ki goli di")
    assert result["brain"] == "rules"
    assert len(requests) == 2
    assert set(action(result, "show_draft")["draft"]["fields"]["services_given"]) == {"bp_check", "ifa_tablets"}


def test_keyless_correction_save_and_work_questions(client):
    first = turn(client, "सुनीता सात महीने पैरों में सूजन सिर दर्द")
    assert first["brain"] == "rules"
    draft = action(first, "show_draft")["draft"]
    corrected = turn(client, "नहीं, आठ महीने", first, "draft")
    assert action(corrected, "show_draft")["draft"]["fields"] == {**draft["fields"], "pregnancy_month": 8}
    result = turn(client, "हाँ", corrected, "draft")
    assert action(result, "confirmed")["result"]["alerts"][0]["rule_id"] == "ANC-02"

    month = turn(client, "Sunita ka kaun sa mahina chal raha hai?")
    assert "saat (7)" in month["reply"]["text"]
    assert action(month, "show_household")
    assert action(turn(client, "mera hisaab"), "show_hisaab")["hisaab"]["earned"] == 3450
    assert action(turn(client, "kal kahan jaana hai"), "show_today")
    assert "teeke" in turn(client, "is hafte kitne teeke baaki hain?")["reply"]["text"]


def test_rules_handle_two_visits_one_at_a_time(client):
    first = turn(client, "Lalita ke ghar BP check kiya phir Rekha Kumari ke bachche ka vajan liya")
    assert action(first, "show_draft")["draft"]["fields"]["beneficiary_name"] == "Lalita Devi"
    saved = turn(client, "haan", first, "draft")
    assert [item["type"] for item in saved["actions"]] == ["confirmed"]
    assert saved["expect_reply"]
    second = turn(client, "agla ghar", saved, "result")
    assert action(second, "show_draft")["draft"]["fields"]["beneficiary_name"] == "Rekha Kumari"


def test_hisaab_reply_does_not_authorize_saving_a_draft(client):
    draft = turn(client, "Lalita, chaar mahine, BP check kiya")
    summary = turn(client, "mera hisaab", draft, "draft")
    assert action(summary, "show_hisaab")
    reread = turn(client, "haan", summary, "hisaab")
    assert reread["reply"] == action(draft, "show_draft")["draft"]["readback"]
    assert not reread["actions"]
    assert client.get("/api/hisaab").json()["earned"] == 3350


def test_keyless_phone_replay_in_one_session(client):
    first = turn(client, "सुनीता देवी सात महीने पैरों में सूजन है और सिर दर्द है")
    before = action(first, "show_draft")["draft"]
    assert before["fields"]["beneficiary_id"] == 1
    assert before["fields"]["pregnancy_month"] == 7

    corrected = turn(client, "नहीं नहीं आठ महीने", first, "draft")
    after = action(corrected, "show_draft")["draft"]
    assert after["draft_id"] == before["draft_id"]
    assert after["fields"] == {**before["fields"], "pregnancy_month": 8}
    assert corrected["reply"] == after["readback"]
    assert "आठ महीने" in corrected["reply"]["speech"]
    assert corrected["expect_reply"]

    identity = turn(client, "रमेश जी वाली", corrected, "draft")
    assert identity["reply"] == after["readback"]
    assert identity["expect_reply"]
    saved = turn(client, "हाँ सही है", identity, "draft")
    result = action(saved, "confirmed")["result"]
    assert result["visit"]["pregnancy_month"] == 8
    assert [alert["rule_id"] for alert in result["alerts"]] == ["ANC-02"]
    assert result["claim_lines"][0]["code"] == "ANC_VISIT"

    due = turn(client, "आज कहाँ जाना है", saved, "result")
    schedule = client.get("/api/today").json()
    assert action(due, "show_today")["today"] == schedule
    items = schedule["items"]
    assert len(items) > 3
    assert due["reply"]["text"] == "Didi, aaj ki visit list. " + " ".join(
        f"{item['name']}. {item['reason_text']}" for item in items[:3]
    ) + " Baaki list screen par hai."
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
@pytest.mark.parametrize("decision", ["हाँ", "नहीं"])
def test_new_household_preserves_previous_draft_until_decision(client, monkeypatch, with_provider, decision):
    if with_provider:
        requests = mock_provider(monkeypatch, [
            ("upsert_draft", {"fields": {"beneficiary_id": 6, "visit_type": "ANC", "pregnancy_month": 5,
                                        "services_given": ["ifa_tablets"]}}),
            ("upsert_draft", {"fields": {"beneficiary_id": 1}}),
        ])
    first = turn(client, "ललिता देवी पांच महीने की गर्भवती है और आयरन की गोली दी")
    lalita = action(first, "show_draft")["draft"]
    switch = turn(client, "सुनीता आई थी", first, "home")
    assert switch["actions"] == []
    assert switch["reply"]["text"] == "Lalita ki visit abhi save nahi hui. Pehle use save karoon?"
    assert switch["expect_reply"]
    assert client.get("/api/hisaab").json()["earned"] == 3350

    decision_reply = turn(client, decision, switch)
    if decision == "हाँ":
        confirmed = action(decision_reply, "confirmed")["result"]["visit"]
        assert (confirmed["household_id"], confirmed["pregnancy_month"]) == (6, 5)
        assert confirmed["services_given"] == ["ifa_tablets"]
        assert [a["type"] for a in decision_reply["actions"]] == ["confirmed", "disambiguate"]
        assert decision_reply["reply"]["text"].startswith("Yeh ANC visit aapke claim mein jud gayi. Kaun si Sunita?")
        assert client.get("/api/hisaab").json()["earned"] == 3450
    else:
        assert [a["type"] for a in decision_reply["actions"]] == ["cancelled", "disambiguate"]
        assert client.get("/api/hisaab").json()["earned"] == 3350
    assert decision_reply["expect_reply"]
    assert len(action(decision_reply, "disambiguate")["candidates"]) == 3
    resolved = turn(client, "रमेश जी वाली", decision_reply, "draft")
    sunita = action(resolved, "show_draft")["draft"]
    assert sunita["draft_id"] != lalita["draft_id"]
    assert sunita["fields"]["beneficiary_id"] == 1
    assert sunita["fields"]["pregnancy_month"] == 7
    assert sunita["fields"]["services_given"] == []
    if with_provider:
        context = json.loads(requests[-1][1]["contents"][0]["parts"][0]["text"])
        assert context["draft"] is None and context["recent_turns"] == []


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

    def failed_provider(*args):
        raise ValueError("No content parts for private-test-key")

    monkeypatch.setattr(agent, "run_model", failed_provider)
    reply = turn(client, "Lalita Devi paanch mahine")
    assert reply["brain"] == "rules"
    assert "gemini fallback after ValueError: No content parts for [redacted]" in caplog.text
    assert "private-test-key" not in caplog.text


@pytest.mark.parametrize(("plain", "speech"), [
    ("दीदी, किस घर की बात है?", "दीदी, किस घर की बात है?"),
    ("Didi, kis ghar ki baat hai?", agent.ASK["speech"]),
    ("दीदी, kaun sa ghar?", agent.ASK["speech"]),
])
def test_gemini_plain_text_preserves_text_and_uses_script_safe_speech(client, monkeypatch, caplog, plain, speech):
    mock_provider(monkeypatch, [plain])
    reply = turn(client, "Namaste didi")
    assert reply["brain"] == "gemini"
    assert reply["reply"] == {"text": plain, "speech": speech}
    assert reply["actions"] == []
    assert "JSONDecodeError" not in caplog.text


def test_switch_only_advances_after_old_visit_saves_and_speaks_alert_first(client):
    narration = "Lalita Devi paanch mahine, sujan aur sir dard"
    draft = turn(client, narration)
    switch = turn(client, "सुनीता आई थी", draft, "home")
    another_session = turn(client, narration)
    turn(client, "haan", another_session, "draft")

    duplicate = turn(client, "haan", switch)
    assert duplicate["actions"] == []
    assert "pehle se darj hai" in duplicate["reply"]["text"]
    assert duplicate["expect_reply"]

    saved = turn(client, "haan", duplicate)
    assert [a["type"] for a in saved["actions"]] == ["confirmed", "disambiguate"]
    result = action(saved, "confirmed")["result"]
    assert result["alerts"][0]["rule_id"] == "ANC-02"
    assert saved["reply"]["speech"].startswith(result["alerts"][0]["speech"])
    assert saved["reply"]["speech"].endswith(action(saved, "disambiguate")["question"]["speech"])
