-- OfficeFlow 2.12.23: optional image metadata for inventory catalogue items.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
-- Item image bytes remain in the existing private officeflow-uploads bucket.
ALTER TABLE public.inventory_items
    ADD COLUMN IF NOT EXISTS image_path TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS image_name TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS image_type TEXT NOT NULL DEFAULT '';

COMMENT ON COLUMN public.inventory_items.image_path IS 'Private Supabase Storage key for the item image; empty when no image is uploaded.';
COMMENT ON COLUMN public.inventory_items.image_name IS 'Sanitized original filename for the item image.';
COMMENT ON COLUMN public.inventory_items.image_type IS 'Validated raster image content type (JPG, PNG or WEBP).';
