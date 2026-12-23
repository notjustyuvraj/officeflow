-- NFED OfficeFlow 2.12.22: secure staff identity document uploads.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
-- The application encrypts uploaded file bytes before writing them to private Supabase Storage.
-- Masked Aadhaar is recommended. Full Aadhaar upload should be used only where NFED has a lawful,
-- documented purpose and has given the staff member the required notice and obtained consent.

CREATE TABLE IF NOT EXISTS public.staff_identity_documents (
    user_id BIGINT PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    document_type TEXT NOT NULL CHECK (document_type IN ('masked_aadhaar', 'full_aadhaar', 'other_id')),
    upload_name TEXT NOT NULL DEFAULT 'Aadhaar document',
    stored_name TEXT NOT NULL,
    content_type TEXT NOT NULL,
    consent_at TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_staff_identity_documents_updated
    ON public.staff_identity_documents(updated_at DESC);

-- Block direct browser/API access. OfficeFlow accesses this table through its
-- privileged server-side PostgreSQL connection and applies Admin-only checks.
ALTER TABLE public.staff_identity_documents ENABLE ROW LEVEL SECURITY;

-- Re-open Intern onboarding for people whose old completion state depended on manual approval.
-- Their saved academics and bank details remain untouched; they simply add the new document.
UPDATE public.intern_profiles ip
SET profile_completed_at = NULL,
    identity_admin_note = 'Please complete your bank details and upload your Aadhaar document to finish your profile.',
    updated_at = TO_CHAR(NOW(), 'YYYY-MM-DD HH24:MI:SS')
WHERE ip.profile_completed_at IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM public.staff_identity_documents sid WHERE sid.user_id = ip.user_id
  );
