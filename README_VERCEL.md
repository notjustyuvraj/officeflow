# NFED 2.12.38 — Vercel deployment package

## 2.12.38 — Safe account and startup removal

Admins can deactivate Intern, Executive and Mentor accounts without deleting historical records. Admins can permanently delete an individual Intern or Executive from the corresponding account list after entering the exact username and re-authenticating with the Admin password. Deletion is blocked while inventory is still issued to that person. Personal attendance, daily reports, leave requests, profile/identity uploads, personal profile records and tasks assigned to that person are deleted; shared organisation meetings/startups and tasks they created are retained with creator links cleared. Admins can archive or permanently delete a selected startup from Startup Portfolio. Startup deletion removes startup-specific tasks, meetings, requirements, milestones, founder profile rows and stored profile/meeting files; linked Founder logins are deactivated and detached to preserve unrelated user history. A minimal deletion audit event remains. No database migration or new environment variable is required. Historical backup archives are not automatically rewritten and must be handled according to the organisation's backup-retention policy.


## Project attribution

Designed & Developed by **Yuvraj Jha**. The credit appears in the shared application footer, sign-in page and HTML author metadata. No environment variables, routes, database structures or runtime behavior are changed by this attribution update.


## 2.12.35 — Developer attribution

Added the developer credit to the shared footer and sign-in page and added HTML author metadata. No runtime logic, routes, database structures or environment variables changed.

## 2.12.33 — Daily attendance date search

Admins can choose a date from Admin → Attendance to display everyone with a recorded check-in on that date, including check-in/check-out times, recorded hours, and available location-verification details. The daily view is read-only and does not create a downloadable report. No schema migration or environment-variable change is required.

## 2.12.32 — NFED branding

The visible product name is now NFED. No routes, tables, permissions, storage identifiers, or environment-variable names have changed. On an existing Vercel/Supabase deployment with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261225_nfed_branding.sql` once in Supabase SQL Editor to update only system-managed help article copy. User-created help articles are not changed. No schema migration is required.


## 2.12.31 — Individual attendance exports

The Admin Attendance page now includes separate Weekly and Monthly CSV download forms. Select one Intern or Executive and an ISO week or calendar month. The downloaded file contains period totals, daily check-in/check-out and location-verification records, missing check-outs, and approved leave details. Access is enforced by the Admin-only route. No new table or database migration is required.

## 2.12.28 — Sidebar horizontal scrolling

Long workspace sidebar labels now remain on one line and can be fully viewed with horizontal scrolling. Vertical scrolling remains enabled. No database migration is required; the release only changes sidebar CSS and static asset cache versioning.

## 2.12.27 — Procurement to Inventory automation

Before deploying, take a backup and run `migrations/20261224_inventory_procurement_item_autocreate.sql` once in Supabase SQL Editor. It adds Office Order item lines. Office Order and Purchase Order forms can create new catalogue items directly at zero stock; linking an approved Office Order to a PO pre-fills the PO lines. Only accepted Goods Received Note quantities increase actual inventory. No existing stock is rewritten.

This package is based on the uploaded NFED 2.12.4 source, merged with the 2.12.8 performance patch and 2.12.9 test-fixture patch, plus a Vercel Flask deployment adapter, the 2.12.16 startup-profile workflow, the 2.12.17 social media post approval workflow, the 2.12.18 intern academic profile (with the former in-person identity approval now retired), and the 2.12.19 inventory procurement module.

## Important safety properties

- No `.env`, `.git`, `.venv`, SQLite database, instance folder, uploads folder, or backup archives are included.
- The existing Supabase PostgreSQL database and `officeflow-uploads` Storage bucket remain the system of record. Keep this Storage bucket **private**: startup certificates, founder identity documents and other uploads are served through authenticated, permission-checked NFED routes.
- `SECRET_KEY` must be copied from the currently working Render service and kept unchanged. NFED derives its TOTP and startup-profile identifier encryption keys from `SECRET_KEY`; generating a different key can make stored TOTP secrets and encrypted PAN/GST/TAN/Aadhaar values unreadable.
- Vercel's filesystem is read-only except for temporary `/tmp` storage. The application uses `/tmp` only for scratch paths; persistent files remain in Supabase Storage.
- Vercel deployment is a parallel deployment. Keep Render running until all Vercel workflows have been tested.

## Vercel configuration

- Flask app entrypoint: root `app.py` (Vercel automatically detects Flask from `requirements.txt`).
- Python version: 3.12.
- Function region: `lhr1` (London), matching the current Supabase `eu-west-2` Session Pooler region. Vercel recommends placing functions close to their data source.
- Static assets are copied to `public/static` for Vercel CDN delivery. Original `static/` remains for Flask template URL compatibility.
- Database schema initialization is skipped at runtime only when `OFFICEFLOW_SKIP_DB_INIT=true`; run the one-time schema/index initialization against the existing database first.
- Daily backup and security-record retention are handled by a secured Vercel Schedule at `/api/cron/daily-operations`. Social media request reminders and 72-hour auto-approval are handled by a separate secured 15-minute Vercel Schedule at `/api/cron/social-media-post-approvals`.

## Environment variables

Set these in Vercel Project → Settings → Environment Variables. Use Production and Preview scopes deliberately.

Required:

- `DATABASE_URL` — current Supabase Session Pooler URL, port 5432, database `postgres`.
- `SECRET_KEY` — exact value from the currently working Render service; do not generate a new value.
- `SUPABASE_URL` — project URL, without `/rest/v1/`.
- `SUPABASE_SERVICE_ROLE_KEY` — current server-side Supabase secret key (`sb_secret_...`); never prefix with `NEXT_PUBLIC_` or expose to browser code.
- `SUPABASE_BUCKET=officeflow-uploads`
- `APP_TIMEZONE=Asia/Kolkata`
- `FORCE_HTTPS=true`
- `OFFICEFLOW_SKIP_DB_INIT=true` (only after the one-time schema initialization below has completed).
- `CRON_SECRET` — a new random secret, at least 32 characters; Vercel Cron sends it as `Authorization: Bearer <CRON_SECRET>`.

Recommended scratch directories (optional; these are also the Vercel defaults in this package):

- `OFFICEFLOW_INSTANCE_DIR=/tmp/officeflow-instance`
- `OFFICEFLOW_UPLOAD_DIR=/tmp/officeflow-uploads`

Optional SMTP settings (used only for password-reset emails): `SMTP_HOST`, `SMTP_PORT=587`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS=true`. In-app notifications are not emailed.

Do not set `RENDER` in Vercel. Vercel supplies its own `VERCEL` environment variable.

## One-time database schema/index initialization

Before enabling `OFFICEFLOW_SKIP_DB_INIT=true`, apply the latest application schema once from a trusted local copy with your existing `.env` configured to the current Supabase project. From the project root run:

```powershell
py -3 -c "import app; print('NFED schema/index initialization completed')"
```

This imports the app and executes the idempotent `init_db()` routine, including the performance indexes. It modifies schema/index metadata but is intended to preserve existing rows. Do this only after a fresh backup. Do not run the command from a Vercel runtime.

After it succeeds, set `OFFICEFLOW_SKIP_DB_INIT=true` in Vercel so each serverless cold start does not repeat DDL.


## Inventory procurement (2.12.19)

Before deploying this release to Vercel when `OFFICEFLOW_SKIP_DB_INIT=true`, take a fresh database and attachment backup, then run `migrations/20261223_inventory_procurement.sql` once in the Supabase SQL Editor. The migration is additive and creates the six procurement tables and indexes. Keep the existing `OFFICEFLOW_SKIP_DB_INIT=true` setting after it succeeds. If any earlier migration files shipped with the currently deployed release have not yet been applied, apply those outstanding migrations first in chronological order; do not re-run a migration that was already applied unless it is explicitly idempotent.

Admins and Executives can open Inventory → Procurement & Orders. Interns retain their existing request and assignment views and cannot access procurement records or files. The procurement area includes supplier records, Office Orders, Purchase Orders, GRNs, private attachments, print-ready NFED documents and CSV exports. For the deployment walkthrough and process controls, see `INVENTORY_PROCUREMENT_SETUP.md`.

A Purchase Order does not update stock. Only accepted quantities recorded on a Goods Received Note increase `inventory_items.total_quantity` and `inventory_items.available_quantity`; rejected quantities are logged but not stocked.

## Social media post approval workflow (2.12.17; retained in 2.12.18)

For a Vercel deployment with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261223_social_media_post_requests.sql` once in Supabase SQL Editor before deploying 2.12.17 or later. This migration is additive and adds request-type, platform, content, deadline, reminder and approval metadata to `public.startup_requirements`. Existing support and meeting requests are retained.

Founders can submit a social media post request with one or more platforms, a title, post brief, optional preferred publishing date, optional draft caption, hashtags and a creative/reference link. Active Admin and Executive accounts receive an in-app notification when a request is submitted and can review, approve or decline it from Requests → Social media post requests.

The decision window is 72 hours from submission. At 48 hours, reminders begin and repeat every 12 hours for requests still awaiting a decision. If still Pending Approval or In Review at the 72-hour deadline, the request becomes `Auto-approved`; this is approval of the request only and **does not publish** anything to a social platform. Manual approval/decline stops reminders.

Vercel Schedules invokes the secured endpoint every 15 minutes. On Hobby, Schedules have a 15-minute jitter window, so the action may run up to roughly 15 minutes after its 72-hour eligibility time. The schedule uses the existing `CRON_SECRET` environment variable. Vercel sends it as `Authorization: Bearer <CRON_SECRET>` for path targets. The notification bell/toast poller displays new in-app notifications while a user has NFED open. Notification emails are not queued or sent.

No new environment variable is required beyond the existing `CRON_SECRET`. Keep it configured in Vercel Production.

## Deploy as a parallel preview first

1. Keep the existing Render service running.
2. Push this source to a new Git branch such as `vercel-preview`; do not push to the Render production branch yet.
3. In Vercel, import the existing Git repository and set the Root Directory to the repository root.
4. Leave the build command and output directory blank; Vercel detects the Flask app from `requirements.txt` and `app.py`.
5. Add the environment variables for the Preview environment.
6. Deploy a Preview and check `/health`, login, role dashboards, attendance, meetings, reports, startup workflows, downloads, Storage uploads, and backups.
7. Only after successful acceptance testing should you choose the Vercel production branch/domain. Keep Render available for rollback.

## Known Vercel limitations to account for

- Function request/response bodies have a default 4.5 MB limit. This app currently permits 10 MB attachments and 100 MB backup restore/download workflows. On Hobby, these large operations will not work through Flask Functions as currently implemented. Pro can opt into a 20 MiB public beta for eligible Python Functions with Fluid Compute, 4 GB Performance memory, and `VERCEL_SUPPORT_LARGE_REQUEST_BODY=1`; that still does not cover 100 MB backup restore. Implement direct-to-Supabase uploads / chunked restore or retain these heavy admin operations on Render before making Vercel primary.
- Functions are request-driven. Do not rely on in-process background threads or local filesystem persistence.
- Vercel Hobby is limited to personal or non-commercial use. Confirm the Foundation's use fits the terms; otherwise select Pro.

## Commands

```powershell
npm install -g vercel
vercel login
vercel link
vercel dev
```

For a preview deployment (not production):

```powershell
vercel deploy
```

Do not run `vercel deploy --prod` until Preview acceptance tests pass and you are ready to cut over.


## Leave management update (2.12.11)

Before deploying 2.12.11 to a Vercel project that has `OFFICEFLOW_SKIP_DB_INIT=true`, open Supabase SQL Editor and run `migrations/20261221_add_leave_management.sql` once. This creates the leave-request table and indexes without changing existing records. Keep `OFFICEFLOW_SKIP_DB_INIT=true` afterwards. If schema initialization is enabled for a non-serverless deployment, the app creates the same schema automatically.

Leave attachments use the existing `officeflow-uploads` Supabase Storage bucket in cloud mode. No new bucket or environment variable is required.


## Startup profile completion update (2.12.16)

For a Vercel deployment with `OFFICEFLOW_SKIP_DB_INIT=true`, open Supabase → SQL Editor and run `migrations/20261221_startup_profile_completion.sql` once before deploying 2.12.16. The migration is additive and creates the detailed startup fields, structured founder records and startup-document metadata table. It does not delete existing startup or user records.

Admins and Executives can optionally fill the expanded company profile and upload supporting documents from Startup Portfolio → Add startup / Detailed profile. The shared Founder account must complete the required company, registration, founder/co-founder ownership and document checklist before the Founder Portal is unlocked. Both founders use the same one Founder username/password for that startup; actions are attributed to this shared account, not to a particular co-founder.

PAN, GST, TAN and Aadhaar identifiers are encrypted in PostgreSQL with a key derived from `SECRET_KEY`. Keep the existing production `SECRET_KEY` unchanged across deployments and backups. Existing values are not re-displayed in the form; leave those inputs blank to retain the saved encrypted values, or enter a new value to replace them. Confirm the `officeflow-uploads` Supabase bucket is private before uploading identity certificates. Files are stored in Supabase Storage and served through the app's access-controlled download route.

The migration file is also included at `migrations/20261221_startup_profile_completion.sql`. If `OFFICEFLOW_SKIP_DB_INIT` is disabled on a long-running deployment, the app will create the same schema during startup.


## Inline startup document uploads (2.12.16)

Supporting documents are now uploaded beside their related startup/company/founder fields, in profile order. On desktop they appear in two-column rows; on narrow mobile screens each row stacks vertically. Existing upload names, private Supabase Storage paths, required-document rules and access-controlled download routes are unchanged. This is a presentation-only update and requires no database migration.


## Startup profile wizard update (2.12.16)
This is a presentation and client-side navigation update to the existing startup profile workflow. No Supabase schema migration is required. Existing startup profile records, encrypted identifiers, document metadata, and private Supabase Storage objects are retained.


## StartInUP certificate and profile sequence update (2.12.16)

The profile wizard order is Startup Details 1 → Company Registration → Startup Details 2 → Founder Details. The StartInUP registration / recognition certificate number is stored separately from the DPIIT recognition number, and its uploaded certificate uses the existing private `startup_documents` table and Supabase Storage bucket. The StartInUP certificate pair remains optional while the application is pending; when one part is entered/uploaded, the matching part is required.

For a Vercel deployment where `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261222_startinup_certificate.sql` once in Supabase SQL Editor **after** `migrations/20261221_startup_profile_completion.sql` has been applied. This adds one column to `public.startups`; it does not modify existing profile values or uploaded documents.


## Intern academic profile and bank details (2.12.18–2.12.21)

For older deployments that have not yet applied the profile migrations, apply `migrations/20261223_intern_academic_profiles.sql` and `migrations/20261223_intern_bank_details.sql` once in Supabase SQL Editor after a fresh backup. These migrations create the Intern academic and bank profile fields. The former in-person Aadhaar-verification queue described in the 2.12.18 release has been retired in 2.12.22; do not use that older approval flow.


## Startup team strength (2.12.20)

Before deploying this update with `OFFICEFLOW_SKIP_DB_INIT=true`, apply `migrations/20261223_startup_team_strength.sql` once in Supabase SQL Editor. The migration adds three nullable, non-negative integer fields to `public.startups`; it preserves existing company details and documents. It clears existing Founder profile-completion markers so founders confirm the new counts once before their portal unlocks again. `NULL` means not reported yet, and `0` is a valid reported count. Founders must enter Full-time employees, Part-time employees and Freelancers to complete the profile. The form calculates total team strength. Admins and Executives can see and edit the breakdown on the startup detail/profile pages; assigned Mentors can see it on their dashboard.


## Intern bank details (2.12.21)

For a Vercel deployment with `OFFICEFLOW_SKIP_DB_INIT=true`, take a fresh database backup and run `migrations/20261223_intern_bank_details.sql` once in Supabase SQL Editor before deploying. This adds bank-detail columns to `public.intern_profiles` and reopens previously completed Intern profiles that do not yet have an account number so each Intern can enter payment details once. The 2.12.22 staff-document migration separately reopens Intern onboarding for the Aadhaar document upload; the legacy approval fields remain only as historical data and are no longer used to gate access. Academic results and bank details are preserved.

The account number is encrypted at rest using the existing `SECRET_KEY`; do not rotate that key without a planned data re-encryption. Interns see only the masked last four digits after saving. Full details are visible only to Admin through an audited page; Executive and other roles cannot access that route. No bank proof document is uploaded or retained by this feature. See `INTERN_BANK_DETAILS_SETUP.md` for the full rollout sequence and acceptance checks.


## Staff identity documents (2.12.22)

For existing Vercel deployments with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261223_staff_identity_documents.sql` once in Supabase before deploying. The previous in-person identity-review queue is retired. Interns now complete academics + bank details + Aadhaar document upload; Executives submit the document from My Profile before opening the Executive workspace. Masked Aadhaar is preferred; the upload form offers Masked Aadhaar or Full Aadhaar only. Uploaded files are application-encrypted before being written to the private `officeflow-uploads` bucket; only Admin can download them and each download is recorded for security. Preserve `SECRET_KEY`. Review `INTERN_PROFILE_SETUP.md` for consent, purpose, access and retention safeguards.

## Inventory descriptions and search (2.12.26)

Before deploying with `OFFICEFLOW_SKIP_DB_INIT=true`, take a fresh database backup and run `migrations/20261224_inventory_item_descriptions.sql` once in Supabase SQL Editor. It adds `public.inventory_items.description` with an empty default, preserving all existing inventory items. Admins and Executives can enter or edit a description (up to 1,000 characters); it appears under the item name in the manager list and staff catalogue. Both views have instant search by item name, category or description. No new environment variable or Storage change is required.

## Manual assignees (2.12.25)

Before deploying with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261224_manual_task_assignees.sql` once in Supabase SQL Editor. It adds optional manual-recipient columns to `public.tasks` and `public.inventory_assignments`; existing records are retained. Admins and Executives keep the existing registered-user selectors and can also manually enter a person's name, contact and free-text department for Tasks, Meeting action items and direct Inventory assignments. Manual recipients do not need an NFED account and do not receive login credentials or in-app notifications. Inventory manual recipients remain visible to managers in the current-loans register, and returns correctly replenish stock.

## Inventory item photos (2.12.24)

For Vercel deployments with `OFFICEFLOW_SKIP_DB_INIT=true`, take a database backup and run `migrations/20261224_inventory_item_images.sql` once in Supabase SQL Editor before deploying 2.12.24. The migration adds optional image metadata columns to `public.inventory_items`; existing inventory item names, categories, quantities, requests and assignments are retained.

Admins and Executives can upload an optional JPG, PNG or WEBP item photo (maximum 3 MB) while adding or editing an Inventory item. The image is shown in the Admin / Executive master list and in the Intern catalogue. Replacing or removing an image updates its private storage object. Images use the existing private `officeflow-uploads` bucket and are served only through a signed-in Admin, Executive or Intern session; no public bucket policy or new environment variable is required. The image is optional, so existing items continue to display a placeholder until a photo is added.


## Inventory photo optimization (2.12.24)
Newly uploaded item photos are normalized and compressed to WebP, with a 320px thumbnail generated for the list/catalogue. The thumbnail appears beside the item name; clicking it opens the full-size optimized image in a new tab. No SQL migration is required.

After deploying, optionally run `python scripts/optimize_inventory_images.py` once to convert existing inventory images and generate thumbnails. Take a database and Storage backup first. The script requires the same database and Supabase Storage environment variables as the application.

## 2.12.29 module cleanup

The Admin sidebar no longer includes Audit log, Email delivery, Analytics or Privacy. The corresponding pages/routes are removed. In-app notifications remain; optional notification-email queuing is retired. SMTP remains available only for password-reset messages. Internal security event records continue to protect sensitive staff-document and bank-detail access, but there is no Admin audit-log screen.

For an existing Supabase deployment with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261224_remove_notification_email_and_analytics.sql` in Supabase SQL Editor before deploying. This drops the retired notification outbox and analytics table. It deliberately retains `audit_logs` as an internal security record table.

### Safe removal of people and startups (v2.12.38)
Admins can remove access for interns, executives and mentors, and archive startups. These are reversible/deactivation-oriented actions rather than hard deletes: historical attendance, tasks, meetings, reports and documents are retained. Archiving a startup deactivates linked founder logins. No database migration is required.

### Permanent startup deletion (v2.12.38)
Admins can permanently delete a startup from Startup Portfolio. The operation removes the startup record and its directly related milestones, requirements, meeting requests, startup-tagged tasks, startup meetings, founder profile rows and stored startup documents/meeting attachments. Linked founder login accounts are deactivated and detached rather than deleted, so unrelated user-linked attendance and report history is not destroyed. A minimal deletion audit record remains without the startup name. Storage cleanup failures are reported for follow-up. No database migration is required.


### Rent & Billing migration (2.12.40)

Before deploying this release with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261230_rent_billing.sql` in Supabase SQL Editor. The existing daily Vercel schedule at `/api/cron/daily-operations` also processes rent due reminders; keep `CRON_SECRET` configured.


## Rent & Billing Management (2.12.40)

Admins can create and revise rent periods independently for each startup, including period start/end, due date, rent amount and an optional agreed late fee. Founders submit payment details and a receipt for Admin verification. Approved payments are allocated to the oldest outstanding periods first; excess is recorded as advance credit and automatically applied to later rent periods.

The secured daily operations endpoint processes idempotent in-app reminders from five days before through five days after each due date and applies only the configured late fee at period end after the five-day grace period. Keep `CRON_SECRET` configured. For existing Vercel installations using `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261230_rent_billing.sql` in Supabase SQL Editor before deployment. Rent receipt files and ledgers are included in backup/restore.
