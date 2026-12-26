"""Responsive alignment and layout consistency regression checks."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AlignmentConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        cls.public_css = (ROOT / "public" / "static" / "style.css").read_text(encoding="utf-8")
        cls.base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        cls.attendance = (ROOT / "templates" / "admin_attendance.html").read_text(encoding="utf-8")

    def test_public_and_flask_stylesheets_are_identical(self):
        self.assertEqual(self.css, self.public_css)

    def test_page_and_panel_content_can_shrink_without_overflow(self):
        self.assertIn(".page-wrap > *, .panel, .stat-card, .startup-card, .insight-panel { min-width: 0; }", self.css)
        self.assertIn(".page-heading > div:first-child {\n  flex: 1 1 420px;\n  min-width: 0;", self.css)
        self.assertIn("form select, form textarea", self.css)

    def test_tables_use_one_shared_spacing_rule(self):
        self.assertIn(".table-wrap th, .table-wrap td {\n  padding: 12px 14px;\n  vertical-align: middle;", self.css)
        self.assertIn(".table-wrap {\n  max-width: 100%;\n  overflow-x: auto;", self.css)

    def test_common_forms_use_minmax_grid_tracks_at_responsive_breakpoints(self):
        self.assertIn(".form-grid {\n  grid-template-columns: repeat(3, minmax(0, 1fr));", self.css)
        self.assertIn("@media (max-width: 1000px) {\n  .form-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }", self.css)
        self.assertIn(".form-grid, .attendance-export-grid { grid-template-columns: minmax(0, 1fr); }", self.css)

    def test_admin_attendance_export_forms_stack_on_mobile(self):
        self.assertIn('<div class="attendance-export-grid">', self.attendance)
        self.assertNotIn("grid-template-columns:repeat(2,minmax(0,1fr))", self.attendance)
        self.assertEqual(self.attendance.count('class="form-stack attendance-export-form"'), 2)
        self.assertIn(".attendance-export-form {", self.css)

    def test_css_cache_version_matches_release(self):
        self.assertIn("filename='style.css', v='2.12.36'", self.base)


if __name__ == "__main__":
    unittest.main()
