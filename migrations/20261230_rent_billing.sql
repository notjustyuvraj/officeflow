-- NFED 2.12.40 Rent & Billing Management
-- Safe additive migration for an existing Supabase PostgreSQL database.
CREATE TABLE IF NOT EXISTS rent_invoices (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    due_date TEXT NOT NULL,
    amount_paise BIGINT NOT NULL CHECK(amount_paise > 0),
    paid_amount_paise BIGINT NOT NULL DEFAULT 0 CHECK(paid_amount_paise >= 0),
    late_fee_paise BIGINT NOT NULL DEFAULT 0 CHECK(late_fee_paise >= 0),
    late_fee_applied_paise BIGINT NOT NULL DEFAULT 0 CHECK(late_fee_applied_paise >= 0),
    status TEXT NOT NULL DEFAULT 'Open' CHECK(status IN ('Open','Partially Paid','Paid','Cancelled')),
    notes TEXT NOT NULL DEFAULT '',
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(startup_id, period_start, period_end),
    CHECK(period_start <= period_end)
);
CREATE TABLE IF NOT EXISTS rent_payments (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    amount_paise BIGINT NOT NULL CHECK(amount_paise > 0),
    payment_date TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    transaction_reference TEXT NOT NULL DEFAULT '',
    receipt_upload_name TEXT NOT NULL,
    receipt_path TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Approved','Rejected')),
    submitted_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at TEXT DEFAULT NULL,
    review_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_payment_allocations (
    id BIGSERIAL PRIMARY KEY,
    payment_id BIGINT REFERENCES rent_payments(id) ON DELETE RESTRICT,
    invoice_id BIGINT NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    amount_paise BIGINT NOT NULL CHECK(amount_paise > 0),
    allocation_source TEXT NOT NULL DEFAULT 'payment' CHECK(allocation_source IN ('payment','credit')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_credit_ledger (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    payment_id BIGINT REFERENCES rent_payments(id) ON DELETE SET NULL,
    invoice_id BIGINT REFERENCES rent_invoices(id) ON DELETE SET NULL,
    entry_type TEXT NOT NULL CHECK(entry_type IN ('advance_credit','credit_applied','adjustment','refund')),
    amount_paise BIGINT NOT NULL CHECK(amount_paise <> 0),
    note TEXT NOT NULL DEFAULT '',
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_invoice_history (
    id BIGSERIAL PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    changed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    change_type TEXT NOT NULL,
    previous_data TEXT NOT NULL DEFAULT '{}',
    new_data TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_reminder_events (
    id BIGSERIAL PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    event_key TEXT NOT NULL,
    due_date_snapshot TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    UNIQUE(invoice_id, event_key, due_date_snapshot)
);
CREATE INDEX IF NOT EXISTS idx_rent_invoices_startup_period ON rent_invoices(startup_id, period_start, period_end);
CREATE INDEX IF NOT EXISTS idx_rent_invoices_due_status ON rent_invoices(status, due_date, period_end);
CREATE INDEX IF NOT EXISTS idx_rent_payments_startup_status ON rent_payments(startup_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rent_allocations_invoice ON rent_payment_allocations(invoice_id, id);
CREATE INDEX IF NOT EXISTS idx_rent_credit_startup ON rent_credit_ledger(startup_id, id);
CREATE INDEX IF NOT EXISTS idx_rent_reminder_due ON rent_reminder_events(due_date_snapshot, sent_at);

-- Keep rent ledgers server-only. The Flask backend uses its privileged database connection.
ALTER TABLE public.rent_invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rent_payments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rent_payment_allocations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rent_credit_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rent_invoice_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rent_reminder_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.rent_invoices, public.rent_payments, public.rent_payment_allocations, public.rent_credit_ledger, public.rent_invoice_history, public.rent_reminder_events FROM anon, authenticated;
