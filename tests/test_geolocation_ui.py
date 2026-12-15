"""Static regression checks for mobile geolocation permission requests."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class GeolocationUiTests(unittest.TestCase):
    def test_intern_checkin_requests_location_directly_from_button_tap(self):
        source = (ROOT / "templates" / "intern_dashboard.html").read_text(encoding="utf-8")
        click_at = source.index("button.addEventListener('click'")
        request_at = source.index("navigator.geolocation.getCurrentPosition", click_at)
        pin_check_at = source.index("pinInput.checkValidity()", request_at)
        self.assertIn("window.isSecureContext", source)
        self.assertIn("navigator.permissions.query({ name: 'geolocation' })", source)
        self.assertIn("http://192.168.x.x:5000", source)
        self.assertIn("https://", source)
        self.assertIn("Permissions-Policy", (ROOT / "app.py").read_text(encoding="utf-8"))
        self.assertLess(click_at, request_at)
        self.assertLess(request_at, pin_check_at, "GPS request must happen before PIN validation")
        self.assertIn("not inside WhatsApp/Instagram", source)
        self.assertIn("Location permission is already allowed", source)

    def test_admin_location_setup_requests_location_directly_from_button_tap(self):
        source = (ROOT / "templates" / "office_settings.html").read_text(encoding="utf-8")
        click_at = source.index("button.addEventListener('click'")
        request_at = source.index("navigator.geolocation.getCurrentPosition", click_at)
        self.assertLess(click_at, request_at)
        self.assertIn("window.isSecureContext", source)
        self.assertIn("navigator.permissions.query({ name: 'geolocation' })", source)
        self.assertIn("http://192.168.x.x:5000", source)


if __name__ == "__main__":
    unittest.main()
