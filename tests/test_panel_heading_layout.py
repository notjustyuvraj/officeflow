import unittest
from pathlib import Path


class TablePanelHeadingLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = (Path(__file__).resolve().parents[1] / "static" / "style.css").read_text(encoding="utf-8")

    def test_table_panel_heading_has_internal_spacing(self):
        self.assertIn(".table-panel > .panel-heading", self.css)
        self.assertIn("padding: 20px 22px 16px", self.css)

    def test_eyebrow_has_safe_line_height_and_spacing(self):
        self.assertIn("line-height: 1.4", self.css)
        self.assertIn("letter-spacing: 1.55px", self.css)

    def test_table_begins_cleanly_after_heading(self):
        self.assertIn(".table-panel > .panel-heading + .table-wrap", self.css)
        self.assertIn("margin-top: 0", self.css)

    def test_mobile_heading_spacing_is_defined(self):
        self.assertIn("@media (max-width: 700px)", self.css)
        self.assertIn("padding: 16px 15px 13px", self.css)

    def test_stylesheet_url_is_versioned_to_avoid_stale_browser_cache(self):
        base = (Path(__file__).resolve().parents[1] / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("filename='style.css', v='2.12.36'", base)


if __name__ == "__main__":
    unittest.main()
