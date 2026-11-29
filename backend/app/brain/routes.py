import asyncio
import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import routes as visits
from app.db import connect

from .agent import converse_turn
from .llm import TurnBudget
from .tools import DRAFT_STATE_KEYS, pair, persist_draft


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
    transcript: str = Field(min_length=1, max_length=3000)
    screen: Literal["home", "draft", "result", "hisaab", "household"] = "home"


@contextmanager
def session_db(budget):
    deadline = budget.started + SERVER_SECONDS
    remaining_ms = int((deadline - time.monotonic()) * 1000)
    if remaining_ms <= 0:
        raise TimeoutError
    with connect() as db:
        db.execute(f"PRAGMA busy_timeout = {min(200, remaining_ms)}")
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
            draft = visits.draft_details(visits.load_draft(db, state["draft_id"]), households)
    return session, state, draft, households


def apply_write(db, turn, continuation):
    _, force = turn.write
    draft = turn.draft
    try:
        result = visits.confirm_visit(db, draft["fields"], datetime.now(), draft["transcript"], force=force)
    except HTTPException as exc:
        if exc.status_code == 409 and isinstance(exc.detail, dict) and exc.detail.get("error") == "duplicate":
            turn.state["duplicate"] = True
            turn.say(pair("Didi, aaj yeh visit pehle se darj hai. Kya ek aur visit jod doon?",
                          "दीदी, आज यह मुलाकात पहले से दर्ज है। क्या एक और मुलाकात जोड़ दूँ?"), expect_reply=True)
            turn.awaiting_confirmation = True
            return
        raise
    for key in DRAFT_STATE_KEYS:
        turn.state.pop(key, None)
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
        turn.brain = continuation.brain
        return
    more = bool(turn.state.get("remaining_visits"))
    if more:
        reply["text"] += " Agla ghar shuru karoon?"
        reply["speech"] += " अगला घर शुरू करूँ?"
    turn.say(reply, action, expect_reply=more)


def save_household(turn, session_id, transcript, revision, budget):
    fields = turn.write[1].copy()
    age_days = fields.pop("child_age_days", None)
    if age_days is not None:
        fields["child_dob"] = date.today() - timedelta(days=age_days)
    household = visits.add_household(fields)
    turn.say(pair(f"Didi, {household['name']} ka ghar jod diya.",
                  f"दीदी, {household['name_hi']} का घर जोड़ दिया।"),
             {"type": "household_added", "household": household})
    turn.state["last_reply"] = turn.reply
    turn.state["turns"][-1] = {"user": transcript, "reply": turn.reply}
    with session_db(budget) as db:
        db.execute("UPDATE sessions SET state = ? WHERE session_id = ? AND revision = ?",
                   (json.dumps(turn.state, ensure_ascii=False), session_id, revision))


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
        raise HTTPException(503, "conversation deadline exceeded") from exc
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT:
            budget.fallback_reason = "server_deadline"
            raise HTTPException(503, "conversation deadline exceeded") from exc
        if exc.sqlite_errorcode not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            raise
        budget.fallback_reason = "database_busy"
        raise HTTPException(503, "conversation is busy") from exc
    finally:
        logger.info("converse brain=%s rounds=%d total_ms=%d fallback_reason=%s",
                    brain, budget.rounds, (time.monotonic() - budget.started) * 1000, budget.fallback_reason)


async def run_conversation(payload, budget):
    transcript = payload.transcript.strip()
    if not transcript:
        raise HTTPException(422, "transcript is empty")
    session, state, draft, households = await asyncio.to_thread(load_session, payload.session_id, budget)
    session_id = payload.session_id if session else uuid4().hex
    turn = await converse_turn(transcript, payload.screen, state, draft, households, budget)
    household_add = bool(turn.write and turn.write[0] == "add")
    continuation = None
    if (turn.write and turn.write[0] == "confirm" and turn.state.get("resume_after_confirmation")
            and turn.state.get("remaining_visits")):
        # Prepare the response before locking SQLite, then publish it only if the old visit saves.
        next_state = {key: value for key, value in turn.state.items() if key not in DRAFT_STATE_KEYS}
        continuation = await converse_turn("agla ghar", "home", next_state, None, households, budget, allow_model=False)
    await asyncio.to_thread(store_turn, turn, continuation, household_add, session, session_id, transcript, budget)
    return {"session_id": session_id, "reply": turn.reply, "actions": turn.actions,
            "expect_reply": turn.expect_reply, "brain": turn.brain}


def store_turn(turn, continuation, household_add, session, session_id, transcript, budget):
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
        turn.state["confirm_offered"] = turn.awaiting_confirmation
        turn.state["last_reply"] = turn.reply
        turn.state["turns"] = [*turn.state.get("turns", []), {"user": transcript, "reply": turn.reply}][-12:]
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
