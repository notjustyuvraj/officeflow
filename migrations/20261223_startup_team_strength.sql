-- NFED OfficeFlow 2.12.20: startup team-strength reporting.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
-- NULL means "not reported yet"; zero is a valid headcount. Existing startup rows are preserved.
ALTER TABLE public.startups
  ADD COLUMN IF NOT EXISTS full_time_employees INTEGER DEFAULT NULL
    CHECK (full_time_employees IS NULL OR full_time_employees BETWEEN 0 AND 100000),
  ADD COLUMN IF NOT EXISTS part_time_employees INTEGER DEFAULT NULL
    CHECK (part_time_employees IS NULL OR part_time_employees BETWEEN 0 AND 100000),
  ADD COLUMN IF NOT EXISTS freelancers INTEGER DEFAULT NULL
    CHECK (freelancers IS NULL OR freelancers BETWEEN 0 AND 100000);

-- Require existing completed Founder profiles to confirm the new headcounts once.
-- This clears only the completion marker; existing profile data and documents remain intact.
UPDATE public.startups
SET profile_completed_at = NULL
WHERE profile_completed_at IS NOT NULL;
