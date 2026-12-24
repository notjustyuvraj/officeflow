-- NFED OfficeFlow 2.12.25: allow manual assignees for tasks, meeting action items and direct inventory assignments.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
ALTER TABLE public.tasks
    ADD COLUMN IF NOT EXISTS manual_assignee_name TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS manual_assignee_contact TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS manual_assignee_department TEXT NOT NULL DEFAULT '';

-- Direct inventory assignment can also be recorded for someone without an account.
ALTER TABLE public.inventory_assignments
    ADD COLUMN IF NOT EXISTS manual_user_name TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS manual_user_contact TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS manual_user_department TEXT NOT NULL DEFAULT '';
