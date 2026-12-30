"""Focused tests for NFED rent billing, advance allocation and reminder safeguards."""
from __future__ import annotations

import ast
import sqlite3
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TREE = ast.parse(APP_TEXT)


def node(name: str):
    return next(n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)


def decorators(n):
    result = []
    for item in n.decorator_list:
        if isinstance(item, ast.Call):
            item = item.func
        if isinstance(item, ast.Name):
            result.append(item.id)
    return result


def run_function(name: str, namespace: dict):
    compiled = compile(ast.Module(body=[node(name)], type_ignores=[]), str(APP_PATH), "exec")
    exec(compiled, namespace)
    return namespace[name]


class RentBillingSchemaTests(unittest.TestCase):
    def test_sqlite_rent_schema_is_additive_and_supports_advance_credit(self):
        assignment = next(n for n in TREE.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SQLITE_RENT_TABLES" for t in n.targets))
        schema = ast.literal_eval(assignment.value)
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY); CREATE TABLE startups(id INTEGER PRIMARY KEY);")
        db.executescript(schema)
        db.executescript(schema)
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"rent_invoices", "rent_payments", "rent_payment_allocations", "rent_credit_ledger", "rent_invoice_history", "rent_reminder_events"}.issubset(tables))

    def test_postgres_rent_ledgers_are_server_only(self):
        assignment = next(n for n in TREE.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "POSTGRES_RENT_TABLES" for t in n.targets))
        schema = ast.literal_eval(assignment.value)
        for table in ("rent_invoices", "rent_payments", "rent_payment_allocations", "rent_credit_ledger", "rent_invoice_history", "rent_reminder_events"):
            self.assertIn(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", schema)
        migration = (ROOT / "migrations" / "20261230_rent_billing.sql").read_text(encoding="utf-8")
        self.assertIn("REVOKE ALL ON TABLE public.rent_invoices", migration)
        self.assertIn("FROM anon, authenticated", migration)


class RentPaymentAllocationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE rent_invoices (
                id INTEGER PRIMARY KEY, startup_id INTEGER, startup_name_snapshot TEXT,
                period_start TEXT, period_end TEXT, due_date TEXT, amount_paise INTEGER,
                paid_amount_paise INTEGER DEFAULT 0, late_fee_applied_paise INTEGER DEFAULT 0,
                status TEXT DEFAULT 'Open', updated_at TEXT
            );
            CREATE TABLE rent_payment_allocations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, payment_id INTEGER, invoice_id INTEGER,
                amount_paise INTEGER, allocation_source TEXT, created_at TEXT
            );
            CREATE TABLE rent_credit_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT, startup_id INTEGER, startup_name_snapshot TEXT,
                payment_id INTEGER, invoice_id INTEGER, entry_type TEXT, amount_paise INTEGER,
                note TEXT, created_by INTEGER, created_at TEXT
            );
        """)
        self.db.executemany(
            "INSERT INTO rent_invoices (id,startup_id,startup_name_snapshot,period_start,period_end,due_date,amount_paise,status) VALUES (?,?,?,?,?,?,?,'Open')",
            [(1, 10, "Startup A", "2027-01-01", "2027-01-31", "2027-01-05", 10000),
             (2, 10, "Startup A", "2027-02-01", "2027-02-28", "2027-02-05", 10000)],
        )
        self.namespace = {"now_text": lambda: "2026-12-30 10:00:00"}
        self.namespace["rent_invoice_outstanding"] = lambda inv: max(0, int(inv["amount_paise"]) + int(inv["late_fee_applied_paise"] or 0) - int(inv["paid_amount_paise"] or 0))
        def update_status(db, invoice_id):
            invoice = db.execute("SELECT * FROM rent_invoices WHERE id=?", (invoice_id,)).fetchone()
            outstanding = self.namespace["rent_invoice_outstanding"](invoice)
            status = "Paid" if outstanding == 0 else ("Partially Paid" if invoice["paid_amount_paise"] else "Open")
            db.execute("UPDATE rent_invoices SET status=?, updated_at=? WHERE id=?", (status, self.namespace["now_text"](), invoice_id))
        self.namespace["update_rent_invoice_status"] = update_status
        run_function("apply_approved_rent_payment", self.namespace)

    def tearDown(self):
        self.db.close()

    def test_approved_payment_allocates_oldest_period_first_and_carries_excess_as_credit(self):
        payment = {"id": 7, "startup_id": 10, "startup_name_snapshot": "Startup A", "amount_paise": 25000, "reviewed_by": 1}
        allocated, credit = self.namespace["apply_approved_rent_payment"](self.db, payment)
        self.assertEqual((allocated, credit), (20000, 5000))
        amounts = [r[0] for r in self.db.execute("SELECT amount_paise FROM rent_payment_allocations ORDER BY invoice_id")]
        self.assertEqual(amounts, [10000, 10000])
        self.assertEqual(self.db.execute("SELECT status FROM rent_invoices WHERE id=1").fetchone()[0], "Paid")
        ledger = self.db.execute("SELECT entry_type, amount_paise FROM rent_credit_ledger").fetchone()
        self.assertEqual((ledger["entry_type"], ledger["amount_paise"]), ("advance_credit", 5000))

    def test_payment_below_total_leaves_correct_outstanding_balance(self):
        payment = {"id": 8, "startup_id": 10, "startup_name_snapshot": "Startup A", "amount_paise": 12000, "reviewed_by": 1}
        allocated, credit = self.namespace["apply_approved_rent_payment"](self.db, payment)
        self.assertEqual((allocated, credit), (12000, 0))
        rows = self.db.execute("SELECT paid_amount_paise,status FROM rent_invoices ORDER BY id").fetchall()
        self.assertEqual([(r["paid_amount_paise"], r["status"]) for r in rows], [(10000, "Paid"), (2000, "Partially Paid")])


class RentBillingWorkflowWiringTests(unittest.TestCase):
    def test_admin_and_founder_routes_are_role_restricted(self):
        self.assertIn("admin_required", decorators(node("admin_rent_page")))
        self.assertIn("admin_required", decorators(node("admin_rent_invoice_detail")))
        self.assertIn("admin_required", decorators(node("review_rent_payment")))
        self.assertIn("founder_required", decorators(node("founder_rent_page")))

    def test_due_date_changes_reset_reminder_events_and_record_history(self):
        source = ast.get_source_segment(APP_TEXT, node("admin_rent_invoice_detail"))
        self.assertIn("rent_record_history", source)
        self.assertIn('if due_date != invoice["due_date"]', source)
        self.assertIn("DELETE FROM rent_reminder_events WHERE invoice_id=?", source)

    def test_payment_review_is_single_winner_under_concurrent_requests(self):
        source = ast.get_source_segment(APP_TEXT, node("review_rent_payment"))
        self.assertIn("WHERE id=? AND status='Pending'", source)
        self.assertIn('getattr(review_update, "rowcount", 0)', source)
        self.assertIn("apply_approved_rent_payment", source)

    def test_reminders_cover_five_days_before_and_after_and_are_idempotent(self):
        source = ast.get_source_segment(APP_TEXT, node("process_rent_reminders"))
        self.assertIn("-5 <= days_from_due <= 5", source)
        self.assertIn("ON CONFLICT(invoice_id, event_key, due_date_snapshot) DO NOTHING", source)
        self.assertIn("pending_remaining", source)
        self.assertIn("days_from_due == 5", source)
        self.assertIn("current_day >= period_end", source)

    def test_both_rent_templates_compile_and_expose_core_fields(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        admin = env.get_template("rent_management.html")
        founder = env.get_template("founder_rent.html")
        detail = env.get_template("rent_invoice_detail.html")
        self.assertIsNotNone(admin)
        self.assertIsNotNone(founder)
        self.assertIsNotNone(detail)
        self.assertIn('name="period_start"', (ROOT / "templates/rent_management.html").read_text())
        self.assertIn('name="due_date"', (ROOT / "templates/rent_management.html").read_text())
        self.assertIn('name="receipt"', (ROOT / "templates/founder_rent.html").read_text())
        self.assertIn("advance credit", (ROOT / "templates/founder_rent.html").read_text().lower())

    def test_daily_cron_is_secret_protected_and_runs_rent_processor(self):
        source = ast.get_source_segment(APP_TEXT, node("vercel_daily_operations"))
        self.assertIn("CRON_SECRET", source)
        self.assertIn("hmac.compare_digest", source)
        self.assertIn("process_rent_reminders", source)


if __name__ == "__main__":
    unittest.main()
