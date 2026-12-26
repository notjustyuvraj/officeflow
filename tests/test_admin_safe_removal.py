"""Regression checks for safe Admin removal/archive actions."""
import unittest
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")


def function_block(name: str, next_marker: str) -> str:
    start = APP.index(f"def {name}(")
    end = APP.index(next_marker, start)
    return APP[start:end]


class AdminSafeRemovalTests(unittest.TestCase):
    def test_startup_archive_is_admin_only_and_preserves_history(self):
        marker = APP.index("def archive_startup(")
        decorators = APP[marker - 120:marker]
        self.assertIn('@app.post("/admin/startups/<int:startup_id>/archive")', decorators)
        self.assertIn("@admin_required", decorators)
        route = function_block("archive_startup", '@app.route("/admin/startups/new"')
        self.assertIn("UPDATE startups SET status='Archived'", route)
        self.assertIn("UPDATE users SET active=0 WHERE role='founder'", route)
        self.assertIn("insert_audit(", route)
        self.assertIn("history_preserved", route)
        self.assertNotIn("DELETE FROM", route.upper())

    def test_people_removal_preserves_existing_toggle_and_restore_controls(self):
        for filename, endpoint in (("interns.html", "toggle_intern"),
                                    ("executives.html", "toggle_executive"),
                                    ("mentors.html", "toggle_mentor")):
            template = (ROOT / "templates" / filename).read_text(encoding="utf-8")
            self.assertIn(endpoint, template)
            self.assertIn("Remove access", template)
            self.assertIn("Restore access", template)
            self.assertIn("confirm(", template)

    def test_startup_archive_control_is_admin_only_and_csrf_protected(self):
        template = (ROOT / "templates" / "startups.html").read_text(encoding="utf-8")
        self.assertIn("g.user.role == 'admin'", template)
        self.assertIn("archive_startup", template)
        self.assertIn('name="csrf_token"', template)
        self.assertIn("Archive startup", template)
        self.assertIn("confirm(", template)

    def test_all_templates_parse(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for path in (ROOT / "templates").glob("*.html"):
            with self.subTest(template=path.name):
                env.get_template(path.name)


if __name__ == "__main__":
    unittest.main()
