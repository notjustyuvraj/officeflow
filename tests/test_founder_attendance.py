"""Dependency-free tests for founder role migration and office geofence helpers."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from officeflow_security import daily_office_pin, ensure_sqlite_founder_schema, haversine_distance_m


class FounderSchemaMigrationTests(unittest.TestCase):
    def make_legacy_db(self, path: Path) -> None:
        db = sqlite3.connect(path)
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
        CREATE TABLE startups (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL, password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin','intern')),
            active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
        );
        CREATE TABLE attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            work_date TEXT NOT NULL, check_in TEXT NOT NULL, check_out TEXT,
            UNIQUE(user_id, work_date), FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE reports (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id));
        INSERT INTO startups VALUES (12, 'Northstar Labs');
        INSERT INTO users VALUES (1, 'admin', 'Admin', 'hash', 'admin', 1, '2026-01-01');
        INSERT INTO users VALUES (2, 'intern', 'Intern', 'hash', 'intern', 1, '2026-01-01');
        INSERT INTO attendance VALUES (5, 2, '2026-01-05', '2026-01-05 09:00:00', NULL);
        INSERT INTO reports VALUES (8, 2);
        """)
        db.commit()
        db.close()

    def test_rebuild_preserves_existing_users_and_references_and_allows_founder(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "officeflow.db"
            self.make_legacy_db(path)
            self.assertTrue(ensure_sqlite_founder_schema(path))
            db = sqlite3.connect(path)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("INSERT INTO users (username, full_name, password_hash, role, active, created_at, startup_id) VALUES ('founder1','Founder','hash','founder',1,'2026-01-02',12)")
            db.execute("INSERT INTO users (username, full_name, password_hash, role, active, created_at, startup_id) VALUES ('mentor1','Mentor','hash','mentor',1,'2026-01-02',NULL)")
            db.execute("INSERT INTO users (username, full_name, password_hash, role, active, created_at, startup_id) VALUES ('executive1','Executive','hash','executive',1,'2026-01-02',NULL)")
            users = db.execute("SELECT username, role, startup_id FROM users ORDER BY id").fetchall()
            attendance = db.execute("SELECT user_id, work_date, check_in FROM attendance WHERE id=5").fetchone()
            fk_errors = db.execute("PRAGMA foreign_key_check").fetchall()
            db.close()
            users_by_name = {row[0]: row[1:] for row in users}
            self.assertEqual(users_by_name['founder1'], ('founder', 12))
            self.assertEqual(users_by_name['mentor1'], ('mentor', None))
            self.assertEqual(users_by_name['executive1'], ('executive', None))
            self.assertEqual(users[0][0:2], ('admin', 'admin'))
            self.assertEqual(users[1][0:2], ('intern', 'intern'))
            self.assertEqual(attendance, (2, '2026-01-05', '2026-01-05 09:00:00'))
            self.assertEqual(fk_errors, [])

    def test_migration_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "officeflow.db"
            self.make_legacy_db(path)
            self.assertTrue(ensure_sqlite_founder_schema(path))
            self.assertFalse(ensure_sqlite_founder_schema(path))


class OfficeGeofenceHelpersTests(unittest.TestCase):
    def test_distance_to_same_point_is_zero(self):
        self.assertAlmostEqual(haversine_distance_m(28.6139, 77.2090, 28.6139, 77.2090), 0.0, places=3)

    def test_one_degree_latitude_is_about_111_km(self):
        distance = haversine_distance_m(0, 0, 1, 0)
        self.assertGreater(distance, 111_000)
        self.assertLess(distance, 112_000)

    def test_daily_pin_is_six_digits_repeatable_and_changes_by_day(self):
        one = daily_office_pin('unit-test-secret', '2026-12-03')
        same = daily_office_pin('unit-test-secret', '2026-12-03')
        next_day = daily_office_pin('unit-test-secret', '2026-12-04')
        self.assertEqual(len(one), 6)
        self.assertTrue(one.isdigit())
        self.assertEqual(one, same)
        self.assertNotEqual(one, next_day)


if __name__ == '__main__':
    unittest.main()
