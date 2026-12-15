"""Regression checks for Google Maps office pin and directions shortcuts."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]


class GoogleMapsLocationTests(unittest.TestCase):
    def test_app_builds_official_google_maps_search_and_directions_urls(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("https://www.google.com/maps/search/?api=1&query=", source)
        self.assertIn("https://www.google.com/maps/dir/?api=1&destination=", source)
        self.assertIn("google_maps_search_url(settings[\"latitude\"], settings[\"longitude\"])", source)
        self.assertIn("google_maps_directions_url(settings[\"latitude\"], settings[\"longitude\"])", source)

    def test_admin_office_settings_shows_saved_pin_and_live_map_link_controls(self):
        source = (ROOT / "templates" / "office_settings.html").read_text(encoding="utf-8")
        self.assertIn('id="office-google-maps-link"', source)
        self.assertIn('id="office-google-directions-link"', source)
        self.assertIn("encodeURIComponent(`${lat.toFixed(7)},${lng.toFixed(7)}`)", source)
        self.assertIn("Open pin in Google Maps", source)
        self.assertIn("Get directions", source)
        self.assertIn("getCurrentPosition", source)


    def test_office_settings_renders_with_and_without_saved_coordinates(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        env.globals.update(
            url_for=lambda endpoint, **values: "/" + endpoint,
            csrf_token=lambda: "test-token",
            get_flashed_messages=lambda with_categories=False: [],
        )
        template = env.get_template("office_settings.html")
        admin = SimpleNamespace(user=SimpleNamespace(role="admin", full_name="Office Admin"))
        for configured in (False, True):
            settings = SimpleNamespace(
                office_name="Main Office", latitude=28.5 if configured else None,
                longitude=77.4 if configured else None, radius_m=150, max_accuracy_m=100,
            )
            html = template.render(
                g=admin, settings=settings, configured=configured, today_pin="123456",
                google_maps_url="https://www.google.com/maps/search/?api=1&query=28.5000000%2C77.4000000" if configured else None,
                google_directions_url="https://www.google.com/maps/dir/?api=1&destination=28.5000000%2C77.4000000" if configured else None,
            )
            self.assertIn("Office check-in settings", html)
            if configured:
                self.assertIn("Open pin in Google Maps", html)
                self.assertIn("Get directions", html)
            else:
                self.assertIn("No office coordinates saved yet", html)

    def test_intern_dashboard_shows_office_map_and_directions_when_configured(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        env.globals["url_for"] = lambda endpoint, **values: "/" + endpoint
        env.globals["csrf_token"] = lambda: "test-token"
        env.globals["get_flashed_messages"] = lambda with_categories=False: []
        template = env.get_template("intern_dashboard.html")
        html = template.render(
            g=SimpleNamespace(user=SimpleNamespace(full_name="Test Intern", role="intern")),
            attendance=None, reports=[], meetings=[], tasks=[], today="2026-12-07",
            office_configured=True, office_radius=150, office_name="Main Office",
            office_maps_url="https://www.google.com/maps/search/?api=1&query=28.5000000%2C77.4000000",
            office_directions_url="https://www.google.com/maps/dir/?api=1&destination=28.5000000%2C77.4000000",
        )
        self.assertIn("View office on Google Maps", html)
        self.assertIn("Get directions", html)
        self.assertIn("28.5000000%2C77.4000000", html)


if __name__ == "__main__":
    unittest.main()
