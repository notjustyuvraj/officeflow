"""Regression tests for Admin-only permanent Intern/Executive deletion."""
from pathlib import Path
import unittest
import sqlite3
import tempfile
from contextlib import contextmanager
from types import SimpleNamespace
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")


def block(name: str, next_marker: str) -> str:
    start = APP.index(f"def {name}(")
    end = APP.index(next_marker, start)
    return APP[start:end]


class PermanentStaffDeletionTests(unittest.TestCase):
    def test_shared_delete_helper_reauthenticates_and_checks_exact_username(self):
        helper = block("permanently_delete_staff_account", '@app.route("/admin/interns"')
        self.assertIn("check_password_hash", helper)
        self.assertIn("hmac.compare_digest", helper)
        self.assertIn("confirm_username", helper)
        self.assertIn("admin_password", helper)
        self.assertIn("expected_role not in {\"intern\", \"executive\"}", helper)

    def test_shared_delete_helper_blocks_outstanding_inventory(self):
        helper = block("permanently_delete_staff_account", '@app.route("/admin/interns"')
        self.assertIn("inventory_assignments", helper)
        self.assertIn("returned_quantity < quantity", helper)
        self.assertIn("Return the issued items before permanently deleting", helper)

    def test_staff_deletion_removes_personal_data_but_preserves_shared_records(self):
        helper = block("permanently_delete_staff_account", '@app.route("/admin/interns"')
        for table in ("attendance", "reports", "leave_requests", "tasks", "users"):
            self.assertIn(f"DELETE FROM {table}", helper)
        for sql in (
            "UPDATE meetings SET created_by=NULL",
            "UPDATE startups SET created_by=NULL",
            "UPDATE tasks SET created_by=NULL",
            "UPDATE support_ticket_events SET old_assigned_to=NULL",
            "UPDATE support_ticket_events SET new_assigned_to=NULL",
        ):
            self.assertIn(sql, helper)
        self.assertIn("staff_identity_documents", helper)
        self.assertIn("storage_delete(stored_path)", helper)
        self.assertIn("staff_account_permanently_deleted", helper)
        self.assertNotIn("DELETE FROM startups", helper)
        self.assertNotIn("DELETE FROM meetings", helper)

    def test_intern_and_executive_endpoints_are_admin_only_post_routes(self):
        for role in ("intern", "executive"):
            route = f'@app.post("/admin/{role}s/<int:user_id>/delete")\n@admin_required\ndef delete_{role}_permanently'
            self.assertIn(route, APP)
            self.assertIn(f'permanently_delete_staff_account(user_id, "{role}")', APP)

    def test_templates_require_csrf_username_and_admin_password(self):
        for filename, endpoint in (("interns.html", "delete_intern_permanently"),
                                    ("executives.html", "delete_executive_permanently")):
            template = (ROOT / "templates" / filename).read_text(encoding="utf-8")
            self.assertIn(endpoint, template)
            self.assertIn('name="csrf_token"', template)
            self.assertIn('name="confirm_username"', template)
            self.assertIn('name="admin_password"', template)
            self.assertIn("Delete permanently", template)
            self.assertIn("This cannot be undone", template)


    def test_delete_helper_sqlite_execution_is_scoped_and_requires_inventory_return(self):
        import ast
        import hmac

        tree = ast.parse(APP)
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "permanently_delete_staff_account")
        namespace = {}
        uploads = Path(tempfile.mkdtemp(prefix="nfed-staff-delete-test-"))
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript("""
            CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, full_name TEXT, role TEXT, profile_photo TEXT DEFAULT '', password_hash TEXT, active INTEGER DEFAULT 1);
            CREATE TABLE inventory_assignments (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, quantity INTEGER NOT NULL, returned_quantity INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE meetings (id INTEGER PRIMARY KEY, created_by INTEGER REFERENCES users(id));
            CREATE TABLE startups (id INTEGER PRIMARY KEY, created_by INTEGER REFERENCES users(id));
            CREATE TABLE tasks (id INTEGER PRIMARY KEY, assignee_id INTEGER NOT NULL REFERENCES users(id), created_by INTEGER REFERENCES users(id));
            CREATE TABLE support_ticket_events (id INTEGER PRIMARY KEY, old_assigned_to INTEGER, new_assigned_to INTEGER);
            CREATE TABLE staff_identity_documents (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, stored_name TEXT);
            CREATE TABLE reports (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), stored_name TEXT);
            CREATE TABLE leave_requests (id INTEGER PRIMARY KEY, requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, attachment_path TEXT);
            CREATE TABLE attendance (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
            CREATE TABLE intern_profiles (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE);
            CREATE TABLE audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, actor_role TEXT, action TEXT, entity_type TEXT, entity_id TEXT, details TEXT, ip_address TEXT, created_at TEXT);
            INSERT INTO users VALUES (1,'admin','Admin','admin','', 'correct-hash',1);
            INSERT INTO users VALUES (2,'intern.one','Intern One','intern','profiles/profile.png','intern-hash',1);
            INSERT INTO users VALUES (3,'other','Other','intern','', 'other-hash',1);
            INSERT INTO users VALUES (4,'exec.one','Executive One','executive','', 'executive-hash',1);
            INSERT INTO inventory_assignments VALUES (1,2,1,0);
            INSERT INTO meetings VALUES (10,2);
            INSERT INTO startups VALUES (10,2);
            INSERT INTO tasks VALUES (20,2,1);
            INSERT INTO tasks VALUES (21,3,2);
            INSERT INTO support_ticket_events VALUES (1,2,2);
            INSERT INTO staff_identity_documents VALUES (2,'staff_identity/2/doc.enc');
            INSERT INTO reports VALUES (1,2,'reports/report.pdf');
            INSERT INTO leave_requests VALUES (1,2,'leave_requests/leave.pdf');
            INSERT INTO attendance VALUES (1,2);
            INSERT INTO intern_profiles VALUES (2);
        """)
        for filename in ("profile.png", "doc.enc", "report.pdf", "leave.pdf"):
            (uploads / filename).write_bytes(b"test")

        @contextmanager
        def db_session():
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise

        class Request:
            form = {"confirm_username": "intern.one", "admin_password": "correct"}

        namespace.update({
            "request": Request(),
            "g": SimpleNamespace(user={"id": 1}),
            "db_session": db_session,
            "check_password_hash": lambda stored, supplied: stored == f"{supplied}-hash",
            "hmac": hmac,
            "abort": lambda code: (_ for _ in ()).throw(LookupError(code)),
            "storage_delete": lambda stored: (uploads / Path(stored).name).unlink(missing_ok=True),
            "app": SimpleNamespace(logger=SimpleNamespace(exception=lambda *a, **k: None)),
            "write_audit": lambda *a, **k: None,
            "insert_audit": lambda db, action, entity_type, entity_id, details, actor_id, actor_role: db.execute(
                "INSERT INTO audit_logs(actor_user_id,actor_role,action,entity_type,entity_id,details,ip_address,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (actor_id, actor_role, action, entity_type, str(entity_id), __import__('json').dumps(details), '', '2026-12-28'),
            ),
        })
        exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), namespace)
        delete_staff = namespace["permanently_delete_staff_account"]

        blocked = delete_staff(2, "intern")
        self.assertFalse(blocked[0])
        self.assertIsNotNone(connection.execute("SELECT id FROM users WHERE id=2").fetchone())
        self.assertIsNotNone(connection.execute("SELECT id FROM tasks WHERE id=20").fetchone())

        connection.execute("UPDATE inventory_assignments SET returned_quantity=1 WHERE user_id=2")
        Request.form = {"confirm_username": "intern.one", "admin_password": "wrong"}
        wrong_password = delete_staff(2, "intern")
        self.assertFalse(wrong_password[0])
        self.assertIsNotNone(connection.execute("SELECT id FROM users WHERE id=2").fetchone())

        Request.form = {"confirm_username": "not-intern", "admin_password": "correct"}
        wrong_username = delete_staff(2, "intern")
        self.assertFalse(wrong_username[0])
        self.assertIsNotNone(connection.execute("SELECT id FROM users WHERE id=2").fetchone())

        Request.form = {"confirm_username": "intern.one", "admin_password": "correct"}
        deleted = delete_staff(2, "intern")
        self.assertTrue(deleted[0])
        self.assertIsNone(connection.execute("SELECT id FROM users WHERE id=2").fetchone())
        self.assertIsNotNone(connection.execute("SELECT id FROM users WHERE id=3").fetchone())
        self.assertIsNone(connection.execute("SELECT id FROM tasks WHERE id=20").fetchone())
        kept_task = connection.execute("SELECT assignee_id,created_by FROM tasks WHERE id=21").fetchone()
        self.assertEqual(tuple(kept_task), (3, None))
        self.assertIsNone(connection.execute("SELECT id FROM attendance WHERE user_id=2").fetchone())
        self.assertIsNone(connection.execute("SELECT id FROM reports WHERE user_id=2").fetchone())
        self.assertIsNone(connection.execute("SELECT id FROM leave_requests WHERE requester_id=2").fetchone())
        self.assertEqual(connection.execute("SELECT created_by FROM meetings WHERE id=10").fetchone()[0], None)
        self.assertEqual(connection.execute("SELECT created_by FROM startups WHERE id=10").fetchone()[0], None)
        self.assertEqual(tuple(connection.execute("SELECT old_assigned_to,new_assigned_to FROM support_ticket_events WHERE id=1").fetchone()), (None, None))
        self.assertTrue(all(not (uploads / filename).exists() for filename in ("profile.png", "doc.enc", "report.pdf", "leave.pdf")))
        self.assertIsNotNone(connection.execute("SELECT id FROM audit_logs WHERE action='staff_account_permanently_deleted'").fetchone())

        Request.form = {"confirm_username": "exec.one", "admin_password": "correct"}
        executive_deleted = delete_staff(4, "executive")
        self.assertTrue(executive_deleted[0])
        self.assertIsNone(connection.execute("SELECT id FROM users WHERE id=4").fetchone())
        connection.close()

    def test_all_templates_parse_and_css_copies_match(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for path in (ROOT / "templates").glob("*.html"):
            with self.subTest(template=path.name):
                env.get_template(path.name)
        self.assertEqual((ROOT / "static/style.css").read_text(encoding="utf-8"),
                         (ROOT / "public/static/style.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
