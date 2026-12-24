"""Copy a local OfficeFlow SQLite database and its uploads to Supabase Postgres/Storage.

Run from the OfficeFlow project folder after setting cloud values in .env.
The source SQLite file is read-only and is never changed.
"""
from __future__ import annotations

import argparse
import mimetypes
import sqlite3
from pathlib import Path

import app as officeflow

# Business, security and support data are migrated. Ephemeral login throttles and
# password-reset tokens are deliberately not migrated; outstanding reset links
# should be invalidated when moving to a new environment.
TABLES = [
    "users", "intern_profiles", "staff_identity_documents", "leave_requests", "inventory_items", "startups", "startup_founders", "startup_documents", "meetings", "attendance", "office_settings",
    "reports", "tasks", "meeting_attendees", "meeting_attendance", "meeting_attachments",
    "startup_milestones", "startup_requirements", "startup_meeting_requests",
    "inventory_requests", "inventory_assignments", "inventory_suppliers", "inventory_office_orders", "inventory_office_order_items", "inventory_purchase_orders", "inventory_purchase_order_items", "inventory_goods_receipts", "inventory_goods_receipt_items", "audit_logs", "user_notifications", "notification_email_outbox",
    "support_tickets", "support_ticket_comments", "support_ticket_events",
    "knowledge_articles", "shared_documents", "analytics_events", "backup_runs",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate a local OfficeFlow SQLite database to Supabase.")
    parser.add_argument("--source", default="instance/officeflow.db", help="Path to the existing local SQLite database")
    args = parser.parse_args()

    if not officeflow.DATABASE_URL:
        raise SystemExit("DATABASE_URL is missing. Add your Supabase Postgres Session Pooler URL to .env first.")
    if not officeflow.supabase_configured():
        raise SystemExit("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is missing from .env.")

    source_path = Path(args.source).expanduser().resolve()
    if not source_path.exists():
        raise SystemExit(f"Local database not found: {source_path}")

    source = sqlite3.connect(f"file:{source_path.as_posix()}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    existing_tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    data = {}
    for table in TABLES:
        data[table] = [dict(row) for row in source.execute(f"SELECT * FROM {table}").fetchall()] if table in existing_tables else []
    source.close()

    total = sum(len(rows) for rows in data.values())
    if total == 0:
        raise SystemExit("The local database has no records to migrate.")

    with officeflow.db_session() as target:
        occupied = 0
        for table in TABLES:
            if table == "office_settings":
                # The app creates one blank default settings row on boot; allow that row to be replaced.
                occupied += target.execute("SELECT COUNT(*) AS n FROM office_settings WHERE latitude IS NOT NULL OR longitude IS NOT NULL").fetchone()["n"]
            elif table == "knowledge_articles":
                # A fresh target is seeded with default help articles at app startup.
                # Treat only user-created articles as pre-existing target data.
                occupied += target.execute("SELECT COUNT(*) AS n FROM knowledge_articles WHERE created_by IS NOT NULL").fetchone()["n"]
            else:
                occupied += target.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
        if occupied:
            raise SystemExit("The Supabase database already contains OfficeFlow records. Back it up or use a fresh Supabase project before migrating.")

        if data.get("knowledge_articles"):
            target.execute("DELETE FROM knowledge_articles WHERE created_by IS NULL")

        for table in TABLES:
            rows = data[table]
            if not rows:
                continue
            for row in rows:
                row = dict(row)
                if table == "notification_email_outbox":
                    row.setdefault("link", "")
                if table == "backup_runs":
                    backup_name = Path(row.get("file_name") or "").name
                    backup_type = row.get("backup_type") or ""
                    if backup_name.startswith(("officeflow-daily-", "officeflow-pre-restore-")) and backup_name.endswith(".zip"):
                        local_backup = officeflow.INSTANCE_DIR / "backups" / backup_name
                        if local_backup.is_file():
                            officeflow.storage_upload(f"backups/{backup_name}", local_backup.read_bytes(), "application/zip")
                            row["file_name"] = backup_name
                        else:
                            row["file_name"] = ""
                            row["status"] = "Unavailable"
                            row["message"] = "Backup archive was not present in instance/backups during cloud migration."
                    elif backup_type.startswith("manual-"):
                        row["file_name"] = ""
                        row["message"] = "Manual backup was downloaded to a browser and was not stored on the local server."
                if table == "users" and row.get("startup_id"):
                    # users.startup_id points to startups while startups.created_by points back to users.
                    # Insert users first without the back-reference, then restore it after startups exist.
                    row["startup_id"] = None
                if table == "inventory_items":
                    row.setdefault("description", "")
                    for field in ("image_path", "image_name", "image_type"):
                        row.setdefault(field, "")
                    if row.get("image_path"):
                        local_file = officeflow.UPLOAD_DIR / Path(row["image_path"]).name
                        if local_file.exists():
                            key = f"inventory_items/{row.get('id', 'unknown')}/{Path(row['image_path']).name}"
                            content_type = row.get("image_type") or mimetypes.guess_type(row.get("image_name") or "")[0] or "application/octet-stream"
                            officeflow.storage_upload(key, local_file.read_bytes(), content_type)
                            row["image_path"] = key
                        else:
                            print(f"Warning: inventory image missing for item {row.get('id')}; migrating without it.")
                            row["image_path"] = row["image_name"] = row["image_type"] = ""
                if table == "users" and row.get("profile_photo"):
                    local_file = officeflow.UPLOAD_DIR / Path(row["profile_photo"]).name
                    if local_file.exists():
                        key = f"profiles/{Path(row['profile_photo']).name}"
                        content_type = mimetypes.guess_type(row["profile_photo"])[0] or "image/jpeg"
                        officeflow.storage_upload(key, local_file.read_bytes(), content_type)
                        row["profile_photo"] = key
                    else:
                        print(f"Warning: profile photo missing for user {row.get('id')}; migrating without it.")
                        row["profile_photo"] = ""
                if table in {"reports", "meeting_attachments", "shared_documents", "startup_documents"} and row.get("stored_name"):
                    local_file = officeflow.UPLOAD_DIR / Path(row["stored_name"]).name
                    if local_file.exists():
                        original_name = Path(row["stored_name"]).name
                        if table == "reports":
                            key = f"reports/{original_name}"
                        elif table == "meeting_attachments":
                            key = f"meetings/{row.get('meeting_id', 'unknown')}/{original_name}"
                        elif table == "shared_documents":
                            key = f"documents/{original_name}"
                        else:
                            key = f"startup_documents/{row.get('startup_id', 'unknown')}/{original_name}"
                        content_type = row.get("content_type") if table == "startup_documents" else (mimetypes.guess_type(row.get("upload_name") or "")[0] or "application/octet-stream")
                        officeflow.storage_upload(key, local_file.read_bytes(), content_type)
                        row["stored_name"] = key
                    else:
                        print(f"Warning: attachment missing in {table} record {row.get('id')}; migrating record without its attachment.")
                        row["stored_name"] = ""
                if table == "staff_identity_documents" and row.get("stored_name"):
                    local_file = officeflow.UPLOAD_DIR / Path(row["stored_name"]).name
                    if local_file.exists():
                        key = f"staff_identity/{row.get('user_id', 'unknown')}/{Path(row['stored_name']).name}"
                        # Identity files are already encrypted by OfficeFlow; migrate bytes unchanged.
                        officeflow.storage_upload(key, local_file.read_bytes(), "application/octet-stream")
                        row["stored_name"] = key
                    else:
                        print(f"Warning: staff identity document missing for user {row.get('user_id')}; migrating without it.")
                        row["stored_name"] = ""
                if table == "leave_requests" and row.get("attachment_path"):
                    local_file = officeflow.UPLOAD_DIR / Path(row["attachment_path"]).name
                    if local_file.exists():
                        filename = Path(row["attachment_path"]).name
                        key = f"leave_requests/{row.get('requester_id', 'unknown')}/{filename}"
                        officeflow.storage_upload(key, local_file.read_bytes(), row.get("attachment_type") or "application/octet-stream")
                        row["attachment_path"] = key
                    else:
                        print(f"Warning: leave attachment missing for request {row.get('id')}; migrating without it.")
                        row["attachment_path"] = ""
                        row["attachment_name"] = ""
                        row["attachment_type"] = ""
                procurement_files = {
                    "inventory_office_orders": [("signed_document_name", "signed_document_path", "signed_document_type", "office_orders")],
                    "inventory_purchase_orders": [("quotation_name", "quotation_path", "quotation_type", "quotations"), ("signed_po_name", "signed_po_path", "signed_po_type", "purchase_orders")],
                    "inventory_goods_receipts": [("challan_name", "challan_path", "challan_type", "goods_receipts")],
                }
                if table in procurement_files:
                    for name_field, path_field, type_field, folder in procurement_files[table]:
                        if not row.get(path_field):
                            continue
                        local_file = officeflow.UPLOAD_DIR / Path(row[path_field]).name
                        if local_file.exists():
                            key = f"inventory_procurement/{folder}/{Path(row[path_field]).name}"
                            officeflow.storage_upload(key, local_file.read_bytes(), row.get(type_field) or "application/octet-stream")
                            row[path_field] = key
                        else:
                            print(f"Warning: procurement attachment missing in {table} record {row.get('id')}; migrating without it.")
                            row[path_field] = ""
                            row[name_field] = ""
                            row[type_field] = ""
                fields = list(row.keys())
                placeholders = ",".join(["?"] * len(fields))
                if table == "office_settings":
                    sql = (f"INSERT INTO {table} ({','.join(fields)}) VALUES ({placeholders}) "
                           "ON CONFLICT (id) DO UPDATE SET " + ",".join(f"{field}=EXCLUDED.{field}" for field in fields if field != "id"))
                elif table in {"intern_profiles", "staff_identity_documents"}:
                    sql = f"INSERT INTO {table} ({','.join(fields)}) VALUES ({placeholders}) ON CONFLICT (user_id) DO NOTHING"
                else:
                    sql = f"INSERT INTO {table} ({','.join(fields)}) VALUES ({placeholders}) ON CONFLICT (id) DO NOTHING"
                target.execute(sql, tuple(row[field] for field in fields))

        # Restore founder-to-startup links after both sides of the relationship exist.
        for founder in data["users"]:
            if founder.get("startup_id"):
                target.execute("UPDATE users SET startup_id=? WHERE id=?", (founder["startup_id"], founder["id"]))
        # Startup mentor links and founder requirements/meeting requests follow their parent rows.
        for table in ("startup_requirements", "startup_meeting_requests"):
            print(f"  {table}: {len(data[table])} record(s)")

        for table in TABLES:
            if table in {"office_settings", "intern_profiles", "staff_identity_documents"}:
                continue
            target.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {table}"
            )

    print("Migration completed.")
    for table in TABLES:
        print(f"  {table}: {len(data[table])} record(s)")
    print("The original SQLite database and uploads folder were not changed. Keep them as a backup until you have checked the cloud portal.")
    print("Note: temporary login rate-limit buckets and password-reset links are intentionally not migrated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
