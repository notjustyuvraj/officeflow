"""Dependency-free checks for the OfficeFlow inventory schema and permissions wiring."""
import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from officeflow_security import ensure_sqlite_founder_schema

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")


def source_constant(name: str) -> str:
    tree = ast.parse(APP_TEXT)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            value = ast.literal_eval(node.value)
            if isinstance(value, str):
                return value
    raise AssertionError(f"Could not find string constant {name}")


class InventorySchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, role TEXT NOT NULL)")
        self.db.executemany(
            "INSERT INTO users (id, full_name, role) VALUES (?, ?, ?)",
            [(1, "Admin User", "admin"), (2, "Intern User", "intern"), (3, "Executive User", "executive")],
        )
        self.db.executescript(source_constant("SQLITE_INVENTORY_TABLES"))

    def tearDown(self):
        self.db.close()

    def test_schema_creates_three_inventory_tables(self):
        names = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"inventory_items", "inventory_requests", "inventory_assignments"}.issubset(names))
        assignment_columns = {row[1] for row in self.db.execute("PRAGMA table_info(inventory_assignments)")}
        self.assertTrue({"manual_user_name", "manual_user_contact", "manual_user_department"}.issubset(assignment_columns))

    def test_inventory_items_have_optional_image_metadata_and_description(self):
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(inventory_items)")}
        self.assertTrue({"image_path", "image_name", "image_type", "description"}.issubset(columns))
        self.db.execute("INSERT INTO inventory_items (name, total_quantity, available_quantity, created_at, updated_at) VALUES ('Mouse', 3, 3, 'now', 'now')")
        row = self.db.execute("SELECT image_path, image_name, image_type, description FROM inventory_items").fetchone()
        self.assertEqual(tuple(row), ("", "", "", ""))
        self.db.execute("UPDATE inventory_items SET description=? WHERE name='Mouse'", ("Wireless optical mouse with USB receiver",))
        self.assertEqual(self.db.execute("SELECT description FROM inventory_items WHERE name='Mouse'").fetchone()[0], "Wireless optical mouse with USB receiver")

    def test_issue_and_return_update_available_stock(self):
        self.db.execute("INSERT INTO inventory_items (name, category, total_quantity, available_quantity, created_at, updated_at) VALUES ('Laptop', 'IT', 5, 5, 'now', 'now')")
        item_id = self.db.execute("SELECT id FROM inventory_items").fetchone()["id"]
        self.db.execute("INSERT INTO inventory_requests (item_id, requester_id, quantity, reason, created_at, updated_at) VALUES (?, 2, 2, 'Work use', 'now', 'now')", (item_id,))
        request_id = self.db.execute("SELECT id FROM inventory_requests").fetchone()["id"]
        self.db.execute("UPDATE inventory_items SET available_quantity=available_quantity-2 WHERE id=? AND available_quantity>=2", (item_id,))
        self.db.execute("INSERT INTO inventory_assignments (item_id, user_id, request_id, quantity, returned_quantity, assigned_by, assigned_at) VALUES (?, 2, ?, 2, 0, 3, 'now')", (item_id, request_id))
        self.assertEqual(self.db.execute("SELECT available_quantity FROM inventory_items WHERE id=?", (item_id,)).fetchone()[0], 3)
        assignment_id = self.db.execute("SELECT id FROM inventory_assignments").fetchone()[0]
        self.db.execute("UPDATE inventory_assignments SET returned_quantity=2, returned_at='later' WHERE id=?", (assignment_id,))
        self.db.execute("UPDATE inventory_items SET available_quantity=available_quantity+2 WHERE id=?", (item_id,))
        self.assertEqual(self.db.execute("SELECT available_quantity FROM inventory_items WHERE id=?", (item_id,)).fetchone()[0], 5)


    def test_inventory_foreign_keys_survive_legacy_users_role_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            database_path = Path(folder) / "officeflow.db"
            db = sqlite3.connect(database_path)
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript("""
                CREATE TABLE startups (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL, password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin','intern')),
                    active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
                );
                INSERT INTO startups (id, name) VALUES (1, 'Legacy Startup');
                INSERT INTO users (id, username, full_name, password_hash, role, active, created_at)
                    VALUES (1, 'intern-one', 'Intern One', 'hash', 'intern', 1, 'now');
            """)
            db.executescript(source_constant("SQLITE_INVENTORY_TABLES"))
            db.execute("INSERT INTO inventory_items (id, name, total_quantity, available_quantity, created_at, updated_at) VALUES (1, 'Laptop', 2, 1, 'now', 'now')")
            db.execute("INSERT INTO inventory_requests (id, item_id, requester_id, quantity, status, created_at, updated_at) VALUES (1, 1, 1, 1, 'Issued', 'now', 'now')")
            db.execute("INSERT INTO inventory_assignments (id, item_id, user_id, request_id, quantity, returned_quantity, assigned_at) VALUES (1, 1, 1, 1, 1, 0, 'now')")
            db.commit()
            db.close()

            changed = ensure_sqlite_founder_schema(database_path)
            self.assertTrue(changed)
            verify = sqlite3.connect(database_path)
            verify.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(verify.execute("SELECT username, role FROM users WHERE id=1").fetchone(), ("intern-one", "intern"))
            self.assertEqual(verify.execute("SELECT COUNT(*) FROM inventory_requests WHERE requester_id=1").fetchone()[0], 1)
            self.assertEqual(verify.execute("SELECT COUNT(*) FROM inventory_assignments WHERE user_id=1").fetchone()[0], 1)
            self.assertEqual(verify.execute("PRAGMA foreign_key_check").fetchall(), [])
            verify.execute("INSERT INTO users (username, full_name, password_hash, role, created_at) VALUES ('exec-one','Exec One','hash','executive','now')")
            verify.commit()
            verify.close()

    def test_database_rejects_invalid_stock_counts(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_items (name, total_quantity, available_quantity, created_at, updated_at) VALUES ('Invalid', 2, 3, 'now', 'now')")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_items (name, total_quantity, available_quantity, created_at, updated_at) VALUES ('Invalid', -1, 0, 'now', 'now')")

    def test_assignment_requires_a_real_user_and_item(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_assignments (item_id, user_id, quantity, assigned_at) VALUES (999, 999, 1, 'now')")


class InventoryWiringTests(unittest.TestCase):
    def test_manager_routes_are_restricted_to_admin_and_executive(self):
        self.assertIn('if g.user["role"] not in {"admin", "executive"}:', APP_TEXT)
        for function_name in ("inventory_save_item", "inventory_archive_item", "inventory_issue_request", "inventory_reject_request", "inventory_assign_item", "inventory_return_assignment"):
            position = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, position - 180):position]
            self.assertIn("@inventory_manager_required", decorators, function_name)

    def test_other_roles_can_submit_requests_but_only_manage_own_records(self):
        position = APP_TEXT.index("def inventory_request_item(")
        decorators = APP_TEXT[max(0, position - 120):position]
        self.assertIn("@inventory_access_required", decorators)
        self.assertIn('"admin", "executive", "intern"', APP_TEXT[APP_TEXT.index("def inventory_access_required"):APP_TEXT.index("def intern_required")])
        self.assertIn("@login_required", APP_TEXT[APP_TEXT.index("def inventory_access_required"):APP_TEXT.index("def intern_required")])
        self.assertIn("WHERE r.requester_id=?", APP_TEXT)
        self.assertIn("WHERE a.user_id=?", APP_TEXT)

    def test_backup_and_cloud_migration_include_inventory_tables(self):
        for table in ("inventory_items", "inventory_requests", "inventory_assignments"):
            self.assertIn(f'"{table}"', APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")])
            self.assertIn(f'"{table}"', (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8"))

    def test_inventory_description_is_in_backup_restore_and_legacy_defaults(self):
        field_order_start = APP_TEXT.index('"inventory_items": [', APP_TEXT.index("field_order = {"))
        field_order_end = APP_TEXT.index('"inventory_requests": [', field_order_start)
        self.assertIn('"description"', APP_TEXT[field_order_start:field_order_end])
        restore_start = APP_TEXT.index('for row in tables.get("inventory_items", []):')
        self.assertIn('row.setdefault("description", "")', APP_TEXT[restore_start:restore_start + 250])

    def test_sidebar_shows_inventory_only_for_admin_executive_and_intern(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn("url_for('inventory_page')", base)
        self.assertIn("Request items", base)
        self.assertIn("Inventory", base)

        founder_start = base.index("{% elif g.user.role == 'founder' %}")
        mentor_start = base.index("{% else %}", founder_start)
        founder_nav = base[founder_start:mentor_start]
        mentor_end = base.index("{% endif %}", mentor_start)
        mentor_nav = base[mentor_start:mentor_end]
        self.assertNotIn("inventory_page", founder_nav)
        self.assertNotIn("inventory_page", mentor_nav)

    def test_inventory_page_and_request_routes_exclude_founders_and_mentors(self):
        self.assertIn('if g.user["role"] not in {"admin", "executive", "intern"}:', APP_TEXT)
        for function_name in ("inventory_page", "inventory_request_item"):
            position = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, position - 180):position]
            self.assertIn("@inventory_access_required", decorators, function_name)

    def test_inventory_managers_remain_admin_and_executive_only(self):
        self.assertIn('if g.user["role"] not in {"admin", "executive"}:', APP_TEXT)
        for function_name in ("inventory_save_item", "inventory_archive_item", "inventory_issue_request", "inventory_reject_request", "inventory_assign_item", "inventory_return_assignment"):
            position = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, position - 180):position]
            self.assertIn("@inventory_manager_required", decorators, function_name)

    def test_inventory_template_parses(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        env.get_template("inventory.html")

    def test_inventory_item_images_are_private_and_role_checked(self):
        self.assertIn("def store_inventory_item_image(", APP_TEXT)
        self.assertIn("INVENTORY_ITEM_IMAGE_MAX_BYTES = 3 * 1024 * 1024", APP_TEXT)
        self.assertIn('".webp": ("image/webp"', APP_TEXT)
        position = APP_TEXT.index("def inventory_item_image(")
        decorators = APP_TEXT[max(0, position - 160):position]
        self.assertIn("@inventory_access_required", decorators)
        self.assertIn('storage_download(requested_path)', APP_TEXT[position:position + 1000])
        self.assertIn('inventory_item_thumbnail_path(image_path)', APP_TEXT[position:position + 1000])
        self.assertIn('"image_path": "TEXT NOT NULL DEFAULT', APP_TEXT)
        for field in ("image_path", "image_name", "image_type"):
            self.assertIn(field, (ROOT / "migrations" / "20261224_inventory_item_images.sql").read_text(encoding="utf-8"))
            self.assertIn(field, (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8"))
        self.assertIn("description", (ROOT / "migrations" / "20261224_inventory_item_descriptions.sql").read_text(encoding="utf-8"))
        self.assertIn('row.setdefault("description", "")', (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8"))
        self.assertIn('"image_path", "image_name", "image_type"', APP_TEXT[APP_TEXT.index('"inventory_items": [', APP_TEXT.index("field_order = {")):APP_TEXT.index('"inventory_requests": [', APP_TEXT.index("field_order = {"))])
        self.assertIn('files/inventory-item-', APP_TEXT)
        self.assertIn('inventory_items/restore/', APP_TEXT)

    def test_manual_inventory_assignment_fields_and_migration_are_wired(self):
        template = (ROOT / "templates" / "inventory.html").read_text(encoding="utf-8")
        for field in ("manual_user_name", "manual_user_contact", "manual_user_department"):
            self.assertIn(f'name="{field}"', template)
            self.assertIn(field, APP_TEXT)
        self.assertIn('name="assignment_mode"', template)
        self.assertIn("Manually enter a person", template)
        self.assertIn("No OfficeFlow account is required", template)
        migration = (ROOT / "migrations" / "20261224_manual_task_assignees.sql").read_text(encoding="utf-8")
        self.assertIn("ALTER TABLE public.inventory_assignments", migration)
        self.assertIn("ALTER TABLE public.tasks", migration)
        self.assertIn("COALESCE(NULLIF(a.manual_user_name, '')", APP_TEXT)
        self.assertIn('manual_user_name, manual_user_contact, manual_user_department', APP_TEXT)
        backup = APP_TEXT[APP_TEXT.index('"inventory_assignments": [', APP_TEXT.index("field_order = {")):APP_TEXT.index('"inventory_suppliers": [', APP_TEXT.index("field_order = {"))]
        self.assertIn("manual_user_contact", backup)

    def test_inventory_template_supports_upload_edit_and_catalogue_images(self):
        template = (ROOT / "templates" / "inventory.html").read_text(encoding="utf-8")
        self.assertGreaterEqual(template.count('enctype="multipart/form-data"'), 2)
        self.assertIn('name="image"', template)
        self.assertIn('name="remove_image"', template)
        self.assertIn("inventory_item_image", template)
        self.assertIn("inventory-catalog-grid", template)
        self.assertIn("inventory-item-thumb", template)
        self.assertIn("inventory-item-identity", template)
        self.assertIn("target=\"_blank\"", template)

    def test_inventory_template_includes_description_and_live_search(self):
        template = (ROOT / "templates" / "inventory.html").read_text(encoding="utf-8")
        self.assertIn('name="description"', template)
        self.assertIn('id="inventory-search"', template)
        self.assertIn('id="inventory-catalog-search"', template)
        self.assertIn('data-inventory-row', template)
        self.assertIn('data-inventory-card', template)
        self.assertIn("item.description", template)
        self.assertIn("Search by item name, category or description", template)

    def test_inventory_save_route_validates_and_persists_description(self):
        start = APP_TEXT.index('def inventory_save_item():')
        end = APP_TEXT.index('@app.get("/inventory/items/<int:item_id>/image")', start)
        code = APP_TEXT[start:end]
        self.assertIn('request.form.get("description", "").strip()', code)
        self.assertIn('len(description) > 1000', code)
        self.assertIn('description=?, total_quantity=?', code)
        self.assertIn('category, description, total_quantity', code)

    def test_all_templates_parse(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for path in (ROOT / "templates").glob("*.html"):
            env.get_template(path.name)


if __name__ == "__main__":
    unittest.main()


class ProcurementSchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, role TEXT NOT NULL)")
        self.db.executemany(
            "INSERT INTO users (id, full_name, role) VALUES (?, ?, ?)",
            [(1, "Admin User", "admin"), (2, "Executive User", "executive")],
        )
        self.db.executescript(source_constant("SQLITE_INVENTORY_TABLES"))
        self.db.executescript(source_constant("SQLITE_INVENTORY_PROCUREMENT_TABLES"))

    def tearDown(self):
        self.db.close()

    def test_procurement_schema_creates_seven_linked_tables(self):
        names = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        expected = {
            "inventory_suppliers", "inventory_office_orders", "inventory_purchase_orders",
            "inventory_office_order_items", "inventory_purchase_order_items", "inventory_goods_receipts", "inventory_goods_receipt_items",
        }
        self.assertTrue(expected.issubset(names))

    def test_purchase_order_does_not_increase_stock_but_accepted_grn_does(self):
        self.db.execute("INSERT INTO inventory_items (id, name, category, total_quantity, available_quantity, created_at, updated_at) VALUES (1, 'Projector', 'AV', 0, 0, 'now', 'now')")
        self.db.execute("INSERT INTO inventory_suppliers (id, name, created_at, updated_at) VALUES (1, 'Demo Supplier', 'now', 'now')")
        self.db.execute("INSERT INTO inventory_office_orders (id, order_number, subject, order_date, status, created_at, updated_at) VALUES (1, 'NFED/OO/2026-27/00001', 'Projector purchase approval', '2026-12-23', 'Approved', 'now', 'now')")
        self.db.execute("INSERT INTO inventory_purchase_orders (id, po_number, supplier_id, supplier_name, office_order_id, order_date, status, subtotal, tax_total, grand_total, created_at, updated_at) VALUES (1, 'NFED/PO/2026-27/00001', 1, 'Demo Supplier', 1, '2026-12-23', 'Sent', 10000, 1800, 11800, 'now', 'now')")
        self.db.execute("INSERT INTO inventory_purchase_order_items (id, purchase_order_id, item_id, description, quantity, received_quantity, unit, unit_rate, tax_percent, taxable_amount, tax_amount, line_total) VALUES (1, 1, 1, 'Office projector', 5, 0, 'Nos', 2000, 18, 10000, 1800, 11800)")
        self.assertEqual(self.db.execute("SELECT total_quantity FROM inventory_items WHERE id=1").fetchone()[0], 0)

        self.db.execute("INSERT INTO inventory_goods_receipts (id, grn_number, purchase_order_id, receipt_date, created_at) VALUES (1, 'NFED/GRN/2026-27/00001', 1, '2026-12-23', 'now')")
        self.db.execute("INSERT INTO inventory_goods_receipt_items (goods_receipt_id, purchase_order_item_id, quantity_received, quantity_accepted, quantity_rejected, rejection_reason) VALUES (1, 1, 3, 2, 1, 'One unit damaged')")
        self.db.execute("UPDATE inventory_purchase_order_items SET received_quantity=received_quantity+3 WHERE id=1")
        self.db.execute("UPDATE inventory_items SET total_quantity=total_quantity+2, available_quantity=available_quantity+2 WHERE id=1")
        stock = self.db.execute("SELECT total_quantity, available_quantity FROM inventory_items WHERE id=1").fetchone()
        self.assertEqual((stock[0], stock[1]), (2, 2))
        line = self.db.execute("SELECT quantity, received_quantity FROM inventory_purchase_order_items WHERE id=1").fetchone()
        self.assertEqual((line[0], line[1]), (5, 3))

    def test_received_quantity_and_receipt_foreign_keys_are_constrained(self):
        self.db.execute("INSERT INTO inventory_items (id, name, total_quantity, available_quantity, created_at, updated_at) VALUES (1, 'Laptop', 0, 0, 'now', 'now')")
        self.db.execute("INSERT INTO inventory_suppliers (id, name, created_at, updated_at) VALUES (1, 'Supplier', 'now', 'now')")
        self.db.execute("INSERT INTO inventory_purchase_orders (id, po_number, supplier_name, supplier_id, order_date, created_at, updated_at) VALUES (1, 'PO-1', 'Supplier', 1, '2026-12-23', 'now', 'now')")
        self.db.execute("INSERT INTO inventory_purchase_order_items (id, purchase_order_id, item_id, quantity) VALUES (1, 1, 1, 2)")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_purchase_order_items (purchase_order_id, item_id, quantity, received_quantity) VALUES (1, 1, 2, 3)")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO inventory_goods_receipt_items (goods_receipt_id, purchase_order_item_id, quantity_received, quantity_accepted, quantity_rejected) VALUES (999, 1, 1, 1, 0)")


class ProcurementWiringTests(unittest.TestCase):
    def test_procurement_pages_and_actions_are_admin_executive_only(self):
        functions = (
            "inventory_procurement_page", "inventory_supplier_create", "inventory_office_order_create",
            "inventory_office_order_action", "inventory_purchase_order_create", "inventory_purchase_order_detail",
            "inventory_procurement_export",
            "inventory_purchase_order_action", "inventory_goods_receipt_create", "inventory_procurement_file",
            "inventory_office_order_print", "inventory_purchase_order_print",
        )
        for function_name in functions:
            position = APP_TEXT.index(f"def {function_name}(")
            decorators = APP_TEXT[max(0, position - 200):position]
            self.assertIn("@inventory_manager_required", decorators, function_name)

    def test_procurement_tables_are_in_backup_and_cloud_migration(self):
        for table in (
            "inventory_suppliers", "inventory_office_orders", "inventory_purchase_orders",
            "inventory_office_order_items", "inventory_purchase_order_items", "inventory_goods_receipts", "inventory_goods_receipt_items",
        ):
            self.assertIn(f'"{table}"', APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")])
            self.assertIn(f'"{table}"', (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8"))

    def test_procurement_templates_parse(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for name in ("inventory_procurement.html", "inventory_purchase_order_detail.html", "procurement_print.html"):
            env.get_template(name)

    def test_procurement_registers_include_search_and_csv_exports(self):
        template = (ROOT / "templates" / "inventory_procurement.html").read_text(encoding="utf-8")
        self.assertIn("procurement-search", template)
        self.assertIn("inventory_procurement_export", template)
        self.assertIn("document-archive", template)

    def test_office_order_item_lines_are_in_backup_restore_order(self):
        source = APP_TEXT
        self.assertIn("inventory_office_order_items", source[source.index("BACKUP_TABLES ="):source.index("def row_dict")])
        self.assertIn('"inventory_office_order_items": ["id", "office_order_id", "item_id", "description", "quantity", "unit", "created_at"]', source)
        delete_section = source[source.index('for table in ["support_ticket_events"'):source.index('field_order = {')]
        self.assertLess(delete_section.index('"inventory_office_order_items"'), delete_section.index('"inventory_office_orders"'))

    def test_procurement_forms_support_new_catalogue_items_and_office_order_prefill(self):
        template = (ROOT / "templates" / "inventory_procurement.html").read_text(encoding="utf-8")
        source = APP_TEXT
        for field in ("oo_new_item_name", "oo_new_item_category", "new_item_name", "new_item_category"):
            self.assertIn(field, template)
        self.assertIn("office-order-items-map", template)
        self.assertIn("linkedItems", template)
        self.assertIn("procurement_resolve_catalogue_item", source)
        self.assertIn("inventory_item_created_from_procurement", source)
        self.assertIn("item_summary", template)
        start = APP_TEXT.index("def inventory_procurement_export(")
        end = APP_TEXT.index('@app.post("/inventory/procurement/suppliers/new")', start)
        code = APP_TEXT[start:end]
        self.assertIn("office_orders", code)
        self.assertIn("purchase_orders", code)
        self.assertIn("goods_received", code)
        self.assertIn("safe_data", code)
        print_template = (ROOT / "templates" / "procurement_print.html").read_text(encoding="utf-8")
        self.assertIn("office_order_number", print_template)

    def test_grn_logic_only_updates_stock_by_accepted_quantity(self):
        start = APP_TEXT.index("def inventory_goods_receipt_create(")
        end = APP_TEXT.index("@app.get(\"/inventory/procurement/files", start)
        code = APP_TEXT[start:end]
        self.assertIn("received_line[\"accepted\"]", code)
        self.assertIn("total_quantity=total_quantity+?, available_quantity=available_quantity+?", code)
        self.assertIn("quantity_rejected", code)
        self.assertIn("Partially Received", code)
        self.assertIn("Fully Received", code)
