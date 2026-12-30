"""Shared test setup for project-owned Jinja filters."""

from jinja2.defaults import DEFAULT_FILTERS

# Static template-parser tests use a plain Jinja Environment rather than Flask's
# configured environment. Register a no-op test implementation so project filters
# are recognised during compilation without coupling those tests to the web app.
DEFAULT_FILTERS.setdefault("inr", str)
