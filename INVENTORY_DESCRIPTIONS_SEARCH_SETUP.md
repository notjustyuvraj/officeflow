# NFED OfficeFlow 2.12.26 — Inventory descriptions and search

## What changed

- Admins and Executives can enter an optional description (maximum 1,000 characters) when adding an item.
- The Edit form allows the description to be changed later.
- Descriptions appear below the item name in the master inventory list and in the staff catalogue.
- Both views have a live search field that matches item name, category and description. Results update as the user types; no page reload is required.
- Existing inventory items are preserved. Their description is blank until an Admin or Executive adds one.

## Supabase / Vercel deployment

1. Back up the Supabase database.
2. Open Supabase Dashboard → SQL Editor.
3. Run the complete file `migrations/20261224_inventory_item_descriptions.sql` once.
4. Replace the project source with the contents of `NFED_OfficeFlow_Vercel_2.12.26_Inventory_Descriptions_Search.zip`.
5. Commit and push the changes to GitHub, then deploy from Vercel.
6. Keep the existing environment variables and `OFFICEFLOW_SKIP_DB_INIT=true` setting unchanged.

The migration is additive and idempotent: it adds one column to `public.inventory_items` and does not change existing item data. No new environment variable, bucket, or image conversion is required.

## Local SQLite deployment

No manual SQL step is needed. The application schema helper adds the `description` column automatically when the app initializes its database.

## Verification

The update includes tests for the description column default and persistence, save-route validation, template rendering, and both search controls. Run the complete test suite from the project root:

```bash
python -m pytest -q
```
