# NFED OfficeFlow — Intern and Executive profile setup (2.12.22)

## What changed

- Retired the Admin in-person Aadhaar Secure QR approval queue. There is no longer an identity-verification approval step.
- Interns still complete Class 10, Class 12 and latest completed-semester results, along with stipend bank details.
- Interns and Executives submit an Aadhaar document through their profile. Masked Aadhaar is strongly preferred. A full Aadhaar file is available only as an explicit option where NFED has a lawful, documented need. The upload choices are Masked Aadhaar or Full Aadhaar only.
- New Executive accounts must submit their document before using the Executive workspace. Interns must submit it to complete their existing academic/bank onboarding gate.
- The upload is a record submission only. It does not authenticate the document or verify the Aadhaar holder.

## Privacy and security

- Staff must be shown the purpose of collection, whether Aadhaar submission is mandatory or voluntary and the legal basis if mandatory, any available alternatives, and the intended access/retention before consent is recorded. Obtain the staff member's explicit consent.
- Prefer masked Aadhaar. UIDAI describes Masked Aadhaar as hiding the first eight digits and showing only the last four.
- Uploaded PDF/JPG/PNG bytes are encrypted by OfficeFlow before they are sent to the existing private Supabase Storage bucket. The encrypted file is stored at a random storage path; the original filename is not retained.
- Only Admin can download submitted files. Each download is recorded internally for security. Interns and Executives cannot view one another's documents.
- Keep `SECRET_KEY` unchanged. It is used to derive the application-level encryption key; changing it makes existing identity files unreadable.
- Maximum upload size is 3 MB. Accepted file formats are PDF, JPG/JPEG and PNG.
- Do not make Aadhaar collection a condition of employment or onboarding unless NFED has confirmed a lawful basis for that requirement. Full Aadhaar should not be collected merely for convenience. Confirm NFED's lawful purpose, notice, consent, retention period, deletion schedule and any required alternatives with the organisation's compliance/legal adviser before rollout, especially before using the full-copy option.

## Supabase / Vercel migration

For a Vercel deployment with `OFFICEFLOW_SKIP_DB_INIT=true`:

1. Take a current database backup.
2. Confirm the Intern academic-profile and bank-detail migrations have already been applied (`20261223_intern_academic_profiles.sql`, then `20261223_intern_bank_details.sql`).
3. Run `migrations/20261223_staff_identity_documents.sql` once in Supabase SQL Editor.
4. Keep the existing private `officeflow-uploads` bucket and `SUPABASE_SERVICE_ROLE_KEY` server-side only.
5. Deploy the matching OfficeFlow 2.12.22 package.
6. Test an Intern upload, an Executive upload, Admin-only download, audit-log entry, and missing-document access gate.

The migration is additive. Existing academic results and bank details remain. Existing completed Intern profiles without an uploaded Aadhaar document are reopened for the document step; they do not repeat their academic or bank entry, or undergo in-person verification.

## Admin workflow

Open **Staff ID documents**. The register lists active Interns and Executives, document type, upload date and whether a file is available. Admin may download a submitted file. Downloads are audit-logged. There is no approve/reject identity action.

## Local development

The startup schema initializer creates the same table automatically. Run the relevant tests with:

```powershell
py -3 -m unittest tests.test_intern_profile_completion -v
```
