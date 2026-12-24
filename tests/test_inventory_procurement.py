"""End-to-end local workflow checks for NFED procurement."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
_TEST_HOME = tempfile.TemporaryDirectory(prefix="officeflow-procurement-tests-")
os.environ["DATABASE_URL"] = ""
os.environ["OFFICEFLOW_INSTANCE_DIR"] = str(Path(_TEST_HOME.name) / "instance")
os.environ["OFFICEFLOW_UPLOAD_DIR"] = str(Path(_TEST_HOME.name) / "uploads")
os.environ["SECRET_KEY"] = "test-only-secret-do-not-use-in-production"
os.environ["APP_TIMEZONE"] = "Asia/Kolkata"

try:
    import app as officeflow
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"Flask integration dependencies are not installed: {exc.name}") from exc


class InventoryProcurementWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        officeflow.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)

    def setUp(self):
        with officeflow.db_session() as db:
            for table in (
                "inventory_goods_receipt_items", "inventory_goods_receipts",
                "inventory_purchase_order_items", "inventory_purchase_orders", "inventory_office_order_items",
                "inventory_office_orders", "inventory_suppliers", "inventory_assignments",
                "inventory_requests", "inventory_items", "audit_logs", "user_notifications", "users",
            ):
                db.execute(f"DELETE FROM {table}")
            for uid, username, full_name, role in (
                (1, "proc-admin", "Procurement Admin", "admin"),
                (2, "proc-exec", "Procurement Executive", "executive"),
                (3, "proc-intern", "Procurement Intern", "intern"),
            ):
                db.execute(
                    "INSERT INTO users (id, username, full_name, password_hash, role, active, created_at) VALUES (?, ?, ?, 'x', ?, 1, '2026-01-01')",
                    (uid, username, full_name, role),
                )
            db.execute(
                "INSERT INTO intern_profiles (user_id, identity_status, profile_completed_at, created_at, updated_at) "
                "VALUES (3, 'Verified', '2026-01-02', '2026-01-01', '2026-01-02')"
            )
            db.execute("INSERT INTO inventory_items (id, name, category, total_quantity, available_quantity, active, created_at, updated_at) VALUES (1, 'Office projector', 'AV', 0, 0, 1, '2026-01-01', '2026-01-01')")
            db.execute("INSERT INTO inventory_suppliers (id, name, gstin, address, created_at, updated_at) VALUES (1, 'North Star Supplies', '09ABCDE1234F1Z5', 'Noida, Uttar Pradesh', '2026-01-01', '2026-01-01')")
        self.admin = self.client_for(1)
        self.executive = self.client_for(2)
        self.intern = self.client_for(3)

    def client_for(self, user_id: int):
        client = officeflow.app.test_client()
        with officeflow.db_session() as db:
            user = db.execute("SELECT session_version FROM users WHERE id=?", (user_id,)).fetchone()
        with client.session_transaction() as session:
            session["user_id"] = user_id
            session["session_version"] = user["session_version"]
            session["_csrf_token"] = "test-csrf"
        return client

    def post(self, client, url, data):
        return client.post(url, data={"csrf_token": "test-csrf", **data}, follow_redirects=False)

    def test_role_boundary_and_complete_office_order_po_grn_flow(self):
        self.assertEqual(self.admin.get("/inventory/procurement").status_code, 200)
        self.assertEqual(self.executive.get("/inventory/procurement").status_code, 200)
        self.assertEqual(self.intern.get("/inventory/procurement").status_code, 403)
        self.assertEqual(self.intern.get("/inventory/procurement/export.csv?type=purchase_orders").status_code, 403)
        self.assertEqual(self.intern.get("/inventory").status_code, 200)

        office_order_response = self.post(self.admin, "/inventory/procurement/office-orders/new", {
            "subject": "Approval to purchase projector",
            "purpose": "Procure one projector for the meeting room.",
            "issued_to": "Administration Department",
            "department": "Administration",
            "order_date": "2026-12-23",
            "effective_date": "2026-12-24",
            "authorised_signatory": "Director",
            "remarks": "Budget checked.",
        })
        self.assertEqual(office_order_response.status_code, 302)
        with officeflow.db_session() as db:
            office_order = db.execute("SELECT * FROM inventory_office_orders").fetchone()
        self.assertEqual(office_order["status"], "Draft")
        self.assertTrue(office_order["order_number"].startswith("NFED/OO/"))

        self.post(self.admin, f"/inventory/procurement/office-orders/{office_order['id']}/action", {"action": "submit"})
        self.post(self.executive, f"/inventory/procurement/office-orders/{office_order['id']}/action", {"action": "approve"})
        with officeflow.db_session() as db:
            self.assertEqual(db.execute("SELECT status FROM inventory_office_orders WHERE id=?", (office_order["id"],)).fetchone()["status"], "Approved")

        po_response = self.post(self.admin, "/inventory/procurement/purchase-orders/new", {
            "supplier_id": "1",
            "office_order_id": str(office_order["id"]),
            "order_date": "2026-12-23",
            "delivery_date": "2026-12-30",
            "delivery_location": "NFED Office, Greater Noida",
            "payment_terms": "Within 30 days of invoice",
            "delivery_terms": "Deliver in working condition",
            "item_id": ["1"],
            "description": ["Full HD meeting room projector"],
            "quantity": ["5"],
            "unit": ["Nos"],
            "unit_rate": ["20000"],
            "discount_percent": ["0"],
            "tax_percent": ["18"],
        })
        self.assertEqual(po_response.status_code, 302)
        with officeflow.db_session() as db:
            po = db.execute("SELECT * FROM inventory_purchase_orders").fetchone()
            line = db.execute("SELECT * FROM inventory_purchase_order_items WHERE purchase_order_id=?", (po["id"],)).fetchone()
            stock = db.execute("SELECT total_quantity, available_quantity FROM inventory_items WHERE id=1").fetchone()
        self.assertEqual(po["status"], "Draft")
        self.assertEqual(round(po["grand_total"]), 118000)
        self.assertEqual(line["quantity"], 5)
        self.assertEqual((stock["total_quantity"], stock["available_quantity"]), (0, 0))

        self.post(self.executive, f"/inventory/procurement/purchase-orders/{po['id']}/action", {"action": "approve"})
        self.post(self.executive, f"/inventory/procurement/purchase-orders/{po['id']}/action", {"action": "send"})
        with officeflow.db_session() as db:
            self.assertEqual(db.execute("SELECT status FROM inventory_purchase_orders WHERE id=?", (po["id"],)).fetchone()["status"], "Sent")

        grn_response = self.post(self.admin, f"/inventory/procurement/purchase-orders/{po['id']}/receipts/new", {
            "receipt_date": "2026-12-24",
            "supplier_challan_number": "DC-1001",
            "received_by": "Office Admin",
            f"received_{line['id']}": "3",
            f"accepted_{line['id']}": "2",
            f"rejection_{line['id']}": "One unit damaged",
        })
        self.assertEqual(grn_response.status_code, 302)
        with officeflow.db_session() as db:
            stock = db.execute("SELECT total_quantity, available_quantity FROM inventory_items WHERE id=1").fetchone()
            po_status = db.execute("SELECT status FROM inventory_purchase_orders WHERE id=?", (po["id"],)).fetchone()["status"]
            grn = db.execute("SELECT * FROM inventory_goods_receipts WHERE purchase_order_id=?", (po["id"],)).fetchone()
        self.assertEqual((stock["total_quantity"], stock["available_quantity"]), (2, 2))
        self.assertEqual(po_status, "Partially Received")
        self.assertTrue(grn["grn_number"].startswith("NFED/GRN/"))

        self.post(self.admin, f"/inventory/procurement/purchase-orders/{po['id']}/receipts/new", {
            "receipt_date": "2026-12-26",
            "supplier_challan_number": "DC-1002",
            "received_by": "Office Admin",
            f"received_{line['id']}": "2",
            f"accepted_{line['id']}": "2",
        })
        with officeflow.db_session() as db:
            stock = db.execute("SELECT total_quantity, available_quantity FROM inventory_items WHERE id=1").fetchone()
            po_status = db.execute("SELECT status FROM inventory_purchase_orders WHERE id=?", (po["id"],)).fetchone()["status"]
            receipt_count = db.execute("SELECT COUNT(*) AS n FROM inventory_goods_receipts WHERE purchase_order_id=?", (po["id"],)).fetchone()["n"]
        self.assertEqual((stock["total_quantity"], stock["available_quantity"]), (4, 4))
        self.assertEqual(po_status, "Fully Received")
        self.assertEqual(receipt_count, 2)

        self.assertEqual(self.admin.get(f"/inventory/procurement/purchase-orders/{po['id']}").status_code, 200)
        self.assertEqual(self.admin.get(f"/inventory/procurement/purchase-orders/{po['id']}/print").status_code, 200)
        self.assertEqual(self.admin.get(f"/inventory/procurement/office-orders/{office_order['id']}/print").status_code, 200)

    def test_purchase_order_requires_approved_linked_office_order_and_received_units_cannot_exceed_open_qty(self):
        self.post(self.admin, "/inventory/procurement/office-orders/new", {
            "subject": "Awaiting approval", "order_date": "2026-12-23"
        })
        with officeflow.db_session() as db:
            order = db.execute("SELECT id FROM inventory_office_orders").fetchone()
        result = self.post(self.admin, "/inventory/procurement/purchase-orders/new", {
            "supplier_id": "1", "office_order_id": str(order["id"]), "order_date": "2026-12-23",
            "item_id": ["1"], "description": ["Projector"], "quantity": ["1"], "unit": ["Nos"],
            "unit_rate": ["10"], "discount_percent": ["0"], "tax_percent": ["0"],
        })
        self.assertEqual(result.status_code, 302)
        with officeflow.db_session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) AS n FROM inventory_purchase_orders").fetchone()["n"], 0)


    def test_office_order_new_item_enters_catalogue_and_prefills_linked_po_without_stock(self):
        response = self.post(self.admin, "/inventory/procurement/office-orders/new", {
            "subject": "Approve new workstation purchase",
            "order_date": "2026-12-24",
            "oo_item_id": [""],
            "oo_new_item_name": ["Workstation computer"],
            "oo_new_item_category": ["IT Equipment"],
            "oo_new_item_description": ["Desktop workstation for design work"],
            "oo_line_description": ["16GB RAM, 512GB SSD"],
            "oo_quantity": ["3"],
            "oo_unit": ["Nos"],
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            order = db.execute("SELECT * FROM inventory_office_orders ORDER BY id DESC LIMIT 1").fetchone()
            item = db.execute("SELECT * FROM inventory_items WHERE name='Workstation computer'").fetchone()
            line = db.execute("SELECT * FROM inventory_office_order_items WHERE office_order_id=?", (order["id"],)).fetchone()
        self.assertIsNotNone(item)
        self.assertEqual((item["total_quantity"], item["available_quantity"]), (0, 0))
        self.assertEqual(item["category"], "IT Equipment")
        self.assertEqual(line["item_id"], item["id"])
        self.assertEqual(line["quantity"], 3)

        self.post(self.admin, f"/inventory/procurement/office-orders/{order['id']}/action", {"action": "submit"})
        self.post(self.executive, f"/inventory/procurement/office-orders/{order['id']}/action", {"action": "approve"})
        page = self.admin.get("/inventory/procurement")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Workstation computer", page.data)
        self.assertIn(b"office-order-items-map", page.data)
        print_page = self.admin.get(f"/inventory/procurement/office-orders/{order['id']}/print")
        self.assertIn(b"16GB RAM, 512GB SSD", print_page.data)

        po_response = self.post(self.admin, "/inventory/procurement/purchase-orders/new", {
            "supplier_id": "1", "office_order_id": str(order["id"]), "order_date": "2026-12-24",
            "item_id": [str(item["id"])], "new_item_name": [""], "new_item_category": [""],
            "new_item_description": [""], "description": ["16GB RAM, 512GB SSD"], "quantity": ["3"],
            "unit": ["Nos"], "unit_rate": ["45000"], "discount_percent": ["0"], "tax_percent": ["18"],
        })
        self.assertEqual(po_response.status_code, 302)
        with officeflow.db_session() as db:
            po = db.execute("SELECT * FROM inventory_purchase_orders ORDER BY id DESC LIMIT 1").fetchone()
            po_line = db.execute("SELECT * FROM inventory_purchase_order_items WHERE purchase_order_id=?", (po["id"],)).fetchone()
            item_count = db.execute("SELECT COUNT(*) AS n FROM inventory_items WHERE name='Workstation computer'").fetchone()["n"]
        self.assertEqual(po_line["item_id"], item["id"])
        self.assertEqual(item_count, 1)
        self.assertEqual(po["status"], "Draft")

    def test_purchase_order_can_create_new_catalogue_item_directly(self):
        response = self.post(self.admin, "/inventory/procurement/purchase-orders/new", {
            "supplier_id": "1", "order_date": "2026-12-24",
            "item_id": [""], "new_item_name": ["Ergonomic office chair"],
            "new_item_category": ["Furniture"], "new_item_description": ["Adjustable chair with lumbar support"],
            "description": ["Black, high-back"], "quantity": ["6"], "unit": ["Nos"],
            "unit_rate": ["7000"], "discount_percent": ["5"], "tax_percent": ["18"],
        })
        self.assertEqual(response.status_code, 302)
        with officeflow.db_session() as db:
            item = db.execute("SELECT * FROM inventory_items WHERE name='Ergonomic office chair'").fetchone()
            po = db.execute("SELECT * FROM inventory_purchase_orders ORDER BY id DESC LIMIT 1").fetchone()
            line = db.execute("SELECT * FROM inventory_purchase_order_items WHERE purchase_order_id=?", (po["id"],)).fetchone()
        self.assertIsNotNone(item)
        self.assertEqual((item["total_quantity"], item["available_quantity"]), (0, 0))
        self.assertEqual(item["category"], "Furniture")
        self.assertEqual(item["description"], "Adjustable chair with lumbar support")
        self.assertEqual(line["item_id"], item["id"])
        self.assertEqual(line["quantity"], 6)

    def test_same_new_catalogue_item_is_reused_instead_of_duplicated(self):
        with officeflow.db_session() as db:
            first_id = officeflow.procurement_resolve_catalogue_item(db, "", "USB-C Dock", "IT", "Docking station")
            second_id = officeflow.procurement_resolve_catalogue_item(db, "", "USB-C Dock", "IT", "")
            count = db.execute("SELECT COUNT(*) AS n FROM inventory_items WHERE name='USB-C Dock'").fetchone()["n"]
        self.assertEqual(first_id, second_id)
        self.assertEqual(count, 1)



if __name__ == "__main__":
    unittest.main()
