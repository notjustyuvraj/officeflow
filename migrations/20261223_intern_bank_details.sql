-- NFED OfficeFlow 2.12.21: intern stipend / payment bank details.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
-- Account numbers are encrypted by the application before storage; this migration adds
-- only the encrypted-value column and a masked last-four display value.
ALTER TABLE public.intern_profiles
  ADD COLUMN IF NOT EXISTS bank_account_holder TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS bank_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS bank_account_number_encrypted TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS bank_account_last4 TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS bank_ifsc TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS bank_branch TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS bank_account_type TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS bank_details_updated_at TEXT DEFAULT NULL;

-- Previously completed interns must add payment details and request Admin review.
-- Their academic results and identity-verification history remain intact.
UPDATE public.intern_profiles
SET identity_admin_note = 'Please add your bank account details for stipend/payment processing, then save your profile.',
    profile_completed_at = NULL,
    updated_at = CURRENT_TIMESTAMP::TEXT
WHERE profile_completed_at IS NOT NULL
  AND COALESCE(bank_account_number_encrypted, '') = '';
