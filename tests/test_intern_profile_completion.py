"""Tests for intern academic profile completion and privacy-preserving identity review."""
import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TREE = ast.parse(APP_TEXT)


def function_node(name):
    return next(node for node in TREE.body if isinstance(node, ast.FunctionDef) and node.name == name)


def source_of(name):
    node = function_node(name)
    return ast.get_source_segment(APP_TEXT, node)


def decorator_names(node):
    found = []
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call):
            decorator = decorator.func
        if isinstance(decorator, ast.Name):
            found.append(decorator.id)
    return found


def test_env():
    env = Environment(loader=FileSystemLoader(str(ROOT / "templates")), autoescape=True)
    env.globals.update(
        url_for=lambda endpoint, **values: "/" + endpoint.replace("_", "-"),
        csrf_token=lambda: "test-token",
        get_flashed_messages=lambda with_categories=False: [],
    )
    return env


class InternProfileSchemaTests(unittest.TestCase):
    def test_sqlite_schema_is_idempotent_and_links_to_user(self):
        node = function_node("ensure_intern_profile_schema")
        namespace = {"DATABASE_URL": "", "now_text": lambda: "2026-12-23 00:00:00"}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(APP_PATH), "exec"), namespace)
        with tempfile.TemporaryDirectory() as temp:
            db = sqlite3.connect(Path(temp) / "test.db")
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT NOT NULL)")
            db.execute("INSERT INTO users VALUES (1, 'intern')")
            namespace["ensure_intern_profile_schema"](db)
            namespace["ensure_intern_profile_schema"](db)
            columns = {row[1] for row in db.execute("PRAGMA table_info(intern_profiles)")}
            expected = {
                "user_id", "class_10_score_type", "class_10_score", "class_12_score_type", "class_12_score",
                "latest_semester", "latest_semester_score_type", "latest_semester_score", "bank_account_holder",
                "bank_name", "bank_account_number_encrypted", "bank_account_last4", "bank_ifsc", "bank_branch",
                "bank_account_type", "bank_details_updated_at", "identity_status", "identity_method",
                "identity_consent_at", "identity_requested_at", "identity_verified_by",
                "identity_verified_at", "identity_admin_note", "profile_completed_at", "created_at", "updated_at",
            }
            self.assertTrue(expected.issubset(columns))
            self.assertNotIn("aadhaar_number", columns)
            self.assertNotIn("aadhaar_file", columns)
            db.execute("INSERT INTO intern_profiles (user_id, created_at, updated_at) VALUES (1, 'now', 'now')")
            self.assertEqual(db.execute("SELECT identity_status FROM intern_profiles WHERE user_id=1").fetchone()[0], "Not Submitted")
            db.close()

    def test_legacy_verified_intern_is_prompted_for_bank_details_without_losing_identity_approval(self):
        node = function_node("ensure_intern_profile_schema")
        namespace = {"DATABASE_URL": "", "now_text": lambda: "2026-12-23 00:00:00"}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(APP_PATH), "exec"), namespace)
        with tempfile.TemporaryDirectory() as temp:
            db = sqlite3.connect(Path(temp) / "legacy.db")
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT NOT NULL)")
            db.execute("INSERT INTO users VALUES (1, 'intern')")
            db.execute("""CREATE TABLE intern_profiles (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                class_10_score_type TEXT NOT NULL DEFAULT '', class_10_score TEXT NOT NULL DEFAULT '',
                class_12_score_type TEXT NOT NULL DEFAULT '', class_12_score TEXT NOT NULL DEFAULT '',
                latest_semester TEXT NOT NULL DEFAULT '', latest_semester_score_type TEXT NOT NULL DEFAULT '',
                latest_semester_score TEXT NOT NULL DEFAULT '', identity_status TEXT NOT NULL DEFAULT 'Not Submitted'
                CHECK(identity_status IN ('Not Submitted','Pending Verification','Verified','Needs Resubmission')),
                identity_method TEXT NOT NULL DEFAULT 'Aadhaar Secure QR (in-person)', identity_consent_at TEXT,
                identity_requested_at TEXT, identity_verified_by INTEGER, identity_verified_at TEXT,
                identity_admin_note TEXT NOT NULL DEFAULT '', profile_completed_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""")
            db.execute("INSERT INTO intern_profiles (user_id, identity_status, profile_completed_at, created_at, updated_at) VALUES (1, 'Verified', 'completed-before-release', 'created', 'updated')")
            namespace["ensure_intern_profile_schema"](db)
            row = db.execute("SELECT identity_status, profile_completed_at, identity_admin_note FROM intern_profiles WHERE user_id=1").fetchone()
            self.assertEqual(row["identity_status"], "Verified")
            self.assertIsNone(row["profile_completed_at"])
            self.assertIn("bank account details", row["identity_admin_note"])
            db.close()

    def test_postgres_and_sqlite_schema_helpers_are_called_during_init(self):
        self.assertIn("ensure_intern_profile_schema(db)", source_of("init_db"))
        self.assertIn("CREATE TABLE IF NOT EXISTS public.intern_profiles", (ROOT / "migrations" / "20261223_intern_academic_profiles.sql").read_text())
        bank_migration = (ROOT / "migrations" / "20261223_intern_bank_details.sql").read_text()
        for column in ("bank_account_number_encrypted", "bank_account_last4", "bank_ifsc", "bank_account_type"):
            self.assertIn(column, bank_migration)
        self.assertIn("profile_completed_at = NULL", bank_migration)
        self.assertNotIn("identity_status = 'Needs Resubmission'", bank_migration)


class InternProfileValidationTests(unittest.TestCase):
    def test_academic_scores_are_validated_by_selected_scale(self):
        node = function_node("_valid_academic_score")
        namespace = {"math": __import__("math")}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(APP_PATH), "exec"), namespace)
        validate = namespace["_valid_academic_score"]
        self.assertEqual(validate("88.50", "Percentage", "Class 10 score"), "88.5")
        self.assertEqual(validate("8.25", "CGPA", "Class 12 score"), "8.25")
        with self.assertRaises(ValueError):
            validate("101", "Percentage", "Class 10 score")
        with self.assertRaises(ValueError):
            validate("10.1", "CGPA", "Latest semester score")
        with self.assertRaises(ValueError):
            validate("NaN", "Percentage", "Class 12 score")

    def test_intern_route_requires_intern_and_server_validates_all_three_academic_scores(self):
        node = function_node("intern_complete_profile")
        self.assertIn("intern_required", decorator_names(node))
        body = source_of("intern_complete_profile")
        for field in ("class_10_score", "class_12_score", "latest_semester_score", "latest_semester"):
            self.assertIn(field, body)
        self.assertIn('g.user["role"] != "intern"', body)

    def test_bank_account_and_ifsc_validation(self):
        namespace = {"re": __import__("re")}
        nodes = [function_node("_valid_intern_bank_account_number"), function_node("_valid_intern_ifsc")]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP_PATH), "exec"), namespace)
        self.assertEqual(namespace["_valid_intern_bank_account_number"](" 1234 5678-9012 "), "123456789012")
        self.assertEqual(namespace["_valid_intern_ifsc"]("sbin0001234"), "SBIN0001234")
        with self.assertRaises(ValueError):
            namespace["_valid_intern_bank_account_number"]("1234ABCD")
        with self.assertRaises(ValueError):
            namespace["_valid_intern_ifsc"]("BADIFSC")

    def test_admin_bank_details_are_admin_only_and_access_is_audited(self):
        node = function_node("admin_intern_bank_details")
        self.assertIn("admin_required", decorator_names(node))
        body = source_of("admin_intern_bank_details")
        self.assertIn("decrypt_startup_identifier", body)
        self.assertIn("insert_audit", body)
        self.assertIn('"intern_bank_details_viewed"', body)
        action = source_of("admin_intern_verification_action")
        self.assertIn('profile["bank_account_number_encrypted"]', action)
        self.assertIn('profile["bank_ifsc"]', action)

    def test_admin_identity_review_is_admin_only_and_requires_confirmation(self):
        self.assertIn("admin_required", decorator_names(function_node("admin_intern_verifications")))
        self.assertIn("admin_required", decorator_names(function_node("admin_intern_verification_action")))
        action = source_of("admin_intern_verification_action")
        self.assertIn("confirm_offline_check", action)
        self.assertIn("aadhaar_copy_retained", action)
        self.assertIn("Needs Resubmission", action)

    def test_incomplete_intern_profile_is_gated_until_admin_approval(self):
        gate = source_of("enforce_intern_profile_completion")
        self.assertIn('user["role"] != "intern"', gate)
        self.assertIn('user["intern_profile_completed_at"]', gate)
        self.assertIn('url_for("intern_complete_profile")', gate)
        self.assertIn('"profile_photo"', gate)

    def test_no_aadhaar_card_upload_or_number_storage_is_implemented(self):
        schema = source_of("ensure_intern_profile_schema")
        route = source_of("intern_complete_profile")
        self.assertNotIn("aadhaar_number", schema)
        self.assertNotIn("aadhaar_file", schema)
        self.assertNotIn("request.files", route)
        self.assertIn("Aadhaar Secure QR (in-person)", schema)
        self.assertIn("identity_consent", route)

    def test_profile_records_are_backed_up_and_migrated(self):
        self.assertIn('"intern_profiles"', APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")])
        self.assertIn('"bank_account_number_encrypted"', APP_TEXT[APP_TEXT.index('"intern_profiles": ['):APP_TEXT.index('"leave_requests": [')])
        migrate = (ROOT / "migrate_to_cloud.py").read_text()
        self.assertIn('"users", "intern_profiles"', migrate)
        self.assertIn('table == "intern_profiles"', migrate)


class InternProfileTemplateTests(unittest.TestCase):
    def test_intern_completion_template_has_required_academic_fields_and_privacy_notice(self):
        template = (ROOT / "templates" / "intern_profile_completion.html").read_text()
        for field in ("class_10_score", "class_12_score", "latest_semester", "latest_semester_score"):
            self.assertIn(f'name="{field}"', template)
        self.assertIn("Do not upload your Aadhaar card here", template)
        self.assertIn("Aadhaar Secure QR", template)
        self.assertIn("identity_consent", template)
        for field in ("bank_account_holder", "bank_name", "bank_account_number", "bank_account_number_confirm", "bank_ifsc", "bank_account_type"):
            self.assertIn(f'name="{field}"', template)
        self.assertIn("encrypts the bank account number at rest", template)
        self.assertIn("Leave the account-number fields blank to keep it", template)
        self.assertNotIn('value="{{ profile.bank_account_number', template)

    def test_admin_page_does_not_render_aadhaar_identifiers_or_documents(self):
        template = (ROOT / "templates" / "intern_verifications.html").read_text()
        self.assertIn("Approve identity verification", template)
        self.assertIn("View full bank details (Admin only)", template)
        self.assertIn("admin_intern_bank_details", template)
        self.assertIn("confirm_offline_check", template)
        self.assertNotIn("aadhaar_number", template)
        self.assertNotIn('type="file"', template)

    def test_templates_parse_and_navigation_links_are_present(self):
        env = test_env()
        env.get_template("intern_profile_completion.html")
        env.get_template("intern_verifications.html")
        env.get_template("intern_bank_details.html")
        base = (ROOT / "templates" / "base.html").read_text()
        self.assertIn("admin_intern_verifications", base)
        self.assertIn("intern_complete_profile", base)
        interns = (ROOT / "templates" / "interns.html").read_text()
        self.assertIn("intern.identity_status", interns)


if __name__ == "__main__":
    unittest.main()
