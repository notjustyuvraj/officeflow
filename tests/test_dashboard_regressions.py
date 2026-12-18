"""Static regression checks for intern attendance and the incubation dashboard UI."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]


class DashboardRegressionTests(unittest.TestCase):
    def test_intern_checkin_button_is_always_rendered_before_office_configuration_check(self):
        source = (ROOT / "templates" / "intern_dashboard.html").read_text(encoding="utf-8")
        self.assertIn('id="office-checkin-button"', source)
        self.assertIn("data-office-configured=\"{{ 'true' if office_configured else 'false' }}\"", source)
        self.assertIn("{% if not office_configured %}disabled aria-disabled=\"true\"{% endif %}", source)
        self.assertIn("Office check-in is not configured. Please ask your administrator", source)
        # The form must not be hidden inside an office_configured-only template branch.
        self.assertNotIn("{% if office_configured %}\n      <form id=\"office-checkin-form\"", source)

    def test_intern_checkin_button_renders_for_configured_and_unconfigured_offices(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        env.globals["url_for"] = lambda endpoint, **values: "/" + endpoint
        env.globals["csrf_token"] = lambda: "test-token"
        env.globals["get_flashed_messages"] = lambda with_categories=False: []
        template = env.get_template("intern_dashboard.html")
        context = {
            "g": SimpleNamespace(user=SimpleNamespace(full_name="Test Intern", role="intern")),
            "attendance": None, "reports": [], "meetings": [], "tasks": [], "today": "2026-12-04",
        }
        for configured in (False, True):
            html = template.render(**context, office_configured=configured)
            self.assertIn('id="office-checkin-button"', html)
            if configured:
                self.assertNotIn('id="office-checkin-button" type="button" disabled', html)
            else:
                self.assertIn('id="office-checkin-button" type="button" disabled', html)
                self.assertIn("your administrator must configure the office location", html.lower())

    def test_location_request_is_directly_inside_button_click_handler(self):
        source = (ROOT / "templates" / "intern_dashboard.html").read_text(encoding="utf-8")
        click_at = source.index("button.addEventListener('click'")
        request_at = source.index("navigator.geolocation.getCurrentPosition", click_at)
        self.assertLess(click_at, request_at)
        self.assertIn("window.isSecureContext", source)
        self.assertIn("the browser should ask you to allow location if it has not asked before", source)

    def test_admin_dashboard_includes_incubation_reference_sections(self):
        source = (ROOT / "templates" / "admin_dashboard.html").read_text(encoding="utf-8")
        route = (ROOT / "app.py").read_text(encoding="utf-8")
        for label in ("STARTUP JOURNEY", "ANNOUNCEMENTS &amp; NOTICES", "SUPPORT NETWORK", "FOCUS AREAS"):
            self.assertIn(label, source)
        for value in ("startup_stage_counts", "journey_stages", "sector_rows", "mentored_startups"):
            self.assertIn(value, route)

    def test_visuals_use_local_nfed_background_and_requested_palette(self):
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn("nfed-coworking-space.webp", css)
        self.assertIn("--navy:#2D3755", css)
        self.assertIn("--brand-highlight:#BC347E", css)
        self.assertIn("--brand-black:#111111", css)
        self.assertNotIn("--gold", css)
        self.assertNotIn("#D6AD50", css)
        self.assertTrue((ROOT / "static" / "images" / "nfed-coworking-space.webp").exists())


if __name__ == "__main__":
    unittest.main()
