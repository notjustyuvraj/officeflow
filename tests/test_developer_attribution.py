from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DeveloperAttributionTests(unittest.TestCase):
    def test_shared_layout_contains_author_metadata_and_footer_credit(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn('<meta name="author" content="Yuvraj Jha">', base)
        self.assertIn('Designed &amp; Developed by <strong>Yuvraj Jha</strong>', base)

    def test_login_screen_contains_discreet_developer_credit(self):
        login = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")
        self.assertIn('login-developer-credit', login)
        self.assertIn('Yuvraj Jha', login)

    def test_primary_python_entry_has_non_executable_credit_comment(self):
        app = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn('# NFED application designed and developed by Yuvraj Jha.', app)


if __name__ == "__main__":
    unittest.main()
