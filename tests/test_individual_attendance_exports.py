"""Regression tests for Admin individual weekly/monthly attendance exports."""
from __future__ import annotations

import ast
import re
import unittest
from datetime import date, timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")


def function_node(name: str) -> ast.FunctionDef:
    tree = ast.parse(APP_TEXT)
    return next(
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


class AttendancePeriodBoundsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = function_node("attendance_period_bounds")
        namespace = {"re": re, "date": date, "timedelta": timedelta}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(APP_PATH), "exec"), namespace)
        cls.bounds = staticmethod(namespace["attendance_period_bounds"])

    def test_iso_week_returns_monday_inclusive_and_next_monday_exclusive(self):
        first, following, label = self.bounds("week", "2026-W52")
        self.assertEqual((first, following), ("2026-12-21", "2026-12-28"))
        self.assertEqual(label, "Week 52, 2026")

    def test_iso_week_can_start_in_previous_calendar_year(self):
        first, following, _ = self.bounds("week", "2026-W01")
        self.assertEqual((first, following), ("2025-12-29", "2026-01-05"))

    def test_month_handles_december_year_rollover_and_leap_months(self):
        self.assertEqual(self.bounds("month", "2026-12")[:2], ("2026-12-01", "2027-01-01"))
        self.assertEqual(self.bounds("month", "2024-02")[:2], ("2024-02-01", "2024-03-01"))

    def test_invalid_periods_are_rejected(self):
        for period_type, period_value in (("week", "2026-W54"), ("week", "2026-52"),
                                          ("month", "2026-13"), ("month", "2026-2"),
                                          ("year", "2026")):
            with self.subTest(period_type=period_type, period_value=period_value):
                with self.assertRaises(ValueError):
                    self.bounds(period_type, period_value)


class IndividualAttendanceExportSourceTests(unittest.TestCase):
    def test_export_route_is_admin_only_and_scopes_all_queries_to_selected_user_and_period(self):
        route = function_node("export_person_attendance")
        decorator_names = []
        for item in route.decorator_list:
            if isinstance(item, ast.Name):
                decorator_names.append(item.id)
            elif isinstance(item, ast.Call):
                if isinstance(item.func, ast.Name):
                    decorator_names.append(item.func.id)
                elif isinstance(item.func, ast.Attribute):
                    decorator_names.append(item.func.attr)
        self.assertIn("admin_required", decorator_names)
        source = ast.get_source_segment(APP_TEXT, route)
        self.assertIn("WHERE user_id=? AND work_date>=? AND work_date<?", source)
        self.assertIn("WHERE requester_id=? AND status='Approved' AND start_date<? AND end_date>=?", source)
        self.assertIn("location_verified", source)
        self.assertIn("approved_leave_days", source)

    def test_admin_attendance_page_has_weekly_and_monthly_download_forms(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        template = env.get_template("admin_attendance.html")
        source = (ROOT / "templates" / "admin_attendance.html").read_text(encoding="utf-8")
        self.assertIn("url_for('export_person_attendance')", source)
        self.assertIn('name="period_type" value="week"', source)
        self.assertIn('name="period_type" value="month"', source)
        self.assertIn('type="week" name="period_value"', source)
        self.assertIn('type="month" name="period_value"', source)
        # Jinja compilation is checked; the page still includes the existing monthly dashboard.
        self.assertIn("No Intern or Executive accounts", source)
        self.assertIn("Monthly summary", source)


if __name__ == "__main__":
    unittest.main()
