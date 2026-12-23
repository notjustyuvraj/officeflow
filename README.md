
# NFED OfficeFlow 2.12.21

This is the Flask/Jinja NFED OfficeFlow application package for Vercel and local deployment.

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


## Intern academic profile (2.12.18)

Interns must save their Class 10, Class 12 and latest completed semester result (Percentage or CGPA) and obtain Admin identity-verification approval before their normal Intern workspace unlocks. See `INTERN_PROFILE_SETUP.md` for the migration and privacy-aware verification procedure.

## Startup team strength (2.12.20)

The startup profile now records full-time employees, part-time employees and freelancers separately. Founders must enter all three current headcounts before the Founder Portal completion gate is satisfied; zero is valid for a category with no current people. The form calculates the total immediately. Admins and Executives can view and update the figures in the detailed startup profile, and the assigned Mentor can view the breakdown on the Mentor dashboard. Existing company details and documents are preserved. Existing completed Founder profiles are prompted once to confirm the three new counts before their portal unlocks again.

For Vercel with `OFFICEFLOW_SKIP_DB_INIT=true`, run `migrations/20261223_startup_team_strength.sql` once in Supabase SQL Editor before deploying.


## Intern bank details (2.12.21)

Interns now enter their account holder name, bank, account number, account type and IFSC in the existing profile-completion page; branch is optional. The account number is encrypted at rest, not prefilled back into the form, and displayed only as its last four digits to the Intern. Full details are accessible to Admin only through an audited route. Bank details are required before a new Intern can request final Admin verification. Previously verified Interns only need to add payment details; their existing identity approval is retained and their workspace unlocks when the bank details are saved. Apply `migrations/20261223_intern_bank_details.sql` once in Supabase before deploying when `OFFICEFLOW_SKIP_DB_INIT=true`. See [INTERN_BANK_DETAILS_SETUP.md](INTERN_BANK_DETAILS_SETUP.md) for deployment and acceptance checks. Academic records and identity-verification history are preserved.
