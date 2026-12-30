# Changelog

## 2.12.40 — Rent & Billing Management
- Added Admin rent-period management with per-startup period dates, due dates, charges and configurable late fees.
- Added Founder payment submissions with receipt uploads and Admin verification.
- Added oldest-outstanding-first payment allocation and advance-credit balances for future rent.
- Added daily in-app reminders from five days before through five days after the due date.
- Added cycle-end late-fee processing after the five-day grace period, subject to the configured fee.
- Added rent ledgers and receipt files to backup/restore workflows.
- Secured rent ledger tables with PostgreSQL row-level security and server-only access.
- Made payment review and late-fee application safe against overlapping Admin/cron requests.


## 2.12.39 — Internal rent module implementation
- Initial Rent & Billing scaffolding was integrated and superseded by the hardened 2.12.40 release.

## 2.12.38 — Permanent startup deletion
- Added an Admin-only, CSRF-protected permanent-delete action to the Startup Portfolio, available for active and archived startups.
- Permanently removes the startup row and its milestones, requirements, meeting requests, startup-tagged tasks, startup meetings, founder profile rows and document metadata.
- Removes startup profile documents and startup-meeting attachments from configured private storage after the database transaction commits.
- Deactivates and detaches linked founder login accounts while preserving those separate user rows and unrelated attendance/report history.
- Retains a minimal deletion audit event without retaining the startup name; older startup-specific audit payloads are cleared.
- No schema migration or new environment variable is required.

## 2.12.36 — Safe account and startup removal
- Admin can remove/restore intern, executive and mentor access while preserving historical records.
- Admin can archive startups; linked founder sign-ins are deactivated and operational history/documents are retained.
- All removal actions are CSRF-protected POST actions with confirmation prompts and audit entries.
- No hard deletes or database migrations are introduced.

# NFED changelog

## 2.12.35 — Calendar-based Task Workboard filters

- Added due-date filters to the Task Workboard: overdue, today, this week, next week, this month, custom date range, and tasks without a due date.
- Combined date filtering with the existing search, status, and priority filters.
- Updated visible task totals, Kanban column counts, and empty-state messages to reflect active filters.
- Date windows use the browser's local calendar; weeks run Monday through Sunday.
- No database, task assignment, task status, role permission, or drag-and-drop behavior changes.


## 2.12.34 — Developer attribution

- Added “Designed & Developed by Yuvraj Jha” to the shared application footer and the sign-in form.
- Added `meta name="author"` to shared page metadata and a non-executable attribution comment to the primary Python entry point.
- Updated the static asset cache version to 2.12.34.
- No routes, authentication, permissions, database structures, environment variables or business logic changed.


## 2.12.33 — Daily attendance date search

- Added an Admin attendance date selector that displays everyone with a recorded check-in on the selected date directly on the page.
- Daily results include staff name, role, check-in/check-out, recorded hours, office verification and distance where available.
- The daily search is read-only and adds no download/export action; existing attendance summaries and exports remain unchanged.
- Invalid date query values are rejected, and date/month selections are preserved when switching between the daily search and monthly summary.

## 2.12.32 — Branding-only rename

- Replaced the visible “OfficeFlow” product name with “NFED” in page titles, help text, attendance/location guidance, account messages, email copy, and authenticator setup labels.
- Updated the current deployment/readme and setup-guide wording to use NFED as the product name.
- Kept all routes, handlers, database schemas, data, permissions, environment-variable names, storage bucket names, backup formats, and deployment identifiers unchanged.
- No schema migration is required. A one-time data-only SQL update is included for existing system help articles.

## 2.12.31 — Individual attendance exports

- Added an Admin-only weekly attendance CSV export for a selected Intern or Executive, using ISO weeks (Monday through Sunday).
- Added an Admin-only monthly attendance CSV export for a selected Intern or Executive.
- Each report includes the person's identity, report dates, present-day count, total recorded hours, missing check-outs, approved leave totals, daily check-in/check-out details, and office-location verification details. Approved leave entries are listed separately.
- Added server-side validation for staff selection and week/month values; exports remain restricted to Admin accounts and are scoped to one selected person and period.
- No database migration is required. The existing all-staff attendance CSV and monthly attendance dashboard are unchanged.

# Changelog

## 2.12.29 — Remove unused admin modules

- Removed the Admin sidebar entries and routes for Audit log, Email delivery, Analytics and Privacy, along with their page templates.
- Retired optional notification-email queuing, retry controls and dispatcher; in-app notifications continue to work. SMTP remains available for password-reset messages.
- Removed page-view/search analytics collection and analytics storage. Added a migration for existing Supabase databases that run with `OFFICEFLOW_SKIP_DB_INIT=true`.
- Kept internal security event records for sensitive identity-document and bank-detail access; these records are no longer exposed through an Admin audit-log page.
- Kept the operational charts and KPIs already shown on role dashboards.

## 2.12.28 — Sidebar horizontal scrolling for long navigation labels

- Added horizontal scrolling to the workspace sidebar navigation while retaining vertical scrolling.
- Long navigation labels stay on a single line and can be fully viewed by scrolling horizontally; icons remain aligned with their labels.
- Updated static asset cache-busting version to 2.12.28.
- No database schema changes or Supabase migration are required.

## 2.12.27 — Procurement items automatically feed Inventory

- Office Orders now support optional item lines, including existing catalogue items or new item name/category/description entries.
- Purchase Orders now allow new items to be entered directly; the application creates/reuses the matching Inventory catalogue entry with zero opening stock.
- When an approved Office Order is linked to a Purchase Order, its item lines automatically pre-fill the PO form; lines remain editable before saving.
- Office Order print/PDF documents include their authorised item lines.
- Accepted quantities on Goods Received Notes remain the only operation that increases inventory stock. Office Orders, Draft/Approved/Sent POs and rejected quantities do not increase stock.
- Added `inventory_office_order_items` migration and included it in backup/restore and local-to-Supabase migration order.

## 2.12.26 — Inventory descriptions and search

- Added an optional item description (up to 1,000 characters) when Admins / Executives add or edit inventory items.
- Displays saved descriptions beneath item names in the manager inventory register and the staff item catalogue.
- Added live search to both the Admin / Executive master list and the staff catalogue; searches item name, category and description without a page reload.
- Added an additive Supabase migration, `migrations/20261224_inventory_item_descriptions.sql`; existing items are preserved with a blank description.

## 2.12.25 — Manual assignees

- Kept the existing registered OfficeFlow user selection for task assignment.
- Added a manual assignee option for any person outside the user list, with free-text name, contact and department fields.
- Added the same manual option for meeting action items.
- Manual assignees do not need an OfficeFlow account and do not receive in-app notifications; the task remains visible to the administrator and the manager who created it.
- Added assignee details to the Admin task CSV export. Contact and department details appear in the task detail view only to the Admin or the Executive who created that task.
- Apply `migrations/20261224_manual_task_assignees.sql` in Supabase SQL Editor before deploying when `OFFICEFLOW_SKIP_DB_INIT=true`.

## 2.12.24 — Optimized inventory photos and full-size preview
- Compress newly uploaded item photos to WebP (maximum 1800px, quality 82).
- Generate 320px WebP thumbnails for faster inventory list and catalogue loading.
- Display the thumbnail beside the item name. Clicking it opens the full optimized image in a new browser tab.
- Added `scripts/optimize_inventory_images.py` to convert existing item photos and create thumbnails after deployment.
- No database migration required.

# Changelog

## 2.12.23 — Inventory item images

- Added an optional JPG, PNG or WEBP image upload to the Admin / Executive inventory item form, alongside item name, category and opening stock quantity.
- Added item image thumbnails to the manager stock register and the Intern item catalogue. Images are served through an authenticated, role-checked route.
- Validates image extension, file signature and a 3 MB size limit. New uploads replace the previous image; managers can also remove an existing image.
- Stores image bytes in the existing private `officeflow-uploads` Supabase Storage bucket (or local uploads in SQLite mode), not in database rows.
- Added an additive Supabase migration and image backup / restore / local-to-Supabase migration support. Existing inventory items remain unchanged and may have no image.

## 2.12.22 — Staff Aadhaar document uploads

- Retired the previous in-person Aadhaar Secure QR / UIDAI credential approval queue and removed the approval gate.
- Intern onboarding now requires academic results, stipend bank details and an Aadhaar document upload; Executive accounts submit their own document from My Profile before their workspace unlocks.
- Added masked Aadhaar (recommended) and full Aadhaar (only where there is a lawful, documented need) document types.
- Added explicit purpose/consent confirmation, PDF/JPG/PNG validation and a 3 MB upload limit.
- Encrypts uploaded file bytes at application level before private Supabase Storage/local upload storage; retains no original filename.
- Added Admin-only staff identity-document register and download route; each download is audit-logged. No approve/reject or authenticity-verification action is provided.
- Added backup/restore and local-to-Supabase migration support for encrypted identity files. Existing Intern academic and bank values are retained; profiles without a document reopen only for the new upload step.
- Added additive Supabase migration `migrations/20261223_staff_identity_documents.sql`.


## 2.12.21 — Intern bank details for stipend and payments

- Added bank account holder, bank name, account number, account type, IFSC and optional branch to the Intern profile completion workflow.
- Validated numeric account numbers, confirmation match and Indian IFSC format on the server. Bank account numbers are encrypted at rest and never prefilled or exposed in the Intern profile form.
- Restricted full bank-detail viewing to Admin accounts. Viewing full details creates an audit event; Executive, Mentor and Founder roles do not receive the full account number.
- Required complete bank details before interns can request final profile verification, and blocked Admin approval if bank fields are missing or invalid.
- Added an additive Supabase migration. Previously completed Intern profiles are reopened once to collect payment details; academic results and identity-check history are preserved.
- Included the new fields in schema initialization, backup/restore and the Intern migration workflow.

## 2.12.20 — Startup team strength

- Added Full-time employees, Part-time employees and Freelancers to the Startup Details 2 section of the profile wizard.
- Added live total team-strength calculation; zero is valid and each category must be explicitly reported by the Founder before profile completion.
- Added Admin / Executive visibility and editing on startup profiles, Founder visibility in the Founder dashboard, and assigned Mentor visibility on Mentor dashboard cards.
- Added bounded non-negative integer validation and an additive Supabase migration. Existing startup details and documents are retained; unreported values remain NULL until supplied. Previously completed Founder profiles are prompted once to confirm team strength before the Founder Portal unlocks again.

## 2.12.19 — Inventory procurement and document registers

- Added an Admin / Executive-only Procurement & Orders workspace inside Inventory, retaining Intern request-only access.
- Added supplier directory, internal Office Orders with submit / approve / reject / close workflow, and supplier-facing Purchase Orders with supplier snapshots, linked approved Office Orders, multiple line items, discount, GST, delivery and payment terms.
- Added Goods Received Notes with partial receipt support, supplier challan attachments, accepted / rejected quantity tracking and rejection reasons. Only accepted quantities increase inventory; a Purchase Order never increases stock by itself.
- Added sequential NFED Office Order, Purchase Order and GRN references based on the financial year, print / Save as PDF layouts, private document downloads, register search and CSV exports.
- Added SQLite / PostgreSQL schema creation, additive Supabase migration, backup / restore support for procurement records and attachments, and local-to-Supabase migration support.
- Added tests for the procurement schema, role boundaries, templates, migration/backup wiring and accepted-only stock logic.

## 2.12.18 — Intern academic profile and identity verification

- Added required Class 10, Class 12 and latest-semester score fields (CGPA or percentage).
- Added Admin-only identity verification queue. Intern workspace unlocks after Admin verifies identity in person.
- Aadhaar numbers and card images are not collected or stored; Admin checks the Aadhaar Secure QR / UIDAI verifiable credential in person with consent.
- Included intern profile records in backups and local-to-Supabase migration.

## 2.12.17 — Social media post request approvals

- Added a dedicated social media post request type to the Founder Portal, with platform selection, campaign title, brief, optional publish date, draft caption, hashtags and creative/reference link.
- Added a separate Social Media Post Requests queue to Admin and Executive Requests. Both roles can move a request into review, approve it or decline it.
- Set a 72-hour approval deadline. Requests still Pending Approval or In Review are automatically marked Auto-approved after the deadline; automatic approval does not publish content.
- Sent in-app notifications to active Admins and Executives when a request is submitted. Starting at 48 hours, reminder notifications repeat every 12 hours until the request is decided or auto-approved.
- Added live in-app toast notifications for newly created notifications, with the notification bell count updated while a user has OfficeFlow open. Email copies are queued when SMTP is configured.
- Added an idempotent secured Vercel Schedule endpoint running every 15 minutes, and an additive Supabase migration for social-post fields and approval metadata.
- Updated the Admin dashboard pending-request count to include social media requests awaiting approval.

## 2.12.16 — StartInUP certificate and startup profile sequence

- Added StartInUP registration / recognition certificate number and private document upload as an optional matched pair. It remains optional while an application is awaiting StartInUP verification; if either item is supplied, the matching item is requested.
- Reordered the startup profile wizard to Step 1 Startup Details 1, Step 2 Company Registration, Step 3 Startup Details 2, and Step 4 Founder Details.
- Added an idempotent Supabase migration for the new certificate number column.
- Existing DPIIT certificate remains a separate field and upload.


## 2.12.13 — Side-by-side startup document uploads

- Arranged startup profile document upload controls in two columns on desktop and tablet layouts.
- Stacked upload controls into one column on narrow/mobile screens for comfortable tapping.
- Kept existing required-document validation, current-file links and upload handling unchanged.
- Bumped versioned static asset URLs to refresh cached stylesheets.


## 2.12.12 — Complete startup profiles and shared founder login

- Added optional extended startup information for Admins and Executives: registered company identity, brand, DPIIT, business/innovation model, funding, website, industry/sub-sector, Udyam, incorporation, tax identifiers and registered address.
- Added structured founder and co-founder profiles with gender, contact, designation, ownership percentage and personal address fields. Two-founder equity must total 100%; a single-founder option is supported.
- Added Founder-only profile completion gate. The linked Founder account must complete required company, ownership and supporting-document information before the Founder Portal unlocks. Incomplete or invalid profiles lose completion status.
- Added one shared Founder login per startup. Both founders use the same username/password and linked account; audit events therefore identify the shared account, not which co-founder performed each action.
- Added private startup document uploads/downloads and database backup/restore plus local-to-Supabase migration support for founder records and uploaded documents.
- PAN, GST, TAN and Aadhaar values are encrypted at rest and are not re-displayed in form fields after saving. Preserve the existing `SECRET_KEY`; changing it makes these encrypted values unreadable.
- Added Supabase migration `migrations/20261221_startup_profile_completion.sql`. Apply it once before deploying where `OFFICEFLOW_SKIP_DB_INIT=true`.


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

## 2.12.15 — 2026-12-22
- Moved every startup supporting-document upload control beside its related company registration or founder field.
- Kept document inputs in the same sequence as the startup profile checklist and document metadata keys.
- Preserved required-document validation, saved-document download links, and single-founder/co-founder visibility.
- Added responsive two-column desktop rows that stack on narrow screens.
- No database migration required.


## 2.12.15 — 2026-12-22
- Rebuilt the detailed startup profile editor as a four-step registration workflow: Startup Details 1, Startup Details 2, Company Registration, and Founder Details.
- Used a structured step navigation, section introductions, clearer field hierarchy, consistent supporting-document upload cards, and a responsive layout.
- Kept the DPIIT number beside its certificate upload and all company/founder documents beside their related fields.
- Added client-side step validation, direct step navigation, co-founder visibility handling, and a live equity-total indicator while preserving the existing server-side completion checks.
- Retained the NFED visual identity; no affiliation with the government portal is implied. No database migration required.

## 2.12.23 — Inventory item images

- Added an optional JPG, PNG or WEBP image upload to the Admin / Executive inventory item form, alongside item name, category and opening stock quantity.
- Added item image thumbnails to the manager stock register and the Intern item catalogue. Images are served through an authenticated, role-checked route.
- Validates image extension, file signature and a 5 MB size limit. New uploads replace the previous image; managers can also remove an existing image.
- Stores image bytes in the existing private `officeflow-uploads` Supabase Storage bucket (or local uploads in SQLite mode), not in database rows.
- Added an additive Supabase migration and image backup / restore / local-to-Supabase migration support. Existing inventory items remain unchanged and may have no image.

## NFED 2.12.38 — Permanent intern and executive account deletion

- Added Admin-only permanent deletion for individual intern and executive accounts.
- Requires exact username confirmation and Admin password re-authentication.
- Blocks deletion while inventory assignments remain outstanding.
- Removes personal attendance, daily reports, leave requests, identity uploads, profile photos, notifications, personal profile data and assigned tasks.
- Preserves shared organisational records created by the person with creator references cleared.
- Deletes personal files from configured storage after the database transaction commits and reports cleanup failures.
- No database schema migration required.
