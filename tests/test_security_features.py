"""Dependency-free regression tests for OfficeFlow security/operations additions."""
from __future__ import annotations

import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path

from officeflow_security import totp_code, verify_totp

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TREE = ast.parse(APP_TEXT)


def assignment_text(name: str) -> str:
    node = next(
        n for n in TREE.body
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)
    )
    return ast.literal_eval(node.value)


class TotpTests(unittest.TestCase):
    def test_rfc6238_sha1_reference_vector(self):
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(totp_code(secret, 59), "287082")
        self.assertTrue(verify_totp(secret, "287082", 59))

    def test_totp_rejects_wrong_or_malformed_codes(self):
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertFalse(verify_totp(secret, "12345", 59))
        self.assertFalse(verify_totp(secret, "abcdef", 59))
        self.assertFalse(verify_totp(secret, "000000", 59))


class SecurityWiringTests(unittest.TestCase):
    def test_runtime_audit_and_notification_helpers_exist(self):
        names = {n.name for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.assertIn("insert_audit", names)
        self.assertIn("insert_notification", names)
        self.assertIn("def write_audit(", APP_TEXT)

    def test_initial_cloud_admin_setup_requires_environment_token(self):
        setup = APP_TEXT[APP_TEXT.index("def setup():"):APP_TEXT.index("@app.route(\"/login\"", APP_TEXT.index("def setup():"))]
        self.assertIn("INITIAL_ADMIN_SETUP_TOKEN", setup)
        self.assertIn("hmac.compare_digest", setup)
        self.assertIn("Initial Admin setup is locked", setup)

    def test_login_and_password_reset_have_persistent_rate_limits(self):
        login = APP_TEXT[APP_TEXT.index("def login():"):APP_TEXT.index("def login_verify_2fa():")]
        reset_request = APP_TEXT[APP_TEXT.index("def forgot_password():"):APP_TEXT.index("def reset_password(")]
        reset = APP_TEXT[APP_TEXT.index("def reset_password("):APP_TEXT.index("def account_security(")]
        self.assertIn("consume_rate_limit", login)
        self.assertIn("consume_rate_limit", reset_request)
        self.assertIn("consume_rate_limit", reset)
        self.assertIn("token_hash", reset_request)
        self.assertIn("expires_at", reset_request)

    def test_password_reset_claim_is_atomic_and_single_use(self):
        reset = APP_TEXT[APP_TEXT.index("def reset_password("):APP_TEXT.index("def account_security(")]
        self.assertIn("UPDATE password_reset_tokens SET used_at=? WHERE id=? AND token_hash=? AND used_at IS NULL AND expires_at>?", reset)
        self.assertIn("claimed.rowcount != 1", reset)
        self.assertIn("session_version=session_version+1", reset)

    def test_totp_setup_limits_runs_outside_user_update_transaction(self):
        security = APP_TEXT[APP_TEXT.index("def account_security():"):APP_TEXT.index("@app.route(\"/notifications\")")]
        self.assertLess(security.index("totp_action_allowed = consume_rate_limit"), security.index("with db_session() as db:"))
        self.assertIn("if clear_totp_action_limit and totp_action_key", security)
        self.assertIn("clear_rate_limit(totp_action_key)", security)

    def test_production_security_headers_csrf_and_cookie_flags(self):
        self.assertIn("def csrf_protect()", APP_TEXT)
        self.assertIn("X-Content-Type-Options", APP_TEXT)
        self.assertIn("Content-Security-Policy", APP_TEXT)
        self.assertIn("Strict-Transport-Security", APP_TEXT)
        self.assertIn("SESSION_COOKIE_HTTPONLY=True", APP_TEXT)
        self.assertIn("SESSION_COOKIE_SAMESITE=\"Lax\"", APP_TEXT)
        self.assertIn("SESSION_COOKIE_SECURE=bool(os.environ.get(\"RENDER\")", APP_TEXT)

    def test_security_and_operations_tables_exist_in_sqlite_schema(self):
        schema = assignment_text("SQLITE_EXTENDED_TABLES")
        with tempfile.TemporaryDirectory() as temp:
            db = sqlite3.connect(Path(temp) / "test.db")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
            db.executescript(schema)
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            expected = {
                "login_limits", "password_reset_tokens", "audit_logs", "user_notifications",
                "support_tickets", "support_ticket_comments", "support_ticket_events",
                "knowledge_articles", "shared_documents", "backup_runs",
            }
            self.assertTrue(expected.issubset(names))
            self.assertNotIn("analytics_events", names)
            self.assertNotIn("notification_email_outbox", names)
            db.close()

    def test_ticket_history_is_backfilled_and_included_in_backup_restore(self):
        self.assertIn("support_ticket_events", APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")])
        self.assertIn("support_ticket_events\": [\"id\", \"ticket_id\"", APP_TEXT)
        self.assertIn("Request submitted", APP_TEXT)
        self.assertIn("events=events", APP_TEXT)
        self.assertIn("Request history", (ROOT / "templates" / "support_ticket_detail.html").read_text(encoding="utf-8"))

    def test_notifications_ticket_support_help_and_documents_remain_wired(self):
        for marker in (
            'def notifications_page(', 'def support_page(', 'def support_ticket_detail(',
            'def help_center(', 'def documents_page(',
        ):
            self.assertIn(marker, APP_TEXT)
        self.assertIn("No articles matched", (ROOT / "templates" / "help_center.html").read_text(encoding="utf-8"))
        self.assertIn("def insert_audit(", APP_TEXT)  # Internal security trace for sensitive records.
        self.assertNotIn('def audit_log_page(', APP_TEXT)
        self.assertNotIn('def analytics_dashboard(', APP_TEXT)
        self.assertNotIn('def privacy_policy(', APP_TEXT)

    def test_backup_job_has_an_external_scheduler_entrypoint(self):
        script = (ROOT / "run_scheduled_backup.py").read_text(encoding="utf-8")
        self.assertIn("run_daily_backup_if_needed", script)
        self.assertIn("cleanup_expired_operational_data", script)
        self.assertIn("return 1", script)
        backup_fn = APP_TEXT[APP_TEXT.index("def run_daily_backup_if_needed("):APP_TEXT.index("def cleanup_expired_operational_data(")]
        self.assertIn("activity-triggered", backup_fn)
        self.assertIn("sleeping", backup_fn)

    def test_security_retention_remains_and_removed_pages_are_absent(self):
        self.assertNotIn("ANALYTICS_RETENTION_DAYS", APP_TEXT)
        self.assertIn("AUDIT_RETENTION_DAYS", APP_TEXT)
        self.assertNotIn("ENABLE_PAGE_VIEW_ANALYTICS", APP_TEXT)
        self.assertFalse((ROOT / "templates" / "privacy.html").exists())
        self.assertFalse((ROOT / "templates" / "audit_log.html").exists())
        self.assertFalse((ROOT / "templates" / "analytics.html").exists())
        self.assertFalse((ROOT / "templates" / "admin_notification_delivery.html").exists())
        sidebar = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        for removed_label in ("Audit log", "Email delivery", "Analytics", "Privacy"):
            self.assertNotIn(f'data-nav-label="{removed_label}', sidebar)


if __name__ == "__main__":
    unittest.main()
