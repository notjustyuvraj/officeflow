-- NFED OfficeFlow 2.12.26: add a searchable description to each inventory item.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
-- Existing inventory items are retained with an empty description.
ALTER TABLE public.inventory_items
    ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';
