import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BrandIdentityTests(unittest.TestCase):
    def test_nfed_logo_assets_exist(self):
        images = ROOT / "static" / "images"
        for filename in (
            "nfed-official-logo.webp",
            "nfed-app-icon.png",
            "nfed-favicon.png",
        ):
            with self.subTest(filename=filename):
                self.assertTrue((images / filename).is_file())

    def test_base_uses_user_supplied_nfed_logo(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("nfed-official-logo.webp", base)
        self.assertIn("nfed-favicon.png", base)
        self.assertIn("nfed-app-icon.png", base)
        self.assertIn("Navrachna Foundation", base)

    def test_login_uses_user_supplied_nfed_logo(self):
        login = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")
        self.assertIn("nfed-official-logo.webp", login)
        self.assertIn("Where Ideas, Take Flight.", login)
        self.assertIn("login-brand", login)

    def test_requested_palette_is_defined_and_gold_is_removed(self):
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn("--navy:#2D3755", css)
        self.assertIn("--blue:#BC347E", css)
        self.assertIn("--brand-black:#111111", css)
        self.assertNotIn("--gold", css)
        self.assertNotIn("#D6AD50", css)
        self.assertNotIn("#E8C878", css)


if __name__ == "__main__":
    unittest.main()
