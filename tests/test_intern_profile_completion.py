"""Tests for staff identity-document uploads and intern academic profile completion."""
from __future__ import annotations

import ast
import base64
import hashlib
import math
import re
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace

from cryptography.fernet import Fernet
from jinja2 import Environment, FileSystemLoader

def secure_filename(value):
    """Small test-only equivalent for safe upload-name handling."""
    import re as _re
    from pathlib import Path as _Path
    return _re.sub(r"[^A-Za-z0-9_.-]", "_", _Path(value or "").name)

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TREE = ast.parse(APP_TEXT)


def function_node(name):
    return next(node for node in TREE.body if isinstance(node, ast.FunctionDef) and node.name == name)


def source_of(name):
    return ast.get_source_segment(APP_TEXT, function_node(name)) or ""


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
    def test_sqlite_schema_is_idempotent_and_creates_private_staff_document_table(self):
        node = function_node("ensure_intern_profile_schema")
        namespace = {"DATABASE_URL": "", "now_text": lambda: "2026-12-23 00:00:00"}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(APP_PATH), "exec"), namespace)
        with tempfile.TemporaryDirectory() as temp:
            db = sqlite3.connect(Path(temp) / "test.db")
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT NOT NULL)")
            db.execute("INSERT INTO users VALUES (1, 'intern')")
            db.execute("INSERT INTO users VALUES (2, 'executive')")
            namespace["ensure_intern_profile_schema"](db)
            namespace["ensure_intern_profile_schema"](db)
            columns = {row[1] for row in db.execute("PRAGMA table_info(intern_profiles)")}
            self.assertTrue({
                "user_id", "class_10_score_type", "class_10_score", "class_12_score_type", "class_12_score",
                "latest_semester", "latest_semester_score_type", "latest_semester_score", "bank_account_holder",
                "bank_name", "bank_account_number_encrypted", "bank_account_last4", "bank_ifsc", "bank_branch",
                "bank_account_type", "bank_details_updated_at", "profile_completed_at", "created_at", "updated_at",
            }.issubset(columns))
            doc_columns = {row[1] for row in db.execute("PRAGMA table_info(staff_identity_documents)")}
            self.assertTrue({"user_id", "document_type", "upload_name", "stored_name", "content_type", "consent_at", "uploaded_at", "updated_at"}.issubset(doc_columns))
            db.execute("INSERT INTO staff_identity_documents (user_id, document_type, stored_name, content_type, consent_at, uploaded_at, updated_at) VALUES (2, 'masked_aadhaar', 'staff_identity/2/file.enc', 'application/pdf', 'now', 'now', 'now')")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO staff_identity_documents (user_id, document_type, stored_name, content_type, consent_at, uploaded_at, updated_at) VALUES (2, 'invalid', 'bad', 'application/pdf', 'now', 'now', 'now')")
            db.close()

    def test_legacy_completed_intern_is_reopened_for_document_upload_not_manual_approval(self):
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
                identity_requested_at TEXT, identity_verified_by INTEGER, identity_verified_at INTEGER,
                identity_admin_note TEXT NOT NULL DEFAULT '', profile_completed_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""")
            db.execute("INSERT INTO intern_profiles (user_id, identity_status, profile_completed_at, created_at, updated_at) VALUES (1, 'Verified', 'completed-before-release', 'created', 'updated')")
            namespace["ensure_intern_profile_schema"](db)
            row = db.execute("SELECT identity_status, profile_completed_at, identity_admin_note FROM intern_profiles WHERE user_id=1").fetchone()
            self.assertEqual(row["identity_status"], "Verified")  # retained only as legacy history
            self.assertIsNone(row["profile_completed_at"])
            self.assertIn("upload your Aadhaar document", row["identity_admin_note"])
            db.close()

    def test_supabase_migration_adds_staff_document_table_and_keeps_existing_profile_records(self):
        sql = (ROOT / "migrations" / "20261223_staff_identity_documents.sql").read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE IF NOT EXISTS public.staff_identity_documents", sql)
        self.assertIn("ENABLE ROW LEVEL SECURITY", sql)
        for kind in ("masked_aadhaar", "full_aadhaar", "other_id"):
            self.assertIn(kind, sql)
        self.assertIn("profile_completed_at = NULL", sql)
        self.assertIn("NOT EXISTS", sql)
        self.assertIn("ON DELETE CASCADE", sql)
        bank_migration = (ROOT / "migrations" / "20261223_intern_bank_details.sql").read_text(encoding="utf-8")
        for column in ("bank_account_number_encrypted", "bank_account_last4", "bank_ifsc", "bank_account_type"):
            self.assertIn(column, bank_migration)
        self.assertIn("ensure_intern_profile_schema(db)", source_of("init_db"))


class StaffIdentityValidationTests(unittest.TestCase):
    def test_academic_scores_are_validated_by_selected_scale(self):
        node = function_node("_valid_academic_score")
        namespace = {"math": math}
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

    def test_bank_account_and_ifsc_validation(self):
        namespace = {"re": re}
        nodes = [function_node("_valid_intern_bank_account_number"), function_node("_valid_intern_ifsc")]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP_PATH), "exec"), namespace)
        self.assertEqual(namespace["_valid_intern_bank_account_number"](" 1234 5678-9012 "), "123456789012")
        self.assertEqual(namespace["_valid_intern_ifsc"]("sbin0001234"), "SBIN0001234")
        with self.assertRaises(ValueError):
            namespace["_valid_intern_bank_account_number"]("1234ABCD")
        with self.assertRaises(ValueError):
            namespace["_valid_intern_ifsc"]("BADIFSC")

    def test_identity_file_upload_accepts_only_pdf_jpg_png_and_encrypts_before_storage(self):
        helper_nodes = [function_node("_staff_identity_fernet"), function_node("store_staff_identity_document")]
        with tempfile.TemporaryDirectory() as temp:
            captured = {}
            namespace = {
                "app": SimpleNamespace(config={"SECRET_KEY": "test-secret-key"}),
                "hashlib": hashlib, "base64": base64, "Fernet": Fernet,
                "STAFF_IDENTITY_DOCUMENT_MAX_BYTES": 3 * 1024 * 1024,
                "STAFF_IDENTITY_DOCUMENT_TYPES": {
                    ".pdf": ("application/pdf", lambda data: data.startswith(b"%PDF-")),
                    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\\xff\\xd8\\xff")),
                    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\\xff\\xd8\\xff")),
                    ".png": ("image/png", lambda data: data.startswith(b"\\x89PNG\\r\\n\\x1a\\n")),
                },
                "secure_filename": secure_filename, "Path": Path, "uuid": uuid,
                "DATABASE_URL": "", "UPLOAD_DIR": Path(temp),
                "storage_upload": lambda *args: captured.setdefault("unexpected_storage_call", True),
            }
            exec(compile(ast.Module(body=helper_nodes, type_ignores=[]), str(APP_PATH), "exec"), namespace)

            class Upload:
                filename = "my-aadhaar.pdf"
                def read(self, size=-1):
                    return b"%PDF-1.7\nmasked test data"

            stored, content_type, suffix = namespace["store_staff_identity_document"](Upload(), 42)
            encrypted = (Path(temp) / Path(stored).name).read_bytes()
            self.assertNotIn(b"masked test data", encrypted)
            decrypted = namespace["_staff_identity_fernet"]().decrypt(encrypted)
            self.assertIn(b"masked test data", decrypted)
            self.assertEqual(content_type, "application/pdf")
            self.assertEqual(suffix, ".pdf")
            self.assertNotIn("unexpected_storage_call", captured)

            class InvalidUpload:
                filename = "wrong.pdf"
                def read(self, size=-1):
                    return b"not a PDF"
            with self.assertRaises(ValueError):
                namespace["store_staff_identity_document"](InvalidUpload(), 42)

    def test_intern_profile_route_requires_intern_and_no_longer_requests_manual_verification(self):
        node = function_node("intern_complete_profile")
        self.assertIn("intern_required", decorator_names(node))
        body = source_of("intern_complete_profile")
        for field in ("class_10_score", "class_12_score", "latest_semester_score", "latest_semester", "bank_account_holder", "aadhaar_document"):
            self.assertIn(field, body)
        self.assertIn("profile_complete = bool(document_complete and bank_details_complete)", body)
        self.assertNotIn("request_verification", body)
        self.assertNotIn("identity_consent", body)
        self.assertNotIn("notify_roles({\"admin\"}, \"Intern identity verification requested\"", body)

    def test_executive_upload_is_role_limited_and_requires_consent(self):
        node = function_node("staff_identity_document_upload")
        self.assertIn("login_required", decorator_names(node))
        body = source_of("staff_identity_document_upload")
        self.assertIn('g.user["role"] != "executive"', body)
        self.assertIn('request.form.get("aadhaar_consent") == "on"', body)
        self.assertIn("store_staff_identity_document", body)
        self.assertIn('{"masked_aadhaar", "full_aadhaar"}', body)
        self.assertNotIn('"other_id"}', body)
        self.assertIn("insert_audit", body)

    def test_admin_can_download_only_via_audited_admin_endpoint(self):
        node = function_node("admin_staff_identity_document_download")
        self.assertIn("admin_required", decorator_names(node))
        body = source_of("admin_staff_identity_document_download")
        self.assertIn("storage_download", body)
        self.assertIn("_staff_identity_fernet().decrypt", body)
        self.assertIn('"staff_aadhaar_document_viewed"', body)
        self.assertIn("insert_audit", body)
        self.assertNotIn("@app.get(\"/profile/aadhaar-document", APP_TEXT)

    def test_legacy_identity_approval_routes_are_redirect_only(self):
        body = source_of("admin_intern_verification_action")
        self.assertIn("redirect(url_for(\"admin_staff_identity_documents\"))", body)
        self.assertNotIn("identity_status='Verified'", body)
        self.assertNotIn("confirm_offline_check", body)

    def test_intern_and_executive_profile_gates_require_documents_without_verification(self):
        intern_gate = source_of("enforce_intern_profile_completion")
        executive_gate = source_of("enforce_executive_identity_document_completion")
        self.assertIn('user["role"] != "intern"', intern_gate)
        self.assertIn('user["intern_profile_completed_at"]', intern_gate)
        self.assertIn('user["role"] != "executive"', executive_gate)
        self.assertIn('user["staff_identity_document_uploaded"]', executive_gate)
        self.assertIn('url_for("my_profile", _anchor="identity-document")', executive_gate)

    def test_identity_documents_are_backed_up_restored_and_migrated(self):
        backup_tables = APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")]
        self.assertIn('"staff_identity_documents"', backup_tables)
        self.assertIn('files/staff-identity-', source_of("backup_bytes"))
        migrate = (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8")
        self.assertIn('"staff_identity_documents"', migrate)
        self.assertIn("officeflow.storage_upload(key, local_file.read_bytes(), \"application/octet-stream\")", migrate)
        self.assertIn('"staff_identity_documents": ["user_id", "document_type"', APP_TEXT)


class StaffIdentityTemplateTests(unittest.TestCase):
    def test_intern_completion_template_has_academics_bank_and_secure_document_upload(self):
        template = (ROOT / "templates" / "intern_profile_completion.html").read_text(encoding="utf-8")
        for field in ("class_10_score", "class_12_score", "latest_semester", "latest_semester_score", "bank_account_holder", "bank_name", "bank_account_number", "bank_account_number_confirm", "bank_ifsc", "bank_account_type", "aadhaar_document", "aadhaar_document_type", "aadhaar_consent"):
            self.assertIn(f'name="{field}"', template)
        self.assertIn("Masked Aadhaar (recommended)", template)
        self.assertIn("Full Aadhaar (only if required)", template)
        self.assertNotIn("alternative government ID", template)
        self.assertIn("Only Admin can download it", template)
        self.assertNotIn("Aadhaar Secure QR", template)
        self.assertNotIn("request Admin verification", template)
        self.assertIn('value="masked_aadhaar"', template)
        self.assertIn('value="full_aadhaar"', template)
        self.assertNotIn('value="other_id"', template)

    def test_admin_staff_register_is_admin_only_and_has_download_access(self):
        template = (ROOT / "templates" / "staff_identity_documents.html").read_text(encoding="utf-8")
        self.assertIn("Masked Aadhaar", template)
        self.assertIn("Full Aadhaar", template)
        self.assertIn("admin_staff_identity_document_download", template)
        self.assertIn("recorded for security", template)

    def test_executive_my_profile_has_secure_identity_upload(self):
        template = (ROOT / "templates" / "my_profile.html").read_text(encoding="utf-8")
        self.assertIn("staff_identity_document_upload", template)
        self.assertIn('name="aadhaar_document"', template)
        self.assertIn('name="aadhaar_consent"', template)
        self.assertIn("Masked Aadhaar (recommended)", template)
        self.assertNotIn('value="other_id"', template)

    def test_templates_parse_and_old_queue_is_not_linked(self):
        env = test_env()
        for name in ("intern_profile_completion.html", "staff_identity_documents.html", "my_profile.html", "intern_bank_details.html", "interns.html", "executives.html", "admin_dashboard.html", "base.html"):
            env.get_template(name)
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("admin_staff_identity_documents", base)
        self.assertNotIn("admin_intern_verifications", base)
        interns = (ROOT / "templates" / "interns.html").read_text(encoding="utf-8")
        self.assertIn("aadhaar_document_type", interns)
        executives = (ROOT / "templates" / "executives.html").read_text(encoding="utf-8")
        self.assertIn("aadhaar_document_type", executives)


if __name__ == "__main__":
    unittest.main()
