from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PerformanceOptimizationTests(unittest.TestCase):
    def setUp(self):
        self.app = (ROOT / "app.py").read_text(encoding="utf-8")

    def test_postgres_connection_pool_dependency_and_adapter_exist(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("psycopg-pool>=3.2,<4.0", requirements)
        self.assertIn("ConnectionPool(", self.app)
        self.assertIn("self.pool.putconn(self.raw)", self.app)

    def test_static_assets_and_health_probes_skip_user_lookup(self):
        self.assertIn('request.endpoint == "static" or request.path == "/health"', self.app)

    def test_unread_count_is_loaded_with_user_and_not_separate_context_query(self):
        self.assertIn("AS unread_notification_count", self.app)
        self.assertIn('user["unread_notification_count"] if user else 0', self.app)

    def test_usage_analytics_collection_is_removed(self):
        self.assertNotIn("record_page_view", self.app)
        self.assertNotIn("log_analytics", self.app)
        self.assertNotIn("INSERT INTO analytics_events", self.app)

    def test_admin_dashboard_uses_single_metrics_query(self):
        section = self.app.split('def admin_dashboard():', 1)[1].split('@app.route("/admin/interns"', 1)[0]
        self.assertIn("Scalar subqueries fetch all KPI counts in one database round trip", section)
        self.assertIn("metrics = db.execute(", section)

    def test_housekeeping_checks_are_cached_per_day(self):
        self.assertIn("_ADMIN_HOUSEKEEPING_DAY", self.app)
        self.assertIn("_ADMIN_HOUSEKEEPING_LOCK", self.app)

    def test_static_assets_receive_browser_cache_lifetime(self):
        self.assertIn("SEND_FILE_MAX_AGE_DEFAULT=604800", self.app)


if __name__ == "__main__":
    unittest.main()
