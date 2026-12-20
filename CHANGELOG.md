## 2.12.12 — Responsive sidebar and static asset cache refresh

- Refined the off-canvas workspace sidebar width for narrow screens and added safe-area spacing for mobile devices.
- Kept navigation links independently scrollable on short screens so every role-available function remains reachable.
- Added dynamic viewport-height handling for mobile browser chrome and short landscape displays.
- Bumped shared asset query versions so browsers on other devices request the current responsive stylesheet instead of a stale cached copy.
- Added regression checks for the responsive drawer and synchronized Vercel/static CSS copies.

## 2.12.11 — Admin / Executive operational parity

- Admin and Executive now share operational dashboard, startup portfolio, founder and mentor management, startup request handling, meetings, attendance review, reports, task management, inventory, documents, support and operational analytics.
- Executive remains excluded from privileged account administration, office geofence/PIN settings, audit-log administration, email-delivery administration, full exports, backup/restore and destructive system recovery.
- Startup request route permissions and navigation were aligned; operational UI controls now match server-side access.
- Both roles can view/manage all operational meetings and tasks; Executive cannot review their own daily report.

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
