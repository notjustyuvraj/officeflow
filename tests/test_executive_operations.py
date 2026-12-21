"""Regression checks for delegated Executive operations."""
import unittest
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")


def between(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


class ExecutiveOperationsTests(unittest.TestCase):
    def test_admin_or_executive_decorator_exists(self):
        self.assertIn("def admin_or_executive_required(view):", APP)
        self.assertIn('g.user["role"] not in {"admin", "executive"}', APP)

    def test_executives_can_assign_tasks_to_interns_only(self):
        route = between(APP, 'def new_task():', '@app.route("/tasks/<int:task_id>"')
        self.assertIn("@admin_or_executive_required", APP[APP.index('def new_task():') - 150:APP.index('def new_task():')])
        self.assertIn("WHERE role='intern' AND active=1", route)
        self.assertIn("role IN ('intern','executive') AND active=1", route)  # Admin retains wider assignment.
        self.assertIn("g.user[\"role\"] == \"executive\"", route)

    def test_executives_can_review_intern_reports_only(self):
        report_list = between(APP, 'def admin_reports():', '@app.route("/reports/<int:report_id>"')
        report_detail = between(APP, 'def report_detail(report_id: int):', '@app.get("/reports/<int:report_id>/attachment")')
        attachment = between(APP, 'def report_attachment(report_id: int):', '@app.route("/admin/attendance")')
        self.assertIn("u.role='intern'", report_list)
        self.assertIn('report["submitter_role"] == "intern"', report_detail)
        self.assertIn('report["submitter_role"] == "intern"', attachment)
        self.assertIn("can_review_report", report_detail)

    def test_executives_can_assign_mentors_but_not_edit_startup_admin_data(self):
        startup_list = between(APP, 'def startups_page():', '@app.route("/admin/startups/new"')
        startup_detail = between(APP, 'def startup_detail(startup_id: int):', '@app.post("/admin/startups/<int:startup_id>/milestones/')
        self.assertIn("@admin_or_executive_required", APP[APP.index('def startups_page():') - 150:APP.index('def startups_page():')])
        self.assertIn('action == "assign_mentor"', startup_detail)
        self.assertIn('if g.user["role"] != "admin":', startup_detail)
        self.assertIn("role='mentor' AND active=1", startup_detail)
        self.assertIn("@admin_or_executive_required", APP[APP.index('def new_startup():') - 120:APP.index('def new_startup():')])
        self.assertIn("@admin_required", APP[APP.index('def update_startup_milestone(') - 100:APP.index('def update_startup_milestone(')])

    def test_executive_navigation_exposes_reports_and_startups(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("Review intern reports", base)
        self.assertIn("Startups &amp; mentors", base)
        dashboard = (ROOT / "templates" / "intern_dashboard.html").read_text(encoding="utf-8")
        self.assertIn("Assign intern task", dashboard)
        self.assertIn("Review intern reports", dashboard)
        self.assertIn("Assign startup mentor", dashboard)

    def test_templates_parse_and_show_role_aware_controls(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for path in (ROOT / "templates").glob("*.html"):
            env.get_template(path.name)
        tasks = (ROOT / "templates" / "tasks.html").read_text(encoding="utf-8")
        task_detail = (ROOT / "templates" / "task_detail.html").read_text(encoding="utf-8")
        report_detail = (ROOT / "templates" / "report_detail.html").read_text(encoding="utf-8")
        startup_detail = (ROOT / "templates" / "startup_detail.html").read_text(encoding="utf-8")
        self.assertIn("can_assign_tasks", tasks)
        self.assertIn("data-can-manage", tasks)
        self.assertIn("can_manage_task", task_detail)
        self.assertIn("can_review_report", report_detail)
        self.assertIn('name="action" value="assign_mentor"', startup_detail)


if __name__ == "__main__":
    unittest.main()
