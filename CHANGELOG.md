# Changelog

## 2.12.11 — Leave management

- Added leave requests for Interns and Executives, with date validation, full-day/half-day options, reasons and optional supporting files.
- Added request history, pending-request cancellation, reviewer comments, and status notifications.
- Admin can review Intern and Executive requests; Executives can review Intern requests only. Requesters cannot approve their own requests.
- Added leave-aware Admin attendance summaries and dashboard reporting.
- Added audit events, Supabase/local attachment storage, and backup/restore support for leave data and attachments.
- Added additive SQLite/PostgreSQL schema creation. Cloud deployments with `OFFICEFLOW_SKIP_DB_INIT=true` must apply `migrations/20261221_add_leave_management.sql` once before deployment.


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
