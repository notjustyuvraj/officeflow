"""Focused, dependency-light tests for the 2.12.11 leave workflow."""
import ast
import sqlite3
from pathlib import Path
import unittest
import tempfile
from jinja2 import Environment, FileSystemLoader
from officeflow_security import ensure_sqlite_founder_schema

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TREE = ast.parse(APP_TEXT)


def function_node(name):
    return next(node for node in TREE.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)


def decorator_names(node):
    names = []
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call):
            decorator = decorator.func
        if isinstance(decorator, ast.Name):
            names.append(decorator.id)
    return names


class LeaveSchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, role TEXT NOT NULL)")
        self.db.executemany(
            "INSERT INTO users (id, full_name, role) VALUES (?, ?, ?)",
            [(1, "Admin", "admin"), (2, "Intern", "intern"), (3, "Executive", "executive")],
        )
        node = function_node("ensure_extended_schema")
        ddls = []
        for item in ast.walk(node):
            if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == "execute" and item.args:
                try:
                    value = ast.literal_eval(item.args[0])
                except Exception:
                    continue
                if isinstance(value, str) and "CREATE TABLE IF NOT EXISTS leave_requests" in value:
                    ddls.append(value)
        sqlite_ddl = next(sql for sql in ddls if "INTEGER PRIMARY KEY AUTOINCREMENT" in sql)
        self.db.execute(sqlite_ddl)
        self.db.execute("CREATE INDEX idx_leave_requests_requester_dates ON leave_requests(requester_id, start_date, end_date, status)")
        self.db.execute("CREATE INDEX idx_leave_requests_status_dates ON leave_requests(status, start_date, end_date)")

    def tearDown(self):
        self.db.close()

    def test_leave_table_supports_valid_request_and_reviewer_link(self):
        self.db.execute(
            "INSERT INTO leave_requests (requester_id, leave_type, start_date, end_date, day_part, reason, created_at, updated_at) "
            "VALUES (2, 'Casual', '2027-01-10', '2027-01-11', 'Full day', 'Family commitment', 'now', 'now')"
        )
        row = self.db.execute("SELECT * FROM leave_requests").fetchone()
        self.assertEqual(row["status"], "Pending")
        self.db.execute("UPDATE leave_requests SET status='Approved', reviewed_by=1, reviewed_at='now' WHERE id=?", (row["id"],))
        self.assertEqual(self.db.execute("SELECT reviewed_by FROM leave_requests WHERE id=?", (row["id"],)).fetchone()[0], 1)

    def test_database_rejects_invalid_leave_type_and_status(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "INSERT INTO leave_requests (requester_id, leave_type, start_date, end_date, reason, created_at, updated_at) "
                "VALUES (2, 'Unapproved Type', '2027-01-10', '2027-01-10', 'Reason long enough', 'now', 'now')"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "INSERT INTO leave_requests (requester_id, leave_type, start_date, end_date, status, reason, created_at, updated_at) "
                "VALUES (2, 'Casual', '2027-01-10', '2027-01-10', 'Accepted', 'Reason long enough', 'now', 'now')"
            )

    def test_leave_request_requires_existing_user(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "INSERT INTO leave_requests (requester_id, leave_type, start_date, end_date, reason, created_at, updated_at) "
                "VALUES (999, 'Casual', '2027-01-10', '2027-01-10', 'Reason long enough', 'now', 'now')"
            )

    def test_legacy_sqlite_role_upgrade_preserves_leave_foreign_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy.db"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE startups (id INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL, password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin','intern')), active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
                CREATE TABLE leave_requests (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, start_date TEXT NOT NULL);
                INSERT INTO users(id, username, full_name, password_hash, role, active, created_at)
                    VALUES (2, 'intern', 'Intern', 'hash', 'intern', 1, 'now');
                INSERT INTO leave_requests(id, requester_id, start_date) VALUES (5, 2, '2027-01-01');
            """)
            db.commit()
            db.close()
            self.assertTrue(ensure_sqlite_founder_schema(path))
            verify = sqlite3.connect(path)
            self.assertEqual(verify.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(verify.execute("SELECT requester_id FROM leave_requests WHERE id=5").fetchone()[0], 2)
            verify.close()


class LeavePermissionTests(unittest.TestCase):
    def test_request_and_review_routes_have_role_guards(self):
        self.assertIn("intern_required", decorator_names(function_node("leave_page")))
        self.assertIn("intern_required", decorator_names(function_node("cancel_leave_request")))
        self.assertIn("admin_or_executive_required", decorator_names(function_node("admin_leave_requests")))
        self.assertIn("admin_or_executive_required", decorator_names(function_node("decide_leave_request")))

    def test_executives_are_limited_to_intern_requests_and_cannot_self_approve(self):
        source = ast.get_source_segment(APP_TEXT, function_node("decide_leave_request"))
        self.assertIn('leave["requester_id"] == g.user["id"]', source)
        self.assertIn('g.user["role"] == "executive" and leave["requester_role"] != "intern"', source)

    def test_requester_views_are_scoped_to_the_logged_in_user(self):
        source = ast.get_source_segment(APP_TEXT, function_node("leave_page"))
        self.assertIn('WHERE lr.requester_id=?', source)
        self.assertIn('g.user["id"]', source)

    def test_backup_and_cloud_migration_include_leave_records(self):
        self.assertIn('"leave_requests"', APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")])
        migrate_text = (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8")
        self.assertIn('"users", "intern_profiles", "staff_identity_documents", "leave_requests"', migrate_text)
        self.assertTrue((ROOT / "migrations" / "20261221_add_leave_management.sql").is_file())

    def test_calendar_duration_helper_counts_half_days(self):
        node = function_node("leave_duration_days")
        module = ast.Module(body=[node], type_ignores=[])
        namespace = {"date": __import__("datetime").date}
        exec(compile(module, str(APP_PATH), "exec"), namespace)
        duration = namespace["leave_duration_days"]
        self.assertEqual(duration("2027-02-01", "2027-02-03"), 3.0)
        self.assertEqual(duration("2027-02-01", "2027-02-01", "First half"), 0.5)
        self.assertEqual(duration("2027-01-30", "2027-02-02", "Full day", "2027-02-01", "2027-02-28"), 2.0)

    def test_templates_compile(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for name in ("base.html", "leave.html", "admin_leave_requests.html", "intern_dashboard.html", "admin_dashboard.html", "admin_attendance.html"):
            env.get_template(name)


if __name__ == "__main__":
    unittest.main()
