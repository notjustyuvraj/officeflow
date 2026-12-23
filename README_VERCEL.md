# NFED OfficeFlow 2.12.21 — Vercel deployment package

This package is based on the uploaded OfficeFlow 2.12.4 source, merged with the 2.12.8 performance patch and 2.12.9 test-fixture patch, plus a Vercel Flask deployment adapter, the 2.12.16 startup-profile workflow, the 2.12.17 social media post approval workflow, the 2.12.18 intern academic profile and identity verification workflow, and the 2.12.19 inventory procurement module.

## Important safety properties

- No `.env`, `.git`, `.venv`, SQLite database, instance folder, uploads folder, or backup archives are included.
- The existing Supabase PostgreSQL database and `officeflow-uploads` Storage bucket remain the system of record. Keep this Storage bucket **private**: startup certificates, founder identity documents and other uploads are served through authenticated, permission-checked OfficeFlow routes.
- `SECRET_KEY` must be copied from the currently working Render service and kept unchanged. OfficeFlow derives its TOTP and startup-profile identifier encryption keys from `SECRET_KEY`; generating a different key can make stored TOTP secrets and encrypted PAN/GST/TAN/Aadhaar values unreadable.
- Vercel's filesystem is read-only except for temporary `/tmp` storage. The application uses `/tmp` only for scratch paths; persistent files remain in Supabase Storage.
- Vercel deployment is a parallel deployment. Keep Render running until all Vercel workflows have been tested.

## Vercel configuration

- Flask app entrypoint: root `app.py` (Vercel automatically detects Flask from `requirements.txt`).
- Python version: 3.12.
- Function region: `lhr1` (London), matching the current Supabase `eu-west-2` Session Pooler region. Vercel recommends placing functions close to their data source.
- Static assets are copied to `public/static` for Vercel CDN delivery. Original `static/` remains for Flask template URL compatibility.
- Database schema initialization is skipped at runtime only when `OFFICEFLOW_SKIP_DB_INIT=true`; run the one-time schema/index initialization against the existing database first.
- Daily backup/email/retention work is handled by a secured Vercel Schedule at `/api/cron/daily-operations`. Social media request reminders and 72-hour auto-approval are handled by a separate secured 15-minute Vercel Schedule at `/api/cron/social-media-post-approvals`.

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

Optional email settings (only if SMTP is already configured): `SMTP_HOST`, `SMTP_PORT=587`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS=true`.

Do not set `RENDER` in Vercel. Vercel supplies its own `VERCEL` environment variable.

## One-time database schema/index initialization

Before enabling `OFFICEFLOW_SKIP_DB_INIT=true`, apply the latest application schema once from a trusted local copy with your existing `.env` configured to the current Supabase project. From the project root run:

```powershell
py -3 -c "import app; print('OfficeFlow schema/index initialization completed')"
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

Vercel Schedules invokes the secured endpoint every 15 minutes. On Hobby, Schedules have a 15-minute jitter window, so the action may run up to roughly 15 minutes after its 72-hour eligibility time. The schedule uses the existing `CRON_SECRET` environment variable. Vercel sends it as `Authorization: Bearer <CRON_SECRET>` for path targets. The notification bell/toast poller displays newly-arrived notifications while a user has OfficeFlow open; queued email copies are attempted only when SMTP is configured.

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


## Intern academic profile and identity verification (2.12.18)

Before deploying 2.12.18 to Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, execute `migrations/20261223_intern_academic_profiles.sql` once in Supabase SQL Editor after taking a fresh backup. This creates the additive `public.intern_profiles` table and index; it does not alter existing users or attendance records. No environment-variable change is required.

On first sign-in after the migration, an Intern with no completed profile is redirected to My Academic Profile. The Intern must enter Class 10 score type and result, Class 12 score type and result, and latest completed semester name, score type and result. Percentage values must be from 0 to 100; CGPA values must be from 0 to 10. The Intern then consents to an in-person identity check and requests Admin verification.

Admin reviews requests at Admin → Intern verification. Admin must meet the Intern, obtain consent, and check the Aadhaar Secure QR / UIDAI verifiable credential using an appropriate official UIDAI-supported process before selecting Approve. Admin may instead request another check with a note. Only Admin can approve this identity check. Once approved, the intern profile is marked complete and the normal Intern workspace unlocks.

**Aadhaar privacy:** This workflow intentionally does not provide an Aadhaar card upload or full Aadhaar-number field. UIDAI guidance favours consent-based offline verification (for example, Secure QR / e-Aadhaar) and avoiding retention of Aadhaar photocopies/full numbers. OfficeFlow stores only the verification status, consent/request timestamp, approving Admin and verification timestamp. Do not photograph, upload or retain a copy in OfficeFlow. The Admin must follow applicable UIDAI requirements and the organisation's lawful basis and process. If NFED has a specific authorization and legal requirement to collect/store Aadhaar, obtain compliance advice and design a separate authorized process rather than enabling a general upload field.

Intern profile academic details are visible to the Intern and Admin verification queue; they are not added to the general teammate directory. Existing intern accounts will be asked to complete this profile after deployment.

## Startup team strength (2.12.20)

Before deploying this update with `OFFICEFLOW_SKIP_DB_INIT=true`, apply `migrations/20261223_startup_team_strength.sql` once in Supabase SQL Editor. The migration adds three nullable, non-negative integer fields to `public.startups`; it preserves existing company details and documents. It clears existing Founder profile-completion markers so founders confirm the new counts once before their portal unlocks again. `NULL` means not reported yet, and `0` is a valid reported count. Founders must enter Full-time employees, Part-time employees and Freelancers to complete the profile. The form calculates total team strength. Admins and Executives can see and edit the breakdown on the startup detail/profile pages; assigned Mentors can see it on their dashboard.


## Intern bank details (2.12.21)

For a Vercel deployment with `OFFICEFLOW_SKIP_DB_INIT=true`, take a fresh database backup and run `migrations/20261223_intern_bank_details.sql` once in Supabase SQL Editor before deploying. This adds bank-detail columns to `public.intern_profiles` and reopens previously completed Intern profiles that do not yet have an account number so each Intern can enter payment details once. Previously verified Interns keep their existing identity approval and do not repeat the Aadhaar check; their workspace unlocks after the required bank fields are saved. Academic results and identity-check history are preserved.

The account number is encrypted at rest using the existing `SECRET_KEY`; do not rotate that key without a planned data re-encryption. Interns see only the masked last four digits after saving. Full details are visible only to Admin through an audited page; Executive and other roles cannot access that route. No bank proof document is uploaded or retained by this feature. See `INTERN_BANK_DETAILS_SETUP.md` for the full rollout sequence and acceptance checks.
