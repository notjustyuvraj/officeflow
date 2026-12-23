# NFED OfficeFlow 2.12.13 — Startup profile setup

## What changes

- Admin and Executive can create a startup and optionally fill the expanded company profile.
- Creating a startup opens the optional detailed-profile form immediately after the basic record is saved.
- The shared Founder/Co-founder login is one `users` record linked to the startup. Do not create a separate login for each co-founder.
- The Founder account is redirected to the mandatory startup-profile checklist until required company, registration, founder/co-founder ownership and document fields are complete.
- Both founders enter their own details in separate Founder and Co-founder sections, but use the same username/password.
- Two-founder equity must total 100%. A single-founder option is available.
- Company PAN, GST, TAN and founder PAN/Aadhaar values are encrypted at rest. Existing saved values are not re-displayed; leave the field blank to retain it or enter a new value to replace it.
- Founder/company supporting documents are stored in Supabase Storage and served by authenticated download routes.

## Before deploying to Vercel

1. Take a fresh Supabase backup.
2. Confirm that the `officeflow-uploads` Supabase Storage bucket is **private**. This bucket contains startup certificates and identity documents.
3. Keep the existing production `SECRET_KEY` unchanged. The TOTP and startup-identifier encryption keys are derived from it; changing it can make previously saved encrypted values unreadable.
4. Open Supabase → SQL Editor and run `migrations/20261221_startup_profile_completion.sql` once. This is required when `OFFICEFLOW_SKIP_DB_INIT=true`.
5. Replace the project files with this package, preserve local `.env` outside Git, and push the update to GitHub.
6. Deploy on Vercel and test with Admin, Executive and Founder roles.

## Test workflow

1. Admin or Executive opens Startup Portfolio → Add startup.
2. Enter the basic startup name, sector/stage and save. The app opens the optional detailed profile form.
3. Admin/Executive may add any known fields and available documents, then save. Empty fields are allowed for these roles.
4. Admin creates one shared Founder/Co-founder login from the startup detail page.
5. Both co-founders use that same username and password. The Founder account must finish the required checklist before the Founder Portal unlocks.
6. Confirm that the Founder Portal remains locked while there are missing items, invalid identifiers, equity totals that do not equal 100%, or missing required documents.

## Existing duplicate Founder accounts

If the startup already has more than one active Founder account from an earlier setup, the Founder portal is blocked until an Admin disables duplicate accounts from the startup detail page and leaves exactly one active shared account. The app prevents creation of another shared Founder login when any Founder account is already linked to that startup.

## Important data-handling notes

- Because the two founders share one login, audit records show the shared startup Founder account. The application cannot tell which individual co-founder submitted an action.
- PAN/Aadhaar and company tax identifiers are sensitive personal/financial data. Collect only what the organisation is authorised to process and restrict access to the startup profile and private document bucket.
- Vercel Hobby Functions have a request body limit. Although OfficeFlow allows documents up to 10 MB, large uploads may exceed Vercel's function limit; test with small files or keep larger uploads on the existing Render service until direct-to-Supabase uploads are implemented.
- Applying the SQL migration does not itself deploy the application. Deploy the matching 2.12.13 source package after the migration succeeds.


## Version 2.12.16 update

Run `migrations/20261222_startinup_certificate.sql` once in Supabase before deployment if `OFFICEFLOW_SKIP_DB_INIT=true`. The StartInUP registration/recognition certificate number and upload are optional until the certificate is issued. The profile wizard order is now: Startup Details 1 → Company Registration → Startup Details 2 → Founder Details.


## Version 2.12.20 — Current startup team strength

The Startup Details 2 section now asks for three whole-number headcounts: full-time employees, part-time employees and freelancers. All three must be explicitly reported by the shared Founder account before the Founder Portal unlocks. Enter `0` when a category has no current members. The form displays a live total. Admins and Executives can view/edit the figures from the startup's detailed profile; assigned Mentors can view the breakdown on their dashboard.

For Vercel deployments with `OFFICEFLOW_SKIP_DB_INIT=true`, take a fresh backup and apply `migrations/20261223_startup_team_strength.sql` once in Supabase SQL Editor before deploying 2.12.20. The migration adds nullable, non-negative integer columns; existing startup records, details and documents are preserved. Existing completed Founder profiles are prompted once to confirm the three new headcounts before their portal unlocks again; the migration clears their completion markers.
