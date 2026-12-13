import json
import math
import os
from datetime import date, datetime, timedelta
from html import escape
from typing import Annotated, Literal, get_args
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app import age_estimate as ages, bounds, claims, danger, notices, schedule, workspace
from app.age_estimate import age_estimate
from app.db import connect, workspace as current_workspace
from app.nlu.readings import OTHER
from app.nlu.speech import save_confirmation as _save_confirmation
from app.security import require_anm_pin


router = APIRouter(prefix="/api")
VISIT_TYPE_HI = {
    "ANC": "ए एन सी",
    "HBNC": "एच बी एन सी",
    "IMMUNISATION": "टीकाकरण",
    "FP_REFERRAL": "परिवार नियोजन रेफरल",
    "OTHER": "अन्य",
}
HBNC_DAYS = {
    1: ("pehla", "पहला"),
    3: ("teesra", "तीसरा"),
    7: ("saatva", "सातवाँ"),
    14: ("chaudahva", "चौदहवाँ"),
    21: ("ikkeesva", "इक्कीसवाँ"),
    28: ("atthaeesva", "अट्ठाईसवाँ"),
    42: ("bayaleesva", "बयालीसवाँ"),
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
MONTH_NAMES_HI = (
    "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
)
DRAFT_JSON_KEYS = ("fields", "candidates", "missing", "low_confidence")
VisitType = Literal["ANC", "HBNC", "IMMUNISATION", "FP_REFERRAL", "OTHER"]
Symptoms = list[Literal[
    "swelling", "headache", "blurred_vision", "bleeding", "fits", "high_fever",
    "severe_abdominal_pain", "reduced_fetal_movement", "high_bp", "fever", "not_feeding",
    "fast_breathing", "cold_body", "jaundice", "lethargy", "umbilical_infection",
    "excess_pads", "foul_discharge", "maternal_fever", "low_feeding", "low_urine", "very_low_weight", "chest_indrawing",
    "low_bp", "severe_anaemia", "breathlessness", "persistent_vomiting", "water_leaking", "heavy_bleeding",
    "baby_fits", "weak_cry", "baby_bleeding", "cord_bleeding", "many_pustules", "eye_pus",
]]
class Readings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temp_f: float | None = Field(default=None, ge=90, le=110)
    bp_sys: int | None = Field(default=None, ge=60, le=260)
    bp_dia: int | None = Field(default=None, ge=30, le=180)
    weight_kg: float | None = Field(default=None, gt=0, le=200)
    hb: float | None = Field(default=None, ge=2, le=22)
    mother_temp_f: float | None = Field(default=None, ge=90, le=110)
    pads_per_day: int | None = Field(default=None, ge=0, le=30)
    feeds_per_day: int | None = Field(default=None, ge=0, le=30)
    urine_per_day: int | None = Field(default=None, ge=0, le=30)
    rr: int | None = Field(default=None, ge=10, le=150)


Services = list[Literal[
    "ifa_tablets", "tt_injection", "bp_check", "weight_check", "vaccine_given",
    "fp_counselling", "fp_service_done", "referral_slip",
]]


class TranscriptInput(BaseModel):
    transcript: str = Field(max_length=3000)


class CorrectionInput(BaseModel):
    utterance: str = Field(max_length=3000)


class ConfirmInput(BaseModel):
    force: bool = False


class SyncInput(BaseModel):
    client_id: str = Field(min_length=1, max_length=64)
    household_id: int
    visit_type: VisitType
    symptoms: Symptoms
    services_given: Services
    recorded_at: datetime


class QueryInput(BaseModel):
    note: str = Field(min_length=1, max_length=500)


class ReplyInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=500)


class NoticesReadInput(BaseModel):
    ids: list[Annotated[int, Field(ge=1, le=2**62)]] = Field(max_length=500)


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
    readings: Readings = Field(default_factory=Readings)
    other: list[Literal[tuple(OTHER)]] = Field(default_factory=list)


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
        days = max((date.today() - date.fromisoformat(household["child_dob"])).days, 0)
        years, months = divmod(round(days * 12 / 365), 12)  # same rounding as nlu.speech.child_age
        age = (f"{days} din" if days < 60 else f"{months} mahine" if not years
               else f"{years} saal" + (f" {months} mahine" if months else ""))
        parts.append(f"{age} ka bachcha")
    if household["landmark"]:
        parts.append(household["landmark"])
    household["summary_text"] = " · ".join(parts) or household["name"]
    household["age_estimate"] = age_estimate(household)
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


def _resolve_git_sha() -> str:
    for var in ("RENDER_GIT_COMMIT", "GIT_SHA", "GITHUB_SHA"):
        val = os.getenv(var, "").strip()
        if val:
            return val[:12]
    return "dev"


APP_VERSION = os.getenv("APP_VERSION", "0.2.0").strip() or "0.2.0"


@router.get("/health")
def health():
    from app.brain import llm as brain_llm
    from app.voice import gemini, indicf5, sarvam
    from app.voice.routes import provider_order

    sarvam_state = sarvam.sarvam_status()
    sarvam_keys = sarvam.configured_keys()
    gemini_keys = brain_llm.configured_gemini_keys()
    gemini_primary = len(gemini_keys) > 0
    gemini_backup = len(gemini_keys) > 1
    return {
        "ok": True,
        "version": APP_VERSION,
        "git_sha": _resolve_git_sha(),
        "sarvam": sarvam_state,
        "providers": {
            "sarvam": sarvam_state,
            "sarvam_backup": len(sarvam_keys) > 1,
            "gemini": gemini_primary,
            "gemini_backup": gemini_backup,
            "indicf5": indicf5.ready(),  # Local mode uses it whenever it is up
            "rules": True,
        },
        "keys": {
            "sarvam": sarvam_state == "ok",
            "gemini": gemini_primary,
        },
        "key_slots": {
            "sarvam": len(sarvam_keys),
            "gemini": len(gemini_keys),
        },
        "tts_providers": provider_order(),
        "usage": {**sarvam.usage_summary(), "gemini_live": gemini.usage()},
        "anm_pin_enabled": bool(os.getenv("ANM_PIN", "").strip()),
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
    current_date = date.today()
    with connect() as db:
        row = db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "household not found")
        household = household_card(row)
        recent_visits = db.execute(
            "SELECT id FROM visits WHERE household_id = ? AND visit_date <= ? ORDER BY visit_date DESC, id DESC LIMIT 3",
            (household_id, current_date.isoformat()),
        )
        lines = db.execute(
            claims.LINE_SELECT + " WHERE c.household_id = ? AND c.status != 'approved' ORDER BY c.created_at DESC, c.id DESC",
            (household_id,),
        )
        alerts = open_alert_rows(db, current_date, household_id=household_id)
        claimed = claimed_codes(db, household_id)
        visits = [summarize_visit(visit_from(db, visit["id"])) for visit in recent_visits]
        open_claims = [dict(line) for line in lines]
        visit_schedule = schedule.for_household(db, household, current_date, lambda id: summarize_visit(visit_from(db, id)))
        cutoff = alert_cutoff()
        active = [alert for alert in alerts if alert["created_at"] >= cutoff]
        if active:
            next_due = danger_due(active, current_date)
        else:
            last_visits = latest_visit_dates(db, current_date + timedelta(days=1), household_id=household_id)
            pending = pending_fp_transcripts(db, household_id=household_id)
            next_due = due_reason(household, current_date, last_visits, pending, False, include_upcoming=True)
    return {
        "household": household,
        "recent_visits": visits,
        "open_claims": open_claims,
        "open_alerts": [household_alert(alert) for alert in alerts],
        "schedule": visit_schedule,
        "next_due": today_item(household, *next_due[:5], False, claimed, *next_due[5:]) if next_due else None,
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
                                    phone_last4, husband_name, father_name, tola, landmark, age, delivery_type,
                                    pregnancy_noted_on)
            VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                household.name, name_hi, json.dumps(aliases, ensure_ascii=False), household.category,
                household.pregnancy_month, household.child_dob.isoformat() if household.child_dob else None, household.husband_name,
                household.father_name, household.tola, household.landmark, household.age,
                "institutional" if household.category == "newborn" else None,
                date.today().isoformat() if household.pregnancy_month is not None else None,
            ),
        ).lastrowid
        row = db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
        return household_card(row)


@router.post("/households", status_code=201)
def register_household(payload: HouseholdInput):
    return add_household(payload)


@router.get("/rules")
def rules():
    return {"danger_rules": danger.RULES, "rates": claims.RATES, "rate_version": claims.RATE_VERSION,
            "routine_monthly": claims.ROUTINE_MONTHLY, "incentives": claims.TABLE["items"]}


def overdue_reason(kind, due_by, current_date):
    label, label_hi = SCHEDULE_LABELS[kind]
    days = (current_date - due_by).days
    return (
        kind, "overdue", due_by,
        f"{label} {days} din se baaki hai.",
        f"{label_hi} {claims.number_words_hi(days)} दिन से बाकी है।",
    )


def day_labels(day):
    return (
        f"{day.day} {day:%b}",
        f"{claims.number_words_hi(day.day)} {MONTH_NAMES_HI[day.month - 1]}",
    )


def fp_reason(transcript, amount):
    method_text, method_speech = claims.fp_method(transcript)
    return (
        f"{method_text} ka follow-up poora hone par ₹{amount} ka claim.",
        f"{method_speech} का फ़ॉलो-अप पूरा होने पर {claims.number_words_hi(amount)} रुपये का क्लेम।",
    )


def due_reason(household, current_date, last_visits, pending_fp, vaccinated_today, *, include_upcoming=False):
    household_id = household["id"]
    category = household["category"]
    week_end = current_date + timedelta(days=TRIAGE_RULES["this_week"]["window_days"])
    if category == "pregnant":
        last_anc = last_visits.get((household_id, "ANC"))
        if household["pregnancy_month"] == TRIAGE_RULES["today"]["anc_month"] and last_anc != current_date.isoformat():
            return "ANC", "today", current_date, "Nauvan mahina hai, aaj ANC visit kijiye.", "नौवाँ महीना है, आज ए एन सी विज़िट कीजिए।"
        due_by = current_date
        if last_anc:
            due_by = date.fromisoformat(last_anc) + timedelta(days=TRIAGE_RULES["overdue"]["anc_interval_days"])
        if due_by < current_date:
            return overdue_reason("ANC", due_by, current_date)
        if due_by == current_date:
            return "ANC", "this_week", due_by, "Aaj mahine ki ANC visit baaki hai.", "आज इस महीने की ए एन सी विज़िट बाकी है।"
        if due_by <= week_end or include_upcoming:
            due_text, due_speech = day_labels(due_by)
            urgency = "this_week" if due_by <= week_end else "upcoming"
            schedule = ("ANC", urgency, due_by, f"{due_text} ko mahine ki ANC visit.", f"{due_speech} को महीने की ए एन सी विज़िट।")
        else:
            schedule = None
    else:
        schedule = None
    if category == "newborn" and household["child_dob"]:
        dob = date.fromisoformat(household["child_dob"])
        day = (current_date - dob).days + 1
        schedule_days = claims.hbnc_days(household.get("delivery_type"))
        last_hbnc = last_visits.get((household_id, "HBNC"))
        if day in schedule_days and last_hbnc != current_date.isoformat():
            day_text, day_speech = HBNC_DAYS[day]
            return (
                "HBNC", "today", current_date,
                f"Aaj bachche ka {day_text} ({day}) din — HBNC visit.",
                f"आज बच्चे का {day_speech} दिन है। एच बी एन सी विज़िट।",
            )
        previous_day = max((scheduled for scheduled in schedule_days if scheduled < day), default=0)
        if previous_day:
            due_by = dob + timedelta(days=previous_day - 1)
            if not last_hbnc or last_hbnc < due_by.isoformat():
                return overdue_reason("HBNC", due_by, current_date)
        milestone = next((scheduled for scheduled in schedule_days if scheduled > day), None)
        if include_upcoming and milestone is not None:
            due_by = dob + timedelta(days=milestone - 1)
            due_text, due_speech = day_labels(due_by)
            ordinal, ordinal_hi = HBNC_DAYS[milestone]
            schedule = (
                "HBNC", "upcoming", due_by,
                f"{due_text} ko bachche ka {ordinal} ({milestone}) din — HBNC visit.",
                f"{due_speech} को बच्चे का {ordinal_hi} दिन है। एच बी एन सी विज़िट।",
            )
    vaccine_date = household["vaccine_due_date"]
    if household["vaccine_due"] or (vaccine_date and vaccinated_today):
        due_by = date.fromisoformat(vaccine_date) if vaccine_date else current_date
        if due_by < current_date:
            return overdue_reason("IMMUNISATION", due_by, current_date)
        if due_by == current_date and (not include_upcoming or not vaccinated_today):
            return "IMMUNISATION", "today", due_by, "Aaj teeka lagne ki baari hai.", "आज टीका लगने की बारी है।"
        if due_by > current_date and include_upcoming and (not schedule or due_by < schedule[2]):
            due_text, due_speech = day_labels(due_by)
            schedule = "IMMUNISATION", "upcoming", due_by, f"{due_text} ko teeka lagne ki baari hai.", f"{due_speech} को टीका लगने की बारी है।"
    if household_id in pending_fp:
        if not schedule or (include_upcoming and week_end < schedule[2]):
            transcript, code = pending_fp[household_id]
            return "FP_REFERRAL", "this_week", week_end, *fp_reason(transcript, claims.rate(code)), code
    return schedule or hbyc_reason(household, current_date, last_visits, include_upcoming)


def hbyc_reason(household, current_date, last_visits, include_upcoming):
    """HBYC home visits at 3/6/9/12/15 months: due from the month mark until the next one."""
    if household["category"] not in ("newborn", "child") or not household["child_dob"]:
        return None
    due = claims.hbyc_due_dates(date.fromisoformat(household["child_dob"]))
    last = max((last_visits.get((household["id"], kind)) or "" for kind in ("HBNC", "OTHER")), default="")
    for index, (months, due_by) in enumerate(due):
        window_end = due[index + 1][1] if index + 1 < len(due) else due_by + timedelta(days=91)
        if current_date >= window_end or last >= due_by.isoformat():
            continue
        if due_by <= current_date:
            return (
                "HBNC", "this_week", due_by,
                f"{months} mahine wali HBYC visit baaki hai.",
                f"{claims.number_words_hi(months)} महीने वाली घर की विज़िट बाकी है।",
                "HBYC",
            )
        if include_upcoming:
            due_text, due_speech = day_labels(due_by)
            return (
                "HBNC", "upcoming", due_by,
                f"{due_text} ko {months} mahine wali HBYC visit.",
                f"{due_speech} को {claims.number_words_hi(months)} महीने वाली घर की विज़िट।",
                "HBYC",
            )
        return None
    return None


def claimed_codes(db, household_id=None):
    """(household, code) pairs whose one-time incentive is already claimed, so it is no longer at stake."""
    return {
        (row["household_id"], row["code"]) for row in db.execute(
            "SELECT household_id, code FROM claim_lines WHERE status NOT IN ('condition_pending', 'ready') "
            "AND (? IS NULL OR household_id = ?)",
            (household_id, household_id),
        )
    }


def today_item(household, kind, urgency, due_by, text, speech, done_today, claimed=frozenset(), code=None):
    code = code or claims.CODE_BY_TYPE.get(kind)
    if code == "FULL_IMMUNISATION" and household["child_dob"] and (due_by - date.fromisoformat(household["child_dob"])).days > 365:
        code = "COMPLETE_IMMUNISATION"
    once = code in claims.ONCE and (household["id"], code) in claimed
    item = {
        "household_id": household["id"],
        "name": household["name"],
        "name_hi": household["name_hi"],
        "kind": kind,
        "reason_text": text,
        "reason_speech": speech,
        "priority": "red" if urgency == "danger" else "due",
        "why_text": text,
        "why_speech": speech,
        "rupees_at_stake": 0 if once else claims.rate(code),
        "already_claimed": once,
        "due_by": due_by.isoformat(),
        "done_today": done_today,
    }
    if urgency != "upcoming":
        item["urgency"] = urgency
    return item


def alert_cutoff():
    return (datetime.now() - timedelta(hours=TRIAGE_RULES["danger"]["lookback_hours"])).isoformat(timespec="seconds")


def open_alert_rows(db, current_date, *, household_id=None, since=None):
    return db.execute(
        """
        SELECT a.id, a.household_id, a.rule_id, a.text, a.speech, a.created_at,
               v.id AS visit_id, v.visit_type, v.visit_date, v.symptoms, v.referral_made
        FROM alerts a JOIN visits v ON a.visit_id = v.id
        WHERE (? IS NULL OR a.household_id = ?)
          AND (? IS NULL OR a.created_at >= ?)
          AND v.visit_date <= ?
          AND NOT EXISTS (
            SELECT 1 FROM visits later WHERE later.household_id = v.household_id
            AND later.visit_date BETWEEN v.visit_date AND ?
            AND (later.visit_date > v.visit_date OR later.id > v.id)
          )
        ORDER BY a.created_at DESC, v.id DESC, a.id
        """,
        (household_id, household_id, since, since, current_date.isoformat(), current_date.isoformat()),
    ).fetchall()


def household_alert(alert):
    codes = danger.alert_symptoms(alert["rule_id"], json.loads(alert["symptoms"]))
    item = {key: alert[key] for key in ("id", "household_id", "rule_id", "visit_id", "text", "speech", "created_at")}
    item["date"] = alert["visit_date"]
    item["referral_made"] = bool(alert["referral_made"])
    item["symptom_labels"] = [
        {"code": code, "text": danger.OBSERVATIONS[code][0], "speech": danger.OBSERVATIONS[code][1]}
        for code in codes if code in danger.OBSERVATIONS
    ]
    return item


def danger_due(alerts, current_date):
    first = alerts[0]
    observed = date.fromisoformat(first["visit_date"])
    date_text, date_speech = day_labels(observed)
    days = (current_date - observed).days
    if days == 0:
        when, when_hi = "Aaj", "आज"
    elif days == 1:
        when, when_hi = "Kal", "कल"
    else:
        when, when_hi = f"{days} din pehle", f"{claims.number_words_hi(days)} दिन पहले"
    observations = {}
    for alert in alerts:
        if alert["visit_id"] == first["visit_id"]:
            for label in household_alert(alert)["symptom_labels"]:
                observations[label["code"]] = label
    reason = " aur ".join(label["text"] for label in observations.values()) or first["text"]
    reason_hi = " और ".join(label["speech"] for label in observations.values()) or first["speech"]
    return (
        first["visit_type"], "danger", current_date,
        f"{when} ({date_text}) {reason} — aaj dobara dekhein.",
        f"{when_hi}, {date_speech}, {reason_hi}। आज दोबारा देखिए।",
    )


def latest_visit_dates(db, before, *, household_id=None):
    return {
        (row["household_id"], row["visit_type"]): row["last_visit"]
        for row in db.execute(
            """
            SELECT household_id, visit_type, MAX(visit_date) AS last_visit
            FROM visits WHERE visit_date < ? AND (? IS NULL OR household_id = ?)
            GROUP BY household_id, visit_type
            """,
            (before.isoformat(), household_id, household_id),
        )
    }


def pending_fp_transcripts(db, *, household_id=None):
    transcripts = {}
    for row in db.execute(
        """
        SELECT c.household_id, v.transcript, c.code
        FROM claim_lines c JOIN visits v ON v.id = c.visit_id
        WHERE c.status IN ('condition_pending', 'ready') AND c.code IN ('FP_REFERRAL', 'FP_ANTARA', 'FP_NSV')
          AND (? IS NULL OR c.household_id = ?)
        ORDER BY c.created_at, c.id
        """,
        (household_id, household_id),
    ):
        transcripts.setdefault(row["household_id"], (row["transcript"], row["code"]))
    return transcripts


@router.get("/today")
def today():
    current_date = date.today()
    day = current_date.isoformat()
    with connect() as db:
        by_id = {household["id"]: household for household in households_from(db)}
        recent_alerts = open_alert_rows(db, current_date, since=alert_cutoff())
        last_visits = latest_visit_dates(db, current_date)
        confirmed_today = db.execute(
            "SELECT household_id, visit_type, services_given FROM visits WHERE visit_date = ?", (day,),
        ).fetchall()
        done_ids = {row["household_id"] for row in confirmed_today}
        vaccinated_ids = {
            row["household_id"] for row in confirmed_today
            if row["visit_type"] == "IMMUNISATION" and "vaccine_given" in json.loads(row["services_given"])
        }
        pending_fp = pending_fp_transcripts(db)
        claimed = claimed_codes(db)
    red_alerts = {}
    for alert in recent_alerts:
        red_alerts.setdefault(alert["household_id"], []).append(alert)
    latest_by_household = {}
    for (household_id, _), visit_date in last_visits.items():
        latest_by_household[household_id] = max(visit_date, latest_by_household.get(household_id, ""))
    items = []
    for household_id, household in by_id.items():
        if household_id in red_alerts:
            due = danger_due(red_alerts[household_id], current_date)
        else:
            due = due_reason(household, current_date, last_visits, pending_fp, household_id in vaccinated_ids)
        if due:
            done_today = household_id in done_ids
            item = today_item(household, *due[:5], done_today, claimed, *due[5:])
            if household_id in red_alerts:
                item["visit_id"] = red_alerts[household_id][0]["visit_id"]  # opens its report on the supervisor's board
            item["last_visit_date"] = day if done_today else latest_by_household.get(household_id)
            items.append(item)

    items.sort(key=lambda item: (
        TRIAGE_RULES[item["urgency"]]["rank"],
        item["due_by"] if item["urgency"] == "overdue" else "",
        -item["rupees_at_stake"],
        item["household_id"],
    ))

    text = "Aaj koi visit baaki nahi hai."
    speech = "आज कोई विज़िट बाकी नहीं है।"
    if items:
        text = "Aaj ki visit list. " + " ".join(
            f"{item['name']}. {item['reason_text']}" for item in items
        )
        spoken = []
        for position, item in zip(("पहले", "फिर", "उसके बाद"), items[:3]):
            completed = item["done_today"] and item["urgency"] != "danger"
            status = "की आज की विज़िट हो चुकी है।" if completed else "के घर जाइए।"
            spoken.append(f"{position} {item['name_hi']} {status} {item['why_speech']}")
        speech = "आज की विज़िट सूची। " + " ".join(spoken)
    return {
        "date": day, "items": items, "text": text, "speech": speech,
        "progress": {"done": sum(item["done_today"] for item in items), "total": len(items)},
    }


@router.post("/intent")
def intent(payload: TranscriptInput):
    from app.nlu.intent import classify

    return {"intent": classify(payload.transcript)}


def draft_details(draft, households, *, last_opener=None, last_closer=None, last_question=None, negated_symptoms=None,
                  suppress_danger=False):
    from app.nlu.speech import question_for, readback

    fields = draft["fields"]
    household = next((h for h in households if h["id"] == fields["beneficiary_id"]), None)
    q_kwargs = {"last_question": last_question} if last_question is not None else {}
    rb_kwargs = {
        k: v for k, v in (
            ("last_opener", last_opener),
            ("last_closer", last_closer),
            ("negated_symptoms", negated_symptoms),
        ) if v is not None
    }
    if suppress_danger:
        rb_kwargs["suppress_danger"] = True
    heard = readback(fields, household, **rb_kwargs)
    if draft.get("unusual"):
        note = bounds.UNUSUAL_NOTE
        heard = {"text": f"{note['text']} {heard['text']}", "speech": f"{note['speech']} {heard['speech']}"}
    return {
        **draft,
        "question": question_for(draft["missing"], draft["candidates"], **q_kwargs),
        "readback": heard,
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


def _known_codes(fields):
    """Drops codes the models do not know (a model can invent one) instead of failing the whole turn."""
    fields = dict(fields)
    for key in ("symptoms", "services_given", "other"):
        allowed = set(get_args(get_args(DraftFieldsInput.model_fields[key].annotation)[0]))
        if isinstance(fields.get(key), list):
            fields[key] = [code for code in fields[key] if code in allowed]
    if fields.get("visit_type") not in (None, *get_args(VisitType)):
        fields["visit_type"] = None
    return fields


def age_checks(fields, households, prior_fields):
    """A spoken month or age far from what the register projects is asked about once; the same value again is accepted."""
    household = next((h for h in households if h["id"] == fields.get("beneficiary_id")), None)
    prior = prior_fields or {}
    for key, visit_type in (("pregnancy_month", "ANC"), ("child_age_days", "HBNC")):
        value = fields.get(key)
        if household and fields.get("visit_type") == visit_type and value is not None and value != prior.get(key):
            if entry := ages.contradiction(household, key, value):
                return [entry]
    return []


def with_checks(marked, missing, fields, households, prior_fields):
    """A misheard number first, then the age question (if any), then what else is missing."""
    rest = [key for key in missing if not key.startswith((bounds.MISHEARD, ages.CHECK))]
    return marked + age_checks(fields, households, prior_fields) + rest


def prepare_draft(fields, households, *, candidates=None, missing=None, low_confidence=None, source="rules",
                  prior_fields=None):
    fields, misheard, unusual = bounds.screen(_known_codes(fields))
    misheard = [*misheard, *filter(None, [bounds.half_bp_marker(fields["readings"])])]
    try:
        fields = DraftFieldsInput.model_validate(fields).model_dump()
    except ValidationError as exc:
        raise HTTPException(422, "invalid draft fields") from exc
    from app.nlu.readings import reading_symptoms

    if fields["visit_type"] not in (None, "ANC"):
        fields["pregnancy_month"] = None

    fields["readings"] = {key: value for key, value in fields["readings"].items() if value is not None}
    fields["symptoms"] = list(dict.fromkeys(
        [*fields["symptoms"], *reading_symptoms(fields["readings"], fields["visit_type"])]))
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
    # A dropped number blocks the save until she says it again; stale ones from an earlier turn go.
    missing = with_checks([bounds.MISHEARD + key for key in misheard[:1]], missing, fields, households, prior_fields)
    return {
        "fields": fields,
        "candidates": candidates or [],
        "missing": missing,
        "low_confidence": low_confidence or [],
        "source": source,
        **({"unusual": unusual} if unusual else {}),
    }


def screen_result(result, households=(), prior_fields=None):
    """The same range check for a draft result built without prepare_draft (the rules brain's own extractions)."""
    fields, misheard, unusual = bounds.screen(_known_codes(result["fields"]))
    misheard = [*misheard, *filter(None, [bounds.half_bp_marker(fields["readings"])])]
    marked = [key for key in result["missing"] if key.startswith(bounds.MISHEARD)]
    missing = with_checks(marked or [bounds.MISHEARD + key for key in misheard[:1]], result["missing"],
                          fields, households, prior_fields)
    if missing == result["missing"] and not misheard and not unusual:
        return {**result, "fields": fields}
    unusual = list(dict.fromkeys([*result.get("unusual", ()), *unusual]))
    return {**result, "fields": fields, "missing": missing, **({"unusual": unusual} if unusual else {})}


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
        result = prepare_draft(fields, all_households, prior_fields=draft["fields"], **metadata)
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
               services_given, referral_made, readings, other, transcript, visit_date, client_id
        FROM visits WHERE id = ?
        """,
        (visit_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "visit not found")
    visit = dict(row)
    visit["symptoms"] = json.loads(visit["symptoms"])
    visit["services_given"] = json.loads(visit["services_given"])
    visit["referral_made"] = bool(visit["referral_made"])
    visit["readings"] = json.loads(visit["readings"])
    visit["other"] = json.loads(visit["other"])
    return visit


def summarize_visit(visit):
    from app.nlu.readings import other_labels, reading_labels
    from app.nlu.speech import _SERVICE_LABELS, child_age

    visit_type = visit["visit_type"]
    pieces = [(visit_type if visit_type != "OTHER" else "Aam mulaqat", VISIT_TYPE_HI[visit_type])]
    month, age = visit["pregnancy_month"], visit["child_age_days"]
    if visit_type == "ANC" and month is not None:
        pieces.append((f"{month} mahine pregnant", f"{claims.number_words_hi(month)} महीने की गर्भवती"))
    if visit_type in ("HBNC", "IMMUNISATION") and age is not None:
        text, speech = child_age(age)
        pieces.append((f"{text} ka bachcha", f"{speech} का बच्चा"))
    pieces.extend(danger.OBSERVATIONS[code] for code in visit["symptoms"] if code in danger.OBSERVATIONS)
    pieces.extend(reading_labels(visit.get("readings") or {}))
    pieces.extend(other_labels(visit.get("other") or []))
    pieces.extend(_SERVICE_LABELS[code] for code in visit["services_given"] if code in _SERVICE_LABELS)
    if visit["referral_made"] and "referral_slip" not in visit["services_given"]:
        pieces.append(("refer kiya", "रेफ़र किया"))
    return {
        **visit,
        "summary_text": " · ".join(text for text, _ in pieces),
        "summary_speech": "। ".join(speech for _, speech in pieces) + "।",
    }


def alerts_from(db, visit_id):
    return [
        dict(row)
        for row in db.execute(
            "SELECT rule_id, household_id, text, speech, created_at FROM alerts WHERE visit_id = ? ORDER BY id",
            (visit_id,),
        )
    ]


def confirm_visit(db, fields, recorded_at, transcript="", client_id=None, force=False, *, last_save_reply=None):
    household_id = fields.get("beneficiary_id")
    if household_id is None:
        raise HTTPException(409, "beneficiary unresolved")
    household = db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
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
    stated = fields.get("pregnancy_month") if visit_type == "ANC" and household["category"] == "pregnant" else None
    if stated is not None:
        # Confirming the projected month keeps its extra days, so the next projection does not lose them.
        projection = ages.pregnancy_projection(dict(household), visit_date)
        extra = projection[1] if projection and projection[0] == stated else 0
        db.execute("UPDATE households SET pregnancy_month = ?, pregnancy_noted_on = ?, pregnancy_noted_days = ? WHERE id = ?",
                   (stated, day, extra, household_id))
    if fields.get("child_age_days") is not None and visit_type in ("HBNC", "IMMUNISATION"):
        # A first age said at a visit becomes her birth date; from then on the age comes from it.
        if db.execute("UPDATE households SET child_dob = ? WHERE id = ? AND child_dob IS NULL AND category IN ('newborn', 'child')",
                      ((visit_date - timedelta(days=fields["child_age_days"])).isoformat(), household_id)).rowcount:
            household = db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()
    visit_id = db.execute(
        """
        INSERT INTO visits (household_id, visit_type, pregnancy_month, child_age_days, symptoms,
                            services_given, referral_made, readings, other, transcript, visit_date, client_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            household_id, visit_type, fields.get("pregnancy_month") if visit_type == "ANC" else None, age, json.dumps(fields["symptoms"]),
            json.dumps(services), fields.get("referral_made", "referral_slip" in services),
            json.dumps(fields.get("readings") or {}), json.dumps(fields.get("other") or []), transcript, day, client_id,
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
    if "delivered" in visit["other"] and (household["category"] == "pregnant" or not household["child_dob"]):
        household = record_delivery(db, household, visit)
    line_ids = claims.on_visit(db, visit, household, recorded_at.isoformat(timespec="seconds"))
    lines = [claims.get_line(db, line_id) for line_id in line_ids]
    notices.visit_saved(db, visit_id, alerts, lines)
    saved_reply = _save_confirmation(visit_type, lines, last_reply=last_save_reply)
    text, speech = saved_reply["text"], saved_reply["speech"]
    return {
        "visit": visit,
        "alerts": alerts,
        "claim_lines": lines,
        "earned_total": claims.month_summary(db, day[:7], visit_date)["earned"],
        "text": " ".join([*(alert["text"] for alert in alerts), text]),
        "speech": " ".join([*(alert["speech"] for alert in alerts), speech]),
        "confirmation_reply": saved_reply,
    }


def record_delivery(db, household, visit):
    """A visit that reports the birth makes the household a newborn one and starts its HBNC schedule."""
    other = visit["other"]
    delivery_type = "home" if "home_delivery" in other else "csection" if "csection" in other else "institutional"
    dob = date.fromisoformat(visit["visit_date"]) - timedelta(days=visit["child_age_days"] or 0)
    db.execute(
        "UPDATE households SET category = 'newborn', pregnancy_month = NULL, child_dob = ?, delivery_type = ? WHERE id = ?",
        (dob.isoformat(), delivery_type, household["id"]),
    )
    return db.execute("SELECT * FROM households WHERE id = ?", (household["id"],)).fetchone()


def confirm(draft_id: str, force: bool = False):
    with connect(write=True) as db:
        draft = load_draft(db, draft_id)
        return confirm_visit(
            db, draft["fields"], datetime.now(), draft["transcript"], force=force
        )


@router.post("/visits/draft/{draft_id}/confirm")
def confirm_draft(draft_id: str, payload: ConfirmInput | None = None):
    return confirm(draft_id, force=bool(payload and payload.force))


@router.post("/visits/{visit_id}/referral")
def mark_referral(visit_id: int):
    with connect(write=True) as db:
        db.execute("UPDATE visits SET referral_made = 1 WHERE id = ? AND referral_made = 0", (visit_id,))
        visit = visit_from(db, visit_id)
        if line_id := claims.hrp_visit(db, visit, datetime.now().isoformat(timespec="seconds")):
            notices.join_danger(db, visit_id, line_id)
        return visit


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
    with connect(write=True) as db:
        claims.refresh(db, date.today())
        return claims.month_summary(db, month_or_current(month), date.today())


@router.get("/anm/claims", dependencies=[Depends(require_anm_pin)])
def anm_claims(month: str | None = None):
    with connect(write=True) as db:
        claims.refresh(db, date.today())
        lines = claims.month_lines(db, month_or_current(month))
        result = []
        for line in lines:
            visit_id = notices.visit_of(db, line)
            result.append({**line, "visit": visit_from(db, visit_id), "alerts": alerts_from(db, visit_id)})
        return {"lines": result}


@router.get("/anm/sector", dependencies=[Depends(require_anm_pin)])
def anm_sector():
    """Every ASHA under this supervisor, with what needs her in each village; `version` changes when any of them does."""
    home = workspace.sector(current_workspace.get() or "")
    if not home or workspace.single_file():  # tests and scripts: one file, one ASHA
        return {"home": home, "ashas": [], "version": ""}
    ashas, version = [], []
    for ws in workspace.members(home):
        workspace.ensure(ws)
        token = current_workspace.set(ws)
        try:
            with connect() as db:
                asha = asha_from(db)
                face = db.execute("SELECT name FROM faces WHERE role = 'asha' ORDER BY rowid DESC LIMIT 1").fetchone()
                pending = db.execute(
                    "SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS amount FROM claim_lines WHERE status = 'awaiting_anm'",
                ).fetchone()
                danger_homes = {row["household_id"] for row in open_alert_rows(db, date.today(), since=alert_cutoff())}
                ashas.append({
                    "ws": ws, "name": face["name"] if face else asha["name"], "village": asha["village"],
                    "pending": pending["amount"], "pending_count": pending["n"], "danger": len(danger_homes),
                    "unread": notices.unread(db, notices.SUPERVISOR),
                })
                version.append(str(db.execute("SELECT COALESCE(MAX(seq), 0) FROM changes").fetchone()[0]))
        finally:
            current_workspace.reset(token)
    return {"home": home, "ashas": ashas, "version": ".".join(version)}


@router.get("/anm/visits/{visit_id}", dependencies=[Depends(require_anm_pin)])
def anm_visit(visit_id: int):
    """One visit as the supervisor reviews it: its claims of any month, its alerts and the home's earlier visits."""
    with connect() as db:
        visit = visit_from(db, visit_id)
        household_id = visit["household_id"]
        lines = [dict(row) for row in db.execute(claims.LINE_SELECT + " WHERE c.household_id = ? ORDER BY c.id", (household_id,))]
        earlier = db.execute(
            "SELECT id FROM visits WHERE household_id = ? AND (visit_date, id) < (?, ?) ORDER BY visit_date DESC, id DESC LIMIT 5",
            (household_id, visit["visit_date"], visit_id),
        ).fetchall()
        return {
            "visit": visit,
            "household": household_card(db.execute("SELECT * FROM households WHERE id = ?", (household_id,)).fetchone()),
            "alerts": alerts_from(db, visit_id),
            "lines": [line for line in lines if notices.visit_of(db, line) == visit_id],
            "earlier": [visit_from(db, row["id"]) for row in earlier],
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
        if status == "queried":  # a new question drops the answer to the last one
            db.execute("UPDATE claim_lines SET status = ?, note = ?, reply = NULL WHERE id = ?", (status, note, line_id))
            notices.add(db, notices.ASHA, "query", notices.visit_of(db, line), [line_id], note)
        else:
            db.execute("UPDATE claim_lines SET status = ? WHERE id = ?", (status, line_id))
            notices.add(db, notices.ASHA, "approved", notices.visit_of(db, line), [line_id])
        notices.settle(db, notices.SUPERVISOR, line_id, "awaiting_anm")
        return claims.get_line(db, line_id)


@router.post("/anm/claims/{line_id}/approve", dependencies=[Depends(require_anm_pin)])
def approve_line(line_id: int):
    return review_line(line_id, "approved")


@router.post("/anm/claims/{line_id}/query", dependencies=[Depends(require_anm_pin)])
def query_line(line_id: int, payload: QueryInput):
    return review_line(line_id, "queried", payload.note)


@router.post("/claims/{line_id}/reply")
def reply_to_query(line_id: int, payload: ReplyInput):
    with connect(write=True) as db:
        line = claims.get_line(db, line_id)
        if line is None:
            raise HTTPException(404, "claim line not found")
        if line["status"] != "queried":
            raise HTTPException(409, "claim line has no open question")
        db.execute("UPDATE claim_lines SET status = 'awaiting_anm', reply = ? WHERE id = ?", (payload.text, line_id))
        notices.add(db, notices.SUPERVISOR, "answered", notices.visit_of(db, line), [line_id], line["note"], payload.text)
        notices.settle(db, notices.ASHA, line_id, "queried")
        return claims.get_line(db, line_id)


@router.get("/notices")
def asha_notices():
    with connect() as db:
        return notices.feed(db, notices.ASHA)


@router.post("/notices/read")
def read_asha_notices(payload: NoticesReadInput):
    with connect(write=True) as db:
        return notices.mark_read(db, notices.ASHA, payload.ids)


@router.get("/anm/notices", dependencies=[Depends(require_anm_pin)])
def anm_notices():
    with connect() as db:
        return notices.feed(db, notices.SUPERVISOR)


@router.post("/anm/notices/read", dependencies=[Depends(require_anm_pin)])
def read_anm_notices(payload: NoticesReadInput):
    with connect(write=True) as db:
        return notices.mark_read(db, notices.SUPERVISOR, payload.ids)


@router.get("/claim-form", response_class=HTMLResponse)
def claim_form(month: str | None = None):
    month = month_or_current(month)
    with connect() as db:
        asha = asha_from(db)
        summary = claims.month_summary(db, month, date.today())
    rows = []
    for line in summary["lines"]:
        values = (
            line["created_at"][:10], line["name"], line["code"],
            f"₹{line['amount']:,}", line["status"].replace("_", " "), " — ".join(filter(None, (line["note"], line["reply"]))) or line["condition"] or "",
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
<p><strong>{escape(claims.RATE_VERSION)}</strong> · Routine ₹{claims.ROUTINE_MONTHLY:,} alag</p>
<table>
  <thead><tr><th>Date</th><th>Beneficiary</th><th>Claim</th><th>Amount</th><th>Status</th><th>Note</th></tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table>
<p>Earned ₹{summary['earned']:,} · Approved ₹{summary['approved']:,} · Awaiting ANM ₹{summary['awaiting_anm']:,}
· Atka hua ₹{summary['pending_followup_total']:,}</p>
<div class="signature">ANM signature · {escape(asha['anm_name'])}</div>
</html>"""


Descriptor = Annotated[float, Field(ge=-2, le=2, allow_inf_nan=False)]
MAX_FACES = 20
SAME_PERSON = 0.45


class FaceInput(BaseModel):
    """A face descriptor with its owner. extra="forbid" keeps images out."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    role: Literal["asha", "supervisor"]
    descriptor: list[Descriptor] = Field(min_length=128, max_length=128)


@router.post("/faces", status_code=201)
def add_face(face: FaceInput):
    with connect(write=True) as db:
        # One person, one identity: a face this close is the same person (MATCH_THRESHOLD in face-match.ts),
        # so an older entry under another name or role would make the scan pick a role at random.
        for row in db.execute("SELECT name, role, descriptor FROM faces").fetchall():
            if math.dist(json.loads(row["descriptor"]), face.descriptor) < SAME_PERSON:
                db.execute("DELETE FROM faces WHERE name = ? AND role = ?", (row["name"], row["role"]))
        db.execute("INSERT OR REPLACE INTO faces (name, role, descriptor) VALUES (?, ?, ?)",
                   (face.name, face.role, json.dumps(face.descriptor)))
        db.execute("DELETE FROM faces WHERE rowid NOT IN (SELECT rowid FROM faces ORDER BY rowid DESC LIMIT ?)", (MAX_FACES,))
    return {"ok": True}


class FaceRename(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["asha", "supervisor"]
    old: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=60)


@router.post("/faces/rename")
def rename_face(change: FaceRename):
    """The signed-in user fixes a misheard name; the supervisor's board reads it from here."""
    name = change.name.strip()
    if not name:
        raise HTTPException(422, "empty name")
    with connect(write=True) as db:
        # The new name may already exist (renamed back and forth): the renamed face replaces it.
        db.execute("DELETE FROM faces WHERE name = ? AND role = ? AND name != ?", (name, change.role, change.old))
        db.execute("UPDATE faces SET name = ? WHERE name = ? AND role = ?", (name, change.old, change.role))
    return {"ok": True}


@router.get("/faces")
def list_faces():
    with connect() as db:
        return [{**dict(row), "descriptor": json.loads(row["descriptor"])}
                for row in db.execute("SELECT name, role, descriptor FROM faces ORDER BY rowid")]


@router.delete("/faces")
def delete_faces():
    with connect(write=True) as db:
        db.execute("DELETE FROM faces")
    return {"ok": True}


@router.post("/workspace/reset")
def reset_workspace():
    workspace.reset(current_workspace.get())
    return {"ok": True}


@router.delete("/workspace")
def delete_workspace(response: Response):
    """Permanently erase data for the current workspace (DPDP right to erasure)."""
    ws = current_workspace.get()
    if ws and not workspace.single_file():
        workspace.delete(ws)
    else:
        with connect(write=True) as db:
            for table in ("notices", "claim_lines", "alerts", "visits", "drafts", "households", "faces"):
                db.execute(f"DELETE FROM {table}")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone():
                db.execute("DELETE FROM sessions")
    response.delete_cookie(workspace.COOKIE)
    response.headers["Clear-Site-Data"] = '"storage"'
    return {"ok": True, "deleted": True}
