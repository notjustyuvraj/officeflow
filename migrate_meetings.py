"""Safely add startup profiles, milestones, and INTERNAL/STARTUP meeting support to an OfficeFlow SQLite DB.

The script always creates a timestamped copy before applying schema changes.
Run it against a TEST COPY first, then against the real database after review.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path


def apply_migration(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "meetings" not in tables or "tasks" not in tables or "users" not in tables:
        raise RuntimeError("This does not look like an OfficeFlow database: users, meetings and tasks tables are required.")

    connection.execute("""
        CREATE TABLE IF NOT EXISTS startups (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, sector TEXT DEFAULT '', stage TEXT DEFAULT '',
            founder_name TEXT DEFAULT '', founder_email TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'Active',
            summary TEXT DEFAULT '', created_by INTEGER, created_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS startup_milestones (
            id INTEGER PRIMARY KEY AUTOINCREMENT, startup_id INTEGER NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
            title TEXT NOT NULL, description TEXT DEFAULT '', due_date TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'Not Started',
            evidence_url TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )
    """)
    meeting_columns = {row[1] for row in connection.execute("PRAGMA table_info(meetings)")}
    additions = [
        ("is_startup", "INTEGER NOT NULL DEFAULT 0"),
        ("investor", "TEXT DEFAULT ''"),
        ("pitch_deck_link", "TEXT DEFAULT ''"),
        ("nda_required", "INTEGER NOT NULL DEFAULT 0"),
        ("startup_id", "INTEGER REFERENCES startups(id) ON DELETE SET NULL"),
    ]
    for name, definition in additions:
        if name not in meeting_columns:
            connection.execute(f"ALTER TABLE meetings ADD COLUMN {name} {definition}")

    task_columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
    if "meeting_id" not in task_columns:
        connection.execute("ALTER TABLE tasks ADD COLUMN meeting_id INTEGER REFERENCES meetings(id) ON DELETE SET NULL")
    task_columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
    if "startup_id" not in task_columns:
        connection.execute("ALTER TABLE tasks ADD COLUMN startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL")

    connection.execute("""
        CREATE TABLE IF NOT EXISTS meeting_attendees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            email TEXT,
            role TEXT NOT NULL,
            CHECK ((user_id IS NOT NULL AND email IS NULL) OR (user_id IS NULL AND email IS NOT NULL)),
            UNIQUE(meeting_id, user_id),
            UNIQUE(meeting_id, email)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS meeting_attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            check_in TEXT NOT NULL,
            check_out TEXT DEFAULT NULL,
            UNIQUE(meeting_id, user_id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS meeting_attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
            upload_name TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    # Old meetings are internal by definition; never infer startup status from old text fields.
    connection.execute("UPDATE meetings SET is_startup=0 WHERE is_startup IS NULL")


def migrate_database(database_path: Path, backup_dir: Path | None = None) -> Path:
    database_path = database_path.expanduser().resolve()
    if not database_path.exists():
        raise FileNotFoundError(f"Database not found: {database_path}")
    backup_dir = (backup_dir or database_path.parent / "backups").expanduser().resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = backup_dir / f"{database_path.stem}-before-meeting-migration-{stamp}{database_path.suffix or '.db'}"
    connection = sqlite3.connect(database_path)
    backup_connection = sqlite3.connect(backup_path)
    try:
        connection.backup(backup_connection)
    finally:
        backup_connection.close()

    try:
        connection.execute("BEGIN IMMEDIATE")
        apply_migration(connection)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return backup_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Add separate Internal and Startup meetings to OfficeFlow SQLite.")
    parser.add_argument("--db-path", default="instance/officeflow.db", help="SQLite database path (default: instance/officeflow.db)")
    parser.add_argument("--backup-dir", default=None, help="Optional backup directory")
    args = parser.parse_args()
    backup = migrate_database(Path(args.db_path), Path(args.backup_dir) if args.backup_dir else None)
    print(f"Migration completed. Existing meetings remain INTERNAL.")
    print(f"Backup created: {backup}")
    print("The original database file remains in place. Keep the backup until you verify the app.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
