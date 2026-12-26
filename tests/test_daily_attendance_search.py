"""Regression tests for the Admin's read-only daily attendance search."""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TEMPLATE_PATH = ROOT / "templates" / "admin_attendance.html"
TEMPLATE_TEXT = TEMPLATE_PATH.read_text(encoding="utf-8")


def function_node(name: str) -> ast.FunctionDef:
    tree = ast.parse(APP_TEXT)
    return next(
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


class DailyAttendanceSearchTests(unittest.TestCase):
    def test_search_remains_admin_only(self):
        route = function_node("admin_attendance")
        decorator_names = []
        for item in route.decorator_list:
            if isinstance(item, ast.Name):
                decorator_names.append(item.id)
            elif isinstance(item, ast.Call) and isinstance(item.func, ast.Name):
                decorator_names.append(item.func.id)
        self.assertIn("admin_required", decorator_names)

    def test_query_is_limited_to_selected_day_and_actual_checkins(self):
        route = function_node("admin_attendance")
        source = ast.get_source_segment(APP_TEXT, route)
        self.assertIn('request.args.get("date") or today_text()', source)
        self.assertIn('date.fromisoformat(selected_date)', source)
        self.assertIn('WHERE a.work_date=? AND a.check_in IS NOT NULL', source)
        self.assertIn('(selected_date,)', source)
        self.assertIn('ORDER BY LOWER(u.full_name), a.check_in', source)
        self.assertNotIn('COLLATE NOCASE', source)  # PostgreSQL-compatible ordering

    def test_daily_search_is_read_only_and_does_not_add_an_export_route(self):
        route = function_node("admin_attendance")
        source = ast.get_source_segment(APP_TEXT, route)
        self.assertNotIn("INSERT INTO attendance", source.upper())
        self.assertNotIn("UPDATE attendance", source.upper())
        self.assertIn('daily_present=daily_present', source)
        self.assertNotIn("Download daily", TEMPLATE_TEXT)
        self.assertNotIn("daily-attendance.csv", TEMPLATE_TEXT)

    def test_template_has_date_picker_and_displays_checkin_details(self):
        Environment(loader=FileSystemLoader(str(ROOT / "templates"))).get_template("admin_attendance.html")
        for expected in (
            'type="date" name="date"',
            'value="{{ selected_date }}"',
            "People present on {{ selected_date }}",
            "{{ daily_present|length }}",
            "row.full_name",
            "row.check_in[11:16]",
            "row.check_out[11:16]",
            "row.hours",
            "row.location_verified",
            "row.distance_m",
            "No one is marked present on {{ selected_date }}",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, TEMPLATE_TEXT)

    def test_monthly_dashboard_selection_is_preserved(self):
        self.assertIn('<input type="hidden" name="month" value="{{ selected_month }}">', TEMPLATE_TEXT)
        self.assertIn('<input type="hidden" name="date" value="{{ selected_date }}">', TEMPLATE_TEXT)


if __name__ == "__main__":
    unittest.main()
