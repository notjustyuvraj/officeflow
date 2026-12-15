"""Dependency-free checks for the OfficeFlow inventory schema and permissions wiring."""
import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from officeflow_security import ensure_sqlite_founder_schema

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")


def source_constant(name: str) -> str:
    tree = ast.parse(APP_TEXT)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            value = ast.literal_eval(node.value)
            if isinstance(value, str):
                return value
    raise AssertionError(f"Could not find string constant {name}")


class InventorySchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, role TEXT NOT NULL)")
        self.db.executemany(
            "INSERT INTO users (id, full_name, role) VALUES (?, ?, ?)",
            [(1, "Admin User", "admin"), (2, "Intern User", "intern"), (3, "Executive User", "executive")],
        )
        self.db.executescript(source_constant("SQLITE_INVENTORY_TABLES"))

    def tearDown(self):
        self.db.close()

    def test_schema_creates_three_inventory_tables(self):
        names = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"inventory_items", "inventory_requests", "inventory_assignments"}.issubset(names))

    def test_issue_and_return_update_available_stock(self):
        self.db.execute("INSERT INTO inventory_items (name, category, total_quantity, available_quantity, created_at, updated_at) VALUES ('Laptop', 'IT', 5, 5, 'now', 'now')")
        item_id = self.db.execute("SELECT id FROM inventory_items").fetchone()["id"]
        self.db.execute("INSERT INTO inventory_requests (item_id, requester_id, quantity, reason, created_at, updated_at) VALUES (?, 2, 2, 'Work use', 'now', 'now')", (item_id,))
        request_id = self.db.execute("SELECT id FROM inventory_requests").fetchone()["id"]
        self.db.execute("UPDATE inventory_items SET available_quantity=available_quantity-2 WHERE id=? AND available_quantity>=2", (item_id,))
        self.db.execute("INSERT INTO inventory_assignments (item_id, user_id, request_id, quantity, returned_quantity, assigned_by, assigned_at) VALUES (?, 2, ?, 2, 0, 3, 'now')", (item_id, request_id))
        self.assertEqual(self.db.execute("SELECT available_quantity FROM inventory_items WHERE id=?", (item_id,)).fetchone()[0], 3)
        assignment_id = self.db.execute("SELECT id FROM inventory_assignments").fetchone()[0]
        self.db.execute("UPDATE inventory_assignments SET returned_quantity=2, returned_at='later' WHERE id=?", (assignment_id,))
        self.db.execute("UPDATE inventory_items SET available_quantity=available_quantity+2 WHERE id=?", (item_id,))
        self.assertEqual(self.db.execute("SELECT available_quantity FROM inventory_items WHERE id=?", (item_id,)).fetchone()[0], 5)


    def test_inventory_foreign_keys_survive_legacy_users_role_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            database_path = Path(folder) / "officeflow.db"
            db = sqlite3.connect(database_path)
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript("""
                CREATE TABLE startups (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL, password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin','intern')),
                    active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
                );
                INSERT INTO startups (id, name) VALUES (1, 'Legacy Startup');
                INSERT INTO users (id, username, full_name, password_hash, role, active, created_at)
                    VALUES (1, 'intern-one', 'Intern One', 'hash', 'intern', 1, 'now');
            """)
            db.executescript(source_constant("SQLITE_INVENTORY_TABLES"))
            db.execute("INSERT INTO inventory_items (id, name, total_quantity, available_quantity, created_at, updated_at) VALUES (1, 'Laptop', 2, 1, 'now', 'now')")
            db.execute("INSERT INTO inventory_requests (id, item_id, requester_id, quantity, status, created_at, updated_at) VALUES (1, 1, 1, 1, 'Issued', 'now', 'now')")
            db.execute("INSERT INTO inventory_assignments (id, item_id, user_id, request_id, quantity, returned_quantity, assigned_at) VALUES (1, 1, 1, 1, 1, 0, 'now')")
            db.commit()
            db.close()

            changed = ensure_sqlite_founder_schema(database_path)
            self.assertTrue(changed)
            verify = sqlite3.connect(database_path)
            verify.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(verify.execute("SELECT username, role FROM users WHERE id=1").fetchone(), ("intern-one", "intern"))
            self.assertEqual(verify.execute("SELECT COUNT(*) FROM inventory_requests WHERE requester_id=1").fetchone()[0], 1)
            self.assertEqual(verify.execute("SELECT COUNT(*) FROM inventory_assignments WHERE user_id=1").fetchone()[0], 1)
            self.assertEqual(verify.execute("PRAGMA foreign_key_check").fetchall(), [])
            verify.execute("INSERT INTO users (username, full_name, password_hash, role, created_at) VALUES ('exec-one','Exec One','hash','executive','now')")
            verify.commit()
            verify.close()

    def test_database_rejects_invalid_stock_counts(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_items (name, total_quantity, available_quantity, created_at, updated_at) VALUES ('Invalid', 2, 3, 'now', 'now')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_items (name, total_quantity, available_quantity, created_at, updated_at) VALUES ('Invalid', -1, 0, 'now', 'now')")

    def test_assignment_requires_a_real_user_and_item(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_assignments (item_id, user_id, quantity, assigned_at) VALUES (999, 999, 1, 'now')")


class InventoryWiringTests(unittest.TestCase):
    def test_manager_routes_are_restricted_to_admin_and_executive(self):
        self.assertIn('if g.user["role"] not in {"admin", "executive"}:', APP_TEXT)
        for function_name in ("inventory_save_item", "inventory_archive_item", "inventory_issue_request", "inventory_reject_request", "inventory_assign_item", "inventory_return_assignment"):
            position = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, position - 180):position]
            self.assertIn("@inventory_manager_required", decorators, function_name)

    def test_other_roles_can_submit_requests_but_only_manage_own_records(self):
        position = APP_TEXT.index("def inventory_request_item(")
        decorators = APP_TEXT[max(0, position - 120):position]
        self.assertIn("@inventory_access_required", decorators)
        self.assertIn('"admin", "executive", "intern"', APP_TEXT[APP_TEXT.index("def inventory_access_required"):APP_TEXT.index("def intern_required")])
        self.assertIn("@login_required", APP_TEXT[APP_TEXT.index("def inventory_access_required"):APP_TEXT.index("def intern_required")])
        self.assertIn("WHERE r.requester_id=?", APP_TEXT)
        self.assertIn("WHERE a.user_id=?", APP_TEXT)

    def test_backup_and_cloud_migration_include_inventory_tables(self):
        for table in ("inventory_items", "inventory_requests", "inventory_assignments"):
            self.assertIn(f'"{table}"', APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")])
            self.assertIn(f'"{table}"', (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8"))

    def test_sidebar_shows_inventory_only_for_admin_executive_and_intern(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("url_for('inventory_page')", base)
        self.assertIn("Request items", base)
        self.assertIn("Inventory", base)

        founder_start = base.index("{% elif g.user.role == 'founder' %}")
        mentor_start = base.index("{% else %}", founder_start)
        founder_nav = base[founder_start:mentor_start]
        mentor_end = base.index("{% endif %}", mentor_start)
        mentor_nav = base[mentor_start:mentor_end]
        self.assertNotIn("inventory_page", founder_nav)
        self.assertNotIn("inventory_page", mentor_nav)

    def test_inventory_page_and_request_routes_exclude_founders_and_mentors(self):
        self.assertIn('if g.user["role"] not in {"admin", "executive", "intern"}:', APP_TEXT)
        for function_name in ("inventory_page", "inventory_request_item"):
            position = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, position - 180):position]
            self.assertIn("@inventory_access_required", decorators, function_name)

    def test_inventory_managers_remain_admin_and_executive_only(self):
        self.assertIn('if g.user["role"] not in {"admin", "executive"}:', APP_TEXT)
        for function_name in ("inventory_save_item", "inventory_archive_item", "inventory_issue_request", "inventory_reject_request", "inventory_assign_item", "inventory_return_assignment"):
            position = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, position - 180):position]
            self.assertIn("@inventory_manager_required", decorators, function_name)

    def test_inventory_template_parses(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        env.get_template("inventory.html")

    def test_all_templates_parse(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for path in (ROOT / "templates").glob("*.html"):
            env.get_template(path.name)


if __name__ == "__main__":
    unittest.main()
