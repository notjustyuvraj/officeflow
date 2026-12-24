# NFED OfficeFlow 2.12.26 — Manual Assignees

## What changed

The existing **Choose from OfficeFlow users** assignment option remains available. Admins and Executives can now switch to **Manually enter a person** and record:

- Full name (required)
- Contact (optional; phone number, email or another contact detail)
- Department (optional free-text field; no predefined department list)

This is available in three places:

1. **Tasks → Assign task**
2. **Meetings → Action items**
3. **Inventory → Assign an item** (the direct issue form)

Manual assignees do not need an OfficeFlow account. They do not receive a login or in-app notification and cannot update a task through OfficeFlow. Manual tasks remain on the manager workboard. For Inventory, the recipient appears in the Admin / Executive current-loans register, including their contact and department. Returns still increase available stock, while the manual recipient is not shown as a logged-in user's personal loan. Admin task CSV export includes the manually entered contact and department.

## Database migration for Vercel / Supabase

If Vercel has `OFFICEFLOW_SKIP_DB_INIT=true` (the standard setup for this deployment), apply the migration before deploying the code:

1. Take a fresh Supabase database backup.
2. Open **Supabase → SQL Editor**.
3. Open `migrations/20261224_manual_task_assignees.sql` from this package, copy its complete contents, and run it.
4. Confirm the query succeeds. It adds three columns to `public.tasks` and three columns to `public.inventory_assignments`; it does not delete or rewrite existing records.

No new environment variables or dependencies are required.

For local SQLite or a deployment where application schema initialization is enabled, OfficeFlow adds the new columns automatically during startup.

## Deploy

1. Replace the project source with the contents of `NFED_OfficeFlow_Vercel_2.12.26_Inventory_Descriptions_Search.zip`.
2. Keep the existing Vercel environment variables unchanged. Do not upload or commit a real `.env` file.
3. Commit and push the update to the connected GitHub branch, then redeploy from Vercel if automatic deployment does not start.
4. Sign in as Admin or Executive and test both assignment forms.

## Verification

Verified in this package:

- `python -m py_compile app.py`
- `python -m pytest -q` — **196 passed, 2 skipped**. One existing pytest warning remains in `tests/test_intern_profile_completion.py::test_env` because that test returns a Jinja environment instead of `None`.

This package has not been pushed to GitHub or deployed to Vercel.
