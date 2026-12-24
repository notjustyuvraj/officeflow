# NFED OfficeFlow 2.12.24 — Inventory item images

## What changed

Admins and Executives can now attach one product/item photo while adding or editing an Inventory item. The existing fields remain: item name, category and opening stock quantity. JPG, PNG and WEBP files are accepted up to 3 MB.

The uploaded photo appears as a thumbnail in the Admin / Executive master stock list and as a larger card in the Intern item catalogue. A photo is optional; older items remain intact and show a placeholder until a photo is added. Managers can replace or remove a photo when editing an item.

## Storage and access

- Image bytes are stored in the existing `officeflow-uploads` Supabase Storage bucket under `inventory_items/<item-id>/`.
- Keep the bucket private. No public bucket policy or new environment variable is required.
- OfficeFlow serves item photos through `/inventory/items/<item-id>/image`, protected by the existing Inventory access check (Admin, Executive and Intern only).
- The database stores only the private object path, sanitized filename and validated content type.
- Only Admin and Executive can create, replace or remove item images because item editing remains manager-only.

## Vercel deployment

1. Take a fresh Supabase database backup.
2. If `OFFICEFLOW_SKIP_DB_INIT=true`, open Supabase → SQL Editor and run `migrations/20261224_inventory_item_images.sql` once.
3. Keep `OFFICEFLOW_SKIP_DB_INIT=true` after running the migration.
4. Replace the application source with the contents of the 2.12.24 ZIP.
5. Push the changes to GitHub and deploy through Vercel.
6. Test by adding a sample item with an image, viewing it in the master list, and checking that an Intern can see the photo in the catalogue.

If `OFFICEFLOW_SKIP_DB_INIT` is not enabled on a long-running deployment, the application adds the three metadata columns during normal schema initialization. No existing inventory item, request, assignment, supplier, order or receipt is deleted or reset.

## Local deployment

The application adds the same columns to an existing SQLite database during startup. Local image bytes are written to the configured uploads directory. No manual SQLite migration is required.

## Release tests

The test suite verifies the image metadata schema, optional defaults, image upload configuration, role-protected image route, multipart form fields, item catalogue presentation, template compilation and migration/backup wiring.


## Inventory photo optimization (2.12.24)
Newly uploaded item photos are normalized and compressed to WebP, with a 320px thumbnail generated for the list/catalogue. The thumbnail appears beside the item name; clicking it opens the full-size optimized image in a new tab. No SQL migration is required.

After deploying, optionally run `python scripts/optimize_inventory_images.py` once to convert existing inventory images and generate thumbnails. Take a database and Storage backup first. The script requires the same database and Supabase Storage environment variables as the application.
