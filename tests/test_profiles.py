"""Regression tests for OfficeFlow profiles, avatars and teammate directory."""
import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from jinja2 import Environment, FileSystemLoader
from officeflow_security import ensure_sqlite_founder_schema

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")


def env_for_templates():
    env = Environment(loader=FileSystemLoader(str(ROOT / "templates")), autoescape=True)
    env.globals.update(
        url_for=lambda endpoint, **values: "/" + endpoint + ("/" + str(values.get("user_id")) if "user_id" in values else ""),
        csrf_token=lambda: "test-token",
        get_flashed_messages=lambda with_categories=False: [],
    )
    return env


class ProfileSchemaTests(unittest.TestCase):
    def test_existing_users_table_gets_profile_columns_and_joining_date(self):
        tree = ast.parse(APP_TEXT)
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "ensure_user_profile_schema")
        namespace = {"DATABASE_URL": ""}
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(APP_PATH), "exec"), namespace)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "officeflow.db"
            connection = sqlite3.connect(path)
            connection.row_factory = sqlite3.Row
            connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT, created_at TEXT)")
            connection.execute("INSERT INTO users VALUES (1, 'Legacy User', '2025-08-01 09:00:00')")
            namespace["ensure_user_profile_schema"](connection)
            namespace["ensure_user_profile_schema"](connection)
            columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            self.assertTrue({"email", "phone", "address", "designation", "joining_date", "profile_photo"}.issubset(columns))
            user = connection.execute("SELECT * FROM users WHERE id=1").fetchone()
            self.assertEqual(user["joining_date"], "2025-08-01")
            self.assertEqual(user["profile_photo"], "")
            connection.close()

    def test_role_rebuild_preserves_existing_profile_fields_and_photo_path(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy-officeflow.db"
            db = sqlite3.connect(path)
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript("""
                CREATE TABLE startups (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL, password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin','intern')),
                    active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
                    startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL,
                    email TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
                    address TEXT NOT NULL DEFAULT '', designation TEXT NOT NULL DEFAULT '',
                    joining_date TEXT NOT NULL DEFAULT '', profile_photo TEXT NOT NULL DEFAULT ''
                );
                INSERT INTO users (id,username,full_name,password_hash,role,active,created_at,email,phone,designation,joining_date,profile_photo)
                VALUES (1,'staff','Profile Staff','hash','intern',1,'2025-01-01 09:00:00','staff@example.com','9876543210','Intern','2025-01-01','profile-staff.webp');
            """)
            db.commit(); db.close()
            self.assertTrue(ensure_sqlite_founder_schema(path))
            check = sqlite3.connect(path)
            row = check.execute("SELECT email, phone, designation, joining_date, profile_photo FROM users WHERE id=1").fetchone()
            self.assertEqual(row, ("staff@example.com", "9876543210", "Intern", "2025-01-01", "profile-staff.webp"))
            check.close()

    def test_profile_columns_are_in_fresh_sqlite_and_postgres_schemas(self):
        for schema_name in ("SQLITE_SCHEMA", "POSTGRES_SCHEMA"):
            tree = ast.parse(APP_TEXT)
            node = next(n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == schema_name for t in n.targets))
            schema = ast.literal_eval(node.value)
            for column in ("email", "phone", "address", "designation", "joining_date", "profile_photo"):
                self.assertIn(column, schema)


class ProfileRouteAndTemplateTests(unittest.TestCase):
    def test_profile_and_photo_routes_require_login(self):
        for function_name in ("my_profile", "profile_photo"):
            pos = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, pos - 180):pos]
            self.assertIn("@login_required", decorators)
        self.assertIn("SELECT id, username, full_name, role, active, startup_id, email, phone, address, designation, joining_date, profile_photo, session_version, totp_secret, totp_enabled, ", APP_TEXT)
        self.assertIn("AS unread_notification_count", APP_TEXT)
        self.assertIn("FROM users WHERE id = ?", APP_TEXT)

    def test_teammates_directory_is_limited_to_admin_executive_intern(self):
        pos = APP_TEXT.index("def teammates_page(")
        decorators = APP_TEXT[max(0, pos - 160):pos]
        source = APP_TEXT[pos:APP_TEXT.index("@app.route(\"/change-password\"", pos)]
        self.assertIn("@login_required", decorators)
        self.assertIn('{"admin", "executive", "intern"}', source)
        self.assertIn("role IN ('admin','executive','intern')", source)
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("url_for('teammates_page')", base)
        founder_branch = base[base.index("{% elif g.user.role == 'founder' %}"):base.index("{% else %}", base.index("{% elif g.user.role == 'founder' %}"))]
        self.assertNotIn("teammates_page", founder_branch)
        self.assertNotIn("teammates_page", base[base.index("{% else %}", base.index("{% elif g.user.role == 'founder' %}")):base.index("{% endif %}", base.index("{% elif g.user.role == 'founder' %}"))])

    def test_shared_profile_photo_is_used_in_topbar_and_sidebar(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("class=\"profile-avatar profile-avatar-image\"", base)
        self.assertIn("class=\"sidebar-user-card\"", base)
        self.assertGreaterEqual(base.count("url_for('profile_photo', user_id=g.user.id)"), 2)
        self.assertIn("url_for('my_profile')", base)

    def test_meeting_attendee_query_and_template_include_profile_photos(self):
        self.assertIn("u.profile_photo", APP_TEXT[APP_TEXT.index("def meeting_people("):APP_TEXT.index("def meeting_task_rows(")])
        meeting = (ROOT / "templates" / "meeting_detail.html").read_text(encoding="utf-8")
        self.assertIn("attendee.profile_photo", meeting)
        self.assertIn("url_for('profile_photo', user_id=attendee.user_id)", meeting)


    def test_profile_avatar_renders_in_header_and_sidebar_for_existing_photo(self):
        env = env_for_templates()
        user = SimpleNamespace(id=12, role="executive", full_name="Profile Tester", profile_photo="profiles/profile-12.webp")
        html = env.get_template("base.html").render(g=SimpleNamespace(user=user))
        self.assertGreaterEqual(html.count('/profile_photo/12'), 2)
        self.assertIn('alt="Profile Tester profile photo"', html)
        self.assertIn('class="sidebar-user-card"', html)

    def test_teammates_template_does_not_show_department_or_extra_sections(self):
        env = env_for_templates()
        person = SimpleNamespace(id=12, profile_photo="", full_name="Profile Tester", role="intern", email="tester@example.com", phone="+919876543210")
        html = env.get_template("teammates.html").render(g=SimpleNamespace(user=SimpleNamespace(role="intern")), teammates=[person], search="")
        self.assertIn("Profile Tester", html)
        self.assertIn("tester@example.com", html)
        self.assertIn("+919876543210", html)
        for excluded in ("Department", "About Me", "My Documents", "Joining date", "Designation"):
            self.assertNotIn(excluded, html)

    def test_profile_and_teammate_templates_have_only_agreed_sections(self):
        env = env_for_templates()
        profile = env.get_template("my_profile.html").render(
            g=SimpleNamespace(user=SimpleNamespace(role="intern", full_name="Sample User", id=7, profile_photo="")),
            profile=SimpleNamespace(id=7, profile_photo="", full_name="Sample User", designation="Intern", role="intern", email="", phone="", address="", created_at="2025-01-01 09:00:00"),
            joining_date="2025-01-01",
        )
        self.assertIn("Personal information", profile)
        self.assertIn("Account &amp; Security", (ROOT / "templates" / "base.html").read_text(encoding="utf-8"))
        self.assertNotIn("About Me", profile)
        self.assertNotIn("My Documents", profile)
        self.assertNotIn("Department", profile)
        teammate_template = env.get_template("teammates.html")
        person = SimpleNamespace(id=7, profile_photo="", full_name="Sample User", role="intern", email="sample@example.com", phone="+919876543210")
        html = teammate_template.render(g=SimpleNamespace(user=SimpleNamespace(role="intern")), teammates=[person], search="")
        for value in ("Sample User", "sample@example.com", "+919876543210"):
            self.assertIn(value, html)
        self.assertNotIn("Department", html)
        self.assertNotIn("About Me", html)
        self.assertNotIn("My Documents", html)
        self.assertNotIn("Joining date", html)
        self.assertNotIn("Designation", html)

    def test_profile_photos_are_validated_and_included_in_backup_and_cloud_migration(self):
        for marker in ("PROFILE_PHOTO_MAX_BYTES = 2 * 1024 * 1024", '".jpg"', '".png"', '".webp"', "signature_check(content)"):
            self.assertIn(marker, APP_TEXT)
        self.assertIn('files/profile-{user[\'id\']}{ext}', APP_TEXT)
        self.assertIn('key = f"profiles/{Path(row[\'profile_photo\']).name}"', (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8"))

    def test_all_templates_parse(self):
        env = env_for_templates()
        for template in (ROOT / "templates").glob("*.html"):
            env.get_template(template.name)


if __name__ == "__main__":
    unittest.main()
