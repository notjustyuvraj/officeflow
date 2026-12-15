"""Static checks for founder request and mentor-assignment workflows."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StartupRequestMentorTests(unittest.TestCase):
    def test_founder_can_submit_requirement_and_meeting_request(self):
        app = (ROOT / "app.py").read_text(encoding="utf-8")
        template = (ROOT / "templates" / "founder_dashboard.html").read_text(encoding="utf-8")
        self.assertIn('@app.post("/founder/requirements")', app)
        self.assertIn('@app.post("/founder/meeting-requests")', app)
        self.assertIn("def founder_submit_requirement", app)
        self.assertIn("def founder_request_meeting", app)
        self.assertIn('"external_emails": founder_email', app)
        self.assertIn("founder_submit_requirement", template)
        self.assertIn("founder_request_meeting", template)
        self.assertIn("meeting request was sent to the incubation team", app)
        self.assertIn("My requirements", template)
        self.assertIn("My meeting requests", template)

    def test_admin_can_create_mentors_and_assign_to_startup(self):
        app = (ROOT / "app.py").read_text(encoding="utf-8")
        startup = (ROOT / "templates" / "startup_detail.html").read_text(encoding="utf-8")
        self.assertIn("def mentors_page", app)
        self.assertIn("role, active, created_at) VALUES (?, ?, ?, 'mentor'", app)
        self.assertIn("mentor_id=?", app)
        self.assertIn('name="mentor_id"', startup)
        self.assertIn("Assigned mentor", startup)
        self.assertIn("def mentor_dashboard", app)

    def test_collaboration_tables_are_backed_up_and_cloud_migrated(self):
        app = (ROOT / "app.py").read_text(encoding="utf-8")
        migration = (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8")
        for table in ("startup_requirements", "startup_meeting_requests"):
            self.assertIn(table, app)
            self.assertIn(table, migration)


if __name__ == "__main__":
    unittest.main()
