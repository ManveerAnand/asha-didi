"""Review notices: what the supervisor or the ASHA must hear about a visit, one per visit and event.

Always written inside the transaction of the event itself, so a notice never exists without its cause.
"""
import json
from datetime import datetime, timezone

SUPERVISOR, ASHA = "supervisor", "asha"
LIMIT = 50


def add(db, audience, kind, visit_id, line_ids, note=None, reply=None):
    """A second claim of the same visit joins the notice that is still unread."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    same = db.execute(
        "SELECT id, line_ids FROM notices WHERE audience = ? AND kind = ? AND visit_id = ? "
        "AND note IS ? AND reply IS ? AND read = 0",
        (audience, kind, visit_id, note, reply),
    ).fetchone()
    if same:
        merged = list(dict.fromkeys([*json.loads(same["line_ids"]), *line_ids]))
        db.execute("UPDATE notices SET line_ids = ?, created_at = ? WHERE id = ?", (json.dumps(merged), now, same["id"]))
        return
    db.execute(
        "INSERT INTO notices (audience, kind, visit_id, line_ids, note, reply, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (audience, kind, visit_id, json.dumps(line_ids), note, reply, now),
    )


def visit_saved(db, visit_id, alerts, lines):
    waiting = [line["id"] for line in lines if line["status"] == "awaiting_anm"]
    if alerts or waiting:
        add(db, SUPERVISOR, "danger" if alerts else "approval", visit_id, waiting)


def join_danger(db, visit_id, line_id):
    """A referral marked after the save can add a claim: it belongs to the danger notice already there."""
    row = db.execute("SELECT id, line_ids FROM notices WHERE kind = 'danger' AND visit_id = ?", (visit_id,)).fetchone()
    if row:
        db.execute("UPDATE notices SET line_ids = ? WHERE id = ?", (json.dumps([*json.loads(row["line_ids"]), line_id]), row["id"]))


def settle(db, audience, line_id, open_status):
    """Acting on a claim reads its notice, once none of its claims still wait. Danger is read only by opening it."""
    db.execute(
        """
        UPDATE notices SET read = 1 WHERE audience = ? AND kind != 'danger' AND read = 0
          AND EXISTS (SELECT 1 FROM json_each(line_ids) WHERE value = ?)
          AND NOT EXISTS (SELECT 1 FROM json_each(line_ids) j JOIN claim_lines c ON c.id = j.value WHERE c.status = ?)
        """,
        (audience, line_id, open_status),
    )


def visit_of(db, line):
    """The visit that earned a claim. A claim line keeps the visit that opened it, even when a later one completes it."""
    row = db.execute(
        "SELECT visit_id FROM notices WHERE audience = ? AND kind IN ('danger', 'approval') "
        "AND EXISTS (SELECT 1 FROM json_each(line_ids) WHERE value = ?) ORDER BY id DESC LIMIT 1",
        (SUPERVISOR, line["id"]),
    ).fetchone()
    if row is None and line["code"] == "HBNC" and line["payable_on"]:  # day 45 pays for all the visits: show the last
        row = db.execute(
            "SELECT id AS visit_id FROM visits WHERE household_id = ? AND visit_type = 'HBNC' AND visit_date <= ? "
            "ORDER BY visit_date DESC, id DESC LIMIT 1",
            (line["household_id"], line["payable_on"]),
        ).fetchone()
    return row["visit_id"] if row else line["visit_id"]


def unread(db, audience):
    return db.execute("SELECT COUNT(*) FROM notices WHERE audience = ? AND read = 0", (audience,)).fetchone()[0]


def feed(db, audience):
    # Unread ones, danger first, are never pushed out of the limit by newer read ones.
    rows = db.execute(
        """
        SELECT n.id, n.kind, n.visit_id, v.household_id, h.name, h.name_hi, v.visit_type, n.line_ids,
               (SELECT COALESCE(SUM(amount), 0) FROM claim_lines WHERE id IN (SELECT value FROM json_each(n.line_ids))) AS amount,
               n.note, n.reply, n.created_at, n.read
        FROM notices n JOIN visits v ON v.id = n.visit_id JOIN households h ON h.id = v.household_id
        WHERE n.audience = ? ORDER BY n.read, n.kind = 'danger' DESC, n.created_at DESC, n.id DESC LIMIT ?
        """,
        (audience, LIMIT),
    ).fetchall()
    items = [{**dict(row), "line_ids": json.loads(row["line_ids"]), "read": bool(row["read"])} for row in rows]
    items.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
    return {"unread": unread(db, audience), "items": items}


def mark_read(db, audience, ids):
    db.executemany("UPDATE notices SET read = 1 WHERE id = ? AND audience = ?", [(notice_id, audience) for notice_id in ids])
    return {"unread": unread(db, audience)}
