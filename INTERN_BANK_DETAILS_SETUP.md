# NFED OfficeFlow 2.12.21 — Intern bank details setup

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
5. Deploy the 2.12.21 source. Keep `OFFICEFLOW_SKIP_DB_INIT=true` after the migration.

The migration is additive. It keeps academic results and identity-check history. Existing completed Intern profiles without bank details are reopened once so they can add payment information. An Intern whose identity was already verified does **not** need to repeat the Aadhaar Secure QR check; saving complete bank details completes that profile. New Interns still need the normal in-person Admin identity verification.

## Security notes

- Preserve the existing `SECRET_KEY`; bank account numbers use the existing Fernet-based encryption helper. Changing the key without planned re-encryption would make previously stored bank numbers unreadable.
- The Intern form never pre-fills the full account number. To replace it, the Intern enters and confirms the new number.
- Admin access to the full account page is recorded in the audit log. Audit details contain only bank name, IFSC and last four digits, not the full number.
- No new environment variables or Supabase Storage bucket are required.

## Acceptance checks

- A new Intern can save academics and bank information, but cannot request final identity verification until all required bank fields are complete.
- Account-number confirmation mismatch is rejected.
- An invalid account number or IFSC is rejected server-side.
- The Intern sees only the masked last four digits after saving.
- Admin can open the full account details; non-Admin roles receive no access.
- Admin approval is blocked if bank details are missing or invalid.
- A previously identity-verified Intern can add bank details and unlock the workspace without repeating identity verification.
- Admin bank-detail page access creates an audit event.
