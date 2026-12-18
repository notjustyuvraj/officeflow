# Changelog

## 2.12.8 — Performance and clean-source update

- Added a bounded PostgreSQL connection pool to reuse TLS/database connections.
- Skipped per-request user lookups for public static assets and the health endpoint.
- Loaded unread-notification count in the existing authenticated-user query.
- Removed the setup-state query from authenticated page renders.
- Made page-view analytics opt-in (disabled by default) to avoid a synchronous database write on every GET. Search analytics remain available.
- Cached Admin daily housekeeping checks per process/day rather than repeating them on every Admin page.
- Consolidated Admin dashboard KPI counts into one SQL statement.
- Added composite indexes for common attendance, report, task, meeting, startup, milestone and analytics queries.
- Enabled one-week cache headers for versioned static assets.
- Updated a stale UI regression test to assert the approved NFED navy/magenta/black palette without gold.
- Added `.env.example` and performance documentation.

No database records were edited by preparing this source package. New indexes are additive and are created by the existing schema initialization on the next application start.
