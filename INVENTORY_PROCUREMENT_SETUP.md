# NFED OfficeFlow 2.12.19 — Inventory Procurement Setup

## What was added

Open **Inventory → Procurement & Orders**. The feature is intended for the NFED Admin and Executive roles. It does not replace the existing inventory issue/return workflow.

### Supplier directory

Save a supplier's name, GSTIN (optional), billing address, contact person, email and phone number. A snapshot of these details is copied onto each Purchase Order so a future supplier-directory edit does not rewrite an older PO.

### Office Orders

Office Orders are internal approvals or administrative instructions. A record can include its subject, order and effective dates, purpose/instructions, issued-to person or department, linked inventory request, authorised signatory, remarks, signed supporting document and optional item lines. Each item line can select an existing Inventory catalogue item or define a new item with name, category and description, plus quantity and unit. A new catalogue item is created with zero stock as the Office Order is saved. Item lines appear in Print / PDF output. The system assigns a financial-year number such as `NFED/OO/2026-27/00001`.

Workflow: **Draft → Submitted → Approved / Rejected**. An approved Office Order can later be closed. Only an approved Office Order can be selected as the linked authorisation on a new Purchase Order. Linking is optional if the purchase is not based on an Office Order.

### Purchase Orders

A PO is the supplier-facing order. It snapshots the supplier's details and records the PO date, required delivery date/location, optional linked approved Office Order, payment terms, delivery terms, notes and up to 40 item lines. Each line can select an existing catalogue item or enter a new item's name, category and catalogue description, along with quantity, unit, rate, discount percentage and tax/GST percentage. Totals are calculated by the application. Attachments can include the supplier quotation and a signed PO. When an approved Office Order with item lines is selected, those items and quantities automatically pre-fill the PO form; the lines remain editable.

The generated reference follows `NFED/PO/<financial-year>/<serial>`. The status workflow is **Draft → Approved → Sent → Partially Received → Fully Received**. A Draft, Approved or Sent PO may be cancelled if no receipt has been recorded. Print / Save as PDF opens an NFED-branded document layout.

You no longer need to create a new catalogue item manually before placing an order. Saving an Office Order or Purchase Order with a new item automatically adds or reuses the matching Inventory catalogue entry with `total_quantity=0` and `available_quantity=0`. A newly entered item therefore appears in Inventory, but cannot be issued while stock is zero. Rejected/cancelled procurement does not create stock. Only accepted GRN quantities increase the stock balance.

### Goods Received Notes (GRNs)

Use the PO detail page after the PO is marked Sent. For each line, enter quantity physically received and quantity accepted. The difference is recorded as rejected and requires a rejection reason. The supplier challan/delivery note number, recipient, notes and an optional challan attachment can also be saved. Partial deliveries can be recorded on multiple GRNs.

**Only accepted quantity is added to `total_quantity` and `available_quantity`.** Rejected units are tracked on the GRN and are not added to inventory. Quantities received across GRNs cannot exceed the PO line quantity. The PO changes to Partially Received or Fully Received when quantities are recorded.

### Register search and exports

The procurement page has one search box that filters visible supplier, Office Order, Purchase Order, GRN and document-archive rows (including item names shown in the registers). The Document Archive lists private files attached to Office Orders, Purchase Orders and GRNs. Use the three CSV links to download Office Orders, the Purchase Order register and the GRN register. CSV text cells beginning with spreadsheet formula characters are escaped.

## Permissions

| Role | Inventory | Procurement |
|---|---|---|
| Admin | Manage catalogue, requests, issues, assignments and returns | Full supplier, Office Order, PO, GRN, attachment and export access |
| Executive | Same operational inventory-management permissions as Admin | Full supplier, Office Order, PO, GRN, attachment and export access |
| Intern | Submit own item requests and view own request/assignment history | No procurement page, document, attachment or export access |
| Founder / Mentor | No Inventory navigation/access | No procurement access |

The procurement routes and file-download endpoints enforce the Admin/Executive inventory-manager guard on the server. Hiding a navigation link is not the only access control.

## Deployment to the existing Vercel + Supabase environment

1. **Take a fresh OfficeFlow backup first.** Download it from the Admin backup area. Keep a separate copy outside the repository.
2. Check which earlier OfficeFlow SQL migration files have already been applied in the live Supabase project. Do not run the same completed migration again unnecessarily.
3. The original procurement tables should already exist from `migrations/20261223_inventory_procurement.sql`. For OfficeFlow 2.12.27, open Supabase → SQL Editor and execute `migrations/20261224_inventory_procurement_item_autocreate.sql` once. It adds the Office Order item-line table and index without deleting or rewriting existing inventory records.
4. Keep `OFFICEFLOW_SKIP_DB_INIT=true` in Vercel. The runtime will not create this schema when that flag is enabled; the one-time SQL migration must be applied first. Do not paste `DATABASE_URL` or the Supabase service-role key into chat or source files.
5. Deploy the 2.12.27 source to a Vercel Preview first. Check `/health`, login as an Admin and an Executive, then verify that an Intern receives a forbidden response when opening `/inventory/procurement` directly.
6. Create an Office Order with a new item, submit and approve it, then create a linked PO and confirm the item lines are pre-filled. Also create a PO with an item entered directly. Verify that both new items appear in Inventory at zero stock.
7. Approve and send a test PO. Record a GRN with a mixture of accepted and rejected units. Confirm only accepted units enter stock. Try a partial receipt and then a second GRN for the remaining balance.
8. Test the print layouts, private attachment downloads, search and all three CSV exports. Confirm the documents stay accessible after a new deployment. Only then promote the Preview to Production.

For a traditional local or long-running host where `OFFICEFLOW_SKIP_DB_INIT` is not enabled, the existing `init_db()` routine calls the new SQLite/PostgreSQL schema helper automatically on application start. Do not rely on a Vercel cold start for migrations.

## Document formats and caveat

The print layouts are generic NFED-branded Office Order and Purchase Order templates, designed to be printed or saved from the browser as PDF. No NFED sample Office Order or Purchase Order document was provided with this implementation, so their exact institutional wording, clauses, signatory blocks, letterhead placement and reference format have not been matched to a sample. Replace or adjust those templates after the official formats are supplied.

## Verification

The current prepared source's available automated checks report **197 passed, 2 skipped**. Flask route-level integration tests, including end-to-end procurement workflows, are skipped in the current build environment because Flask is not installed there. One pre-existing pytest warning comes from `tests/test_intern_profile_completion.py::test_env` returning a Jinja environment. Install the packages in `requirements.txt`, then run `python -m pytest -q` locally to execute the route-level integration tests.
