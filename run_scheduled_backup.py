"""Run one OfficeFlow daily backup from an external scheduler.

Usage:
    python run_scheduled_backup.py

The script is intended for Render Cron Jobs, a secured server scheduler, or
Windows Task Scheduler. Schedule it every 5 minutes to dispatch queued optional
SMTP notifications; the daily backup itself is created at most once per local day.
Configure the same environment variables as the web app. It exits non-zero if a
cloud upload or local backup fails.
"""
from __future__ import annotations

import sys

from flask import g

from app import app, cleanup_expired_operational_data, db_session, dispatch_notification_emails, run_daily_backup_if_needed, today_text


def main() -> int:
    # Reuse the application's already-tested backup path. The synthetic Admin
    # context is only for the internal job and has no real user ID.
    with app.test_request_context("/internal/scheduled-backup"):
        g.user = {"id": None, "role": "admin"}
        emails_sent = dispatch_notification_emails()
        run_daily_backup_if_needed()
        cleanup_expired_operational_data()

    with db_session() as db:
        row = db.execute(
            "SELECT status, file_name, size_bytes, message FROM backup_runs WHERE backup_date=? AND backup_type='daily'",
            (today_text(),),
        ).fetchone()

    if not row or row["status"] != "Completed":
        detail = row["message"] if row else "No backup record was created."
        print(f"OfficeFlow scheduled backup FAILED: {detail}", file=sys.stderr)
        return 1

    print(f"OfficeFlow scheduled backup completed: {row['file_name']} ({row['size_bytes']} bytes)")
    print(f"Notification emails delivered in this run: {emails_sent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
