# NFED 2.12.40 — Rent & Billing deployment notes

## Supabase PostgreSQL

For Vercel deployments that use `OFFICEFLOW_SKIP_DB_INIT=true`, run the following migration once in the Supabase SQL Editor before deploying:

`migrations/20261230_rent_billing.sql`

The migration creates the rent invoices, payment submissions, payment allocations, advance-credit ledger, invoice history, and reminder-event tables. The rent ledger tables are protected with row-level security and direct access is revoked from `anon` and `authenticated`; the Flask backend accesses them through its server-side database connection.

## Scheduled reminders

Configure `CRON_SECRET` as a Vercel production environment variable. The daily `/api/cron/daily-operations` schedule calls the rent reminder processor. Confirm the scheduled invocation succeeds in the Vercel deployment logs before relying on automatic reminders.

## Payment workflow

- Admin creates rent invoices with per-startup period start/end dates, due date, rent amount, and optional cycle-end late fee.
- Admin can revise invoice dates and charges; changes are recorded in invoice history and reminder events for the old due date are reset.
- Founders/cofounders submit payment details and a PDF/image receipt for review.
- Only an Admin-approved payment is allocated. Allocation covers the oldest outstanding invoices first; any excess is recorded as advance credit for future invoices.
- Reminders are idempotent and run from five days before through five days after a due date. Partial/approved coverage is accounted for before reminders are sent.
- Late fees are applied once, at cycle end, only when a balance remains outstanding after the five-day grace period and a late fee has been configured.

## Before production use

Test one new invoice, one date/amount revision, one receipt submission, one approval, one rejection, one advance payment, and one overdue reminder in a staging deployment. Confirm storage upload/download and the cron invocation with real deployment credentials. Do not put production `.env` values, databases, or user-uploaded files into the source ZIP.
