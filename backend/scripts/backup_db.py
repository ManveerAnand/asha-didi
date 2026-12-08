"""Safe online SQLite backup and anonymized summary export for ASHA Didi.

Uses sqlite3.Connection.backup() so backups are consistent even while the FastAPI server is serving requests.

Examples:
    python backend/scripts/backup_db.py --dest ./backups
    python backend/scripts/backup_db.py --source ./asha.db --dest ./backups --export-summary ./summary.json
"""
import argparse
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup_sqlite_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=10) as source_db:
        with sqlite3.connect(dst) as backup_db:
            source_db.backup(backup_db)


def anonymized_summary(db_file: Path) -> dict:
    """Export aggregate counts only — zero names, transcripts, or PHI."""
    with sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, timeout=10) as db:
        def scalar(query: str) -> int:
            try:
                row = db.execute(query).fetchone()
                return int(row[0]) if row and row[0] is not None else 0
            except sqlite3.OperationalError:
                return 0

        return {
            "workspace": db_file.stem,
            "households": scalar("SELECT COUNT(*) FROM households"),
            "visits": scalar("SELECT COUNT(*) FROM visits"),
            "alerts": scalar("SELECT COUNT(*) FROM alerts"),
            "claim_lines": scalar("SELECT COUNT(*) FROM claim_lines"),
            "approved_rupees": scalar("SELECT SUM(amount) FROM claim_lines WHERE status = 'approved'"),
            "awaiting_anm_rupees": scalar("SELECT SUM(amount) FROM claim_lines WHERE status = 'awaiting_anm'"),
        }


def run_backup(source: Path, dest_root: Path, export_summary: Path | None = None) -> list[Path]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = dest_root / f"backup-{stamp}"
    files = [source] if source.is_file() else sorted(source.glob("*.db"))
    backed_up: list[Path] = []
    summaries = []
    for db_file in files:
        target = out_dir / db_file.name
        backup_sqlite_file(db_file, target)
        backed_up.append(target)
        if export_summary:
            summaries.append(anonymized_summary(target))
    if export_summary:
        export_summary.parent.mkdir(parents=True, exist_ok=True)
        export_summary.write_text(
            json.dumps({"generated_at": stamp, "databases": summaries}, indent=2) + "\n",
            encoding="utf-8",
        )
    return backed_up


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_source = os.getenv("DB_PATH") or os.getenv("DB_DIR") or "./workspaces"
    parser.add_argument("--source", type=Path, default=Path(default_source), help="SQLite file or DB_DIR folder")
    parser.add_argument("--dest", type=Path, default=Path("./backups"), help="Destination directory")
    parser.add_argument("--export-summary", type=Path, help="Optional path for anonymized JSON count summary")
    args = parser.parse_args()
    if not args.source.exists():
        raise SystemExit(f"Source does not exist: {args.source}")
    backed_up = run_backup(args.source, args.dest, args.export_summary)
    print(f"Backed up {len(backed_up)} database(s) to {args.dest}")


if __name__ == "__main__":
    main()
