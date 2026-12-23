"""Dependency-light tests for the 2.12.13 startup-profile workflow."""
from __future__ import annotations

import ast
import re
import sqlite3
import unittest
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
APP_TEXT = APP_PATH.read_text(encoding="utf-8")
TREE = ast.parse(APP_TEXT)


def function_node(name: str):
    return next(node for node in TREE.body if isinstance(node, ast.FunctionDef) and node.name == name)


def function_source(name: str) -> str:
    return ast.get_source_segment(APP_TEXT, function_node(name)) or ""


def decorator_names(node):
    result = []
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call):
            decorator = decorator.func
        if isinstance(decorator, ast.Name):
            result.append(decorator.id)
    return result


def exec_functions(*names, extra=None):
    nodes = [function_node(name) for name in names]
    namespace = {"re": re, "urlparse": urlparse, "datetime": datetime}
    if extra:
        namespace.update(extra)
    module = ast.Module(body=nodes, type_ignores=[])
    exec(compile(module, str(APP_PATH), "exec"), namespace)
    return namespace


class StartupProfileSchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        self.db.execute("CREATE TABLE startups (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sector TEXT DEFAULT '', stage TEXT DEFAULT '', founder_name TEXT DEFAULT '', founder_email TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'Active', summary TEXT DEFAULT '', created_by INTEGER, created_at TEXT NOT NULL, mentor_id INTEGER)")
        ns = exec_functions("ensure_startup_profile_schema", extra={"DATABASE_URL": False})
        ns["ensure_startup_profile_schema"](self.db)

    def tearDown(self):
        self.db.close()

    def test_schema_adds_rich_company_founder_and_document_records(self):
        startup_columns = {row[1] for row in self.db.execute("PRAGMA table_info(startups)")}
        self.assertTrue({
            "registered_name", "brand_name", "company_email", "dpiit_recognition_number", "startinup_certificate_number",
            "business_concept", "innovation_model", "incorporation_number", "entity_pan_encrypted",
            "gst_number_encrypted", "tan_number_encrypted", "profile_completed_at", "single_founder", "full_time_employees", "part_time_employees", "freelancers",
        }.issubset(startup_columns))
        tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"startup_founders", "startup_documents"}.issubset(tables))

    def test_team_strength_schema_upgrade_reopens_completed_founder_profiles_once(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        db.execute("CREATE TABLE startups (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sector TEXT DEFAULT '', stage TEXT DEFAULT '', founder_name TEXT DEFAULT '', founder_email TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'Active', summary TEXT DEFAULT '', created_by INTEGER, created_at TEXT NOT NULL, mentor_id INTEGER, profile_completed_at TEXT DEFAULT NULL)")
        db.execute("INSERT INTO startups (id, name, created_at, profile_completed_at) VALUES (1, 'Existing', 'now', '2026-01-01 10:00:00')")
        schema = exec_functions("ensure_startup_profile_schema", extra={"DATABASE_URL": False})["ensure_startup_profile_schema"]
        schema(db)
        self.assertIsNone(db.execute("SELECT profile_completed_at FROM startups WHERE id=1").fetchone()[0])
        db.execute("UPDATE startups SET profile_completed_at='2026-01-02 10:00:00' WHERE id=1")
        schema(db)
        self.assertEqual(db.execute("SELECT profile_completed_at FROM startups WHERE id=1").fetchone()[0], "2026-01-02 10:00:00")
        db.close()

    def test_team_strength_database_constraints_reject_negative_and_excessive_counts(self):
        self.db.execute("INSERT INTO startups (id, name, created_at) VALUES (2, 'Team Demo', 'now')")
        for field in ("full_time_employees", "part_time_employees", "freelancers"):
            for invalid in (-1, 100001):
                with self.subTest(field=field, invalid=invalid), self.assertRaises(sqlite3.IntegrityError):
                    self.db.execute(f"UPDATE startups SET {field}=? WHERE id=2", (invalid,))
        self.db.execute("UPDATE startups SET full_time_employees=0, part_time_employees=0, freelancers=0 WHERE id=2")
        row = self.db.execute("SELECT full_time_employees, part_time_employees, freelancers FROM startups WHERE id=2").fetchone()
        self.assertEqual(tuple(row), (0, 0, 0))

    def test_two_founder_records_are_unique_and_cascade_with_startup(self):
        self.db.execute("INSERT INTO startups (id, name, created_at) VALUES (1, 'Demo', 'now')")
        values = (1, 1, "Founder One", "Female", "", "", "", "", "Founder", "", 90.0, "now", "now")
        self.db.execute("INSERT INTO startup_founders (startup_id, founder_order, full_name, gender, mobile, email, pan_encrypted, aadhaar_encrypted, designation, address, equity_percent, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO startup_founders (startup_id, founder_order, full_name, gender, mobile, email, pan_encrypted, aadhaar_encrypted, designation, address, equity_percent, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
        self.db.execute("DELETE FROM startups WHERE id=1")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM startup_founders").fetchone()[0], 0)


class StartupProfileValidationTests(unittest.TestCase):
    def setUp(self):
        names = ("startup_profile_required_documents", "startup_profile_missing_fields", "parse_startup_team_count")
        self.ns = exec_functions(
            *names,
            extra={
                "STARTUP_TEAM_COUNT_FIELDS": (
                    ("full_time_employees", "Full-time employee count"),
                    ("part_time_employees", "Part-time employee count"),
                    ("freelancers", "Freelancer count"),
                ),
                "STARTUP_DOCUMENT_FIELDS": (
                    ("startup_logo", "Startup logo"), ("dpiit_certificate", "DPIIT certificate"),
                    ("startinup_certificate", "StartInUP certificate"), ("pitch_deck", "Pitch deck"), ("aoa", "AoA"), ("moa", "MoA"),
                    ("incorporation_certificate", "Incorporation certificate"), ("entity_pan", "Company PAN"),
                    ("entity_gst", "Company GST"), ("entity_tan", "Company TAN"), ("udyog_aadhaar", "Udyam"),
                    ("founder1_pan", "Founder 1 PAN"), ("founder1_aadhaar", "Founder 1 Aadhaar"),
                    ("founder1_share", "Founder 1 share"), ("founder2_pan", "Founder 2 PAN"),
                    ("founder2_aadhaar", "Founder 2 Aadhaar"), ("founder2_share", "Founder 2 share"),
                ),
                "decrypt_startup_identifier": lambda value: (value[4:] if value.startswith("enc:") else value) if value else "",
                "_is_valid_iso_date": lambda value: bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value or "")),
            },
        )
        self.required_docs = self.ns["startup_profile_required_documents"]
        self.missing = self.ns["startup_profile_missing_fields"]
        self.parse_team_count = self.ns["parse_startup_team_count"]

    def complete_startup(self):
        return {
            "name": "Demo Startup", "registered_name": "Demo Startup Private Limited", "brand_name": "Demo",
            "company_email": "company@example.com", "company_mobile": "+919876543210", "dpiit_recognition_number": "DIPP123",
            "stage": "Validation", "sector": "Online Learning Platforms", "industry_group": "Not Specified",
            "sub_sector": "Not Applicable", "udyog_aadhaar_number": "NA", "business_concept": "Student development platform",
            "innovation_type": "Service Innovation", "innovation_model": "Integrated school ecosystem", "funding_grants": "Bootstrapped",
            "website_url": "https://example.com", "nature_of_entity": "Private Limited Company", "ipr_applied": "No",
            "incorporation_number": "U12345UP2026PTC123456", "incorporation_date": "2026-01-01",
            "registered_address": "Business address", "registered_state": "Uttar Pradesh", "registered_city": "Noida",
            "registered_tehsil": "Gautam Buddha Nagar", "pincode": "201301", "full_time_employees": 5,
            "part_time_employees": 2, "freelancers": 3, "entity_pan_encrypted": "enc:ABCDE1234F",
            "gst_number_encrypted": "enc:09ABCDE1234F1Z5", "tan_number_encrypted": "enc:NA", "single_founder": 0,
        }

    def founder(self, order, name, equity):
        return {"founder_order": order, "full_name": name, "gender": "Prefer not to say", "mobile": "+919876543210",
                "email": f"founder{order}@example.com", "pan_encrypted": f"enc:ABCDE1234{'F' if order == 1 else 'G'}",
                "aadhaar_encrypted": "enc:123456789012", "designation": "Founder" if order == 1 else "Director",
                "address": "Address", "equity_percent": equity}

    def test_valid_two_founder_profile_with_100_percent_equity_has_no_missing_items(self):
        startup = self.complete_startup()
        founders = [self.founder(1, "Founder One", 90), self.founder(2, "Founder Two", 10)]
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(False, "NA", "NA"), start=1)}
        self.assertEqual(self.missing(startup, founders, docs), [])

    def test_team_strength_requires_all_three_headcounts_but_accepts_zero(self):
        startup = self.complete_startup()
        founders = [self.founder(1, "Founder One", 90), self.founder(2, "Founder Two", 10)]
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(False, "NA", "NA"), start=1)}
        startup["part_time_employees"] = None
        self.assertIn("Part-time employee count", self.missing(startup, founders, docs))
        startup["part_time_employees"] = 0
        startup["full_time_employees"] = 0
        startup["freelancers"] = 0
        self.assertEqual(self.missing(startup, founders, docs), [])

    def test_team_count_parser_accepts_zero_and_rejects_invalid_values(self):
        self.assertEqual(self.parse_team_count("0", "Full-time employee count"), 0)
        self.assertEqual(self.parse_team_count("25", "Full-time employee count"), 25)
        self.assertIsNone(self.parse_team_count("", "Full-time employee count"))
        for invalid in ("-1", "1.5", "abc", "100001"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.parse_team_count(invalid, "Full-time employee count")

    def test_startinup_certificate_is_optional_until_it_has_been_issued(self):
        startup = self.complete_startup()
        founders = [self.founder(1, "Founder One", 90), self.founder(2, "Founder Two", 10)]
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(False, "NA", "NA"), start=1)}
        self.assertEqual(self.missing(startup, founders, docs), [])

    def test_startinup_certificate_number_requires_matching_upload(self):
        startup = self.complete_startup()
        startup["startinup_certificate_number"] = "A/STARTUP/UP/UPLC/000040994"
        founders = [self.founder(1, "Founder One", 90), self.founder(2, "Founder Two", 10)]
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(False, "NA", "NA"), start=1)}
        self.assertIn("Upload: StartInUP registration / recognition certificate", self.missing(startup, founders, docs))
        docs["startinup_certificate"] = {"id": 99}
        self.assertNotIn("Upload: StartInUP registration / recognition certificate", self.missing(startup, founders, docs))

    def test_startinup_certificate_upload_requires_its_number(self):
        startup = self.complete_startup()
        founders = [self.founder(1, "Founder One", 90), self.founder(2, "Founder Two", 10)]
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(False, "NA", "NA"), start=1)}
        docs["startinup_certificate"] = {"id": 99}
        self.assertIn("StartInUP registration certificate number", self.missing(startup, founders, docs))

    def test_two_founder_equity_must_total_100_percent(self):
        startup = self.complete_startup()
        founders = [self.founder(1, "Founder One", 90), self.founder(2, "Founder Two", 20)]
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(False, "NA", "NA"), start=1)}
        self.assertIn("Founder and co-founder equity must total 100%", self.missing(startup, founders, docs))

    def test_unreadable_encrypted_identifiers_block_profile_completion(self):
        startup = self.complete_startup()
        startup["entity_pan_encrypted"] = "enc:"
        founders = [self.founder(1, "Founder One", 90), self.founder(2, "Founder Two", 10)]
        founders[0]["aadhaar_encrypted"] = "enc:"
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(False, "NA", "NA"), start=1)}
        missing = self.missing(startup, founders, docs)
        self.assertTrue(any("saved value cannot be decrypted" in item for item in missing))

    def test_cofounder_identity_and_documents_are_required_for_two_founders(self):
        startup = self.complete_startup()
        founders = [self.founder(1, "Founder One", 100)]
        required = self.required_docs(False, "NA", "NA")
        docs = {name: {"id": index} for index, name in enumerate(required - {"founder2_pan", "founder2_aadhaar", "founder2_share"}, start=1)}
        missing = self.missing(startup, founders, docs)
        self.assertTrue(any("Co-founder" in item for item in missing))
        self.assertIn("Upload: Founder 2 PAN", missing)

    def test_single_founder_does_not_require_cofounder_uploads(self):
        startup = self.complete_startup()
        startup["single_founder"] = 1
        founders = [self.founder(1, "Founder One", 100)]
        docs = {name: {"id": index} for index, name in enumerate(self.required_docs(True, "NA", "NA"), start=1)}
        self.assertEqual(self.missing(startup, founders, docs), [])


class StartupProfileAccessAndTemplateTests(unittest.TestCase):
    def test_admin_and_executive_can_add_and_edit_optional_profile_details(self):
        self.assertIn("admin_or_executive_required", decorator_names(function_node("new_startup")))
        self.assertIn("admin_or_executive_required", decorator_names(function_node("admin_startup_profile")))

    def test_founder_completion_route_is_founder_only_and_gate_checks_completion(self):
        self.assertIn("founder_required", decorator_names(function_node("founder_complete_profile")))
        gate = function_source("enforce_founder_profile_completion")
        self.assertIn('user["startup_profile_completed_at"]', gate)
        self.assertIn('user["active_founder_account_count"]', gate)
        self.assertIn('url_for("founder_complete_profile")', gate)

    def test_only_one_shared_founder_account_is_created_per_startup(self):
        detail = function_source("startup_detail")
        self.assertIn("existing_shared_account", detail)
        self.assertIn("Both founders should use the same username and password", detail)
        gate = function_source("enforce_founder_profile_completion")
        self.assertIn('int(user["active_founder_account_count"] or 0) > 1', gate)
        self.assertIn("shared Founder account", (ROOT / "templates" / "startup_detail.html").read_text(encoding="utf-8"))

    def test_sensitive_values_are_not_repopulated_into_the_form(self):
        loader = function_source("load_startup_profile_form_data")
        self.assertIn('startup[target] = ""', loader)
        self.assertIn('founder["pan_number"] = ""', loader)
        self.assertIn("encrypt_startup_identifier", function_source("save_startup_profile"))

    def test_incomplete_profile_clears_completion_marker(self):
        saver = function_source("save_startup_profile")
        self.assertIn('UPDATE startups SET profile_completed_at=NULL WHERE id=?', saver)

    def test_backup_cloud_migration_and_sql_migration_include_profile_records(self):
        backup = APP_TEXT[APP_TEXT.index("BACKUP_TABLES ="):APP_TEXT.index("def row_dict")]
        self.assertIn('"startup_founders"', backup)
        self.assertIn('"startup_documents"', backup)
        migrate_text = (ROOT / "migrate_to_cloud.py").read_text(encoding="utf-8")
        self.assertIn('"startup_founders", "startup_documents"', migrate_text)
        self.assertTrue((ROOT / "migrations" / "20261221_startup_profile_completion.sql").is_file())

    def test_each_document_upload_is_next_to_its_matching_field_in_profile_order(self):
        template = (ROOT / "templates" / "startup_profile_form.html").read_text(encoding="utf-8")
        css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        ordered_uploads = [
            "startup_logo", "dpiit_certificate", "startinup_certificate", "pitch_deck",
            "incorporation_certificate", "entity_pan", "entity_gst", "entity_tan",
            "udyog_aadhaar", "aoa", "moa", "founder1_pan", "founder1_aadhaar",
            "founder1_share",
            "founder2_pan", "founder2_aadhaar", "founder2_share",
        ]
        positions = [template.index("startup_document_upload('" + key + "'") for key in ordered_uploads[:11]]
        founder_positions = [template.index("startup_document_upload('founder' ~ n ~ '_" + suffix + "'") for suffix in ("pan", "aadhaar", "share")]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(founder_positions, sorted(founder_positions))
        for token in ("dpiit_recognition_number", "startinup_certificate_number", "incorporation_number", "entity_pan", "gst_number", "tan_number", "udyog_aadhaar_number"):
            field_pos = template.index('name="' + token + '"')
            upload_key = {"dpiit_recognition_number":"dpiit_certificate", "startinup_certificate_number":"startinup_certificate", "incorporation_number":"incorporation_certificate", "entity_pan":"entity_pan", "gst_number":"entity_gst", "tan_number":"entity_tan", "udyog_aadhaar_number":"udyog_aadhaar"}[token]
            upload_pos = template.index("startup_document_upload('" + upload_key + "'")
            self.assertLess(abs(field_pos - upload_pos), 500, token)
        self.assertIn('.startup-profile-pair { grid-template-columns: repeat(2, minmax(0, 1fr))', css)
        self.assertIn('@media (max-width: 700px) { .startup-profile-pair { grid-template-columns: 1fr; } }', css)
        self.assertIn('data-document-type="{{ key }}"', template)
        self.assertIn('data-step-tab="0"', template)
        self.assertIn('data-step-tab="1"', template)
        self.assertIn('data-step-tab="2"', template)
        self.assertIn('data-step-tab="3"', template)
        self.assertIn('Save &amp; Next', template)
        self.assertIn('startup-equity-total', template)
        self.assertIn('data-founder-mode=', template)

    def test_startup_profile_sections_follow_requested_four_step_order(self):
        template = (ROOT / "templates" / "startup_profile_form.html").read_text(encoding="utf-8")
        sections = [
            'id="startup-step-1" data-step-panel="0"',
            'id="startup-step-2" data-step-panel="1"',
            'id="startup-step-3" data-step-panel="2"',
            'id="startup-step-4" data-step-panel="3"',
        ]
        positions = [template.index(section) for section in sections]
        self.assertEqual(positions, sorted(positions))
        self.assertLess(template.index('<h2>Startup details - 1</h2>'), template.index('<h2>Company registration details</h2>'))
        self.assertLess(template.index('<h2>Company registration details</h2>'), template.index('<h2>Startup details - 2</h2>'))
        self.assertLess(template.index('<h2>Startup details - 2</h2>'), template.index('<h2>Founder details</h2>'))
        self.assertIn("const titles = ['Startup details 1', 'Company registration', 'Startup details 2', 'Founder details'];", template)
        self.assertLess(template.index('name="dpiit_recognition_number"'), template.index("startup_document_upload('dpiit_certificate'"))
        self.assertLess(template.index('name="startinup_certificate_number"'), template.index("startup_document_upload('startinup_certificate'"))
        self.assertLess(template.index('name="incorporation_number"'), template.index("startup_document_upload('incorporation_certificate'"))
        self.assertLess(template.index('name="entity_pan"'), template.index("startup_document_upload('entity_pan'"))
        self.assertLess(template.index('name="founder{{ n }}_pan_number"'), template.index("startup_document_upload('founder' ~ n ~ '_pan'"))

    def test_profile_templates_compile(self):
        env = Environment(loader=FileSystemLoader(str(ROOT / "templates")))
        for name in ("base.html", "startup_form.html", "startup_profile_form.html", "startup_detail.html", "founder_dashboard.html", "startups.html"):
            env.get_template(name)

    def test_team_strength_fields_and_role_views_are_present(self):
        form = (ROOT / "templates" / "startup_profile_form.html").read_text(encoding="utf-8")
        detail = (ROOT / "templates" / "startup_detail.html").read_text(encoding="utf-8")
        founder = (ROOT / "templates" / "founder_dashboard.html").read_text(encoding="utf-8")
        mentor = (ROOT / "templates" / "mentor_dashboard.html").read_text(encoding="utf-8")
        for field in ("full_time_employees", "part_time_employees", "freelancers"):
            self.assertIn(f'name="{field}"', form)
            self.assertIn(field, detail)
            self.assertIn(field, founder)
            self.assertIn(field, mentor)
        self.assertIn("startup-team-total", form)
        self.assertIn("Team strength", mentor)

    def test_migration_contains_company_founder_and_document_schema(self):
        sql = (ROOT / "migrations" / "20261221_startup_profile_completion.sql").read_text(encoding="utf-8")
        for token in ("registered_name", "entity_pan_encrypted", "profile_completed_at", "startup_founders", "startup_documents"):
            self.assertIn(token, sql)
        new_migration = (ROOT / "migrations" / "20261222_startinup_certificate.sql").read_text(encoding="utf-8")
        self.assertIn("startinup_certificate_number", new_migration)
        team_migration = (ROOT / "migrations" / "20261223_startup_team_strength.sql").read_text(encoding="utf-8")
        for field in ("full_time_employees", "part_time_employees", "freelancers"):
            self.assertIn(field, team_migration)
        self.assertIn("UPDATE public.startups", team_migration)
        self.assertIn("SET profile_completed_at = NULL", team_migration)


if __name__ == "__main__":
    unittest.main()
