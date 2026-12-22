-- NFED OfficeFlow v2.12.18: intern academic profile and identity-verification workflow.
-- No Aadhaar number, card image, QR payload or biometric data is stored.
-- Admin verifies the Aadhaar Secure QR / UIDAI verifiable credential in person with consent.

CREATE TABLE IF NOT EXISTS public.intern_profiles (
    user_id BIGINT PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    class_10_score_type TEXT NOT NULL DEFAULT '',
    class_10_score TEXT NOT NULL DEFAULT '',
    class_12_score_type TEXT NOT NULL DEFAULT '',
    class_12_score TEXT NOT NULL DEFAULT '',
    latest_semester TEXT NOT NULL DEFAULT '',
    latest_semester_score_type TEXT NOT NULL DEFAULT '',
    latest_semester_score TEXT NOT NULL DEFAULT '',
    identity_status TEXT NOT NULL DEFAULT 'Not Submitted'
        CHECK(identity_status IN ('Not Submitted','Pending Verification','Verified','Needs Resubmission')),
    identity_method TEXT NOT NULL DEFAULT 'Aadhaar Secure QR (in-person)',
    identity_consent_at TEXT DEFAULT NULL,
    identity_requested_at TEXT DEFAULT NULL,
    identity_verified_by BIGINT REFERENCES public.users(id) ON DELETE SET NULL,
    identity_verified_at TEXT DEFAULT NULL,
    identity_admin_note TEXT NOT NULL DEFAULT '',
    profile_completed_at TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_intern_profiles_identity_status
    ON public.intern_profiles(identity_status, updated_at);
