-- NFED OfficeFlow 2.12.27 — Office Order item lines and catalogue auto-creation.
-- Run once in Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
CREATE TABLE IF NOT EXISTS inventory_office_order_items (
    id BIGSERIAL PRIMARY KEY,
    office_order_id BIGINT NOT NULL REFERENCES inventory_office_orders(id) ON DELETE CASCADE,
    item_id BIGINT NOT NULL REFERENCES inventory_items(id) ON DELETE RESTRICT,
    description TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    unit TEXT NOT NULL DEFAULT 'Nos',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_oo_items_order ON inventory_office_order_items(office_order_id, id);
