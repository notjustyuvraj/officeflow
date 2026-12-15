"""Dependency-free tests for OfficeFlow 2.12.1 launch hardening."""
from __future__ import annotations

import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_TEXT = (ROOT / "app.py").read_text(encoding="utf-8")
APP_TREE = ast.parse(APP_TEXT)


def assignment(name: str):
    node = next(
        n for n in APP_TREE.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)
    )
    return ast.literal_eval(node.value)


def function_source(name: str) -> str:
    node = next(
        n for n in APP_TREE.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    return ast.get_source_segment(APP_TEXT, node) or ""


class TrustedResetUrlTests(unittest.TestCase):
    def test_cloud_password_reset_uses_configured_https_origin(self):
        helper = function_source("configured_public_base_url")
        reset_helper = function_source("password_reset_public_base_url")
        forgot = function_source("forgot_password")
        self.assertIn('parsed.scheme != "https"', helper)
        self.assertIn('parsed.username or parsed.password', helper)
        self.assertIn('return ""', reset_helper)
        self.assertIn("DATABASE_URL", reset_helper)
        self.assertIn("password_reset_public_base_url", forgot)
        self.assertIn('reset_path = url_for("reset_password", token=raw_token)', forgot)
        self.assertIn('reset_url = f"{public_base}{reset_path}"', forgot)
        self.assertNotIn('_external=True', forgot)

    def test_reset_requests_are_limited_by_ip_and_email(self):
        forgot = function_source("forgot_password")
        self.assertIn('reset-request:', forgot)
        self.assertIn('reset-email:', forgot)
        self.assertIn('maximum=3, window_seconds=3600', forgot)
        self.assertIn('maximum=5, window_seconds=3600', forgot)

    def test_email_dispatch_uses_validated_configured_origin_and_retry_states(self):
        dispatch = function_source("dispatch_notification_emails")
        self.assertIn("configured_public_base_url()", dispatch)
        self.assertIn('link.startswith("/")', dispatch)
        self.assertIn('next_status = "Failed" if attempts >= 5 else "Pending"', dispatch)
        self.assertIn("next_attempt_at", dispatch)


class AuditBackupAndMigrationTests(unittest.TestCase):
    def test_restore_writes_an_audit_event_after_revoking_sessions(self):
        restore = function_source("backup_restore")
        self.assertIn('db.execute("UPDATE users SET session_version=session_version+1")', restore)
        self.assertIn('"backup_restored"', restore)
        self.assertLess(restore.index('db.execute("UPDATE users SET session_version=session_version+1")'), restore.index('"backup_restored"'))

    def test_extended_schema_has_outbox_and_backup_tables(self):
        schema = assignment("SQLITE_EXTENDED_TABLES")
        with tempfile.TemporaryDirectory() as temp:
            db = sqlite3.connect(Path(temp) / "schema.db")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
            db.executescript(schema)
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({
                "audit_logs", "user_notifications", "notification_email_outbox",
                "support_tickets", "support_ticket_events", "knowledge_articles",
                "shared_documents", "analytics_events", "backup_runs",
            }.issubset(tables))
            columns = {r[1] for r in db.execute("PRAGMA table_info(notification_email_outbox)")}
            self.assertIn("link", columns)
            db.close()

    def test_sqlite_upgrade_adds_outbox_link_for_existing_installations(self):
        schema = assignment("SQLITE_EXTENDED_TABLES")
        ensure = function_source("ensure_extended_schema")
        self.assertIn('"ALTER TABLE notification_email_outbox ADD COLUMN link TEXT NOT NULL DEFAULT \'\'"', ensure)
        self.assertIn('"link" not in outbox_columns', ensure)
        # Also verify the migration script supplies the new value for older source DBs.
        migrate = (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8")
        self.assertIn('row.setdefault("link", "")', migrate)

    def test_backup_restore_supports_older_outbox_rows_without_link(self):
        restore = function_source("backup_restore")
        self.assertIn('for row in tables.get("notification_email_outbox", []):', restore)
        self.assertIn('row.setdefault("link", "")', restore)
        self.assertIn('"notification_email_outbox": ["id", "notification_id", "user_id", "link"', restore)

    def test_migration_includes_security_support_help_documents_and_analytics(self):
        migrate = (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8")
        for table in (
            '"audit_logs"', '"user_notifications"', '"notification_email_outbox"',
            '"support_tickets"', '"support_ticket_comments"', '"support_ticket_events"',
            '"knowledge_articles"', '"shared_documents"', '"analytics_events"', '"backup_runs"',
        ):
            self.assertIn(table, migrate)
        self.assertIn('row.setdefault("link", "")', migrate)


    def test_pre_restore_snapshot_and_stored_backup_download_are_admin_only(self):
        restore = function_source("backup_restore")
        stored_download = function_source("backup_stored_download")
        self.assertIn("pre_restore_content = backup_bytes()", restore)
        self.assertIn('officeflow-pre-restore-', restore)
        self.assertIn("Automatic safety snapshot before restore", restore)
        self.assertIn("@admin_required", APP_TEXT[APP_TEXT.index('@app.get("/admin/backup/stored/') - 60:APP_TEXT.index('def backup_stored_download')])
        self.assertIn('filename.startswith(("officeflow-daily-", "officeflow-pre-restore-"))', stored_download)
        self.assertIn('storage_download(f"backups/{filename}")', stored_download)

    def test_backup_history_template_exposes_only_stored_snapshot_downloads(self):
        template = (ROOT / "templates" / "backup.html").read_text(encoding="utf-8")
        self.assertIn("Recent stored backups", template)
        self.assertIn("backup_stored_download", template)
        self.assertIn("officeflow-pre-restore-", template)
        self.assertIn("Restore backup", template)

    def test_cloud_migration_copies_daily_and_pre_restore_backup_archives(self):
        migrate = (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8")
        self.assertIn('if table == "backup_runs":', migrate)
        self.assertIn('officeflow.INSTANCE_DIR / "backups" / backup_name', migrate)
        self.assertIn('officeflow.storage_upload(f"backups/{backup_name}"', migrate)
        self.assertIn('row["status"] = "Unavailable"', migrate)
        self.assertIn('Manual backup was downloaded to a browser', migrate)

    def test_scheduled_job_dispatches_emails_and_runs_backup_cleanup(self):
        script = (ROOT / "run_scheduled_backup.py").read_text(encoding="utf-8")
        self.assertIn("dispatch_notification_emails()", script)
        self.assertIn("run_daily_backup_if_needed()", script)
        self.assertIn("cleanup_expired_operational_data()", script)
        self.assertTrue((ROOT / "run_scheduled_backup.bat").exists())

    def test_personal_export_excludes_secrets_and_includes_own_activity_types(self):
        export = function_source("my_data_export")
        self.assertIn('"FROM users WHERE id=?"', export)
        self.assertNotIn("password_hash", export)
        self.assertNotIn("totp_secret", export)
        self.assertIn('download_name=f"officeflow-my-data-{user_id}.zip"', export)
        self.assertIn('archive.writestr("data.json"', export)
        self.assertIn('storage_download(storage_key)', export)
        self.assertIn('"uploaded_documents": document_data', export)
        for key in ("founder_requirements", "founder_meeting_requests", "inventory_requests", "inventory_assignments", "support_comments"):
            self.assertIn(key, export)


if __name__ == "__main__":
    unittest.main()
