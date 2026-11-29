import json
import os
from datetime import date, datetime, timedelta
from html import escape
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app import claims, danger
from app.db import connect


router = APIRouter(prefix="/api")
VISIT_TYPE_HI = {
    "ANC": "ए एन सी",
    "HBNC": "एच बी एन सी",
    "IMMUNISATION": "टीकाकरण",
    "FP_REFERRAL": "परिवार नियोजन रेफरल",
    "OTHER": "अन्य",
}
HBNC_DAYS = {
    1: ("pehle", "पहले"),
    3: ("teesre", "तीसरे"),
    7: ("saatve", "सातवें"),
    14: ("chaudahve", "चौदहवें"),
    21: ("ikkeesve", "इक्कीसवें"),
    28: ("atthaeesve", "अट्ठाईसवें"),
    42: ("bayaleesve", "बयालीसवें"),
}
DRAFT_JSON_KEYS = ("fields", "candidates", "missing", "low_confidence")


class TranscriptInput(BaseModel):
    transcript: str


class CorrectionInput(BaseModel):
    utterance: str


class ConfirmInput(BaseModel):
    force: bool = False


class SyncInput(BaseModel):
    client_id: str = Field(min_length=1)
    household_id: int
    visit_type: Literal["ANC", "HBNC", "IMMUNISATION", "FP_REFERRAL", "OTHER"]
    symptoms: list[Literal[
        "swelling", "headache", "blurred_vision", "bleeding", "fits", "high_fever",
        "severe_abdominal_pain", "reduced_fetal_movement", "fever", "not_feeding",
        "fast_breathing", "cold_body", "jaundice", "lethargy", "umbilical_infection",
    ]]
    services_given: list[Literal[
        "ifa_tablets", "tt_injection", "bp_check", "weight_check", "vaccine_given",
        "fp_counselling", "fp_service_done", "referral_slip",
    ]]
    recorded_at: datetime


class QueryInput(BaseModel):
    note: str


def households_from(db):
    households = []
    for row in db.execute("SELECT * FROM households ORDER BY id"):
        household = dict(row)
        household["aliases"] = json.loads(household["aliases"])
        household["vaccine_due"] = bool(household["vaccine_due"])
        households.append(household)
    return households


def asha_from(db):
    return dict(db.execute("SELECT id, name, village, block, district, anm_name FROM asha LIMIT 1").fetchone())


def month_or_current(month):
    if month is None:
        return date.today().strftime("%Y-%m")
    try:
        date.fromisoformat(f"{month}-01")
    except ValueError:
        raise HTTPException(422, "month must be YYYY-MM")
    return month


@router.get("/health")
def health():
    return {
        "ok": True,
        "keys": {
            "sarvam": bool(os.getenv("SARVAM_API_KEY", "").strip()),
            "gemini": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        },
        "version": "0.1",
    }


@router.get("/asha")
def asha_profile():
    with connect() as db:
        return asha_from(db)


@router.get("/households")
def households():
    with connect() as db:
        return households_from(db)


@router.get("/rules")
def rules():
    return {"danger_rules": danger.RULES, "rates": claims.RATES, "sample": True}


def due_reason(household, current_date, last_visits, pending_fp):
    household_id = household["id"]
    category = household["category"]
    if category == "pregnant":
        last_anc = last_visits.get((household_id, "ANC"), "")
        if last_anc[:7] != current_date.strftime("%Y-%m"):
            return "ANC", "Is mahine ki ANC visit baaki hai.", "इस महीने की ए एन सी विज़िट बाकी है।"
    if category == "newborn" and household["child_dob"]:
        day = (current_date - date.fromisoformat(household["child_dob"])).days + 1
        if day in HBNC_DAYS and last_visits.get((household_id, "HBNC")) != current_date.isoformat():
            day_text, day_speech = HBNC_DAYS[day]
            return (
                "HBNC",
                f"Aaj {day_text} ({day}) din ki HBNC visit hai.",
                f"आज {day_speech} दिन की एच बी एन सी विज़िट है।",
            )
    if household["vaccine_due"]:
        return "IMMUNISATION", "Aaj teeka lagne ki baari hai.", "आज टीका लगने की बारी है।"
    if household_id in pending_fp:
        return "FP_REFERRAL", "Family planning referral ka follow-up baaki hai.", "परिवार नियोजन रेफरल का फ़ॉलो-अप बाकी है।"
    return None


def today_item(household, kind, text, speech, priority):
    return {
        "household_id": household["id"],
        "name": household["name"],
        "name_hi": household["name_hi"],
        "kind": kind,
        "reason_text": text,
        "reason_speech": speech,
        "priority": priority,
    }


@router.get("/today")
def today():
    current_date = date.today()
    cutoff = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
    with connect() as db:
        by_id = {household["id"]: household for household in households_from(db)}
        recent_alerts = db.execute(
            """
            SELECT a.household_id, a.text, a.speech, v.visit_type
            FROM alerts a JOIN visits v ON a.visit_id = v.id
            WHERE a.created_at >= ?
            ORDER BY a.created_at DESC, v.id DESC, a.id
            """,
            (cutoff,),
        ).fetchall()
        last_visits = {
            (row["household_id"], row["visit_type"]): row["last_visit"]
            for row in db.execute(
                """
                SELECT household_id, visit_type, MAX(visit_date) AS last_visit
                FROM visits WHERE visit_date <= ? GROUP BY household_id, visit_type
                """,
                (current_date.isoformat(),),
            )
        }
        pending_fp = {
            row["household_id"]
            for row in db.execute("SELECT household_id FROM claim_lines WHERE status = 'pending_followup'")
        }
    items = []
    red_ids = set()
    for alert in recent_alerts:
        household_id = alert["household_id"]
        if household_id not in red_ids:
            items.append(today_item(by_id[household_id], alert["visit_type"], alert["text"], alert["speech"], "red"))
            red_ids.add(household_id)
    for household_id, household in by_id.items():
        if household_id not in red_ids:
            due = due_reason(household, current_date, last_visits, pending_fp)
            if due:
                items.append(today_item(household, *due, "due"))

    text = "Didi, aaj koi visit baaki nahi hai."
    speech = "दीदी, आज कोई विज़िट बाकी नहीं है।"
    if items:
        text = "Didi, aaj ki visit list. " + " ".join(
            f"{item['name']}. {item['reason_text']}" for item in items
        )
        speech = "दीदी, आज की विज़िट सूची। " + " ".join(
            f"{item['name_hi']}। {item['reason_speech']}" for item in items
        )
    return {"date": current_date.isoformat(), "items": items, "text": text, "speech": speech}


@router.post("/intent")
def intent(payload: TranscriptInput):
    from app.nlu.intent import classify

    return {"intent": classify(payload.transcript)}


def draft_details(draft, households):
    from app.nlu.speech import question_for, readback

    fields = draft["fields"]
    household = next((h for h in households if h["id"] == fields["beneficiary_id"]), None)
    return {
        **draft,
        "question": question_for(draft["missing"], draft["candidates"]),
        "readback": readback(fields, household),
    }


def load_draft(db, draft_id):
    row = db.execute(
        "SELECT draft_id, transcript, fields, candidates, missing, low_confidence, source FROM drafts WHERE draft_id = ?",
        (draft_id,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "draft not found")
    draft = dict(row)
    for key in DRAFT_JSON_KEYS:
        draft[key] = json.loads(draft[key])
    return draft


def draft_values(result):
    json_fields = tuple(json.dumps(result[key], ensure_ascii=False) for key in DRAFT_JSON_KEYS)
    return (*json_fields, result["source"])


@router.post("/visits/draft")
def draft_visit(payload: TranscriptInput):
    from app.nlu.extract import extract

    with connect() as db:
        all_households = households_from(db)
    result = extract(payload.transcript, all_households)
    draft_id = uuid4().hex
    draft = draft_details(
        {"draft_id": draft_id, "transcript": payload.transcript, **result},
        all_households,
    )
    with connect(write=True) as db:
        db.execute(
            """
            INSERT INTO drafts (draft_id, transcript, fields, candidates, missing, low_confidence, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (draft_id, payload.transcript, *draft_values(result), datetime.now().isoformat(timespec="seconds")),
        )
    return draft


@router.post("/visits/draft/{draft_id}/correct")
def correct_draft(draft_id: str, payload: CorrectionInput):
    from app.nlu.extract import apply_correction

    with connect(write=True) as db:
        draft = load_draft(db, draft_id)
        all_households = households_from(db)
        result = apply_correction(draft["fields"], payload.utterance, all_households)
        draft = draft_details({**draft, **result}, all_households)
        db.execute(
            "UPDATE drafts SET fields = ?, candidates = ?, missing = ?, low_confidence = ?, source = ? WHERE draft_id = ?",
            (*draft_values(result), draft_id),
        )
    return draft


def visit_from(db, visit_id):
    row = db.execute(
        """
        SELECT id, household_id, visit_type, pregnancy_month, child_age_days, symptoms,
               services_given, referral_made, transcript, visit_date, client_id
        FROM visits WHERE id = ?
        """,
        (visit_id,),
    ).fetchone()
    visit = dict(row)
    visit["symptoms"] = json.loads(visit["symptoms"])
    visit["services_given"] = json.loads(visit["services_given"])
    visit["referral_made"] = bool(visit["referral_made"])
    return visit


def alerts_from(db, visit_id):
    return [
        dict(row)
        for row in db.execute(
            "SELECT rule_id, household_id, text, speech, created_at FROM alerts WHERE visit_id = ? ORDER BY id",
            (visit_id,),
        )
    ]


def confirm_visit(db, fields, recorded_at, transcript="", client_id=None, force=False):
    household_id = fields.get("beneficiary_id")
    if household_id is None:
        raise HTTPException(409, "beneficiary unresolved")
    household = db.execute(
        "SELECT id, name, name_hi, child_dob FROM households WHERE id = ?", (household_id,)
    ).fetchone()
    if household is None:
        raise HTTPException(404, "household not found")
    visit_type = fields.get("visit_type")
    if visit_type not in VISIT_TYPE_HI:
        raise HTTPException(409, "visit type unresolved")

    visit_date = recorded_at.date()
    day = visit_date.isoformat()
    duplicate = db.execute(
        "SELECT id FROM visits WHERE household_id = ? AND visit_type = ? AND visit_date = ? ORDER BY id LIMIT 1",
        (household_id, visit_type, day),
    ).fetchone()
    if duplicate and not force:
        raise HTTPException(409, {"error": "duplicate", "existing_visit_id": duplicate["id"]})

    age = fields.get("child_age_days")
    if age is None and visit_type in ("HBNC", "IMMUNISATION") and household["child_dob"]:
        elapsed = (visit_date - date.fromisoformat(household["child_dob"])).days
        age = elapsed if elapsed >= 0 else None
    services = fields["services_given"]
    visit_id = db.execute(
        """
        INSERT INTO visits (household_id, visit_type, pregnancy_month, child_age_days, symptoms,
                            services_given, referral_made, transcript, visit_date, client_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            household_id, visit_type, fields.get("pregnancy_month"), age, json.dumps(fields["symptoms"]),
            json.dumps(services), fields.get("referral_made", "referral_slip" in services),
            transcript, day, client_id,
        ),
    ).lastrowid
    visit = visit_from(db, visit_id)
    alerts = danger.evaluate(visit, household)
    db.executemany(
        """
        INSERT INTO alerts (visit_id, rule_id, household_id, text, speech, created_at)
        VALUES (:visit_id, :rule_id, :household_id, :text, :speech, :created_at)
        """,
        [{"visit_id": visit_id, **alert} for alert in alerts],
    )
    if visit_type == "IMMUNISATION" and "vaccine_given" in services:
        db.execute("UPDATE households SET vaccine_due = 0 WHERE id = ?", (household_id,))
    line_id = claims.create_claim(
        db, visit_id, household_id, visit_type, services, recorded_at.isoformat(timespec="seconds")
    )
    line = claims.get_line(db, line_id) if line_id else None
    text = "Yeh visit save ho gayi."
    speech = "यह विज़िट दर्ज हो गई।"
    if line:
        text = f"Yeh {visit_type} visit aapke claim mein jud gayi."
        speech = f"यह {VISIT_TYPE_HI[visit_type]} विज़िट आपके क्लेम में जुड़ गई।"
    return {
        "visit": visit,
        "alerts": alerts,
        "claim_lines": [line] if line else [],
        "earned_total": claims.month_summary(db, day[:7])["earned"],
        "text": " ".join([*(alert["text"] for alert in alerts), text]),
        "speech": " ".join([*(alert["speech"] for alert in alerts), speech]),
    }


@router.post("/visits/draft/{draft_id}/confirm")
def confirm_draft(draft_id: str, payload: ConfirmInput | None = None):
    with connect(write=True) as db:
        draft = load_draft(db, draft_id)
        return confirm_visit(
            db, draft["fields"], datetime.now(), draft["transcript"], force=bool(payload and payload.force)
        )


@router.post("/visits/sync")
def sync_visit(payload: SyncInput):
    with connect(write=True) as db:
        existing = db.execute(
            "SELECT sync_result FROM visits WHERE client_id = ?", (payload.client_id,)
        ).fetchone()
        if existing:
            return json.loads(existing["sync_result"])
        recorded_at = payload.recorded_at
        local_time = recorded_at.astimezone().replace(tzinfo=None) if recorded_at.tzinfo else recorded_at
        fields = {
            "beneficiary_id": payload.household_id,
            "visit_type": payload.visit_type,
            "symptoms": payload.symptoms,
            "services_given": payload.services_given,
        }
        result = confirm_visit(db, fields, local_time, client_id=payload.client_id)
        db.execute(
            "UPDATE visits SET sync_result = ? WHERE id = ?",
            (json.dumps(result, ensure_ascii=False), result["visit"]["id"]),
        )
        return result


@router.get("/hisaab")
def hisaab(month: str | None = None):
    with connect() as db:
        return claims.month_summary(db, month_or_current(month))


@router.get("/anm/claims")
def anm_claims(month: str | None = None):
    with connect() as db:
        lines = claims.month_lines(db, month_or_current(month))
        return {
            "lines": [
                {**line, "visit": visit_from(db, line["visit_id"]), "alerts": alerts_from(db, line["visit_id"])}
                for line in lines
            ]
        }


def review_line(line_id, status, note=None):
    with connect(write=True) as db:
        line = claims.get_line(db, line_id)
        if line is None:
            raise HTTPException(404, "claim line not found")
        if line["status"] == status:
            return line
        if line["status"] != "awaiting_anm":
            raise HTTPException(409, "claim line is not awaiting ANM review")
        db.execute("UPDATE claim_lines SET status = ?, note = ? WHERE id = ?", (status, note, line_id))
        return claims.get_line(db, line_id)


@router.post("/anm/claims/{line_id}/approve")
def approve_line(line_id: int):
    return review_line(line_id, "approved")


@router.post("/anm/claims/{line_id}/query")
def query_line(line_id: int, payload: QueryInput):
    return review_line(line_id, "queried", payload.note)


@router.get("/claim-form", response_class=HTMLResponse)
def claim_form(month: str | None = None):
    month = month_or_current(month)
    with connect() as db:
        asha = asha_from(db)
        summary = claims.month_summary(db, month)
    rows = []
    for line in summary["lines"]:
        values = (
            line["created_at"][:10], line["name"], line["code"],
            f"₹{line['amount']:,}", line["status"].replace("_", " "), line["note"] or "",
        )
        rows.append("<tr>" + "".join(f"<td>{escape(value)}</td>" for value in values) + "</tr>")
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ASHA Didi monthly claim form — {month}</title>
<style>
  body {{ max-width: 68rem; margin: 2rem auto; padding: 0 1rem; font: 1rem system-ui, sans-serif; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ text-align: left; padding: .45rem; border: 1px solid #999; }}
  .signature {{ border: 1px solid #333; padding: .6rem; margin-top: 1.5rem; min-height: 4rem; max-width: 25rem; }}
  @media print {{ body {{ margin: 0; padding: 0; font-size: 10pt; }} tr, .signature {{ break-inside: avoid; }} }}
</style>
<h1>ASHA monthly claim form</h1>
<p>{escape(asha['name'])} · {escape(asha['village'])} · {month}</p>
<p><strong>SAMPLE rates</strong></p>
<table>
  <thead><tr><th>Date</th><th>Beneficiary</th><th>Claim</th><th>Amount</th><th>Status</th><th>Note</th></tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table>
<p>Earned ₹{summary['earned']:,} · Approved ₹{summary['approved']:,} · Awaiting ANM ₹{summary['awaiting_anm']:,}
· FP follow-up pending ₹{summary['pending_followup_total']:,}</p>
<div class="signature">ANM signature · {escape(asha['anm_name'])}</div>
</html>"""
