import os
from contextvars import ContextVar
from pathlib import Path
import sqlite3
from contextlib import closing, contextmanager


SCHEMA = """
CREATE TABLE IF NOT EXISTS asha (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    village TEXT NOT NULL,
    block TEXT NOT NULL,
    district TEXT NOT NULL,
    state TEXT NOT NULL,
    anm_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS households (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_hi TEXT NOT NULL,
    aliases TEXT NOT NULL,
    category TEXT NOT NULL,
    pregnancy_month INTEGER,
    child_dob TEXT,
    phone_last4 TEXT NOT NULL,
    vaccine_due INTEGER NOT NULL DEFAULT 0,
    husband_name TEXT,
    father_name TEXT,
    tola TEXT,
    landmark TEXT,
    age INTEGER,
    vaccine_due_date TEXT,
    delivery_type TEXT,
    pregnancy_noted_on TEXT,
    pregnancy_noted_days INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS visits (
    id INTEGER PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id),
    visit_type TEXT NOT NULL,
    pregnancy_month INTEGER,
    child_age_days INTEGER,
    symptoms TEXT NOT NULL DEFAULT '[]',
    services_given TEXT NOT NULL DEFAULT '[]',
    referral_made INTEGER NOT NULL DEFAULT 0,
    readings TEXT NOT NULL DEFAULT '{}',
    other TEXT NOT NULL DEFAULT '[]',
    transcript TEXT NOT NULL DEFAULT '',
    visit_date TEXT NOT NULL,
    client_id TEXT UNIQUE,
    sync_result TEXT
);
CREATE INDEX IF NOT EXISTS visits_by_household
    ON visits (household_id, visit_type, visit_date);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    visit_id INTEGER NOT NULL REFERENCES visits(id),
    household_id INTEGER NOT NULL REFERENCES households(id),
    rule_id TEXT NOT NULL,
    text TEXT NOT NULL,
    speech TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS alerts_by_visit ON alerts (visit_id);
CREATE TABLE IF NOT EXISTS claim_lines (
    id INTEGER PRIMARY KEY,
    visit_id INTEGER NOT NULL REFERENCES visits(id),
    household_id INTEGER NOT NULL REFERENCES households(id),
    code TEXT NOT NULL,
    amount INTEGER NOT NULL,
    status TEXT NOT NULL,
    note TEXT,
    reply TEXT,
    condition TEXT,
    condition_hi TEXT,
    due_date TEXT,
    payable_on TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS claims_by_month ON claim_lines (created_at);
CREATE INDEX IF NOT EXISTS claims_by_household
    ON claim_lines (household_id, code, status);
CREATE TABLE IF NOT EXISTS notices (
    id INTEGER PRIMARY KEY,
    audience TEXT NOT NULL,
    kind TEXT NOT NULL,
    visit_id INTEGER NOT NULL REFERENCES visits(id),
    line_ids TEXT NOT NULL DEFAULT '[]',
    note TEXT,
    reply TEXT,
    created_at TEXT NOT NULL,
    read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS notices_by_audience ON notices (audience, read);
CREATE TABLE IF NOT EXISTS faces (
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    descriptor TEXT NOT NULL,
    PRIMARY KEY (name, role)
);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    fields TEXT NOT NULL,
    candidates TEXT NOT NULL,
    missing TEXT NOT NULL,
    low_confidence TEXT NOT NULL,
    source TEXT NOT NULL,
    transcript TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS changes (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    id INTEGER,
    at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE TRIGGER IF NOT EXISTS changes_visit AFTER INSERT ON visits BEGIN
    INSERT INTO changes (type, id) VALUES ('visit', NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS changes_referral AFTER UPDATE OF referral_made ON visits BEGIN
    INSERT INTO changes (type, id) VALUES ('visit', NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS changes_alert AFTER INSERT ON alerts BEGIN
    INSERT INTO changes (type, id) VALUES ('alert', NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS changes_claim AFTER INSERT ON claim_lines BEGIN
    INSERT INTO changes (type, id) VALUES ('claim', NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS changes_claim_status AFTER UPDATE OF status ON claim_lines WHEN OLD.status != NEW.status BEGIN
    INSERT INTO changes (type, id) VALUES ('claim', NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS changes_notice AFTER INSERT ON notices BEGIN
    INSERT INTO changes (type, id) VALUES ('notice', NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS changes_household AFTER INSERT ON households BEGIN
    INSERT INTO changes (type, id) VALUES ('household', NEW.id);
END;
"""


# Set per request to the visitor's demo workspace; unset only in tests/scripts (single-file DB_PATH mode).
workspace = ContextVar("workspace", default=None)


def db_path(ws=None):
    ws = ws or workspace.get()
    if ws:
        return Path(os.getenv("DB_DIR") or "./workspaces") / f"{ws}.db"
    return Path(os.getenv("DB_PATH") or "./asha.db")


@contextmanager
def connect(*, write=False):
    path = db_path()
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA synchronous = NORMAL")
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db


def create_tables():
    path = db_path()
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
    with connect(write=True) as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(households)")}
        for name in ("husband_name", "father_name", "tola", "landmark", "age", "vaccine_due_date", "delivery_type",
                     "pregnancy_noted_on", "pregnancy_noted_days"):
            if name not in columns:
                column_type = {"age": "INTEGER", "pregnancy_noted_days": "INTEGER NOT NULL DEFAULT 0"}.get(name, "TEXT")
                db.execute(f"ALTER TABLE households ADD COLUMN {name} {column_type}")
        # A month already on record counts as said the day this column first appears.
        db.execute("UPDATE households SET pregnancy_noted_on = date('now', 'localtime') "
                   "WHERE pregnancy_month IS NOT NULL AND pregnancy_noted_on IS NULL")
        visit_columns = {row["name"] for row in db.execute("PRAGMA table_info(visits)")}
        for name, default in (("readings", "{}"), ("other", "[]")):
            if name not in visit_columns:
                db.execute(f"ALTER TABLE visits ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
        claim_columns = {row["name"] for row in db.execute("PRAGMA table_info(claim_lines)")}
        for name in ("condition", "condition_hi", "due_date", "payable_on", "reply"):
            if name not in claim_columns:
                db.execute(f"ALTER TABLE claim_lines ADD COLUMN {name} TEXT")
        db.execute(
            "UPDATE claim_lines SET status = 'condition_pending', condition = 'ka Family planning referral follow-up baaki hai', "
            "condition_hi = 'का परिवार नियोजन रेफ़रल फ़ॉलो-अप बाकी है' WHERE status = 'pending_followup'"
        )
