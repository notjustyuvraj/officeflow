-- NFED OfficeFlow 2.12.11: Leave management
-- Run once in the Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
CREATE TABLE IF NOT EXISTS public.leave_requests (
    id BIGSERIAL PRIMARY KEY,
    requester_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    leave_type TEXT NOT NULL CHECK (leave_type IN ('Casual','Sick','Annual','Personal','Unpaid','Other')),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    day_part TEXT NOT NULL DEFAULT 'Full day' CHECK (day_part IN ('Full day','First half','Second half')),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending','Approved','Rejected','Cancelled')),
    decision_comment TEXT NOT NULL DEFAULT '',
    attachment_name TEXT NOT NULL DEFAULT '',
    attachment_path TEXT NOT NULL DEFAULT '',
    attachment_type TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reviewed_by BIGINT REFERENCES public.users(id) ON DELETE SET NULL,
    reviewed_at TEXT,
    CONSTRAINT leave_requests_date_order CHECK (start_date <= end_date)
);
CREATE INDEX IF NOT EXISTS idx_leave_requests_requester_dates
    ON public.leave_requests(requester_id, start_date, end_date, status);
CREATE INDEX IF NOT EXISTS idx_leave_requests_status_dates
    ON public.leave_requests(status, start_date, end_date);
