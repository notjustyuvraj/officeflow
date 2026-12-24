# NFED OfficeFlow 2.12.27 — Procurement to Inventory automation

## What changed

### Office Orders
Office Orders now include an optional item list. For each row, choose an existing Inventory item or type a new item name, category and catalogue description. Add the authorised quantity, unit and an optional line description. Office Order item lines appear in Print / PDF output.

When an Office Order is saved, a new catalogue item is created (or an exact matching active item is reused) with **total quantity 0 and available quantity 0**. This makes the item available for selection in a future Purchase Order without falsely recording stock.

### Purchase Orders
Purchase Order lines support the same existing-item or new-item choice. You no longer need to open Inventory and manually create a zero-stock item before preparing a PO. A new item is added to the catalogue when the PO is saved. Existing item entries are reused when the item name matches and, when supplied, the category matches.

### Create PO from an approved Office Order
Select an approved Office Order in the Purchase Order form. If it has item lines, OfficeFlow automatically fills the PO line list with those items, quantities, units and descriptions. You can edit, add or remove lines before saving the PO. This reduces duplicate typing while preserving PO pricing, discount and GST values for you to enter.

### Stock is updated only on receipt
An Office Order or Purchase Order is not proof that goods have arrived. Creating, approving or sending an order does **not** increase stock. When goods physically arrive, open the sent PO and create a Goods Received Note (GRN). Only accepted quantities are added to `total_quantity` and `available_quantity`; rejected quantities are recorded but do not enter stock. Partial receipts are supported as before.

Example: A PO is raised for 10 laptops. The new catalogue item appears with stock 0. A GRN records 8 accepted and 2 rejected. Inventory increases by 8 only.

## Supabase deployment

1. Download a fresh backup from OfficeFlow and keep it outside the repository.
2. Open Supabase → SQL Editor.
3. Run `migrations/20261224_inventory_procurement_item_autocreate.sql` once. It creates only `inventory_office_order_items` and an index; existing inventory data and procurement records are preserved.
4. Keep `OFFICEFLOW_SKIP_DB_INIT=true` in Vercel.
5. Deploy the full 2.12.27 project ZIP and verify on a Preview deployment first.
6. Test creating an Office Order with a new item, approving it, linking it to a PO, and recording a GRN with accepted and rejected quantities. Confirm only accepted quantity enters stock.

Local installations create the new table automatically through the normal schema initialisation. The new table is included in OfficeFlow backup/restore and `migrate_to_cloud.py`.

## Permissions
Only Admin and Executive can access procurement and create these orders. Existing inventory role permissions remain unchanged.
