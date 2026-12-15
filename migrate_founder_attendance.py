"""Safely upgrade a copied OfficeFlow SQLite database for Founder/Mentor roles and office check-in.

The live application runs the same upgrades automatically at startup. This standalone
script is provided for a manual/test-copy migration before switching the app over.
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

from officeflow_security import ensure_sqlite_founder_schema


def migrate(path: Path) -> Path:
    path = path.expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = backup_dir / f"{path.stem}-before-founder-attendance-{stamp}.db"
    source = sqlite3.connect(path, timeout=30)
    backup = sqlite3.connect(backup_path)
    try:
        source.backup(backup)
    finally:
        backup.close()
        source.close()

    db = sqlite3.connect(path, timeout=30)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "startups", "attendance"}.issubset(tables):
            raise RuntimeError("This is not a compatible OfficeFlow SQLite database.")
        columns = {row[1] for row in db.execute("PRAGMA table_info(attendance)")}
        additions = [
            ("location_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("distance_m", "REAL"),
            ("accuracy_m", "REAL"),
            ("verification_method", "TEXT DEFAULT 'Legacy record'"),
        ]
        for name, definition in additions:
            if name not in columns:
                db.execute(f"ALTER TABLE attendance ADD COLUMN {name} {definition}")
        db.execute("""CREATE TABLE IF NOT EXISTS office_settings (
            id INTEGER PRIMARY KEY CHECK(id=1), office_name TEXT NOT NULL DEFAULT 'Main Office',
            latitude REAL, longitude REAL, radius_m INTEGER NOT NULL DEFAULT 150,
            max_accuracy_m INTEGER NOT NULL DEFAULT 100, updated_at TEXT NOT NULL)""")
        db.execute("INSERT INTO office_settings (id, office_name, updated_at) VALUES (1, 'Main Office', ?) ON CONFLICT(id) DO NOTHING", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    ensure_sqlite_founder_schema(path)
    check = sqlite3.connect(path)
    try:
        violations = check.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(f"Foreign-key check failed after migration: {violations[:5]}")
    finally:
        check.close()
    return backup_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Add Founder/Mentor roles and office-geofenced attendance to OfficeFlow SQLite.")
    parser.add_argument("--db", default="instance/officeflow.db", help="SQLite DB path; use a copy for first test")
    args = parser.parse_args()
    backup = migrate(Path(args.db))
    print("Founder/Mentor and office attendance migration completed.")
    print(f"Backup: {backup}")
    print("Existing attendance records are retained and marked as legacy/unverified.")
    print("The original database remains available as the working DB; keep the backup for rollback.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
