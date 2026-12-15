import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BrandIdentityTests(unittest.TestCase):
    def test_primary_and_reverse_wordmarks_exist(self):
        images = ROOT / "static" / "images"
        self.assertTrue((images / "officeflow-logo-primary.svg").is_file())
        self.assertTrue((images / "officeflow-logo-reverse.svg").is_file())

    def test_symbol_app_icon_and_favicon_exist(self):
        images = ROOT / "static" / "images"
        for filename in (
            "officeflow-symbol.svg",
            "officeflow-symbol-reverse.svg",
            "officeflow-app-icon.svg",
            "officeflow-app-icon.png",
            "favicon.svg",
            "favicon.png",
        ):
            with self.subTest(filename=filename):
                self.assertTrue((images / filename).is_file())

    def test_base_uses_reverse_logo_and_favicon(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("officeflow-logo-reverse.svg", base)
        self.assertIn("images/favicon.svg", base)
        self.assertIn("officeflow-symbol-reverse.svg", base)
        self.assertIn("officeflow-app-icon.png", base)
        self.assertIn("v='2.12.3'", base)

    def test_login_hero_uses_brand_wordmark(self):
        login = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")
        self.assertIn("officeflow-logo-reverse.svg", login)
        self.assertIn("login-brand", login)

    def test_brand_palette_is_defined_in_stylesheet(self):
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn("--navy:#102B55", css)
        self.assertIn("--gold:#D6AD50", css)
        self.assertIn(".brand-logo", css)


if __name__ == "__main__":
    unittest.main()
