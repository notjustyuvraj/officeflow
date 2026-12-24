# NFED OfficeFlow 2.12.22 — Intern bank details setup

## What is included

The Intern profile-completion page now collects:

- Account holder name
- Bank name
- Bank account number and confirmation
- Account type (Savings, Salary, Current or Other)
- IFSC code
- Branch (optional)

Account numbers are encrypted by the application before being stored in `public.intern_profiles`. The Intern only sees the last four digits after saving. The full account number is visible only to Admin through the audited **View full bank details** page. Executive, Mentor and Founder roles cannot open that page. The feature does not collect bank passbook images, UPI PINs, debit/credit card details, CVVs or internet-banking passwords.

## Supabase migration

For Vercel deployments with `OFFICEFLOW_SKIP_DB_INIT=true`:

1. Take a fresh Supabase database backup.
2. Confirm that `migrations/20261223_intern_academic_profiles.sql` has already been applied and `public.intern_profiles` exists.
3. Open Supabase → SQL Editor.
4. Run `migrations/20261223_intern_bank_details.sql` once.
5. Deploy the 2.12.22 source. Keep `OFFICEFLOW_SKIP_DB_INIT=true` after the migration.

The migration is additive. It keeps academic results and bank details. In OfficeFlow 2.12.22, Interns upload a masked Aadhaar copy (preferred) or a full copy only where NFED has a documented lawful need. There is no Admin approval or in-person identity verification step. Executives upload the same type of document from My Profile. See `INTERN_PROFILE_SETUP.md` for the document migration and safeguards.

## Security notes

- Preserve the existing `SECRET_KEY`; bank account numbers use the existing Fernet-based encryption helper. Changing the key without planned re-encryption would make previously stored bank numbers unreadable.
- The Intern form never pre-fills the full account number. To replace it, the Intern enters and confirms the new number.
- Admin access to the full account page is recorded internally for security. Audit details contain only bank name, IFSC and last four digits, not the full number.
- No new environment variables or Supabase Storage bucket are required.

## Acceptance checks

- A new Intern can save academics and bank information, but the workspace remains locked until required bank fields and the Aadhaar document upload are complete.
- Account-number confirmation mismatch is rejected.
- An invalid account number or IFSC is rejected server-side.
- The Intern sees only the masked last four digits after saving.
- Admin can open the full account details; non-Admin roles receive no access.
- Profile completion remains blocked if bank details or the required Aadhaar document are missing.
- A previously onboarded Intern can add any missing bank details and Aadhaar document and unlock the workspace without in-person identity verification.
- Admin bank-detail page access creates an audit event.
