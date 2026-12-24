"""Regression tests for OfficeFlow's interactive 2.8 UI refresh."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]


def make_env():
    env = Environment(loader=FileSystemLoader(str(ROOT / "templates")), autoescape=True)
    env.globals.update(
        url_for=lambda endpoint, **values: "/" + endpoint + ("?view=1" if values else ""),
        csrf_token=lambda: "csrf-test-token",
        get_flashed_messages=lambda with_categories=False: [],
    )
    return env


class InteractiveUITests(unittest.TestCase):
    def test_base_template_has_mobile_navigation_and_quick_find(self):
        source = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn('id="nav-toggle"', source)
        self.assertIn('id="nav-page-search"', source)
        self.assertIn('id="nav-links"', source)
        self.assertIn('id="app-sidebar"', source)
        self.assertIn('id="sidebar-backdrop"', source)
        self.assertIn('id="profile-toggle"', source)
        self.assertIn('id="profile-menu"', source)
        self.assertIn("nav-search-hint", source)
        self.assertIn("flash-dismiss", source)
        self.assertIn("aria-expanded", source)
        header = source.split('<header class="topbar">', 1)[1].split('</header>', 1)[0]
        self.assertNotIn('id="nav-links"', header)
        self.assertIn('class="topbar-search"', header)
        self.assertIn('class="profile-trigger"', header)
        self.assertIn('class="app-sidebar"', source)

        env = make_env()
        base = env.get_template("base.html")
        for role, expected_min_links in (("admin", 13), ("intern", 4), ("executive", 4), ("founder", 2), ("mentor", 2)):
            html = base.render(g=SimpleNamespace(user=SimpleNamespace(role=role, full_name="Test User")))
            header = html.split('<header class="topbar">', 1)[1].split('</header>', 1)[0]
            self.assertIn('class="topbar-search"', header)
            self.assertIn('class="profile-trigger"', header)
            self.assertNotIn('id="nav-links"', header)
            self.assertIn('class="app-sidebar"', html)
            self.assertGreaterEqual(html.count('data-nav-label='), expected_min_links)

    def test_sidebar_navigation_supports_horizontal_scrolling_for_long_labels(self):
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".app-sidebar .nav-links", css)
        nav_rule = css.split(".app-sidebar .nav-links{", 1)[1].split("}", 1)[0]
        self.assertIn("overflow-x:auto", nav_rule)
        self.assertIn("overflow-y:auto", nav_rule)
        link_rule = css.split(".app-sidebar .nav-links a{", 1)[1].split("}", 1)[0]
        self.assertIn("width:max-content", link_rule)
        self.assertIn("white-space:nowrap", link_rule)

    def test_task_page_renders_board_filters_and_permission_aware_status_form(self):
        env = make_env()
        template = env.get_template("tasks.html")
        task = SimpleNamespace(
            id=4, title="Prepare founder deck", description="Update the pitch presentation", status="In Progress",
            priority="High", due_date="2026-12-20", assignee_name="Test Staff", startup_name="Demo Startup"
        )
        html = template.render(
            g=SimpleNamespace(user=SimpleNamespace(role="intern")), tasks=[task],
        )
        for marker in ('id="task-board"', 'data-task-filter="all"', 'data-task-filter="open"',
                       'id="task-search"', 'data-drop-status="In Progress"', 'name="csrf_token"',
                       'name="status"', 'task-card-title'):
            self.assertIn(marker, html)
        self.assertIn("Submitted", html)
        self.assertNotIn('value="Completed"', html)

    def test_meetings_page_renders_list_and_calendar_view(self):
        env = make_env()
        template = env.get_template("meetings.html")
        meeting = SimpleNamespace(
            id=7, title="Internal sync", meeting_date="2026-12-18", start_time="10:00", end_time="10:30",
            is_startup=False, nda_required=False, created_by=1, agenda="Team planning", location="Office", status="Scheduled"
        )
        html = template.render(
            g=SimpleNamespace(user=SimpleNamespace(role="admin", id=1)), meetings=[meeting],
            selected_type="all", search="", sort="newest",
        )
        for marker in ('data-meeting-view="list"', 'data-meeting-view="calendar"',
                       'id="meeting-calendar-grid"', 'data-meeting-date="2026-12-18"',
                       'id="calendar-prev"', 'id="calendar-next"'):
            self.assertIn(marker, html)
        self.assertIn("Internal sync", html)

    def test_dashboard_templates_include_data_driven_analytics_and_map(self):
        admin = (ROOT / "templates" / "admin_dashboard.html").read_text(encoding="utf-8")
        staff = (ROOT / "templates" / "intern_dashboard.html").read_text(encoding="utf-8")
        route = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("attendance_rate", admin)
        self.assertIn("task_status_counts", admin)
        self.assertIn("office_map_embed_url", staff)
        self.assertIn("task_completion", staff)
        self.assertIn("def google_maps_embed_url", route)
        self.assertIn("task_total=task_total", route)

    def test_design_uses_nfed_background_and_requested_palette(self):
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn("--navy:#2D3755", css)
        self.assertIn("--brand-highlight:#BC347E", css)
        self.assertIn("--brand-black:#111111", css)
        self.assertNotIn("--gold", css)
        self.assertIn("nfed-coworking-space.webp", css)
        self.assertIn("task-board", css)
        self.assertIn("meeting-calendar-grid", css)
        self.assertIn("@media(max-width:700px)", css)


if __name__ == "__main__":
    unittest.main()
