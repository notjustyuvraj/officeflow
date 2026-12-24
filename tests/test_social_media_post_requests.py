"""Coverage for the NFED social media request, approval deadline and reminder workflow."""
from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TREE = ast.parse(APP_TEXT)


def function_node(name: str):
    return next(
        node for node in TREE.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def decorator_names(node):
    names = []
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call):
            decorator = decorator.func
        if isinstance(decorator, ast.Name):
            names.append(decorator.id)
    return names


class SocialMediaRequestSchemaTests(unittest.TestCase):
    def test_sqlite_and_postgres_collaboration_tables_have_social_fields(self):
        for field in (
            "request_type", "social_platforms", "preferred_publish_date", "draft_caption",
            "hashtags", "asset_link", "auto_approve_at", "last_reminder_at", "approved_at",
            "approval_method", "approved_by_user_id",
        ):
            self.assertIn(field, APP_TEXT)
        self.assertIn("idx_startup_social_approval", APP_TEXT)

    def test_supabase_migration_adds_social_post_fields(self):
        migration = (ROOT / "migrations" / "20261223_social_media_post_requests.sql").read_text(encoding="utf-8")
        for field in ("request_type", "social_platforms", "auto_approve_at", "last_reminder_at", "approved_by_user_id"):
            self.assertRegex(migration, rf"ADD COLUMN IF NOT EXISTS {field}\b")


class SocialMediaRequestPermissionTests(unittest.TestCase):
    def test_founder_submission_is_scoped_to_founder_startup(self):
        node = function_node("founder_submit_requirement")
        self.assertIn("founder_required", decorator_names(node))
        source = ast.get_source_segment(APP_TEXT, node)
        self.assertIn("request_type == \"social_media_post\"", source)
        self.assertIn('g.user["startup_id"]', source)
        self.assertIn('request.form.getlist("social_platforms")', source)
        self.assertIn("allowed_platforms", source)
        self.assertIn("auto_approve_at", source)

    def test_admin_and_executive_can_review_social_media_requests(self):
        self.assertIn("admin_or_executive_required", decorator_names(function_node("startup_requests_page")))
        source = ast.get_source_segment(APP_TEXT, function_node("startup_requests_page"))
        self.assertIn('action == "social_media_post"', source)
        self.assertIn('"Approved", "Declined"', source)
        self.assertIn("approved_by_user_id", source)
        self.assertIn("WHERE id=? AND request_type='social_media_post' AND status IN", source)


class SocialMediaRequestDeadlineTests(unittest.TestCase):
    def test_policy_uses_72_hour_deadline_and_day_two_reminders(self):
        self.assertIn("SOCIAL_MEDIA_APPROVAL_HOURS = 72", APP_TEXT)
        self.assertIn("SOCIAL_MEDIA_REMINDER_START_HOURS = 48", APP_TEXT)
        self.assertIn("SOCIAL_MEDIA_REMINDER_INTERVAL_HOURS = 12", APP_TEXT)

    def test_processor_is_idempotent_and_auto_approves_only_open_requests(self):
        source = ast.get_source_segment(APP_TEXT, function_node("process_social_media_post_requests"))
        self.assertIn("status='Auto-approved'", source)
        self.assertIn("auto_approve_at<=?", source)
        self.assertIn("status IN ('Pending Approval','In Review')", source)
        self.assertIn("changed.rowcount != 1", source)
        self.assertIn("last_reminder_at<=?", source)
        self.assertIn("social_media_post_auto_approved", source)
        self.assertIn("VALUES (NULL, 'system', 'social_media_post_auto_approved'", source)

    def test_scheduled_endpoint_is_secret_protected_and_uses_in_app_notifications_only(self):
        node = function_node("vercel_social_media_post_approvals")
        self.assertTrue(any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "get" for d in node.decorator_list))
        source = ast.get_source_segment(APP_TEXT, node)
        self.assertIn("CRON_SECRET", source)
        self.assertIn("hmac.compare_digest", source)
        self.assertIn("process_social_media_post_requests", source)
        self.assertNotIn("dispatch_notification_emails", source)
        self.assertNotIn("emails_sent", source)

    def test_vercel_schedule_runs_reconciliation_every_15_minutes(self):
        config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
        schedule = config["schedules"]["social-media-post-approvals"]
        self.assertEqual(schedule["schedule"], "*/15 * * * *")
        self.assertEqual(schedule["path"], "/api/cron/social-media-post-approvals")
        self.assertEqual(schedule["requestMethod"], "GET")
        self.assertEqual(schedule["timezone"], "Asia/Kolkata")
        self.assertEqual(config["schedules"]["daily-operations"]["path"], "/api/cron/daily-operations")


class SocialMediaRequestUiTests(unittest.TestCase):
    def test_founder_can_submit_social_media_request_and_see_its_status(self):
        template = (ROOT / "templates" / "founder_dashboard.html").read_text(encoding="utf-8")
        for field in ("request_type", "social_platforms", "preferred_publish_date", "draft_caption", "hashtags", "asset_link"):
            self.assertIn(field, template)
        self.assertIn("Request a social media post", template)
        self.assertIn("72-hour review", template)
        self.assertIn("social_media_requests", template)

    def test_admin_executive_request_queue_displays_decision_and_deadline(self):
        template = (ROOT / "templates" / "startup_requests.html").read_text(encoding="utf-8")
        self.assertIn("Social media post requests", template)
        self.assertIn('name="action" value="social_media_post"', template)
        self.assertIn("Approved", template)
        self.assertIn("Declined", template)
        self.assertIn("auto_approve_at", template)

    def test_live_notification_toasts_poll_the_logged_in_users_notifications(self):
        self.assertIn('@app.get("/api/notifications/poll")', APP_TEXT)
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn("notification_poll", base)
        self.assertIn("notification-toast-stack", base)
        self.assertIn("notification-toast-stack", css)
        self.assertIn("setInterval(() => poll(false), 45000)", base)


    def test_admin_dashboard_pending_request_count_includes_social_posts(self):
        admin_dashboard = function_node("admin_dashboard")
        source = ast.get_source_segment(APP_TEXT, admin_dashboard)
        self.assertIn("Pending Approval", source)
        self.assertIn("request_type='social_media_post'", source)
        dashboard_template = (ROOT / "templates" / "admin_dashboard.html").read_text(encoding="utf-8")
        self.assertIn("Founder and social media requests", dashboard_template)

    def test_executive_navigation_includes_requests(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("startup_requests_page", base)
        self.assertIn("Startup and social media requests", base)


if __name__ == "__main__":
    unittest.main()
