-- NFED OfficeFlow 2.12.19: Inventory procurement module.
-- Run once in the Supabase SQL Editor before deploying when OFFICEFLOW_SKIP_DB_INIT=true.
CREATE TABLE IF NOT EXISTS inventory_suppliers (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    gstin TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    contact_person TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_suppliers_active ON inventory_suppliers(active, name);
CREATE TABLE IF NOT EXISTS inventory_office_orders (
    id BIGSERIAL PRIMARY KEY,
    order_number TEXT NOT NULL UNIQUE,
    subject TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    issued_to TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    reference_request_id BIGINT REFERENCES inventory_requests(id) ON DELETE SET NULL,
    order_date TEXT NOT NULL,
    effective_date TEXT NOT NULL DEFAULT '',
    authorised_signatory TEXT NOT NULL DEFAULT '',
    remarks TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Draft',
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    approved_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    approved_at TEXT DEFAULT NULL,
    rejected_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    rejected_at TEXT DEFAULT NULL,
    closed_at TEXT DEFAULT NULL,
    signed_document_name TEXT NOT NULL DEFAULT '',
    signed_document_path TEXT NOT NULL DEFAULT '',
    signed_document_type TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_office_orders_status ON inventory_office_orders(status, order_date DESC);
CREATE TABLE IF NOT EXISTS inventory_purchase_orders (
    id BIGSERIAL PRIMARY KEY,
    po_number TEXT NOT NULL UNIQUE,
    supplier_id BIGINT REFERENCES inventory_suppliers(id) ON DELETE SET NULL,
    supplier_name TEXT NOT NULL,
    supplier_gstin TEXT NOT NULL DEFAULT '',
    supplier_address TEXT NOT NULL DEFAULT '',
    supplier_contact TEXT NOT NULL DEFAULT '',
    supplier_email TEXT NOT NULL DEFAULT '',
    supplier_phone TEXT NOT NULL DEFAULT '',
    office_order_id BIGINT REFERENCES inventory_office_orders(id) ON DELETE SET NULL,
    order_date TEXT NOT NULL,
    delivery_date TEXT NOT NULL DEFAULT '',
    delivery_location TEXT NOT NULL DEFAULT '',
    payment_terms TEXT NOT NULL DEFAULT '',
    delivery_terms TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Draft',
    subtotal NUMERIC(14,2) NOT NULL DEFAULT 0,
    tax_total NUMERIC(14,2) NOT NULL DEFAULT 0,
    grand_total NUMERIC(14,2) NOT NULL DEFAULT 0,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    approved_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    approved_at TEXT DEFAULT NULL,
    sent_at TEXT DEFAULT NULL,
    quotation_name TEXT NOT NULL DEFAULT '',
    quotation_path TEXT NOT NULL DEFAULT '',
    quotation_type TEXT NOT NULL DEFAULT '',
    signed_po_name TEXT NOT NULL DEFAULT '',
    signed_po_path TEXT NOT NULL DEFAULT '',
    signed_po_type TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_purchase_orders_status ON inventory_purchase_orders(status, order_date DESC);
CREATE INDEX IF NOT EXISTS idx_inventory_purchase_orders_supplier ON inventory_purchase_orders(supplier_id, order_date DESC);
CREATE TABLE IF NOT EXISTS inventory_purchase_order_items (
    id BIGSERIAL PRIMARY KEY,
    purchase_order_id BIGINT NOT NULL REFERENCES inventory_purchase_orders(id) ON DELETE CASCADE,
    item_id BIGINT NOT NULL REFERENCES inventory_items(id) ON DELETE RESTRICT,
    description TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    received_quantity INTEGER NOT NULL DEFAULT 0 CHECK(received_quantity >= 0 AND received_quantity <= quantity),
    unit TEXT NOT NULL DEFAULT 'Nos',
    unit_rate NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK(unit_rate >= 0),
    discount_percent NUMERIC(5,2) NOT NULL DEFAULT 0 CHECK(discount_percent >= 0 AND discount_percent <= 100),
    tax_percent NUMERIC(5,2) NOT NULL DEFAULT 0 CHECK(tax_percent >= 0 AND tax_percent <= 100),
    taxable_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
    tax_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
    line_total NUMERIC(14,2) NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_inventory_po_items_order ON inventory_purchase_order_items(purchase_order_id, id);
CREATE TABLE IF NOT EXISTS inventory_goods_receipts (
    id BIGSERIAL PRIMARY KEY,
    grn_number TEXT NOT NULL UNIQUE,
    purchase_order_id BIGINT NOT NULL REFERENCES inventory_purchase_orders(id) ON DELETE RESTRICT,
    receipt_date TEXT NOT NULL,
    supplier_challan_number TEXT NOT NULL DEFAULT '',
    received_by TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    challan_name TEXT NOT NULL DEFAULT '',
    challan_path TEXT NOT NULL DEFAULT '',
    challan_type TEXT NOT NULL DEFAULT '',
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_grn_po ON inventory_goods_receipts(purchase_order_id, receipt_date DESC);
CREATE TABLE IF NOT EXISTS inventory_goods_receipt_items (
    id BIGSERIAL PRIMARY KEY,
    goods_receipt_id BIGINT NOT NULL REFERENCES inventory_goods_receipts(id) ON DELETE CASCADE,
    purchase_order_item_id BIGINT NOT NULL REFERENCES inventory_purchase_order_items(id) ON DELETE RESTRICT,
    quantity_received INTEGER NOT NULL CHECK(quantity_received > 0),
    quantity_accepted INTEGER NOT NULL CHECK(quantity_accepted >= 0 AND quantity_accepted <= quantity_received),
    quantity_rejected INTEGER NOT NULL CHECK(quantity_rejected >= 0),
    rejection_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_inventory_grn_items_receipt ON inventory_goods_receipt_items(goods_receipt_id, id);
