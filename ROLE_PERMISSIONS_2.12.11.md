# OfficeFlow 2.12.11 — Role permissions

## Admin and Executive shared operational permissions

Both roles can use the organisation operations dashboard, startup directory and profiles, founder portal account management, mentor account management and assignment, startup requirement/meeting request queue, internal and startup meetings, staff attendance overview, daily report review, full task board and assignment, inventory management, shared document upload/delete, support-ticket management, help-centre publishing and operational analytics.

Executives retain their personal workspace, office check-in/out, personal attendance history and daily report submission links.

## Admin-only permissions

- Create, disable and manage Intern and Executive accounts.
- Change office geofence, location and check-in PIN settings.
- View the complete audit log.
- Manage email-delivery queue/retry operations.
- Access full organisational exports.
- Download, restore and manage database backups.

## Guardrails

- Executive cannot review their own daily report.
- Founders and Mentors remain limited to their own startup/assigned startup workflows.
- Interns retain their own attendance, reports, tasks, meeting and inventory-request workflows.
- Both Admin and Executive actions continue to be recorded with the acting user's ID and role in the audit log.
- No database migration is required for this permission update.
