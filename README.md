# NFED OfficeFlow 2.12.14

This is the Flask/Jinja NFED OfficeFlow application package for Vercel and local deployment.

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


## Startup profile completion (2.12.14)

Apply `migrations/20261221_startup_profile_completion.sql` once in Supabase SQL Editor before deploying to Vercel when `OFFICEFLOW_SKIP_DB_INIT=true`. Admin/Executive fields are optional; the shared Founder login must complete the startup and two-founder profile checklist before the Founder Portal unlocks. Keep the Supabase Storage bucket private and preserve the existing `SECRET_KEY`, which is used to encrypt company and founder identifiers.


## Inline startup document uploads (2.12.14)

Each supporting-document input now appears beside the matching company, registration or founder field in the same order as the startup profile. Examples include DPIIT number with the DPIIT certificate, company PAN with its PAN card, and each founder's PAN/Aadhaar/equity details with their corresponding documents. Controls stack vertically on narrow screens. No database migration is required for this layout update.
