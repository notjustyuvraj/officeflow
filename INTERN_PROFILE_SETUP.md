# Intern Academic Profile & Identity Verification — OfficeFlow 2.12.18

## What changes

- Interns must enter Class 10 result, Class 12 result and latest completed semester with score type (Percentage or CGPA).
- Percentage is validated from 0 to 100. CGPA is validated from 0 to 10.
- Interns request identity verification with consent. The normal Intern workspace stays locked until an Admin approves the in-person identity check.
- Admin reviews requests from **Admin → Intern verification**. Admin can approve or request another check with a note.
- Academic information is not shown in the general teammate directory. Admin verification is Admin-only.
- Intern profile records are included in backup/restore and SQLite-to-Supabase migration.

## Aadhaar handling and privacy

This version deliberately does **not** collect an Aadhaar number, Aadhaar card image, QR payload or biometric data. UIDAI guidance recommends privacy-preserving offline verification with consent and cautions against collecting/retaining Aadhaar photocopies.

The Intern is asked to show their Aadhaar Secure QR / UIDAI verifiable credential to an Admin in person. The Admin should use an appropriate official UIDAI-supported verification process, confirm the details match the Intern, and record only the outcome in OfficeFlow. OfficeFlow stores the status, consent/request time, Admin who approved and approval time—not an Aadhaar copy or number. The Admin must obtain consent and follow UIDAI requirements and the organisation's applicable legal/compliance process.

If NFED has a specific UIDAI authorization and a lawful need to collect/store Aadhaar, obtain compliance advice and implement a separately authorized workflow. Do not add a general Aadhaar upload field to this application.

## Supabase migration

The production Vercel project uses `OFFICEFLOW_SKIP_DB_INIT=true`, so apply the new migration before deploying this version.

1. Take a fresh Supabase backup.
2. Open **Supabase → SQL Editor**.
3. Open and execute `migrations/20261223_intern_academic_profiles.sql` once.
4. Confirm it completes successfully. It creates `public.intern_profiles` and an index; it does not delete or rewrite existing user records.

Do not re-run the migration unless you are troubleshooting a database issue; it is idempotent, but it is intended to be applied once as part of the deployment.

## Deploy

1. Extract the patch into the existing OfficeFlow repository root, preserving directory structure, or replace the project with the complete source package.
2. Preserve `.git`, `.env` and the current Vercel environment variables. Do not commit `.env`.
3. Keep the existing `SECRET_KEY` unchanged.
4. Commit and push:

```bash
git add .
git commit -m "Require intern academic profile and Admin identity verification"
git push
```

5. Confirm the new Vercel deployment is **Ready**. No new environment variables or Vercel cron schedule are required.

## How the workflow works

1. An Intern signs in and is redirected to **Complete your profile**.
2. They enter Class 10, Class 12 and latest completed semester marks as Percentage or CGPA.
3. They check the consent statement and choose **Save & request Admin verification**.
4. An in-app notification is sent to Admin.
5. Admin meets the Intern and checks their Aadhaar Secure QR / UIDAI credential in person using the appropriate official process.
6. Admin checks the confirmation box and chooses **Approve identity verification**, or requests another check with a reason.
7. When approved, the profile is marked complete and normal Intern workspace routes unlock.

## Acceptance checks

- Existing Intern account is redirected to the profile-completion page.
- 10th, 12th and latest-semester values are all required.
- CGPA greater than 10 and percentage greater than 100 are rejected server-side.
- Saving academic details without consent does not request verification or unlock the workspace.
- Requesting verification requires consent and creates an Admin notification.
- Non-Admin users cannot open the Admin verification queue or approve identity.
- Admin cannot approve without confirming the in-person check.
- Approval unlocks the Intern dashboard. Requesting another check keeps the workspace locked and notifies the Intern.
- No Aadhaar number or card image is stored in the database or Supabase Storage.


## Version 2.12.21 — bank details

Run `migrations/20261223_intern_bank_details.sql` once in Supabase SQL Editor after `migrations/20261223_intern_academic_profiles.sql` and before deploying if `OFFICEFLOW_SKIP_DB_INIT=true`. Interns must add account holder name, bank name, account number, account type and IFSC (branch optional). New Interns need complete bank details before they can request final identity verification. Previously verified Interns are prompted to submit bank details once; their existing identity approval is retained and they do not need to repeat the Aadhaar check. Their intern workspace unlocks after the bank details are saved. The app encrypts account numbers at rest and never puts the full number back into the Intern form. Admin-only full-detail views are audit logged. Academic data and identity-check records are retained. See `INTERN_BANK_DETAILS_SETUP.md` for deployment and acceptance checks.
