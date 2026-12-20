"""Regression checks for Executive role and Admin operational parity."""
import unittest
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")
SECURITY = (ROOT / "officeflow_security.py").read_text(encoding="utf-8")


class ExecutiveRoleRegressionTests(unittest.TestCase):
    def test_role_is_allowed_in_sqlite_and_postgres_constraints(self):
        self.assertGreaterEqual(APP.count("'executive'"), 8)
        self.assertIn("role IN ('admin', 'intern', 'executive', 'founder', 'mentor')", APP)
        self.assertIn("role IN ('admin', 'intern', 'executive', 'founder', 'mentor')", SECURITY)
        self.assertIn('"executive" not in users_sql.lower()', APP)

    def test_admin_can_create_list_and_toggle_executives(self):
        self.assertIn('@app.route("/admin/executives", methods=["GET", "POST"])', APP)
        self.assertIn("def executives_page()", APP)
        self.assertIn("'executive'", APP[APP.index("def executives_page()"):APP.index("def _is_valid_iso_date")])
        self.assertIn('def toggle_executive(user_id: int):', APP)
        template = (ROOT / "templates" / "executives.html").read_text(encoding="utf-8")
        self.assertIn("Create executive account", template)
        self.assertIn("toggle_executive", template)

    def test_executive_has_separate_dashboard_and_shared_staff_permissions(self):
        self.assertIn('"executive": "executive_dashboard"', APP)
        self.assertIn('@app.route("/executive")', APP)
        self.assertIn('@executive_required', APP)
        self.assertIn('g.user["role"] not in {"intern", "executive"}', APP)
        for route_name in ("check_in", "check_out", "new_report", "my_attendance"):
            route_pos = APP.index(f"def {route_name}(")
            decorator_text = APP[max(0, route_pos - 120):route_pos]
            self.assertIn("@intern_required", decorator_text, route_name)

    def test_executive_can_be_assigned_tasks_and_invited_to_meetings(self):
        self.assertIn("role IN ('intern','executive') AND active=1", APP)
        self.assertIn("role IN ('admin','intern','executive','mentor')", APP)
        self.assertIn('"executive": "Executive"', APP)

    def test_admin_navigation_and_dashboard_include_executives(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        dashboard = (ROOT / "templates" / "admin_dashboard.html").read_text(encoding="utf-8")
        self.assertIn("executives_page", base)
        self.assertIn("g.user.role in ['admin', 'executive']", base)
        self.assertIn("url_for('admin_dashboard')", base)
        self.assertIn("g.user.role == 'admin'", base)
        self.assertIn("Active executives", dashboard)
        self.assertIn("{{ executives }}", dashboard)


    def test_admin_and_executive_share_operations_but_admin_only_controls_remain(self):
        shared_routes = (
            'def admin_dashboard()', 'def analytics_dashboard()', 'def new_startup()',
            'def update_startup_milestone(', 'def toggle_founder(', 'def mentors_page()',
            'def toggle_mentor(', 'def startup_requests_page()', 'def new_meeting()',
            'def admin_attendance()', 'def admin_reports()', 'def new_task()',
        )
        for name in shared_routes:
            pos = APP.index(name)
            self.assertIn('@admin_or_executive_required', APP[max(0, pos-160):pos], name)
        admin_only_routes = (
            'def interns_page()', 'def executives_page()', 'def office_settings_page()',
            'def audit_log_page()', 'def backup_page()', 'def backup_restore()',
            'def notification_delivery_page()', 'def exports_page()',
        )
        for name in admin_only_routes:
            pos = APP.index(name)
            self.assertIn('@admin_required', APP[max(0, pos-160):pos], name)
        self.assertIn('can_manage_task = g.user["role"] in {"admin", "executive"}', APP)
        self.assertIn('return user["role"] in {"admin", "executive"} or meeting["created_by"] == user["id"]', APP)

    def test_shared_dashboard_template_shows_role_specific_workspace_name(self):
        template = (ROOT / "templates" / "intern_dashboard.html").read_text(encoding="utf-8")
        self.assertIn("{{ dashboard_role|upper }} WORKSPACE", template)
        self.assertIn("office-checkin-button", template)
        self.assertIn("url_for('new_report')", template)

    def test_every_template_parses(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for path in (ROOT / "templates").glob("*.html"):
            env.get_template(path.name)


if __name__ == "__main__":
    unittest.main()
