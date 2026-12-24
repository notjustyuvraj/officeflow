"""Regression checks for manually entered task assignees."""
import unittest
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")


class ManualTaskAssigneeTests(unittest.TestCase):
    def test_database_upgrade_adds_manual_assignee_fields(self):
        self.assertIn('"manual_assignee_name": "TEXT NOT NULL DEFAULT', APP)
        self.assertIn('"manual_assignee_contact": "TEXT NOT NULL DEFAULT', APP)
        self.assertIn('"manual_assignee_department": "TEXT NOT NULL DEFAULT', APP)
        self.assertIn("ensure_task_manual_assignee_schema(db)", APP)

    def test_existing_internal_assignment_rules_remain_and_manual_path_is_available(self):
        route = APP[APP.index('def new_task():'):APP.index('@app.route("/tasks/<int:task_id>"')]
        self.assertIn("WHERE role='intern' AND active=1", route)
        self.assertIn("role IN ('intern','executive') AND active=1", route)
        self.assertIn('assignee_mode == "manual"', route)
        self.assertIn('manual_assignee_contact', route)
        self.assertIn('manual_assignee_department', route)
        self.assertIn('They do not need an OfficeFlow account', route)

    def test_task_and_meeting_forms_offer_manual_entry(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        env.get_template("task_form.html")
        env.get_template("meeting_detail.html")
        task_form = (ROOT / "templates" / "task_form.html").read_text(encoding="utf-8")
        meeting = (ROOT / "templates" / "meeting_detail.html").read_text(encoding="utf-8")
        for field in ("manual_assignee_name", "manual_assignee_contact", "manual_assignee_department"):
            self.assertIn(f'name="{field}"', task_form)
            self.assertIn(f'name="{field}"', meeting)

    def test_admin_export_includes_manual_assignee_contact_and_department(self):
        export = APP[APP.index('def export_tasks():'):APP.index('@app.get("/admin/exports/meetings.csv")')]
        self.assertIn("manual_assignee_contact", export)
        self.assertIn("manual_assignee_department", export)
        self.assertIn("LEFT JOIN users", export)


if __name__ == "__main__":
    unittest.main()
