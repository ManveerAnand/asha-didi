import json
import os
from datetime import date, datetime, timedelta
from html import escape
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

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
# Daily triage, highest priority first:
# danger    | alert in the past 48 hours with no later confirmed visit
# today     | scheduled HBNC day, vaccine due today, or ninth-month ANC
# overdue   | latest unsatisfied HBNC day, past vaccine date, or ANC after day 30
# this_week | pending FP follow-up or routine ANC due in the next seven days
TRIAGE_RULES = {
    "danger": {"rank": 0, "lookback_hours": 48},
    "today": {"rank": 1, "anc_month": 9},
    "overdue": {"rank": 2, "anc_interval_days": 30},
    "this_week": {"rank": 3, "window_days": 7},
}
SCHEDULE_LABELS = {
    "ANC": ("ANC visit", "ए एन सी विज़िट"),
    "HBNC": ("HBNC visit", "एच बी एन सी विज़िट"),
    "IMMUNISATION": ("Teeka", "टीका"),
}
DRAFT_JSON_KEYS = ("fields", "candidates", "missing", "low_confidence")
VisitType = Literal["ANC", "HBNC", "IMMUNISATION", "FP_REFERRAL", "OTHER"]
Symptoms = list[Literal[
    "swelling", "headache", "blurred_vision", "bleeding", "fits", "high_fever",
    "severe_abdominal_pain", "reduced_fetal_movement", "high_bp", "fever", "not_feeding",
    "fast_breathing", "cold_body", "jaundice", "lethargy", "umbilical_infection",
]]
Services = list[Literal[
    "ifa_tablets", "tt_injection", "bp_check", "weight_check", "vaccine_given",
    "fp_counselling", "fp_service_done", "referral_slip",
]]


class TranscriptInput(BaseModel):
    transcript: str


class CorrectionInput(BaseModel):
    utterance: str


class ConfirmInput(BaseModel):
    force: bool = False


class SyncInput(BaseModel):
    client_id: str = Field(min_length=1)
    household_id: int
    visit_type: VisitType
    symptoms: Symptoms
    services_given: Services
    recorded_at: datetime


class QueryInput(BaseModel):
    note: str


class HouseholdInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    name_hi: str | None = Field(default=None, min_length=1, max_length=120)
    husband_name: str | None = Field(default=None, min_length=1, max_length=120)
    father_name: str | None = Field(default=None, min_length=1, max_length=120)
    tola: str | None = Field(default=None, min_length=1, max_length=120)
    landmark: str | None = Field(default=None, min_length=1, max_length=160)
    age: int | None = Field(default=None, ge=0, le=120)
    category: Literal["pregnant", "newborn", "child", "eligible_couple"]
    pregnancy_month: int | None = Field(default=None, ge=1, le=9)
    child_dob: date | None = None


class DraftFieldsInput(BaseModel):
    beneficiary_id: int | None = Field(default=None, gt=0)
    beneficiary_name: str | None = None
    visit_type: VisitType | None = None
    pregnancy_month: int | None = Field(default=None, ge=1, le=9)
    child_age_days: int | None = Field(default=None, ge=0)
    symptoms: Symptoms = Field(default_factory=list)
    services_given: Services = Field(default_factory=list)
    referral_made: bool = False


def household_card(row):
    household = dict(row)
    household["aliases"] = json.loads(household["aliases"])
    household["vaccine_due"] = bool(household["vaccine_due"])
    parts = []
    if household["husband_name"]:
        parts.append(f"{household['husband_name']} ji ki patni")
    if household["father_name"]:
        parts.append(f"Pita {household['father_name']} ji")
    if household["tola"]:
        parts.append(household["tola"])
    if household["pregnancy_month"] is not None:
        parts.append(f"{household['pregnancy_month']} mahine pregnant")
    elif household["child_dob"]:
        dob = date.fromisoformat(household["child_dob"])
        today = date.today()
        months = (today.year - dob.year) * 12 + today.month - dob.month - (today.day < dob.day)
        age = f"{months} mahine" if months > 0 else f"{max((today - dob).days, 0)} din"
        parts.append(f"{age} ka bachcha")
    if household["landmark"]:
        parts.append(household["landmark"])
    household["summary_text"] = " · ".join(parts) or household["name"]
    return household


def households_from(db):
    return [household_card(row) for row in db.execute("SELECT * FROM households ORDER BY id")]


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


def household_detail(household_id: int):
    with connect() as db:
        row = db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "household not found")
        recent_visits = db.execute(
            "SELECT id FROM visits WHERE household_id = ? ORDER BY visit_date DESC, id DESC LIMIT 5",
            (household_id,),
        )
        lines = db.execute(
            claims.LINE_SELECT + " WHERE c.household_id = ? AND c.status != 'approved' ORDER BY c.created_at DESC, c.id DESC",
            (household_id,),
        )
        return {
            "household": household_card(row),
            "recent_visits": [visit_from(db, visit["id"]) for visit in recent_visits],
            "open_claims": [dict(line) for line in lines],
        }


@router.get("/households/{household_id}")
def get_household(household_id: int):
    return household_detail(household_id)


def add_household(data: HouseholdInput | dict):
    try:
        household = HouseholdInput.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "invalid household fields") from exc
    if not (household.husband_name or household.father_name):
        raise HTTPException(422, "husband_name or father_name is required")
    if (household.category == "pregnant") != (household.pregnancy_month is not None):
        raise HTTPException(422, "pregnancy_month is required for pregnant households only")
    if (household.category in ("newborn", "child")) != (household.child_dob is not None):
        raise HTTPException(422, "child_dob is required for child and newborn households only")
    if household.child_dob and household.child_dob > date.today():
        raise HTTPException(422, "child_dob cannot be in the future")

    name_hi = household.name_hi or household.name
    aliases = list(dict.fromkeys((household.name.split()[0], name_hi.split()[0])))
    if household.husband_name:
        aliases.append(f"{household.husband_name} ki patni")
    with connect(write=True) as db:
        household_id = db.execute(
            """
            INSERT INTO households (name, name_hi, aliases, category, pregnancy_month, child_dob,
                                    phone_last4, husband_name, father_name, tola, landmark, age)
            VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?)
            """,
            (
                household.name, name_hi, json.dumps(aliases, ensure_ascii=False), household.category,
                household.pregnancy_month, household.child_dob.isoformat() if household.child_dob else None, household.husband_name,
                household.father_name, household.tola, household.landmark, household.age,
            ),
        ).lastrowid
        row = db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
        return household_card(row)


@router.post("/households", status_code=201)
def register_household(payload: HouseholdInput):
    return add_household(payload)


@router.get("/rules")
def rules():
    return {"danger_rules": danger.RULES, "rates": claims.RATES, "sample": True}


def overdue_reason(kind, due_by, current_date):
    label, label_hi = SCHEDULE_LABELS[kind]
    days = (current_date - due_by).days
    return (
        kind, "overdue", due_by,
        f"{label} {days} din se baaki hai.",
        f"{label_hi} {claims.number_words_hi(days)} दिन से बाकी है।",
    )


def due_reason(household, current_date, last_visits, pending_fp, vaccinated_today):
    household_id = household["id"]
    category = household["category"]
    week_end = current_date + timedelta(days=TRIAGE_RULES["this_week"]["window_days"])
    if category == "pregnant":
        if household["pregnancy_month"] == TRIAGE_RULES["today"]["anc_month"]:
            return "ANC", "today", current_date, "Nauvan mahina hai, aaj ANC visit kijiye.", "नौवाँ महीना है, आज ए एन सी विज़िट कीजिए।"
        last_anc = last_visits.get((household_id, "ANC"))
        due_by = current_date
        if last_anc:
            due_by = date.fromisoformat(last_anc) + timedelta(days=TRIAGE_RULES["overdue"]["anc_interval_days"])
        if due_by < current_date:
            return overdue_reason("ANC", due_by, current_date)
        if due_by <= week_end:
            return "ANC", "this_week", due_by, "Is hafte ANC visit karni hai.", "इस हफ़्ते ए एन सी विज़िट करनी है।"
    if category == "newborn" and household["child_dob"]:
        dob = date.fromisoformat(household["child_dob"])
        day = (current_date - dob).days + 1
        if day in HBNC_DAYS:
            day_text, day_speech = HBNC_DAYS[day]
            return (
                "HBNC", "today", current_date,
                f"Aaj {day_text} ({day}) din ki HBNC visit hai.",
                f"आज {day_speech} दिन की एच बी एन सी विज़िट है।",
            )
        previous_day = max((scheduled for scheduled in HBNC_DAYS if scheduled < day), default=0)
        if previous_day:
            due_by = dob + timedelta(days=previous_day - 1)
            last_hbnc = last_visits.get((household_id, "HBNC"))
            if not last_hbnc or last_hbnc < due_by.isoformat():
                return overdue_reason("HBNC", due_by, current_date)
    vaccine_date = household["vaccine_due_date"]
    if household["vaccine_due"] or (vaccine_date and vaccinated_today):
        due_by = date.fromisoformat(vaccine_date) if vaccine_date else current_date
        if due_by < current_date:
            return overdue_reason("IMMUNISATION", due_by, current_date)
        if due_by == current_date:
            return "IMMUNISATION", "today", due_by, "Aaj teeka lagne ki baari hai.", "आज टीका लगने की बारी है।"
    if household_id in pending_fp:
        return (
            "FP_REFERRAL", "this_week", week_end,
            "Family planning referral ka follow-up baaki hai.",
            "परिवार नियोजन रेफरल का फ़ॉलो-अप बाकी है।",
        )
    return None


def today_item(household, kind, urgency, due_by, text, speech, done_today):
    return {
        "household_id": household["id"],
        "name": household["name"],
        "name_hi": household["name_hi"],
        "kind": kind,
        "reason_text": text,
        "reason_speech": speech,
        "priority": "red" if urgency == "danger" else "due",
        "urgency": urgency,
        "why_text": text,
        "why_speech": speech,
        "rupees_at_stake": claims.RATES.get(claims.CODE_BY_TYPE.get(kind), 0),
        "due_by": due_by.isoformat(),
        "done_today": done_today,
    }


@router.get("/today")
def today():
    current_date = date.today()
    day = current_date.isoformat()
    cutoff = (datetime.now() - timedelta(hours=TRIAGE_RULES["danger"]["lookback_hours"])).isoformat(timespec="seconds")
    with connect() as db:
        by_id = {household["id"]: household for household in households_from(db)}
        recent_alerts = db.execute(
            """
            SELECT a.household_id, a.created_at, v.visit_type
            FROM alerts a JOIN visits v ON a.visit_id = v.id
            WHERE a.created_at >= ?
              AND NOT EXISTS (
                SELECT 1 FROM visits later WHERE later.household_id = v.household_id
                AND later.id > v.id AND later.visit_date BETWEEN v.visit_date AND ?
              )
            ORDER BY a.created_at DESC, v.id DESC, a.id
            """,
            (cutoff, day),
        ).fetchall()
        last_visits = {
            (row["household_id"], row["visit_type"]): row["last_visit"]
            for row in db.execute(
                """
                SELECT household_id, visit_type, MAX(visit_date) AS last_visit
                FROM visits WHERE visit_date < ? GROUP BY household_id, visit_type
                """,
                (day,),
            )
        }
        confirmed_today = db.execute(
            "SELECT household_id, visit_type, services_given FROM visits WHERE visit_date = ?", (day,),
        ).fetchall()
        done_ids = {row["household_id"] for row in confirmed_today}
        vaccinated_ids = {
            row["household_id"] for row in confirmed_today
            if row["visit_type"] == "IMMUNISATION" and "vaccine_given" in json.loads(row["services_given"])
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
            alert_day = date.fromisoformat(alert["created_at"][:10])
            when, when_hi = {
                0: ("Aaj", "आज"),
                1: ("Kal", "कल"),
            }.get((current_date - alert_day).days, ("Pichhle do din mein", "पिछले दो दिन में"))
            items.append(today_item(
                by_id[household_id], alert["visit_type"], "danger", current_date,
                f"{when} danger sign tha, aaj dobara dekhna zaroori hai.",
                f"{when_hi} ख़तरे का संकेत था, आज दोबारा देखना ज़रूरी है।",
                household_id in done_ids,
            ))
            red_ids.add(household_id)
    for household_id, household in by_id.items():
        if household_id not in red_ids:
            done_today = household_id in done_ids
            due = due_reason(household, current_date, last_visits, pending_fp, household_id in vaccinated_ids)
            if due:
                items.append(today_item(household, *due, done_today))

    items.sort(key=lambda item: (
        TRIAGE_RULES[item["urgency"]]["rank"],
        item["due_by"] if item["urgency"] == "overdue" else "",
        -item["rupees_at_stake"],
        item["household_id"],
    ))

    text = "Didi, aaj koi visit baaki nahi hai."
    speech = "दीदी, आज कोई विज़िट बाकी नहीं है।"
    if items:
        text = "Didi, aaj ki visit list. " + " ".join(
            f"{item['name']}. {item['reason_text']}" for item in items
        )
        spoken = []
        for position, item in zip(("पहले", "फिर", "उसके बाद"), items[:3]):
            completed = item["done_today"] and item["urgency"] != "danger"
            status = "की आज की विज़िट हो चुकी है।" if completed else "के घर जाइए।"
            spoken.append(f"{position} {item['name_hi']} {status} {item['why_speech']}")
        speech = "दीदी, आज की विज़िट सूची। " + " ".join(spoken)
    return {
        "date": day, "items": items, "text": text, "speech": speech,
        "progress": {"done": sum(item["done_today"] for item in items), "total": len(items)},
    }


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


def prepare_draft(fields, households, *, candidates=None, missing=None, low_confidence=None, source="rules"):
    try:
        fields = DraftFieldsInput.model_validate(fields).model_dump()
    except ValidationError as exc:
        raise HTTPException(422, "invalid draft fields") from exc
    if source not in ("rules", "llm"):
        raise HTTPException(422, "invalid draft source")
    if fields["beneficiary_id"] is not None:
        household = next((h for h in households if h["id"] == fields["beneficiary_id"]), None)
        if household is None:
            raise HTTPException(404, "household not found")
        fields["beneficiary_name"] = household["name"]
        candidates = []
    if missing is None:
        missing = []
        if fields["beneficiary_id"] is None:
            missing.append("beneficiary")
        if fields["visit_type"] is None:
            missing.append("visit_type")
        elif fields["visit_type"] == "ANC" and fields["pregnancy_month"] is None:
            missing.append("pregnancy_month")
        elif fields["visit_type"] == "HBNC" and fields["child_age_days"] is None:
            missing.append("child_age_days")
    return {
        "fields": fields,
        "candidates": candidates or [],
        "missing": missing,
        "low_confidence": low_confidence or [],
        "source": source,
    }


def create_draft(fields, transcript, **metadata):
    draft_id = uuid4().hex
    with connect(write=True) as db:
        all_households = households_from(db)
        result = prepare_draft(fields, all_households, **metadata)
        draft = draft_details({"draft_id": draft_id, "transcript": transcript, **result}, all_households)
        db.execute(
            """
            INSERT INTO drafts (draft_id, transcript, fields, candidates, missing, low_confidence, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (draft_id, transcript, *draft_values(result), datetime.now().isoformat(timespec="seconds")),
        )
    return draft


@router.post("/visits/draft")
def draft_visit(payload: TranscriptInput):
    from app.nlu.extract import extract

    result = extract(payload.transcript, households())
    return create_draft(transcript=payload.transcript, **result)


def get_draft(draft_id):
    with connect() as db:
        return draft_details(load_draft(db, draft_id), households_from(db))


def update_draft(draft_id, fields=None, *, utterance=None, **metadata):
    with connect(write=True) as db:
        draft = load_draft(db, draft_id)
        all_households = households_from(db)
        if utterance is not None:
            from app.nlu.extract import apply_correction

            result = apply_correction(draft["fields"], utterance, all_households)
            fields = result.pop("fields")
            metadata = result
        else:
            fields = {**draft["fields"], **(fields or {})}
            metadata = {
                "candidates": draft["candidates"],
                "source": draft["source"],
                **metadata,
            }
        result = prepare_draft(fields, all_households, **metadata)
        draft = draft_details({**draft, **result}, all_households)
        db.execute(
            "UPDATE drafts SET fields = ?, candidates = ?, missing = ?, low_confidence = ?, source = ? WHERE draft_id = ?",
            (*draft_values(result), draft_id),
        )
    return draft


@router.post("/visits/draft/{draft_id}/correct")
def correct_draft(draft_id: str, payload: CorrectionInput):
    return update_draft(draft_id, utterance=payload.utterance)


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
        db.execute(
            """
            UPDATE households SET vaccine_due = 0, vaccine_due_date = COALESCE(vaccine_due_date, ?)
            WHERE id = ? AND vaccine_due = 1 AND (vaccine_due_date IS NULL OR vaccine_due_date <= ?)
            """,
            (day, household_id, day),
        )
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


def confirm(draft_id: str, force: bool = False):
    with connect(write=True) as db:
        draft = load_draft(db, draft_id)
        return confirm_visit(
            db, draft["fields"], datetime.now(), draft["transcript"], force=force
        )


@router.post("/visits/draft/{draft_id}/confirm")
def confirm_draft(draft_id: str, payload: ConfirmInput | None = None):
    return confirm(draft_id, force=bool(payload and payload.force))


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
