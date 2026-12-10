"""Private demo villages: one seeded SQLite file per visitor, chosen per request."""
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date
from pathlib import Path

from app.db import create_tables, db_path, workspace
from app.seed import seed_if_empty

COOKIE = "asha_ws"
HEADER = "x-demo-workspace"
IDLE_SECONDS = 24 * 60 * 60
MAX_WORKSPACES = 500
SWEEP_EVERY = 200
_ID = re.compile(r"[a-z0-9-]{1,32}")
_lock = threading.Lock()
_ready: set[str] = set()
_requests = 0
_template_stamp: tuple[Path, str] | None = None


def single_file():
    """Tests and scripts set only DB_PATH and talk to one file; deployments set DB_DIR (or neither)."""
    return bool(os.getenv("DB_PATH")) and not os.getenv("DB_DIR")


def directory():
    return Path(os.getenv("DB_DIR") or "./workspaces")


def clean(value):
    value = (value or "").strip().lower()
    return value if _ID.fullmatch(value) else None


def new_id():
    return secrets.token_hex(8)


def retention_seconds() -> int:
    raw = os.getenv("DATA_RETENTION_DAYS", "").strip()
    if not raw:
        return IDLE_SECONDS
    try:
        days = float(raw)
        if days > 0:
            return int(days * 24 * 60 * 60)
    except ValueError:
        pass
    return IDLE_SECONDS


def _files(ws):
    path = db_path(ws)
    return [
        path,
        path.with_name(path.name + "-journal"),
        path.with_name(path.name + "-wal"),
        path.with_name(path.name + "-shm"),
    ]


def _template_path() -> Path:
    # Stored with a .sqlite extension so *.db workspace globs never mistake it for a visitor workspace.
    return directory() / "_template.sqlite"


def _ensure_template() -> Path:
    global _template_stamp
    base = directory()
    today = date.today().isoformat()
    tpl = _template_path()
    if _template_stamp == (base, today) and tpl.is_file():
        return tpl
    base.mkdir(parents=True, exist_ok=True)
    tmp_ws = f"_tpl_{secrets.token_hex(4)}"
    tmp_path = db_path(tmp_ws)
    token = workspace.set(tmp_ws)
    try:
        create_tables()
        seed_if_empty()
        with closing(sqlite3.connect(tmp_path, timeout=10)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        workspace.reset(token)
    tmp_path.replace(tpl)
    for extra in _files(tmp_ws):
        extra.unlink(missing_ok=True)
    _template_stamp = (base, today)
    return tpl


def warm_template() -> Path:
    """Pre-seed the template database on boot so a wiped disk always demos cleanly."""
    with _lock:
        return _ensure_template()


def _init(ws):
    path = db_path(ws)
    new = not path.exists()  # a village that already exists keeps its data across restarts
    if new and ws and not single_file():
        # Built aside and renamed in, so a restart mid-copy never leaves a half-made village.
        draft = path.with_name(path.name + ".new")
        shutil.copy2(_ensure_template(), draft)
        # A millisecond seq outruns any older cursor, so open screens learn the village was (re)made.
        with closing(sqlite3.connect(draft, timeout=10)) as db, db:
            db.execute("INSERT INTO changes (seq, type) VALUES (?, 'reset')", (time.time_ns() // 1_000_000,))
        for leftover in _files(ws)[1:]:
            leftover.unlink(missing_ok=True)
        draft.replace(path)
    else:
        token = workspace.set(ws)
        try:
            create_tables()  # also brings an older village up to the current schema
            if new:
                seed_if_empty()
        finally:
            workspace.reset(token)
        os.utime(path)
    _ready.add(ws)


def ensure(ws):
    """Create and seed the workspace on first use; mark it used for the idle sweep."""
    global _requests
    path = db_path(ws)
    with _lock:
        if ws not in _ready or not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            _init(ws)
        else:
            os.utime(path)
        _requests += 1
        due = _requests % SWEEP_EVERY == 0
    if due:
        sweep(keep=ws)


def reset(ws):
    with _lock:
        for file in _files(ws):
            file.unlink(missing_ok=True)
        _ready.discard(ws)
        db_path(ws).parent.mkdir(parents=True, exist_ok=True)
        _init(ws)


def delete(ws):
    """Permanently delete a visitor workspace database without re-seeding (DPDP right to erasure)."""
    with _lock:
        for file in _files(ws):
            file.unlink(missing_ok=True)
        _ready.discard(ws)


def sweep(now=None, keep=None):
    """Delete workspaces idle beyond retention window, then the oldest beyond the cap."""
    now = now or time.time()
    ttl = retention_seconds()
    with _lock:
        files = []
        for path in directory().glob("*.db"):
            try:
                files.append((path.stat().st_mtime, path))
            except FileNotFoundError:
                continue
        files.sort()
        live = [(mtime, path) for mtime, path in files if now - mtime <= ttl or path.stem == keep]
        doomed = [path for mtime, path in files if (mtime, path) not in live]
        extra = len(live) - MAX_WORKSPACES
        doomed += [path for _, path in live if path.stem != keep][:max(0, extra)]
        for path in doomed:
            try:
                for file in _files(path.stem):
                    file.unlink(missing_ok=True)
            except OSError:
                continue  # Still open on Windows; the next sweep gets it.
            _ready.discard(path.stem)
