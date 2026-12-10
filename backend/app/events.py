"""Live change feed: SQLite triggers (db.py) log every write per workspace; phones and dashboards follow it."""
import asyncio
import json
import sqlite3
import time
from contextlib import closing
from typing import Annotated

from fastapi import APIRouter, Header, Query
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app import workspace
from app.db import db_path

router = APIRouter(prefix="/api")
POLL_SECONDS = 0.3
PING_SECONDS = 15
# Streams end on their own so dead connections and server shutdown never hang; EventSource resumes by id.
STREAM_SECONDS = 60
Cursor = Annotated[int | None, Query(ge=0, le=2**62)]


def read_changes(path, since):
    """(new cursor, changes after `since`); with no `since`, just the current cursor."""
    # Under the workspace lock so reset/delete never meet an open reader; read-only so a deleted file stays deleted.
    with workspace._lock, closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        if since is None:
            return db.execute("SELECT COALESCE(MAX(seq), 0) FROM changes").fetchone()[0], []
        rows = db.execute("SELECT seq, type, id, at FROM changes WHERE seq > ? ORDER BY seq LIMIT 200", (since,)).fetchall()
    events = [dict(zip(("seq", "type", "id", "at"), row)) for row in rows]
    return (events[-1]["seq"] if events else since), events


@router.get("/changes")
def changes(since: Cursor = None):
    cursor, events = read_changes(db_path(), since)
    return {"cursor": cursor, "events": events}


async def stream(path, cursor):
    if cursor is None:
        cursor, _ = await run_in_threadpool(read_changes, path, None)
    # An immediate hello lets the client notice a proxy that buffers the stream and switch to polling.
    yield f"retry: 1000\nevent: hello\nid: {cursor}\ndata: {{}}\n\n"
    end, ping = time.monotonic() + STREAM_SECONDS, time.monotonic() + PING_SECONDS
    while time.monotonic() < end:
        try:
            cursor, events = await run_in_threadpool(read_changes, path, cursor)
        except sqlite3.OperationalError:
            return  # workspace erased; the reconnect starts a fresh one
        for event in events:
            yield f"id: {event.pop('seq')}\ndata: {json.dumps(event)}\n\n"
        if time.monotonic() >= ping:
            yield ": ping\n\n"
            ping = time.monotonic() + PING_SECONDS
        # shortcut: each listener polls SQLite; switch to an in-process notify past a few dozen listeners.
        await asyncio.sleep(POLL_SECONDS)


@router.get("/events")
async def events(since: Cursor = None, last_event_id: Annotated[str | None, Header()] = None):
    if last_event_id and last_event_id.isdecimal() and len(last_event_id) < 19:
        since = int(last_event_id)  # newer than the ?since= the stream was first opened with
    return StreamingResponse(stream(db_path(), since), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
