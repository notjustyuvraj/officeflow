import sqlite3
import tempfile
import unittest
from pathlib import Path

from migrate_meetings import apply_migration, migrate_database


class MeetingMigrationTests(unittest.TestCase):
    def make_legacy_database(self, path: Path) -> None:
        db = sqlite3.connect(path)
        db.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, full_name TEXT, role TEXT, active INTEGER, created_at TEXT);
        CREATE TABLE meetings (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, meeting_date TEXT NOT NULL,
            start_time TEXT NOT NULL, end_time TEXT NOT NULL, location TEXT, attendees TEXT,
            agenda TEXT, notes TEXT, status TEXT, created_by INTEGER, created_at TEXT
        );
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT, assignee_id INTEGER NOT NULL,
            due_date TEXT, priority TEXT, status TEXT, created_by INTEGER, created_at TEXT, updated_at TEXT
        );
        INSERT INTO users VALUES (1, 'admin', 'Office Admin', 'admin', 1, '2026-01-01');
        INSERT INTO meetings VALUES (7, 'Old team sync', '2026-01-02', '10:00', '10:30', 'Office', 'Alice', 'Weekly update', 'Old notes', 'Scheduled', 1, '2026-01-01');
        INSERT INTO tasks VALUES (2, 'Old task', '', 1, '', 'Normal', 'Not Started', 1, '2026-01-01', '2026-01-01');
        """)
        db.commit()
        db.close()

    def test_migration_adds_columns_and_keeps_old_meetings_internal(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "copy.db"
            self.make_legacy_database(db_path)
            connection = sqlite3.connect(db_path)
            apply_migration(connection)
            connection.commit()
            columns = {row[1] for row in connection.execute("PRAGMA table_info(meetings)")}
            meeting = connection.execute("SELECT is_startup, investor, nda_required FROM meetings WHERE id=7").fetchone()
            task_columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            legacy_attendees = connection.execute("SELECT attendees, notes FROM meetings WHERE id=7").fetchone()
            connection.close()
            self.assertTrue({"is_startup", "investor", "pitch_deck_link", "nda_required"}.issubset(columns))
            self.assertEqual(meeting, (0, "", 0))
            self.assertEqual(legacy_attendees, ("Alice", "Old notes"))
            self.assertIn("meeting_id", task_columns)
            self.assertIn("startup_id", task_columns)
            self.assertIn("startup_id", columns)
            self.assertTrue({"startups", "startup_milestones", "meeting_attendees", "meeting_attendance", "meeting_attachments"}.issubset(tables))

    def test_migration_is_repeatable_and_preserves_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "officeflow.db"
            backup_dir = Path(temp) / "backups"
            self.make_legacy_database(db_path)
            backup_path = migrate_database(db_path, backup_dir)
            self.assertTrue(backup_path.exists())
            backup_connection = sqlite3.connect(backup_path)
            old_meeting = backup_connection.execute("SELECT title FROM meetings WHERE id=7").fetchone()
            old_columns = {row[1] for row in backup_connection.execute("PRAGMA table_info(meetings)")}
            backup_connection.close()
            self.assertEqual(old_meeting, ("Old team sync",))
            self.assertNotIn("is_startup", old_columns)
            connection = sqlite3.connect(db_path)
            apply_migration(connection)
            connection.commit()
            connection.close()
            self.assertTrue(db_path.exists())


if __name__ == "__main__":
    unittest.main()
