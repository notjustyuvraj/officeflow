"""Regression tests for calendar-based Task Workboard filtering."""
import unittest
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]


class TaskCalendarFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = (ROOT / "templates" / "tasks.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        cls.public_css = (ROOT / "public" / "static" / "style.css").read_text(encoding="utf-8")
        cls.base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")

    def test_task_template_parses(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        env.get_template("tasks.html")

    def test_calendar_date_filter_options_are_available(self):
        for value in ("all", "overdue", "today", "this-week", "next-week", "this-month", "custom", "no-date"):
            self.assertIn(f'<option value="{value}"', self.template)

    def test_tasks_expose_existing_due_date_without_changing_backend_schema(self):
        self.assertIn("data-due-date=\"{{ task.due_date or '' }}\"", self.template)
        app = (ROOT / "app.py").read_text(encoding="utf-8")
        tasks_route = app[app.index('def tasks_page():'):app.index('@app.route("/tasks/new"')]
        self.assertIn("t.due_date", tasks_route)
        self.assertIn('render_template(\"tasks.html\", tasks=tasks', tasks_route)

    def test_calendar_filters_combine_with_existing_filters(self):
        for token in ("filterMatch", "searchMatch", "priorityMatch", "dateMatch"):
            self.assertIn(token, self.template)
        self.assertIn("const show = filterMatch && searchMatch && priorityMatch && dateMatch", self.template)

    def test_week_uses_monday_through_sunday_and_custom_range_is_inclusive(self):
        self.assertIn("(monday.getDay() + 6) % 7", self.template)
        self.assertIn("dueDate >= bounds.start", self.template)
        self.assertIn("dueDate <= bounds.end", self.template)

    def test_visible_counts_and_empty_states_follow_filtered_tasks(self):
        self.assertIn("count.textContent = String(visibleInColumn)", self.template)
        self.assertIn("filterEmpty.hidden = !(cards.length > 0 && visible === 0)", self.template)

    def test_public_and_flask_stylesheets_match_and_cache_version_is_bumped(self):
        self.assertEqual(self.css, self.public_css)
        self.assertIn("filename='style.css', v='2.12.36'", self.base)
        self.assertIn("v='2.12.36'", (ROOT / "templates" / "login.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
