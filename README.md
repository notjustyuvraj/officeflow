# NFED 2.12.38

Admin can remove access for interns, executives and mentors, archive startups, and permanently delete a selected startup or Intern/Executive account. Staff deletion requires the exact username and the Admin password, and is blocked while assigned inventory remains unreturned. It removes personal attendance, daily reports, leave requests, staff identity files, profile photos and tasks assigned to the staff member; shared organisational meetings/startups and tasks they created are retained with creator links cleared. Startup deletion removes startup-specific records and deactivates/detaches linked founder logins. Storage cleanup failures are reported. Historical backup archives are not automatically rewritten.

The Task Workboard includes calendar-based due-date filters for overdue, today, this week, next week, this month, custom ranges, and tasks without a due date.


## Project attribution

Designed & Developed by **Yuvraj Jha**. This developer credit is included in the application footer, sign-in page and HTML author metadata.


## 2.12.35 — Calendar-based Task Workboard filters

The Task Workboard can filter task cards by overdue, today, this week, next week, this month, a custom inclusive date range, or tasks without a due date. These date filters combine with the existing search, status and priority filters. Counts and empty states reflect the visible filtered tasks. Weeks run Monday through Sunday. No database migration is required.

## 2.12.34 — Developer attribution

A discreet “Designed & Developed by Yuvraj Jha” credit appears in the shared footer and sign-in page, with HTML author metadata and source/documentation attribution. No application logic or database changes.

## 2.12.33 — Daily attendance date search

Admins can select a calendar date on the Attendance page to see all people with a recorded check-in on that date. Results show role, check-in/check-out, recorded hours, office verification and distance when available. This is a read-only on-screen view with no daily download button. Existing monthly summaries and CSV export options remain unchanged. No database migration is required.

## 2.12.32 — NFED branding

Visible product wording now uses NFED. Application logic, routes, permissions, database schema, environment-variable names, storage bucket names and backup formats remain unchanged. Existing Vercel deployments with `OFFICEFLOW_SKIP_DB_INIT=true` can run `migrations/20261225_nfed_branding.sql` once to update system-managed help article copy.


## 2.12.31 — Individual attendance exports

Admins can select an Intern or Executive and download a weekly (ISO Monday–Sunday) or monthly attendance CSV. Each file includes present days, total recorded hours, missing check-outs, approved leave totals, daily attendance details and office-location verification. The existing all-staff export and monthly attendance dashboard remain available. No database migration is required.

## 2.12.28 — Sidebar horizontal scrolling

Long labels in the workspace navigation sidebar now remain on one line and can be viewed using horizontal scrolling. Vertical scrolling remains available. This is a presentation-only update and requires no database migration.

## Procurement-to-Inventory automation (2.12.27)

Office Orders can contain optional item lines. Each line can select an existing inventory item or specify a new item name, category and catalogue description. New items are automatically created in the Inventory catalogue with zero stock. Purchase Orders support the same direct new-item entry. Linking an approved Office Order to a Purchase Order pre-fills its item lines, which can still be edited. Creating an order never increases stock; only accepted quantities entered on a Goods Received Note increase total and available stock. Rejected quantities never enter stock.

Run `migrations/20261224_inventory_procurement_item_autocreate.sql` in Supabase SQL Editor before deploying this version when `OFFICEFLOW_SKIP_DB_INIT=true`.

This is the Flask/Jinja NFED application package for Vercel and local deployment.

## Inventory descriptions and search (2.12.26)

Admins and Executives can add or edit an optional description of up to 1,000 characters for each inventory item. The description is shown under the item name in the master list and staff catalogue. Both inventory views include instant search across item name, category and description. Existing items remain available and receive a blank description until edited. For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261224_inventory_item_descriptions.sql` once in Supabase SQL Editor before deploying.

## Manual assignees (2.12.25)

The existing “Choose from NFED users” option is retained. Admins and Executives can switch to manual entry to record any person's name, contact and department, even when the person is not in the account list and has no NFED login. This is available for Tasks, Meeting action items, and the direct “Assign an item” inventory workflow. Manual assignees are tracking records only; they do not receive an NFED login or notification. Manual Inventory recipients appear in the manager's current-loans register and returns update stock normally. For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261224_manual_task_assignees.sql` once in Supabase SQL Editor before deploying.

## Inventory item photos (2.12.24)

Admins and Executives can add an optional JPG, PNG or WEBP photo (maximum 3 MB) alongside each inventory item's name, category and opening stock quantity. The image appears in the stock register and Intern item catalogue. Photos are stored in the existing private Supabase Storage bucket and served through an authenticated Inventory route; existing items can continue without a photo. For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261224_inventory_item_images.sql` once before deploying. See `README_VERCEL.md` for details.

## Inventory procurement (2.12.19)

The Inventory area now includes a restricted Procurement & Orders workspace for Admins and Executives: supplier records, internal Office Orders, supplier-facing Purchase Orders, Goods Received Notes (GRNs), private document attachments, print / Save as PDF layouts, searchable registers and CSV exports. Purchase Orders do not alter stock. Only accepted quantities entered on a GRN increase inventory.

For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, take a fresh backup and run `migrations/20261223_inventory_procurement.sql` once in Supabase SQL Editor before deploying. See [INVENTORY_PROCUREMENT_SETUP.md](INVENTORY_PROCUREMENT_SETUP.md) for workflow, permissions and deployment steps.

## Leave management

Intern and Executive accounts can submit full-day or half-day leave requests, view their own request history, and cancel pending requests. Admin can review Intern and Executive requests; Executives can review Intern requests only. Requesters cannot approve their own leave. Submissions, cancellations and decisions create in-app notifications and audit events. Optional supporting files are stored in the existing `officeflow-uploads` Supabase Storage bucket when cloud storage is enabled.

Approved leave is shown separately in the Admin attendance report and factored into the Admin dashboard's expected-to-be-present denominator. Leave duration is currently calculated as calendar days; weekends and public holidays are not automatically excluded.

## Deploying to Vercel

For an existing Vercel deployment with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261221_add_leave_management.sql` once in the Supabase SQL Editor before deploying this package. This creates the new leave table and indexes without changing existing records. Keep the existing environment variables and leave `OFFICEFLOW_SKIP_DB_INIT=true` enabled after the migration.

See `README_VERCEL.md` for the full Vercel configuration and deployment notes. Do not deploy `.env` files or commit secrets.

## Verification

The package includes focused leave-management tests in `tests/test_leave_management.py`. Run them with:

```powershell
py -3 -m unittest tests.test_leave_management -v
```


## Startup profile completion (2.12.16)

Apply `migrations/20261221_startup_profile_completion.sql` once in Supabase SQL Editor before deploying to Vercel when `OFFICEFLOW_SKIP_DB_INIT=true`. Admin/Executive fields are optional; the shared Founder login must complete the startup and two-founder profile checklist before the Founder Portal unlocks. Keep the Supabase Storage bucket private and preserve the existing `SECRET_KEY`, which is used to encrypt company and founder identifiers.


## Inline startup document uploads (2.12.16)

Each supporting-document input now appears beside the matching company, registration or founder field in the same order as the startup profile. Examples include DPIIT number with the DPIIT certificate, company PAN with its PAN card, and each founder's PAN/Aadhaar/equity details with their corresponding documents. Controls stack vertically on narrow screens. No database migration is required for this layout update.


## Startup profile wizard (2.12.16)
The detailed startup profile follows this four-section workflow: Startup Details 1, Company Registration, Startup Details 2, and Founder Details. The order has been adjusted for NFED operations while retaining the existing routes, completion validation, private document storage and shared Founder login. A separate StartInUP registration/recognition certificate number and upload can be recorded after StartInUP issues it; both remain optional while an application is pending. This is an NFED portal workflow, not a government affiliation or certification.


## StartInUP certificate (2.12.16)

The form includes a separate StartInUP registration / recognition certificate number and document upload, distinct from the DPIIT recognition number and certificate. The pair is optional until StartInUP issues the certificate; if one part is supplied, the matching part is requested. For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261222_startinup_certificate.sql` once after the startup profile completion migration.


## Social media post request approvals (2.12.17)

- Founders can submit a social media post request with platform(s), campaign title, brief, preferred date, caption, hashtags and creative/reference link.
- Admin and Executive can review, approve or decline the request from Requests.
- The review window is 72 hours. Reminders start after 48 hours and repeat every 12 hours while the request remains undecided.
- A request still pending after 72 hours is marked Auto-approved. This does not publish the post to social media.
- Apply `migrations/20261223_social_media_post_requests.sql` once in Supabase before deploying when `OFFICEFLOW_SKIP_DB_INIT=true`.
- Vercel Schedules calls `/api/cron/social-media-post-approvals` every 15 minutes using the existing `CRON_SECRET`.

See [SOCIAL_MEDIA_POST_REQUESTS.md](SOCIAL_MEDIA_POST_REQUESTS.md) for timing, notifications and deployment details.


## Staff identity documents and intern profile (2.12.22)

The previous in-person Aadhaar approval workflow has been retired. Interns still complete academic and bank details, and now upload an Aadhaar document to finish their profile. Executives submit the same document from My Profile before their workspace unlocks. The upload choices are Masked Aadhaar or Full Aadhaar. Masked Aadhaar is preferred. A full Aadhaar upload should be used only where NFED has a lawful, documented need and has provided the required notice and obtained consent. NFED encrypts file bytes before storing them in private Supabase Storage, and only Admin can download them; each download is recorded for security. The upload is not an authenticity verification. Apply `migrations/20261223_staff_identity_documents.sql` once before Vercel deployment when `OFFICEFLOW_SKIP_DB_INIT=true`. See `INTERN_PROFILE_SETUP.md` for the details.

## Startup team strength (2.12.20)

The startup profile now records full-time employees, part-time employees and freelancers separately. Founders must enter all three current headcounts before the Founder Portal completion gate is satisfied; zero is valid for a category with no current people. The form calculates the total immediately. Admins and Executives can view and update the figures in the detailed startup profile, and the assigned Mentor can view the breakdown on the Mentor dashboard. Existing company details and documents are preserved. Existing completed Founder profiles are prompted once to confirm the three new counts before their portal unlocks again.

For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261223_startup_team_strength.sql` once in Supabase SQL Editor before deploying.


## Intern bank details (2.12.21)

Interns now enter their account holder name, bank, account number, account type and IFSC in the existing profile-completion page; branch is optional. The account number is encrypted at rest, not prefilled back into the form, and displayed only as its last four digits to the Intern. Full details are accessible to Admin only through an audited route. Bank details are required for Intern profile completion. The former in-person identity approval step is retired; the separate staff Aadhaar document upload is now required. Apply `migrations/20261223_intern_bank_details.sql` once in Supabase before deploying when `OFFICEFLOW_SKIP_DB_INIT=true`. See [INTERN_BANK_DETAILS_SETUP.md](INTERN_BANK_DETAILS_SETUP.md) for deployment and acceptance checks. Academic records and legacy identity-review history are preserved; the old verification status is no longer used by the onboarding workflow.


## Inventory photo optimization (2.12.24)
Newly uploaded item photos are normalized and compressed to WebP, with a 320px thumbnail generated for the list/catalogue. The thumbnail appears beside the item name; clicking it opens the full-size optimized image in a new tab. No SQL migration is required.

After deploying, optionally run `python scripts/optimize_inventory_images.py` once to convert existing inventory images and generate thumbnails. Take a database and Storage backup first. The script requires the same database and Supabase Storage environment variables as the application.

### Safe removal of people and startups (v2.12.38)
Admins can remove access for interns, executives and mentors, and archive startups. These are reversible/deactivation-oriented actions rather than hard deletes: historical attendance, tasks, meetings, reports and documents are retained. Archiving a startup deactivates linked founder logins. No database migration is required.

### Permanent startup deletion (v2.12.38)
Admins can permanently delete a startup from Startup Portfolio. The operation removes the startup record and its directly related milestones, requirements, meeting requests, startup-tagged tasks, startup meetings, founder profile rows and stored startup documents/meeting attachments. Linked founder login accounts are deactivated and detached rather than deleted, so unrelated user-linked attendance and report history is not destroyed. A minimal deletion audit record remains without the startup name. Storage cleanup failures are reported for follow-up. No database migration is required.

## Rent & Billing Management

Admins can create and edit rent periods per startup, set period dates, due dates and an optional cycle-end late fee. Founders submit payment details and PDF/image receipts for Admin verification. Approved payments are allocated to the oldest outstanding rent periods; excess amounts remain as advance credit and are automatically applied to future invoices. In-app reminders run from five days before through five days after the due date. Configure the late fee in the rent invoice; it is applied once at the end of the rent period only when the invoice remains outstanding and the five-day grace period has elapsed.

For Vercel deployments using `OFFICEFLOW_SKIP_DB_INIT=true`, apply `migrations/20261230_rent_billing.sql` in Supabase SQL Editor before deploying this release. The daily `/api/cron/daily-operations` schedule requires `CRON_SECRET` and processes rent reminders.
