from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RepositoryHygieneTests(unittest.TestCase):
    def test_gitignore_excludes_secrets_and_local_user_data(self):
        content = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for required in (
            ".env", ".env.*", "!.env.example", ".venv/", "__pycache__/",
            "instance/", "uploads/", "backups/", "*.db", "*.sqlite3", "*.log", "*.zip",
        ):
            with self.subTest(pattern=required):
                self.assertIn(required, content)

    def test_env_example_contains_no_filled_secret_placeholders(self):
        content = (ROOT / ".env.example").read_text(encoding="utf-8")
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            if key in {"SECRET_KEY", "DATABASE_URL", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "INITIAL_ADMIN_SETUP_TOKEN", "SMTP_PASSWORD", "SMTP_USER", "SMTP_FROM", "SMTP_HOST", "OFFICEFLOW_BASE_URL"}:
                with self.subTest(key=key):
                    self.assertEqual(value.strip(), "")

    def test_run_script_checks_python_version_and_all_direct_runtime_imports(self):
        content = (ROOT / "run.bat").read_text(encoding="utf-8")
        self.assertIn("(3, 10)", content)
        for module in ("flask", "dotenv", "psycopg", "psycopg_pool", "supabase", "cryptography"):
            with self.subTest(module=module):
                self.assertIn(module, content)

    def test_github_ci_installs_requirements_and_runs_unittest_suite(self):
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("pip install -r requirements.txt", workflow)
        self.assertIn("python -m unittest discover -s tests -v", workflow)

    def test_local_dev_server_defaults_to_loopback(self):
        app_source = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn('os.environ.get("HOST", "127.0.0.1")', app_source)

    def test_no_local_environment_file_or_database_is_in_source_tree(self):
        self.assertFalse((ROOT / ".env").exists())
        for path in ROOT.rglob("*"):
            if not path.is_file():
                continue
            self.assertNotIn(path.name, {"officeflow.db", "secret_key.txt"})
            self.assertFalse(path.suffix.lower() in {".sqlite", ".sqlite3", ".db"})


if __name__ == "__main__":
    unittest.main()
