-- NFED OfficeFlow 2.12.17: social media post requests with timed reminders and auto-approval.
-- Run once in Supabase SQL Editor before deploying while OFFICEFLOW_SKIP_DB_INIT=true.

ALTER TABLE public.startup_requirements
  ADD COLUMN IF NOT EXISTS request_type TEXT NOT NULL DEFAULT 'support',
  ADD COLUMN IF NOT EXISTS social_platforms TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS preferred_publish_date TEXT DEFAULT '',
  ADD COLUMN IF NOT EXISTS draft_caption TEXT DEFAULT '',
  ADD COLUMN IF NOT EXISTS hashtags TEXT DEFAULT '',
  ADD COLUMN IF NOT EXISTS asset_link TEXT DEFAULT '',
  ADD COLUMN IF NOT EXISTS auto_approve_at TEXT DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS last_reminder_at TEXT DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS approved_at TEXT DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS approval_method TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS approved_by_user_id BIGINT REFERENCES public.users(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_startup_social_approval
  ON public.startup_requirements(request_type, status, auto_approve_at);
