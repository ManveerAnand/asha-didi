import asyncio
import json
import re
import logging
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import routes as visits, security
from app.db import connect

from .agent import converse_turn
from .llm import TurnBudget
from .tools import DRAFT_STATE_KEYS, draft_digest, grounded_referral, no_dashes, pair, persist_draft, recap_line, specific_question


router = APIRouter(prefix="/api")
logger = logging.getLogger("uvicorn.error")
TTL_SECONDS = 2 * 60 * 60
SERVER_SECONDS = 8.0
SESSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    revision INTEGER NOT NULL,
    expires_at REAL NOT NULL
)
"""


class ConverseInput(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    transcript: str = Field(default="", max_length=3000)
    household_id: int | None = Field(default=None, strict=True, gt=0)
    guided: bool = False
    screen: Literal["home", "draft", "result", "hisaab", "household"] = "home"
    engine_mode: Literal["auto", "online", "local", "gemini"] = "auto"
    turn_id: str | None = Field(default=None, max_length=64)  # a retried turn returns its first result, never runs twice


@contextmanager
def session_db(budget):
    deadline = budget.started + SERVER_SECONDS
    remaining_ms = int((deadline - time.monotonic()) * 1000)
    if remaining_ms <= 0:
        raise TimeoutError
    with connect() as db:
        db.execute(f"PRAGMA busy_timeout = {min(2000, remaining_ms)}")
        db.execute("ROLLBACK")
        db.execute("BEGIN IMMEDIATE")
        db.set_progress_handler(lambda: time.monotonic() >= deadline, 100)
        yield db
        if time.monotonic() >= deadline:
            raise TimeoutError


def load_session(session_id, budget):
    with session_db(budget) as db:
        db.execute(SESSION_SCHEMA)
        session = db.execute(
            "SELECT state, revision FROM sessions WHERE session_id = ? AND expires_at > ?",
            (session_id, time.time()),
        ).fetchone()
        state = json.loads(session["state"]) if session else {}
        households = visits.households_from(db)
        draft = None
        if state.get("draft_id"):
            draft = visits.load_draft(db, state["draft_id"])
            draft["fields"] = grounded_referral(
                draft["fields"], state.get("draft_utterances") or [draft["transcript"]],
            )
            draft = visits.draft_details(draft, households)
            household = next((h for h in households if h["id"] == draft["fields"]["beneficiary_id"]), None)
            draft["question"] = state.get("opening_question") or specific_question(
                draft["fields"], household,
            ) or draft["question"]
    return session, state, draft, households


def apply_write(db, turn, continuation):
    _, force = turn.write
    draft = turn.draft
    try:
        result = visits.confirm_visit(
            db, draft["fields"], datetime.now(), draft["transcript"],
            force=force, last_save_reply=turn.state.get("last_save_reply"),
        )
    except HTTPException as exc:
        if exc.status_code == 409 and isinstance(exc.detail, dict) and exc.detail.get("error") == "duplicate":
            existing = visits.visit_from(db, exc.detail["existing_visit_id"])
            turn.state["duplicate"] = {
                "draft_id": draft["draft_id"],
                "existing_visit": {key: existing[key] for key in ("id", "visit_date", "visit_type")},
            }
            turn.ask_duplicate()
            return
        raise
    saved_household_id = draft["fields"].get("beneficiary_id")
    turn.state.pop("open_house", None)
    for key in DRAFT_STATE_KEYS:
        turn.state.pop(key, None)
    if saved_household_id is not None:
        turn.state["last_household_id"] = saved_household_id
    if result.get("confirmation_reply"):
        turn.state["last_save_reply"] = result["confirmation_reply"]
    action = {"type": "confirmed", "result": result}
    reply = pair(result["text"], result["speech"])
    if continuation:
        if continuation.draft_dirty:
            persist_draft(db, continuation)
        for script in ("text", "speech"):
            reply[script] += f" {continuation.reply[script]}"
        turn.say(reply, action, expect_reply=continuation.expect_reply)
        turn.actions.extend(continuation.actions)
        turn.state = continuation.state
        turn.awaiting_confirmation = continuation.awaiting_confirmation
        turn.readback_spoken = continuation.readback_spoken
        turn.brain = continuation.brain
        return
    # After a save, give one short confirmation and stay quiet (no unsolicited mic reopen).
    turn.state["awaiting_next_house"] = True
    turn.say(reply, action, expect_reply=False)


def save_household(turn, session_id, transcript, revision, budget):
    fields = turn.write[1].copy()
    age_days = fields.pop("child_age_days", None)
    if age_days is not None:
        fields["child_dob"] = date.today() - timedelta(days=age_days)
    household = visits.add_household(fields)
    turn.say(pair(f"{household['name']} ka ghar jod diya.", f"{household['name_hi']} का घर जोड़ दिया।"),
             {"type": "household_added", "household": household})
    turn.finish_reply()
    turn.state["last_reply"] = turn.reply
    turn.state["reply_sent_at"] = time.time()
    turn.state["turns"][-1] = {"user": transcript, "reply": turn.reply}
    with session_db(budget) as db:
        db.execute("UPDATE sessions SET state = ? WHERE session_id = ? AND revision = ?",
                   (json.dumps(turn.state, ensure_ascii=False), session_id, revision))


@router.post("/households/{household_id}/recap")
def recap(household_id: int):
    """Opening a house: one spoken line, and a session that knows which house her next words are about."""
    reply = recap_line(visits.household_detail(household_id))
    session_id = uuid4().hex
    state = {"last_household_id": household_id, "open_house": household_id, "last_reply": reply,
             "turns": [{"user": "", "reply": reply}], "turn_index": 1}
    with connect() as db:
        db.execute(SESSION_SCHEMA)
        db.execute("INSERT INTO sessions (session_id, state, revision, expires_at) VALUES (?, ?, 1, ?)",
                   (session_id, json.dumps(state, ensure_ascii=False), time.time() + TTL_SECONDS))
    return {"session_id": session_id, "reply": reply}


@router.post("/converse")
async def converse(payload: ConverseInput):
    budget = TurnBudget()
    brain = "rules"
    try:
        async with asyncio.timeout(SERVER_SECONDS):
            result = await run_conversation(payload, budget)
        brain = result["brain"]
        return result
    except TimeoutError as exc:
        budget.fallback_reason = "server_deadline"
        raise HTTPException(503, {
            "error": "conversation deadline exceeded",
            "text": "Abhi server vyast hai. Kripaya dobara koshish kijiye.",
            "speech": "अभी सर्वर व्यस्त है। कृपया दोबारा कोशिश कीजिए।",
        }) from exc
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT:
            budget.fallback_reason = "server_deadline"
            raise HTTPException(503, {
                "error": "conversation deadline exceeded",
                "text": "Abhi server vyast hai. Kripaya dobara koshish kijiye.",
                "speech": "अभी सर्वर व्यस्त है। कृपया दोबारा कोशिश कीजिए।",
            }) from exc
        if exc.sqlite_errorcode not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            raise
        budget.fallback_reason = "database_busy"
        raise HTTPException(503, {
            "error": "conversation is busy",
            "text": "Abhi server vyast hai. Kripaya dobara koshish kijiye.",
            "speech": "अभी सर्वर व्यस्त है। कृपया दोबारा कोशिश कीजिए।",
        }) from exc
    finally:
        security.log_event(
            "converse",
            brain=brain,
            rounds=budget.rounds,
            total_ms=round((time.monotonic() - budget.started) * 1000),
            fallback_reason=budget.fallback_reason,
        )


async def run_conversation(payload, budget):
    transcript = "" if payload.household_id is not None else payload.transcript.strip()
    if not transcript and payload.household_id is None:
        raise HTTPException(422, "transcript is empty")
    session, state, draft, households = await asyncio.to_thread(load_session, payload.session_id, budget)
    session_id = payload.session_id if session else uuid4().hex
    replay = state.get("last_turn") if session and payload.turn_id else None
    if replay and replay["id"] == payload.turn_id:
        return {"session_id": session_id, **{key: value for key, value in replay.items() if key != "id"}}
    turn = await converse_turn(transcript, payload.screen, state, draft, households, budget,
                               household_id=payload.household_id,
                               allow_model=not payload.guided and payload.engine_mode != "local",
                               engine_mode=payload.engine_mode)
    turn.resume_draft_after_query()
    household_add = bool(turn.write and turn.write[0] == "add")
    continuation = None
    if (turn.write and turn.write[0] == "confirm" and turn.state.get("resume_after_confirmation")
            and turn.state.get("remaining_visits")):
        # Prepare the response before locking SQLite, then publish it only if the old visit saves.
        next_state = {key: value for key, value in turn.state.items() if key not in DRAFT_STATE_KEYS}
        continuation = await converse_turn("agla ghar", "home", next_state, None, households, budget, allow_model=False)
    await asyncio.to_thread(store_turn, turn, continuation, household_add, session, session_id, transcript, budget,
                            payload.turn_id)
    out = {"session_id": session_id, "reply": turn.reply, "actions": turn.actions,
           "expect_reply": turn.expect_reply, "brain": turn.brain}
    if turn.silent:
        out["silent"] = True
    return out


def store_turn(turn, continuation, household_add, session, session_id, transcript, budget, turn_id=None):
    with session_db(budget) as db:
        now = time.time()
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        if session:
            current = db.execute("SELECT revision FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not current or current["revision"] != session["revision"]:
                raise HTTPException(409, "session changed, please repeat the latest turn")
        if turn.draft_dirty:
            persist_draft(db, turn)
        if turn.write and not household_add:
            apply_write(db, turn, continuation)
        turn.ground_reply()
        turn.finish_reply()
        if turn.reply:  # the one place every reply is final, model or fixed line
            turn.reply = no_dashes(turn.reply)
        turn.state["confirm_offered"] = turn.awaiting_confirmation
        index = turn.state.get("turn_index", 0) + 1
        turn.state["turn_index"] = index
        if turn.readback_spoken:
            turn.state["last_readback_draft_id"] = turn.state["draft_id"]
            turn.state["last_readback_turn_index"] = index
            turn.state["last_readback_digest"] = draft_digest(turn.draft)
        turn.state["reply_sent_at"] = time.time()
        turn.state["last_reply"] = turn.reply
        turn.state["turns"] = [*turn.state.get("turns", []), {"user": transcript, "reply": turn.reply}][-12:]
        if turn_id:
            turn.state["last_turn"] = {"id": turn_id, "reply": turn.reply, "actions": turn.actions,
                                       "expect_reply": turn.expect_reply, "brain": turn.brain,
                                       **({"silent": True} if turn.silent else {})}
        db.execute(
            """
            INSERT INTO sessions (session_id, state, revision, expires_at) VALUES (?, ?, 1, ?)
            ON CONFLICT(session_id) DO UPDATE SET state = excluded.state, revision = sessions.revision + 1,
            expires_at = excluded.expires_at
            """,
            (session_id, json.dumps(turn.state, ensure_ascii=False), now + TTL_SECONDS),
        )
    if household_add:
        # Consume the confirmation before calling the register's own transaction.
        save_household(turn, session_id, transcript, (session["revision"] + 1) if session else 1, budget)
