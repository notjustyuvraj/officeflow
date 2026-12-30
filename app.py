from __future__ import annotations

# NFED application designed and developed by Yuvraj Jha.

import base64
import csv
import hashlib
import hmac
import ipaddress
import json
import math
import mimetypes
import os
import re
import secrets
import smtplib
import sqlite3
import struct
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.message import EmailMessage
from cryptography.fernet import Fernet, InvalidToken
from functools import lru_cache, wraps
from io import BytesIO, StringIO
from pathlib import Path
from zoneinfo import ZoneInfo
from threading import Lock
from urllib.parse import quote, urlparse

from flask import (
    Flask, Response, abort, flash, g, redirect, render_template, request,
    send_file, send_from_directory, session, url_for,
)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from officeflow_security import daily_office_pin, ensure_sqlite_founder_schema, haversine_distance_m, totp_code, verify_totp

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
# Vercel Functions have a read-only deployment filesystem; /tmp is the writable
# scratch area. Persistent uploads and backups continue to use Supabase Storage.
IS_VERCEL = bool(os.environ.get("VERCEL"))
_DEFAULT_INSTANCE_DIR = "/tmp/officeflow-instance" if IS_VERCEL else str(BASE_DIR / "instance")
_DEFAULT_UPLOAD_DIR = "/tmp/officeflow-uploads" if IS_VERCEL else str(BASE_DIR / "uploads")
INSTANCE_DIR = Path(os.environ.get("OFFICEFLOW_INSTANCE_DIR", _DEFAULT_INSTANCE_DIR)).expanduser().resolve()
UPLOAD_DIR = Path(os.environ.get("OFFICEFLOW_UPLOAD_DIR", _DEFAULT_UPLOAD_DIR)).expanduser().resolve()
DB_PATH = INSTANCE_DIR / "officeflow.db"
INSTANCE_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)

ALLOWED_EXTENSIONS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "csv", "png", "jpg", "jpeg", "webp", "zip"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_BACKUP_BYTES = 100 * 1024 * 1024
STORAGE_BUCKET = os.environ.get("SUPABASE_BUCKET", "officeflow-uploads")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL and "sslmode=" not in DATABASE_URL:
    DATABASE_URL += ("&" if "?" in DATABASE_URL else "?") + "sslmode=require"
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

# Reuse a small pool of PostgreSQL connections instead of establishing a new
# TLS connection for every small query. This is especially important when the
# app and database are deployed in different regions.
_POSTGRES_POOL = None
_POSTGRES_POOL_LOCK = Lock()


def _get_postgres_pool():
    global _POSTGRES_POOL
    if _POSTGRES_POOL is None:
        with _POSTGRES_POOL_LOCK:
            if _POSTGRES_POOL is None:
                try:
                    from psycopg.rows import dict_row
                    from psycopg_pool import ConnectionPool
                except ImportError:
                    return None
                max_size = max(2, min(8, int(os.environ.get("DB_POOL_MAX_SIZE", "4"))))
                _POSTGRES_POOL = ConnectionPool(
                    conninfo=DATABASE_URL,
                    min_size=1,
                    max_size=max_size,
                    timeout=float(os.environ.get("DB_POOL_TIMEOUT_SECONDS", "10")),
                    kwargs={"row_factory": dict_row, "connect_timeout": 10},
                    open=True,
                )
    return _POSTGRES_POOL


def timezone() -> ZoneInfo:
    try:
        return ZoneInfo(os.environ.get("APP_TIMEZONE", "Asia/Kolkata"))
    except Exception:
        return ZoneInfo("UTC")


def now_dt() -> datetime:
    return datetime.now(timezone())


def now_text() -> str:
    return now_dt().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return now_dt().date().isoformat()


def google_maps_search_url(latitude: float, longitude: float) -> str:
    """Build a no-API-key Google Maps URL for a saved coordinate pair."""
    return (
        "https://www.google.com/maps/search/?api=1&query="
        f"{float(latitude):.7f}%2C{float(longitude):.7f}"
    )


def google_maps_directions_url(latitude: float, longitude: float) -> str:
    """Build a Google Maps directions URL using the device's current position as origin."""
    return (
        "https://www.google.com/maps/dir/?api=1&destination="
        f"{float(latitude):.7f}%2C{float(longitude):.7f}"
    )


def google_maps_embed_url(latitude: float, longitude: float) -> str:
    """Build a lightweight, API-key-free Google Maps embed URL for a saved office pin."""
    return (
        "https://maps.google.com/maps?q="
        f"{float(latitude):.7f}%2C{float(longitude):.7f}&z=16&output=embed"
    )


def env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def get_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if DATABASE_URL or os.environ.get("RENDER"):
        raise RuntimeError("Set SECRET_KEY in the environment before running NFED in cloud mode.")
    key_file = INSTANCE_DIR / "secret_key.txt"
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    return key_file.read_text(encoding="utf-8").strip()


app = Flask(__name__)
app.config.update(
    SECRET_KEY=get_secret_key(),
    MAX_CONTENT_LENGTH=MAX_BACKUP_BYTES,
    UPLOAD_FOLDER=str(UPLOAD_DIR),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER") or DATABASE_URL or env_flag("FORCE_HTTPS")),
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    SESSION_REFRESH_EACH_REQUEST=True,
    SEND_FILE_MAX_AGE_DEFAULT=604800,
)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'intern', 'executive', 'founder', 'mentor')),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL,
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    designation TEXT NOT NULL DEFAULT '',
    joining_date TEXT NOT NULL DEFAULT '',
    profile_photo TEXT NOT NULL DEFAULT '',
    totp_secret TEXT NOT NULL DEFAULT '',
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    session_version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS startups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sector TEXT DEFAULT '',
    stage TEXT DEFAULT '',
    founder_name TEXT DEFAULT '',
    founder_email TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active',
    summary TEXT DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL,
    mentor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    FOREIGN KEY(created_by) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    meeting_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    location TEXT DEFAULT '',
    attendees TEXT DEFAULT '',
    agenda TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Scheduled',
    created_by INTEGER,
    created_at TEXT NOT NULL,
    is_startup INTEGER NOT NULL DEFAULT 0,
    investor TEXT DEFAULT '',
    pitch_deck_link TEXT DEFAULT '',
    nda_required INTEGER NOT NULL DEFAULT 0,
    startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL,
    FOREIGN KEY(created_by) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    work_date TEXT NOT NULL,
    check_in TEXT NOT NULL,
    check_out TEXT DEFAULT NULL,
    location_verified INTEGER NOT NULL DEFAULT 0,
    distance_m REAL,
    accuracy_m REAL,
    verification_method TEXT DEFAULT '',
    UNIQUE(user_id, work_date),
    FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS office_settings (
    id INTEGER PRIMARY KEY CHECK(id=1),
    office_name TEXT NOT NULL DEFAULT 'Main Office',
    latitude REAL,
    longitude REAL,
    radius_m INTEGER NOT NULL DEFAULT 150,
    max_accuracy_m INTEGER NOT NULL DEFAULT 100,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    work_date TEXT NOT NULL,
    work_done TEXT NOT NULL,
    blockers TEXT DEFAULT '',
    next_plan TEXT DEFAULT '',
    upload_name TEXT DEFAULT '',
    stored_name TEXT DEFAULT '',
    submitted_at TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'Pending',
    supervisor_comment TEXT DEFAULT '',
    FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    assignee_id INTEGER NOT NULL,
    manual_assignee_name TEXT NOT NULL DEFAULT '',
    manual_assignee_contact TEXT NOT NULL DEFAULT '',
    manual_assignee_department TEXT NOT NULL DEFAULT '',
    due_date TEXT DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'Normal',
    status TEXT NOT NULL DEFAULT 'Not Started',
    created_by INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    meeting_id INTEGER REFERENCES meetings(id) ON DELETE SET NULL,
    startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL,
    FOREIGN KEY(assignee_id) REFERENCES users(id),
    FOREIGN KEY(created_by) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS startup_milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    startup_id INTEGER NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    due_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Not Started',
    evidence_url TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_attendees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    email TEXT,
    role TEXT NOT NULL,
    CHECK ((user_id IS NOT NULL AND email IS NULL) OR (user_id IS NULL AND email IS NOT NULL)),
    UNIQUE(meeting_id, user_id),
    UNIQUE(meeting_id, email)
);
CREATE TABLE IF NOT EXISTS meeting_attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    check_in TEXT NOT NULL,
    check_out TEXT DEFAULT NULL,
    UNIQUE(meeting_id, user_id)
);
CREATE TABLE IF NOT EXISTS meeting_attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    upload_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'intern', 'executive', 'founder', 'mentor')),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    designation TEXT NOT NULL DEFAULT '',
    joining_date TEXT NOT NULL DEFAULT '',
    profile_photo TEXT NOT NULL DEFAULT '',
    totp_secret TEXT NOT NULL DEFAULT '',
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    session_version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS startups (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    sector TEXT DEFAULT '',
    stage TEXT DEFAULT '',
    founder_name TEXT DEFAULT '',
    founder_email TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active',
    summary TEXT DEFAULT '',
    created_by BIGINT REFERENCES users(id),
    created_at TEXT NOT NULL,
    mentor_id BIGINT REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS meetings (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    meeting_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    location TEXT DEFAULT '',
    attendees TEXT DEFAULT '',
    agenda TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Scheduled',
    created_by BIGINT REFERENCES users(id),
    created_at TEXT NOT NULL,
    is_startup BOOLEAN NOT NULL DEFAULT FALSE,
    investor TEXT DEFAULT '',
    pitch_deck_link TEXT DEFAULT '',
    nda_required BOOLEAN NOT NULL DEFAULT FALSE,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS attendance (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    work_date TEXT NOT NULL,
    check_in TEXT NOT NULL,
    check_out TEXT DEFAULT NULL,
    location_verified INTEGER NOT NULL DEFAULT 0,
    distance_m DOUBLE PRECISION,
    accuracy_m DOUBLE PRECISION,
    verification_method TEXT DEFAULT '',
    UNIQUE(user_id, work_date)
);
CREATE TABLE IF NOT EXISTS office_settings (
    id INTEGER PRIMARY KEY CHECK(id=1),
    office_name TEXT NOT NULL DEFAULT 'Main Office',
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    radius_m INTEGER NOT NULL DEFAULT 150,
    max_accuracy_m INTEGER NOT NULL DEFAULT 100,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    work_date TEXT NOT NULL,
    work_done TEXT NOT NULL,
    blockers TEXT DEFAULT '',
    next_plan TEXT DEFAULT '',
    upload_name TEXT DEFAULT '',
    stored_name TEXT DEFAULT '',
    submitted_at TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'Pending',
    supervisor_comment TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tasks (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    assignee_id BIGINT NOT NULL REFERENCES users(id),
    manual_assignee_name TEXT NOT NULL DEFAULT '',
    manual_assignee_contact TEXT NOT NULL DEFAULT '',
    manual_assignee_department TEXT NOT NULL DEFAULT '',
    due_date TEXT DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'Normal',
    status TEXT NOT NULL DEFAULT 'Not Started',
    created_by BIGINT REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    meeting_id BIGINT REFERENCES meetings(id) ON DELETE SET NULL,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS startup_milestones (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    due_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Not Started',
    evidence_url TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_attendees (
    id BIGSERIAL PRIMARY KEY,
    meeting_id BIGINT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id BIGINT REFERENCES users(id) ON DELETE CASCADE,
    email TEXT,
    role TEXT NOT NULL,
    CHECK ((user_id IS NOT NULL AND email IS NULL) OR (user_id IS NULL AND email IS NOT NULL)),
    UNIQUE(meeting_id, user_id),
    UNIQUE(meeting_id, email)
);
CREATE TABLE IF NOT EXISTS meeting_attendance (
    id BIGSERIAL PRIMARY KEY,
    meeting_id BIGINT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    check_in TEXT NOT NULL,
    check_out TEXT DEFAULT NULL,
    UNIQUE(meeting_id, user_id)
);
CREATE TABLE IF NOT EXISTS meeting_attachments (
    id BIGSERIAL PRIMARY KEY,
    meeting_id BIGINT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    upload_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


SQLITE_COLLABORATION_TABLES = """
CREATE TABLE IF NOT EXISTS startup_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    startup_id INTEGER NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    submitted_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category TEXT NOT NULL DEFAULT 'General',
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'Normal',
    status TEXT NOT NULL DEFAULT 'New',
    admin_response TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    request_type TEXT NOT NULL DEFAULT 'support',
    social_platforms TEXT NOT NULL DEFAULT '',
    preferred_publish_date TEXT DEFAULT '',
    draft_caption TEXT DEFAULT '',
    hashtags TEXT DEFAULT '',
    asset_link TEXT DEFAULT '',
    auto_approve_at TEXT DEFAULT NULL,
    last_reminder_at TEXT DEFAULT NULL,
    approved_at TEXT DEFAULT NULL,
    approval_method TEXT NOT NULL DEFAULT '',
    approved_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS startup_meeting_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    startup_id INTEGER NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    requested_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    topic TEXT NOT NULL,
    preferred_date TEXT NOT NULL,
    preferred_time TEXT DEFAULT '',
    message TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending',
    admin_response TEXT DEFAULT '',
    scheduled_meeting_id INTEGER REFERENCES meetings(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_startup_requirements_startup ON startup_requirements(startup_id, created_at);
CREATE INDEX IF NOT EXISTS idx_startup_meeting_requests_status ON startup_meeting_requests(status, preferred_date);
CREATE INDEX IF NOT EXISTS idx_startups_mentor_id ON startups(mentor_id);
"""

POSTGRES_COLLABORATION_TABLES = """
CREATE TABLE IF NOT EXISTS startup_requirements (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    submitted_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category TEXT NOT NULL DEFAULT 'General',
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'Normal',
    status TEXT NOT NULL DEFAULT 'New',
    admin_response TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    request_type TEXT NOT NULL DEFAULT 'support',
    social_platforms TEXT NOT NULL DEFAULT '',
    preferred_publish_date TEXT DEFAULT '',
    draft_caption TEXT DEFAULT '',
    hashtags TEXT DEFAULT '',
    asset_link TEXT DEFAULT '',
    auto_approve_at TEXT DEFAULT NULL,
    last_reminder_at TEXT DEFAULT NULL,
    approved_at TEXT DEFAULT NULL,
    approval_method TEXT NOT NULL DEFAULT '',
    approved_by_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS startup_meeting_requests (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    requested_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    topic TEXT NOT NULL,
    preferred_date TEXT NOT NULL,
    preferred_time TEXT DEFAULT '',
    message TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending',
    admin_response TEXT DEFAULT '',
    scheduled_meeting_id BIGINT REFERENCES meetings(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_startup_requirements_startup ON startup_requirements(startup_id, created_at);
CREATE INDEX IF NOT EXISTS idx_startup_meeting_requests_status ON startup_meeting_requests(status, preferred_date);
CREATE INDEX IF NOT EXISTS idx_startups_mentor_id ON startups(mentor_id);
"""


SQLITE_INVENTORY_TABLES = """
CREATE TABLE IF NOT EXISTS inventory_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    total_quantity INTEGER NOT NULL CHECK(total_quantity >= 0),
    available_quantity INTEGER NOT NULL CHECK(available_quantity >= 0 AND available_quantity <= total_quantity),
    image_path TEXT NOT NULL DEFAULT '',
    image_name TEXT NOT NULL DEFAULT '',
    image_type TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES inventory_items(id),
    requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending',
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    admin_note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES inventory_items(id),
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_id INTEGER REFERENCES inventory_requests(id) ON DELETE SET NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    returned_quantity INTEGER NOT NULL DEFAULT 0 CHECK(returned_quantity >= 0 AND returned_quantity <= quantity),
    assigned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    assigned_at TEXT NOT NULL,
    returned_at TEXT DEFAULT NULL,
    notes TEXT DEFAULT '',
    manual_user_name TEXT NOT NULL DEFAULT '',
    manual_user_contact TEXT NOT NULL DEFAULT '',
    manual_user_department TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_inventory_requests_user ON inventory_requests(requester_id, created_at);
CREATE INDEX IF NOT EXISTS idx_inventory_requests_status ON inventory_requests(status, created_at);
CREATE INDEX IF NOT EXISTS idx_inventory_assignments_user ON inventory_assignments(user_id, assigned_at);
CREATE INDEX IF NOT EXISTS idx_inventory_assignments_item ON inventory_assignments(item_id, returned_at);
"""

POSTGRES_INVENTORY_TABLES = """
CREATE TABLE IF NOT EXISTS inventory_items (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    total_quantity INTEGER NOT NULL CHECK(total_quantity >= 0),
    available_quantity INTEGER NOT NULL CHECK(available_quantity >= 0 AND available_quantity <= total_quantity),
    image_path TEXT NOT NULL DEFAULT '',
    image_name TEXT NOT NULL DEFAULT '',
    image_type TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_requests (
    id BIGSERIAL PRIMARY KEY,
    item_id BIGINT NOT NULL REFERENCES inventory_items(id),
    requester_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending',
    reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    admin_note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_assignments (
    id BIGSERIAL PRIMARY KEY,
    item_id BIGINT NOT NULL REFERENCES inventory_items(id),
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_id BIGINT REFERENCES inventory_requests(id) ON DELETE SET NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    returned_quantity INTEGER NOT NULL DEFAULT 0 CHECK(returned_quantity >= 0 AND returned_quantity <= quantity),
    assigned_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    assigned_at TEXT NOT NULL,
    returned_at TEXT DEFAULT NULL,
    notes TEXT DEFAULT '',
    manual_user_name TEXT NOT NULL DEFAULT '',
    manual_user_contact TEXT NOT NULL DEFAULT '',
    manual_user_department TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_inventory_requests_user ON inventory_requests(requester_id, created_at);
CREATE INDEX IF NOT EXISTS idx_inventory_requests_status ON inventory_requests(status, created_at);
CREATE INDEX IF NOT EXISTS idx_inventory_assignments_user ON inventory_assignments(user_id, assigned_at);
CREATE INDEX IF NOT EXISTS idx_inventory_assignments_item ON inventory_assignments(item_id, returned_at);
"""


def ensure_inventory_schema(db) -> None:
    """Create inventory tables and add optional item, image and recipient metadata."""
    db.executescript(POSTGRES_INVENTORY_TABLES if DATABASE_URL else SQLITE_INVENTORY_TABLES)
    assignment_columns = {
        "manual_user_name": "TEXT NOT NULL DEFAULT ''",
        "manual_user_contact": "TEXT NOT NULL DEFAULT ''",
        "manual_user_department": "TEXT NOT NULL DEFAULT ''",
    }
    if DATABASE_URL:
        for name, definition in assignment_columns.items():
            db.execute(f"ALTER TABLE inventory_assignments ADD COLUMN IF NOT EXISTS {name} {definition}")
    else:
        existing_assignments = {row[1] for row in db.execute("PRAGMA table_info(inventory_assignments)").fetchall()}
        for name, definition in assignment_columns.items():
            if name not in existing_assignments:
                db.execute(f"ALTER TABLE inventory_assignments ADD COLUMN {name} {definition}")
    item_columns = {
        "description": "TEXT NOT NULL DEFAULT ''",
        "image_path": "TEXT NOT NULL DEFAULT ''",
        "image_name": "TEXT NOT NULL DEFAULT ''",
        "image_type": "TEXT NOT NULL DEFAULT ''",
    }
    if DATABASE_URL:
        for name, definition in item_columns.items():
            db.execute(f"ALTER TABLE inventory_items ADD COLUMN IF NOT EXISTS {name} {definition}")
    else:
        existing = {row[1] for row in db.execute("PRAGMA table_info(inventory_items)").fetchall()}
        for name, definition in item_columns.items():
            if name not in existing:
                db.execute(f"ALTER TABLE inventory_items ADD COLUMN {name} {definition}")


SQLITE_INVENTORY_PROCUREMENT_TABLES = """
CREATE TABLE IF NOT EXISTS inventory_suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    gstin TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    contact_person TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_suppliers_active ON inventory_suppliers(active, name);
CREATE TABLE IF NOT EXISTS inventory_office_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_number TEXT NOT NULL UNIQUE,
    subject TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    issued_to TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    reference_request_id INTEGER REFERENCES inventory_requests(id) ON DELETE SET NULL,
    order_date TEXT NOT NULL,
    effective_date TEXT NOT NULL DEFAULT '',
    authorised_signatory TEXT NOT NULL DEFAULT '',
    remarks TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Draft',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    approved_at TEXT DEFAULT NULL,
    rejected_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    rejected_at TEXT DEFAULT NULL,
    closed_at TEXT DEFAULT NULL,
    signed_document_name TEXT NOT NULL DEFAULT '',
    signed_document_path TEXT NOT NULL DEFAULT '',
    signed_document_type TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_office_orders_status ON inventory_office_orders(status, order_date DESC);
CREATE TABLE IF NOT EXISTS inventory_office_order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    office_order_id INTEGER NOT NULL REFERENCES inventory_office_orders(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES inventory_items(id) ON DELETE RESTRICT,
    description TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    unit TEXT NOT NULL DEFAULT 'Nos',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_oo_items_order ON inventory_office_order_items(office_order_id, id);
CREATE TABLE IF NOT EXISTS inventory_purchase_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    po_number TEXT NOT NULL UNIQUE,
    supplier_id INTEGER REFERENCES inventory_suppliers(id) ON DELETE SET NULL,
    supplier_name TEXT NOT NULL,
    supplier_gstin TEXT NOT NULL DEFAULT '',
    supplier_address TEXT NOT NULL DEFAULT '',
    supplier_contact TEXT NOT NULL DEFAULT '',
    supplier_email TEXT NOT NULL DEFAULT '',
    supplier_phone TEXT NOT NULL DEFAULT '',
    office_order_id INTEGER REFERENCES inventory_office_orders(id) ON DELETE SET NULL,
    order_date TEXT NOT NULL,
    delivery_date TEXT NOT NULL DEFAULT '',
    delivery_location TEXT NOT NULL DEFAULT '',
    payment_terms TEXT NOT NULL DEFAULT '',
    delivery_terms TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Draft',
    subtotal REAL NOT NULL DEFAULT 0,
    tax_total REAL NOT NULL DEFAULT 0,
    grand_total REAL NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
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
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_order_id INTEGER NOT NULL REFERENCES inventory_purchase_orders(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES inventory_items(id) ON DELETE RESTRICT,
    description TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    received_quantity INTEGER NOT NULL DEFAULT 0 CHECK(received_quantity >= 0 AND received_quantity <= quantity),
    unit TEXT NOT NULL DEFAULT 'Nos',
    unit_rate REAL NOT NULL DEFAULT 0 CHECK(unit_rate >= 0),
    discount_percent REAL NOT NULL DEFAULT 0 CHECK(discount_percent >= 0 AND discount_percent <= 100),
    tax_percent REAL NOT NULL DEFAULT 0 CHECK(tax_percent >= 0 AND tax_percent <= 100),
    taxable_amount REAL NOT NULL DEFAULT 0,
    tax_amount REAL NOT NULL DEFAULT 0,
    line_total REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_inventory_po_items_order ON inventory_purchase_order_items(purchase_order_id, id);
CREATE TABLE IF NOT EXISTS inventory_goods_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    grn_number TEXT NOT NULL UNIQUE,
    purchase_order_id INTEGER NOT NULL REFERENCES inventory_purchase_orders(id) ON DELETE RESTRICT,
    receipt_date TEXT NOT NULL,
    supplier_challan_number TEXT NOT NULL DEFAULT '',
    received_by TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    challan_name TEXT NOT NULL DEFAULT '',
    challan_path TEXT NOT NULL DEFAULT '',
    challan_type TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inventory_grn_po ON inventory_goods_receipts(purchase_order_id, receipt_date DESC);
CREATE TABLE IF NOT EXISTS inventory_goods_receipt_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goods_receipt_id INTEGER NOT NULL REFERENCES inventory_goods_receipts(id) ON DELETE CASCADE,
    purchase_order_item_id INTEGER NOT NULL REFERENCES inventory_purchase_order_items(id) ON DELETE RESTRICT,
    quantity_received INTEGER NOT NULL CHECK(quantity_received > 0),
    quantity_accepted INTEGER NOT NULL CHECK(quantity_accepted >= 0 AND quantity_accepted <= quantity_received),
    quantity_rejected INTEGER NOT NULL CHECK(quantity_rejected >= 0),
    rejection_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_inventory_grn_items_receipt ON inventory_goods_receipt_items(goods_receipt_id, id);
"""

POSTGRES_INVENTORY_PROCUREMENT_TABLES = """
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
"""


def ensure_inventory_procurement_schema(db) -> None:
    """Create supplier, Office Order, Purchase Order and GRN tables."""
    db.executescript(POSTGRES_INVENTORY_PROCUREMENT_TABLES if DATABASE_URL else SQLITE_INVENTORY_PROCUREMENT_TABLES)


class PostgresConnection:
    """Small adapter for qmark SQL and pooled PostgreSQL connections."""
    def __init__(self, raw, pool=None):
        self.raw = raw
        self.pool = pool

    @staticmethod
    def _sql(statement: str) -> str:
        return statement.replace("?", "%s")

    def execute(self, statement: str, params=()):
        cursor = self.raw.cursor()
        cursor.execute(self._sql(statement), params)
        return cursor

    def executemany(self, statement: str, rows):
        cursor = self.raw.cursor()
        cursor.executemany(self._sql(statement), rows)
        return cursor

    def executescript(self, script: str):
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        if self.pool is not None:
            self.pool.putconn(self.raw)
        else:
            self.raw.close()


def connect_db():
    if DATABASE_URL:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("PostgreSQL mode needs psycopg. Install requirements.txt again.") from exc
        pool = _get_postgres_pool()
        if pool is not None:
            return PostgresConnection(pool.getconn(), pool=pool)
        # Fallback for local environments that have psycopg but not psycopg-pool.
        return PostgresConnection(psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10))
    connection = sqlite3.connect(DB_PATH, timeout=20)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def db_session():
    db = connect_db()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


SQLITE_MEETING_TABLES = """
CREATE TABLE IF NOT EXISTS startups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sector TEXT DEFAULT '', stage TEXT DEFAULT '', founder_name TEXT DEFAULT '', founder_email TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active', summary TEXT DEFAULT '', created_by INTEGER, created_at TEXT NOT NULL,
    mentor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    FOREIGN KEY(created_by) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS startup_milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    startup_id INTEGER NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    title TEXT NOT NULL, description TEXT DEFAULT '', due_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Not Started', evidence_url TEXT DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_attendees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    email TEXT,
    role TEXT NOT NULL,
    CHECK ((user_id IS NOT NULL AND email IS NULL) OR (user_id IS NULL AND email IS NOT NULL)),
    UNIQUE(meeting_id, user_id),
    UNIQUE(meeting_id, email)
);
CREATE TABLE IF NOT EXISTS meeting_attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    check_in TEXT NOT NULL,
    check_out TEXT DEFAULT NULL,
    UNIQUE(meeting_id, user_id)
);
CREATE TABLE IF NOT EXISTS meeting_attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    upload_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

POSTGRES_MEETING_TABLES = """
CREATE TABLE IF NOT EXISTS startups (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    sector TEXT DEFAULT '', stage TEXT DEFAULT '', founder_name TEXT DEFAULT '', founder_email TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active', summary TEXT DEFAULT '', created_by BIGINT REFERENCES users(id), created_at TEXT NOT NULL,
    mentor_id BIGINT REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS startup_milestones (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
    title TEXT NOT NULL, description TEXT DEFAULT '', due_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Not Started', evidence_url TEXT DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_attendees (
    id BIGSERIAL PRIMARY KEY,
    meeting_id BIGINT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id BIGINT REFERENCES users(id) ON DELETE CASCADE,
    email TEXT,
    role TEXT NOT NULL,
    CHECK ((user_id IS NOT NULL AND email IS NULL) OR (user_id IS NULL AND email IS NOT NULL)),
    UNIQUE(meeting_id, user_id),
    UNIQUE(meeting_id, email)
);
CREATE TABLE IF NOT EXISTS meeting_attendance (
    id BIGSERIAL PRIMARY KEY,
    meeting_id BIGINT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    check_in TEXT NOT NULL,
    check_out TEXT DEFAULT NULL,
    UNIQUE(meeting_id, user_id)
);
CREATE TABLE IF NOT EXISTS meeting_attachments (
    id BIGSERIAL PRIMARY KEY,
    meeting_id BIGINT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    upload_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _sqlite_needs_meeting_migration() -> bool:
    if DATABASE_URL or not DB_PATH.exists():
        return False
    connection = None
    try:
        connection = sqlite3.connect(DB_PATH)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"meetings", "tasks"}.issubset(tables):
            return False
        meeting_columns = {row[1] for row in connection.execute("PRAGMA table_info(meetings)")}
        task_columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
        user_columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        profile_columns = {"email", "phone", "address", "designation", "joining_date", "profile_photo"}
        attendance_columns = {row[1] for row in connection.execute("PRAGMA table_info(attendance)")}
        startup_columns = {row[1] for row in connection.execute("PRAGMA table_info(startups)")} if "startups" in tables else set()
        users_sql = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()[0] or ""
        required_meeting_columns = {"is_startup", "investor", "pitch_deck_link", "nda_required", "startup_id"}
        required_tables = {"meeting_attendees", "meeting_attendance", "meeting_attachments", "startups", "startup_milestones", "office_settings", "startup_requirements", "startup_meeting_requests", "inventory_items", "inventory_requests", "inventory_assignments"}
        required_attendance_columns = {"location_verified", "distance_m", "accuracy_m", "verification_method"}
        role_upgrade_needed = ("founder" not in users_sql.lower() or "mentor" not in users_sql.lower()
                               or "executive" not in users_sql.lower() or "startup_id" not in user_columns)
        return (not required_meeting_columns.issubset(meeting_columns) or "meeting_id" not in task_columns
                or "startup_id" not in task_columns or not required_tables.issubset(tables)
                or role_upgrade_needed or not required_attendance_columns.issubset(attendance_columns)
                or "mentor_id" not in startup_columns or not profile_columns.issubset(user_columns))
    except sqlite3.Error:
        return False
    finally:
        if connection is not None:
            connection.close()


def _backup_before_sqlite_meeting_migration() -> None:
    if not _sqlite_needs_meeting_migration():
        return
    backup_dir = INSTANCE_DIR / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = now_dt().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = backup_dir / f"officeflow-before-schema-migration-{stamp}.db"
    # SQLite's backup API includes committed data safely even when journal/WAL mode is used.
    source = sqlite3.connect(DB_PATH, timeout=20)
    backup = sqlite3.connect(backup_path)
    try:
        source.backup(backup)
    finally:
        backup.close()
        source.close()


def ensure_meeting_schema(db) -> None:
    if DATABASE_URL:
        columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='meetings'"
        ).fetchall()}
        for name, definition in [
            ("is_startup", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("investor", "TEXT DEFAULT ''"),
            ("pitch_deck_link", "TEXT DEFAULT ''"),
            ("nda_required", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ]:
            if name not in columns:
                db.execute(f"ALTER TABLE meetings ADD COLUMN {name} {definition}")
        task_columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='tasks'"
        ).fetchall()}
        if "meeting_id" not in task_columns:
            db.execute("ALTER TABLE tasks ADD COLUMN meeting_id BIGINT REFERENCES meetings(id) ON DELETE SET NULL")
        task_columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='tasks'"
        ).fetchall()}
        if "startup_id" not in task_columns:
            db.execute("ALTER TABLE tasks ADD COLUMN startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL")
        meeting_columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='meetings'"
        ).fetchall()}
        if "startup_id" not in meeting_columns:
            db.execute("ALTER TABLE meetings ADD COLUMN startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL")
        db.executescript(POSTGRES_MEETING_TABLES)
    else:
        columns = {row[1] for row in db.execute("PRAGMA table_info(meetings)").fetchall()}
        for name, definition in [
            ("is_startup", "INTEGER NOT NULL DEFAULT 0"),
            ("investor", "TEXT DEFAULT ''"),
            ("pitch_deck_link", "TEXT DEFAULT ''"),
            ("nda_required", "INTEGER NOT NULL DEFAULT 0"),
        ]:
            if name not in columns:
                db.execute(f"ALTER TABLE meetings ADD COLUMN {name} {definition}")
        task_columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)").fetchall()}
        if "meeting_id" not in task_columns:
            db.execute("ALTER TABLE tasks ADD COLUMN meeting_id INTEGER REFERENCES meetings(id) ON DELETE SET NULL")
        task_columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)").fetchall()}
        if "startup_id" not in task_columns:
            db.execute("ALTER TABLE tasks ADD COLUMN startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL")
        meeting_columns = {row[1] for row in db.execute("PRAGMA table_info(meetings)").fetchall()}
        if "startup_id" not in meeting_columns:
            db.execute("ALTER TABLE meetings ADD COLUMN startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL")
        db.executescript(SQLITE_MEETING_TABLES)
    db.execute("UPDATE meetings SET is_startup=FALSE WHERE is_startup IS NULL")


def ensure_office_schema(db) -> None:
    """Add the office geofence settings and attendance audit fields to older databases."""
    if DATABASE_URL:
        attendance_columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='attendance'"
        ).fetchall()}
        additions = [
            ("location_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("distance_m", "DOUBLE PRECISION"),
            ("accuracy_m", "DOUBLE PRECISION"),
            ("verification_method", "TEXT DEFAULT ''"),
        ]
        for name, definition in additions:
            if name not in attendance_columns:
                db.execute(f"ALTER TABLE attendance ADD COLUMN {name} {definition}")
        db.execute("""CREATE TABLE IF NOT EXISTS office_settings (
            id INTEGER PRIMARY KEY CHECK(id=1), office_name TEXT NOT NULL DEFAULT 'Main Office',
            latitude DOUBLE PRECISION, longitude DOUBLE PRECISION, radius_m INTEGER NOT NULL DEFAULT 150,
            max_accuracy_m INTEGER NOT NULL DEFAULT 100, updated_at TEXT NOT NULL)""")
    else:
        attendance_columns = {row[1] for row in db.execute("PRAGMA table_info(attendance)").fetchall()}
        additions = [
            ("location_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("distance_m", "REAL"),
            ("accuracy_m", "REAL"),
            ("verification_method", "TEXT DEFAULT ''"),
        ]
        for name, definition in additions:
            if name not in attendance_columns:
                db.execute(f"ALTER TABLE attendance ADD COLUMN {name} {definition}")
        db.execute("""CREATE TABLE IF NOT EXISTS office_settings (
            id INTEGER PRIMARY KEY CHECK(id=1), office_name TEXT NOT NULL DEFAULT 'Main Office',
            latitude REAL, longitude REAL, radius_m INTEGER NOT NULL DEFAULT 150,
            max_accuracy_m INTEGER NOT NULL DEFAULT 100, updated_at TEXT NOT NULL)""")
    db.execute("INSERT INTO office_settings (id, office_name, updated_at) VALUES (1, 'Main Office', ?) ON CONFLICT (id) DO NOTHING", (now_text(),))



def ensure_startup_collaboration_schema(db) -> None:
    """Add startup collaboration and social-post approval fields to existing databases."""
    if DATABASE_URL:
        startup_columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='startups'"
        ).fetchall()}
        if "mentor_id" not in startup_columns:
            db.execute("ALTER TABLE startups ADD COLUMN mentor_id BIGINT REFERENCES users(id) ON DELETE SET NULL")
        db.executescript(POSTGRES_COLLABORATION_TABLES)
        requirement_columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='startup_requirements'"
        ).fetchall()}
        additions = {
            "request_type": "TEXT NOT NULL DEFAULT 'support'",
            "social_platforms": "TEXT NOT NULL DEFAULT ''",
            "preferred_publish_date": "TEXT DEFAULT ''",
            "draft_caption": "TEXT DEFAULT ''",
            "hashtags": "TEXT DEFAULT ''",
            "asset_link": "TEXT DEFAULT ''",
            "auto_approve_at": "TEXT DEFAULT NULL",
            "last_reminder_at": "TEXT DEFAULT NULL",
            "approved_at": "TEXT DEFAULT NULL",
            "approval_method": "TEXT NOT NULL DEFAULT ''",
            "approved_by_user_id": "BIGINT REFERENCES users(id) ON DELETE SET NULL",
        }
        for name, definition in additions.items():
            if name not in requirement_columns:
                db.execute(f"ALTER TABLE startup_requirements ADD COLUMN {name} {definition}")
    else:
        startup_columns = {row[1] for row in db.execute("PRAGMA table_info(startups)").fetchall()}
        if "mentor_id" not in startup_columns:
            db.execute("ALTER TABLE startups ADD COLUMN mentor_id INTEGER REFERENCES users(id) ON DELETE SET NULL")
        db.executescript(SQLITE_COLLABORATION_TABLES)
        requirement_columns = {row[1] for row in db.execute("PRAGMA table_info(startup_requirements)").fetchall()}
        additions = {
            "request_type": "TEXT NOT NULL DEFAULT 'support'",
            "social_platforms": "TEXT NOT NULL DEFAULT ''",
            "preferred_publish_date": "TEXT DEFAULT ''",
            "draft_caption": "TEXT DEFAULT ''",
            "hashtags": "TEXT DEFAULT ''",
            "asset_link": "TEXT DEFAULT ''",
            "auto_approve_at": "TEXT DEFAULT NULL",
            "last_reminder_at": "TEXT DEFAULT NULL",
            "approved_at": "TEXT DEFAULT NULL",
            "approval_method": "TEXT NOT NULL DEFAULT ''",
            "approved_by_user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
        }
        for name, definition in additions.items():
            if name not in requirement_columns:
                db.execute(f"ALTER TABLE startup_requirements ADD COLUMN {name} {definition}")
    db.execute("CREATE INDEX IF NOT EXISTS idx_startup_social_approval ON startup_requirements(request_type, status, auto_approve_at)")



def ensure_startup_profile_schema(db) -> None:
    """Add rich startup profile fields and two-founder/private-document records."""
    definitions = {
        "registered_name": "TEXT NOT NULL DEFAULT ''",
        "brand_name": "TEXT NOT NULL DEFAULT ''",
        "company_email": "TEXT NOT NULL DEFAULT ''",
        "company_mobile": "TEXT NOT NULL DEFAULT ''",
        "dpiit_recognition_number": "TEXT NOT NULL DEFAULT ''",
        "startinup_certificate_number": "TEXT NOT NULL DEFAULT ''",
        "business_concept": "TEXT NOT NULL DEFAULT ''",
        "innovation_type": "TEXT NOT NULL DEFAULT ''",
        "innovation_model": "TEXT NOT NULL DEFAULT ''",
        "funding_grants": "TEXT NOT NULL DEFAULT ''",
        "website_url": "TEXT NOT NULL DEFAULT ''",
        "industry_group": "TEXT NOT NULL DEFAULT ''",
        "sub_sector": "TEXT NOT NULL DEFAULT ''",
        "udyog_aadhaar_number": "TEXT NOT NULL DEFAULT ''",
        "nature_of_entity": "TEXT NOT NULL DEFAULT ''",
        "ipr_applied": "TEXT NOT NULL DEFAULT ''",
        "incorporation_number": "TEXT NOT NULL DEFAULT ''",
        "incorporation_date": "TEXT NOT NULL DEFAULT ''",
        "registered_address": "TEXT NOT NULL DEFAULT ''",
        "registered_state": "TEXT NOT NULL DEFAULT ''",
        "registered_city": "TEXT NOT NULL DEFAULT ''",
        "registered_tehsil": "TEXT NOT NULL DEFAULT ''",
        "pincode": "TEXT NOT NULL DEFAULT ''",
        "entity_pan_encrypted": "TEXT NOT NULL DEFAULT ''",
        "gst_number_encrypted": "TEXT NOT NULL DEFAULT ''",
        "tan_number_encrypted": "TEXT NOT NULL DEFAULT ''",
        "single_founder": "INTEGER NOT NULL DEFAULT 0",
        "full_time_employees": "INTEGER DEFAULT NULL CHECK(full_time_employees IS NULL OR full_time_employees BETWEEN 0 AND 100000)",
        "part_time_employees": "INTEGER DEFAULT NULL CHECK(part_time_employees IS NULL OR part_time_employees BETWEEN 0 AND 100000)",
        "freelancers": "INTEGER DEFAULT NULL CHECK(freelancers IS NULL OR freelancers BETWEEN 0 AND 100000)",
        "profile_completed_at": "TEXT DEFAULT NULL",
    }
    if DATABASE_URL:
        columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='startups'"
        ).fetchall()}
        team_strength_schema_was_added = any(name not in columns for name in (
            "full_time_employees", "part_time_employees", "freelancers"
        ))
        for name, definition in definitions.items():
            if name not in columns:
                db.execute(f"ALTER TABLE startups ADD COLUMN {name} {definition}")
        db.execute("""CREATE TABLE IF NOT EXISTS startup_founders (
            id BIGSERIAL PRIMARY KEY,
            startup_id BIGINT NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
            founder_order INTEGER NOT NULL CHECK(founder_order IN (1, 2)),
            full_name TEXT NOT NULL DEFAULT '', gender TEXT NOT NULL DEFAULT '',
            mobile TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
            pan_encrypted TEXT NOT NULL DEFAULT '', aadhaar_encrypted TEXT NOT NULL DEFAULT '',
            designation TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
            equity_percent DOUBLE PRECISION,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(startup_id, founder_order)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS startup_documents (
            id BIGSERIAL PRIMARY KEY,
            startup_id BIGINT NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
            document_type TEXT NOT NULL,
            upload_name TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
            uploaded_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            UNIQUE(startup_id, document_type)
        )""")
    else:
        columns = {row[1] for row in db.execute("PRAGMA table_info(startups)").fetchall()}
        team_strength_schema_was_added = any(name not in columns for name in (
            "full_time_employees", "part_time_employees", "freelancers"
        ))
        for name, definition in definitions.items():
            if name not in columns:
                db.execute(f"ALTER TABLE startups ADD COLUMN {name} {definition}")
        db.execute("""CREATE TABLE IF NOT EXISTS startup_founders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            startup_id INTEGER NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
            founder_order INTEGER NOT NULL CHECK(founder_order IN (1, 2)),
            full_name TEXT NOT NULL DEFAULT '', gender TEXT NOT NULL DEFAULT '',
            mobile TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
            pan_encrypted TEXT NOT NULL DEFAULT '', aadhaar_encrypted TEXT NOT NULL DEFAULT '',
            designation TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
            equity_percent REAL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(startup_id, founder_order)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS startup_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            startup_id INTEGER NOT NULL REFERENCES startups(id) ON DELETE CASCADE,
            document_type TEXT NOT NULL,
            upload_name TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
            uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            UNIQUE(startup_id, document_type)
        )""")
    if team_strength_schema_was_added:
        # Existing founders need to confirm the new workforce fields once.
        # Their saved company details and documents are retained.
        db.execute("UPDATE startups SET profile_completed_at=NULL WHERE profile_completed_at IS NOT NULL")
    db.execute("CREATE INDEX IF NOT EXISTS idx_startup_founders_startup ON startup_founders(startup_id, founder_order)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_startup_documents_startup ON startup_documents(startup_id, document_type)")


def ensure_intern_profile_schema(db) -> None:
    """Create intern academic/bank records and encrypted staff identity uploads.

    Bank account numbers and uploaded Aadhaar files are encrypted at rest.
    Only Admin can open the corresponding full-detail views, with access logged.
    """
    if DATABASE_URL:
        db.execute("""CREATE TABLE IF NOT EXISTS intern_profiles (
            user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            class_10_score_type TEXT NOT NULL DEFAULT '',
            class_10_score TEXT NOT NULL DEFAULT '',
            class_12_score_type TEXT NOT NULL DEFAULT '',
            class_12_score TEXT NOT NULL DEFAULT '',
            latest_semester TEXT NOT NULL DEFAULT '',
            latest_semester_score_type TEXT NOT NULL DEFAULT '',
            latest_semester_score TEXT NOT NULL DEFAULT '',
            bank_account_holder TEXT NOT NULL DEFAULT '',
            bank_name TEXT NOT NULL DEFAULT '',
            bank_account_number_encrypted TEXT NOT NULL DEFAULT '',
            bank_account_last4 TEXT NOT NULL DEFAULT '',
            bank_ifsc TEXT NOT NULL DEFAULT '',
            bank_branch TEXT NOT NULL DEFAULT '',
            bank_account_type TEXT NOT NULL DEFAULT '',
            bank_details_updated_at TEXT DEFAULT NULL,
            identity_status TEXT NOT NULL DEFAULT 'Not Submitted'
                CHECK(identity_status IN ('Not Submitted','Pending Verification','Verified','Needs Resubmission')),
            identity_method TEXT NOT NULL DEFAULT 'Aadhaar Secure QR (in-person)',
            identity_consent_at TEXT DEFAULT NULL,
            identity_requested_at TEXT DEFAULT NULL,
            identity_verified_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
            identity_verified_at TEXT DEFAULT NULL,
            identity_admin_note TEXT NOT NULL DEFAULT '',
            profile_completed_at TEXT DEFAULT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        profile_columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='intern_profiles'"
        ).fetchall()}
        bank_definitions = {
            "bank_account_holder": "TEXT NOT NULL DEFAULT ''",
            "bank_name": "TEXT NOT NULL DEFAULT ''",
            "bank_account_number_encrypted": "TEXT NOT NULL DEFAULT ''",
            "bank_account_last4": "TEXT NOT NULL DEFAULT ''",
            "bank_ifsc": "TEXT NOT NULL DEFAULT ''",
            "bank_branch": "TEXT NOT NULL DEFAULT ''",
            "bank_account_type": "TEXT NOT NULL DEFAULT ''",
            "bank_details_updated_at": "TEXT DEFAULT NULL",
        }
        for name, definition in bank_definitions.items():
            if name not in profile_columns:
                db.execute(f"ALTER TABLE intern_profiles ADD COLUMN {name} {definition}")
    else:
        db.execute("""CREATE TABLE IF NOT EXISTS intern_profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            class_10_score_type TEXT NOT NULL DEFAULT '',
            class_10_score TEXT NOT NULL DEFAULT '',
            class_12_score_type TEXT NOT NULL DEFAULT '',
            class_12_score TEXT NOT NULL DEFAULT '',
            latest_semester TEXT NOT NULL DEFAULT '',
            latest_semester_score_type TEXT NOT NULL DEFAULT '',
            latest_semester_score TEXT NOT NULL DEFAULT '',
            bank_account_holder TEXT NOT NULL DEFAULT '',
            bank_name TEXT NOT NULL DEFAULT '',
            bank_account_number_encrypted TEXT NOT NULL DEFAULT '',
            bank_account_last4 TEXT NOT NULL DEFAULT '',
            bank_ifsc TEXT NOT NULL DEFAULT '',
            bank_branch TEXT NOT NULL DEFAULT '',
            bank_account_type TEXT NOT NULL DEFAULT '',
            bank_details_updated_at TEXT DEFAULT NULL,
            identity_status TEXT NOT NULL DEFAULT 'Not Submitted'
                CHECK(identity_status IN ('Not Submitted','Pending Verification','Verified','Needs Resubmission')),
            identity_method TEXT NOT NULL DEFAULT 'Aadhaar Secure QR (in-person)',
            identity_consent_at TEXT DEFAULT NULL,
            identity_requested_at TEXT DEFAULT NULL,
            identity_verified_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            identity_verified_at TEXT DEFAULT NULL,
            identity_admin_note TEXT NOT NULL DEFAULT '',
            profile_completed_at TEXT DEFAULT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        profile_columns = {row[1] for row in db.execute("PRAGMA table_info(intern_profiles)").fetchall()}
        bank_definitions = {
            "bank_account_holder": "TEXT NOT NULL DEFAULT ''",
            "bank_name": "TEXT NOT NULL DEFAULT ''",
            "bank_account_number_encrypted": "TEXT NOT NULL DEFAULT ''",
            "bank_account_last4": "TEXT NOT NULL DEFAULT ''",
            "bank_ifsc": "TEXT NOT NULL DEFAULT ''",
            "bank_branch": "TEXT NOT NULL DEFAULT ''",
            "bank_account_type": "TEXT NOT NULL DEFAULT ''",
            "bank_details_updated_at": "TEXT DEFAULT NULL",
        }
        for name, definition in bank_definitions.items():
            if name not in profile_columns:
                db.execute(f"ALTER TABLE intern_profiles ADD COLUMN {name} {definition}")
    # Aadhaar documents are collected for active Intern and Executive staff only.
    # The uploaded bytes are encrypted by NFED before they reach storage.
    if DATABASE_URL:
        db.execute("""CREATE TABLE IF NOT EXISTS staff_identity_documents (
            user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            document_type TEXT NOT NULL CHECK(document_type IN ('masked_aadhaar','full_aadhaar','other_id')),
            upload_name TEXT NOT NULL DEFAULT 'Aadhaar document',
            stored_name TEXT NOT NULL,
            content_type TEXT NOT NULL,
            consent_at TEXT NOT NULL,
            uploaded_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        # No browser/API client receives direct access to staff identity metadata.
        # The server connects with the privileged database role and enforces Admin-only routes.
        db.execute("ALTER TABLE staff_identity_documents ENABLE ROW LEVEL SECURITY")
    else:
        db.execute("""CREATE TABLE IF NOT EXISTS staff_identity_documents (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            document_type TEXT NOT NULL CHECK(document_type IN ('masked_aadhaar','full_aadhaar','other_id')),
            upload_name TEXT NOT NULL DEFAULT 'Aadhaar document',
            stored_name TEXT NOT NULL,
            content_type TEXT NOT NULL,
            consent_at TEXT NOT NULL,
            uploaded_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_staff_identity_documents_updated ON staff_identity_documents(updated_at DESC)")
    # The previous identity-approval workflow is no longer used. Existing interns
    # must upload a staff identity document before their profile is considered complete.
    db.execute("""UPDATE intern_profiles
        SET identity_admin_note='Please complete your bank details and upload your Aadhaar document to finish your profile.',
            profile_completed_at=NULL, updated_at=?
        WHERE profile_completed_at IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM staff_identity_documents sid WHERE sid.user_id=intern_profiles.user_id)
    """, (now_text(),))
    db.execute("""UPDATE intern_profiles
        SET identity_admin_note='Please add your bank account details for stipend/payment processing, then save your profile.',
            profile_completed_at=NULL, updated_at=?
        WHERE profile_completed_at IS NOT NULL
          AND COALESCE(bank_account_number_encrypted, '')=''""", (now_text(),))
    db.execute("CREATE INDEX IF NOT EXISTS idx_intern_profiles_identity_status ON intern_profiles(identity_status, updated_at)")


def ensure_postgres_founder_schema(db) -> None:
    """Upgrade an existing Supabase users table to support startup founder accounts."""
    db.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check")
    db.execute("ALTER TABLE users ADD CONSTRAINT users_role_check CHECK(role IN ('admin', 'intern', 'executive', 'founder', 'mentor'))")
    user_columns = {row["column_name"] for row in db.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='users'"
    ).fetchall()}
    if "startup_id" not in user_columns:
        db.execute("ALTER TABLE users ADD COLUMN startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL")
    db.execute("CREATE INDEX IF NOT EXISTS idx_users_startup_id ON users(startup_id)")


def ensure_user_profile_schema(db) -> None:
    """Add contact/profile fields to existing user tables without changing roles or IDs."""
    definitions = {
        "email": "TEXT NOT NULL DEFAULT ''",
        "phone": "TEXT NOT NULL DEFAULT ''",
        "address": "TEXT NOT NULL DEFAULT ''",
        "designation": "TEXT NOT NULL DEFAULT ''",
        "joining_date": "TEXT NOT NULL DEFAULT ''",
        "profile_photo": "TEXT NOT NULL DEFAULT ''",
        "totp_secret": "TEXT NOT NULL DEFAULT ''",
        "totp_enabled": "INTEGER NOT NULL DEFAULT 0",
        "session_version": "INTEGER NOT NULL DEFAULT 1",
    }
    if DATABASE_URL:
        columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='users'"
        ).fetchall()}
        for name, definition in definitions.items():
            if name not in columns:
                db.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
        db.execute("UPDATE users SET joining_date=LEFT(created_at, 10) WHERE joining_date='' AND created_at IS NOT NULL")
    else:
        columns = {row[1] for row in db.execute("PRAGMA table_info(users)").fetchall()}
        for name, definition in definitions.items():
            if name not in columns:
                db.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
        db.execute("UPDATE users SET joining_date=substr(created_at, 1, 10) WHERE joining_date='' AND created_at IS NOT NULL")



SQLITE_EXTENDED_TABLES = """
CREATE TABLE IF NOT EXISTS login_limits (
    bucket_key TEXT PRIMARY KEY,
    window_started REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    blocked_until REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at REAL NOT NULL,
    used_at TEXT DEFAULT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    actor_role TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS support_tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'General',
    priority TEXT NOT NULL DEFAULT 'Normal',
    status TEXT NOT NULL DEFAULT 'Open',
    created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    assigned_to INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS support_ticket_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES support_tickets(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS support_ticket_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES support_tickets(id) ON DELETE CASCADE,
    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    event_type TEXT NOT NULL,
    old_status TEXT NOT NULL DEFAULT '',
    new_status TEXT NOT NULL DEFAULT '',
    old_assigned_to INTEGER,
    new_assigned_to INTEGER,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'Getting Started',
    body TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS shared_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    upload_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    access_scope TEXT NOT NULL DEFAULT 'all',
    uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS backup_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    backup_date TEXT NOT NULL,
    backup_type TEXT NOT NULL DEFAULT 'daily',
    status TEXT NOT NULL DEFAULT 'Started',
    file_name TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(backup_date, backup_type)
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON user_notifications(user_id, is_read, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_tickets_creator ON support_tickets(created_by, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_tickets_status ON support_tickets(status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_ticket_comments_ticket ON support_ticket_comments(ticket_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ticket_events_ticket ON support_ticket_events(ticket_id, created_at);
CREATE INDEX IF NOT EXISTS idx_shared_documents_scope ON shared_documents(access_scope, created_at DESC);
"""

POSTGRES_EXTENDED_TABLES = """
CREATE TABLE IF NOT EXISTS login_limits (
    bucket_key TEXT PRIMARY KEY,
    window_started DOUBLE PRECISION NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    blocked_until DOUBLE PRECISION NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at DOUBLE PRECISION NOT NULL,
    used_at TEXT DEFAULT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    actor_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    actor_role TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_notifications (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS support_tickets (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'General',
    priority TEXT NOT NULL DEFAULT 'Normal',
    status TEXT NOT NULL DEFAULT 'Open',
    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    assigned_to BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS support_ticket_comments (
    id BIGSERIAL PRIMARY KEY,
    ticket_id BIGINT NOT NULL REFERENCES support_tickets(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS support_ticket_events (
    id BIGSERIAL PRIMARY KEY,
    ticket_id BIGINT NOT NULL REFERENCES support_tickets(id) ON DELETE CASCADE,
    actor_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    event_type TEXT NOT NULL,
    old_status TEXT NOT NULL DEFAULT '',
    new_status TEXT NOT NULL DEFAULT '',
    old_assigned_to BIGINT,
    new_assigned_to BIGINT,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_articles (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'Getting Started',
    body TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS shared_documents (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    upload_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    access_scope TEXT NOT NULL DEFAULT 'all',
    uploaded_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS backup_runs (
    id BIGSERIAL PRIMARY KEY,
    backup_date TEXT NOT NULL,
    backup_type TEXT NOT NULL DEFAULT 'daily',
    status TEXT NOT NULL DEFAULT 'Started',
    file_name TEXT NOT NULL DEFAULT '',
    size_bytes BIGINT NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(backup_date, backup_type)
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON user_notifications(user_id, is_read, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_tickets_creator ON support_tickets(created_by, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_tickets_status ON support_tickets(status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_ticket_comments_ticket ON support_ticket_comments(ticket_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ticket_events_ticket ON support_ticket_events(ticket_id, created_at);
CREATE INDEX IF NOT EXISTS idx_shared_documents_scope ON shared_documents(access_scope, created_at DESC);
"""

DEFAULT_KNOWLEDGE_ARTICLES = [
    ("Getting started with NFED", "getting-started", "Getting Started", "Sign in using the account created by your administrator. Use the slide-out sidebar to open your dashboard, meetings, tasks, attendance, profile and other pages. Contact an Admin or Executive if you cannot access a required page."),
    ("Office attendance and GPS check-in", "office-attendance", "Attendance", "To check in, open NFED using its HTTPS address, allow browser location permission, enter the current office PIN and tap Check In. Your device must be inside the configured office radius. If permission was denied earlier, reset the website Location permission in your browser settings."),
    ("Submitting a daily work report", "daily-work-report", "Interns and Executives", "Open your dashboard or Reports page, complete the work done, blockers and next plan fields, attach a permitted file if needed, then submit. Your supervisor can review the report and request a revision."),
    ("Updating task progress", "task-progress", "Tasks", "Open Tasks, select your assigned task and update its status. Add the requested deliverable or details in the task workflow where available. You can update only tasks assigned to your account."),
    ("Meetings and calendar invitations", "meetings-calendar", "Meetings", "Open Meetings to view meetings you are allowed to access. Use Join Meeting when an online link exists. Download the ICS calendar file to add the meeting to your calendar; the event includes a 30-minute reminder."),
    ("Founder support and meeting requests", "founder-requests", "Founders", "From your Founder dashboard, submit a support requirement or request a meeting with a preferred date and time. Track the request status and Admin response on the same dashboard."),
    ("Inventory item requests", "inventory-requests", "Inventory", "Interns can open Inventory and request an available item with a quantity and reason. Admins and Executives review requests, issue items and record returns. Founders and Mentors do not have inventory access."),
    ("Leave requests and approval", "leave-requests", "Interns and Executives", "Interns and Executives can open My leave to request full-day or half-day time off, provide a reason and optionally attach a supporting document. Pending requests can be cancelled by the requester. Admins review all requests; Executives may review Intern requests only. Admin alone reviews Executive leave. Approved leave is shown separately in the Admin attendance summary. Leave duration currently uses calendar days and does not automatically exclude weekends or public holidays."),
    ("Profile photo and contact details", "profile-photo", "My Profile", "Open My Profile from the top-right profile menu. Update your name and contact details and upload a JPG, PNG or WEBP profile photo up to 2 MB. The photo is reused in the top navigation, sidebar and meeting attendee lists."),
    ("Intern academic, bank and Aadhaar document profile", "intern-profile-completion", "Interns and Executives", "Interns complete their Class 10, Class 12 and latest semester CGPA/percentage, stipend bank details and Aadhaar document upload. Executives upload their Aadhaar document from My Profile. Choose Masked Aadhaar wherever possible; use a full copy only where the organisation has a lawful, documented need and has provided the required notice and obtained consent. Documents are encrypted in private storage and accessible to Admin only; each sensitive download is recorded internally for security. This upload is not an Aadhaar authentication or validity check."),
    ("Password reset and account security", "account-security", "Account & Security", "Use Change Password while signed in. If you forget your password, use Forgot password on the sign-in page; SMTP must be configured to send password-reset email. Reset links expire after 30 minutes and can be used once. You can optionally enable authenticator-app two-factor authentication from Account & Security."),
    ("Submitting and tracking a support request", "support-requests", "Support", "Open Support to create a request with a category, priority and description. Open the request to add comments and follow its status history. Admins and Executives can assign requests and update their status."),
    ("Notifications", "notifications", "Notifications", "Open Notifications from the sidebar to see in-app updates. Notification reminders appear in the portal while you are signed in."),
    ("Shared documents and access", "shared-documents", "Documents", "Open Documents to view files shared with your role. Admins and Executives can upload or remove shared documents and choose an access scope. Downloads are checked by the server; do not share confidential files using a broad access scope."),
]

def ensure_task_manual_assignee_schema(db) -> None:
    """Add optional external-person details to tasks without requiring a user account.

    For compatibility with the existing NOT NULL assignee_id foreign key, a manual
    assignment stores the creator's ID as the technical owner. All user-facing task
    lists explicitly exclude manual assignments from that user's personal workload.
    """
    definitions = {
        "manual_assignee_name": "TEXT NOT NULL DEFAULT ''",
        "manual_assignee_contact": "TEXT NOT NULL DEFAULT ''",
        "manual_assignee_department": "TEXT NOT NULL DEFAULT ''",
    }
    if DATABASE_URL:
        columns = {row["column_name"] for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='tasks'"
        ).fetchall()}
    else:
        columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)").fetchall()}
    for name, definition in definitions.items():
        if name not in columns:
            db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {definition}")


def ensure_extended_schema(db) -> None:
    db.executescript(POSTGRES_EXTENDED_TABLES if DATABASE_URL else SQLITE_EXTENDED_TABLES)
    # Retire the old optional notification-email queue and usage analytics data.
    # In-app notifications and password-reset email remain separate features.
    db.execute("DROP TABLE IF EXISTS notification_email_outbox")
    db.execute("DROP TABLE IF EXISTS analytics_events")
    if DATABASE_URL:
        db.execute("""CREATE TABLE IF NOT EXISTS leave_requests (
            id BIGSERIAL PRIMARY KEY,
            requester_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            leave_type TEXT NOT NULL CHECK(leave_type IN ('Casual','Sick','Annual','Personal','Unpaid','Other')),
            start_date TEXT NOT NULL, end_date TEXT NOT NULL,
            day_part TEXT NOT NULL DEFAULT 'Full day' CHECK(day_part IN ('Full day','First half','Second half')),
            reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Approved','Rejected','Cancelled')),
            decision_comment TEXT NOT NULL DEFAULT '',
            attachment_name TEXT NOT NULL DEFAULT '', attachment_path TEXT NOT NULL DEFAULT '',
            attachment_type TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL, reviewed_at TEXT,
            CHECK(start_date <= end_date)
        )""")
    else:
        db.execute("""CREATE TABLE IF NOT EXISTS leave_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            leave_type TEXT NOT NULL CHECK(leave_type IN ('Casual','Sick','Annual','Personal','Unpaid','Other')),
            start_date TEXT NOT NULL, end_date TEXT NOT NULL,
            day_part TEXT NOT NULL DEFAULT 'Full day' CHECK(day_part IN ('Full day','First half','Second half')),
            reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Approved','Rejected','Cancelled')),
            decision_comment TEXT NOT NULL DEFAULT '',
            attachment_name TEXT NOT NULL DEFAULT '', attachment_path TEXT NOT NULL DEFAULT '',
            attachment_type TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL, reviewed_at TEXT,
            CHECK(start_date <= end_date)
        )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_leave_requests_requester_dates ON leave_requests(requester_id, start_date, end_date, status)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_leave_requests_status_dates ON leave_requests(status, start_date, end_date)")
    # Preserve a visible starting point for tickets created before the history timeline existed.
    db.execute("""
        INSERT INTO support_ticket_events
            (ticket_id, actor_user_id, event_type, old_status, new_status, old_assigned_to, new_assigned_to, note, created_at)
        SELECT t.id, t.created_by, 'created', '', t.status, NULL, t.assigned_to, 'Request submitted', t.created_at
        FROM support_tickets t
        WHERE NOT EXISTS (SELECT 1 FROM support_ticket_events e WHERE e.ticket_id=t.id)
    """)
    # Retire the old built-in privacy guide and refresh the built-in notifications guide.
    db.execute("DELETE FROM knowledge_articles WHERE slug='privacy-and-data' AND created_by IS NULL")
    db.execute(
        "UPDATE knowledge_articles SET title='Notifications', category='Notifications', "
        "body='Open Notifications from the sidebar to see in-app updates. Notification reminders appear in the portal while you are signed in.' "
        "WHERE slug='notifications' AND created_by IS NULL"
    )
    # Seed each standard help article independently. This is safe on every startup and
    # also adds newly introduced guides to portals that already contain custom articles.
    for title, slug, category, body in DEFAULT_KNOWLEDGE_ARTICLES:
        db.execute(
            "INSERT INTO knowledge_articles (title, slug, category, body, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT (slug) DO NOTHING",
            (title, slug, category, body, now_text()),
        )



SQLITE_RENT_TABLES = """
CREATE TABLE IF NOT EXISTS rent_invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    due_date TEXT NOT NULL,
    amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
    paid_amount_paise INTEGER NOT NULL DEFAULT 0 CHECK(paid_amount_paise >= 0),
    late_fee_paise INTEGER NOT NULL DEFAULT 0 CHECK(late_fee_paise >= 0),
    late_fee_applied_paise INTEGER NOT NULL DEFAULT 0 CHECK(late_fee_applied_paise >= 0),
    status TEXT NOT NULL DEFAULT 'Open' CHECK(status IN ('Open','Partially Paid','Paid','Cancelled')),
    notes TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(startup_id, period_start, period_end),
    CHECK(period_start <= period_end)
);
CREATE TABLE IF NOT EXISTS rent_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
    payment_date TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    transaction_reference TEXT NOT NULL DEFAULT '',
    receipt_upload_name TEXT NOT NULL,
    receipt_path TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Approved','Rejected')),
    submitted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at TEXT DEFAULT NULL,
    review_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_payment_allocations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id INTEGER REFERENCES rent_payments(id) ON DELETE RESTRICT,
    invoice_id INTEGER NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    amount_paise INTEGER NOT NULL CHECK(amount_paise > 0),
    allocation_source TEXT NOT NULL DEFAULT 'payment' CHECK(allocation_source IN ('payment','credit')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_credit_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    startup_id INTEGER REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    payment_id INTEGER REFERENCES rent_payments(id) ON DELETE SET NULL,
    invoice_id INTEGER REFERENCES rent_invoices(id) ON DELETE SET NULL,
    entry_type TEXT NOT NULL CHECK(entry_type IN ('advance_credit','credit_applied','adjustment','refund')),
    amount_paise INTEGER NOT NULL CHECK(amount_paise <> 0),
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_invoice_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    changed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    change_type TEXT NOT NULL,
    previous_data TEXT NOT NULL DEFAULT '{}',
    new_data TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_reminder_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    event_key TEXT NOT NULL,
    due_date_snapshot TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    UNIQUE(invoice_id, event_key, due_date_snapshot)
);
CREATE INDEX IF NOT EXISTS idx_rent_invoices_startup_period ON rent_invoices(startup_id, period_start, period_end);
CREATE INDEX IF NOT EXISTS idx_rent_invoices_due_status ON rent_invoices(status, due_date, period_end);
CREATE INDEX IF NOT EXISTS idx_rent_payments_startup_status ON rent_payments(startup_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rent_allocations_invoice ON rent_payment_allocations(invoice_id, id);
CREATE INDEX IF NOT EXISTS idx_rent_credit_startup ON rent_credit_ledger(startup_id, id);
CREATE INDEX IF NOT EXISTS idx_rent_reminder_due ON rent_reminder_events(due_date_snapshot, sent_at);
"""

POSTGRES_RENT_TABLES = """
CREATE TABLE IF NOT EXISTS rent_invoices (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    due_date TEXT NOT NULL,
    amount_paise BIGINT NOT NULL CHECK(amount_paise > 0),
    paid_amount_paise BIGINT NOT NULL DEFAULT 0 CHECK(paid_amount_paise >= 0),
    late_fee_paise BIGINT NOT NULL DEFAULT 0 CHECK(late_fee_paise >= 0),
    late_fee_applied_paise BIGINT NOT NULL DEFAULT 0 CHECK(late_fee_applied_paise >= 0),
    status TEXT NOT NULL DEFAULT 'Open' CHECK(status IN ('Open','Partially Paid','Paid','Cancelled')),
    notes TEXT NOT NULL DEFAULT '',
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(startup_id, period_start, period_end),
    CHECK(period_start <= period_end)
);
CREATE TABLE IF NOT EXISTS rent_payments (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    amount_paise BIGINT NOT NULL CHECK(amount_paise > 0),
    payment_date TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    transaction_reference TEXT NOT NULL DEFAULT '',
    receipt_upload_name TEXT NOT NULL,
    receipt_path TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Approved','Rejected')),
    submitted_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at TEXT DEFAULT NULL,
    review_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_payment_allocations (
    id BIGSERIAL PRIMARY KEY,
    payment_id BIGINT REFERENCES rent_payments(id) ON DELETE RESTRICT,
    invoice_id BIGINT NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    amount_paise BIGINT NOT NULL CHECK(amount_paise > 0),
    allocation_source TEXT NOT NULL DEFAULT 'payment' CHECK(allocation_source IN ('payment','credit')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_credit_ledger (
    id BIGSERIAL PRIMARY KEY,
    startup_id BIGINT REFERENCES startups(id) ON DELETE SET NULL,
    startup_name_snapshot TEXT NOT NULL DEFAULT '',
    payment_id BIGINT REFERENCES rent_payments(id) ON DELETE SET NULL,
    invoice_id BIGINT REFERENCES rent_invoices(id) ON DELETE SET NULL,
    entry_type TEXT NOT NULL CHECK(entry_type IN ('advance_credit','credit_applied','adjustment','refund')),
    amount_paise BIGINT NOT NULL CHECK(amount_paise <> 0),
    note TEXT NOT NULL DEFAULT '',
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_invoice_history (
    id BIGSERIAL PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    changed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    change_type TEXT NOT NULL,
    previous_data TEXT NOT NULL DEFAULT '{}',
    new_data TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rent_reminder_events (
    id BIGSERIAL PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES rent_invoices(id) ON DELETE CASCADE,
    event_key TEXT NOT NULL,
    due_date_snapshot TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    UNIQUE(invoice_id, event_key, due_date_snapshot)
);
CREATE INDEX IF NOT EXISTS idx_rent_invoices_startup_period ON rent_invoices(startup_id, period_start, period_end);
CREATE INDEX IF NOT EXISTS idx_rent_invoices_due_status ON rent_invoices(status, due_date, period_end);
CREATE INDEX IF NOT EXISTS idx_rent_payments_startup_status ON rent_payments(startup_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rent_allocations_invoice ON rent_payment_allocations(invoice_id, id);
CREATE INDEX IF NOT EXISTS idx_rent_credit_startup ON rent_credit_ledger(startup_id, id);
CREATE INDEX IF NOT EXISTS idx_rent_reminder_due ON rent_reminder_events(due_date_snapshot, sent_at);
ALTER TABLE rent_invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE rent_payments ENABLE ROW LEVEL SECURITY;
ALTER TABLE rent_payment_allocations ENABLE ROW LEVEL SECURITY;
ALTER TABLE rent_credit_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE rent_invoice_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE rent_reminder_events ENABLE ROW LEVEL SECURITY;
"""


def ensure_rent_management_schema(db) -> None:
    """Create the startup rent schedule, payment, allocation and reminder ledger."""
    db.executescript(POSTGRES_RENT_TABLES if DATABASE_URL else SQLITE_RENT_TABLES)


def ensure_performance_indexes(db) -> None:
    """Create additive indexes used by the busiest dashboard and list queries."""
    statements = (
        "CREATE INDEX IF NOT EXISTS idx_attendance_work_date ON attendance(work_date, check_in)",
        "CREATE INDEX IF NOT EXISTS idx_reports_work_date ON reports(work_date)",
        "CREATE INDEX IF NOT EXISTS idx_reports_submitted_at ON reports(submitted_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_tasks_status_due_date ON tasks(status, due_date)",
        "CREATE INDEX IF NOT EXISTS idx_meetings_status_date ON meetings(status, meeting_date, start_time)",
        "CREATE INDEX IF NOT EXISTS idx_startups_status ON startups(status)",
        "CREATE INDEX IF NOT EXISTS idx_startup_milestones_due_status ON startup_milestones(due_date, status)",
    )
    for statement in statements:
        db.execute(statement)


def _base32_secret(length: int = 20) -> str:
    return base64.b32encode(secrets.token_bytes(length)).decode("ascii").rstrip("=")


def _totp_fernet() -> Fernet:
    # Derive a dedicated Fernet key from SECRET_KEY; keep SECRET_KEY stable across deployments/backups.
    material = hashlib.sha256((app.config["SECRET_KEY"] + ":officeflow-totp-v1").encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(material))


def encrypt_totp_secret(secret: str) -> str:
    return "enc:" + _totp_fernet().encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_totp_secret(value: str) -> str:
    if not value:
        return ""
    if not value.startswith("enc:"):
        # Allows a pending plaintext setup created by an earlier development build to be verified once.
        return value
    try:
        return _totp_fernet().decrypt(value[4:].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError):
        app.logger.error("TOTP secret could not be decrypted; keep the original SECRET_KEY unchanged.")
        return ""



STARTUP_PROFILE_TEXT_FIELDS = (
    "registered_name", "brand_name", "company_email", "company_mobile", "dpiit_recognition_number", "startinup_certificate_number",
    "business_concept", "innovation_type", "innovation_model", "funding_grants", "website_url",
    "industry_group", "sub_sector", "udyog_aadhaar_number", "nature_of_entity", "ipr_applied",
    "incorporation_number", "incorporation_date", "registered_address", "registered_state",
    "registered_city", "registered_tehsil", "pincode",
)
STARTUP_TEAM_COUNT_FIELDS = (
    ("full_time_employees", "Full-time employee count"),
    ("part_time_employees", "Part-time employee count"),
    ("freelancers", "Freelancer count"),
)
STARTUP_PROFILE_SENSITIVE_FIELDS = ("entity_pan", "gst_number", "tan_number")


def parse_startup_team_count(raw_value: str, label: str) -> int | None:
    """Accept whole-number headcounts from 0 to 100,000; blank means not supplied."""
    value = str(raw_value or "").strip()
    if not value:
        return None
    if not re.fullmatch(r"\d{1,6}", value):
        raise ValueError(f"{label} must be a whole number between 0 and 100,000.")
    count = int(value)
    if count > 100000:
        raise ValueError(f"{label} must be a whole number between 0 and 100,000.")
    return count
STARTUP_DOCUMENT_FIELDS = (
    ("startup_logo", "Startup logo"),
    ("dpiit_certificate", "DPIIT recognition certificate"),
    ("startinup_certificate", "StartInUP registration / recognition certificate"),
    ("pitch_deck", "Pitch deck"),
    ("aoa", "Articles of Association (AoA)"),
    ("moa", "Memorandum of Association (MoA)"),
    ("incorporation_certificate", "Company incorporation certificate"),
    ("entity_pan", "Company PAN card"),
    ("entity_gst", "Company GST certificate"),
    ("entity_tan", "Company TAN certificate (when applicable)"),
    ("udyog_aadhaar", "Udyog Aadhaar / Udyam certificate (when applicable)"),
    ("founder1_pan", "Founder 1 PAN card"),
    ("founder1_aadhaar", "Founder 1 Aadhaar card"),
    ("founder1_share", "Founder 1 share certificate"),
    ("founder2_pan", "Co-founder PAN card"),
    ("founder2_aadhaar", "Co-founder Aadhaar card"),
    ("founder2_share", "Co-founder share certificate"),
)


def _startup_profile_fernet() -> Fernet:
    """Encrypt personal/company identifiers at rest; keep SECRET_KEY stable."""
    material = hashlib.sha256((app.config["SECRET_KEY"] + ":startup-profile-v1").encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(material))


def encrypt_startup_identifier(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    return "enc:" + _startup_profile_fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_startup_identifier(value: str) -> str:
    if not value:
        return ""
    if not value.startswith("enc:"):
        return value
    try:
        return _startup_profile_fernet().decrypt(value[4:].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError):
        app.logger.error("Startup profile identifier could not be decrypted; preserve the original SECRET_KEY.")
        return ""


def startup_profile_required_documents(single_founder: bool, tan_number: str = "", udyog_number: str = "", startinup_certificate_number: str = "") -> set[str]:
    required = {
        "startup_logo", "dpiit_certificate", "pitch_deck", "aoa", "moa", "incorporation_certificate",
        "entity_pan", "entity_gst", "founder1_pan", "founder1_aadhaar", "founder1_share",
    }
    if not single_founder:
        required.update({"founder2_pan", "founder2_aadhaar", "founder2_share"})
    if tan_number.strip().lower() not in {"", "na", "n/a", "not applicable"}:
        required.add("entity_tan")
    if udyog_number.strip().lower() not in {"", "na", "n/a", "not applicable"}:
        required.add("udyog_aadhaar")
    if startinup_certificate_number.strip():
        required.add("startinup_certificate")
    return required


def startup_profile_missing_fields(startup, founders, documents) -> list[str]:
    """Return required fields/documents still missing before founder portal unlocks."""
    missing = []
    required = {
        "name": "Startup name", "registered_name": "Registered company name", "brand_name": "Brand name",
        "company_email": "Company email", "company_mobile": "Company mobile number",
        "dpiit_recognition_number": "DPIIT recognition number", "stage": "Startup stage", "sector": "Sector",
        "industry_group": "Industry group", "sub_sector": "Sub-sector (enter Not Applicable if none)",
        "udyog_aadhaar_number": "Udyog Aadhaar / Udyam number (enter NA if not applicable)",
        "business_concept": "Business concept", "innovation_type": "Innovation type",
        "innovation_model": "Innovation model", "funding_grants": "Funding / grants received",
        "website_url": "Website URL", "nature_of_entity": "Nature of entity", "ipr_applied": "IPR application status",
        "incorporation_number": "Company incorporation / registration number", "incorporation_date": "Incorporation date",
        "registered_address": "Registered address", "registered_state": "Registered state",
        "registered_city": "Registered city / district", "registered_tehsil": "Registered tehsil",
        "pincode": "Registered address PIN code",
    }
    for key, label in required.items():
        if not str(startup.get(key) or "").strip():
            missing.append(label)
    for key, label in STARTUP_TEAM_COUNT_FIELDS:
        if startup.get(key) is None or str(startup.get(key)).strip() == "":
            missing.append(label)
        else:
            try:
                count = int(startup.get(key))
                if count < 0 or count > 100000:
                    missing.append(label + " (enter a whole number from 0 to 100,000)")
            except (TypeError, ValueError):
                missing.append(label + " (enter a whole number from 0 to 100,000)")
    startinup_certificate_number = str(startup.get("startinup_certificate_number") or "").strip()
    has_startinup_certificate = bool(documents.get("startinup_certificate"))
    if startinup_certificate_number and not has_startinup_certificate:
        missing.append("Upload: StartInUP registration / recognition certificate")
    elif has_startinup_certificate and not startinup_certificate_number:
        missing.append("StartInUP registration certificate number")
    for key, label in (("entity_pan_encrypted", "Company PAN number"), ("gst_number_encrypted", "Company GST number"), ("tan_number_encrypted", "Company TAN number (enter NA if not applicable)")):
        if not str(startup.get(key) or "").strip():
            missing.append(label)
    if startup.get("company_email") and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", startup["company_email"]):
        missing.append("Valid company email")
    if startup.get("website_url"):
        parsed = urlparse(startup["website_url"] if "://" in startup["website_url"] else "https://" + startup["website_url"])
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            missing.append("Valid website URL")
    if startup.get("incorporation_date") and not _is_valid_iso_date(startup["incorporation_date"]):
        missing.append("Valid incorporation date")
    if startup.get("pincode") and not re.fullmatch(r"\d{6}", str(startup["pincode"])):
        missing.append("Valid 6-digit PIN code")
    entity_pan_encrypted = str(startup.get("entity_pan_encrypted") or "")
    gst_number_encrypted = str(startup.get("gst_number_encrypted") or "")
    tan_number_encrypted = str(startup.get("tan_number_encrypted") or "")
    entity_pan = decrypt_startup_identifier(entity_pan_encrypted).upper()
    gst_number = decrypt_startup_identifier(gst_number_encrypted).upper()
    tan_number = decrypt_startup_identifier(tan_number_encrypted).upper()
    if entity_pan_encrypted and not entity_pan:
        missing.append("Re-enter company PAN number (saved value cannot be decrypted)")
    elif entity_pan and not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", entity_pan):
        missing.append("Valid company PAN number")
    if gst_number_encrypted and not gst_number:
        missing.append("Re-enter company GST number (saved value cannot be decrypted)")
    elif gst_number and not re.fullmatch(r"[0-9A-Z]{15}", gst_number):
        missing.append("Valid 15-character GST number")
    if tan_number_encrypted and not tan_number:
        missing.append("Re-enter company TAN number or NA (saved value cannot be decrypted)")
    elif tan_number.lower() not in {"na", "n/a", "not applicable", ""} and not re.fullmatch(r"[A-Z]{4}[0-9]{5}[A-Z]", tan_number):
        missing.append("Valid company TAN number or NA")
    if startup.get("company_mobile") and not 10 <= len(re.sub(r"\D", "", startup["company_mobile"])) <= 15:
        missing.append("Valid company mobile number")
    if startup.get("ipr_applied") not in {"Yes", "No"}:
        missing.append("IPR application status")

    single = bool(startup.get("single_founder"))
    expected_count = 1 if single else 2
    if len(founders) < expected_count:
        missing.append("Founder / co-founder details")
    equity_total = 0.0
    for order in range(1, expected_count + 1):
        founder = next((item for item in founders if int(item.get("founder_order") or 0) == order), None)
        label = "Founder" if order == 1 else "Co-founder"
        if not founder:
            missing.append(f"{label} details")
            continue
        for field, field_label in (("full_name", "name"), ("gender", "gender"), ("mobile", "mobile number"),
                                   ("email", "email"), ("pan_encrypted", "PAN number"),
                                   ("aadhaar_encrypted", "Aadhaar number"), ("designation", "designation / role"),
                                   ("address", "address"), ("equity_percent", "equity percentage")):
            if founder.get(field) is None or str(founder.get(field) or "").strip() == "":
                missing.append(f"{label} {field_label}")
        try:
            equity_total += float(founder.get("equity_percent") or 0)
        except (TypeError, ValueError):
            pass
        if founder.get("email") and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", founder["email"]):
            missing.append(f"Valid {label.lower()} email")
        founder_pan_encrypted = str(founder.get("pan_encrypted") or "")
        founder_aadhaar_encrypted = str(founder.get("aadhaar_encrypted") or "")
        founder_pan = decrypt_startup_identifier(founder_pan_encrypted).upper()
        founder_aadhaar = re.sub(r"\s+", "", decrypt_startup_identifier(founder_aadhaar_encrypted))
        if founder_pan_encrypted and not founder_pan:
            missing.append(f"Re-enter {label.lower()} PAN number (saved value cannot be decrypted)")
        elif founder_pan and not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", founder_pan):
            missing.append(f"Valid {label.lower()} PAN number")
        if founder_aadhaar_encrypted and not founder_aadhaar:
            missing.append(f"Re-enter {label.lower()} Aadhaar number (saved value cannot be decrypted)")
        elif founder_aadhaar and not re.fullmatch(r"\d{12}", founder_aadhaar):
            missing.append(f"Valid {label.lower()} 12-digit Aadhaar number")
        if founder.get("mobile") and not 10 <= len(re.sub(r"\D", "", founder["mobile"])) <= 15:
            missing.append(f"Valid {label.lower()} mobile number")
        try:
            equity = float(founder.get("equity_percent") or 0)
            if not 0 <= equity <= 100:
                missing.append(f"{label} equity must be between 0 and 100")
        except (TypeError, ValueError):
            missing.append(f"Valid {label.lower()} equity percentage")
    if expected_count == 1 and equity_total and abs(equity_total - 100.0) > 0.01:
        missing.append("Founder equity must equal 100% for a single-founder startup")
    elif expected_count == 2 and len(founders) >= 2 and abs(equity_total - 100.0) > 0.01:
        missing.append("Founder and co-founder equity must total 100%")

    for doc_type in startup_profile_required_documents(single, decrypt_startup_identifier(startup.get("tan_number_encrypted", "")), startup.get("udyog_aadhaar_number", ""), startinup_certificate_number):
        if doc_type not in documents:
            label = dict(STARTUP_DOCUMENT_FIELDS).get(doc_type, doc_type.replace("_", " ").title())
            missing.append(f"Upload: {label}")
    return list(dict.fromkeys(missing))


def store_startup_profile_document(file_storage, startup_id: int, document_type: str) -> tuple[str, str, str]:
    original = secure_filename(file_storage.filename or "")
    if not original or not allowed_file(original):
        raise ValueError("Use a supported PDF, Office document, image, text, CSV or ZIP file.")
    content = file_storage.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise ValueError("The selected document is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Startup profile documents must be 10 MB or smaller.")
    suffix = Path(original).suffix.lower()
    stored = f"startup-{startup_id}-{document_type}-{uuid.uuid4().hex}{suffix}"
    content_type = file_storage.mimetype or mimetypes.guess_type(original)[0] or "application/octet-stream"
    if DATABASE_URL:
        key = f"startup_documents/{startup_id}/{stored}"
        storage_upload(key, content, content_type)
    else:
        key = stored
        (UPLOAD_DIR / stored).write_bytes(content)
    return original, key, content_type


def load_startup_profile_form_data(db, startup_id: int):
    startup_row = db.execute("SELECT * FROM startups WHERE id=?", (startup_id,)).fetchone()
    if not startup_row:
        return None, [{"founder_order": 1}, {"founder_order": 2}], {}
    startup = dict(startup_row)
    # Do not render full PAN/GST/TAN values back to the browser. Blank inputs mean
    # "keep the encrypted value already saved"; the completion validator decrypts
    # server-side only when it needs to validate format or applicability.
    for source, target in (("entity_pan_encrypted", "entity_pan"), ("gst_number_encrypted", "gst_number"), ("tan_number_encrypted", "tan_number")):
        startup[target] = ""
        startup[f"has_{target}"] = bool(decrypt_startup_identifier(startup.get(source, "")))
    rows = db.execute("SELECT * FROM startup_founders WHERE startup_id=? ORDER BY founder_order", (startup_id,)).fetchall()
    by_order = {int(row["founder_order"]): dict(row) for row in rows}
    founders = []
    for order in (1, 2):
        founder = by_order.get(order, {"founder_order": order})
        # Sensitive founder identifiers are never prefilled into the page.
        # Existing encrypted values are preserved unless a new value is submitted.
        founder["pan_number"] = ""
        founder["aadhaar_number"] = ""
        founder["has_pan_number"] = bool(decrypt_startup_identifier(founder.get("pan_encrypted", "")))
        founder["has_aadhaar_number"] = bool(decrypt_startup_identifier(founder.get("aadhaar_encrypted", "")))
        founders.append(founder)
    docs = {row["document_type"]: dict(row) for row in db.execute(
        "SELECT * FROM startup_documents WHERE startup_id=? ORDER BY document_type", (startup_id,)
    ).fetchall()}
    return startup, founders, docs


def save_startup_profile(db, startup_id: int, actor_id: int, actor_role: str, founder_required: bool) -> list[str]:
    """Save submitted company/founder data and private files; return outstanding items."""
    startup_row = db.execute("SELECT * FROM startups WHERE id=?", (startup_id,)).fetchone()
    if not startup_row:
        abort(404)
    current = dict(startup_row)
    updates = {}
    # Validate headcounts before writing any profile data. Admin/Executive blank
    # values mean "not supplied" and preserve the existing count; founders must
    # explicitly report all three categories (zero is a valid answer).
    for field, label in STARTUP_TEAM_COUNT_FIELDS:
        raw_count = request.form.get(field, "").strip()
        if raw_count:
            updates[field] = parse_startup_team_count(raw_count, label)
        elif founder_required:
            updates[field] = None
    for field in STARTUP_PROFILE_TEXT_FIELDS:
        value = request.form.get(field, "").strip()[:8000]
        if founder_required or value:
            updates[field] = value
    # Admin/Executive blank fields mean "not supplied" and must not erase founder-entered information.
    for field in STARTUP_PROFILE_SENSITIVE_FIELDS:
        value = request.form.get(field, "").strip()
        target = {"entity_pan": "entity_pan_encrypted", "gst_number": "gst_number_encrypted", "tan_number": "tan_number_encrypted"}[field]
        if value:
            updates[target] = encrypt_startup_identifier(value)
        elif founder_required:
            updates[target] = current.get(target, "")
    if founder_required or request.form.get("name", "").strip():
        updates["name"] = request.form.get("name", current.get("name", "")).strip()[:160]
    if founder_required or request.form.get("stage", "").strip():
        updates["stage"] = request.form.get("stage", current.get("stage", "")).strip()[:80]
    if founder_required or request.form.get("sector", "").strip():
        updates["sector"] = request.form.get("sector", current.get("sector", "")).strip()[:160]
    if founder_required or request.form.get("summary", "").strip():
        updates["summary"] = request.form.get("business_concept", request.form.get("summary", "")).strip()[:8000]
    if founder_required or "single_founder" in request.form:
        updates["single_founder"] = 1 if "1" in request.form.getlist("single_founder") else 0
    if updates:
        assignments = ", ".join(f"{key}=?" for key in updates)
        db.execute(f"UPDATE startups SET {assignments} WHERE id=?", tuple(updates.values()) + (startup_id,))

    single = bool(updates.get("single_founder", current.get("single_founder", 0)))
    for order in (1, 2):
        if order == 2 and single:
            continue
        prefix = f"founder{order}_"
        fields = {
            "full_name": request.form.get(prefix + "full_name", "").strip()[:160],
            "gender": request.form.get(prefix + "gender", "").strip()[:40],
            "mobile": request.form.get(prefix + "mobile", "").strip()[:40],
            "email": request.form.get(prefix + "email", "").strip().lower()[:254],
            "designation": request.form.get(prefix + "designation", "").strip()[:120],
            "address": request.form.get(prefix + "address", "").strip()[:1000],
        }
        pan = request.form.get(prefix + "pan_number", "").strip().upper()
        aadhaar = re.sub(r"\s+", "", request.form.get(prefix + "aadhaar_number", ""))
        if pan:
            fields["pan_encrypted"] = encrypt_startup_identifier(pan)
        if aadhaar:
            fields["aadhaar_encrypted"] = encrypt_startup_identifier(aadhaar)
        equity_raw = request.form.get(prefix + "equity_percent", "").strip()
        try:
            fields["equity_percent"] = float(equity_raw) if equity_raw else None
        except ValueError:
            fields["equity_percent"] = None
        existing = db.execute("SELECT * FROM startup_founders WHERE startup_id=? AND founder_order=?", (startup_id, order)).fetchone()
        if founder_required or any(value not in ("", None) for key, value in fields.items() if key != "equity_percent") or fields["equity_percent"] is not None:
            if existing and not founder_required:
                old = dict(existing)
                for key in ("full_name", "gender", "mobile", "email", "designation", "address"):
                    if not fields[key]:
                        fields[key] = old.get(key, "")
                for key in ("pan_encrypted", "aadhaar_encrypted"):
                    if key not in fields:
                        fields[key] = old.get(key, "")
                if fields["equity_percent"] is None:
                    fields["equity_percent"] = old.get("equity_percent")
            fields.setdefault("pan_encrypted", dict(existing).get("pan_encrypted", "") if existing else "")
            fields.setdefault("aadhaar_encrypted", dict(existing).get("aadhaar_encrypted", "") if existing else "")
            now = now_text()
            db.execute("""INSERT INTO startup_founders
                (startup_id, founder_order, full_name, gender, mobile, email, pan_encrypted, aadhaar_encrypted,
                 designation, address, equity_percent, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (startup_id, founder_order) DO UPDATE SET
                 full_name=excluded.full_name, gender=excluded.gender, mobile=excluded.mobile, email=excluded.email,
                 pan_encrypted=excluded.pan_encrypted, aadhaar_encrypted=excluded.aadhaar_encrypted,
                 designation=excluded.designation, address=excluded.address, equity_percent=excluded.equity_percent,
                 updated_at=excluded.updated_at""",
                (startup_id, order, fields["full_name"], fields["gender"], fields["mobile"], fields["email"],
                 fields["pan_encrypted"], fields["aadhaar_encrypted"], fields["designation"], fields["address"],
                 fields["equity_percent"], now, now))

    # A founder's account is shared by both co-founders; retain one portal login for this startup.
    first_name = request.form.get("founder1_full_name", "").strip()
    first_email = request.form.get("founder1_email", "").strip().lower()
    if first_name or first_email:
        db.execute("UPDATE startups SET founder_name=?, founder_email=? WHERE id=?",
                   (first_name or current.get("founder_name", ""), first_email or current.get("founder_email", ""), startup_id))

    for document_type, _label in STARTUP_DOCUMENT_FIELDS:
        upload = request.files.get(document_type)
        if not upload or not upload.filename:
            continue
        if document_type.startswith("founder2_") and single:
            continue
        upload_name, stored_name, content_type = store_startup_profile_document(upload, startup_id, document_type)
        db.execute("""INSERT INTO startup_documents
            (startup_id, document_type, upload_name, stored_name, content_type, uploaded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (startup_id, document_type) DO UPDATE SET
             upload_name=excluded.upload_name, stored_name=excluded.stored_name,
             content_type=excluded.content_type, uploaded_by=excluded.uploaded_by, created_at=excluded.created_at""",
            (startup_id, document_type, upload_name, stored_name, content_type, actor_id, now_text()))

    startup, founders, docs = load_startup_profile_form_data(db, startup_id)
    missing = startup_profile_missing_fields(startup, founders, docs)
    if missing:
        # Never leave a profile marked complete when any required field/document
        # becomes invalid, regardless of whether the change came from a Founder,
        # Admin or Executive.
        db.execute("UPDATE startups SET profile_completed_at=NULL WHERE id=?", (startup_id,))
    elif founder_required:
        db.execute("UPDATE startups SET profile_completed_at=COALESCE(profile_completed_at, ?) WHERE id=?", (now_text(), startup_id))
    return missing

def totp_uri(secret: str, username: str) -> str:
    label = quote(f"NFED:{username}")
    issuer = quote("NFED")
    return f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&digits=6&period=30"


def consume_rate_limit(bucket_key: str, maximum: int, window_seconds: int, block_seconds: int) -> bool:
    """Persistent, database-backed rate limit shared between app workers."""
    current = time.time()
    with db_session() as db:
        row = db.execute("SELECT * FROM login_limits WHERE bucket_key=?", (bucket_key,)).fetchone()
        if row and float(row["blocked_until"] or 0) > current:
            return False
        if not row or current - float(row["window_started"]) > window_seconds:
            attempts = 1
            window_started = current
        else:
            attempts = int(row["attempts"]) + 1
            window_started = float(row["window_started"])
        blocked_until = current + block_seconds if attempts > maximum else 0
        if row:
            db.execute("UPDATE login_limits SET window_started=?, attempts=?, blocked_until=? WHERE bucket_key=?",
                       (window_started, attempts, blocked_until, bucket_key))
        else:
            db.execute("INSERT INTO login_limits (bucket_key, window_started, attempts, blocked_until) VALUES (?, ?, ?, ?)",
                       (bucket_key, window_started, attempts, blocked_until))
        return attempts <= maximum


def clear_rate_limit(bucket_key: str) -> None:
    with db_session() as db:
        db.execute("DELETE FROM login_limits WHERE bucket_key=?", (bucket_key,))


def insert_audit(db, action: str, entity_type: str = "", entity_id: object = "", details: dict | None = None,
                 actor_id: int | None = None, actor_role: str | None = None) -> None:
    """Insert an audit event using the caller's open transaction."""
    try:
        current_user = getattr(g, "user", None)
        resolved_id = actor_id if actor_id is not None else (current_user["id"] if current_user else None)
        resolved_role = actor_role or (current_user["role"] if current_user else "system")
        safe_details = json.dumps(details or {}, ensure_ascii=False)[:2000]
        remote_ip = (request.remote_addr or "")[:64] if request else ""
        db.execute(
            "INSERT INTO audit_logs (actor_user_id, actor_role, action, entity_type, entity_id, details, ip_address, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (resolved_id, resolved_role, action[:100], entity_type[:80], str(entity_id)[:100], safe_details, remote_ip, now_text()),
        )
    except Exception:
        app.logger.exception("Could not insert audit event: %s", action)
        raise


def insert_notification(db, user_id: int, title: str, message: str = "", link: str = "") -> None:
    """Create an in-app notification without sending notification emails."""
    db.execute(
        "INSERT INTO user_notifications (user_id, title, message, link, is_read, created_at) VALUES (?, ?, ?, ?, 0, ?)",
        (user_id, title[:160], message[:1000], link[:500], now_text()),
    )


def write_audit(action: str, entity_type: str = "", entity_id: object = "", details: dict | None = None,
                actor_id: int | None = None, actor_role: str | None = None) -> None:
    """Write a privacy-conscious audit event in its own transaction."""
    try:
        with db_session() as db:
            insert_audit(db, action, entity_type, entity_id, details, actor_id, actor_role)
    except Exception:
        app.logger.exception("Could not write audit event: %s", action)


def smtp_configured() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_FROM"))


def configured_public_base_url() -> str:
    """Return the trusted HTTPS portal origin used in outbound messages.

    Production email links must use OFFICEFLOW_BASE_URL rather than a Host header
    supplied by the password-reset requester. Local development may use request.url_root.
    """
    raw = os.environ.get("OFFICEFLOW_BASE_URL", "").strip().rstrip("/")
    if not raw:
        return ""
    parsed = urlparse(raw)
    if (parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("OFFICEFLOW_BASE_URL must be an HTTPS origin, such as https://officeflow.example.com")
    return raw


def password_reset_public_base_url() -> str:
    """Return a trusted base for reset links, or empty when cloud config is incomplete."""
    configured = configured_public_base_url()
    if configured:
        return configured
    if DATABASE_URL or os.environ.get("RENDER"):
        return ""
    # Local-only development: do not use request headers for public/cloud reset links.
    return request.url_root.rstrip("/")


def send_email(to_address: str, subject: str, body: str) -> bool:
    """Optional SMTP delivery. App workflows continue if SMTP isn't configured."""
    if not smtp_configured() or not to_address:
        return False
    message = EmailMessage()
    message["Subject"] = subject[:180]
    message["From"] = os.environ["SMTP_FROM"]
    message["To"] = to_address
    message.set_content(body)
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    timeout = int(os.environ.get("SMTP_TIMEOUT_SECONDS", "12"))
    with smtplib.SMTP(host, port, timeout=timeout) as server:
        server.ehlo()
        if os.environ.get("SMTP_USE_TLS", "true").lower() in {"1", "true", "yes", "on"}:
            server.starttls()
            server.ehlo()
        if os.environ.get("SMTP_USER"):
            server.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        server.send_message(message)
    return True


def notify_user(user_id: int, title: str, message: str = "", link: str = "") -> None:
    """Persist a notification; optional email is queued for the scheduled dispatcher."""
    try:
        with db_session() as db:
            user = db.execute("SELECT id FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
            if user:
                insert_notification(db, user_id, title, message, link)
    except Exception:
        app.logger.exception("Could not create notification for user %s", user_id)


def notify_roles(roles: set[str], title: str, message: str, link: str = "") -> None:
    with db_session() as db:
        placeholders = ",".join("?" for _ in roles)
        recipients = db.execute(f"SELECT id FROM users WHERE active=1 AND role IN ({placeholders})", tuple(roles)).fetchall()
    for recipient in recipients:
        notify_user(recipient["id"], title, message, link)


def init_db() -> None:
    if not DATABASE_URL:
        _backup_before_sqlite_meeting_migration()
    with db_session() as db:
        db.executescript(POSTGRES_SCHEMA if DATABASE_URL else SQLITE_SCHEMA)
        ensure_meeting_schema(db)
        ensure_task_manual_assignee_schema(db)
        ensure_office_schema(db)
        if DATABASE_URL:
            ensure_postgres_founder_schema(db)
            ensure_user_profile_schema(db)
        ensure_startup_collaboration_schema(db)
        ensure_startup_profile_schema(db)
        ensure_intern_profile_schema(db)
        ensure_inventory_schema(db)
        ensure_inventory_procurement_schema(db)
        ensure_extended_schema(db)
        ensure_rent_management_schema(db)
        ensure_performance_indexes(db)
    if not DATABASE_URL:
        # SQLite cannot alter a role CHECK constraint in place; this rebuild preserves IDs and links.
        ensure_sqlite_founder_schema(DB_PATH)
        with db_session() as db:
            ensure_user_profile_schema(db)


# Initialise schema on traditional long-running hosts. On Vercel, run the
# schema/index upgrade once before deployment, then set OFFICEFLOW_SKIP_DB_INIT=true
# so each serverless instance does not repeat DDL during cold start.
if os.environ.get("OFFICEFLOW_SKIP_DB_INIT", "").strip().lower() not in {"1", "true", "yes", "on"}:
    init_db()
elif not DATABASE_URL:
    raise RuntimeError("OFFICEFLOW_SKIP_DB_INIT requires a configured DATABASE_URL.")


def supabase_configured() -> bool:
    return bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SERVICE_ROLE_KEY"))


@lru_cache(maxsize=1)
def storage_client():
    if not supabase_configured():
        return None
    from supabase import create_client
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])


def storage_upload(path: str, content: bytes, content_type: str) -> None:
    if not supabase_configured():
        raise RuntimeError("Cloud file storage is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
    storage_client().storage.from_(STORAGE_BUCKET).upload(
        path=path,
        file=content,
        file_options={"content-type": content_type or "application/octet-stream", "upsert": "true"},
    )


def storage_download(path: str) -> bytes:
    if not DATABASE_URL:
        local_path = UPLOAD_DIR / Path(path).name
        if not local_path.exists():
            raise FileNotFoundError(path)
        return local_path.read_bytes()
    if not supabase_configured():
        raise RuntimeError("Cloud file storage is not configured.")
    return storage_client().storage.from_(STORAGE_BUCKET).download(path)


def storage_delete(path: str) -> None:
    if not DATABASE_URL:
        local_path = UPLOAD_DIR / Path(path).name
        if local_path.exists():
            local_path.unlink()
        return
    if not supabase_configured():
        raise RuntimeError("Cloud file storage is not configured.")
    storage_client().storage.from_(STORAGE_BUCKET).remove([path])


STAFF_IDENTITY_DOCUMENT_MAX_BYTES = 3 * 1024 * 1024
STAFF_IDENTITY_DOCUMENT_TYPES = {
    ".pdf": ("application/pdf", lambda data: data.startswith(b"%PDF-")),
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".png": ("image/png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
}


def _staff_identity_fernet() -> Fernet:
    """Use a purpose-specific key derived from SECRET_KEY to encrypt identity files."""
    material = hashlib.sha256((app.config["SECRET_KEY"] + ":staff-identity-document-v1").encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(material))


def store_staff_identity_document(file_storage, user_id: int) -> tuple[str, str, str]:
    """Validate, encrypt and store a staff Aadhaar document in private storage."""
    original = secure_filename(file_storage.filename or "")
    suffix = Path(original).suffix.lower()
    if not original or suffix not in STAFF_IDENTITY_DOCUMENT_TYPES:
        raise ValueError("Upload a PDF, JPG, JPEG or PNG Aadhaar document.")
    content = file_storage.read(STAFF_IDENTITY_DOCUMENT_MAX_BYTES + 1)
    if not content:
        raise ValueError("The selected Aadhaar document is empty.")
    if len(content) > STAFF_IDENTITY_DOCUMENT_MAX_BYTES:
        raise ValueError("Aadhaar documents must be 3 MB or smaller.")
    content_type, signature_check = STAFF_IDENTITY_DOCUMENT_TYPES[suffix]
    if not signature_check(content):
        raise ValueError("The selected file does not match its PDF, JPG or PNG extension.")
    encrypted_content = _staff_identity_fernet().encrypt(content)
    storage_key = f"staff_identity/{int(user_id)}/{uuid.uuid4().hex}.enc"
    if DATABASE_URL:
        storage_upload(storage_key, encrypted_content, "application/octet-stream")
    else:
        (UPLOAD_DIR / Path(storage_key).name).write_bytes(encrypted_content)
    # Do not retain the original filename; it may contain personal information.
    return storage_key, content_type, suffix


PROFILE_PHOTO_MAX_BYTES = 2 * 1024 * 1024
PROFILE_PHOTO_TYPES = {
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".png": ("image/png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    ".webp": ("image/webp", lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"),
}

INVENTORY_ITEM_IMAGE_MAX_BYTES = 3 * 1024 * 1024
INVENTORY_ITEM_IMAGE_TYPES = {
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".png": ("image/png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    ".webp": ("image/webp", lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"),
}


def store_inventory_item_image(file_storage, item_id: int) -> tuple[str, str, str]:
    """Validate, compress and store a WebP full image plus a small catalogue thumbnail."""
    original = secure_filename(file_storage.filename or "")
    suffix = Path(original).suffix.lower()
    if suffix not in INVENTORY_ITEM_IMAGE_TYPES:
        raise ValueError("Item images must be JPG, PNG or WEBP files.")
    raw = file_storage.read(INVENTORY_ITEM_IMAGE_MAX_BYTES + 1)
    if not raw:
        raise ValueError("Choose an item image first.")
    if len(raw) > INVENTORY_ITEM_IMAGE_MAX_BYTES:
        raise ValueError("Item images must be 3 MB or smaller.")
    _, signature_check = INVENTORY_ITEM_IMAGE_TYPES[suffix]
    if not signature_check(raw):
        raise ValueError("The selected file does not match its image type. Choose a valid JPG, PNG or WEBP image.")
    try:
        from PIL import Image, ImageOps
        source = Image.open(BytesIO(raw))
        source = ImageOps.exif_transpose(source)
        source.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        if source.mode not in ("RGB", "RGBA"):
            source = source.convert("RGBA" if "transparency" in source.info else "RGB")
        full_buffer = BytesIO()
        source.save(full_buffer, format="WEBP", quality=82, method=6)
        thumb = source.copy()
        thumb.thumbnail((320, 320), Image.Resampling.LANCZOS)
        thumb_buffer = BytesIO()
        thumb.save(thumb_buffer, format="WEBP", quality=72, method=5)
    except Exception as exc:
        raise ValueError("This image could not be processed. Please upload a valid JPG, PNG or WEBP file.") from exc

    stored_name = f"inventory-item-{int(item_id)}-{uuid.uuid4().hex}.webp"
    if DATABASE_URL:
        stored_path = f"inventory_items/{int(item_id)}/{stored_name}"
        storage_upload(stored_path, full_buffer.getvalue(), "image/webp")
        storage_upload(inventory_item_thumbnail_path(stored_path), thumb_buffer.getvalue(), "image/webp")
    else:
        stored_path = stored_name
        (UPLOAD_DIR / stored_name).write_bytes(full_buffer.getvalue())
        (UPLOAD_DIR / Path(inventory_item_thumbnail_path(stored_path)).name).write_bytes(thumb_buffer.getvalue())
    return stored_path, original[:180], "image/webp"


def inventory_item_thumbnail_path(image_path: str) -> str:
    return f"{image_path.rsplit('.', 1)[0]}_thumb.webp"


def delete_inventory_item_images(image_path: str) -> None:
    if not image_path:
        return
    for path in (image_path, inventory_item_thumbnail_path(image_path)):
        try:
            storage_delete(path)
        except FileNotFoundError:
            pass


def store_profile_photo(file_storage, user_id: int) -> tuple[str, str]:
    """Validate and store a small raster profile photo in local or Supabase storage."""
    original = secure_filename(file_storage.filename or "")
    suffix = Path(original).suffix.lower()
    if suffix not in PROFILE_PHOTO_TYPES:
        raise ValueError("Profile photos must be JPG, PNG or WEBP images.")
    content = file_storage.read(PROFILE_PHOTO_MAX_BYTES + 1)
    if not content:
        raise ValueError("Choose a profile photo first.")
    if len(content) > PROFILE_PHOTO_MAX_BYTES:
        raise ValueError("Profile photos must be 2 MB or smaller.")
    content_type, signature_check = PROFILE_PHOTO_TYPES[suffix]
    if not signature_check(content):
        raise ValueError("The selected file does not match its image type. Choose a valid JPG, PNG or WEBP image.")
    filename = f"profile-{user_id}-{uuid.uuid4().hex}{suffix}"
    if DATABASE_URL:
        key = f"profiles/{filename}"
        storage_upload(key, content, content_type)
    else:
        key = filename
        (UPLOAD_DIR / filename).write_bytes(content)
    return key, content_type


def store_report_upload(file_storage) -> tuple[str, str]:
    original = secure_filename(file_storage.filename or "")
    suffix = Path(original).suffix.lower()
    stored = f"{uuid.uuid4().hex}{suffix}"
    content = file_storage.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("The attachment is larger than 10 MB.")
    if DATABASE_URL:
        key = f"reports/{stored}"
        storage_upload(key, content, file_storage.mimetype or "application/octet-stream")
        return original, key
    (UPLOAD_DIR / stored).write_bytes(content)
    return original, stored


def leave_duration_days(start_date: str, end_date: str, day_part: str = "Full day",
                       clip_start: str | None = None, clip_end: str | None = None) -> float:
    """Return inclusive calendar days, optionally clipped to a reporting period."""
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if clip_start:
        start = max(start, date.fromisoformat(clip_start))
    if clip_end:
        end = min(end, date.fromisoformat(clip_end))
    if end < start:
        return 0.0
    if day_part != "Full day":
        return 0.5 if start == end else 0.0
    return float((end - start).days + 1)


def store_leave_upload(file_storage, requester_id: int) -> tuple[str, str, str]:
    """Store an optional leave attachment using the configured local/cloud storage."""
    original = secure_filename(file_storage.filename or "")
    if not original or not allowed_file(original):
        raise ValueError("Choose a supported PDF, Office document, image, text, CSV or ZIP file.")
    content = file_storage.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise ValueError("The selected attachment is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Leave attachments must be 10 MB or smaller.")
    suffix = Path(original).suffix.lower()
    stored = f"leave-{requester_id}-{uuid.uuid4().hex}{suffix}"
    content_type = file_storage.mimetype or mimetypes.guess_type(original)[0] or "application/octet-stream"
    if DATABASE_URL:
        key = f"leave_requests/{requester_id}/{stored}"
        storage_upload(key, content, content_type)
    else:
        key = stored
        (UPLOAD_DIR / stored).write_bytes(content)
    return original, key, content_type


def store_meeting_upload(file_storage, meeting_id: int) -> tuple[str, str]:
    original = secure_filename(file_storage.filename or "")
    if not original or not allowed_file(original):
        raise ValueError("This file type is not allowed.")
    suffix = Path(original).suffix.lower()
    stored = f"{uuid.uuid4().hex}{suffix}"
    content = file_storage.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Meeting attachments must be 10 MB or smaller.")
    if DATABASE_URL:
        key = f"meetings/{meeting_id}/{stored}"
        storage_upload(key, content, file_storage.mimetype or "application/octet-stream")
        return original, key
    (UPLOAD_DIR / stored).write_bytes(content)
    return original, stored


def parse_external_emails(raw: str) -> list[str]:
    values = re.split(r"[,;\n\r]+", raw or "")
    emails = []
    for item in values:
        email = item.strip().lower()
        if not email:
            continue
        if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise ValueError(f"Invalid external attendee email: {email}")
        if email not in emails:
            emails.append(email)
    return emails


def meeting_duration_label(meeting) -> str:
    try:
        start = datetime.strptime(f"{meeting['meeting_date']} {meeting['start_time']}", "%Y-%m-%d %H:%M")
        end = datetime.strptime(f"{meeting['meeting_date']} {meeting['end_time']}", "%Y-%m-%d %H:%M")
        minutes = max(0, int((end - start).total_seconds() // 60))
        hours, remainder = divmod(minutes, 60)
        return f"{hours}h {remainder}m" if hours else f"{remainder}m"
    except (TypeError, ValueError):
        return "—"


def get_meeting(db, meeting_id: int):
    return db.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone()


def is_meeting_attendee(db, meeting_id: int, user_id: int) -> bool:
    return db.execute(
        "SELECT id FROM meeting_attendees WHERE meeting_id=? AND user_id=?",
        (meeting_id, user_id),
    ).fetchone() is not None


def can_view_meeting(db, meeting, user) -> bool:
    if user["role"] == "founder":
        return bool(meeting["is_startup"] and meeting["startup_id"] == user["startup_id"])
    if not meeting["is_startup"]:
        return user["role"] in {"admin", "intern", "executive", "mentor"}
    if user["role"] == "admin" or meeting["created_by"] == user["id"]:
        return True
    return is_meeting_attendee(db, meeting["id"], user["id"])


def can_view_sensitive_meeting(meeting, user) -> bool:
    return user["role"] == "admin" or meeting["created_by"] == user["id"]


def can_manage_meeting(meeting, user) -> bool:
    if meeting["is_startup"]:
        return user["role"] == "admin" or meeting["created_by"] == user["id"]
    return user["role"] == "admin"


def add_internal_attendees(db, meeting_id: int, user_ids: list[str], organizer_id: int) -> None:
    clean_ids = {organizer_id}
    for value in user_ids:
        try:
            clean_ids.add(int(value))
        except (TypeError, ValueError):
            raise ValueError("One of the selected internal attendees is invalid.")
    for user_id in clean_ids:
        user = db.execute("SELECT id, role FROM users WHERE id=? AND active=1 AND role IN ('admin','intern','executive','mentor')", (user_id,)).fetchone()
        if not user:
            raise ValueError("An internal attendee is inactive, is not an internal user, or no longer exists.")
        role = {"admin": "Admin", "intern": "Intern", "executive": "Executive", "mentor": "Mentor"}[user["role"]]
        db.execute(
            "INSERT INTO meeting_attendees (meeting_id, user_id, email, role) VALUES (?, ?, NULL, ?) ON CONFLICT DO NOTHING",
            (meeting_id, user_id, role),
        )


def add_external_attendees(db, meeting_id: int, emails: list[str]) -> None:
    for email in emails:
        db.execute(
            "INSERT INTO meeting_attendees (meeting_id, user_id, email, role) VALUES (?, NULL, ?, 'External') ON CONFLICT DO NOTHING",
            (meeting_id, email),
        )


def meeting_form_users(db):
    return db.execute("SELECT id, full_name, role FROM users WHERE active=1 AND role IN ('admin','intern','executive','mentor') ORDER BY full_name").fetchall()


def meeting_form_data() -> dict:
    return {
        key: request.form.get(key, "").strip()
        for key in ("title", "meeting_date", "start_time", "end_time", "location", "agenda", "investor", "pitch_deck_link")
    } | {
        "is_startup": request.form.get("meeting_type", "INTERNAL").upper() == "STARTUP",
        "nda_required": request.form.get("nda_required") == "on",
        "attendee_user_ids": request.form.getlist("attendee_user_ids"),
        "external_emails": request.form.get("external_emails", "").strip(),
        "startup_id": request.form.get("startup_id", "").strip(),
        "meeting_request_id": request.form.get("meeting_request_id", "").strip(),
    }


def validate_meeting_times(data: dict) -> None:
    try:
        datetime.strptime(data["meeting_date"], "%Y-%m-%d")
        start = datetime.strptime(data["start_time"], "%H:%M")
        end = datetime.strptime(data["end_time"], "%H:%M")
    except (TypeError, ValueError):
        raise ValueError("Enter a valid meeting date, start time and end time.")
    if end <= start:
        raise ValueError("End time must be later than start time on the selected date.")


def meeting_people(db, meeting_id: int):
    return db.execute(
        "SELECT ma.id, ma.user_id, ma.email, ma.role, u.full_name, u.profile_photo "
        "FROM meeting_attendees ma LEFT JOIN users u ON u.id=ma.user_id "
        "WHERE ma.meeting_id=? ORDER BY CASE WHEN ma.user_id IS NULL THEN 1 ELSE 0 END, u.full_name, ma.email",
        (meeting_id,),
    ).fetchall()


def meeting_task_rows(db, meeting_id: int):
    return db.execute(
        "SELECT t.*, COALESCE(NULLIF(t.manual_assignee_name,''), u.full_name) AS assignee_name "
        "FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id "
        "WHERE t.meeting_id=? ORDER BY CASE WHEN t.status='Completed' THEN 1 ELSE 0 END, t.due_date, t.id",
        (meeting_id,),
    ).fetchall()


def store_meeting_attachments(db, meeting_id: int) -> None:
    for item in request.files.getlist("attachments"):
        if not item or not item.filename:
            continue
        if not allowed_file(item.filename):
            raise ValueError(f"Unsupported attachment type: {item.filename}")
        upload_name, stored_name = store_meeting_upload(item, meeting_id)
        db.execute(
            "INSERT INTO meeting_attachments (meeting_id, upload_name, stored_name, created_at) VALUES (?, ?, ?, ?)",
            (meeting_id, upload_name, stored_name, now_text()),
        )



def store_procurement_upload(file_storage, folder: str) -> tuple[str, str, str]:
    """Validate and persist a private procurement document in Supabase or local uploads."""
    original = secure_filename(file_storage.filename or "")
    if not original or not allowed_file(original):
        raise ValueError("Use a supported PDF, Office document, image, text, CSV or ZIP file.")
    content = file_storage.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise ValueError("The selected attachment is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Procurement attachments must be 10 MB or smaller.")
    suffix = Path(original).suffix.lower()
    stored_name = f"procurement-{uuid.uuid4().hex}{suffix}"
    content_type = file_storage.mimetype or mimetypes.guess_type(original)[0] or "application/octet-stream"
    if DATABASE_URL:
        stored_path = f"inventory_procurement/{folder}/{stored_name}"
        storage_upload(stored_path, content, content_type)
    else:
        stored_path = stored_name
        (UPLOAD_DIR / stored_name).write_bytes(content)
    return original, stored_path, content_type


def procurement_financial_year(value: str | None = None) -> str:
    try:
        selected = date.fromisoformat(value) if value else now_dt().date()
    except ValueError:
        selected = now_dt().date()
    start_year = selected.year if selected.month >= 4 else selected.year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def procurement_number(kind: str, year: str, record_id: int) -> str:
    prefix = {"office_order": "OO", "purchase_order": "PO", "goods_receipt": "GRN"}[kind]
    return f"NFED/{prefix}/{year}/{int(record_id):05d}"


def procurement_money(value) -> Decimal:
    try:
        amount = Decimal(str(value or "0").strip())
    except (InvalidOperation, ValueError):
        raise ValueError("Enter valid numeric amounts for the Purchase Order.")
    if not amount.is_finite() or amount < 0 or amount > Decimal("1000000000"):
        raise ValueError("Amounts must be between 0 and 1,000,000,000.")
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def procurement_valid_date(value: str, label: str, allow_blank: bool = False) -> str:
    value = (value or "").strip()
    if not value and allow_blank:
        return ""
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"Enter a valid {label}.")
    return value


def ics_escape(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\r\n", r"\n").replace("\n", r"\n")


def ics_fold(line: str) -> str:
    parts = []
    current = ""
    current_bytes = 0
    for char in line:
        char_bytes = len(char.encode("utf-8"))
        if current_bytes + char_bytes > 72:
            parts.append(current)
            current = " "
            current_bytes = 1
        current += char
        current_bytes += char_bytes
    parts.append(current)
    return "\r\n".join(parts)


def setup_needed() -> bool:
    with db_session() as db:
        return db.execute("SELECT COUNT(*) AS n FROM users WHERE role='admin'").fetchone()["n"] == 0


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def generate_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = generate_csrf_token


@app.before_request
def enforce_https_when_configured():
    if not (env_flag("FORCE_HTTPS") or bool(os.environ.get("RENDER"))):
        return
    if request.is_secure:
        return
    target = request.url
    if target.startswith("http://"):
        return redirect("https://" + target[7:], code=308)


@app.after_request
def add_security_headers(response):
    # Browser hardening. Geolocation remains first-party and user-consented.
    response.headers.setdefault("Permissions-Policy", "geolocation=(self)")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; font-src 'self' data:; connect-src 'self'; frame-src 'self' https://maps.google.com https://www.google.com https://maps.googleapis.com; frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
    if request.is_secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("_csrf_token", "")
        provided = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, provided):
            abort(400, description="The form expired or could not be verified. Refresh the page and try again.")


@app.before_request
def load_user() -> None:
    # Static assets and health probes are public and do not need a user lookup.
    # Without this guard, every logo/CSS/image request opened a new DB session.
    if request.endpoint == "static" or request.path == "/health":
        g.user = None
        return
    user_id = session.get("user_id")
    g.user = None
    if user_id:
        with db_session() as db:
            g.user = db.execute(
                "SELECT id, username, full_name, role, active, startup_id, email, phone, address, designation, joining_date, profile_photo, session_version, totp_secret, totp_enabled, "
                "(SELECT COUNT(*) FROM user_notifications n WHERE n.user_id=users.id AND n.is_read=0) AS unread_notification_count, "
                "(SELECT COALESCE(s.profile_completed_at, '') FROM startups s WHERE s.id=users.startup_id) AS startup_profile_completed_at, "
                "(SELECT COALESCE(ip.profile_completed_at, '') FROM intern_profiles ip WHERE ip.user_id=users.id) AS intern_profile_completed_at, "
                "(SELECT COUNT(*) FROM staff_identity_documents sid WHERE sid.user_id=users.id) AS staff_identity_document_uploaded, "
                "CASE WHEN users.role='founder' THEN (SELECT COUNT(*) FROM users shared_founders WHERE shared_founders.role='founder' AND shared_founders.startup_id=users.startup_id AND shared_founders.active=1) ELSE 0 END AS active_founder_account_count "
                "FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if g.user is None or not g.user["active"] or session.get("session_version", -1) != g.user["session_version"]:
            session.clear()
            g.user = None


@app.before_request
def enforce_founder_profile_completion():
    """Keep a founder account in profile setup until the linked startup is complete."""
    user = getattr(g, "user", None)
    if not user or user["role"] != "founder":
        return
    if user["startup_id"] and int(user["active_founder_account_count"] or 0) > 1:
        if request.endpoint in {"logout", "static", "health"}:
            return
        session.clear()
        flash("This startup currently has more than one active Founder login. Ask an Admin to disable duplicate Founder accounts and keep one shared login for both founders, then sign in again.", "error")
        return redirect(url_for("login"))
    allowed = {
        "static", "health", "founder_complete_profile", "logout", "change_password",
        "account_security", "my_profile", "my_activity", "my_data_export",
    }
    if request.endpoint in allowed:
        return
    if not user["startup_id"] or not user["startup_profile_completed_at"]:
        return redirect(url_for("founder_complete_profile"))


@app.before_request
def enforce_intern_profile_completion():
    """Require academic, bank and Aadhaar-document uploads; no identity approval step."""
    user = getattr(g, "user", None)
    if not user or user["role"] != "intern":
        return
    allowed = {
        "static", "health", "intern_complete_profile", "logout", "change_password",
        "account_security", "my_profile", "my_activity", "my_data_export", "profile_photo",
        "support_page", "notifications_page", "notification_poll",
        "notification_mark_read", "notifications_mark_all_read",
    }
    if request.endpoint in allowed:
        return
    if not user["intern_profile_completed_at"]:
        return redirect(url_for("intern_complete_profile"))


@app.before_request
def enforce_executive_identity_document_completion():
    """Require Executives to submit an identity document before opening their workspace."""
    user = getattr(g, "user", None)
    if not user or user["role"] != "executive" or int(user["staff_identity_document_uploaded"] or 0) > 0:
        return
    allowed = {
        "static", "health", "my_profile", "staff_identity_document_upload", "profile_photo", "logout",
        "change_password", "account_security", "my_activity", "my_data_export",
        "support_page", "notifications_page", "notification_poll", "notification_mark_read",
        "notifications_mark_all_read",
    }
    if request.endpoint in allowed:
        return
    return redirect(url_for("my_profile", _anchor="identity-document"))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.user:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def admin_or_executive_required(view):
    """Allow Admins and Executives to perform delegated office operations."""
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] not in {"admin", "executive"}:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def inventory_manager_required(view):
    """Only Admins and Executives can manage stock or issue/return inventory."""
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] not in {"admin", "executive"}:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def inventory_access_required(view):
    """Inventory is available to Admins, Executives and Interns only.

    Founders and Mentors do not have inventory navigation or direct access.
    Interns can request items; Admins and Executives can manage and assign them.
    """
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] not in {"admin", "executive", "intern"}:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def intern_required(view):
    """Allow Intern and Executive accounts to use the shared staff workspace."""
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] not in {"intern", "executive"}:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def executive_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "executive":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def staff_dashboard_endpoint() -> str:
    """Return the role-specific dashboard endpoint for a staff account."""
    return "executive_dashboard" if g.user and g.user["role"] == "executive" else "intern_dashboard"


def founder_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "founder" or not g.user["startup_id"]:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def mentor_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "mentor":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def next_month_start(month_text: str) -> str:
    try:
        year, month = (int(part) for part in month_text.split("-", 1))
        first = date(year, month, 1)
    except Exception:
        first = now_dt().date().replace(day=1)
    if first.month == 12:
        following = date(first.year + 1, 1, 1)
    else:
        following = date(first.year, first.month + 1, 1)
    return first.isoformat(), following.isoformat()


def attendance_period_bounds(period_type: str, period_value: str) -> tuple[str, str, str]:
    """Validate a selected ISO week or calendar month and return [start, end) dates."""
    if period_type == "week":
        match = re.fullmatch(r"(\d{4})-W(\d{2})", (period_value or "").strip())
        if not match:
            raise ValueError("Choose a valid week.")
        year, week_number = int(match.group(1)), int(match.group(2))
        try:
            first = date.fromisocalendar(year, week_number, 1)
            following = first + timedelta(days=7)
        except (ValueError, OverflowError) as exc:
            raise ValueError("Choose a valid ISO calendar week.") from exc
        label = f"Week {week_number:02d}, {year}"
    elif period_type == "month":
        match = re.fullmatch(r"(\d{4})-(\d{2})", (period_value or "").strip())
        if not match:
            raise ValueError("Choose a valid month.")
        year, month = int(match.group(1)), int(match.group(2))
        try:
            first = date(year, month, 1)
            following = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        except (ValueError, OverflowError) as exc:
            raise ValueError("Choose a valid calendar month.") from exc
        label = first.strftime("%B %Y")
    else:
        raise ValueError("Choose either a week or a month report.")
    return first.isoformat(), following.isoformat(), label


def duration_hours(check_in: str, check_out: str | None) -> float:
    if not check_in or not check_out:
        return 0.0
    try:
        start = datetime.strptime(check_in, "%Y-%m-%d %H:%M:%S")
        end = datetime.strptime(check_out, "%Y-%m-%d %H:%M:%S")
        return max(0.0, (end - start).total_seconds() / 3600)
    except ValueError:
        return 0.0


@app.context_processor
def inject_globals():
    user = getattr(g, "user", None)
    # Authenticated users prove that the initial Admin setup has already happened.
    # The unread count is fetched in load_user's existing SELECT, not a second DB call.
    unread_notifications = user["unread_notification_count"] if user else 0
    needs_setup = False if user else setup_needed()
    return {"today": today_text(), "setup_needed": needs_setup, "cloud_mode": bool(DATABASE_URL),
            "unread_notification_count": unread_notifications}


@app.route("/")
def index():
    if setup_needed():
        return redirect(url_for("setup"))
    if not g.user:
        return redirect(url_for("login"))
    return redirect(url_for({"admin": "admin_dashboard", "intern": "intern_dashboard", "executive": "executive_dashboard", "founder": "founder_dashboard", "mentor": "mentor_dashboard"}.get(g.user["role"], "login")))


@app.route("/setup", methods=["GET", "POST"])
def setup():
    if not setup_needed():
        return redirect(url_for("login"))
    cloud_setup = bool(DATABASE_URL or os.environ.get("RENDER"))
    setup_token = os.environ.get("INITIAL_ADMIN_SETUP_TOKEN", "").strip()
    if cloud_setup and not setup_token:
        return render_template("error.html", code=503,
                               message="Initial Admin setup is locked. Set INITIAL_ADMIN_SETUP_TOKEN in the hosting environment, then reopen this page."), 503
    if not cloud_setup:
        # Local first-admin bootstrap is allowed only from the same device. If testing via
        # a public HTTPS tunnel, create the first Admin on the laptop's localhost URL.
        try:
            if not ipaddress.ip_address(request.remote_addr or "").is_loopback:
                return render_template("error.html", code=403,
                                       message="For local setup, create the first Admin from the NFED laptop using http://127.0.0.1:5000/setup."), 403
        except ValueError:
            return render_template("error.html", code=403, message="Local first-admin setup is restricted to localhost."), 403
    if request.method == "POST":
        setup_ip_key = hashlib.sha256(f"initial-setup:{request.remote_addr or 'unknown'}".encode("utf-8")).hexdigest()
        if not consume_rate_limit(setup_ip_key, maximum=5, window_seconds=900, block_seconds=900):
            flash("Too many initial setup attempts. Wait 15 minutes and try again.", "error")
            return render_template("setup.html", require_setup_token=cloud_setup), 429
        full_name = request.form.get("full_name", "").strip()[:120]
        username = request.form.get("username", "").strip().lower()[:120]
        password = request.form.get("password", "")
        supplied_token = request.form.get("setup_token", "")
        if cloud_setup and not hmac.compare_digest(setup_token, supplied_token):
            write_audit("initial_admin_setup_rejected", "auth", "", {}, actor_id=None, actor_role="guest")
            flash("The initial setup key is incorrect.", "error")
        elif not full_name or not username or len(password) < 12:
            flash("Enter your name, a username, and a password of at least 12 characters.", "error")
        else:
            try:
                with db_session() as db:
                    if db.execute("SELECT id FROM users WHERE role='admin' LIMIT 1").fetchone():
                        abort(409)
                    db.execute(
                        "INSERT INTO users (username, full_name, password_hash, role, created_at) VALUES (?, ?, ?, 'admin', ?)",
                        (username, full_name, generate_password_hash(password), now_text()),
                    )
                clear_rate_limit(setup_ip_key)
                write_audit("initial_admin_created", "user", username, {"username": username}, actor_id=None, actor_role="system")
                flash("Admin account created. Please sign in.", "success")
                return redirect(url_for("login"))
            except Exception as exc:
                if "unique" in str(exc).lower():
                    flash("That username is already in use.", "error")
                else:
                    raise
    return render_template("setup.html", require_setup_token=cloud_setup)


@app.route("/login", methods=["GET", "POST"])
def login():
    if setup_needed():
        return redirect(url_for("setup"))
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()[:120]
        password = request.form.get("password", "")
        ip = request.remote_addr or "unknown"
        login_key = hashlib.sha256(f"login:{ip}:{username}".encode("utf-8")).hexdigest()
        ip_key = hashlib.sha256(f"login-ip:{ip}".encode("utf-8")).hexdigest()
        if not consume_rate_limit(ip_key, maximum=25, window_seconds=900, block_seconds=900) or not consume_rate_limit(login_key, maximum=5, window_seconds=900, block_seconds=900):
            flash("Too many sign-in attempts. Please wait 15 minutes before trying again.", "error")
            return render_template("login.html"), 429
        with db_session() as db:
            user = db.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            clear_rate_limit(login_key)
            clear_rate_limit(ip_key)
            write_audit("login_password_accepted", "user", user["id"], {"role": user["role"]}, actor_id=user["id"], actor_role=user["role"])
            if user["totp_enabled"] and user["totp_secret"]:
                session.clear()
                session["pending_2fa_user_id"] = user["id"]
                session["pending_2fa_until"] = int(time.time()) + 300
                generate_csrf_token()
                return redirect(url_for("login_verify_2fa"))
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["session_version"] = user["session_version"]
            generate_csrf_token()
            return redirect(url_for("index"))
        write_audit("login_failed", "auth", "", {"username_submitted": bool(username)}, actor_id=None, actor_role="guest")
        flash("Incorrect username or password.", "error")
    return render_template("login.html")


@app.route("/login/verify-2fa", methods=["GET", "POST"])
def login_verify_2fa():
    user_id = session.get("pending_2fa_user_id")
    expires = session.get("pending_2fa_until", 0)
    if not user_id or time.time() > float(expires):
        session.clear()
        flash("Your two-factor sign-in expired. Please sign in again.", "error")
        return redirect(url_for("login"))
    if request.method == "POST":
        code = re.sub(r"\s+", "", request.form.get("code", ""))
        ip = request.remote_addr or "unknown"
        ip_key = hashlib.sha256(f"2fa-ip:{ip}".encode("utf-8")).hexdigest()
        user_key = hashlib.sha256(f"2fa-user:{user_id}:{ip}".encode("utf-8")).hexdigest()
        if not consume_rate_limit(ip_key, maximum=20, window_seconds=300, block_seconds=900) or not consume_rate_limit(user_key, maximum=5, window_seconds=300, block_seconds=900):
            flash("Too many verification attempts. Please sign in again after 15 minutes.", "error")
            session.clear()
            return redirect(url_for("login"))
        with db_session() as db:
            user = db.execute("SELECT * FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
        if user and verify_totp(decrypt_totp_secret(user["totp_secret"]), code):
            clear_rate_limit(ip_key)
            clear_rate_limit(user_key)
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["session_version"] = user["session_version"]
            generate_csrf_token()
            write_audit("login_2fa_success", "user", user["id"], {}, actor_id=user["id"], actor_role=user["role"])
            return redirect(url_for("index"))
        flash("The verification code is incorrect or expired.", "error")
        write_audit("login_2fa_failed", "auth", str(user_id), {}, actor_id=user_id, actor_role="user")
    return render_template("login_2fa.html")


@app.post("/logout")
@login_required
def logout():
    write_audit("logout", "user", g.user["id"], {}, actor_id=g.user["id"], actor_role=g.user["role"])
    session.clear()
    return redirect(url_for("login"))


@app.route("/my-profile", methods=["GET", "POST"])
@login_required
def my_profile():
    """Allow every role to maintain their own contact/profile information."""
    if request.method == "POST":
        action = request.form.get("action", "save_profile")
        old_photo_to_delete = ""
        new_photo = ""
        with db_session() as db:
            current = db.execute("SELECT * FROM users WHERE id=? AND active=1", (g.user["id"],)).fetchone()
            if not current:
                abort(404)
            old_photo_to_delete = current["profile_photo"] or ""
            if action == "remove_photo":
                db.execute("UPDATE users SET profile_photo='' WHERE id=?", (g.user["id"],))
                insert_audit(db, "profile_photo_removed", "user", g.user["id"], {}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Profile photo removed.", "success")
            else:
                full_name = request.form.get("full_name", "").strip()[:120]
                email = request.form.get("email", "").strip().lower()[:254]
                phone = request.form.get("phone", "").strip()[:30]
                address = request.form.get("address", "").strip()[:250]
                designation = request.form.get("designation", "").strip()[:100]
                if not full_name:
                    flash("Full name is required.", "error")
                    return redirect(url_for("my_profile"))
                if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
                    flash("Enter a valid email address.", "error")
                    return redirect(url_for("my_profile"))
                if phone and (not re.fullmatch(r"[0-9+() .-]{7,30}", phone) or sum(ch.isdigit() for ch in phone) < 7):
                    flash("Enter a valid contact number.", "error")
                    return redirect(url_for("my_profile"))
                photo_file = request.files.get("profile_photo")
                if photo_file and photo_file.filename:
                    try:
                        new_photo, _content_type = store_profile_photo(photo_file, g.user["id"])
                    except ValueError as exc:
                        flash(str(exc), "error")
                        return redirect(url_for("my_profile"))
                    except Exception:
                        app.logger.exception("Profile photo upload failed")
                        flash("Profile photo could not be uploaded. Check storage configuration and try again.", "error")
                        return redirect(url_for("my_profile"))
                if new_photo:
                    db.execute(
                        "UPDATE users SET full_name=?, email=?, phone=?, address=?, designation=?, profile_photo=? WHERE id=?",
                        (full_name, email, phone, address, designation, new_photo, g.user["id"]),
                    )
                else:
                    db.execute(
                        "UPDATE users SET full_name=?, email=?, phone=?, address=?, designation=? WHERE id=?",
                        (full_name, email, phone, address, designation, g.user["id"]),
                    )
                changed_fields = [field for field, old_value, new_value in (
                    ("full_name", current["full_name"], full_name),
                    ("email", current["email"], email),
                    ("phone", current["phone"], phone),
                    ("address", current["address"], address),
                    ("designation", current["designation"], designation),
                ) if (old_value or "") != new_value]
                if new_photo:
                    changed_fields.append("profile_photo")
                insert_audit(db, "profile_updated", "user", g.user["id"], {"fields": changed_fields}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Profile updated successfully.", "success")

        # Delete the previous photo only after the database has committed the new path.
        if old_photo_to_delete and (action == "remove_photo" or new_photo) and old_photo_to_delete != new_photo:
            try:
                storage_delete(old_photo_to_delete)
            except Exception:
                app.logger.warning("Old profile photo could not be deleted after the profile update.")
        return redirect(url_for("my_profile"))

    with db_session() as db:
        profile = db.execute(
            "SELECT id, username, full_name, role, email, phone, address, designation, joining_date, created_at, profile_photo "
            "FROM users WHERE id=? AND active=1", (g.user["id"],)
        ).fetchone()
        identity_document = None
        if g.user["role"] in {"intern", "executive"}:
            identity_document = db.execute(
                "SELECT document_type, upload_name, uploaded_at FROM staff_identity_documents WHERE user_id=?",
                (g.user["id"],),
            ).fetchone()
    if not profile:
        abort(404)
    joining_date = profile["joining_date"] or (profile["created_at"] or "")[:10]
    return render_template("my_profile.html", profile=profile, joining_date=joining_date,
                           identity_document=dict(identity_document) if identity_document else None)



def _valid_academic_score(raw_value: str, score_type: str, label: str) -> str:
    """Validate a school/semester score and return a normalized decimal string."""
    value = (raw_value or "").strip()
    if score_type not in {"Percentage", "CGPA"}:
        raise ValueError(f"Choose Percentage or CGPA for {label}.")
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Enter a valid {label}.")
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"Enter a valid non-negative {label}.")
    maximum = 100 if score_type == "Percentage" else 10
    if parsed > maximum:
        raise ValueError(f"{label} must be between 0 and {maximum} for {score_type}.")
    return f"{parsed:g}"


def _valid_intern_bank_account_number(raw_value: str) -> str:
    """Normalize and validate a numeric Indian bank account number."""
    value = re.sub(r"[\s-]", "", (raw_value or "").strip())
    if not re.fullmatch(r"[0-9]{6,20}", value):
        raise ValueError("Enter a valid bank account number containing 6 to 20 digits.")
    return value


def _valid_intern_ifsc(raw_value: str) -> str:
    """Normalize and validate the 11-character Indian IFSC format."""
    value = (raw_value or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", value):
        raise ValueError("Enter a valid 11-character IFSC code, for example SBIN0001234.")
    return value


def _save_staff_identity_document_record(db, user_id: int, storage_key: str, content_type: str,
                                         suffix: str, document_type: str, consent_at: str) -> str:
    """Upsert one encrypted staff identity document and return its previous storage key."""
    old = db.execute("SELECT stored_name FROM staff_identity_documents WHERE user_id=?", (user_id,)).fetchone()
    old_key = old["stored_name"] if old else ""
    now = now_text()
    db.execute(
        "INSERT INTO staff_identity_documents (user_id, document_type, upload_name, stored_name, content_type, consent_at, uploaded_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
        "document_type=excluded.document_type, upload_name=excluded.upload_name, stored_name=excluded.stored_name, "
        "content_type=excluded.content_type, consent_at=excluded.consent_at, uploaded_at=excluded.uploaded_at, updated_at=excluded.updated_at",
        (user_id, document_type, "Aadhaar document" + suffix, storage_key, content_type, consent_at, now, now),
    )
    return old_key


@app.post("/profile/aadhaar-document")
@login_required
def staff_identity_document_upload():
    """Allow an Executive to submit or replace their own identity document."""
    if g.user["role"] != "executive":
        abort(403)
    upload = request.files.get("aadhaar_document")
    document_type = request.form.get("aadhaar_document_type", "").strip()
    consent = request.form.get("aadhaar_consent") == "on"
    if document_type not in {"masked_aadhaar", "full_aadhaar"}:
        flash("Choose Masked Aadhaar or Full Aadhaar.", "error")
        return redirect(url_for("my_profile", _anchor="identity-document"))
    if not consent:
        flash("Confirm the Aadhaar document storage consent before uploading.", "error")
        return redirect(url_for("my_profile", _anchor="identity-document"))
    if not upload or not upload.filename:
        flash("Choose an identity document PDF, JPG or PNG file to upload.", "error")
        return redirect(url_for("my_profile", _anchor="identity-document"))
    storage_key = ""
    old_key = ""
    try:
        storage_key, content_type, suffix = store_staff_identity_document(upload, g.user["id"])
        with db_session() as db:
            old_key = _save_staff_identity_document_record(
                db, g.user["id"], storage_key, content_type, suffix, document_type, now_text()
            )
            insert_audit(db, "staff_aadhaar_document_uploaded", "staff_identity_document", g.user["id"],
                         {"document_type": document_type, "encrypted_at_application_level": True},
                         actor_id=g.user["id"], actor_role="executive")
        if old_key and old_key != storage_key:
            try:
                storage_delete(old_key)
            except Exception:
                app.logger.warning("Previous staff identity document could not be deleted after replacement.")
        notify_roles({"admin"}, "Staff identity document uploaded",
                     f"{g.user['full_name']} submitted a staff identity document.",
                     url_for("admin_staff_identity_documents"))
        flash("Identity document uploaded securely. Admin can access it from Staff identity documents.", "success")
    except ValueError as exc:
        if storage_key:
            try:
                storage_delete(storage_key)
            except Exception:
                pass
        flash(str(exc), "error")
    except Exception:
        if storage_key:
            try:
                storage_delete(storage_key)
            except Exception:
                pass
        app.logger.exception("Executive Aadhaar document upload failed")
        flash("The Aadhaar document could not be uploaded. Check the private storage configuration and try again.", "error")
    return redirect(url_for("my_profile", _anchor="identity-document"))


@app.route("/intern/complete-profile", methods=["GET", "POST"])
@intern_required
def intern_complete_profile():
    """Collect academic, bank and Aadhaar-document details; no in-person identity approval."""
    if g.user["role"] != "intern":
        abort(403)
    if request.method == "POST":
        try:
            class_10_type = request.form.get("class_10_score_type", "").strip()
            class_10_score = _valid_academic_score(request.form.get("class_10_score", ""), class_10_type, "Class 10 score")
            class_12_type = request.form.get("class_12_score_type", "").strip()
            class_12_score = _valid_academic_score(request.form.get("class_12_score", ""), class_12_type, "Class 12 score")
            latest_semester = request.form.get("latest_semester", "").strip()[:60]
            latest_semester_type = request.form.get("latest_semester_score_type", "").strip()
            latest_semester_score = _valid_academic_score(request.form.get("latest_semester_score", ""), latest_semester_type, "Latest semester score")
            if not latest_semester:
                raise ValueError("Enter your latest completed semester, for example Semester 3.")
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("intern_complete_profile"))

        upload = request.files.get("aadhaar_document")
        document_type = request.form.get("aadhaar_document_type", "").strip()
        consent = request.form.get("aadhaar_consent") == "on"
        if upload and upload.filename:
            if document_type not in {"masked_aadhaar", "full_aadhaar"}:
                flash("Choose Masked Aadhaar or Full Aadhaar.", "error")
                return redirect(url_for("intern_complete_profile"))
            if not consent:
                flash("Confirm the Aadhaar document storage consent before uploading.", "error")
                return redirect(url_for("intern_complete_profile"))
        storage_key = ""
        old_key = ""
        try:
            with db_session() as db:
                existing = db.execute("SELECT * FROM intern_profiles WHERE user_id=?", (g.user["id"],)).fetchone()
                old = dict(existing) if existing else {}
                current_document = db.execute("SELECT * FROM staff_identity_documents WHERE user_id=?", (g.user["id"],)).fetchone()
                try:
                    bank_account_holder = (request.form.get("bank_account_holder", "").strip() or old.get("bank_account_holder", ""))[:160]
                    bank_name = (request.form.get("bank_name", "").strip() or old.get("bank_name", ""))[:160]
                    bank_ifsc_raw = request.form.get("bank_ifsc", "").strip() or old.get("bank_ifsc", "")
                    bank_ifsc = _valid_intern_ifsc(bank_ifsc_raw) if bank_ifsc_raw else ""
                    bank_branch = (request.form.get("bank_branch", "").strip() or old.get("bank_branch", ""))[:160]
                    bank_account_type = request.form.get("bank_account_type", "").strip() or old.get("bank_account_type", "")
                    if bank_account_type and bank_account_type not in {"Savings", "Salary", "Current", "Other"}:
                        raise ValueError("Choose a valid bank account type.")
                    bank_account_encrypted = old.get("bank_account_number_encrypted", "")
                    bank_account_last4 = old.get("bank_account_last4", "")
                    account_number_raw = request.form.get("bank_account_number", "").strip()
                    account_confirm = request.form.get("bank_account_number_confirm", "").strip()
                    if account_number_raw:
                        account_number = _valid_intern_bank_account_number(account_number_raw)
                        account_confirmation = _valid_intern_bank_account_number(account_confirm)
                        if account_number != account_confirmation:
                            raise ValueError("Bank account numbers do not match. Enter and confirm the same account number.")
                        bank_account_encrypted = encrypt_startup_identifier(account_number)
                        bank_account_last4 = account_number[-4:]
                    elif account_confirm:
                        raise ValueError("Enter the bank account number before confirming it.")
                except ValueError as exc:
                    flash(str(exc), "error")
                    return redirect(url_for("intern_complete_profile"))

                if upload and upload.filename:
                    storage_key, content_type, suffix = store_staff_identity_document(upload, g.user["id"])
                    old_key = _save_staff_identity_document_record(
                        db, g.user["id"], storage_key, content_type, suffix, document_type, now_text()
                    )
                    current_document = db.execute("SELECT * FROM staff_identity_documents WHERE user_id=?", (g.user["id"],)).fetchone()
                document_complete = bool(current_document and current_document["stored_name"])
                bank_details_complete = bool(
                    bank_account_holder and bank_name and bank_account_encrypted and bank_ifsc
                    and bank_account_type in {"Savings", "Salary", "Current", "Other"}
                )
                profile_complete = bool(document_complete and bank_details_complete)
                now = now_text()
                completed_at = (old.get("profile_completed_at") or now) if profile_complete else None
                db.execute(
                    "INSERT INTO intern_profiles (user_id, class_10_score_type, class_10_score, class_12_score_type, class_12_score, latest_semester, latest_semester_score_type, latest_semester_score, bank_account_holder, bank_name, bank_account_number_encrypted, bank_account_last4, bank_ifsc, bank_branch, bank_account_type, bank_details_updated_at, profile_completed_at, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET class_10_score_type=excluded.class_10_score_type, class_10_score=excluded.class_10_score, class_12_score_type=excluded.class_12_score_type, class_12_score=excluded.class_12_score, latest_semester=excluded.latest_semester, latest_semester_score_type=excluded.latest_semester_score_type, latest_semester_score=excluded.latest_semester_score, bank_account_holder=excluded.bank_account_holder, bank_name=excluded.bank_name, bank_account_number_encrypted=excluded.bank_account_number_encrypted, bank_account_last4=excluded.bank_account_last4, bank_ifsc=excluded.bank_ifsc, bank_branch=excluded.bank_branch, bank_account_type=excluded.bank_account_type, bank_details_updated_at=excluded.bank_details_updated_at, profile_completed_at=excluded.profile_completed_at, updated_at=excluded.updated_at",
                    (g.user["id"], class_10_type, class_10_score, class_12_type, class_12_score, latest_semester,
                     latest_semester_type, latest_semester_score, bank_account_holder, bank_name, bank_account_encrypted,
                     bank_account_last4, bank_ifsc, bank_branch, bank_account_type,
                     now if (account_number_raw or bank_account_holder != old.get("bank_account_holder", "") or bank_name != old.get("bank_name", "") or bank_ifsc != old.get("bank_ifsc", "") or bank_branch != old.get("bank_branch", "") or bank_account_type != old.get("bank_account_type", "")) else old.get("bank_details_updated_at"),
                     completed_at, old.get("created_at", now), now),
                )
                insert_audit(db, "intern_profile_saved", "intern_profile", g.user["id"],
                             {"fields": ["class_10_score", "class_12_score", "latest_semester_score", "bank_details", "aadhaar_document"],
                              "bank_account_last4": bank_account_last4, "aadhaar_document_uploaded": document_complete},
                             actor_id=g.user["id"], actor_role="intern")
            if old_key and old_key != storage_key:
                try:
                    storage_delete(old_key)
                except Exception:
                    app.logger.warning("Previous intern Aadhaar document could not be deleted after replacement.")
            if storage_key:
                notify_roles({"admin"}, "Intern Aadhaar document uploaded",
                             f"{g.user['full_name']} submitted a staff identity document.",
                             url_for("admin_staff_identity_documents"))
            if profile_complete:
                notify_roles({"admin"}, "Intern profile completed",
                             f"{g.user['full_name']} completed academic, bank and identity-document details.",
                             url_for("admin_staff_identity_documents"))
                flash("Your academic, bank and identity document details are saved. Your intern workspace is now unlocked.", "success")
            else:
                flash("Your academic details were saved. Complete your bank details and upload an identity document to unlock the intern workspace.", "warning")
        except ValueError as exc:
            if storage_key:
                try:
                    storage_delete(storage_key)
                except Exception:
                    pass
            flash(str(exc), "error")
        except Exception:
            if storage_key:
                try:
                    storage_delete(storage_key)
                except Exception:
                    pass
            app.logger.exception("Intern profile or Aadhaar document upload failed")
            flash("The profile could not be saved. Check private storage configuration and try again.", "error")
        return redirect(url_for("intern_complete_profile"))

    with db_session() as db:
        profile = db.execute("SELECT * FROM intern_profiles WHERE user_id=?", (g.user["id"],)).fetchone()
        identity_document = db.execute("SELECT document_type, upload_name, uploaded_at FROM staff_identity_documents WHERE user_id=?", (g.user["id"],)).fetchone()
    if profile:
        profile = dict(profile)
    else:
        profile = {
            "class_10_score_type": "", "class_10_score": "", "class_12_score_type": "", "class_12_score": "",
            "latest_semester": "", "latest_semester_score_type": "", "latest_semester_score": "",
            "bank_account_holder": "", "bank_name": "", "bank_account_number_encrypted": "", "bank_account_last4": "",
            "bank_ifsc": "", "bank_branch": "", "bank_account_type": "", "bank_details_updated_at": "",
            "identity_status": "Not Required", "identity_admin_note": "", "profile_completed_at": "",
        }
    profile["aadhaar_document"] = dict(identity_document) if identity_document else None
    # Never pass the encrypted or clear account number to the template.
    profile.pop("bank_account_number_encrypted", None)
    return render_template("intern_profile_completion.html", profile=profile)


@app.route("/admin/intern-verifications", methods=["GET", "POST"])
@admin_required
def admin_intern_verifications():
    """Legacy URL retained as a redirect; manual in-person verification is retired."""
    flash("Manual Aadhaar identity verification has been replaced by secure staff document uploads.", "info")
    return redirect(url_for("admin_staff_identity_documents"))


@app.post("/admin/intern-verifications/<int:user_id>")
@admin_required
def admin_intern_verification_action(user_id: int):
    """Legacy approval endpoint retained only to prevent stale forms from approving identity."""
    flash("Manual identity approval is no longer used. Review submitted staff documents in the Staff identity documents page.", "info")
    return redirect(url_for("admin_staff_identity_documents"))


@app.get("/admin/staff-identity-documents")
@admin_required
def admin_staff_identity_documents():
    """Admin-only register of identity documents submitted by Interns and Executives."""
    with db_session() as db:
        staff = db.execute(
            "SELECT u.id, u.full_name, u.username, u.email, u.role, u.active, "
            "sid.document_type, sid.upload_name, sid.content_type, sid.consent_at, sid.uploaded_at, sid.updated_at, "
            "ip.bank_name, ip.bank_ifsc, ip.bank_account_last4, ip.profile_completed_at "
            "FROM users u LEFT JOIN staff_identity_documents sid ON sid.user_id=u.id "
            "LEFT JOIN intern_profiles ip ON ip.user_id=u.id "
            "WHERE u.role IN ('intern','executive') "
            "ORDER BY CASE WHEN u.active=1 AND sid.user_id IS NULL THEN 0 ELSE 1 END, u.role, u.full_name"
        ).fetchall()
    pending_count = sum(1 for item in staff if item["active"] and not item["document_type"])
    return render_template("staff_identity_documents.html", staff=staff, pending_count=pending_count)


@app.get("/admin/staff-identity-documents/<int:user_id>/download")
@admin_required
def admin_staff_identity_document_download(user_id: int):
    """Decrypt and stream a submitted Aadhaar file to Admin; every access is audited."""
    with db_session() as db:
        row = db.execute(
            "SELECT sid.*, u.full_name, u.role FROM staff_identity_documents sid "
            "JOIN users u ON u.id=sid.user_id WHERE sid.user_id=? AND u.role IN ('intern','executive')",
            (user_id,),
        ).fetchone()
        if not row:
            abort(404)
        insert_audit(db, "staff_aadhaar_document_viewed", "staff_identity_document", user_id,
                     {"document_type": row["document_type"], "access": "admin_download"},
                     actor_id=g.user["id"], actor_role="admin")
    try:
        encrypted_content = storage_download(row["stored_name"])
        content = _staff_identity_fernet().decrypt(encrypted_content)
    except (InvalidToken, FileNotFoundError):
        app.logger.exception("Stored staff identity document could not be decrypted or found")
        abort(404)
    suffix = Path(row["upload_name"] or "Aadhaar document.pdf").suffix or ".pdf"
    return send_file(BytesIO(content), mimetype=row["content_type"], as_attachment=True,
                     download_name=f"staff-identity-{user_id}{suffix}", max_age=0)


@app.get("/admin/interns/<int:user_id>/bank-details")
@admin_required
def admin_intern_bank_details(user_id: int):
    """Show decrypted stipend bank details to Admin only and audit the access."""
    with db_session() as db:
        row = db.execute(
            "SELECT ip.*, u.full_name, u.username FROM intern_profiles ip "
            "JOIN users u ON u.id=ip.user_id WHERE ip.user_id=? AND u.role='intern' AND u.active=1",
            (user_id,),
        ).fetchone()
        if not row:
            abort(404)
        profile = dict(row)
        account_number = decrypt_startup_identifier(profile.get("bank_account_number_encrypted", ""))
        if not account_number:
            abort(404)
        insert_audit(db, "intern_bank_details_viewed", "intern_profile", user_id,
                     {"bank_name": profile.get("bank_name", ""), "ifsc": profile.get("bank_ifsc", ""),
                      "account_last4": profile.get("bank_account_last4", "")},
                     actor_id=g.user["id"], actor_role="admin")
    profile["bank_account_number_display"] = account_number
    profile.pop("bank_account_number_encrypted", None)
    return render_template("intern_bank_details.html", profile=profile)


@app.get("/my-activity")
@login_required
def my_activity():
    """Show only the signed-in user's own recent audit events."""
    with db_session() as db:
        events = db.execute(
            "SELECT action, entity_type, entity_id, details, created_at FROM audit_logs "
            "WHERE actor_user_id=? ORDER BY created_at DESC, id DESC LIMIT 100",
            (g.user["id"],),
        ).fetchall()
    return render_template("my_activity.html", events=events)


@app.get("/my-data/export")
@login_required
def my_data_export():
    """Download the signed-in user's own records and available uploaded files."""
    user_id = g.user["id"]
    with db_session() as db:
        profile = db.execute(
            "SELECT id, username, full_name, role, email, phone, address, designation, joining_date, created_at, profile_photo "
            "FROM users WHERE id=?", (user_id,)
        ).fetchone()
        attendance = db.execute(
            "SELECT work_date, check_in, check_out, location_verified, distance_m, accuracy_m, verification_method "
            "FROM attendance WHERE user_id=? ORDER BY work_date DESC", (user_id,)
        ).fetchall()
        reports = db.execute(
            "SELECT id, work_date, work_done, blockers, next_plan, upload_name, stored_name, submitted_at, review_status, supervisor_comment "
            "FROM reports WHERE user_id=? ORDER BY submitted_at DESC", (user_id,)
        ).fetchall()
        tasks = db.execute(
            "SELECT id, title, description, due_date, priority, status, created_at, updated_at "
            "FROM tasks WHERE assignee_id=? AND COALESCE(manual_assignee_name,'')='' ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        notifications = db.execute(
            "SELECT title, message, link, is_read, created_at FROM user_notifications WHERE user_id=? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        tickets = db.execute(
            "SELECT id, title, description, category, priority, status, created_at, updated_at "
            "FROM support_tickets WHERE created_by=? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        founder_requirements = db.execute(
            "SELECT id, category, title, description, priority, status, admin_response, created_at, updated_at "
            "FROM startup_requirements WHERE submitted_by=? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        founder_meeting_requests = db.execute(
            "SELECT id, topic, preferred_date, preferred_time, message, status, admin_response, scheduled_meeting_id, created_at, updated_at "
            "FROM startup_meeting_requests WHERE requested_by=? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        inventory_requests = db.execute(
            "SELECT id, item_id, quantity, reason, status, admin_note, created_at, updated_at "
            "FROM inventory_requests WHERE requester_id=? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        inventory_assignments = db.execute(
            "SELECT id, item_id, request_id, quantity, returned_quantity, assigned_at, returned_at, notes "
            "FROM inventory_assignments WHERE user_id=? AND COALESCE(manual_user_name, '')='' ORDER BY assigned_at DESC", (user_id,)
        ).fetchall()
        ticket_comments = db.execute(
            "SELECT c.ticket_id, c.comment, c.created_at FROM support_ticket_comments c "
            "JOIN support_tickets t ON t.id=c.ticket_id WHERE t.created_by=? ORDER BY c.created_at", (user_id,)
        ).fetchall()
        documents = db.execute(
            "SELECT id, title, upload_name, stored_name, access_scope, created_at "
            "FROM shared_documents WHERE uploaded_by=? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        intern_academic_profile = db.execute("SELECT class_10_score_type, class_10_score, class_12_score_type, class_12_score, latest_semester, latest_semester_score_type, latest_semester_score, profile_completed_at FROM intern_profiles WHERE user_id=?", (user_id,)).fetchone()
        staff_identity_document = db.execute("SELECT document_type, upload_name, consent_at, uploaded_at, updated_at FROM staff_identity_documents WHERE user_id=?", (user_id,)).fetchone()

    profile_data = dict(profile) if profile else {}
    profile_photo_key = profile_data.pop("profile_photo", "")
    profile_data["profile_photo_included"] = False
    report_data = []
    for row in reports:
        data = dict(row)
        data["attachment_included"] = False
        data.pop("stored_name", None)
        report_data.append(data)
    document_data = []
    for row in documents:
        data = dict(row)
        data["file_included"] = False
        data.pop("stored_name", None)
        document_data.append(data)

    payload = {
        "format": "officeflow-personal-data-v2",
        "exported_at": now_text(),
        "profile": profile_data,
        "intern_academic_profile": dict(intern_academic_profile) if intern_academic_profile else None,
        "staff_identity_document": dict(staff_identity_document) if staff_identity_document else None,
        "attendance": [dict(row) for row in attendance],
        "daily_reports": report_data,
        "assigned_tasks": [dict(row) for row in tasks],
        "notifications": [dict(row) for row in notifications],
        "support_requests": [dict(row) for row in tickets],
        "support_comments": [dict(row) for row in ticket_comments],
        "founder_requirements": [dict(row) for row in founder_requirements],
        "founder_meeting_requests": [dict(row) for row in founder_meeting_requests],
        "inventory_requests": [dict(row) for row in inventory_requests],
        "inventory_assignments": [dict(row) for row in inventory_assignments],
        "uploaded_documents": document_data,
        "files": [],
        "export_notes": [],
    }
    archive_buffer = BytesIO()
    included_bytes = 0

    def add_personal_file(kind: str, record_id: str, display_name: str, storage_key: str, suffix_hint: str = "") -> str:
        nonlocal included_bytes
        if not storage_key:
            return ""
        suffix = Path(display_name or suffix_hint or "file.bin").suffix.lower() or Path(suffix_hint).suffix.lower() or ".bin"
        safe_name = secure_filename(Path(display_name or f"{kind}{suffix}").name) or f"{kind}{suffix}"
        try:
            content = storage_download(storage_key)
        except Exception:
            app.logger.warning("Personal data export could not retrieve %s for user %s.", kind, user_id)
            payload["export_notes"].append(f"A {kind} file could not be retrieved from storage.")
            payload["files"].append({"kind": kind, "name": safe_name, "included": False, "reason": "File unavailable from storage"})
            return ""
        if included_bytes + len(content) > MAX_BACKUP_BYTES:
            payload["export_notes"].append("Some files were omitted because the personal export reached the 100 MB limit.")
            payload["files"].append({"kind": kind, "name": safe_name, "included": False, "reason": "100 MB export limit"})
            return ""
        if kind == "profile photo":
            member = f"files/profile-photo{suffix}"
        elif kind == "daily report attachment":
            member = f"files/report-{record_id}-{safe_name}"
        else:
            member = f"files/document-{record_id}-{safe_name}"
        with zipfile.ZipFile(archive_buffer, "a", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(member, content)
        included_bytes += len(content)
        payload["files"].append({"kind": kind, "name": safe_name, "included": True, "archive_path": member})
        return member

    if profile_photo_key:
        profile_data["profile_photo_archive_path"] = add_personal_file(
            "profile photo", str(user_id), f"profile-photo{Path(profile_photo_key).suffix}", profile_photo_key
        )
        profile_data["profile_photo_included"] = bool(profile_data["profile_photo_archive_path"])

    for index, row in enumerate(reports):
        stored_name = row["stored_name"] or ""
        if stored_name:
            member = add_personal_file(
                "daily report attachment", str(row["id"]), row["upload_name"] or stored_name, stored_name
            )
            report_data[index]["attachment_included"] = bool(member)
            if member:
                report_data[index]["attachment_archive_path"] = member

    for index, row in enumerate(documents):
        stored_name = row["stored_name"] or ""
        if stored_name:
            member = add_personal_file(
                "uploaded document", str(row["id"]), row["upload_name"] or stored_name, stored_name
            )
            document_data[index]["file_included"] = bool(member)
            if member:
                document_data[index]["file_archive_path"] = member

    with zipfile.ZipFile(archive_buffer, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.json", json.dumps(payload, ensure_ascii=False, indent=2))
    write_audit("personal_data_exported", "user", user_id, {"file_count": len(payload["files"])}, actor_id=user_id, actor_role=g.user["role"])
    response = send_file(
        BytesIO(archive_buffer.getvalue()), as_attachment=True,
        download_name=f"officeflow-my-data-{user_id}.zip", mimetype="application/zip"
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/profile-photo/<int:user_id>")
@login_required
def profile_photo(user_id: int):
    """Serve stored profile photos only to authenticated NFED users."""
    with db_session() as db:
        record = db.execute("SELECT profile_photo FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
    if not record or not record["profile_photo"]:
        abort(404)
    stored = record["profile_photo"]
    suffix = Path(stored).suffix.lower()
    content_type = PROFILE_PHOTO_TYPES.get(suffix, ("application/octet-stream", None))[0]
    try:
        content = storage_download(stored)
    except FileNotFoundError:
        abort(404)
    except Exception:
        app.logger.exception("Profile photo could not be retrieved")
        abort(404)
    response = send_file(BytesIO(content), mimetype=content_type, max_age=300)
    response.headers["Cache-Control"] = "private, max-age=300"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/teammates")
@login_required
def teammates_page():
    """Directory access is deliberately limited to Admin, Executive and Intern roles."""
    if g.user["role"] not in {"admin", "executive", "intern"}:
        abort(403)
    search = request.args.get("q", "").strip()[:100]
    with db_session() as db:
        sql = ("SELECT id, full_name, role, designation, email, phone, profile_photo "
               "FROM users WHERE active=1 AND role IN ('admin','executive','intern')")
        params = []
        if search:
            pattern = f"%{search}%"
            sql += " AND (full_name LIKE ? OR email LIKE ? OR phone LIKE ?)"
            params.extend([pattern, pattern, pattern])
        sql += " ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'executive' THEN 1 ELSE 2 END, full_name"
        teammates = db.execute(sql, tuple(params)).fetchall()
    return render_template("teammates.html", teammates=teammates, search=search)


@app.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        with db_session() as db:
            user = db.execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()
            if not check_password_hash(user["password_hash"], current):
                flash("Current password is incorrect.", "error")
            elif len(new) < 12:
                flash("New password must be at least 12 characters.", "error")
            elif new != confirm:
                flash("The new passwords do not match.", "error")
            else:
                db.execute("UPDATE users SET password_hash=?, session_version=session_version+1 WHERE id=?", (generate_password_hash(new), g.user["id"]))
                session["session_version"] = int(g.user["session_version"]) + 1
                insert_audit(db, "password_changed", "user", g.user["id"], {}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Password updated.", "success")
                return redirect(url_for("index"))
    return render_template("change_password.html")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()[:254]
        ip_key = hashlib.sha256(f"reset-request:{request.remote_addr or 'unknown'}".encode()).hexdigest()
        email_key = hashlib.sha256(f"reset-email:{email}".encode("utf-8")).hexdigest()
        ip_allowed = consume_rate_limit(ip_key, maximum=3, window_seconds=3600, block_seconds=3600)
        email_allowed = consume_rate_limit(email_key, maximum=5, window_seconds=3600, block_seconds=3600)
        if ip_allowed and email_allowed:
            if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
                reset_message = None
                audit_user = None
                try:
                    public_base = password_reset_public_base_url()
                except ValueError:
                    app.logger.exception("OFFICEFLOW_BASE_URL is invalid; password reset email was not created.")
                    public_base = ""
                with db_session() as db:
                    user = db.execute("SELECT id, email, full_name FROM users WHERE lower(email)=? AND active=1", (email,)).fetchone()
                    if user and public_base:
                        raw_token = secrets.token_urlsafe(36)
                        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
                        db.execute(
                            "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, created_at) VALUES (?, ?, ?, ?)",
                            (user["id"], token_hash, time.time() + 1800, now_text()),
                        )
                        reset_path = url_for("reset_password", token=raw_token)
                        reset_url = f"{public_base}{reset_path}"
                        reset_message = (user["email"], user["full_name"], reset_url, user["id"])
                        audit_user = user["id"]
                    elif user and not public_base:
                        app.logger.error("Password reset link not generated: set OFFICEFLOW_BASE_URL to the exact HTTPS portal origin.")
                # Never send SMTP mail or open a second DB transaction while the token transaction is held.
                if reset_message:
                    recipient, full_name, reset_url, user_id = reset_message
                    try:
                        if not send_email(
                            recipient,
                            "Reset your NFED password",
                            f"Hello {full_name},\n\nUse this one-time link within 30 minutes to reset your NFED password:\n{reset_url}\n\nIf you did not request this, ignore this email.",
                        ):
                            app.logger.warning("Password reset requested for user %s but SMTP is not configured.", user_id)
                    except Exception:
                        app.logger.exception("Password reset email could not be sent")
                    write_audit("password_reset_requested", "user", audit_user, {}, actor_id=audit_user, actor_role="user")
        flash("If an active account uses that email address, a password reset link will be sent when SMTP is configured.", "success")
        return redirect(url_for("login"))
    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    current_time = time.time()
    with db_session() as db:
        reset_row = db.execute(
            "SELECT * FROM password_reset_tokens WHERE token_hash=? AND used_at IS NULL AND expires_at>?",
            (token_hash, current_time),
        ).fetchone()
    if not reset_row:
        return render_template("reset_password.html", invalid=True), 400
    if request.method == "POST":
        ip_key = hashlib.sha256(f"reset-submit:{request.remote_addr or 'unknown'}".encode()).hexdigest()
        if not consume_rate_limit(ip_key, maximum=5, window_seconds=900, block_seconds=900):
            flash("Too many reset attempts. Please wait and try again.", "error")
            return render_template("reset_password.html", invalid=False), 429
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if len(password) < 12:
            flash("Choose a password with at least 12 characters.", "error")
        elif password != confirm:
            flash("The passwords do not match.", "error")
        else:
            with db_session() as db:
                # Atomically claim the single-use link. A concurrent/replayed POST can
                # update the password only if this token is still unused and unexpired.
                claimed = db.execute(
                    "UPDATE password_reset_tokens SET used_at=? WHERE id=? AND token_hash=? AND used_at IS NULL AND expires_at>?",
                    (now_text(), reset_row["id"], token_hash, time.time()),
                )
                if claimed.rowcount != 1:
                    return render_template("reset_password.html", invalid=True), 400
                current = db.execute(
                    "SELECT id, role FROM users WHERE id=? AND active=1",
                    (reset_row["user_id"],),
                ).fetchone()
                if not current:
                    return render_template("reset_password.html", invalid=True), 400
                db.execute(
                    "UPDATE users SET password_hash=?, session_version=session_version+1 WHERE id=?",
                    (generate_password_hash(password), reset_row["user_id"]),
                )
                db.execute(
                    "UPDATE password_reset_tokens SET used_at=? WHERE user_id=? AND used_at IS NULL",
                    (now_text(), reset_row["user_id"]),
                )
                insert_audit(db, "password_reset_completed", "user", reset_row["user_id"], {},
                             actor_id=reset_row["user_id"], actor_role=current["role"])
            clear_rate_limit(ip_key)
            flash("Password reset successfully. Sign in with your new password.", "success")
            return redirect(url_for("login"))
    return render_template("reset_password.html", invalid=False)


@app.route("/account/security", methods=["GET", "POST"])
@login_required
def account_security():
    action = request.form.get("action", "") if request.method == "POST" else ""
    totp_action_key = ""
    totp_action_allowed = True
    if action in {"confirm_totp", "disable_totp"}:
        # Rate-limit in its own transaction before opening the account update transaction.
        # This avoids nested SQLite write transactions and lock contention.
        totp_action_key = hashlib.sha256(
            f"2fa-{action}:{g.user['id']}:{request.remote_addr or 'unknown'}".encode("utf-8")
        ).hexdigest()
        totp_action_allowed = consume_rate_limit(
            totp_action_key, maximum=5, window_seconds=300, block_seconds=900
        )

    clear_totp_action_limit = False
    if request.method == "POST":
        with db_session() as db:
            user = db.execute("SELECT * FROM users WHERE id=? AND active=1", (g.user["id"],)).fetchone()
            if not user:
                abort(404)
            if action == "start_totp":
                secret = _base32_secret()
                db.execute("UPDATE users SET totp_secret=?, totp_enabled=0 WHERE id=?",
                           (encrypt_totp_secret(secret), g.user["id"]))
                insert_audit(db, "two_factor_setup_started", "user", g.user["id"], {},
                             actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Authenticator setup started. Add the secret shown below to your authenticator app, then verify a code.", "info")
            elif action == "confirm_totp":
                code = re.sub(r"\s+", "", request.form.get("code", ""))
                if not totp_action_allowed:
                    flash("Too many setup attempts. Wait 15 minutes before trying again.", "error")
                elif not user["totp_secret"] or not verify_totp(decrypt_totp_secret(user["totp_secret"]), code):
                    flash("The code did not match. Try the latest 6-digit code from your authenticator app.", "error")
                else:
                    db.execute("UPDATE users SET totp_enabled=1 WHERE id=?", (g.user["id"],))
                    insert_audit(db, "two_factor_enabled", "user", g.user["id"], {},
                                 actor_id=g.user["id"], actor_role=g.user["role"])
                    clear_totp_action_limit = True
                    flash("Two-factor authentication is now enabled.", "success")
            elif action == "disable_totp":
                password = request.form.get("current_password", "")
                code = re.sub(r"\s+", "", request.form.get("code", ""))
                stored_secret = decrypt_totp_secret(user["totp_secret"])
                if not totp_action_allowed:
                    flash("Too many attempts. Wait 15 minutes before trying again.", "error")
                elif not check_password_hash(user["password_hash"], password) or not verify_totp(stored_secret, code):
                    flash("Password or authenticator code is incorrect.", "error")
                else:
                    db.execute("UPDATE users SET totp_enabled=0, totp_secret='', session_version=session_version+1 WHERE id=?", (g.user["id"],))
                    session["session_version"] = int(user["session_version"]) + 1
                    insert_audit(db, "two_factor_disabled", "user", g.user["id"], {},
                                 actor_id=g.user["id"], actor_role=g.user["role"])
                    clear_totp_action_limit = True
                    flash("Two-factor authentication has been disabled.", "success")
            else:
                abort(400)
        # Clear only after the account update transaction has committed.
        if clear_totp_action_limit and totp_action_key:
            clear_rate_limit(totp_action_key)

    with db_session() as db:
        user = db.execute("SELECT username, totp_secret, totp_enabled FROM users WHERE id=?", (g.user["id"],)).fetchone()
    pending_secret = decrypt_totp_secret(user["totp_secret"]) if user["totp_secret"] and not user["totp_enabled"] else ""
    view_user = {"username": user["username"], "totp_enabled": user["totp_enabled"], "totp_secret": pending_secret}
    uri = totp_uri(pending_secret, user["username"]) if pending_secret else ""
    return render_template("account_security.html", user=view_user, totp_uri=uri)


@app.route("/notifications")
@login_required
def notifications_page():
    with db_session() as db:
        rows = db.execute("SELECT * FROM user_notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 100", (g.user["id"],)).fetchall()
    return render_template("notifications.html", notifications=rows)


@app.get("/api/notifications/poll")
@login_required
def notification_poll():
    """Return new in-app notifications for the lightweight top-bar toast poller."""
    baseline = request.args.get("baseline", "0") == "1"
    try:
        after_id = max(0, int(request.args.get("after_id", "0")))
    except (TypeError, ValueError):
        abort(400)
    with db_session() as db:
        if baseline:
            latest_id = db.execute("SELECT COALESCE(MAX(id), 0) AS latest_id FROM user_notifications WHERE user_id=?", (g.user["id"],)).fetchone()["latest_id"]
            rows = []
        else:
            rows = db.execute(
                "SELECT id, title, message, link, created_at FROM user_notifications WHERE user_id=? AND id>? ORDER BY id LIMIT 20",
                (g.user["id"], after_id),
            ).fetchall()
            latest_id = rows[-1]["id"] if rows else after_id
        unread_count = db.execute("SELECT COUNT(*) AS n FROM user_notifications WHERE user_id=? AND is_read=0", (g.user["id"],)).fetchone()["n"]
    return {"notifications": [dict(row) for row in rows], "latest_id": latest_id, "unread_count": unread_count}


@app.post("/notifications/<int:notification_id>/read")
@login_required
def notification_mark_read(notification_id: int):
    with db_session() as db:
        result = db.execute("UPDATE user_notifications SET is_read=1 WHERE id=? AND user_id=?", (notification_id, g.user["id"]))
        if result.rowcount == 0:
            abort(404)
        note = db.execute("SELECT link FROM user_notifications WHERE id=?", (notification_id,)).fetchone()
    target = note["link"] if note and note["link"].startswith("/") else url_for("notifications_page")
    return redirect(target)


@app.post("/notifications/read-all")
@login_required
def notifications_mark_all_read():
    with db_session() as db:
        db.execute("UPDATE user_notifications SET is_read=1 WHERE user_id=?", (g.user["id"],))
    flash("All notifications marked as read.", "success")
    return redirect(url_for("notifications_page"))


@app.route("/support", methods=["GET", "POST"])
@login_required
def support_page():
    is_manager = g.user["role"] in {"admin", "executive"}
    if request.method == "POST":
        title = request.form.get("title", "").strip()[:160]
        description = request.form.get("description", "").strip()[:4000]
        category = request.form.get("category", "General")
        priority = request.form.get("priority", "Normal")
        if category not in {"General", "Attendance", "Meetings", "Tasks", "Inventory", "Startup", "Technical", "Privacy / account data"}:
            category = "General"
        if priority not in {"Low", "Normal", "High"}:
            priority = "Normal"
        if not title or not description:
            flash("Enter a title and describe the support you need.", "error")
        else:
            with db_session() as db:
                cursor = db.execute("INSERT INTO support_tickets (title, description, category, priority, status, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, 'Open', ?, ?, ?) RETURNING id",
                                    (title, description, category, priority, g.user["id"], now_text(), now_text()))
                ticket_id = cursor.fetchone()["id"]
                db.execute("INSERT INTO support_ticket_events (ticket_id, actor_user_id, event_type, new_status, note, created_at) VALUES (?, ?, 'created', 'Open', 'Request submitted', ?)",
                           (ticket_id, g.user["id"], now_text()))
            notify_roles({"admin", "executive"}, "New support request", f"{g.user['full_name']} submitted: {title}", url_for("support_ticket_detail", ticket_id=ticket_id))
            write_audit("support_ticket_created", "ticket", ticket_id, {"category": category, "priority": priority}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Your support request has been submitted.", "success")
            return redirect(url_for("support_ticket_detail", ticket_id=ticket_id))
    with db_session() as db:
        if is_manager:
            tickets = db.execute("SELECT t.*, u.full_name AS creator_name, u.role AS creator_role FROM support_tickets t JOIN users u ON u.id=t.created_by ORDER BY CASE t.status WHEN 'Open' THEN 0 WHEN 'In Progress' THEN 1 ELSE 2 END, t.updated_at DESC").fetchall()
        else:
            tickets = db.execute("SELECT t.*, u.full_name AS creator_name, u.role AS creator_role FROM support_tickets t JOIN users u ON u.id=t.created_by WHERE t.created_by=? ORDER BY t.updated_at DESC", (g.user["id"],)).fetchall()
    return render_template("support.html", tickets=tickets, is_manager=is_manager)


@app.route("/support/<int:ticket_id>", methods=["GET", "POST"])
@login_required
def support_ticket_detail(ticket_id: int):
    is_manager = g.user["role"] in {"admin", "executive"}
    with db_session() as db:
        ticket = db.execute("SELECT t.*, creator.full_name AS creator_name, creator.role AS creator_role, assigned.full_name AS assignee_name FROM support_tickets t JOIN users creator ON creator.id=t.created_by LEFT JOIN users assigned ON assigned.id=t.assigned_to WHERE t.id=?", (ticket_id,)).fetchone()
        if not ticket:
            abort(404)
        if not is_manager and ticket["created_by"] != g.user["id"]:
            abort(404)
        if request.method == "POST":
            action = request.form.get("action", "comment")
            if action == "comment":
                comment = request.form.get("comment", "").strip()[:4000]
                if not comment:
                    flash("Write a comment before submitting.", "error")
                else:
                    db.execute("INSERT INTO support_ticket_comments (ticket_id, user_id, comment, created_at) VALUES (?, ?, ?, ?)",
                               (ticket_id, g.user["id"], comment, now_text()))
                    db.execute("INSERT INTO support_ticket_events (ticket_id, actor_user_id, event_type, old_status, new_status, old_assigned_to, new_assigned_to, note, created_at) VALUES (?, ?, 'comment', ?, ?, ?, ?, 'Comment added', ?)",
                               (ticket_id, g.user["id"], ticket["status"], ticket["status"], ticket["assigned_to"], ticket["assigned_to"], now_text()))
                    db.execute("UPDATE support_tickets SET updated_at=? WHERE id=?", (now_text(), ticket_id))
                    recipient_ids = set()
                    if g.user["id"] != ticket["created_by"]:
                        recipient_ids.add(ticket["created_by"])
                    elif ticket["assigned_to"]:
                        recipient_ids.add(ticket["assigned_to"])
                    if is_manager and ticket["created_by"] != g.user["id"]:
                        recipient_ids.add(ticket["created_by"])
                    for recipient_id in recipient_ids:
                        insert_notification(db, recipient_id, f"Update on request #{ticket_id}", f"{g.user['full_name']} added a comment.", url_for("support_ticket_detail", ticket_id=ticket_id))
                    insert_audit(db, "support_ticket_comment_added", "ticket", ticket_id, {}, actor_id=g.user["id"], actor_role=g.user["role"])
                    flash("Comment added.", "success")
            elif action == "update" and is_manager:
                status = request.form.get("status", ticket["status"])
                if status not in {"Open", "In Progress", "Waiting", "Resolved", "Closed"}:
                    abort(400)
                assigned_raw = request.form.get("assigned_to", "").strip()
                assigned_to = None
                if assigned_raw:
                    try:
                        assigned_to = int(assigned_raw)
                    except ValueError:
                        abort(400)
                    valid = db.execute("SELECT id FROM users WHERE id=? AND active=1 AND role IN ('admin','executive')", (assigned_to,)).fetchone()
                    if not valid:
                        abort(400)
                db.execute("UPDATE support_tickets SET status=?, assigned_to=?, updated_at=? WHERE id=?", (status, assigned_to, now_text(), ticket_id))
                if status != ticket["status"] or assigned_to != ticket["assigned_to"]:
                    db.execute("INSERT INTO support_ticket_events (ticket_id, actor_user_id, event_type, old_status, new_status, old_assigned_to, new_assigned_to, note, created_at) VALUES (?, ?, 'updated', ?, ?, ?, ?, 'Request details updated', ?)",
                               (ticket_id, g.user["id"], ticket["status"], status, ticket["assigned_to"], assigned_to, now_text()))
                insert_notification(db, ticket["created_by"], f"Request #{ticket_id} updated", f"Your request status is now {status}.", url_for("support_ticket_detail", ticket_id=ticket_id))
                insert_audit(db, "support_ticket_updated", "ticket", ticket_id, {"status": status, "assigned_to": assigned_to}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Support request updated.", "success")
            else:
                abort(403)
            return redirect(url_for("support_ticket_detail", ticket_id=ticket_id))
        comments = db.execute("SELECT c.*, u.full_name, u.role, u.profile_photo FROM support_ticket_comments c JOIN users u ON u.id=c.user_id WHERE c.ticket_id=? ORDER BY c.created_at", (ticket_id,)).fetchall()
        events = db.execute("SELECT e.*, actor.full_name AS actor_name, old_user.full_name AS old_assignee_name, new_user.full_name AS new_assignee_name FROM support_ticket_events e LEFT JOIN users actor ON actor.id=e.actor_user_id LEFT JOIN users old_user ON old_user.id=e.old_assigned_to LEFT JOIN users new_user ON new_user.id=e.new_assigned_to WHERE e.ticket_id=? ORDER BY e.created_at, e.id", (ticket_id,)).fetchall()
        managers = db.execute("SELECT id, full_name FROM users WHERE active=1 AND role IN ('admin','executive') ORDER BY full_name").fetchall() if is_manager else []
    return render_template("support_ticket_detail.html", ticket=ticket, comments=comments, events=events, is_manager=is_manager, managers=managers)


@app.route("/help", methods=["GET", "POST"])
@login_required
def help_center():
    query = request.args.get("q", "").strip()[:100]
    with db_session() as db:
        if query:
            pattern = f"%{query}%"
            articles = db.execute("SELECT * FROM knowledge_articles WHERE title LIKE ? OR category LIKE ? OR body LIKE ? ORDER BY category, title", (pattern, pattern, pattern)).fetchall()
        else:
            articles = db.execute("SELECT * FROM knowledge_articles ORDER BY category, title").fetchall()
    return render_template("help_center.html", articles=articles, query=query)


@app.route("/help/new", methods=["GET", "POST"])
@admin_or_executive_required
def help_article_new():
    if request.method == "POST":
        title = request.form.get("title", "").strip()[:160]
        category = request.form.get("category", "General").strip()[:80]
        body = request.form.get("body", "").strip()[:10000]
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:120]
        if not title or not body or not slug:
            flash("Enter an article title and content.", "error")
        else:
            try:
                with db_session() as db:
                    db.execute("INSERT INTO knowledge_articles (title, slug, category, body, updated_at, created_by) VALUES (?, ?, ?, ?, ?, ?)",
                               (title, slug, category, body, now_text(), g.user["id"]))
                write_audit("knowledge_article_created", "article", slug, {}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Help article published.", "success")
                return redirect(url_for("help_center"))
            except Exception:
                flash("An article with a similar title may already exist. Change the title and try again.", "error")
    return render_template("help_article_form.html")


def store_document_upload(file_storage) -> tuple[str, str]:
    original = secure_filename(file_storage.filename or "")
    if not original or not allowed_file(original):
        raise ValueError("This document type is not allowed.")
    suffix = Path(original).suffix.lower()
    content = file_storage.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise ValueError("Choose a document first.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Documents must be 10 MB or smaller.")
    stored = f"{uuid.uuid4().hex}{suffix}"
    if DATABASE_URL:
        key = f"documents/{stored}"
        storage_upload(key, content, file_storage.mimetype or "application/octet-stream")
    else:
        key = stored
        (UPLOAD_DIR / stored).write_bytes(content)
    return original, key


def document_visible_to_role(scope: str, role: str) -> bool:
    if scope == "all":
        return True
    if scope == "staff":
        return role in {"admin", "executive", "intern"}
    return scope == role


@app.route("/documents", methods=["GET", "POST"])
@login_required
def documents_page():
    can_upload = g.user["role"] in {"admin", "executive"}
    if request.method == "POST":
        if not can_upload:
            abort(403)
        title = request.form.get("title", "").strip()[:160]
        scope = request.form.get("access_scope", "all")
        file_storage = request.files.get("document")
        if scope not in {"all", "staff", "intern", "executive", "founder", "mentor"}:
            scope = "all"
        if not title:
            flash("Enter a document title.", "error")
        elif not file_storage or not file_storage.filename:
            flash("Choose a file to upload.", "error")
        else:
            try:
                original, stored = store_document_upload(file_storage)
                with db_session() as db:
                    cursor = db.execute("INSERT INTO shared_documents (title, upload_name, stored_name, access_scope, uploaded_by, created_at) VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
                                        (title, original, stored, scope, g.user["id"], now_text()))
                    doc_id = cursor.fetchone()["id"]
                write_audit("document_uploaded", "document", doc_id, {"title": title, "scope": scope}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Document uploaded.", "success")
                return redirect(url_for("documents_page"))
            except Exception as exc:
                app.logger.exception("Document upload failed")
                flash(str(exc) if isinstance(exc, ValueError) else "Document upload failed. Check storage configuration.", "error")
    with db_session() as db:
        rows = db.execute("SELECT d.*, u.full_name AS uploader_name FROM shared_documents d LEFT JOIN users u ON u.id=d.uploaded_by ORDER BY d.created_at DESC").fetchall()
    documents = [row for row in rows if document_visible_to_role(row["access_scope"], g.user["role"]) or row["uploaded_by"] == g.user["id"]]
    return render_template("documents.html", documents=documents, can_upload=can_upload)


@app.get("/documents/<int:document_id>/download")
@login_required
def document_download(document_id: int):
    with db_session() as db:
        record = db.execute("SELECT * FROM shared_documents WHERE id=?", (document_id,)).fetchone()
    if not record:
        abort(404)
    if not document_visible_to_role(record["access_scope"], g.user["role"]) and record["uploaded_by"] != g.user["id"]:
        abort(404)
    try:
        content = storage_download(record["stored_name"])
    except Exception:
        app.logger.exception("Shared document download failed")
        abort(404)
    response = send_file(BytesIO(content), as_attachment=True, download_name=record["upload_name"],
                        mimetype=mimetypes.guess_type(record["upload_name"])[0] or "application/octet-stream")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.post("/documents/<int:document_id>/delete")
@admin_or_executive_required
def document_delete(document_id: int):
    with db_session() as db:
        row = db.execute("SELECT stored_name FROM shared_documents WHERE id=?", (document_id,)).fetchone()
        if not row:
            abort(404)
        db.execute("DELETE FROM shared_documents WHERE id=?", (document_id,))
    try:
        storage_delete(row["stored_name"])
    except Exception:
        app.logger.warning("Could not delete shared document file %s", document_id)
    write_audit("document_deleted", "document", document_id, {}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Document deleted.", "success")
    return redirect(url_for("documents_page"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    today = today_text()
    with db_session() as db:
        # Scalar subqueries fetch all KPI counts in one database round trip.
        metrics = db.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM users WHERE role='intern' AND active=1) AS interns, "
            "(SELECT COUNT(*) FROM users WHERE role='executive' AND active=1) AS executives, "
            "(SELECT COUNT(*) FROM attendance WHERE work_date=? AND check_in IS NOT NULL) AS present, "
            "(SELECT COUNT(*) FROM reports WHERE work_date=?) AS reports, "
            "(SELECT COUNT(*) FROM tasks WHERE status NOT IN ('Completed')) AS open_tasks, "
            "(SELECT COUNT(*) FROM tasks) AS total_tasks, "
            "(SELECT COUNT(*) FROM startups WHERE status='Active') AS active_startups, "
            "(SELECT COUNT(*) FROM startup_milestones WHERE due_date<>'' AND due_date<? AND status<>'Completed') AS overdue_milestones, "
            "(SELECT COUNT(*) FROM startup_requirements WHERE "
            "(COALESCE(request_type,'support')<>'social_media_post' AND status IN ('New','In Review')) "
            "OR (request_type='social_media_post' AND status IN ('Pending Approval','In Review'))) AS pending_startup_requirements, "
            "(SELECT COUNT(*) FROM startup_meeting_requests WHERE status='Pending') AS pending_meeting_requests, "
            "(SELECT COUNT(*) FROM users WHERE role='mentor' AND active=1) AS active_mentors, "
            "(SELECT COUNT(*) FROM startups WHERE status='Active' AND mentor_id IS NOT NULL) AS mentored_startups, "
            "(SELECT COUNT(*) FROM startups WHERE status='Active' AND mentor_id IS NULL) AS unassigned_startups, "
            "(SELECT COUNT(*) FROM leave_requests WHERE status='Pending') AS pending_leave_requests, "
            "(SELECT COUNT(*) FROM users u LEFT JOIN staff_identity_documents sid ON sid.user_id=u.id WHERE u.active=1 AND u.role IN ('intern','executive') AND sid.user_id IS NULL) AS pending_staff_identity_documents, "
            "(SELECT COALESCE(SUM(CASE WHEN lr.day_part='Full day' THEN 1.0 ELSE 0.5 END),0) FROM leave_requests lr JOIN users u ON u.id=lr.requester_id WHERE lr.status='Approved' AND u.active=1 AND u.role IN ('intern','executive') AND lr.start_date<=? AND lr.end_date>=?) AS on_leave_today, "
            "(SELECT COUNT(DISTINCT lr.requester_id) FROM leave_requests lr JOIN users u ON u.id=lr.requester_id WHERE lr.status='Approved' AND u.active=1 AND u.role IN ('intern','executive') AND lr.start_date<=? AND lr.end_date>=?) AS leave_people_today",
            (today, today, today, today, today, today, today),
        ).fetchone()
        interns = metrics["interns"]
        executives = metrics["executives"]
        present = metrics["present"]
        reports = metrics["reports"]
        open_tasks = metrics["open_tasks"]
        total_tasks = metrics["total_tasks"]
        active_startups = metrics["active_startups"]
        overdue_milestones = metrics["overdue_milestones"]
        pending_startup_requirements = metrics["pending_startup_requirements"]
        pending_meeting_requests = metrics["pending_meeting_requests"]
        active_mentors = metrics["active_mentors"]
        mentored_startups = metrics["mentored_startups"]
        unassigned_startups = metrics["unassigned_startups"]
        pending_leave_requests = metrics["pending_leave_requests"]
        pending_staff_identity_documents = metrics["pending_staff_identity_documents"]
        on_leave_today = float(metrics["on_leave_today"] or 0)
        leave_people_today = int(metrics["leave_people_today"] or 0)

        task_status_rows = db.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status").fetchall()
        task_status_counts = {row["status"]: row["n"] for row in task_status_rows}
        completed_tasks = task_status_counts.get("Completed", 0)
        total_staff = interns + executives
        expected_staff = max(total_staff - on_leave_today, 0)
        attendance_rate = min(100, round((present / expected_staff) * 100)) if expected_staff else 0
        report_rate = round((reports / total_staff) * 100) if total_staff else 0
        stage_rows = db.execute(
            "SELECT COALESCE(NULLIF(TRIM(stage), ''), 'Not set') AS stage, COUNT(*) AS n "
            "FROM startups WHERE status<>'Archived' GROUP BY COALESCE(NULLIF(TRIM(stage), ''), 'Not set')"
        ).fetchall()
        startup_stage_counts = {row["stage"]: row["n"] for row in stage_rows}
        sector_rows = db.execute(
            "SELECT COALESCE(NULLIF(TRIM(sector), ''), 'Other') AS sector, COUNT(*) AS n "
            "FROM startups WHERE status<>'Archived' GROUP BY COALESCE(NULLIF(TRIM(sector), ''), 'Other') "
            "ORDER BY n DESC, sector LIMIT 6"
        ).fetchall()
        upcoming = db.execute("SELECT * FROM meetings WHERE meeting_date >= ? AND status='Scheduled' ORDER BY meeting_date, start_time LIMIT 6", (today,)).fetchall()
        recent_reports = db.execute("SELECT r.*, u.full_name FROM reports r JOIN users u ON u.id=r.user_id ORDER BY r.submitted_at DESC LIMIT 5").fetchall()
    journey_stages = ["Idea", "Validation", "Prototype", "MVP", "Pilot", "Revenue", "Growth"]
    return render_template("admin_dashboard.html", interns=interns, executives=executives, present=present, reports=reports,
                           open_tasks=open_tasks, active_startups=active_startups, overdue_milestones=overdue_milestones,
                           upcoming=upcoming, recent_reports=recent_reports,
                           pending_startup_requirements=pending_startup_requirements,
                           pending_meeting_requests=pending_meeting_requests, active_mentors=active_mentors,
                           mentored_startups=mentored_startups, unassigned_startups=unassigned_startups,
                           startup_stage_counts=startup_stage_counts, journey_stages=journey_stages,
                           sector_rows=sector_rows, total_staff=total_staff, attendance_rate=attendance_rate,
                           report_rate=report_rate, total_tasks=total_tasks, completed_tasks=completed_tasks,
                           task_status_counts=task_status_counts, pending_leave_requests=pending_leave_requests,
                           pending_staff_identity_documents=pending_staff_identity_documents,
                           on_leave_today=on_leave_today, leave_people_today=leave_people_today, expected_staff=expected_staff)


def permanently_delete_staff_account(user_id: int, expected_role: str) -> tuple[bool, str, int]:
    """Permanently delete one Intern/Executive account and its personal records.

    Re-authenticates the Admin and requires the target username to be typed exactly.
    Operational records created by the staff member are retained with creator links
    cleared; personal attendance/reports/leave/profile data and assigned tasks are
    deleted. The deletion is blocked while issued inventory remains outstanding.
    Uploaded personal files are deleted from storage after the DB transaction commits.
    """
    if expected_role not in {"intern", "executive"}:
        abort(404)

    confirm_username = request.form.get("confirm_username", "").strip()
    admin_password = request.form.get("admin_password", "")
    admin_id = int(g.user["id"])
    storage_paths: list[str] = []
    deleted_counts: dict[str, int] = {}
    with db_session() as db:
        target = db.execute(
            "SELECT id, username, full_name, role, profile_photo FROM users WHERE id=? AND role=?",
            (user_id, expected_role),
        ).fetchone()
        if not target:
            abort(404)

        admin = db.execute(
            "SELECT password_hash FROM users WHERE id=? AND role='admin' AND active=1",
            (admin_id,),
        ).fetchone()
        if not admin or not check_password_hash(admin["password_hash"], admin_password):
            return False, "Admin password is incorrect. No records were deleted.", 0
        if not hmac.compare_digest(confirm_username.casefold(), str(target["username"]).casefold()):
            return False, "The username confirmation did not match. No records were deleted.", 0

        outstanding_inventory = db.execute(
            "SELECT COUNT(*) AS n FROM inventory_assignments WHERE user_id=? AND returned_quantity < quantity",
            (user_id,),
        ).fetchone()["n"]
        if int(outstanding_inventory or 0) > 0:
            return False, (
                f"This account still has {int(outstanding_inventory)} outstanding inventory assignment(s). "
                "Return the issued items before permanently deleting the account."
            ), 0

        if target["profile_photo"]:
            storage_paths.append(str(target["profile_photo"]))
        storage_paths.extend(
            str(row["stored_name"]) for row in db.execute(
                "SELECT stored_name FROM staff_identity_documents WHERE user_id=? AND COALESCE(stored_name,'')<>''",
                (user_id,),
            ).fetchall()
        )
        storage_paths.extend(
            str(row["stored_name"]) for row in db.execute(
                "SELECT stored_name FROM reports WHERE user_id=? AND COALESCE(stored_name,'')<>''",
                (user_id,),
            ).fetchall()
        )
        storage_paths.extend(
            str(row["attachment_path"]) for row in db.execute(
                "SELECT attachment_path FROM leave_requests WHERE requester_id=? AND COALESCE(attachment_path,'')<>''",
                (user_id,),
            ).fetchall()
        )

        # Preserve organization-wide meetings/startups/tasks created by this user,
        # but remove their creator association. Personal task assignments are deleted.
        db.execute("UPDATE meetings SET created_by=NULL WHERE created_by=?", (user_id,))
        db.execute("UPDATE startups SET created_by=NULL WHERE created_by=?", (user_id,))
        db.execute("UPDATE tasks SET created_by=NULL WHERE created_by=?", (user_id,))
        db.execute("UPDATE support_ticket_events SET old_assigned_to=NULL WHERE old_assigned_to=?", (user_id,))
        db.execute("UPDATE support_ticket_events SET new_assigned_to=NULL WHERE new_assigned_to=?", (user_id,))

        result = db.execute("DELETE FROM tasks WHERE assignee_id=?", (user_id,))
        deleted_counts["assigned_tasks"] = max(0, int(getattr(result, "rowcount", 0) or 0))
        result = db.execute("DELETE FROM attendance WHERE user_id=?", (user_id,))
        deleted_counts["attendance_records"] = max(0, int(getattr(result, "rowcount", 0) or 0))
        result = db.execute("DELETE FROM reports WHERE user_id=?", (user_id,))
        deleted_counts["daily_reports"] = max(0, int(getattr(result, "rowcount", 0) or 0))
        result = db.execute("DELETE FROM leave_requests WHERE requester_id=?", (user_id,))
        deleted_counts["leave_requests"] = max(0, int(getattr(result, "rowcount", 0) or 0))

        # Remove audit entries that directly identify this user as an entity.
        # Other operational audit events remain, with their actor FK set to NULL
        # by the users FK, preserving a minimally identifying audit history.
        db.execute(
            "DELETE FROM audit_logs WHERE entity_type='user' AND entity_id=?",
            (str(user_id),),
        )

        deleted_user = db.execute(
            "DELETE FROM users WHERE id=? AND role=?",
            (user_id, expected_role),
        )
        if int(getattr(deleted_user, "rowcount", 0) or 0) != 1:
            raise RuntimeError("Staff account deletion did not remove exactly one user record.")

        insert_audit(
            db, "staff_account_permanently_deleted", "staff_account", f"{expected_role}:{user_id}",
            {
                "role": expected_role,
                "permanently_deleted": True,
                "attendance_records_deleted": deleted_counts["attendance_records"],
                "daily_reports_deleted": deleted_counts["daily_reports"],
                "leave_requests_deleted": deleted_counts["leave_requests"],
                "assigned_tasks_deleted": deleted_counts["assigned_tasks"],
                "personal_storage_files_cleanup_pending": len(set(storage_paths)),
                "username_or_name_retained": False,
            },
            actor_id=admin_id, actor_role="admin",
        )

    failed_storage_deletes = 0
    for stored_path in dict.fromkeys(storage_paths):
        try:
            storage_delete(stored_path)
        except FileNotFoundError:
            pass
        except Exception:
            failed_storage_deletes += 1
            app.logger.exception("Could not remove a staff personal file after permanent account deletion")

    if failed_storage_deletes:
        write_audit(
            "staff_account_storage_cleanup_incomplete", "staff_account", f"{expected_role}:{user_id}",
            {"failed_file_deletions": failed_storage_deletes}, actor_id=admin_id, actor_role="admin",
        )
        return True, (
            f"The {expected_role} account and database records were permanently deleted, "
            f"but {failed_storage_deletes} personal file(s) could not be removed from storage. Check server logs and private storage."
        ), failed_storage_deletes
    return True, f"The {expected_role} account and its personal records were permanently deleted.", 0


@app.route("/admin/interns", methods=["GET", "POST"])
@admin_required
def interns_page():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if not full_name or not username or len(password) < 12:
            flash("Enter the intern's name, username, and a password of at least 12 characters.", "error")
        else:
            try:
                with db_session() as db:
                    db.execute("INSERT INTO users (username, full_name, password_hash, role, created_at) VALUES (?, ?, ?, 'intern', ?)",
                               (username, full_name, generate_password_hash(password), now_text()))
                new_user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                write_audit("intern_account_created", "user", new_user["id"], {}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Intern account created.", "success")
                return redirect(url_for("interns_page"))
            except Exception as exc:
                if "unique" in str(exc).lower():
                    flash("That username is already in use.", "error")
                else:
                    raise
    with db_session() as db:
        interns = db.execute("SELECT u.id, u.username, u.full_name, u.active, u.created_at, sid.document_type AS aadhaar_document_type, sid.uploaded_at AS aadhaar_uploaded_at FROM users u LEFT JOIN staff_identity_documents sid ON sid.user_id=u.id WHERE u.role='intern' ORDER BY u.full_name").fetchall()
    return render_template("interns.html", interns=interns)


@app.post("/admin/interns/<int:user_id>/toggle")
@admin_required
def toggle_intern(user_id: int):
    with db_session() as db:
        user = db.execute("SELECT * FROM users WHERE id=? AND role='intern'", (user_id,)).fetchone()
        if not user:
            abort(404)
        new_active = 0 if user["active"] else 1
        db.execute("UPDATE users SET active=? WHERE id=?", (new_active, user_id))
    write_audit("intern_account_status_changed", "user", user_id, {"active": bool(new_active)}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Intern account status updated.", "success")
    return redirect(url_for("interns_page"))


@app.post("/admin/interns/<int:user_id>/delete")
@admin_required
def delete_intern_permanently(user_id: int):
    deleted, message, storage_failures = permanently_delete_staff_account(user_id, "intern")
    flash(message, "warning" if deleted and storage_failures else "success" if deleted else "error")
    return redirect(url_for("interns_page"))


@app.route("/admin/executives", methods=["GET", "POST"])
@admin_required
def executives_page():
    """Create and manage Executive accounts; their portal permissions mirror Interns."""
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if not full_name or not username or len(password) < 12:
            flash("Enter the executive's name, username, and a password of at least 12 characters.", "error")
        else:
            try:
                with db_session() as db:
                    db.execute(
                        "INSERT INTO users (username, full_name, password_hash, role, created_at) VALUES (?, ?, ?, 'executive', ?)",
                        (username, full_name, generate_password_hash(password), now_text()),
                    )
                new_user = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                write_audit("executive_account_created", "user", new_user["id"], {}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Executive account created.", "success")
                return redirect(url_for("executives_page"))
            except Exception as exc:
                if "unique" in str(exc).lower():
                    flash("That username is already in use.", "error")
                else:
                    raise
    with db_session() as db:
        executives = db.execute(
            "SELECT u.id, u.username, u.full_name, u.active, u.created_at, sid.document_type AS aadhaar_document_type, sid.uploaded_at AS aadhaar_uploaded_at "
            "FROM users u LEFT JOIN staff_identity_documents sid ON sid.user_id=u.id WHERE u.role='executive' ORDER BY u.full_name"
        ).fetchall()
    return render_template("executives.html", executives=executives)


@app.post("/admin/executives/<int:user_id>/toggle")
@admin_required
def toggle_executive(user_id: int):
    with db_session() as db:
        user = db.execute("SELECT id, active FROM users WHERE id=? AND role='executive'", (user_id,)).fetchone()
        if not user:
            abort(404)
        new_active = 0 if user["active"] else 1
        db.execute("UPDATE users SET active=? WHERE id=?", (new_active, user_id))
    write_audit("executive_account_status_changed", "user", user_id, {"active": bool(new_active)}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Executive account status updated.", "success")
    return redirect(url_for("executives_page"))


@app.post("/admin/executives/<int:user_id>/delete")
@admin_required
def delete_executive_permanently(user_id: int):
    deleted, message, storage_failures = permanently_delete_staff_account(user_id, "executive")
    flash(message, "warning" if deleted and storage_failures else "success" if deleted else "error")
    return redirect(url_for("executives_page"))


def _is_valid_iso_date(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except (TypeError, ValueError):
        return False


@app.route("/admin/startups")
@admin_or_executive_required
def startups_page():
    search = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "all")
    clauses, params = [], []
    if status in {"Active", "Paused", "Graduated", "Archived"}:
        clauses.append("s.status=?")
        params.append(status)
    if search:
        clauses.append("(LOWER(s.name) LIKE ? OR LOWER(s.sector) LIKE ? OR LOWER(s.founder_name) LIKE ?)")
        params.extend([f"%{search.lower()}%"] * 3)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with db_session() as db:
        startups = db.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM startup_milestones sm WHERE sm.startup_id=s.id) AS milestone_count, "
            "(SELECT COUNT(*) FROM startup_milestones sm WHERE sm.startup_id=s.id AND sm.status='Completed') AS completed_milestones, "
            "(SELECT COUNT(*) FROM meetings m WHERE m.startup_id=s.id) AS meeting_count, "
            "mentor.full_name AS mentor_name FROM startups s LEFT JOIN users mentor ON mentor.id=s.mentor_id "
            f"{where} ORDER BY CASE s.status WHEN 'Active' THEN 0 WHEN 'Paused' THEN 1 WHEN 'Graduated' THEN 2 ELSE 3 END, s.name",
            tuple(params),
        ).fetchall()
    return render_template("startups.html", startups=startups, search=search, selected_status=status)


@app.post("/admin/startups/<int:startup_id>/archive")
@admin_required
def archive_startup(startup_id: int):
    """Safely remove a startup from active operations without deleting its history."""
    with db_session() as db:
        startup = db.execute(
            "SELECT id, name, status FROM startups WHERE id=?", (startup_id,)
        ).fetchone()
        if not startup:
            abort(404)
        if startup["status"] == "Archived":
            flash("This startup is already archived.", "info")
            return redirect(url_for("startups_page", status="Archived"))

        founder_ids = [row["id"] for row in db.execute(
            "SELECT id FROM users WHERE role='founder' AND startup_id=? AND active=1 ORDER BY id",
            (startup_id,),
        ).fetchall()]
        db.execute("UPDATE startups SET status='Archived' WHERE id=?", (startup_id,))
        # Deactivate linked founder logins so archived startup users cannot continue
        # accessing or modifying the portal. Their accounts and all related history remain.
        db.execute(
            "UPDATE users SET active=0 WHERE role='founder' AND startup_id=? AND active=1",
            (startup_id,),
        )
        insert_audit(
            db, "startup_archived", "startup", startup_id,
            {"name": startup["name"], "founder_accounts_deactivated": len(founder_ids),
             "history_preserved": True},
            actor_id=g.user["id"], actor_role=g.user["role"],
        )
        for founder_id in founder_ids:
            insert_audit(
                db, "founder_account_deactivated_by_startup_archive", "user", founder_id,
                {"startup_id": startup_id}, actor_id=g.user["id"], actor_role=g.user["role"],
            )
    flash(
        f"{startup['name']} was archived. Founder access was deactivated; meetings, tasks, documents and history were preserved.",
        "success",
    )
    return redirect(url_for("startups_page", status="Archived"))


@app.post("/admin/startups/<int:startup_id>/delete")
@admin_required
def delete_startup_permanently(startup_id: int):
    """Permanently remove one startup and its startup-specific operational data.

    Founder login rows are deactivated and detached rather than deleted because
    attendance, reports, support history, or other user-linked records may exist.
    Startup profile documents and startup-meeting attachments are removed from
    configured file storage after the database transaction commits.
    """
    storage_paths: list[str] = []
    with db_session() as db:
        startup = db.execute(
            "SELECT id, name FROM startups WHERE id=?", (startup_id,)
        ).fetchone()
        if not startup:
            abort(404)

        storage_paths.extend(
            str(row["stored_name"]) for row in db.execute(
                "SELECT stored_name FROM startup_documents WHERE startup_id=? AND COALESCE(stored_name,'')<>''",
                (startup_id,),
            ).fetchall()
        )
        storage_paths.extend(
            str(row["stored_name"]) for row in db.execute(
                "SELECT a.stored_name FROM meeting_attachments a JOIN meetings m ON m.id=a.meeting_id "
                "WHERE m.startup_id=? AND COALESCE(a.stored_name,'')<>''",
                (startup_id,),
            ).fetchall()
        )
        founder_ids = [int(row["id"]) for row in db.execute(
            "SELECT id FROM users WHERE role='founder' AND startup_id=? ORDER BY id",
            (startup_id,),
        ).fetchall()]

        # Delete task records tied to this startup or to its startup meetings.
        deleted_task_result = db.execute(
            "DELETE FROM tasks WHERE startup_id=? OR meeting_id IN "
            "(SELECT id FROM meetings WHERE startup_id=?)",
            (startup_id, startup_id),
        )
        deleted_tasks = max(0, int(getattr(deleted_task_result, "rowcount", 0) or 0))

        # Remove request rows before meetings so scheduled_meeting_id links do not
        # leave dangling request records. The remaining children use FK cascades.
        delete_result = db.execute("DELETE FROM startup_meeting_requests WHERE startup_id=?", (startup_id,))
        deleted_meeting_requests = max(0, int(getattr(delete_result, "rowcount", 0) or 0))
        delete_result = db.execute("DELETE FROM startup_requirements WHERE startup_id=?", (startup_id,))
        deleted_requirements = max(0, int(getattr(delete_result, "rowcount", 0) or 0))
        delete_result = db.execute("DELETE FROM startup_milestones WHERE startup_id=?", (startup_id,))
        deleted_milestones = max(0, int(getattr(delete_result, "rowcount", 0) or 0))
        delete_result = db.execute("DELETE FROM startup_documents WHERE startup_id=?", (startup_id,))
        deleted_documents = max(0, int(getattr(delete_result, "rowcount", 0) or 0))
        delete_result = db.execute("DELETE FROM startup_founders WHERE startup_id=?", (startup_id,))
        deleted_founders = max(0, int(getattr(delete_result, "rowcount", 0) or 0))

        db.execute("DELETE FROM meeting_attendance WHERE meeting_id IN "
                   "(SELECT id FROM meetings WHERE startup_id=?)", (startup_id,))
        db.execute("DELETE FROM meeting_attendees WHERE meeting_id IN "
                   "(SELECT id FROM meetings WHERE startup_id=?)", (startup_id,))
        db.execute("DELETE FROM meeting_attachments WHERE meeting_id IN "
                   "(SELECT id FROM meetings WHERE startup_id=?)", (startup_id,))
        deleted_meeting_result = db.execute("DELETE FROM meetings WHERE startup_id=?", (startup_id,))
        deleted_meetings = max(0, int(getattr(deleted_meeting_result, "rowcount", 0) or 0))

        # Invalidate active founder sessions. Keep the independent user records
        # to avoid destroying attendance/report history unrelated to the startup.
        db.execute(
            "UPDATE users SET active=0, startup_id=NULL, session_version=COALESCE(session_version, 1)+1 "
            "WHERE role='founder' AND startup_id=?",
            (startup_id,),
        )

        # Clear old startup-specific audit payloads that may contain its name,
        # then retain a minimal deletion event without the startup's name or data.
        db.execute("DELETE FROM audit_logs WHERE entity_type='startup' AND entity_id=?", (str(startup_id),))
        startup_delete_result = db.execute("DELETE FROM startups WHERE id=?", (startup_id,))
        if getattr(startup_delete_result, "rowcount", 0) != 1:
            raise RuntimeError("Startup deletion did not remove exactly one startup record.")

        insert_audit(
            db, "startup_permanently_deleted", "startup", startup_id,
            {
                "permanently_deleted": True,
                "related_meetings_deleted": deleted_meetings,
                "related_tasks_deleted": deleted_tasks,
                "milestones_deleted": deleted_milestones,
                "requirements_deleted": deleted_requirements,
                "meeting_requests_deleted": deleted_meeting_requests,
                "founder_profile_rows_deleted": deleted_founders,
                "startup_document_rows_deleted": deleted_documents,
                "linked_founder_accounts_deactivated": len(founder_ids),
                "startup_name_retained": False,
            },
            actor_id=g.user["id"], actor_role=g.user["role"],
        )

    failed_storage_deletes = 0
    for stored_path in dict.fromkeys(storage_paths):
        try:
            storage_delete(stored_path)
        except Exception:
            failed_storage_deletes += 1
            app.logger.exception("Could not remove a startup file from storage after permanent deletion")

    if failed_storage_deletes:
        try:
            write_audit(
                "startup_delete_storage_cleanup_incomplete", "startup", startup_id,
                {"failed_file_deletions": failed_storage_deletes},
                actor_id=g.user["id"], actor_role=g.user["role"],
            )
        except Exception:
            app.logger.exception("Could not record startup storage cleanup failure")
        flash(
            f"Startup deleted from the database, but {failed_storage_deletes} stored file(s) could not be removed. Check server logs and private storage.",
            "warning",
        )
    else:
        flash("Startup and its startup-specific database records were permanently deleted.", "success")
    return redirect(url_for("startups_page", status="all"))


@app.route("/admin/startups/new", methods=["GET", "POST"])
@admin_or_executive_required
def new_startup():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        sector = request.form.get("sector", "").strip()
        stage = request.form.get("stage", "").strip()
        founder_name = request.form.get("founder_name", "").strip()
        founder_email = request.form.get("founder_email", "").strip().lower()
        summary = request.form.get("summary", "").strip()
        if not name:
            flash("Enter the startup or company name.", "error")
        elif founder_email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", founder_email):
            flash("Enter a valid founder email address.", "error")
        else:
            with db_session() as db:
                cursor = db.execute(
                    "INSERT INTO startups (name, sector, stage, founder_name, founder_email, status, summary, created_by, created_at) VALUES (?, ?, ?, ?, ?, 'Active', ?, ?, ?) RETURNING id",
                    (name, sector, stage, founder_name, founder_email, summary, g.user["id"], now_text()),
                )
                startup_id = cursor.fetchone()["id"]
            write_audit("startup_created", "startup", startup_id, {"name": name}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Startup profile created.", "success")
            return redirect(url_for("admin_startup_profile", startup_id=startup_id))
    return render_template("startup_form.html")


@app.route("/admin/startups/<int:startup_id>", methods=["GET", "POST"])
@admin_or_executive_required
def startup_detail(startup_id: int):
    with db_session() as db:
        startup = db.execute("SELECT * FROM startups WHERE id=?", (startup_id,)).fetchone()
        if not startup:
            abort(404)
        if request.method == "POST":
            action = request.form.get("action", "add_milestone")
            if action == "assign_mentor":
                mentor_raw = request.form.get("mentor_id", "").strip()
                mentor_id = None
                if mentor_raw:
                    try:
                        mentor_id = int(mentor_raw)
                    except ValueError:
                        abort(400)
                    mentor = db.execute("SELECT id FROM users WHERE id=? AND role='mentor' AND active=1", (mentor_id,)).fetchone()
                    if not mentor:
                        flash("Choose an active mentor account or clear the assignment.", "error")
                        return redirect(url_for("startup_detail", startup_id=startup_id))
                db.execute("UPDATE startups SET mentor_id=? WHERE id=?", (mentor_id, startup_id))
                insert_audit(db, "startup_mentor_assigned", "startup", startup_id, {"mentor_id": mentor_id}, actor_id=g.user["id"], actor_role=g.user["role"])
                if mentor_id:
                    insert_notification(db, mentor_id, "Startup assigned to you", f"You have been assigned to {startup['name']}.", url_for("mentor_dashboard"))
                flash("Startup mentor assignment updated.", "success")
                return redirect(url_for("startup_detail", startup_id=startup_id))
            if action == "update_profile":
                name = request.form.get("name", "").strip()
                founder_email = request.form.get("founder_email", "").strip().lower()
                status = request.form.get("status", "Active")
                if status not in {"Active", "Paused", "Graduated", "Archived"}:
                    status = startup["status"]
                if not name or (founder_email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", founder_email)):
                    flash("Enter a startup name and a valid founder email.", "error")
                else:
                    db.execute("UPDATE startups SET name=?, sector=?, stage=?, founder_name=?, founder_email=?, status=?, summary=? WHERE id=?",
                               (name, request.form.get("sector", "").strip(), request.form.get("stage", "").strip(), request.form.get("founder_name", "").strip(), founder_email, status, request.form.get("summary", "").strip(), startup_id))
                    insert_audit(db, "startup_profile_updated", "startup", startup_id, {"name": name, "status": status}, actor_id=g.user["id"], actor_role=g.user["role"])
                    flash("Startup profile updated.", "success")
                return redirect(url_for("startup_detail", startup_id=startup_id))
            if g.user["role"] != "admin":
                abort(403)
            if action == "create_founder":
                existing_shared_account = db.execute("SELECT id FROM users WHERE role='founder' AND startup_id=? LIMIT 1", (startup_id,)).fetchone()
                if existing_shared_account:
                    flash("This startup already has its shared founder login. Both founders should use the same username and password.", "error")
                    return redirect(url_for("startup_detail", startup_id=startup_id))
                full_name = request.form.get("founder_full_name", "").strip() or f"{startup['name']} Founders"
                username = request.form.get("founder_username", "").strip().lower()
                password = request.form.get("founder_password", "")
                if not full_name or not username or len(password) < 12:
                    flash("Enter the founder name, username and a temporary password of at least 12 characters.", "error")
                else:
                    username_exists = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
                    if username_exists:
                        flash("That username is already in use.", "error")
                    else:
                        cursor = db.execute(
                            "INSERT INTO users (username, full_name, password_hash, role, active, created_at, startup_id) VALUES (?, ?, ?, 'founder', 1, ?, ?) RETURNING id",
                            (username, full_name, generate_password_hash(password), now_text(), startup_id),
                        )
                        founder_id = cursor.fetchone()["id"]
                        insert_audit(db, "founder_account_created", "user", founder_id, {"startup_id": startup_id}, actor_id=g.user["id"], actor_role=g.user["role"])
                        flash("Founder login created. Share the username and temporary password securely; ask the founder to change it after signing in.", "success")
                return redirect(url_for("startup_detail", startup_id=startup_id))
            title = request.form.get("title", "").strip()
            due_date = request.form.get("due_date", "").strip()
            description = request.form.get("description", "").strip()
            evidence_url = request.form.get("evidence_url", "").strip()
            if not title:
                flash("Enter a milestone title.", "error")
            elif due_date and not _is_valid_iso_date(due_date):
                flash("Enter a valid milestone due date.", "error")
            elif evidence_url and (urlparse(evidence_url).scheme not in {"http", "https"} or not urlparse(evidence_url).netloc):
                flash("Evidence link must be a valid HTTP or HTTPS URL.", "error")
            else:
                cursor = db.execute("INSERT INTO startup_milestones (startup_id, title, description, due_date, status, evidence_url, created_at, updated_at) VALUES (?, ?, ?, ?, 'Not Started', ?, ?, ?) RETURNING id",
                                    (startup_id, title, description, due_date, evidence_url, now_text(), now_text()))
                milestone_id = cursor.fetchone()["id"]
                insert_audit(db, "startup_milestone_created", "milestone", milestone_id, {"startup_id": startup_id, "title": title}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Milestone added.", "success")
            return redirect(url_for("startup_detail", startup_id=startup_id))
        startup = db.execute("SELECT * FROM startups WHERE id=?", (startup_id,)).fetchone()
        milestones = db.execute("SELECT * FROM startup_milestones WHERE startup_id=? ORDER BY CASE WHEN status='Completed' THEN 1 ELSE 0 END, CASE WHEN due_date='' THEN 1 ELSE 0 END, due_date, id", (startup_id,)).fetchall()
        meetings = db.execute("SELECT id, title, meeting_date, start_time, status, is_startup FROM meetings WHERE startup_id=? ORDER BY meeting_date DESC, start_time DESC LIMIT 8", (startup_id,)).fetchall()
        tasks = db.execute("SELECT t.id, t.title, t.due_date, t.status, COALESCE(NULLIF(t.manual_assignee_name,''), u.full_name) AS assignee_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id WHERE t.startup_id=? ORDER BY CASE WHEN t.status='Completed' THEN 1 ELSE 0 END, t.due_date LIMIT 8", (startup_id,)).fetchall()
        completed = sum(1 for row in milestones if row["status"] == "Completed")
        founder_users = db.execute("SELECT id, username, full_name, active, created_at FROM users WHERE role='founder' AND startup_id=? ORDER BY full_name", (startup_id,)).fetchall()
        mentors = db.execute("SELECT id, full_name FROM users WHERE role='mentor' AND active=1 ORDER BY full_name").fetchall()
        assigned_mentor = db.execute("SELECT id, full_name FROM users WHERE id=? AND role='mentor'", (startup["mentor_id"],)).fetchone() if startup["mentor_id"] else None
        profile_startup, profile_founders, profile_docs = load_startup_profile_form_data(db, startup_id)
        profile_missing = startup_profile_missing_fields(profile_startup, profile_founders, profile_docs)
    return render_template("startup_detail.html", startup=startup, milestones=milestones, meetings=meetings, tasks=tasks, completed=completed, founder_users=founder_users, mentors=mentors, assigned_mentor=assigned_mentor, profile_founders=profile_founders, profile_missing=profile_missing, profile_docs=profile_docs)


@app.route("/admin/startups/<int:startup_id>/profile", methods=["GET", "POST"])
@admin_or_executive_required
def admin_startup_profile(startup_id: int):
    """Optional richer profile editor for Admins and Executives."""
    with db_session() as db:
        startup, founders, docs = load_startup_profile_form_data(db, startup_id)
        if not startup:
            abort(404)
        if request.method == "POST":
            try:
                missing = save_startup_profile(db, startup_id, g.user["id"], g.user["role"], founder_required=False)
            except ValueError as exc:
                flash(str(exc), "error")
            else:
                insert_audit(db, "startup_extended_profile_updated", "startup", startup_id,
                             {"uploaded_documents": [key for key, _ in STARTUP_DOCUMENT_FIELDS if request.files.get(key) and request.files[key].filename]},
                             actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Optional startup profile details saved. The founder account still needs to complete the profile.", "success")
                return redirect(url_for("startup_detail", startup_id=startup_id))
            startup, founders, docs = load_startup_profile_form_data(db, startup_id)
    required_docs = startup_profile_required_documents(bool(startup.get("single_founder")), decrypt_startup_identifier(startup.get("tan_number_encrypted", "")), startup.get("udyog_aadhaar_number", ""), startup.get("startinup_certificate_number", ""))
    return render_template("startup_profile_form.html", startup=startup, founders=founders, docs=docs,
                           founder_mode=False, missing_fields=[], required_document_types=required_docs,
                           document_fields=STARTUP_DOCUMENT_FIELDS)


@app.route("/founder/profile", methods=["GET", "POST"])
@founder_required
def founder_complete_profile():
    """Mandatory company/founder profile shared by the startup's two co-founders."""
    with db_session() as db:
        startup, founders, docs = load_startup_profile_form_data(db, g.user["startup_id"])
        if not startup:
            abort(403)
        if request.method == "POST":
            try:
                missing = save_startup_profile(db, startup["id"], g.user["id"], g.user["role"], founder_required=True)
            except ValueError as exc:
                flash(str(exc), "error")
                missing = startup_profile_missing_fields(startup, founders, docs)
            else:
                insert_audit(db, "founder_startup_profile_saved", "startup", startup["id"],
                             {"complete": not bool(missing), "missing_count": len(missing)},
                             actor_id=g.user["id"], actor_role=g.user["role"])
                if not missing:
                    notify_roles({"admin", "executive"}, "Startup profile completed",
                                 f"{startup['name']} completed its startup profile.", url_for("startup_detail", startup_id=startup["id"]))
                    flash("Startup profile completed. Your founder portal is now unlocked.", "success")
                    return redirect(url_for("founder_dashboard"))
                flash("Your details were saved as a draft. Complete the remaining items below to unlock the founder portal.", "warning")
            startup, founders, docs = load_startup_profile_form_data(db, startup["id"])
        missing = startup_profile_missing_fields(startup, founders, docs)
    required_docs = startup_profile_required_documents(bool(startup.get("single_founder")), decrypt_startup_identifier(startup.get("tan_number_encrypted", "")), startup.get("udyog_aadhaar_number", ""), startup.get("startinup_certificate_number", ""))
    return render_template("startup_profile_form.html", startup=startup, founders=founders, docs=docs,
                           founder_mode=True, missing_fields=missing, required_document_types=required_docs,
                           document_fields=STARTUP_DOCUMENT_FIELDS)


@app.get("/startups/<int:startup_id>/documents/<int:document_id>")
@login_required
def startup_profile_document_download(startup_id: int, document_id: int):
    """Serve private startup documents only to Admin/Executive or the linked founder account."""
    if g.user["role"] not in {"admin", "executive"} and not (g.user["role"] == "founder" and g.user["startup_id"] == startup_id):
        abort(403)
    with db_session() as db:
        document = db.execute("SELECT * FROM startup_documents WHERE id=? AND startup_id=?", (document_id, startup_id)).fetchone()
    if not document:
        abort(404)
    try:
        content = storage_download(document["stored_name"])
    except FileNotFoundError:
        abort(404)
    return send_file(BytesIO(content), as_attachment=True, download_name=document["upload_name"],
                     mimetype=document["content_type"] or "application/octet-stream")


@app.post("/admin/startups/<int:startup_id>/milestones/<int:milestone_id>")
@admin_required
def update_startup_milestone(startup_id: int, milestone_id: int):
    status = request.form.get("status", "Not Started")
    if status not in {"Not Started", "In Progress", "Blocked", "Completed"}:
        abort(400)
    with db_session() as db:
        result = db.execute("UPDATE startup_milestones SET status=?, updated_at=? WHERE id=? AND startup_id=?", (status, now_text(), milestone_id, startup_id))
        if result.rowcount == 0:
            abort(404)
    write_audit("startup_milestone_status_changed", "milestone", milestone_id, {"startup_id": startup_id, "status": status}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Milestone status updated.", "success")
    return redirect(url_for("startup_detail", startup_id=startup_id))


@app.post("/admin/founders/<int:user_id>/toggle")
@admin_required
def toggle_founder(user_id: int):
    with db_session() as db:
        user = db.execute("SELECT * FROM users WHERE id=? AND role='founder'", (user_id,)).fetchone()
        if not user:
            abort(404)
        new_active = 0 if user["active"] else 1
        startup_id = user["startup_id"]
        if new_active and startup_id:
            another_active = db.execute(
                "SELECT id FROM users WHERE role='founder' AND startup_id=? AND active=1 AND id<>? LIMIT 1",
                (startup_id, user_id),
            ).fetchone()
            if another_active:
                flash("Another active Founder login already exists for this startup. Disable the duplicate before enabling this account.", "error")
                return redirect(url_for("startup_detail", startup_id=startup_id))
        db.execute("UPDATE users SET active=? WHERE id=?", (new_active, user_id))
    write_audit("founder_account_status_changed", "user", user_id, {"active": bool(new_active), "startup_id": startup_id}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Founder account status updated.", "success")
    return redirect(url_for("startup_detail", startup_id=startup_id))


@app.route("/admin/mentors", methods=["GET", "POST"])
@admin_required
def mentors_page():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()[:120]
        username = request.form.get("username", "").strip().lower()[:120]
        password = request.form.get("password", "")
        if not full_name or not username or len(password) < 12:
            flash("Enter a mentor name, username and password of at least 12 characters.", "error")
        else:
            try:
                with db_session() as db:
                    cursor = db.execute("INSERT INTO users (username, full_name, password_hash, role, active, created_at) VALUES (?, ?, ?, 'mentor', 1, ?) RETURNING id",
                                        (username, full_name, generate_password_hash(password), now_text()))
                    mentor_id = cursor.fetchone()["id"]
                write_audit("mentor_account_created", "user", mentor_id, {}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Mentor account created. Share the login details privately.", "success")
                return redirect(url_for("mentors_page"))
            except Exception as exc:
                if "unique" in str(exc).lower():
                    flash("That username is already in use.", "error")
                else:
                    raise
    with db_session() as db:
        mentors = db.execute(
            "SELECT u.id, u.username, u.full_name, u.active, "
            "(SELECT COUNT(*) FROM startups s WHERE s.mentor_id=u.id AND s.status<>'Archived') AS startup_count "
            "FROM users u WHERE u.role='mentor' ORDER BY u.full_name"
        ).fetchall()
    return render_template("mentors.html", mentors=mentors)


@app.post("/admin/mentors/<int:user_id>/toggle")
@admin_required
def toggle_mentor(user_id: int):
    with db_session() as db:
        mentor = db.execute("SELECT id, active FROM users WHERE id=? AND role='mentor'", (user_id,)).fetchone()
        if not mentor:
            abort(404)
        new_active = 0 if mentor["active"] else 1
        db.execute("UPDATE users SET active=? WHERE id=?", (new_active, user_id))
        if mentor["active"]:
            db.execute("UPDATE startups SET mentor_id=NULL WHERE mentor_id=?", (user_id,))
    write_audit("mentor_account_status_changed", "user", user_id, {"active": bool(new_active)}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Mentor account status updated. Disabled mentors have been unassigned from startups.", "success")
    return redirect(url_for("mentors_page"))


@app.route("/mentor")
@mentor_required
def mentor_dashboard():
    with db_session() as db:
        startups = db.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM startup_milestones sm WHERE sm.startup_id=s.id) AS milestone_count, "
            "(SELECT COUNT(*) FROM startup_milestones sm WHERE sm.startup_id=s.id AND sm.status='Completed') AS completed_milestones, "
            "(SELECT COUNT(*) FROM startup_requirements sr WHERE sr.startup_id=s.id AND sr.status IN ('New','In Review')) AS open_requirements "
            "FROM startups s WHERE s.mentor_id=? AND s.status<>'Archived' ORDER BY s.name",
            (g.user["id"],),
        ).fetchall()
    return render_template("mentor_dashboard.html", startups=startups)



# ------------------------------ Rent & Billing ------------------------------

RENT_PAYMENT_METHODS = ("NEFT", "RTGS", "IMPS", "UPI", "Bank Transfer", "Cheque", "Cash", "Other")
RENT_RECEIPT_MAX_BYTES = 10 * 1024 * 1024
RENT_RECEIPT_SIGNATURES = {
    ".pdf": ("application/pdf", lambda data: data.startswith(b"%PDF-")),
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".png": ("image/png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    ".webp": ("image/webp", lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP"),
}


def parse_rent_paise(raw_value: str, *, allow_zero: bool = False) -> int:
    """Parse a rupee amount into integer paise without floating-point rounding."""
    try:
        amount = Decimal(str(raw_value or "").replace(",", "").strip()).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise ValueError("Enter a valid amount in rupees.")
    if amount < 0 or (amount == 0 and not allow_zero) or amount > Decimal("100000000"):
        raise ValueError("Enter an amount within the allowed range.")
    return int(amount * 100)


def format_rent_amount(amount_paise: int | None) -> str:
    amount = Decimal(int(amount_paise or 0)) / Decimal(100)
    return f"₹{amount:,.2f}"


app.jinja_env.filters["inr"] = format_rent_amount


def rent_invoice_outstanding(invoice) -> int:
    return max(0, int(invoice["amount_paise"] or 0) + int(invoice["late_fee_applied_paise"] or 0) - int(invoice["paid_amount_paise"] or 0))


def update_rent_invoice_status(db, invoice_id: int) -> None:
    invoice = db.execute("SELECT * FROM rent_invoices WHERE id=?", (invoice_id,)).fetchone()
    if not invoice or invoice["status"] == "Cancelled":
        return
    total = int(invoice["amount_paise"] or 0) + int(invoice["late_fee_applied_paise"] or 0)
    paid = int(invoice["paid_amount_paise"] or 0)
    status = "Paid" if paid >= total else "Partially Paid" if paid > 0 else "Open"
    db.execute("UPDATE rent_invoices SET status=?, updated_at=? WHERE id=?", (status, now_text(), invoice_id))


def rent_startup_founders(db, startup_id: int) -> list[int]:
    return [int(row["id"]) for row in db.execute(
        "SELECT id FROM users WHERE role='founder' AND active=1 AND startup_id=? ORDER BY id", (startup_id,)
    ).fetchall()]


def rent_record_history(db, invoice_id: int, change_type: str, previous_data: dict, new_data: dict,
                        note: str = "", actor_id: int | None = None) -> None:
    db.execute(
        "INSERT INTO rent_invoice_history (invoice_id, changed_by, change_type, previous_data, new_data, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (invoice_id, actor_id, change_type, json.dumps(previous_data, ensure_ascii=False),
         json.dumps(new_data, ensure_ascii=False), note[:1000], now_text()),
    )


def apply_available_rent_credit(db, startup_id: int, invoice_id: int) -> int:
    """Apply unused advance credit to a newly created or increased invoice."""
    invoice = db.execute("SELECT * FROM rent_invoices WHERE id=?", (invoice_id,)).fetchone()
    if not invoice or not invoice["startup_id"] or invoice["status"] == "Cancelled":
        return 0
    balance_row = db.execute(
        "SELECT COALESCE(SUM(amount_paise), 0) AS balance FROM rent_credit_ledger WHERE startup_id=?",
        (startup_id,),
    ).fetchone()
    available = max(0, int(balance_row["balance"] or 0))
    outstanding = rent_invoice_outstanding(invoice)
    applied = min(available, outstanding)
    if applied <= 0:
        return 0
    stamp = now_text()
    db.execute(
        "INSERT INTO rent_payment_allocations (payment_id, invoice_id, amount_paise, allocation_source, created_at) VALUES (NULL, ?, ?, 'credit', ?)",
        (invoice_id, applied, stamp),
    )
    db.execute(
        "INSERT INTO rent_credit_ledger (startup_id, startup_name_snapshot, invoice_id, entry_type, amount_paise, note, created_by, created_at) VALUES (?, ?, ?, 'credit_applied', ?, ?, NULL, ?)",
        (startup_id, invoice["startup_name_snapshot"], invoice_id, -applied, f"Advance credit applied to rent period {invoice['period_start']} to {invoice['period_end']}", stamp),
    )
    db.execute("UPDATE rent_invoices SET paid_amount_paise=paid_amount_paise+?, updated_at=? WHERE id=?", (applied, stamp, invoice_id))
    update_rent_invoice_status(db, invoice_id)
    return applied


def apply_approved_rent_payment(db, payment) -> tuple[int, int]:
    """Allocate an approved receipt to oldest unpaid invoices; retain any excess as credit."""
    remaining = int(payment["amount_paise"])
    startup_id = int(payment["startup_id"])
    allocations = 0
    stamp = now_text()
    invoices = db.execute(
        "SELECT * FROM rent_invoices WHERE startup_id=? AND status<>'Cancelled' "
        "AND amount_paise+late_fee_applied_paise>paid_amount_paise "
        "ORDER BY period_start, due_date, id",
        (startup_id,),
    ).fetchall()
    for invoice in invoices:
        if remaining <= 0:
            break
        amount = min(remaining, rent_invoice_outstanding(invoice))
        if amount <= 0:
            continue
        db.execute(
            "INSERT INTO rent_payment_allocations (payment_id, invoice_id, amount_paise, allocation_source, created_at) VALUES (?, ?, ?, 'payment', ?)",
            (payment["id"], invoice["id"], amount, stamp),
        )
        db.execute("UPDATE rent_invoices SET paid_amount_paise=paid_amount_paise+?, updated_at=? WHERE id=?", (amount, stamp, invoice["id"]))
        update_rent_invoice_status(db, invoice["id"])
        remaining -= amount
        allocations += amount
    if remaining > 0:
        db.execute(
            "INSERT INTO rent_credit_ledger (startup_id, startup_name_snapshot, payment_id, entry_type, amount_paise, note, created_by, created_at) VALUES (?, ?, ?, 'advance_credit', ?, ?, ?, ?)",
            (startup_id, payment["startup_name_snapshot"], payment["id"], remaining,
             "Unallocated balance from an approved startup rent payment.", payment["reviewed_by"], stamp),
        )
    return allocations, remaining


def store_rent_receipt(file_storage, startup_id: int) -> tuple[str, str, str]:
    original = secure_filename(file_storage.filename or "")
    suffix = Path(original).suffix.lower()
    if not original or suffix not in RENT_RECEIPT_SIGNATURES:
        raise ValueError("Upload a payment receipt as PDF, JPG, PNG or WEBP.")
    content = file_storage.read(RENT_RECEIPT_MAX_BYTES + 1)
    if not content:
        raise ValueError("The selected payment receipt is empty.")
    if len(content) > RENT_RECEIPT_MAX_BYTES:
        raise ValueError("Payment receipts must be 10 MB or smaller.")
    content_type, signature_check = RENT_RECEIPT_SIGNATURES[suffix]
    if not signature_check(content):
        raise ValueError("The receipt file does not match its file type.")
    stored = f"rent-{startup_id}-{uuid.uuid4().hex}{suffix}"
    if DATABASE_URL:
        key = f"rent_receipts/{startup_id}/{stored}"
        storage_upload(key, content, content_type)
    else:
        key = stored
        (UPLOAD_DIR / stored).write_bytes(content)
    return original, key, content_type


def process_rent_reminders(current_day: date | None = None) -> dict[str, int]:
    """Send idempotent daily due-window reminders and apply configured cycle-end fees."""
    current_day = current_day or now_dt().date()
    current_text = current_day.isoformat()
    stats = {"reminders_sent": 0, "warnings_sent": 0, "late_fees_applied": 0}
    with db_session() as db:
        invoices = db.execute(
            "SELECT ri.*, COALESCE(s.name, ri.startup_name_snapshot) AS startup_name "
            "FROM rent_invoices ri LEFT JOIN startups s ON s.id=ri.startup_id "
            "WHERE ri.status<>'Cancelled' AND ri.startup_id IS NOT NULL "
            "ORDER BY ri.startup_id, ri.period_start, ri.due_date, ri.id LIMIT 1000"
        ).fetchall()
        # Pending submissions are provisional coverage, allocated oldest-period-first
        # just like an approved payment. Consume each startup's pending amount once.
        pending_rows = db.execute(
            "SELECT startup_id, COALESCE(SUM(amount_paise), 0) AS amount "
            "FROM rent_payments WHERE status='Pending' AND startup_id IS NOT NULL GROUP BY startup_id"
        ).fetchall()
        pending_remaining = {int(row["startup_id"]): max(0, int(row["amount"] or 0)) for row in pending_rows}
        for invoice in invoices:
            startup_id = int(invoice["startup_id"])
            founders = rent_startup_founders(db, startup_id)
            if not founders:
                continue
            outstanding = rent_invoice_outstanding(invoice)
            if outstanding <= 0:
                continue
            pending_for_startup = pending_remaining.get(startup_id, 0)
            pending_coverage = min(outstanding, pending_for_startup)
            pending_remaining[startup_id] = pending_for_startup - pending_coverage
            outstanding_after_pending = max(0, outstanding - pending_coverage)
            if outstanding_after_pending <= 0:
                continue
            due_day = date.fromisoformat(invoice["due_date"])
            period_end = date.fromisoformat(invoice["period_end"])
            days_from_due = (current_day - due_day).days

            configured_fee = int(invoice["late_fee_paise"] or 0)
            applied_fee = int(invoice["late_fee_applied_paise"] or 0)
            fee_date_reached = current_day >= period_end and current_day >= due_day + timedelta(days=5)
            # Do not penalise an invoice while a submitted receipt is awaiting review
            # and already covers its remaining balance.
            if configured_fee > applied_fee and fee_date_reached and outstanding_after_pending > 0:
                fee_to_apply = configured_fee - applied_fee
                fee_update = db.execute(
                    "UPDATE rent_invoices SET late_fee_applied_paise=late_fee_applied_paise+?, updated_at=? WHERE id=? AND late_fee_applied_paise=?",
                    (fee_to_apply, now_text(), invoice["id"], applied_fee),
                )
                # Two cron invocations may overlap. Only the worker that changed the
                # invoice may record the fee and notify the startup.
                if getattr(fee_update, "rowcount", 0) != 1:
                    continue
                update_rent_invoice_status(db, int(invoice["id"]))
                rent_record_history(
                    db, int(invoice["id"]), "cycle_end_late_fee_applied",
                    {"late_fee_applied_paise": applied_fee},
                    {"late_fee_applied_paise": applied_fee + fee_to_apply},
                    "Configured late fee applied at the end of the rent period after the five-day grace period.", None,
                )
                for founder_id in founders:
                    insert_notification(
                        db, founder_id, "Late fee applied to rent",
                        f"A configured late fee of {format_rent_amount(fee_to_apply)} has been applied to {invoice['startup_name']} for {invoice['period_start']} to {invoice['period_end']}. Please review your rent statement.",
                        url_for("founder_rent_page"),
                    )
                db.execute(
                    "INSERT INTO audit_logs (actor_user_id, actor_role, action, entity_type, entity_id, details, ip_address, created_at) VALUES (NULL, 'system', 'rent_late_fee_applied', 'rent_invoice', ?, ?, '', ?)",
                    (str(invoice["id"]), json.dumps({"amount_paise": fee_to_apply, "startup_id": invoice["startup_id"]}), now_text()),
                )
                stats["late_fees_applied"] += 1
                outstanding += fee_to_apply
                outstanding_after_pending += fee_to_apply

            if -5 <= days_from_due <= 5:
                event_key = f"day_{days_from_due:+d}"
                event = db.execute(
                    "INSERT INTO rent_reminder_events (invoice_id, event_key, due_date_snapshot, sent_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(invoice_id, event_key, due_date_snapshot) DO NOTHING",
                    (invoice["id"], event_key, invoice["due_date"], now_text()),
                )
                if getattr(event, "rowcount", 0) == 1:
                    period_label = f"{invoice['period_start']} to {invoice['period_end']}"
                    if days_from_due < 0:
                        title = "Upcoming startup rent payment"
                        message = f"Rent of {format_rent_amount(outstanding_after_pending)} for {period_label} is due in {abs(days_from_due)} day(s), on {invoice['due_date']}. Please arrange payment."
                    elif days_from_due == 0:
                        title = "Startup rent payment due today"
                        message = f"Rent of {format_rent_amount(outstanding_after_pending)} for {period_label} is due today ({invoice['due_date']})."
                    elif days_from_due == 5:
                        title = "Final rent payment warning"
                        fee_text = f" A configured late fee of {format_rent_amount(max(0, configured_fee - applied_fee))} may be applied when the rent period ends on {invoice['period_end']}." if configured_fee > applied_fee else " Please contact the incubation team if you need clarification about the overdue amount."
                        message = f"Rent of {format_rent_amount(outstanding_after_pending)} for {period_label} remains unpaid five days after the due date.{fee_text}"
                        stats["warnings_sent"] += 1
                    else:
                        title = "Startup rent payment overdue"
                        message = f"Rent of {format_rent_amount(outstanding_after_pending)} for {period_label} remains outstanding. The due date was {invoice['due_date']}. If you have already submitted a receipt, it is awaiting verification."
                    for founder_id in founders:
                        insert_notification(db, founder_id, title, message, url_for("founder_rent_page"))
                    stats["reminders_sent"] += len(founders)
    return stats


@app.route("/admin/rent", methods=["GET", "POST"])
@admin_required
def admin_rent_page():
    if request.method == "POST":
        if request.form.get("action") != "create_invoice":
            abort(400)
        try:
            startup_id = int(request.form.get("startup_id", ""))
            period_start = request.form.get("period_start", "").strip()
            period_end = request.form.get("period_end", "").strip()
            due_date = request.form.get("due_date", "").strip()
            amount_paise = parse_rent_paise(request.form.get("amount", ""))
            late_fee_paise = parse_rent_paise(request.form.get("late_fee", "0"), allow_zero=True)
            note = request.form.get("notes", "").strip()[:1000]
            if not all(_is_valid_iso_date(value) for value in (period_start, period_end, due_date)):
                raise ValueError("Choose valid rent period and due dates.")
            if period_start > period_end:
                raise ValueError("Rent period end must be on or after its start date.")
        except (TypeError, ValueError) as exc:
            flash(str(exc) or "Enter valid rent invoice details.", "error")
            return redirect(url_for("admin_rent_page"))

        with db_session() as db:
            startup = db.execute("SELECT id, name, status FROM startups WHERE id=?", (startup_id,)).fetchone()
            if not startup or startup["status"] == "Archived":
                flash("Choose an active, non-archived startup.", "error")
                return redirect(url_for("admin_rent_page"))
            overlap = db.execute(
                "SELECT id FROM rent_invoices WHERE startup_id=? AND status<>'Cancelled' AND period_start<=? AND period_end>=? LIMIT 1",
                (startup_id, period_end, period_start),
            ).fetchone()
            if overlap:
                flash("This rent period overlaps an existing invoice. Edit the existing period or choose different dates.", "error")
                return redirect(url_for("admin_rent_page"))
            stamp = now_text()
            cursor = db.execute(
                "INSERT INTO rent_invoices (startup_id, startup_name_snapshot, period_start, period_end, due_date, amount_paise, late_fee_paise, status, notes, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'Open', ?, ?, ?, ?) RETURNING id",
                (startup_id, startup["name"], period_start, period_end, due_date, amount_paise, late_fee_paise, note, g.user["id"], stamp, stamp),
            )
            invoice_id = cursor.fetchone()["id"]
            rent_record_history(db, invoice_id, "invoice_created", {},
                                {"startup_id": startup_id, "startup_name": startup["name"], "period_start": period_start,
                                 "period_end": period_end, "due_date": due_date, "amount_paise": amount_paise,
                                 "late_fee_paise": late_fee_paise}, note, g.user["id"])
            credit_applied = apply_available_rent_credit(db, startup_id, invoice_id)
            for founder_id in rent_startup_founders(db, startup_id):
                invoice_status = db.execute("SELECT status FROM rent_invoices WHERE id=?", (invoice_id,)).fetchone()["status"]
                msg = f"A rent invoice for {period_start} to {period_end} has been created. Amount: {format_rent_amount(amount_paise)}; due date: {due_date}."
                if credit_applied:
                    msg += f" Existing advance credit of {format_rent_amount(credit_applied)} has been applied."
                insert_notification(db, founder_id, "New startup rent invoice", msg, url_for("founder_rent_page"))
            insert_audit(db, "rent_invoice_created", "rent_invoice", invoice_id,
                         {"startup_id": startup_id, "period_start": period_start, "period_end": period_end,
                          "due_date": due_date, "amount_paise": amount_paise, "credit_applied_paise": credit_applied},
                         actor_id=g.user["id"], actor_role=g.user["role"])
        flash("Rent period created." + (f" Advance credit of {format_rent_amount(credit_applied)} was applied." if credit_applied else ""), "success")
        return redirect(url_for("admin_rent_page"))

    status_filter = request.args.get("status", "all")
    if status_filter not in {"all", "Open", "Partially Paid", "Paid", "Cancelled"}:
        status_filter = "all"
    with db_session() as db:
        startups = db.execute("SELECT id, name, sector, status FROM startups WHERE status<>'Archived' ORDER BY name").fetchall()
        sql = (
            "SELECT ri.*, COALESCE(s.name, ri.startup_name_snapshot) AS startup_name "
            "FROM rent_invoices ri LEFT JOIN startups s ON s.id=ri.startup_id "
        )
        params: tuple = ()
        if status_filter != "all":
            sql += "WHERE ri.status=? "
            params = (status_filter,)
        invoices = db.execute(sql + "ORDER BY ri.due_date DESC, ri.id DESC LIMIT 200", params).fetchall()
        payments = db.execute(
            "SELECT rp.*, COALESCE(s.name, rp.startup_name_snapshot) AS startup_name, u.full_name AS submitter_name "
            "FROM rent_payments rp LEFT JOIN startups s ON s.id=rp.startup_id LEFT JOIN users u ON u.id=rp.submitted_by "
            "ORDER BY CASE rp.status WHEN 'Pending' THEN 0 WHEN 'Approved' THEN 1 ELSE 2 END, rp.created_at DESC LIMIT 100"
        ).fetchall()
        credit_rows = db.execute(
            "SELECT startup_id, startup_name_snapshot, SUM(amount_paise) AS balance FROM rent_credit_ledger "
            "WHERE startup_id IS NOT NULL GROUP BY startup_id, startup_name_snapshot HAVING SUM(amount_paise)>0 ORDER BY startup_name_snapshot"
        ).fetchall()
    invoice_rows = []
    total_outstanding = 0
    overdue_count = 0
    for invoice in invoices:
        item = dict(invoice)
        item["outstanding_paise"] = rent_invoice_outstanding(invoice)
        total_outstanding += item["outstanding_paise"] if invoice["status"] != "Cancelled" else 0
        if invoice["status"] not in {"Paid", "Cancelled"} and invoice["due_date"] < today_text() and item["outstanding_paise"] > 0:
            overdue_count += 1
        invoice_rows.append(item)
    stats = {
        "paid": sum(1 for row in invoice_rows if row["status"] == "Paid"),
        "pending": sum(1 for row in invoice_rows if row["status"] in {"Open", "Partially Paid"}),
        "overdue": overdue_count,
        "outstanding_paise": total_outstanding,
        "payment_review": sum(1 for row in payments if row["status"] == "Pending"),
    }
    return render_template("rent_management.html", startups=startups, invoices=invoice_rows, payments=payments,
                           credit_rows=credit_rows, stats=stats, status_filter=status_filter,
                           payment_methods=RENT_PAYMENT_METHODS)


@app.route("/admin/rent/invoices/<int:invoice_id>", methods=["GET", "POST"])
@admin_required
def admin_rent_invoice_detail(invoice_id: int):
    if request.method == "POST":
        try:
            period_start = request.form.get("period_start", "").strip()
            period_end = request.form.get("period_end", "").strip()
            due_date = request.form.get("due_date", "").strip()
            amount_paise = parse_rent_paise(request.form.get("amount", ""))
            late_fee_paise = parse_rent_paise(request.form.get("late_fee", "0"), allow_zero=True)
            note = request.form.get("note", "").strip()[:1000]
            if not all(_is_valid_iso_date(value) for value in (period_start, period_end, due_date)) or period_start > period_end:
                raise ValueError("Choose valid rent dates; the period end cannot be before its start.")
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("admin_rent_invoice_detail", invoice_id=invoice_id))
        with db_session() as db:
            invoice = db.execute("SELECT * FROM rent_invoices WHERE id=?", (invoice_id,)).fetchone()
            if not invoice:
                abort(404)
            if invoice["status"] == "Cancelled":
                flash("Cancelled rent invoices cannot be edited.", "error")
                return redirect(url_for("admin_rent_invoice_detail", invoice_id=invoice_id))
            applied = int(invoice["paid_amount_paise"] or 0)
            applied_fee = int(invoice["late_fee_applied_paise"] or 0)
            if amount_paise + applied_fee < applied:
                flash("The rent amount cannot be reduced below payments already allocated to this invoice.", "error")
                return redirect(url_for("admin_rent_invoice_detail", invoice_id=invoice_id))
            if late_fee_paise < applied_fee:
                flash("The configured late fee cannot be reduced below a fee that has already been applied.", "error")
                return redirect(url_for("admin_rent_invoice_detail", invoice_id=invoice_id))
            overlap = db.execute(
                "SELECT id FROM rent_invoices WHERE startup_id=? AND id<>? AND status<>'Cancelled' AND period_start<=? AND period_end>=? LIMIT 1",
                (invoice["startup_id"], invoice_id, period_end, period_start),
            ).fetchone()
            if overlap:
                flash("The updated rent period overlaps another invoice for this startup.", "error")
                return redirect(url_for("admin_rent_invoice_detail", invoice_id=invoice_id))
            previous = {key: invoice[key] for key in ("period_start", "period_end", "due_date", "amount_paise", "late_fee_paise")}
            changed = {
                "period_start": period_start, "period_end": period_end, "due_date": due_date,
                "amount_paise": amount_paise, "late_fee_paise": late_fee_paise,
            }
            db.execute(
                "UPDATE rent_invoices SET period_start=?, period_end=?, due_date=?, amount_paise=?, late_fee_paise=?, notes=?, updated_at=? WHERE id=?",
                (period_start, period_end, due_date, amount_paise, late_fee_paise, note, now_text(), invoice_id),
            )
            rent_record_history(db, invoice_id, "invoice_updated", previous, changed, note, g.user["id"])
            credit_applied = apply_available_rent_credit(db, int(invoice["startup_id"]), invoice_id) if invoice["startup_id"] else 0
            update_rent_invoice_status(db, invoice_id)
            if due_date != invoice["due_date"]:
                db.execute("DELETE FROM rent_reminder_events WHERE invoice_id=?", (invoice_id,))
            if invoice["startup_id"]:
                for founder_id in rent_startup_founders(db, int(invoice["startup_id"])):
                    insert_notification(db, founder_id, "Rent schedule updated",
                                        f"Admin updated your rent period or payment terms for {period_start} to {period_end}. New due date: {due_date}.",
                                        url_for("founder_rent_page"))
            insert_audit(db, "rent_invoice_updated", "rent_invoice", invoice_id,
                         {"previous": previous, "new": changed, "credit_applied_paise": credit_applied},
                         actor_id=g.user["id"], actor_role=g.user["role"])
        flash("Rent period and payment schedule updated." + (f" {format_rent_amount(credit_applied)} advance credit was applied." if credit_applied else ""), "success")
        return redirect(url_for("admin_rent_invoice_detail", invoice_id=invoice_id))

    with db_session() as db:
        invoice = db.execute(
            "SELECT ri.*, COALESCE(s.name, ri.startup_name_snapshot) AS startup_name FROM rent_invoices ri "
            "LEFT JOIN startups s ON s.id=ri.startup_id WHERE ri.id=?", (invoice_id,),
        ).fetchone()
        if not invoice:
            abort(404)
        allocations = db.execute(
            "SELECT a.*, rp.payment_date, rp.payment_method, rp.transaction_reference FROM rent_payment_allocations a "
            "LEFT JOIN rent_payments rp ON rp.id=a.payment_id WHERE a.invoice_id=? ORDER BY a.created_at, a.id",
            (invoice_id,),
        ).fetchall()
        history = db.execute("SELECT h.*, u.full_name AS changed_by_name FROM rent_invoice_history h LEFT JOIN users u ON u.id=h.changed_by WHERE h.invoice_id=? ORDER BY h.created_at DESC, h.id DESC LIMIT 50", (invoice_id,)).fetchall()
    invoice_data = dict(invoice)
    invoice_data["outstanding_paise"] = rent_invoice_outstanding(invoice)
    return render_template("rent_invoice_detail.html", invoice=invoice_data, allocations=allocations, history=history)


@app.post("/admin/rent/payments/<int:payment_id>/review")
@admin_required
def review_rent_payment(payment_id: int):
    action = request.form.get("action", "").strip().lower()
    review_note = request.form.get("review_note", "").strip()[:1000]
    if action not in {"approve", "reject"}:
        abort(400)
    if action == "reject" and not review_note:
        flash("Provide a reason when rejecting a rent payment.", "error")
        return redirect(url_for("admin_rent_page"))
    with db_session() as db:
        payment = db.execute("SELECT * FROM rent_payments WHERE id=?", (payment_id,)).fetchone()
        if not payment:
            abort(404)
        if payment["status"] != "Pending":
            flash("This payment has already been reviewed.", "info")
            return redirect(url_for("admin_rent_page"))
        if not payment["startup_id"]:
            abort(409, description="This payment is not linked to an active startup.")
        startup_id = int(payment["startup_id"])
        startup = db.execute("SELECT name FROM startups WHERE id=?", (startup_id,)).fetchone()
        if action == "approve":
            review_update = db.execute("UPDATE rent_payments SET status='Approved', reviewed_by=?, reviewed_at=?, review_note=? WHERE id=? AND status='Pending'",
                                       (g.user["id"], now_text(), review_note, payment_id))
            if getattr(review_update, "rowcount", 0) != 1:
                flash("This payment was already reviewed by another Admin.", "info")
                return redirect(url_for("admin_rent_page"))
            updated_payment = dict(payment)
            updated_payment["reviewed_by"] = g.user["id"]
            allocated, credit = apply_approved_rent_payment(db, updated_payment)
            message = f"Your payment of {format_rent_amount(payment['amount_paise'])} was approved. {format_rent_amount(allocated)} was allocated to rent invoices."
            if credit:
                message += f" Remaining advance credit: {format_rent_amount(credit)}."
            for founder_id in rent_startup_founders(db, startup_id):
                insert_notification(db, founder_id, "Rent payment approved", message, url_for("founder_rent_page"))
            insert_audit(db, "rent_payment_approved", "rent_payment", payment_id,
                         {"startup_id": startup_id, "amount_paise": payment["amount_paise"], "allocated_paise": allocated, "advance_credit_paise": credit},
                         actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Payment approved and allocated to outstanding rent. Any excess is now advance credit.", "success")
        else:
            review_update = db.execute("UPDATE rent_payments SET status='Rejected', reviewed_by=?, reviewed_at=?, review_note=? WHERE id=? AND status='Pending'",
                                       (g.user["id"], now_text(), review_note, payment_id))
            if getattr(review_update, "rowcount", 0) != 1:
                flash("This payment was already reviewed by another Admin.", "info")
                return redirect(url_for("admin_rent_page"))
            for founder_id in rent_startup_founders(db, startup_id):
                insert_notification(db, founder_id, "Rent payment requires attention",
                                    f"Your payment submission of {format_rent_amount(payment['amount_paise'])} was not approved. Reason: {review_note}",
                                    url_for("founder_rent_page"))
            insert_audit(db, "rent_payment_rejected", "rent_payment", payment_id,
                         {"startup_id": startup_id, "reason": review_note}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Payment rejected. The founder has been notified with the reason.", "warning")
    return redirect(url_for("admin_rent_page"))


@app.route("/founder/rent", methods=["GET", "POST"])
@founder_required
def founder_rent_page():
    startup_id = int(g.user["startup_id"])
    if request.method == "POST":
        try:
            amount_paise = parse_rent_paise(request.form.get("amount", ""))
            payment_date = request.form.get("payment_date", "").strip()
            method = request.form.get("payment_method", "").strip()
            reference = request.form.get("transaction_reference", "").strip()[:160]
            note = request.form.get("note", "").strip()[:1000]
            if not _is_valid_iso_date(payment_date) or payment_date > today_text():
                raise ValueError("Choose a valid payment date that is not in the future.")
            if method not in RENT_PAYMENT_METHODS:
                raise ValueError("Choose a valid payment method.")
            if method in {"NEFT", "RTGS", "IMPS", "UPI", "Bank Transfer", "Cheque"} and not reference:
                raise ValueError("Enter the bank or transaction reference for this payment method.")
            receipt = request.files.get("receipt")
            if not receipt or not receipt.filename:
                raise ValueError("Upload a payment receipt to submit the payment for verification.")
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("founder_rent_page"))
        receipt_path = None
        try:
            with db_session() as db:
                startup = db.execute("SELECT id, name FROM startups WHERE id=? AND status<>'Archived'", (startup_id,)).fetchone()
                if not startup:
                    abort(403)
                if reference:
                    duplicate = db.execute(
                        "SELECT id FROM rent_payments WHERE startup_id=? AND transaction_reference=? AND status<>'Rejected' LIMIT 1",
                        (startup_id, reference),
                    ).fetchone()
                    if duplicate:
                        flash("This transaction reference has already been submitted.", "error")
                        return redirect(url_for("founder_rent_page"))
                receipt_name, receipt_path, _content_type = store_rent_receipt(receipt, startup_id)
                stamp = now_text()
                cursor = db.execute(
                    "INSERT INTO rent_payments (startup_id, startup_name_snapshot, amount_paise, payment_date, payment_method, transaction_reference, receipt_upload_name, receipt_path, note, status, submitted_by, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?) RETURNING id",
                    (startup_id, startup["name"], amount_paise, payment_date, method, reference, receipt_name, receipt_path, note, g.user["id"], stamp),
                )
                payment_id = cursor.fetchone()["id"]
                admins = db.execute("SELECT id FROM users WHERE role='admin' AND active=1").fetchall()
                for admin in admins:
                    insert_notification(db, admin["id"], "Startup rent payment submitted",
                                        f"{startup['name']} submitted a payment of {format_rent_amount(amount_paise)} for verification.",
                                        url_for("admin_rent_page"))
                insert_audit(db, "rent_payment_submitted", "rent_payment", payment_id,
                             {"startup_id": startup_id, "amount_paise": amount_paise, "payment_method": method},
                             actor_id=g.user["id"], actor_role=g.user["role"])
        except Exception:
            if receipt_path:
                try:
                    storage_delete(receipt_path)
                except Exception:
                    app.logger.exception("Could not remove orphaned rent receipt after failed submission")
            raise
        flash("Payment submitted. It will be allocated to rent periods and any remaining amount will become advance credit after Admin approval.", "success")
        return redirect(url_for("founder_rent_page"))

    with db_session() as db:
        startup = db.execute("SELECT id, name FROM startups WHERE id=? AND status<>'Archived'", (startup_id,)).fetchone()
        if not startup:
            abort(403)
        invoices = db.execute("SELECT * FROM rent_invoices WHERE startup_id=? AND status<>'Cancelled' ORDER BY period_start DESC, id DESC LIMIT 100", (startup_id,)).fetchall()
        payments = db.execute("SELECT * FROM rent_payments WHERE startup_id=? ORDER BY created_at DESC, id DESC LIMIT 100", (startup_id,)).fetchall()
        credit_row = db.execute("SELECT COALESCE(SUM(amount_paise),0) AS balance FROM rent_credit_ledger WHERE startup_id=?", (startup_id,)).fetchone()
        pending_row = db.execute("SELECT COALESCE(SUM(amount_paise),0) AS total FROM rent_payments WHERE startup_id=? AND status='Pending'", (startup_id,)).fetchone()
    invoice_rows = []
    outstanding_total = 0
    for invoice in invoices:
        item = dict(invoice)
        item["outstanding_paise"] = rent_invoice_outstanding(invoice)
        outstanding_total += item["outstanding_paise"]
        invoice_rows.append(item)
    return render_template("founder_rent.html", startup=startup, invoices=invoice_rows, payments=payments,
                           credit_balance=int(credit_row["balance"] or 0), pending_payments=int(pending_row["total"] or 0),
                           outstanding_total=outstanding_total, payment_methods=RENT_PAYMENT_METHODS, today=today_text())


@app.get("/rent/payments/<int:payment_id>/receipt")
@login_required
def rent_payment_receipt(payment_id: int):
    with db_session() as db:
        payment = db.execute("SELECT * FROM rent_payments WHERE id=?", (payment_id,)).fetchone()
        if not payment:
            abort(404)
        if g.user["role"] != "admin" and not (g.user["role"] == "founder" and payment["startup_id"] == g.user.get("startup_id")):
            abort(403)
        receipt_path = payment["receipt_path"]
        receipt_name = payment["receipt_upload_name"]
    try:
        content = storage_download(receipt_path)
    except FileNotFoundError:
        abort(404)
    mimetype = mimetypes.guess_type(receipt_name)[0] or "application/octet-stream"
    return send_file(BytesIO(content), mimetype=mimetype, as_attachment=True, download_name=secure_filename(receipt_name) or "rent-receipt")


SOCIAL_MEDIA_APPROVAL_HOURS = 72
SOCIAL_MEDIA_REMINDER_START_HOURS = 48
SOCIAL_MEDIA_REMINDER_INTERVAL_HOURS = 12


def process_social_media_post_requests(current_time: datetime | None = None) -> dict[str, int]:
    """Send day-two reminders and auto-approve untouched social requests after 72 hours.

    Safe to run repeatedly from Vercel Schedules and from the approval page.
    Conditional updates make duplicate schedule deliveries harmless.
    """
    current_time = current_time or now_dt()
    current_stamp = current_time.strftime("%Y-%m-%d %H:%M:%S")
    reminder_start = (current_time - timedelta(hours=SOCIAL_MEDIA_REMINDER_START_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    reminder_repeat_before = (current_time - timedelta(hours=SOCIAL_MEDIA_REMINDER_INTERVAL_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    stats = {"reminders_sent": 0, "auto_approved": 0}

    with db_session() as db:
        due_requests = db.execute(
            "SELECT id, startup_id, submitted_by, title FROM startup_requirements "
            "WHERE request_type='social_media_post' AND status IN ('Pending Approval','In Review') "
            "AND auto_approve_at IS NOT NULL AND auto_approve_at<=? ORDER BY auto_approve_at, id LIMIT 200",
            (current_stamp,),
        ).fetchall()
        for item in due_requests:
            changed = db.execute(
                "UPDATE startup_requirements SET status='Auto-approved', approved_at=?, approval_method='automatic', "
                "approved_by_user_id=NULL, admin_response=CASE WHEN COALESCE(admin_response,'')='' "
                "THEN 'Automatically approved after 72 hours without a decision.' ELSE admin_response END, updated_at=? "
                "WHERE id=? AND request_type='social_media_post' AND status IN ('Pending Approval','In Review') AND auto_approve_at<=?",
                (current_stamp, current_stamp, item["id"], current_stamp),
            )
            if changed.rowcount != 1:
                continue
            db.execute(
                "INSERT INTO audit_logs (actor_user_id, actor_role, action, entity_type, entity_id, details, ip_address, created_at) "
                "VALUES (NULL, 'system', 'social_media_post_auto_approved', 'startup_requirement', ?, ?, '', ?)",
                (str(item["id"]), json.dumps({"startup_id": item["startup_id"], "approval_method": "automatic", "deadline": current_stamp}), current_stamp),
            )
            insert_notification(db, item["submitted_by"], "Social media post request auto-approved",
                                f"Your request '{item['title']}' was automatically approved after 72 hours without a decision. This approves the request only; it does not publish the post.",
                                url_for("founder_dashboard"))
            approvers = db.execute("SELECT id FROM users WHERE active=1 AND role IN ('admin','executive')").fetchall()
            for approver in approvers:
                insert_notification(db, approver["id"], "Social media request auto-approved",
                                    f"'{item['title']}' was automatically approved after its 72-hour review window.",
                                    url_for("startup_requests_page"))
            stats["auto_approved"] += 1

        reminder_requests = db.execute(
            "SELECT id, startup_id, submitted_by, title FROM startup_requirements "
            "WHERE request_type='social_media_post' AND status IN ('Pending Approval','In Review') "
            "AND created_at<=? AND auto_approve_at>? AND (last_reminder_at IS NULL OR last_reminder_at<=?) "
            "ORDER BY created_at, id LIMIT 200",
            (reminder_start, current_stamp, reminder_repeat_before),
        ).fetchall()
        for item in reminder_requests:
            changed = db.execute(
                "UPDATE startup_requirements SET last_reminder_at=?, updated_at=? "
                "WHERE id=? AND request_type='social_media_post' AND status IN ('Pending Approval','In Review') "
                "AND auto_approve_at>? AND (last_reminder_at IS NULL OR last_reminder_at<=?)",
                (current_stamp, current_stamp, item["id"], current_stamp, reminder_repeat_before),
            )
            if changed.rowcount != 1:
                continue
            approvers = db.execute("SELECT id FROM users WHERE active=1 AND role IN ('admin','executive')").fetchall()
            for approver in approvers:
                insert_notification(db, approver["id"], "Reminder: social media post awaiting approval",
                                    f"'{item['title']}' has been waiting for 48+ hours. Please approve or decline it before the automatic approval deadline.",
                                    url_for("startup_requests_page"))
            stats["reminders_sent"] += len(approvers)
    return stats


@app.route("/admin/startup-requests", methods=["GET", "POST"])
@admin_or_executive_required
def startup_requests_page():
    if request.method == "GET":
        process_social_media_post_requests()
    if request.method == "POST":
        action = request.form.get("action", "")
        response_text = request.form.get("admin_response", "").strip()[:2000]
        try:
            request_id = int(request.form.get("request_id", ""))
        except (TypeError, ValueError):
            abort(400)
        with db_session() as db:
            if action == "requirement":
                status = request.form.get("status", "New")
                if status not in {"New", "In Review", "Resolved", "Declined"}:
                    abort(400)
                existing = db.execute("SELECT id, submitted_by, status, startup_id FROM startup_requirements WHERE id=? AND COALESCE(request_type,'support')<>'social_media_post'", (request_id,)).fetchone()
                if not existing:
                    abort(404)
                result = db.execute("UPDATE startup_requirements SET status=?, admin_response=?, updated_at=? WHERE id=? AND COALESCE(request_type,'support')<>'social_media_post'",
                                    (status, response_text, now_text(), request_id))
                if result.rowcount == 0:
                    abort(404)
                insert_audit(db, "startup_requirement_reviewed", "startup_requirement", request_id,
                             {"old_status": existing["status"], "new_status": status}, actor_id=g.user["id"], actor_role=g.user["role"])
                insert_notification(db, existing["submitted_by"], "Startup requirement updated",
                                    f"Your requirement status is now {status}. {response_text}".strip(), url_for("founder_dashboard"))
            elif action == "social_media_post":
                status = request.form.get("status", "In Review")
                if status not in {"In Review", "Approved", "Declined"}:
                    abort(400)
                existing = db.execute(
                    "SELECT id, submitted_by, status, startup_id, title FROM startup_requirements WHERE id=? AND request_type='social_media_post'",
                    (request_id,),
                ).fetchone()
                if not existing:
                    abort(404)
                if existing["status"] not in {"Pending Approval", "In Review"}:
                    flash("This social media request has already been decided.", "warning")
                    return redirect(url_for("startup_requests_page"))
                decision_time = now_text()
                approval_method = "manual" if status == "Approved" else ""
                approved_by = g.user["id"] if status == "Approved" else None
                approved_at = decision_time if status == "Approved" else None
                result = db.execute(
                    "UPDATE startup_requirements SET status=?, admin_response=?, updated_at=?, approved_at=?, approval_method=?, approved_by_user_id=? "
                    "WHERE id=? AND request_type='social_media_post' AND status IN ('Pending Approval','In Review')",
                    (status, response_text, decision_time, approved_at, approval_method, approved_by, request_id),
                )
                if result.rowcount != 1:
                    flash("Another approver has already handled this request.", "warning")
                    return redirect(url_for("startup_requests_page"))
                insert_audit(db, "social_media_post_reviewed", "startup_requirement", request_id,
                             {"old_status": existing["status"], "new_status": status, "approval_method": approval_method},
                             actor_id=g.user["id"], actor_role=g.user["role"])
                insert_notification(db, existing["submitted_by"], f"Social media post request {status.lower()}",
                                    f"Your request '{existing['title']}' was {status.lower()} by the incubation team. {response_text}".strip(),
                                    url_for("founder_dashboard"))
                if status in {"Approved", "Declined"}:
                    other_approvers = db.execute(
                        "SELECT id FROM users WHERE active=1 AND role IN ('admin','executive') AND id<>?", (g.user["id"],)
                    ).fetchall()
                    for approver in other_approvers:
                        insert_notification(db, approver["id"], f"Social media request {status.lower()}",
                                            f"'{existing['title']}' was {status.lower()} by {g.user['full_name']}.",
                                            url_for("startup_requests_page"))
            elif action == "meeting":
                status = request.form.get("status", "Pending")
                if status not in {"Pending", "Reviewed", "Approved", "Declined"}:
                    abort(400)
                existing = db.execute("SELECT id, requested_by, status, startup_id FROM startup_meeting_requests WHERE id=? AND scheduled_meeting_id IS NULL", (request_id,)).fetchone()
                if not existing:
                    abort(404)
                result = db.execute("UPDATE startup_meeting_requests SET status=?, admin_response=?, updated_at=? WHERE id=? AND scheduled_meeting_id IS NULL",
                                    (status, response_text, now_text(), request_id))
                if result.rowcount == 0:
                    abort(404)
                insert_audit(db, "startup_meeting_request_reviewed", "startup_meeting_request", request_id,
                             {"old_status": existing["status"], "new_status": status}, actor_id=g.user["id"], actor_role=g.user["role"])
                insert_notification(db, existing["requested_by"], "Startup meeting request updated",
                                    f"Your meeting request status is now {status}. {response_text}".strip(), url_for("founder_dashboard"))
            else:
                abort(400)
        flash("Startup request updated.", "success")
        return redirect(url_for("startup_requests_page"))
    with db_session() as db:
        requirements = db.execute(
            "SELECT r.*, s.name AS startup_name, u.full_name AS founder_name FROM startup_requirements r "
            "JOIN startups s ON s.id=r.startup_id JOIN users u ON u.id=r.submitted_by "
            "WHERE COALESCE(r.request_type,'support')<>'social_media_post' "
            "ORDER BY CASE r.status WHEN 'New' THEN 0 WHEN 'In Review' THEN 1 ELSE 2 END, r.created_at DESC"
        ).fetchall()
        social_media_requests = db.execute(
            "SELECT r.*, s.name AS startup_name, u.full_name AS founder_name FROM startup_requirements r "
            "JOIN startups s ON s.id=r.startup_id JOIN users u ON u.id=r.submitted_by "
            "WHERE r.request_type='social_media_post' "
            "ORDER BY CASE r.status WHEN 'Pending Approval' THEN 0 WHEN 'In Review' THEN 1 ELSE 2 END, r.created_at DESC"
        ).fetchall()
        meeting_requests = db.execute(
            "SELECT r.*, s.name AS startup_name, u.full_name AS founder_name FROM startup_meeting_requests r "
            "JOIN startups s ON s.id=r.startup_id JOIN users u ON u.id=r.requested_by "
            "ORDER BY CASE r.status WHEN 'Pending' THEN 0 WHEN 'Reviewed' THEN 1 ELSE 2 END, r.preferred_date, r.created_at DESC"
        ).fetchall()
    return render_template("startup_requests.html", requirements=requirements, social_media_requests=social_media_requests, meeting_requests=meeting_requests)


@app.route("/founder")
@founder_required
def founder_dashboard():
    with db_session() as db:
        startup = db.execute("SELECT * FROM startups WHERE id=?", (g.user["startup_id"],)).fetchone()
        if not startup:
            abort(403)
        milestones = db.execute(
            "SELECT * FROM startup_milestones WHERE startup_id=? ORDER BY CASE WHEN status='Completed' THEN 1 ELSE 0 END, CASE WHEN due_date='' THEN 1 ELSE 0 END, due_date, id",
            (startup["id"],),
        ).fetchall()
        meetings = db.execute(
            "SELECT id, title, meeting_date, start_time, end_time, location, status FROM meetings WHERE startup_id=? AND is_startup=TRUE AND meeting_date>=? AND status='Scheduled' ORDER BY meeting_date, start_time LIMIT 8",
            (startup["id"], today_text()),
        ).fetchall()
        tasks = db.execute(
            "SELECT t.title, t.due_date, t.status, t.priority, COALESCE(NULLIF(t.manual_assignee_name,''), u.full_name) AS assignee_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id WHERE t.startup_id=? ORDER BY CASE WHEN t.status='Completed' THEN 1 ELSE 0 END, t.due_date LIMIT 8",
            (startup["id"],),
        ).fetchall()
        requirements = db.execute("SELECT * FROM startup_requirements WHERE startup_id=? AND COALESCE(request_type,'support')<>'social_media_post' ORDER BY created_at DESC LIMIT 10", (startup["id"],)).fetchall()
        social_media_requests = db.execute("SELECT * FROM startup_requirements WHERE startup_id=? AND request_type='social_media_post' ORDER BY created_at DESC LIMIT 10", (startup["id"],)).fetchall()
        meeting_requests = db.execute("SELECT * FROM startup_meeting_requests WHERE startup_id=? ORDER BY created_at DESC LIMIT 10", (startup["id"],)).fetchall()
        mentor = db.execute("SELECT full_name FROM users WHERE id=? AND role='mentor' AND active=1", (startup["mentor_id"],)).fetchone() if startup["mentor_id"] else None
        completed = sum(1 for row in milestones if row["status"] == "Completed")
    journey_stages = ["Idea", "Validation", "Prototype", "MVP", "Pilot", "Revenue", "Growth"]
    return render_template("founder_dashboard.html", startup=startup, milestones=milestones, meetings=meetings, tasks=tasks, completed=completed,
                           requirements=requirements, social_media_requests=social_media_requests, meeting_requests=meeting_requests, mentor=mentor, journey_stages=journey_stages)


@app.post("/founder/requirements")
@founder_required
def founder_submit_requirement():
    request_type = request.form.get("request_type", "support").strip()
    if request_type == "social_media_post":
        title = request.form.get("title", "").strip()[:160]
        description = request.form.get("description", "").strip()[:4000]
        platforms = request.form.getlist("social_platforms")
        allowed_platforms = {"Instagram", "Facebook", "LinkedIn", "X", "YouTube"}
        platforms = list(dict.fromkeys(platform for platform in platforms if platform in allowed_platforms))
        preferred_date = request.form.get("preferred_publish_date", "").strip()
        draft_caption = request.form.get("draft_caption", "").strip()[:4000]
        hashtags = request.form.get("hashtags", "").strip()[:1000]
        asset_link = request.form.get("asset_link", "").strip()[:500]
        valid_date = not preferred_date or (_is_valid_iso_date(preferred_date) and preferred_date >= today_text())
        valid_asset = True
        if asset_link:
            parsed_asset = urlparse(asset_link)
            valid_asset = parsed_asset.scheme in {"http", "https"} and bool(parsed_asset.netloc)
        if not title or not description or not platforms or not valid_date or not valid_asset:
            flash("Enter a campaign title, post brief, at least one platform, and valid optional date/asset link.", "error")
        else:
            created = now_dt()
            created_text = created.strftime("%Y-%m-%d %H:%M:%S")
            approval_deadline = (created + timedelta(hours=SOCIAL_MEDIA_APPROVAL_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
            with db_session() as db:
                cursor = db.execute(
                    "INSERT INTO startup_requirements (startup_id, submitted_by, category, title, description, priority, status, admin_response, created_at, updated_at, request_type, social_platforms, preferred_publish_date, draft_caption, hashtags, asset_link, auto_approve_at) "
                    "VALUES (?, ?, 'Social Media', ?, ?, 'Normal', 'Pending Approval', '', ?, ?, 'social_media_post', ?, ?, ?, ?, ?, ?) RETURNING id",
                    (g.user["startup_id"], g.user["id"], title, description, created_text, created_text,
                     ", ".join(platforms), preferred_date, draft_caption, hashtags, asset_link, approval_deadline),
                )
                request_id = cursor.fetchone()["id"]
                insert_audit(db, "social_media_post_requested", "startup_requirement", request_id,
                             {"startup_id": g.user["startup_id"], "platforms": platforms, "auto_approve_at": approval_deadline},
                             actor_id=g.user["id"], actor_role=g.user["role"])
                approvers = db.execute("SELECT id FROM users WHERE active=1 AND role IN ('admin','executive')").fetchall()
                for approver in approvers:
                    insert_notification(db, approver["id"], "New social media post approval request",
                                        f"{g.user['full_name']} submitted '{title}' for {', '.join(platforms)}. Please review within 72 hours.",
                                        url_for("startup_requests_page"))
            flash("Social media post request submitted. The Admin or Executive team has 72 hours to review it; reminders begin after 48 hours.", "success")
    else:
        category = request.form.get("category", "General").strip()
        title = request.form.get("title", "").strip()[:160]
        description = request.form.get("description", "").strip()[:4000]
        priority = request.form.get("priority", "Normal")
        if category not in {"Technical", "Marketing", "Funding", "Legal", "Mentorship", "Infrastructure", "General"}:
            category = "General"
        if priority not in {"Low", "Normal", "High"}:
            priority = "Normal"
        if not title or not description:
            flash("Enter a requirement title and describe what support your startup needs.", "error")
        else:
            with db_session() as db:
                db.execute("INSERT INTO startup_requirements (startup_id, submitted_by, category, title, description, priority, status, created_at, updated_at, request_type) VALUES (?, ?, ?, ?, ?, ?, 'New', ?, ?, 'support')",
                           (g.user["startup_id"], g.user["id"], category, title, description, priority, now_text(), now_text()))
            write_audit("startup_requirement_submitted", "startup", g.user["startup_id"], {"title": title}, actor_id=g.user["id"], actor_role=g.user["role"])
            notify_roles({"admin", "executive"}, "New startup requirement", f"{g.user['full_name']} submitted: {title}", url_for("startup_requests_page"))
            flash("Your requirement was sent to the incubation team.", "success")
    return redirect(url_for("founder_dashboard"))


@app.post("/founder/meeting-requests")
@founder_required
def founder_request_meeting():
    topic = request.form.get("topic", "").strip()[:160]
    preferred_date = request.form.get("preferred_date", "").strip()
    preferred_time = request.form.get("preferred_time", "").strip()
    message = request.form.get("message", "").strip()[:2000]
    valid_date = _is_valid_iso_date(preferred_date)
    valid_time = True
    if preferred_time:
        try:
            datetime.strptime(preferred_time, "%H:%M")
        except ValueError:
            valid_time = False
    if not topic or not valid_date or preferred_date < today_text() or not valid_time:
        flash("Enter a meeting topic and a valid date today or later. Time is optional.", "error")
    else:
        with db_session() as db:
            db.execute("INSERT INTO startup_meeting_requests (startup_id, requested_by, topic, preferred_date, preferred_time, message, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?, ?)",
                       (g.user["startup_id"], g.user["id"], topic, preferred_date, preferred_time, message, now_text(), now_text()))
        write_audit("startup_meeting_requested", "startup", g.user["startup_id"], {"topic": topic}, actor_id=g.user["id"], actor_role=g.user["role"])
        notify_roles({"admin", "executive"}, "New startup meeting request", f"{g.user['full_name']} requested: {topic}", url_for("startup_requests_page"))
        flash("Your meeting request was sent to the incubation team.", "success")
    return redirect(url_for("founder_dashboard"))


@app.post("/founder/milestones/<int:milestone_id>")
@founder_required
def founder_update_milestone(milestone_id: int):
    status = request.form.get("status", "Not Started")
    evidence_url = request.form.get("evidence_url", "").strip()
    if status not in {"Not Started", "In Progress", "Blocked", "Completed"}:
        abort(400)
    if evidence_url:
        parsed = urlparse(evidence_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            flash("Evidence link must be a valid HTTP or HTTPS URL.", "error")
            return redirect(url_for("founder_dashboard"))
    with db_session() as db:
        milestone = db.execute("SELECT title, status FROM startup_milestones WHERE id=? AND startup_id=?", (milestone_id, g.user["startup_id"])).fetchone()
        if not milestone:
            abort(404)
        result = db.execute(
            "UPDATE startup_milestones SET status=?, evidence_url=?, updated_at=? WHERE id=? AND startup_id=?",
            (status, evidence_url, now_text(), milestone_id, g.user["startup_id"]),
        )
        if result.rowcount == 0:
            abort(404)
        insert_audit(db, "founder_milestone_updated", "milestone", milestone_id,
                     {"old_status": milestone["status"], "new_status": status}, actor_id=g.user["id"], actor_role=g.user["role"])
    notify_roles({"admin", "executive"}, "Startup milestone updated",
                 f"{g.user['full_name']} updated {milestone['title']} to {status}.", url_for("startup_requests_page"))
    with db_session() as db:
        assigned_mentor = db.execute("SELECT mentor_id FROM startups WHERE id=?", (g.user["startup_id"],)).fetchone()
    if assigned_mentor and assigned_mentor["mentor_id"]:
        notify_user(assigned_mentor["mentor_id"], "Startup milestone updated",
                    f"{g.user['full_name']} updated {milestone['title']} to {status}.", url_for("mentor_dashboard"))
    flash("Startup progress updated.", "success")
    return redirect(url_for("founder_dashboard"))


@app.route("/meetings")
@login_required
def meetings_page():
    meeting_type = request.args.get("type", "all").lower()
    if meeting_type not in {"all", "internal", "startup"}:
        meeting_type = "all"
    search = request.args.get("q", "").strip()[:100]
    sort = request.args.get("sort", "newest")
    order = "m.meeting_date DESC, m.start_time DESC" if sort != "oldest" else "m.meeting_date ASC, m.start_time ASC"
    clauses = []
    params = []
    if g.user["role"] == "founder":
        clauses.append("m.is_startup=TRUE AND m.startup_id=?")
        params.append(g.user["startup_id"])
    elif g.user["role"] != "admin":
        clauses.append("(m.is_startup=FALSE OR m.created_by=? OR EXISTS (SELECT 1 FROM meeting_attendees ma WHERE ma.meeting_id=m.id AND ma.user_id=?))")
        params.extend([g.user["id"], g.user["id"]])
    if meeting_type == "internal":
        clauses.append("m.is_startup=FALSE")
    elif meeting_type == "startup":
        clauses.append("m.is_startup=TRUE")
    if search:
        if g.user["role"] == "admin":
            clauses.append("(LOWER(m.title) LIKE ? OR LOWER(m.agenda) LIKE ? OR LOWER(COALESCE(m.investor,'')) LIKE ?)")
            params.extend([f"%{search.lower()}%"] * 3)
        else:
            clauses.append("(LOWER(m.title) LIKE ? OR LOWER(m.agenda) LIKE ?)")
            params.extend([f"%{search.lower()}%"] * 2)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with db_session() as db:
        meetings = db.execute(f"SELECT m.* FROM meetings m{where} ORDER BY {order}", tuple(params)).fetchall()
    return render_template("meetings.html", meetings=meetings, selected_type=meeting_type, search=search, sort=sort)


@app.route("/meetings/new", methods=["GET", "POST"])
@admin_required
def new_meeting():
    data = None
    with db_session() as db:
        users = meeting_form_users(db)
        startups = db.execute("SELECT id, name, stage FROM startups WHERE status<>'Archived' ORDER BY name").fetchall()
        if request.method == "GET":
            selected_startup = request.args.get("startup_id", "").strip()
            request_raw = request.args.get("request_id", "").strip()
            request_row = None
            if request_raw:
                try:
                    request_id = int(request_raw)
                except ValueError:
                    request_id = 0
                request_row = db.execute("SELECT * FROM startup_meeting_requests WHERE id=? AND status IN ('Pending','Reviewed','Approved') AND scheduled_meeting_id IS NULL", (request_id,)).fetchone()
                if request_row:
                    selected_startup = str(request_row["startup_id"])
            if selected_startup:
                try:
                    selected_startup_id = int(selected_startup)
                except ValueError:
                    selected_startup_id = 0
                if any(item["id"] == selected_startup_id for item in startups):
                    preferred_date = request_row["preferred_date"] if request_row else today_text()
                    preferred_time = request_row["preferred_time"] if request_row else ""
                    end_time = ""
                    if preferred_time:
                        try:
                            end_time = (datetime.strptime(preferred_time, "%H:%M") + timedelta(minutes=60)).strftime("%H:%M")
                        except ValueError:
                            end_time = ""
                    startup_contact = db.execute("SELECT founder_email FROM startups WHERE id=?", (selected_startup_id,)).fetchone()
                    founder_email = (startup_contact["founder_email"] or "") if request_row and startup_contact else ""
                    data = {"is_startup": True, "startup_id": str(selected_startup_id), "title": f"Meeting: {request_row['topic']}" if request_row else "", "meeting_date": preferred_date,
                            "start_time": preferred_time, "end_time": end_time, "location": "", "agenda": request_row["message"] if request_row else "", "investor": "",
                            "pitch_deck_link": "", "nda_required": False, "attendee_user_ids": [], "external_emails": founder_email,
                            "meeting_request_id": str(request_row["id"]) if request_row else ""}
        if request.method == "POST":
            data = meeting_form_data()
            try:
                external_emails = parse_external_emails(data["external_emails"]) if data["is_startup"] else []
                startup_id = None
                if data["is_startup"] and data["startup_id"]:
                    try:
                        startup_id = int(data["startup_id"])
                    except ValueError:
                        raise ValueError("Choose a valid startup profile.")
                    if not db.execute("SELECT id FROM startups WHERE id=?", (startup_id,)).fetchone():
                        raise ValueError("The selected startup profile no longer exists.")
                if not data["title"] or not data["meeting_date"] or not data["start_time"] or not data["end_time"]:
                    raise ValueError("Please fill in the meeting title, date, start time, and end time.")
                validate_meeting_times(data)
                if data["is_startup"] and data["pitch_deck_link"]:
                    parsed = urlparse(data["pitch_deck_link"])
                    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                        raise ValueError("Pitch deck link must be a valid HTTP or HTTPS URL.")
                cursor = db.execute(
                    "INSERT INTO meetings (title, meeting_date, start_time, end_time, location, attendees, agenda, notes, status, created_by, created_at, is_startup, investor, pitch_deck_link, nda_required, startup_id) "
                    "VALUES (?, ?, ?, ?, ?, '', ?, '', 'Scheduled', ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                    (data["title"], data["meeting_date"], data["start_time"], data["end_time"], data["location"], data["agenda"],
                     g.user["id"], now_text(), bool(data["is_startup"]), data["investor"] if data["is_startup"] else "",
                     data["pitch_deck_link"] if data["is_startup"] else "", bool(data["nda_required"]) if data["is_startup"] else False, startup_id),
                )
                meeting_id = cursor.fetchone()["id"]
                if data.get("meeting_request_id"):
                    try:
                        request_id = int(data["meeting_request_id"])
                    except ValueError:
                        raise ValueError("The linked meeting request is invalid.")
                    request_update = db.execute(
                        "UPDATE startup_meeting_requests SET status='Meeting Scheduled', scheduled_meeting_id=?, updated_at=? "
                        "WHERE id=? AND startup_id=? AND scheduled_meeting_id IS NULL",
                        (meeting_id, now_text(), request_id, startup_id),
                    )
                    if request_update.rowcount == 0:
                        raise ValueError("The meeting request was already scheduled or no longer matches this startup.")
                add_internal_attendees(db, meeting_id, data["attendee_user_ids"], g.user["id"])
                add_external_attendees(db, meeting_id, external_emails)
                store_meeting_attachments(db, meeting_id)
                insert_audit(db, "meeting_created", "meeting", meeting_id, {"type": "STARTUP" if data["is_startup"] else "INTERNAL", "title": data["title"]}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Meeting created. Download its ICS invite to share with attendees.", "success")
                return redirect(url_for("meeting_detail", meeting_id=meeting_id))
            except ValueError as exc:
                flash(str(exc), "error")
            except Exception:
                app.logger.exception("Meeting creation failed")
                flash("The meeting could not be saved. Check the selected attendees and attachment settings.", "error")
    return render_template("meeting_form.html", meeting=data, users=users, startups=startups, page_title="Schedule meeting")


@app.route("/meetings/<int:meeting_id>", methods=["GET", "POST"])
@login_required
def meeting_detail(meeting_id: int):
    with db_session() as db:
        meeting = get_meeting(db, meeting_id)
        if not meeting or not can_view_meeting(db, meeting, g.user):
            abort(404)
        sensitive_access = can_view_sensitive_meeting(meeting, g.user)
        can_manage = can_manage_meeting(meeting, g.user)

        if request.method == "POST":
            action = request.form.get("action", "save_meeting")
            if action == "delete_meeting":
                if not can_manage:
                    abort(403)
                attachment_rows = db.execute("SELECT stored_name FROM meeting_attachments WHERE meeting_id=?", (meeting_id,)).fetchall()
                for attachment_row in attachment_rows:
                    try:
                        storage_delete(attachment_row["stored_name"])
                    except Exception:
                        app.logger.exception("Could not remove a meeting attachment during deletion")
                insert_audit(db, "meeting_deleted", "meeting", meeting_id, {"type": "STARTUP" if meeting["is_startup"] else "INTERNAL", "title": meeting["title"]}, actor_id=g.user["id"], actor_role=g.user["role"])
                db.execute("DELETE FROM meetings WHERE id=?", (meeting_id,))
                flash("Meeting deleted.", "success")
                return redirect(url_for("meetings_page"))

            if action == "add_action_item":
                if not can_manage:
                    abort(403)
                description = request.form.get("description", "").strip()
                due_date = request.form.get("due_date", "").strip()
                assignee_mode = request.form.get("assignee_mode", "internal").strip().lower()
                manual_name = request.form.get("manual_assignee_name", "").strip()[:160]
                manual_contact = request.form.get("manual_assignee_contact", "").strip()[:180]
                manual_department = request.form.get("manual_assignee_department", "").strip()[:160]
                try:
                    assignee_id = int(request.form.get("assignee_id", ""))
                except (TypeError, ValueError):
                    assignee_id = 0
                assignee = None
                if assignee_mode == "internal":
                    assignee = db.execute("SELECT id FROM users WHERE id=? AND active=1 AND role IN ('admin','intern','executive','mentor')", (assignee_id,)).fetchone()
                elif assignee_mode == "manual":
                    assignee_id = g.user["id"]
                if not description or (assignee_mode == "internal" and not assignee) or (assignee_mode == "manual" and not manual_name) or assignee_mode not in {"internal", "manual"}:
                    flash("Enter an action item and choose an NFED user or provide a manual person's name.", "error")
                else:
                    title = description[:120]
                    task_cursor = db.execute(
                        "INSERT INTO tasks (title, description, assignee_id, manual_assignee_name, manual_assignee_contact, manual_assignee_department, due_date, priority, status, created_by, created_at, updated_at, meeting_id, startup_id) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, 'Normal', 'Not Started', ?, ?, ?, ?, ?) RETURNING id",
                        (title, description, assignee_id, manual_name if assignee_mode == "manual" else "", manual_contact if assignee_mode == "manual" else "", manual_department if assignee_mode == "manual" else "", due_date, g.user["id"], now_text(), now_text(), meeting_id, meeting["startup_id"]),
                    )
                    task_id = task_cursor.fetchone()["id"]
                    audit_data = {"meeting_id": meeting_id, "assignment_type": assignee_mode}
                    if assignee_mode == "internal":
                        audit_data["assignee_id"] = assignee_id
                        insert_notification(db, assignee_id, "Meeting action item assigned", title, url_for("task_detail", task_id=task_id))
                        flash("Action item added and assigned to the selected NFED user.", "success")
                    else:
                        audit_data["assignee_name"] = manual_name
                        audit_data["department"] = manual_department
                        flash("Action item added for the manually entered person. They do not need an NFED account.", "success")
                    insert_audit(db, "meeting_action_item_created", "task", task_id, audit_data, actor_id=g.user["id"], actor_role=g.user["role"])
                return redirect(url_for("meeting_detail", meeting_id=meeting_id))

            if not can_manage:
                abort(403)
            data = meeting_form_data()
            status = request.form.get("status", "Scheduled")
            if status not in {"Scheduled", "Completed", "Cancelled"}:
                status = "Scheduled"
            try:
                if not data["title"] or not data["meeting_date"] or not data["start_time"] or not data["end_time"]:
                    raise ValueError("Enter a title, date, start time and end time.")
                validate_meeting_times(data)
                if meeting["is_startup"] and data["pitch_deck_link"]:
                    parsed = urlparse(data["pitch_deck_link"])
                    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                        raise ValueError("Pitch deck link must be a valid HTTP or HTTPS URL.")
                external_emails = parse_external_emails(data["external_emails"]) if meeting["is_startup"] else []
                startup_id = None
                if meeting["is_startup"] and data["startup_id"]:
                    try:
                        startup_id = int(data["startup_id"])
                    except ValueError:
                        raise ValueError("Choose a valid startup profile.")
                    if not db.execute("SELECT id FROM startups WHERE id=?", (startup_id,)).fetchone():
                        raise ValueError("The selected startup profile no longer exists.")
                # Meeting type is fixed after creation to avoid accidental visibility changes.
                notes = request.form.get("notes", "").strip() if sensitive_access else meeting["notes"]
                investor = request.form.get("investor", "").strip() if meeting["is_startup"] and sensitive_access else meeting["investor"]
                pitch_deck_link = request.form.get("pitch_deck_link", "").strip() if meeting["is_startup"] and sensitive_access else meeting["pitch_deck_link"]
                nda_required = request.form.get("nda_required") == "on" if meeting["is_startup"] and sensitive_access else meeting["nda_required"]
                db.execute(
                    "UPDATE meetings SET title=?, meeting_date=?, start_time=?, end_time=?, location=?, agenda=?, notes=?, status=?, investor=?, pitch_deck_link=?, nda_required=?, startup_id=? WHERE id=?",
                    (data["title"], data["meeting_date"], data["start_time"], data["end_time"], data["location"], data["agenda"], notes,
                     status, investor, pitch_deck_link, bool(nda_required), startup_id, meeting_id),
                )
                db.execute("UPDATE tasks SET startup_id=? WHERE meeting_id=?", (startup_id, meeting_id))
                db.execute("DELETE FROM meeting_attendees WHERE meeting_id=?", (meeting_id,))
                add_internal_attendees(db, meeting_id, data["attendee_user_ids"], meeting["created_by"] or g.user["id"])
                add_external_attendees(db, meeting_id, external_emails)
                if sensitive_access:
                    store_meeting_attachments(db, meeting_id)
                insert_audit(db, "meeting_updated", "meeting", meeting_id, {"status": status, "title": data["title"]}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Meeting record updated.", "success")
                return redirect(url_for("meeting_detail", meeting_id=meeting_id))
            except ValueError as exc:
                flash(str(exc), "error")
            except Exception:
                app.logger.exception("Meeting update failed")
                flash("The meeting could not be updated. Check the details and attachments.", "error")

        meeting = get_meeting(db, meeting_id)
        attendees = meeting_people(db, meeting_id)
        tasks = meeting_task_rows(db, meeting_id)
        attendance = db.execute(
            "SELECT a.*, u.full_name FROM meeting_attendance a JOIN users u ON u.id=a.user_id WHERE a.meeting_id=? ORDER BY u.full_name",
            (meeting_id,),
        ).fetchall()
        own_attendance = db.execute(
            "SELECT * FROM meeting_attendance WHERE meeting_id=? AND user_id=?",
            (meeting_id, g.user["id"]),
        ).fetchone()
        attachments = db.execute(
            "SELECT * FROM meeting_attachments WHERE meeting_id=? ORDER BY id DESC", (meeting_id,)
        ).fetchall() if sensitive_access or not meeting["is_startup"] else []
        users = meeting_form_users(db) if can_manage else []
        startups = db.execute("SELECT id, name, stage FROM startups WHERE status<>'Archived' ORDER BY name").fetchall() if can_manage and meeting["is_startup"] else []
        startup = db.execute("SELECT id, name FROM startups WHERE id=?", (meeting["startup_id"],)).fetchone() if sensitive_access and meeting["startup_id"] else None
        parsed_location = urlparse((meeting["location"] or "").strip())
        join_url = meeting["location"] if parsed_location.scheme in {"http", "https"} and parsed_location.netloc else ""

    return render_template(
        "meeting_detail.html", meeting=meeting, attendees=attendees, tasks=tasks, attendance=attendance,
        own_attendance=own_attendance, attachments=attachments, can_manage=can_manage,
        sensitive_access=sensitive_access, is_attendee=is_meeting_attendee_for_page(attendees, g.user["id"]),
        users=users, startups=startups, startup=startup, join_url=join_url, duration=meeting_duration_label(meeting),
    )


def is_meeting_attendee_for_page(attendees, user_id: int) -> bool:
    return any(row["user_id"] == user_id for row in attendees)


@app.post("/meetings/<int:meeting_id>/check-in")
@login_required
def meeting_check_in(meeting_id: int):
    if g.user["role"] == "founder":
        abort(403)
    with db_session() as db:
        meeting = get_meeting(db, meeting_id)
        if not meeting or not can_view_meeting(db, meeting, g.user):
            abort(404)
        if meeting["is_startup"] and not is_meeting_attendee(db, meeting_id, g.user["id"]):
            abort(403)
        if not meeting["is_startup"] and not is_meeting_attendee(db, meeting_id, g.user["id"]):
            role = {"admin": "Admin", "intern": "Intern", "executive": "Executive", "mentor": "Mentor"}.get(g.user["role"], "Staff")
            db.execute("INSERT INTO meeting_attendees (meeting_id, user_id, email, role) VALUES (?, ?, NULL, ?) ON CONFLICT DO NOTHING",
                       (meeting_id, g.user["id"], role))
        record = db.execute("SELECT * FROM meeting_attendance WHERE meeting_id=? AND user_id=?", (meeting_id, g.user["id"])).fetchone()
        if record:
            flash("You have already checked in to this meeting.", "error")
        else:
            db.execute("INSERT INTO meeting_attendance (meeting_id, user_id, check_in) VALUES (?, ?, ?)",
                       (meeting_id, g.user["id"], now_text()))
            flash("Meeting check-in recorded.", "success")
    return redirect(url_for("meeting_detail", meeting_id=meeting_id))


@app.post("/meetings/<int:meeting_id>/check-out")
@login_required
def meeting_check_out(meeting_id: int):
    if g.user["role"] == "founder":
        abort(403)
    with db_session() as db:
        meeting = get_meeting(db, meeting_id)
        if not meeting or not can_view_meeting(db, meeting, g.user):
            abort(404)
        if meeting["is_startup"] and not is_meeting_attendee(db, meeting_id, g.user["id"]):
            abort(403)
        record = db.execute("SELECT * FROM meeting_attendance WHERE meeting_id=? AND user_id=?", (meeting_id, g.user["id"])).fetchone()
        if not record:
            flash("Check in before checking out.", "error")
        elif record["check_out"]:
            flash("You have already checked out of this meeting.", "error")
        else:
            db.execute("UPDATE meeting_attendance SET check_out=? WHERE id=?", (now_text(), record["id"]))
            flash("Meeting check-out recorded.", "success")
    return redirect(url_for("meeting_detail", meeting_id=meeting_id))


@app.get("/meetings/attachments/<int:attachment_id>")
@login_required
def meeting_attachment_download(attachment_id: int):
    with db_session() as db:
        attachment = db.execute(
            "SELECT a.*, m.is_startup, m.created_by FROM meeting_attachments a JOIN meetings m ON m.id=a.meeting_id WHERE a.id=?",
            (attachment_id,),
        ).fetchone()
        if not attachment:
            abort(404)
        meeting = get_meeting(db, attachment["meeting_id"])
        if not can_view_meeting(db, meeting, g.user):
            abort(404)
        if meeting["is_startup"] and not can_view_sensitive_meeting(meeting, g.user):
            abort(404)
        stored_name = attachment["stored_name"]
    try:
        content = storage_download(stored_name)
    except Exception:
        app.logger.exception("Meeting attachment download failed")
        abort(404)
    mimetype = mimetypes.guess_type(attachment["upload_name"])[0] or "application/octet-stream"
    return send_file(BytesIO(content), mimetype=mimetype, as_attachment=True, download_name=attachment["upload_name"])


@app.get("/meetings/<int:meeting_id>/calendar.ics")
@login_required
def meeting_calendar(meeting_id: int):
    with db_session() as db:
        meeting = get_meeting(db, meeting_id)
        if not meeting or not can_view_meeting(db, meeting, g.user):
            abort(404)
        attendees = meeting_people(db, meeting_id)
    local_zone = timezone()
    start_local = datetime.strptime(f"{meeting['meeting_date']} {meeting['start_time']}", "%Y-%m-%d %H:%M").replace(tzinfo=local_zone)
    end_local = datetime.strptime(f"{meeting['meeting_date']} {meeting['end_time']}", "%Y-%m-%d %H:%M").replace(tzinfo=local_zone)
    start_utc = start_local.astimezone(datetime_timezone.utc)
    end_utc = end_local.astimezone(datetime_timezone.utc)
    stamp = datetime.now(datetime_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//NFED//Meetings//EN", "CALSCALE:GREGORIAN",
        "METHOD:REQUEST", "BEGIN:VEVENT", f"UID:officeflow-{meeting_id}@officeflow", f"DTSTAMP:{stamp}",
        f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}", f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{ics_escape(meeting['title'])}", f"LOCATION:{ics_escape(meeting['location'])}",
        f"DESCRIPTION:{ics_escape(meeting['agenda'])}",
    ]
    if meeting["is_startup"]:
        lines.append("CLASS:CONFIDENTIAL")
    for attendee in attendees:
        if attendee["email"]:
            lines.append(f"ATTENDEE;ROLE=REQ-PARTICIPANT;RSVP=TRUE:mailto:{attendee['email']}")
    lines.extend([
        "BEGIN:VALARM", "TRIGGER:-PT30M", "ACTION:DISPLAY", "DESCRIPTION:Meeting starts in 30 minutes", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR",
    ])
    body = "\r\n".join(ics_fold(line) for line in lines) + "\r\n"
    return Response(body, mimetype="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=officeflow-meeting-{meeting_id}.ics"})


@app.route("/admin/office-settings", methods=["GET", "POST"])
@admin_required
def office_settings_page():
    with db_session() as db:
        settings = db.execute("SELECT * FROM office_settings WHERE id=1").fetchone()
        if request.method == "POST":
            office_name = request.form.get("office_name", "Main Office").strip()[:100] or "Main Office"
            try:
                latitude = float(request.form.get("latitude", ""))
                longitude = float(request.form.get("longitude", ""))
                radius_m = int(request.form.get("radius_m", "150"))
                max_accuracy_m = int(request.form.get("max_accuracy_m", "100"))
                if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    raise ValueError
                if not (50 <= radius_m <= 1000 and 10 <= max_accuracy_m <= 200):
                    raise ValueError
            except (TypeError, ValueError):
                flash("Enter valid coordinates, a radius between 50 and 1,000 metres, and maximum GPS accuracy between 10 and 200 metres.", "error")
            else:
                db.execute(
                    "UPDATE office_settings SET office_name=?, latitude=?, longitude=?, radius_m=?, max_accuracy_m=?, updated_at=? WHERE id=1",
                    (office_name, latitude, longitude, radius_m, max_accuracy_m, now_text()),
                )
                insert_audit(db, "office_location_updated", "office_settings", 1, {"office_name": office_name, "radius_m": radius_m, "max_accuracy_m": max_accuracy_m}, actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Office check-in location saved.", "success")
                return redirect(url_for("office_settings_page"))
            settings = db.execute("SELECT * FROM office_settings WHERE id=1").fetchone()
    configured = settings and settings["latitude"] is not None and settings["longitude"] is not None
    google_maps_url = google_maps_search_url(settings["latitude"], settings["longitude"]) if configured else None
    google_directions_url = google_maps_directions_url(settings["latitude"], settings["longitude"]) if configured else None
    return render_template(
        "office_settings.html", settings=settings, configured=configured,
        today_pin=daily_office_pin(app.config["SECRET_KEY"], today_text()),
        google_maps_url=google_maps_url, google_directions_url=google_directions_url,
    )


def _render_staff_dashboard():
    """Render the shared Intern/Executive workspace with role-appropriate labels."""
    today = today_text()
    with db_session() as db:
        attendance = db.execute("SELECT * FROM attendance WHERE user_id=? AND work_date=?", (g.user["id"], today)).fetchone()
        reports = db.execute("SELECT * FROM reports WHERE user_id=? ORDER BY work_date DESC, submitted_at DESC LIMIT 8", (g.user["id"],)).fetchall()
        meetings = db.execute(
            "SELECT m.* FROM meetings m WHERE m.meeting_date >= ? AND m.status='Scheduled' "
            "AND (m.is_startup=FALSE OR m.created_by=? OR EXISTS "
            "(SELECT 1 FROM meeting_attendees ma WHERE ma.meeting_id=m.id AND ma.user_id=?)) "
            "ORDER BY m.meeting_date, m.start_time LIMIT 5",
            (today, g.user["id"], g.user["id"]),
        ).fetchall()
        tasks = db.execute("SELECT * FROM tasks WHERE assignee_id=? AND COALESCE(manual_assignee_name,'')='' AND status NOT IN ('Completed') ORDER BY CASE WHEN due_date='' THEN 1 ELSE 0 END, due_date LIMIT 5", (g.user["id"],)).fetchall()
        task_total = db.execute("SELECT COUNT(*) AS n FROM tasks WHERE assignee_id=? AND COALESCE(manual_assignee_name,'')=''", (g.user["id"],)).fetchone()["n"]
        task_completed = db.execute("SELECT COUNT(*) AS n FROM tasks WHERE assignee_id=? AND COALESCE(manual_assignee_name,'')='' AND status='Completed'", (g.user["id"],)).fetchone()["n"]
        attendance_days = db.execute("SELECT COUNT(*) AS n FROM attendance WHERE user_id=?", (g.user["id"],)).fetchone()["n"]
        office_settings = db.execute("SELECT office_name, latitude, longitude, radius_m FROM office_settings WHERE id=1").fetchone()
        leave_requests = db.execute(
            "SELECT id, leave_type, start_date, end_date, day_part, status, created_at "
            "FROM leave_requests WHERE requester_id=? ORDER BY created_at DESC, id DESC LIMIT 4",
            (g.user["id"],),
        ).fetchall()
        pending_intern_leave_requests = 0
        if g.user["role"] == "executive":
            pending_intern_leave_requests = db.execute(
                "SELECT COUNT(*) AS n FROM leave_requests lr JOIN users u ON u.id=lr.requester_id "
                "WHERE lr.status='Pending' AND u.role='intern'"
            ).fetchone()["n"]
    office_configured = bool(office_settings and office_settings["latitude"] is not None and office_settings["longitude"] is not None)
    office_maps_url = google_maps_search_url(office_settings["latitude"], office_settings["longitude"]) if office_configured else None
    office_directions_url = google_maps_directions_url(office_settings["latitude"], office_settings["longitude"]) if office_configured else None
    office_map_embed_url = google_maps_embed_url(office_settings["latitude"], office_settings["longitude"]) if office_configured else None
    task_completion = round((task_completed / task_total) * 100) if task_total else 0
    return render_template(
        "intern_dashboard.html", attendance=attendance, reports=reports, meetings=meetings, tasks=tasks,
        office_configured=office_configured, office_radius=office_settings["radius_m"] if office_configured else None,
        office_name=office_settings["office_name"] if office_settings else "Main Office",
        office_maps_url=office_maps_url, office_directions_url=office_directions_url,
        office_map_embed_url=office_map_embed_url, task_total=task_total, task_completed=task_completed,
        task_completion=task_completion, attendance_days=attendance_days, leave_requests=leave_requests,
        pending_intern_leave_requests=pending_intern_leave_requests,
        dashboard_role="Executive" if g.user["role"] == "executive" else "Intern",
    )


@app.route("/intern")
@intern_required
def intern_dashboard():
    return _render_staff_dashboard()


@app.route("/executive")
@executive_required
def executive_dashboard():
    return _render_staff_dashboard()


@app.post("/intern/check-in")
@intern_required
def check_in():
    today = today_text()
    try:
        latitude = float(request.form.get("latitude", ""))
        longitude = float(request.form.get("longitude", ""))
        accuracy = float(request.form.get("accuracy", ""))
        position_timestamp = float(request.form.get("position_timestamp", ""))
    except (TypeError, ValueError):
        flash("Office check-in needs your current device location. Allow location access and try again.", "error")
        return redirect(url_for(staff_dashboard_endpoint()))
    if not all(math.isfinite(value) for value in (latitude, longitude, accuracy, position_timestamp)):
        flash("Your device returned an invalid location. Please try again.", "error")
        return redirect(url_for(staff_dashboard_endpoint()))
    if accuracy <= 0:
        flash("Your location accuracy could not be verified. Try again outdoors or near a window.", "error")
        return redirect(url_for(staff_dashboard_endpoint()))
    # Refuse stale browser fixes; location must have been obtained for this check-in.
    if abs(datetime.now(datetime_timezone.utc).timestamp() - position_timestamp / 1000) > 120:
        flash("Your location reading is too old. Press Check in and allow a fresh location reading.", "error")
        return redirect(url_for(staff_dashboard_endpoint()))
    entered_pin = request.form.get("office_pin", "").strip()
    expected_pin = daily_office_pin(app.config["SECRET_KEY"], today)
    if not secrets.compare_digest(entered_pin, expected_pin):
        flash("The office check-in code is incorrect. Ask your office administrator for today's code.", "error")
        return redirect(url_for(staff_dashboard_endpoint()))
    with db_session() as db:
        settings = db.execute("SELECT * FROM office_settings WHERE id=1").fetchone()
        if not settings or settings["latitude"] is None or settings["longitude"] is None:
            flash("Office location is not configured yet. Please contact your administrator.", "error")
            return redirect(url_for(staff_dashboard_endpoint()))
        if accuracy > float(settings["max_accuracy_m"]):
            flash(f"Location accuracy is too low ({accuracy:.0f} m). The allowed maximum is {settings['max_accuracy_m']} m. Try again with precise location enabled.", "error")
            return redirect(url_for(staff_dashboard_endpoint()))
        try:
            distance = haversine_distance_m(latitude, longitude, float(settings["latitude"]), float(settings["longitude"]))
        except ValueError:
            flash("Your device returned invalid coordinates. Please try again.", "error")
            return redirect(url_for(staff_dashboard_endpoint()))
        if distance + accuracy > float(settings["radius_m"]):
            flash(f"Your location could not be confirmed fully inside the office boundary (about {distance:.0f} m away with {accuracy:.0f} m GPS uncertainty). Move closer to the office centre or try again with a better GPS signal.", "error")
            return redirect(url_for(staff_dashboard_endpoint()))
        record = db.execute("SELECT * FROM attendance WHERE user_id=? AND work_date=?", (g.user["id"], today)).fetchone()
        if record:
            flash("You have already checked in today.", "error")
        else:
            db.execute(
                "INSERT INTO attendance (user_id, work_date, check_in, location_verified, distance_m, accuracy_m, verification_method) VALUES (?, ?, ?, 1, ?, ?, 'GPS + daily office code')",
                (g.user["id"], today, now_text(), round(distance, 1), round(accuracy, 1)),
            )
            insert_audit(db, "office_check_in", "attendance", g.user["id"], {"work_date": today, "distance_m": round(distance, 1), "accuracy_m": round(accuracy, 1)}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Office check-in successful. Your location was verified inside the office area.", "success")
    return redirect(url_for(staff_dashboard_endpoint()))


@app.post("/intern/check-out")
@intern_required
def check_out():
    today = today_text()
    with db_session() as db:
        record = db.execute("SELECT * FROM attendance WHERE user_id=? AND work_date=?", (g.user["id"], today)).fetchone()
        if not record:
            flash("Please check in first.", "error")
        elif record["check_out"]:
            flash("You have already checked out today.", "error")
        else:
            db.execute("UPDATE attendance SET check_out=? WHERE id=?", (now_text(), record["id"]))
            insert_audit(db, "office_check_out", "attendance", record["id"], {"work_date": today}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Checked out successfully.", "success")
    return redirect(url_for(staff_dashboard_endpoint()))


@app.route("/intern/report", methods=["GET", "POST"])
@intern_required
def new_report():
    if request.method == "POST":
        work_done = request.form.get("work_done", "").strip()
        blockers = request.form.get("blockers", "").strip()
        next_plan = request.form.get("next_plan", "").strip()
        work_date = request.form.get("work_date", today_text())
        upload = request.files.get("attachment")
        upload_name = ""
        stored_name = ""
        if not work_done:
            flash("Please describe the work you completed.", "error")
        elif upload and upload.filename:
            if not allowed_file(upload.filename):
                flash("This file type is not allowed. Please upload a document, image, spreadsheet, PDF, or ZIP file.", "error")
                return render_template("report_form.html", work_date=work_date)
            try:
                upload_name, stored_name = store_report_upload(upload)
            except (ValueError, RuntimeError) as exc:
                flash(str(exc), "error")
                return render_template("report_form.html", work_date=work_date)
            except Exception:
                app.logger.exception("Report attachment upload failed")
                flash("The attachment could not be uploaded. Please check the cloud storage settings and try again.", "error")
                return render_template("report_form.html", work_date=work_date)
        if work_done:
            with db_session() as db:
                cursor = db.execute("INSERT INTO reports (user_id, work_date, work_done, blockers, next_plan, upload_name, stored_name, submitted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                                    (g.user["id"], work_date, work_done, blockers, next_plan, upload_name, stored_name, now_text()))
                report_id = cursor.fetchone()["id"]
                insert_audit(db, "daily_report_submitted", "report", report_id, {"work_date": work_date}, actor_id=g.user["id"], actor_role=g.user["role"])
                managers = db.execute("SELECT id FROM users WHERE active=1 AND role IN ('admin','executive')").fetchall()
                for manager in managers:
                    insert_notification(db, manager["id"], "New daily work report", f"{g.user['full_name']} submitted a report for {work_date}.", url_for("report_detail", report_id=report_id))
            flash("Daily work report submitted.", "success")
            return redirect(url_for(staff_dashboard_endpoint()))
    return render_template("report_form.html", work_date=today_text())


@app.route("/admin/reports")
@admin_or_executive_required
def admin_reports():
    with db_session() as db:
        if g.user["role"] == "admin":
            reports = db.execute("SELECT r.*, u.full_name, u.role FROM reports r JOIN users u ON u.id=r.user_id ORDER BY r.work_date DESC, r.submitted_at DESC").fetchall()
        else:
            reports = db.execute("SELECT r.*, u.full_name, u.role FROM reports r JOIN users u ON u.id=r.user_id WHERE u.role='intern' ORDER BY r.work_date DESC, r.submitted_at DESC").fetchall()
    return render_template("admin_reports.html", reports=reports)


@app.route("/reports/<int:report_id>", methods=["GET", "POST"])
@login_required
def report_detail(report_id: int):
    with db_session() as db:
        report = db.execute("SELECT r.*, u.full_name, u.role AS submitter_role FROM reports r JOIN users u ON u.id=r.user_id WHERE r.id=?", (report_id,)).fetchone()
        if not report:
            abort(404)
        can_review_report = (
            g.user["role"] == "admin"
            or (g.user["role"] == "executive" and report["submitter_role"] == "intern")
        )
        if not can_review_report and report["user_id"] != g.user["id"]:
            abort(403)
        if request.method == "POST":
            if not can_review_report:
                abort(403)
            status = request.form.get("review_status", "Pending")
            if status not in {"Pending", "Reviewed", "Needs Revision"}:
                status = "Pending"
            comment = request.form.get("supervisor_comment", "").strip()[:2000]
            db.execute("UPDATE reports SET review_status=?, supervisor_comment=? WHERE id=?", (status, comment, report_id))
            insert_notification(db, report["user_id"], "Daily report reviewed", f"Your report for {report['work_date']} was marked {status}.", url_for("report_detail", report_id=report_id))
            insert_audit(db, "daily_report_reviewed", "report", report_id, {"status": status}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Report review saved.", "success")
            return redirect(url_for("report_detail", report_id=report_id))
        report = db.execute("SELECT r.*, u.full_name, u.role AS submitter_role FROM reports r JOIN users u ON u.id=r.user_id WHERE r.id=?", (report_id,)).fetchone()
    return render_template("report_detail.html", report=report, can_review_report=can_review_report)


@app.get("/reports/<int:report_id>/attachment")
@login_required
def report_attachment(report_id: int):
    with db_session() as db:
        report = db.execute("SELECT r.*, u.role AS submitter_role FROM reports r JOIN users u ON u.id=r.user_id WHERE r.id=?", (report_id,)).fetchone()
    if not report:
        abort(404)
    can_review_report = (
        g.user["role"] == "admin"
        or (g.user["role"] == "executive" and report["submitter_role"] == "intern")
    )
    if not can_review_report and report["user_id"] != g.user["id"]:
        abort(403)
    if not report["stored_name"]:
        abort(404)
    try:
        if DATABASE_URL:
            content = storage_download(report["stored_name"])
            return send_file(BytesIO(content), as_attachment=True, download_name=report["upload_name"] or "attachment")
        return send_from_directory(UPLOAD_DIR, report["stored_name"], as_attachment=True, download_name=report["upload_name"])
    except FileNotFoundError:
        abort(404)


@app.route("/admin/attendance")
@admin_required
def admin_attendance():
    month = request.args.get("month", today_text()[:7])
    first, following = next_month_start(month)

    # Daily search is read-only: it displays existing check-ins for the selected
    # office date and does not create, modify, or export attendance records.
    selected_date = (request.args.get("date") or today_text()).strip()
    try:
        parsed_selected_date = date.fromisoformat(selected_date)
        if parsed_selected_date.isoformat() != selected_date:
            raise ValueError("Date must use YYYY-MM-DD format.")
    except ValueError:
        abort(400, description="Choose a valid attendance date.")

    with db_session() as db:
        records = db.execute("SELECT a.*, u.full_name, u.role AS staff_role, u.id AS staff_id FROM attendance a JOIN users u ON u.id=a.user_id WHERE a.work_date >= ? AND a.work_date < ? ORDER BY u.full_name, a.work_date", (first, following)).fetchall()
        daily_present_rows = db.execute(
            "SELECT a.*, u.full_name, u.role AS staff_role, u.id AS staff_id "
            "FROM attendance a JOIN users u ON u.id=a.user_id "
            "WHERE a.work_date=? AND a.check_in IS NOT NULL "
            "ORDER BY LOWER(u.full_name), a.check_in",
            (selected_date,),
        ).fetchall()
        approved_leaves = db.execute(
            "SELECT lr.*, u.full_name, u.role AS staff_role FROM leave_requests lr JOIN users u ON u.id=lr.requester_id "
            "WHERE lr.status='Approved' AND lr.start_date<? AND lr.end_date>=? ORDER BY lr.start_date, u.full_name",
            (following, first),
        ).fetchall()
        active_interns = db.execute("SELECT COUNT(*) AS n FROM users WHERE role IN ('intern','executive') AND active=1").fetchone()["n"]
        staff = db.execute("SELECT id, full_name, username, role FROM users WHERE role IN ('intern','executive') ORDER BY full_name").fetchall()
    daily_present = []
    for row in daily_present_rows:
        item = dict(row)
        item["hours"] = duration_hours(item["check_in"], item["check_out"])
        daily_present.append(item)
    today = now_dt().date()
    iso_calendar = today.isocalendar()
    selected_week = f"{iso_calendar.year}-W{iso_calendar.week:02d}"
    summary_map = {person["id"]: {"full_name": person["full_name"], "role": person["role"], "days": 0, "hours": 0.0, "missing_checkout": 0, "leave_days": 0.0} for person in staff}
    for record in records:
        item = summary_map.setdefault(record["staff_id"], {"full_name": record["full_name"], "role": record["staff_role"], "days": 0, "hours": 0.0, "missing_checkout": 0, "leave_days": 0.0})
        item["days"] += 1
        item["hours"] += duration_hours(record["check_in"], record["check_out"])
        if not record["check_out"]:
            item["missing_checkout"] += 1
    for leave in approved_leaves:
        item = summary_map.setdefault(leave["requester_id"], {"full_name": leave["full_name"], "role": leave["staff_role"], "days": 0, "hours": 0.0, "missing_checkout": 0, "leave_days": 0.0})
        item["leave_days"] += leave_duration_days(leave["start_date"], leave["end_date"], leave["day_part"], first, (date.fromisoformat(following) - timedelta(days=1)).isoformat())
    summary = sorted(summary_map.values(), key=lambda row: row["full_name"].lower())
    leave_rows = []
    for leave in approved_leaves:
        item = dict(leave)
        item["days"] = leave_duration_days(item["start_date"], item["end_date"], item["day_part"], first, (date.fromisoformat(following) - timedelta(days=1)).isoformat())
        leave_rows.append(item)
    return render_template(
        "admin_attendance.html", records=records, selected_month=month,
        selected_week=selected_week, staff=staff, active_staff=active_interns,
        summary=summary, approved_leaves=leave_rows,
        selected_date=selected_date, daily_present=daily_present,
    )


@app.route("/my-attendance")
@intern_required
def my_attendance():
    with db_session() as db:
        records = db.execute("SELECT * FROM attendance WHERE user_id=? ORDER BY work_date DESC LIMIT 60", (g.user["id"],)).fetchall()
    return render_template("my_attendance.html", records=records)


@app.route("/leave", methods=["GET", "POST"])
@intern_required
def leave_page():
    """Interns and Executives may submit and manage their own leave requests."""
    if request.method == "POST":
        leave_type = request.form.get("leave_type", "").strip()
        start_raw = request.form.get("start_date", "").strip()
        end_raw = request.form.get("end_date", "").strip()
        day_part = request.form.get("day_part", "Full day").strip()
        reason = request.form.get("reason", "").strip()
        upload = request.files.get("attachment")
        try:
            allowed_types = {"Casual", "Sick", "Annual", "Personal", "Unpaid", "Other"}
            if leave_type not in allowed_types:
                raise ValueError("Select a valid leave type.")
            if day_part not in {"Full day", "First half", "Second half"}:
                raise ValueError("Select a valid leave duration.")
            try:
                start = date.fromisoformat(start_raw)
                end = date.fromisoformat(end_raw)
            except ValueError:
                raise ValueError("Enter valid start and end dates.")
            if start.isoformat() != start_raw or end.isoformat() != end_raw:
                raise ValueError("Enter valid start and end dates.")
            if start < now_dt().date():
                raise ValueError("Leave requests must start today or on a future date.")
            if end < start:
                raise ValueError("The end date cannot be before the start date.")
            if day_part != "Full day" and start != end:
                raise ValueError("Half-day leave must be for a single date.")
            if not 10 <= len(reason) <= 2000:
                raise ValueError("Please provide a reason between 10 and 2,000 characters.")
            with db_session() as db:
                overlap = db.execute(
                    "SELECT id FROM leave_requests WHERE requester_id=? AND status IN ('Pending','Approved') "
                    "AND start_date<=? AND end_date>=? LIMIT 1",
                    (g.user["id"], end_raw, start_raw),
                ).fetchone()
                if overlap:
                    raise ValueError("You already have a pending or approved leave request covering part of those dates.")
                attachment_name = attachment_path = attachment_type = ""
                if upload and upload.filename:
                    attachment_name, attachment_path, attachment_type = store_leave_upload(upload, g.user["id"])
                cursor = db.execute(
                    "INSERT INTO leave_requests (requester_id, leave_type, start_date, end_date, day_part, reason, status, "
                    "attachment_name, attachment_path, attachment_type, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?, ?, ?, ?, ?) RETURNING id",
                    (g.user["id"], leave_type, start_raw, end_raw, day_part, reason, attachment_name, attachment_path,
                     attachment_type, now_text(), now_text()),
                )
                leave_id = cursor.fetchone()["id"]
                insert_audit(db, "leave_request_submitted", "leave_request", leave_id, {
                    "leave_type": leave_type, "start_date": start_raw, "end_date": end_raw,
                    "day_part": day_part, "has_attachment": bool(attachment_path),
                }, actor_id=g.user["id"], actor_role=g.user["role"])
                approver_roles = ("admin",) if g.user["role"] == "executive" else ("admin", "executive")
                placeholders = ",".join("?" for _ in approver_roles)
                approvers = db.execute(f"SELECT id FROM users WHERE active=1 AND role IN ({placeholders})", approver_roles).fetchall()
                message = (f"{g.user['full_name']} ({g.user['role'].title()}) submitted a {leave_type.lower()} leave request "
                           f"for {start_raw} to {end_raw} ({day_part}).")
                for approver in approvers:
                    insert_notification(db, approver["id"], "New leave request", message, "/admin/leave-requests")
            flash("Leave request submitted. You will be notified when it is reviewed.", "success")
            return redirect(url_for("leave_page"))
        except ValueError as exc:
            flash(str(exc), "error")
        except Exception:
            app.logger.exception("Leave request could not be submitted")
            flash("Your leave request could not be saved. Please try again or contact support.", "error")

    with db_session() as db:
        requests_rows = db.execute(
            "SELECT lr.*, reviewer.full_name AS reviewer_name FROM leave_requests lr "
            "LEFT JOIN users reviewer ON reviewer.id=lr.reviewed_by "
            "WHERE lr.requester_id=? ORDER BY lr.created_at DESC, lr.id DESC LIMIT 100",
            (g.user["id"],),
        ).fetchall()
        pending_count = db.execute("SELECT COUNT(*) AS n FROM leave_requests WHERE requester_id=? AND status='Pending'", (g.user["id"],)).fetchone()["n"]
        approved_count = db.execute("SELECT COUNT(*) AS n FROM leave_requests WHERE requester_id=? AND status='Approved'", (g.user["id"],)).fetchone()["n"]
    return render_template("leave.html", leave_requests=requests_rows, pending_count=pending_count,
                           approved_count=approved_count, today=today_text())


@app.route("/leave/<int:leave_id>/cancel", methods=["POST"])
@intern_required
def cancel_leave_request(leave_id: int):
    with db_session() as db:
        leave = db.execute("SELECT * FROM leave_requests WHERE id=? AND requester_id=?", (leave_id, g.user["id"])).fetchone()
        if not leave:
            abort(404)
        if leave["status"] != "Pending":
            flash("Only pending leave requests can be cancelled. Contact an approver for help with an approved request.", "error")
            return redirect(url_for("leave_page"))
        db.execute("UPDATE leave_requests SET status='Cancelled', updated_at=? WHERE id=? AND status='Pending'", (now_text(), leave_id))
        insert_audit(db, "leave_request_cancelled", "leave_request", leave_id,
                     {"start_date": leave["start_date"], "end_date": leave["end_date"]},
                     actor_id=g.user["id"], actor_role=g.user["role"])
        approver_roles = ("admin",) if g.user["role"] == "executive" else ("admin", "executive")
        placeholders = ",".join("?" for _ in approver_roles)
        approvers = db.execute(f"SELECT id FROM users WHERE active=1 AND role IN ({placeholders})", approver_roles).fetchall()
        for approver in approvers:
            insert_notification(db, approver["id"], "Leave request cancelled",
                                f"{g.user['full_name']} cancelled leave request #{leave_id}.", "/admin/leave-requests")
    flash("Pending leave request cancelled.", "success")
    return redirect(url_for("leave_page"))


@app.route("/admin/leave-requests", methods=["GET"])
@admin_or_executive_required
def admin_leave_requests():
    selected_status = request.args.get("status", "All").strip()
    valid_statuses = {"All", "Pending", "Approved", "Rejected", "Cancelled"}
    if selected_status not in valid_statuses:
        selected_status = "All"
    params = []
    filters = []
    if g.user["role"] == "executive":
        filters.append("u.role='intern'")
    if selected_status != "All":
        filters.append("lr.status=?")
        params.append(selected_status)
    where_sql = (" WHERE " + " AND ".join(filters)) if filters else ""
    with db_session() as db:
        requests_rows = db.execute(
            "SELECT lr.*, u.full_name AS requester_name, u.email AS requester_email, u.role AS requester_role, "
            "reviewer.full_name AS reviewer_name FROM leave_requests lr "
            "JOIN users u ON u.id=lr.requester_id LEFT JOIN users reviewer ON reviewer.id=lr.reviewed_by"
            + where_sql + " ORDER BY CASE WHEN lr.status='Pending' THEN 0 ELSE 1 END, lr.created_at DESC, lr.id DESC LIMIT 250",
            tuple(params),
        ).fetchall()
        if g.user["role"] == "executive":
            pending_count = db.execute("SELECT COUNT(*) AS n FROM leave_requests lr JOIN users u ON u.id=lr.requester_id WHERE lr.status='Pending' AND u.role='intern'").fetchone()["n"]
        else:
            pending_count = db.execute("SELECT COUNT(*) AS n FROM leave_requests WHERE status='Pending'").fetchone()["n"]
        status_counts = {row["status"]: row["n"] for row in db.execute(
            "SELECT lr.status, COUNT(*) AS n FROM leave_requests lr JOIN users u ON u.id=lr.requester_id "
            + ("WHERE u.role='intern' " if g.user["role"] == "executive" else "") + "GROUP BY lr.status"
        ).fetchall()}
    return render_template("admin_leave_requests.html", leave_requests=requests_rows, selected_status=selected_status,
                           pending_count=pending_count, status_counts=status_counts)


@app.route("/admin/leave-requests/<int:leave_id>/decision", methods=["POST"])
@admin_or_executive_required
def decide_leave_request(leave_id: int):
    decision = request.form.get("decision", "").strip()
    comment = request.form.get("decision_comment", "").strip()
    if decision not in {"Approved", "Rejected"}:
        abort(400, description="Choose approve or reject.")
    if len(comment) > 1000:
        flash("Reviewer comments must be 1,000 characters or fewer.", "error")
        return redirect(url_for("admin_leave_requests"))
    with db_session() as db:
        leave = db.execute(
            "SELECT lr.*, u.full_name AS requester_name, u.role AS requester_role FROM leave_requests lr "
            "JOIN users u ON u.id=lr.requester_id WHERE lr.id=?", (leave_id,)
        ).fetchone()
        if not leave:
            abort(404)
        if leave["requester_id"] == g.user["id"]:
            abort(403, description="You cannot approve or reject your own leave request.")
        if g.user["role"] == "executive" and leave["requester_role"] != "intern":
            abort(403)
        if leave["status"] != "Pending":
            flash("This leave request has already been reviewed or cancelled.", "error")
            return redirect(url_for("admin_leave_requests"))
        cursor = db.execute(
            "UPDATE leave_requests SET status=?, decision_comment=?, reviewed_by=?, reviewed_at=?, updated_at=? "
            "WHERE id=? AND status='Pending'",
            (decision, comment, g.user["id"], now_text(), now_text(), leave_id),
        )
        if cursor.rowcount != 1:
            flash("This request was updated by another reviewer. Refresh the list.", "error")
            return redirect(url_for("admin_leave_requests"))
        insert_audit(db, f"leave_request_{decision.lower()}", "leave_request", leave_id, {
            "requester_id": leave["requester_id"], "requester_role": leave["requester_role"],
            "start_date": leave["start_date"], "end_date": leave["end_date"], "comment": comment,
        }, actor_id=g.user["id"], actor_role=g.user["role"])
        insert_notification(db, leave["requester_id"], f"Leave request {decision.lower()}",
                            f"Your leave request for {leave['start_date']} to {leave['end_date']} was {decision.lower()}."
                            + (f" Reviewer comment: {comment}" if comment else ""), "/leave")
    flash(f"Leave request {decision.lower()}.", "success")
    return redirect(url_for("admin_leave_requests"))


@app.route("/leave/<int:leave_id>/attachment")
@login_required
def leave_attachment(leave_id: int):
    with db_session() as db:
        leave = db.execute(
            "SELECT lr.*, u.role AS requester_role FROM leave_requests lr JOIN users u ON u.id=lr.requester_id WHERE lr.id=?",
            (leave_id,),
        ).fetchone()
    if not leave or not leave["attachment_path"]:
        abort(404)
    own_request = leave["requester_id"] == g.user["id"]
    reviewer_access = (g.user["role"] == "admin" or
                       (g.user["role"] == "executive" and leave["requester_role"] == "intern"))
    if not own_request and not reviewer_access:
        abort(403)
    try:
        content = storage_download(leave["attachment_path"])
    except FileNotFoundError:
        abort(404)
    except Exception:
        app.logger.exception("Leave attachment download failed for request %s", leave_id)
        abort(404)
    return send_file(BytesIO(content), as_attachment=True,
                     download_name=leave["attachment_name"] or f"leave-request-{leave_id}-attachment",
                     mimetype=leave["attachment_type"] or "application/octet-stream")


@app.route("/tasks")
@login_required
def tasks_page():
    with db_session() as db:
        assignee_name_sql = "COALESCE(NULLIF(t.manual_assignee_name,''), u.full_name)"
        assignee_role_sql = "CASE WHEN COALESCE(t.manual_assignee_name,'')<>'' THEN 'external' ELSE u.role END"
        select_sql = f"SELECT t.*, {assignee_name_sql} AS assignee_name, {assignee_role_sql} AS assignee_role, s.name AS startup_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id LEFT JOIN startups s ON s.id=t.startup_id"
        if g.user["role"] == "admin":
            tasks = db.execute(select_sql + " ORDER BY CASE WHEN t.status='Completed' THEN 1 ELSE 0 END, CASE WHEN t.due_date='' THEN 1 ELSE 0 END, t.due_date, t.created_at DESC").fetchall()
        elif g.user["role"] == "executive":
            tasks = db.execute(select_sql + " WHERE (t.assignee_id=? AND COALESCE(t.manual_assignee_name,'')='') OR (t.created_by=? AND (u.role='intern' OR COALESCE(t.manual_assignee_name,'')<>'')) ORDER BY CASE WHEN t.status='Completed' THEN 1 ELSE 0 END, CASE WHEN t.due_date='' THEN 1 ELSE 0 END, t.due_date, t.created_at DESC", (g.user["id"], g.user["id"])).fetchall()
        else:
            tasks = db.execute(select_sql + " WHERE t.assignee_id=? AND COALESCE(t.manual_assignee_name,'')='' ORDER BY CASE WHEN t.status='Completed' THEN 1 ELSE 0 END, CASE WHEN t.due_date='' THEN 1 ELSE 0 END, t.due_date", (g.user["id"],)).fetchall()
    can_assign_tasks = g.user["role"] in {"admin", "executive"}
    return render_template("tasks.html", tasks=tasks, can_assign_tasks=can_assign_tasks)


@app.route("/tasks/new", methods=["GET", "POST"])
@admin_or_executive_required
def new_task():
    selected_startup_id = request.values.get("startup_id", "").strip()
    with db_session() as db:
        if g.user["role"] == "executive":
            # Executives retain their existing registered-user restriction: Interns only.
            interns = db.execute("SELECT id, full_name, role FROM users WHERE role='intern' AND active=1 ORDER BY full_name").fetchall()
        else:
            interns = db.execute("SELECT id, full_name, role FROM users WHERE role IN ('intern','executive') AND active=1 ORDER BY full_name").fetchall()
        startups = db.execute("SELECT id, name FROM startups WHERE status='Active' ORDER BY name").fetchall()
        if selected_startup_id and not any(str(item["id"]) == selected_startup_id for item in startups):
            selected_startup_id = ""
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            assignee_mode = request.form.get("assignee_mode", "internal").strip().lower()
            assignee_id_raw = request.form.get("assignee_id", "").strip()
            manual_name = request.form.get("manual_assignee_name", "").strip()[:160]
            manual_contact = request.form.get("manual_assignee_contact", "").strip()[:180]
            manual_department = request.form.get("manual_assignee_department", "").strip()[:160]
            due_date = request.form.get("due_date", "").strip()
            priority = request.form.get("priority", "Normal")
            startup_raw = request.form.get("startup_id", "").strip()
            startup_id = None
            if startup_raw:
                try:
                    startup_id = int(startup_raw)
                except ValueError:
                    startup_id = -1
                if startup_id is not None and not db.execute("SELECT id FROM startups WHERE id=? AND status='Active'", (startup_id,)).fetchone():
                    startup_id = -1
            if priority not in {"Low", "Normal", "High"}:
                priority = "Normal"

            valid_assignee = None
            if assignee_mode == "internal":
                try:
                    assignee_id = int(assignee_id_raw)
                    if g.user["role"] == "executive":
                        valid_assignee = db.execute("SELECT id FROM users WHERE id=? AND role='intern' AND active=1", (assignee_id,)).fetchone()
                    else:
                        valid_assignee = db.execute("SELECT id FROM users WHERE id=? AND role IN ('intern','executive') AND active=1", (assignee_id,)).fetchone()
                except (TypeError, ValueError):
                    assignee_id = 0
                is_valid_assignee = bool(valid_assignee)
                manual_name = manual_contact = manual_department = ""
            elif assignee_mode == "manual":
                # External/manual names are free text and do not need a user account or role match.
                assignee_id = g.user["id"]  # technical FK owner; manual fields are the displayed assignee
                is_valid_assignee = bool(manual_name)
            else:
                assignee_id = 0
                is_valid_assignee = False

            if not title or not is_valid_assignee or startup_id == -1:
                flash("Enter a task title and a valid assignee. For a manual assignee, enter their name.", "error")
            else:
                db.execute("INSERT INTO tasks (title, description, assignee_id, manual_assignee_name, manual_assignee_contact, manual_assignee_department, due_date, priority, status, created_by, created_at, updated_at, startup_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Not Started', ?, ?, ?, ?)",
                           (title, description, assignee_id, manual_name, manual_contact, manual_department, due_date, priority, g.user["id"], now_text(), now_text(), startup_id))
                task_id = db.execute("SELECT id FROM tasks WHERE created_by=? AND title=? ORDER BY id DESC LIMIT 1", (g.user["id"], title)).fetchone()["id"]
                if assignee_mode == "internal":
                    insert_notification(db, assignee_id, "New task assigned", f"{g.user['full_name']} assigned you: {title}", url_for("task_detail", task_id=task_id))
                    audit_data = {"assignee_id": assignee_id, "assignment_type": "internal", "title": title}
                    flash("Task assigned to the selected NFED user.", "success")
                else:
                    audit_data = {"assignment_type": "manual", "assignee_name": manual_name, "department": manual_department, "title": title}
                    flash("Task assigned to the manually entered person. They do not need an NFED account.", "success")
                insert_audit(db, "task_assigned", "task", task_id, audit_data, actor_id=g.user["id"], actor_role=g.user["role"])
                return redirect(url_for("tasks_page"))
    return render_template("task_form.html", interns=interns, startups=startups, selected_startup_id=selected_startup_id, assigning_role=g.user["role"])


@app.route("/tasks/<int:task_id>", methods=["GET", "POST"])
@login_required
def task_detail(task_id: int):
    with db_session() as db:
        task = db.execute("SELECT t.*, COALESCE(NULLIF(t.manual_assignee_name,''), u.full_name) AS assignee_name, CASE WHEN COALESCE(t.manual_assignee_name,'')<>'' THEN 'external' ELSE u.role END AS assignee_role, s.name AS startup_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id LEFT JOIN startups s ON s.id=t.startup_id WHERE t.id=?", (task_id,)).fetchone()
        if not task:
            abort(404)
        can_manage_task = (
            g.user["role"] == "admin"
            or (g.user["role"] == "executive" and task["created_by"] == g.user["id"] and (task["assignee_role"] == "intern" or task["assignee_role"] == "external"))
        )
        if not can_manage_task and task["assignee_id"] != g.user["id"]:
            abort(403)
        if request.method == "POST":
            if not can_manage_task and task["status"] == "Completed":
                flash("This task is already completed. Ask your supervisor if it needs to be reopened.", "error")
                return redirect(url_for("task_detail", task_id=task_id))
            status = request.form.get("status", task["status"])
            if can_manage_task:
                if status not in {"Not Started", "In Progress", "Submitted", "Needs Revision", "Completed"}:
                    status = task["status"]
            elif status not in {"In Progress", "Submitted"}:
                status = task["status"]
            db.execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?", (status, now_text(), task_id))
            insert_audit(db, "task_status_updated", "task", task_id, {"status": status}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Task status updated.", "success")
            return redirect(url_for("task_detail", task_id=task_id))
        task = db.execute("SELECT t.*, COALESCE(NULLIF(t.manual_assignee_name,''), u.full_name) AS assignee_name, CASE WHEN COALESCE(t.manual_assignee_name,'')<>'' THEN 'external' ELSE u.role END AS assignee_role, s.name AS startup_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id LEFT JOIN startups s ON s.id=t.startup_id WHERE t.id=?", (task_id,)).fetchone()
    return render_template("task_detail.html", task=task, can_manage_task=can_manage_task)


@app.route("/inventory")
@inventory_access_required
def inventory_page():
    """Managers see stock and all requests; other roles see only their own requests/loans."""
    manager_view = g.user["role"] in {"admin", "executive"}
    with db_session() as db:
        if manager_view:
            items = db.execute(
                "SELECT i.*, (i.total_quantity - i.available_quantity) AS assigned_quantity "
                "FROM inventory_items i WHERE i.active=1 ORDER BY i.name"
            ).fetchall()
            requests = db.execute(
                "SELECT r.*, i.name AS item_name, i.category AS item_category, i.available_quantity, "
                "u.full_name AS requester_name, u.role AS requester_role "
                "FROM inventory_requests r JOIN inventory_items i ON i.id=r.item_id "
                "JOIN users u ON u.id=r.requester_id "
                "ORDER BY CASE WHEN r.status='Pending' THEN 0 ELSE 1 END, r.created_at DESC"
            ).fetchall()
            assignments = db.execute(
                "SELECT a.*, i.name AS item_name, i.category AS item_category, "
                "COALESCE(NULLIF(a.manual_user_name, ''), u.full_name) AS user_name, "
                "CASE WHEN COALESCE(a.manual_user_name, '')<>'' THEN 'external' ELSE u.role END AS user_role "
                "FROM inventory_assignments a JOIN inventory_items i ON i.id=a.item_id "
                "JOIN users u ON u.id=a.user_id WHERE a.returned_quantity < a.quantity "
                "ORDER BY a.assigned_at DESC"
            ).fetchall()
            assignable_users = db.execute(
                "SELECT id, full_name, role FROM users WHERE active=1 ORDER BY full_name"
            ).fetchall()
            stats = {
                "item_types": len(items),
                "total_quantity": sum(int(row["total_quantity"]) for row in items),
                "available_quantity": sum(int(row["available_quantity"]) for row in items),
                "pending_requests": sum(1 for row in requests if row["status"] == "Pending"),
            }
            return render_template(
                "inventory.html", manager_view=True, items=items, requests=requests,
                assignments=assignments, assignable_users=assignable_users, stats=stats,
                request_items=[], own_requests=[], own_assignments=[]
            )

        request_items = db.execute(
            "SELECT id, name, category, description, available_quantity, image_path FROM inventory_items WHERE active=1 ORDER BY name"
        ).fetchall()
        own_requests = db.execute(
            "SELECT r.*, i.name AS item_name, i.category AS item_category "
            "FROM inventory_requests r JOIN inventory_items i ON i.id=r.item_id "
            "WHERE r.requester_id=? ORDER BY r.created_at DESC", (g.user["id"],)
        ).fetchall()
        own_assignments = db.execute(
            "SELECT a.*, i.name AS item_name, i.category AS item_category "
            "FROM inventory_assignments a JOIN inventory_items i ON i.id=a.item_id "
            "WHERE a.user_id=? AND COALESCE(a.manual_user_name, '')='' ORDER BY a.assigned_at DESC", (g.user["id"],)
        ).fetchall()
    return render_template(
        "inventory.html", manager_view=False, items=[], requests=[], assignments=[],
        assignable_users=[], stats={}, request_items=request_items,
        own_requests=own_requests, own_assignments=own_assignments
    )


@app.post("/inventory/items/save")
@inventory_manager_required
def inventory_save_item():
    item_id_raw = request.form.get("item_id", "").strip()
    try:
        item_id = int(item_id_raw) if item_id_raw else None
    except ValueError:
        flash("The selected inventory item is invalid.", "error")
        return redirect(url_for("inventory_page"))
    name = request.form.get("name", "").strip()
    category = request.form.get("category", "").strip()
    description = request.form.get("description", "").strip()
    try:
        total_quantity = int(request.form.get("total_quantity", ""))
    except (TypeError, ValueError):
        total_quantity = -1
    if not name or len(name) > 100 or len(category) > 60 or len(description) > 1000 or total_quantity < 0 or total_quantity > 100000:
        flash("Enter an item name, a description up to 1000 characters, and a valid total quantity (0–100000).", "error")
        return redirect(url_for("inventory_page"))

    image_upload = request.files.get("image")
    has_new_image = bool(image_upload and image_upload.filename)
    remove_image = request.form.get("remove_image") == "on" and not has_new_image
    newly_stored_image = ""
    old_image_to_delete = ""
    try:
        with db_session() as db:
            if item_id is not None:
                existing = db.execute("SELECT * FROM inventory_items WHERE id=? AND active=1", (item_id,)).fetchone()
                if not existing:
                    abort(404)
                assigned_quantity = int(existing["total_quantity"]) - int(existing["available_quantity"])
                if total_quantity < assigned_quantity:
                    raise ValueError(f"Total quantity cannot be lower than the {assigned_quantity} item(s) currently assigned.")
                available_quantity = total_quantity - assigned_quantity
                image_path = existing["image_path"] or ""
                image_name = existing["image_name"] or ""
                image_type = existing["image_type"] or ""
                if has_new_image:
                    newly_stored_image, image_name, image_type = store_inventory_item_image(image_upload, item_id)
                    old_image_to_delete = image_path
                    image_path = newly_stored_image
                elif remove_image:
                    old_image_to_delete = image_path
                    image_path = image_name = image_type = ""
                db.execute(
                    "UPDATE inventory_items SET name=?, category=?, description=?, total_quantity=?, available_quantity=?, image_path=?, image_name=?, image_type=?, updated_at=? WHERE id=?",
                    (name, category, description, total_quantity, available_quantity, image_path, image_name, image_type, now_text(), existing["id"]),
                )
                insert_audit(db, "inventory_item_updated", "inventory_item", existing["id"],
                             {"name": name, "category": category, "description": description, "total_quantity": total_quantity,
                              "image_updated": bool(has_new_image or remove_image)},
                             actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Inventory item updated.", "success")
            else:
                cursor = db.execute(
                    "INSERT INTO inventory_items (name, category, description, total_quantity, available_quantity, image_path, image_name, image_type, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, '', '', '', 1, ?, ?) RETURNING id",
                    (name, category, description, total_quantity, total_quantity, now_text(), now_text()),
                )
                item_id = cursor.fetchone()["id"]
                if has_new_image:
                    newly_stored_image, image_name, image_type = store_inventory_item_image(image_upload, item_id)
                    db.execute(
                        "UPDATE inventory_items SET image_path=?, image_name=?, image_type=?, updated_at=? WHERE id=?",
                        (newly_stored_image, image_name, image_type, now_text(), item_id),
                    )
                insert_audit(db, "inventory_item_created", "inventory_item", item_id,
                             {"name": name, "category": category, "description": description, "total_quantity": total_quantity,
                              "image_uploaded": bool(has_new_image)},
                             actor_id=g.user["id"], actor_role=g.user["role"])
                flash("Inventory item added.", "success")
    except ValueError as exc:
        if newly_stored_image:
            try:
                delete_inventory_item_images(newly_stored_image)
            except Exception:
                app.logger.exception("New item image could not be removed after a failed save")
        flash(str(exc), "error")
        return redirect(url_for("inventory_page"))
    except Exception:
        if newly_stored_image:
            try:
                delete_inventory_item_images(newly_stored_image)
            except Exception:
                app.logger.exception("New item image could not be removed after a failed save")
        raise

    if old_image_to_delete and old_image_to_delete != newly_stored_image:
        try:
            delete_inventory_item_images(old_image_to_delete)
        except Exception:
            app.logger.exception("Replaced inventory image could not be deleted")
    return redirect(url_for("inventory_page"))


@app.get("/inventory/items/<int:item_id>/image")
@inventory_access_required
def inventory_item_image(item_id: int):
    """Serve an inventory thumbnail only to users allowed to access inventory."""
    with db_session() as db:
        row = db.execute(
            "SELECT image_path, image_type FROM inventory_items WHERE id=? AND active=1",
            (item_id,),
        ).fetchone()
    if not row or not row["image_path"]:
        abort(404)
    image_path = row["image_path"]
    is_thumbnail = request.args.get("size") == "thumb"
    requested_path = inventory_item_thumbnail_path(image_path) if is_thumbnail else image_path
    try:
        content = storage_download(requested_path)
    except FileNotFoundError:
        if not is_thumbnail:
            abort(404)
        # Older backups may contain only the full image; create a lightweight thumbnail on demand.
        try:
            from PIL import Image
            source = Image.open(BytesIO(storage_download(image_path)))
            source.thumbnail((320, 320), Image.Resampling.LANCZOS)
            buffer = BytesIO()
            source.save(buffer, format="WEBP", quality=72, method=5)
            content = buffer.getvalue()
        except Exception:
            abort(404)
    except Exception:
        app.logger.exception("Inventory item image could not be retrieved for item %s", item_id)
        abort(404)
    response = send_file(BytesIO(content), mimetype="image/webp" if is_thumbnail or image_path.lower().endswith(".webp") else (row["image_type"] or "application/octet-stream"), max_age=3600)
    response.headers["Cache-Control"] = "private, max-age=60"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.post("/inventory/items/<int:item_id>/archive")
@inventory_manager_required
def inventory_archive_item(item_id: int):
    with db_session() as db:
        item = db.execute("SELECT id FROM inventory_items WHERE id=? AND active=1", (item_id,)).fetchone()
        if not item:
            abort(404)
        db.execute("UPDATE inventory_items SET active=0, updated_at=? WHERE id=?", (now_text(), item_id))
        insert_audit(db, "inventory_item_archived", "inventory_item", item_id, {}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Item removed from the active inventory list. Existing assignments remain available for returns.", "success")
    return redirect(url_for("inventory_page"))


@app.post("/inventory/requests/new")
@inventory_access_required
def inventory_request_item():
    try:
        item_id = int(request.form.get("item_id", ""))
        quantity = int(request.form.get("quantity", "1"))
    except (TypeError, ValueError):
        flash("Choose an item and enter a valid quantity.", "error")
        return redirect(url_for("inventory_page"))
    reason = request.form.get("reason", "").strip()
    if quantity < 1 or quantity > 1000 or len(reason) > 500:
        flash("Enter a quantity between 1 and 1000 and keep the reason under 500 characters.", "error")
        return redirect(url_for("inventory_page"))
    created_request = False
    with db_session() as db:
        item = db.execute("SELECT id FROM inventory_items WHERE id=? AND active=1", (item_id,)).fetchone()
        if not item:
            flash("That item is not available for requests. Refresh and choose another item.", "error")
        else:
            cursor = db.execute(
                "INSERT INTO inventory_requests (item_id, requester_id, quantity, reason, status, created_at, updated_at) VALUES (?, ?, ?, ?, 'Pending', ?, ?) RETURNING id",
                (item_id, g.user["id"], quantity, reason, now_text(), now_text()),
            )
            request_id = cursor.fetchone()["id"]
            insert_audit(db, "inventory_request_created", "inventory_request", request_id, {"item_id": item_id, "quantity": quantity}, actor_id=g.user["id"], actor_role=g.user["role"])
            created_request = True
            flash("Your item request has been submitted to the Admin/Executive team.", "success")
    if created_request:
        notify_roles({"admin", "executive"}, "New inventory request", f"{g.user['full_name']} requested {quantity} item(s).", url_for("inventory_page"))
    return redirect(url_for("inventory_page"))


@app.post("/inventory/requests/<int:request_id>/issue")
@inventory_manager_required
def inventory_issue_request(request_id: int):
    try:
        with db_session() as db:
            request_row = db.execute(
                "SELECT r.*, i.name AS item_name, i.available_quantity, i.active AS item_active, u.active AS requester_active "
                "FROM inventory_requests r JOIN inventory_items i ON i.id=r.item_id "
                "JOIN users u ON u.id=r.requester_id WHERE r.id=?",
                (request_id,),
            ).fetchone()
            if not request_row:
                abort(404)
            if request_row["status"] != "Pending":
                raise ValueError("This request has already been processed.")
            if not request_row["item_active"]:
                raise ValueError("This item is archived. Restore it to active inventory before issuing.")
            if not request_row["requester_active"]:
                raise ValueError("The requester's account is inactive. Reactivate the account before issuing an item.")
            if int(request_row["available_quantity"]) < int(request_row["quantity"]):
                raise ValueError("There is not enough available stock to fulfil this request.")
            changed = db.execute(
                "UPDATE inventory_requests SET status='Issued', reviewed_by=?, updated_at=? WHERE id=? AND status='Pending'",
                (g.user["id"], now_text(), request_id),
            )
            if changed.rowcount != 1:
                raise ValueError("This request was already processed by another administrator.")
            stock_update = db.execute(
                "UPDATE inventory_items SET available_quantity=available_quantity-?, updated_at=? "
                "WHERE id=? AND active=1 AND available_quantity>=?",
                (request_row["quantity"], now_text(), request_row["item_id"], request_row["quantity"]),
            )
            if stock_update.rowcount != 1:
                raise ValueError("Stock changed while issuing. Refresh the page and try again.")
            db.execute(
                "INSERT INTO inventory_assignments (item_id, user_id, request_id, quantity, returned_quantity, assigned_by, assigned_at, notes) VALUES (?, ?, ?, ?, 0, ?, ?, '')",
                (request_row["item_id"], request_row["requester_id"], request_id, request_row["quantity"], g.user["id"], now_text()),
            )
        notify_user(request_row["requester_id"], "Inventory request issued", f"Your request for {request_row['item_name']} has been issued.", url_for("inventory_page"))
        write_audit("inventory_request_issued", "inventory_request", request_id, {}, actor_id=g.user["id"], actor_role=g.user["role"])
        flash(f"{request_row['item_name']} issued to the requester.", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("inventory_page"))


@app.post("/inventory/requests/<int:request_id>/reject")
@inventory_manager_required
def inventory_reject_request(request_id: int):
    note = request.form.get("admin_note", "").strip()[:500]
    requester_id = None
    with db_session() as db:
        existing = db.execute("SELECT requester_id FROM inventory_requests WHERE id=? AND status='Pending'", (request_id,)).fetchone()
        changed = db.execute(
            "UPDATE inventory_requests SET status='Rejected', reviewed_by=?, admin_note=?, updated_at=? WHERE id=? AND status='Pending'",
            (g.user["id"], note, now_text(), request_id),
        )
        if changed.rowcount != 1:
            flash("This request was already processed or no longer exists.", "error")
        else:
            requester_id = existing["requester_id"] if existing else None
            insert_audit(db, "inventory_request_rejected", "inventory_request", request_id, {}, actor_id=g.user["id"], actor_role=g.user["role"])
            flash("Item request rejected.", "success")
    if requester_id:
        notify_user(requester_id, "Inventory request rejected", note or "Your inventory request was not approved.", url_for("inventory_page"))
    return redirect(url_for("inventory_page"))


@app.post("/inventory/assign")
@inventory_manager_required
def inventory_assign_item():
    assignment_mode = request.form.get("assignment_mode", "internal").strip().lower()
    try:
        item_id = int(request.form.get("item_id", ""))
        quantity = int(request.form.get("quantity", "1"))
    except (TypeError, ValueError):
        flash("Choose an item and enter a valid quantity.", "error")
        return redirect(url_for("inventory_page"))

    notes = request.form.get("notes", "").strip()[:500]
    manual_name = manual_contact = manual_department = ""
    user_id = None
    if assignment_mode == "manual":
        manual_name = request.form.get("manual_user_name", "").strip()[:160]
        manual_contact = request.form.get("manual_user_contact", "").strip()[:180]
        manual_department = request.form.get("manual_user_department", "").strip()[:160]
        if not manual_name:
            flash("Enter the person's name for a manual assignment.", "error")
            return redirect(url_for("inventory_page"))
        # inventory_assignments.user_id is a legacy NOT NULL FK. The assigning
        # manager is stored as the technical owner; manual recipient details are
        # stored separately and are never treated as a login account.
        user_id = g.user["id"]
    elif assignment_mode == "internal":
        try:
            user_id = int(request.form.get("user_id", ""))
        except (TypeError, ValueError):
            flash("Choose a person from the NFED user list.", "error")
            return redirect(url_for("inventory_page"))
    else:
        flash("Choose a valid assignment method.", "error")
        return redirect(url_for("inventory_page"))

    if quantity < 1 or quantity > 1000:
        flash("Enter a quantity between 1 and 1000.", "error")
        return redirect(url_for("inventory_page"))

    notify_assignee = None
    try:
        with db_session() as db:
            item = db.execute("SELECT * FROM inventory_items WHERE id=? AND active=1", (item_id,)).fetchone()
            user = db.execute("SELECT id, full_name FROM users WHERE id=? AND active=1", (user_id,)).fetchone() if assignment_mode == "internal" else None
            if not item:
                raise ValueError("Choose an active inventory item.")
            if assignment_mode == "internal" and not user:
                raise ValueError("Choose an active NFED user.")
            if int(item["available_quantity"]) < quantity:
                raise ValueError("There is not enough available stock for this assignment.")
            changed = db.execute(
                "UPDATE inventory_items SET available_quantity=available_quantity-?, updated_at=? WHERE id=? AND active=1 AND available_quantity>=?",
                (quantity, now_text(), item_id, quantity),
            )
            if changed.rowcount != 1:
                raise ValueError("Stock changed while assigning. Refresh and try again.")
            cursor = db.execute(
                "INSERT INTO inventory_assignments (item_id, user_id, quantity, returned_quantity, assigned_by, assigned_at, notes, manual_user_name, manual_user_contact, manual_user_department) "
                "VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?) RETURNING id",
                (item_id, user_id, quantity, g.user["id"], now_text(), notes, manual_name, manual_contact, manual_department),
            )
            assignment_id = cursor.fetchone()["id"]
            audit_details = {"item_id": item_id, "quantity": quantity, "assignment_type": assignment_mode}
            if assignment_mode == "manual":
                audit_details.update({"manual_user_name": manual_name, "manual_user_department": manual_department})
            else:
                audit_details["user_id"] = user_id
                notify_assignee = user_id
            insert_audit(db, "inventory_item_assigned", "inventory_assignment", assignment_id, audit_details, actor_id=g.user["id"], actor_role=g.user["role"])
            assigned_item = item["name"]
        if notify_assignee:
            notify_user(notify_assignee, "Inventory item assigned", f"{quantity} × {assigned_item} has been assigned to you.", url_for("inventory_page"))
        if assignment_mode == "manual":
            flash(f"Inventory item assigned to {manual_name}. This is a manual record; no NFED account or notification was created.", "success")
        else:
            flash("Inventory item assigned successfully.", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("inventory_page"))

@app.post("/inventory/assignments/<int:assignment_id>/return")
@inventory_manager_required
def inventory_return_assignment(assignment_id: int):
    try:
        quantity_to_return = int(request.form.get("return_quantity", ""))
    except (TypeError, ValueError):
        flash("Enter how many items are being returned.", "error")
        return redirect(url_for("inventory_page"))
    if quantity_to_return < 1:
        flash("Return quantity must be at least one.", "error")
        return redirect(url_for("inventory_page"))
    try:
        with db_session() as db:
            assignment = db.execute("SELECT a.*, i.name AS item_name FROM inventory_assignments a JOIN inventory_items i ON i.id=a.item_id WHERE a.id=?", (assignment_id,)).fetchone()
            if not assignment:
                abort(404)
            outstanding = int(assignment["quantity"]) - int(assignment["returned_quantity"])
            if quantity_to_return > outstanding:
                raise ValueError(f"Only {outstanding} item(s) are still outstanding on this assignment.")
            new_returned = int(assignment["returned_quantity"]) + quantity_to_return
            returned_at = now_text() if new_returned == int(assignment["quantity"]) else None
            changed = db.execute(
                "UPDATE inventory_assignments SET returned_quantity=?, returned_at=? WHERE id=? AND returned_quantity=?",
                (new_returned, returned_at, assignment_id, assignment["returned_quantity"]),
            )
            if changed.rowcount != 1:
                raise ValueError("This assignment changed while processing the return. Refresh and try again.")
            db.execute(
                "UPDATE inventory_items SET available_quantity=available_quantity+?, updated_at=? WHERE id=?",
                (quantity_to_return, now_text(), assignment["item_id"]),
            )
            insert_audit(db, "inventory_item_returned", "inventory_assignment", assignment_id, {"item_id": assignment["item_id"], "quantity_returned": quantity_to_return}, actor_id=g.user["id"], actor_role=g.user["role"])
            owner_id = assignment["user_id"] if not (assignment["manual_user_name"] or "").strip() else None
            item_name = assignment["item_name"]
        if owner_id:
            notify_user(owner_id, "Inventory item returned", f"{quantity_to_return} × {item_name} was recorded as returned.", url_for("inventory_page"))
        flash("Returned quantity recorded and stock updated.", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("inventory_page"))


@app.get("/inventory/procurement")
@inventory_manager_required
def inventory_procurement_page():
    with db_session() as db:
        suppliers = db.execute("SELECT * FROM inventory_suppliers WHERE active=1 ORDER BY name").fetchall()
        office_orders = db.execute(
            "SELECT o.*, u.full_name AS creator_name, a.full_name AS approver_name "
            "FROM inventory_office_orders o LEFT JOIN users u ON u.id=o.created_by "
            "LEFT JOIN users a ON a.id=o.approved_by ORDER BY o.created_at DESC LIMIT 100"
        ).fetchall()
        purchase_orders_raw = db.execute(
            "SELECT p.*, s.name AS supplier_label, o.order_number AS office_order_number "
            "FROM inventory_purchase_orders p LEFT JOIN inventory_suppliers s ON s.id=p.supplier_id "
            "LEFT JOIN inventory_office_orders o ON o.id=p.office_order_id "
            "ORDER BY p.created_at DESC LIMIT 100"
        ).fetchall()
        purchase_order_ids = [int(row["id"]) for row in purchase_orders_raw]
        po_item_labels = {}
        if purchase_order_ids:
            placeholders = ",".join("?" for _ in purchase_order_ids)
            po_item_rows = db.execute(
                "SELECT l.purchase_order_id, i.name FROM inventory_purchase_order_items l "
                "JOIN inventory_items i ON i.id=l.item_id "
                f"WHERE l.purchase_order_id IN ({placeholders}) ORDER BY l.purchase_order_id, l.id",
                tuple(purchase_order_ids),
            ).fetchall()
            for item_row in po_item_rows:
                po_item_labels.setdefault(item_row["purchase_order_id"], []).append(item_row["name"])
        purchase_orders = []
        for po_row in purchase_orders_raw:
            po_view = dict(po_row)
            po_view["item_summary"] = ", ".join(po_item_labels.get(po_row["id"], []))
            purchase_orders.append(po_view)
        recent_receipts_raw = db.execute(
            "SELECT g.*, p.po_number, p.supplier_name FROM inventory_goods_receipts g "
            "JOIN inventory_purchase_orders p ON p.id=g.purchase_order_id "
            "ORDER BY g.created_at DESC LIMIT 30"
        ).fetchall()
        receipt_ids = [int(row["id"]) for row in recent_receipts_raw]
        receipt_item_labels = {}
        if receipt_ids:
            placeholders = ",".join("?" for _ in receipt_ids)
            receipt_item_rows = db.execute(
                "SELECT x.goods_receipt_id, i.name FROM inventory_goods_receipt_items x "
                "JOIN inventory_purchase_order_items l ON l.id=x.purchase_order_item_id "
                "JOIN inventory_items i ON i.id=l.item_id "
                f"WHERE x.goods_receipt_id IN ({placeholders}) ORDER BY x.goods_receipt_id, x.id",
                tuple(receipt_ids),
            ).fetchall()
            for item_row in receipt_item_rows:
                receipt_item_labels.setdefault(item_row["goods_receipt_id"], []).append(item_row["name"])
        recent_receipts = []
        for receipt_row in recent_receipts_raw:
            receipt_view = dict(receipt_row)
            receipt_view["item_summary"] = ", ".join(receipt_item_labels.get(receipt_row["id"], []))
            recent_receipts.append(receipt_view)
        document_archive = []
        for order_row in office_orders:
            if order_row["signed_document_path"]:
                document_archive.append({"document_label": "Signed Office Order", "reference": order_row["order_number"], "name": order_row["signed_document_name"], "created_at": order_row["created_at"], "entity_type": "office_order", "entity_id": order_row["id"], "file_kind": "signed"})
        for po_row in purchase_orders:
            if po_row["quotation_path"]:
                document_archive.append({"document_label": "Supplier quotation", "reference": po_row["po_number"], "name": po_row["quotation_name"], "created_at": po_row["created_at"], "entity_type": "purchase_order", "entity_id": po_row["id"], "file_kind": "quotation"})
            if po_row["signed_po_path"]:
                document_archive.append({"document_label": "Signed Purchase Order", "reference": po_row["po_number"], "name": po_row["signed_po_name"], "created_at": po_row["created_at"], "entity_type": "purchase_order", "entity_id": po_row["id"], "file_kind": "signed"})
        all_receipt_docs = db.execute(
            "SELECT g.id, g.grn_number, g.challan_name, g.challan_path, g.created_at "
            "FROM inventory_goods_receipts g WHERE COALESCE(g.challan_path, '')<>'' ORDER BY g.created_at DESC LIMIT 100"
        ).fetchall()
        for receipt_doc in all_receipt_docs:
            document_archive.append({"document_label": "Supplier challan / delivery note", "reference": receipt_doc["grn_number"], "name": receipt_doc["challan_name"], "created_at": receipt_doc["created_at"], "entity_type": "goods_receipt", "entity_id": receipt_doc["id"], "file_kind": "challan"})
        document_archive.sort(key=lambda entry: entry["created_at"] or "", reverse=True)
        stock_items = db.execute("SELECT id, name, category, description, total_quantity, available_quantity FROM inventory_items WHERE active=1 ORDER BY name").fetchall()
        request_rows = db.execute(
            "SELECT r.id, r.quantity, r.reason, i.name AS item_name, u.full_name AS requester_name "
            "FROM inventory_requests r JOIN inventory_items i ON i.id=r.item_id "
            "JOIN users u ON u.id=r.requester_id WHERE r.status='Pending' ORDER BY r.created_at DESC"
        ).fetchall()
        approved_office_orders = db.execute(
            "SELECT id, order_number, subject FROM inventory_office_orders WHERE status='Approved' ORDER BY order_date DESC, id DESC"
        ).fetchall()
        office_order_items_by_id = {}
        if approved_office_orders:
            approved_ids = [int(row["id"]) for row in approved_office_orders]
            placeholders = ",".join("?" for _ in approved_ids)
            approved_item_rows = db.execute(
                "SELECT l.office_order_id, l.item_id, l.description, l.quantity, l.unit, i.name AS item_name "
                "FROM inventory_office_order_items l JOIN inventory_items i ON i.id=l.item_id "
                f"WHERE l.office_order_id IN ({placeholders}) ORDER BY l.office_order_id, l.id", tuple(approved_ids)
            ).fetchall()
            for item_row in approved_item_rows:
                office_order_items_by_id.setdefault(str(item_row["office_order_id"]), []).append(dict(item_row))
        metrics = {
            "suppliers": len(suppliers),
            "draft_office_orders": sum(1 for row in office_orders if row["status"] in {"Draft", "Submitted"}),
            "open_purchase_orders": sum(1 for row in purchase_orders if row["status"] in {"Approved", "Sent", "Partially Received"}),
            "receipts": len(recent_receipts),
        }
    return render_template(
        "inventory_procurement.html", suppliers=suppliers, office_orders=office_orders,
        purchase_orders=purchase_orders, recent_receipts=recent_receipts, document_archive=document_archive, stock_items=stock_items,
        request_rows=request_rows, approved_office_orders=approved_office_orders, office_order_items_by_id=office_order_items_by_id, metrics=metrics,
        now_date=today_text(),
    )


@app.get("/inventory/procurement/export.csv")
@inventory_manager_required
def inventory_procurement_export():
    export_type = request.args.get("type", "purchase_orders").strip().lower()
    if export_type == "office_orders":
        with db_session() as db:
            rows = db.execute(
                "SELECT o.order_number, o.order_date, o.effective_date, o.subject, o.issued_to, o.department, "
                "o.status, u.full_name AS created_by_name, a.full_name AS approved_by_name "
                "FROM inventory_office_orders o LEFT JOIN users u ON u.id=o.created_by "
                "LEFT JOIN users a ON a.id=o.approved_by ORDER BY o.order_date DESC, o.id DESC"
            ).fetchall()
        headers = ["Office Order No.", "Order Date", "Effective Date", "Subject", "Issued To", "Department", "Status", "Created By", "Approved By"]
        data = [(row["order_number"], row["order_date"], row["effective_date"], row["subject"], row["issued_to"], row["department"], row["status"], row["created_by_name"], row["approved_by_name"]) for row in rows]
        filename = "nfed-office-orders.csv"
    elif export_type == "goods_received":
        with db_session() as db:
            rows = db.execute(
                "SELECT g.grn_number, g.receipt_date, p.po_number, p.supplier_name, g.supplier_challan_number, "
                "g.received_by, u.full_name AS recorded_by, "
                "COALESCE((SELECT SUM(x.quantity_received) FROM inventory_goods_receipt_items x WHERE x.goods_receipt_id=g.id), 0) AS quantity_received, "
                "COALESCE((SELECT SUM(x.quantity_accepted) FROM inventory_goods_receipt_items x WHERE x.goods_receipt_id=g.id), 0) AS quantity_accepted, "
                "COALESCE((SELECT SUM(x.quantity_rejected) FROM inventory_goods_receipt_items x WHERE x.goods_receipt_id=g.id), 0) AS quantity_rejected "
                "FROM inventory_goods_receipts g JOIN inventory_purchase_orders p ON p.id=g.purchase_order_id "
                "LEFT JOIN users u ON u.id=g.created_by ORDER BY g.receipt_date DESC, g.id DESC"
            ).fetchall()
        headers = ["GRN No.", "Receipt Date", "PO No.", "Supplier", "Supplier Challan", "Received By", "Recorded By", "Qty Received", "Qty Accepted", "Qty Rejected"]
        data = [(row["grn_number"], row["receipt_date"], row["po_number"], row["supplier_name"], row["supplier_challan_number"], row["received_by"], row["recorded_by"], row["quantity_received"], row["quantity_accepted"], row["quantity_rejected"]) for row in rows]
        filename = "nfed-goods-received-register.csv"
    elif export_type == "purchase_orders":
        with db_session() as db:
            rows = db.execute(
                "SELECT p.po_number, p.order_date, p.delivery_date, p.supplier_name, p.supplier_gstin, "
                "o.order_number AS office_order_number, p.subtotal, p.tax_total, p.grand_total, p.status, "
                "u.full_name AS created_by_name, a.full_name AS approved_by_name "
                "FROM inventory_purchase_orders p LEFT JOIN inventory_office_orders o ON o.id=p.office_order_id "
                "LEFT JOIN users u ON u.id=p.created_by LEFT JOIN users a ON a.id=p.approved_by "
                "ORDER BY p.order_date DESC, p.id DESC"
            ).fetchall()
        headers = ["PO No.", "PO Date", "Required Delivery Date", "Supplier", "Supplier GSTIN", "Office Order No.", "Subtotal after Discount (INR)", "Tax Total (INR)", "Grand Total (INR)", "Status", "Created By", "Approved By"]
        data = [(row["po_number"], row["order_date"], row["delivery_date"], row["supplier_name"], row["supplier_gstin"], row["office_order_number"], row["subtotal"], row["tax_total"], row["grand_total"], row["status"], row["created_by_name"], row["approved_by_name"]) for row in rows]
        filename = "nfed-purchase-order-register.csv"
    else:
        abort(400)

    # Protect spreadsheet users from cells being interpreted as formulas.
    safe_data = []
    for row in data:
        safe_row = []
        for value in row:
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
            safe_row.append(value)
        safe_data.append(tuple(safe_row))
    response = csv_response(filename, headers, safe_data)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/inventory/procurement/suppliers/new")
@inventory_manager_required
def inventory_supplier_create():
    name = request.form.get("name", "").strip()
    gstin = request.form.get("gstin", "").strip().upper()
    address = request.form.get("address", "").strip()
    contact = request.form.get("contact_person", "").strip()
    email = request.form.get("email", "").strip()
    phone = request.form.get("phone", "").strip()
    if not name or len(name) > 160 or len(gstin) > 15 or len(address) > 1000 or len(contact) > 120 or len(email) > 160 or len(phone) > 30:
        flash("Enter a supplier name and keep supplier details within the displayed limits.", "error")
        return redirect(url_for("inventory_procurement_page") + "#suppliers")
    if gstin and not re.fullmatch(r"[0-9A-Z]{15}", gstin):
        flash("Enter a valid 15-character GSTIN, or leave it blank.", "error")
        return redirect(url_for("inventory_procurement_page") + "#suppliers")
    if email and ("@" not in email or len(email) > 160):
        flash("Enter a valid supplier email address.", "error")
        return redirect(url_for("inventory_procurement_page") + "#suppliers")
    with db_session() as db:
        cursor = db.execute(
            "INSERT INTO inventory_suppliers (name, gstin, address, contact_person, email, phone, active, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?) RETURNING id",
            (name, gstin, address, contact, email, phone, g.user["id"], now_text(), now_text()),
        )
        supplier_id = cursor.fetchone()["id"]
        insert_audit(db, "inventory_supplier_created", "inventory_supplier", supplier_id, {"name": name}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash("Supplier added to the procurement directory.", "success")
    return redirect(url_for("inventory_procurement_page") + "#suppliers")


def procurement_resolve_catalogue_item(db, item_id, new_name: str = "", new_category: str = "", new_description: str = "") -> int:
    """Return an existing item or create a zero-stock catalogue item for procurement.

    Creating an order line never changes stock. Accepted GRN quantities remain the
    only path that increases inventory quantities. Exact-name matching avoids
    duplicate catalogue entries when the same new item is entered on an OO and PO.
    """
    item_id_text = str(item_id or "").strip()
    new_name = (new_name or "").strip()[:180]
    new_category = (new_category or "").strip()[:100]
    new_description = (new_description or "").strip()[:1000]
    if item_id_text and new_name:
        raise ValueError("Choose an existing catalogue item or enter a new item name, not both.")
    if item_id_text:
        try:
            numeric_id = int(item_id_text)
        except (TypeError, ValueError):
            raise ValueError("Choose a valid inventory item.")
        item = db.execute("SELECT id FROM inventory_items WHERE id=? AND active=1", (numeric_id,)).fetchone()
        if not item:
            raise ValueError("One selected inventory item no longer exists or has been archived.")
        return int(item["id"])
    if not new_name:
        raise ValueError("Choose an existing inventory item or enter a new item name.")
    if not new_name.strip():
        raise ValueError("Enter a valid new item name.")
    existing = db.execute(
        "SELECT id, description FROM inventory_items WHERE active=1 AND lower(trim(name))=lower(?) "
        "AND (?='' OR lower(trim(category))=lower(?)) ORDER BY id LIMIT 1",
        (new_name, new_category, new_category),
    ).fetchone()
    if existing:
        if new_description and not (existing["description"] or "").strip():
            db.execute("UPDATE inventory_items SET description=?, updated_at=? WHERE id=?", (new_description, now_text(), existing["id"]))
        return int(existing["id"])
    cursor = db.execute(
        "INSERT INTO inventory_items (name, category, description, total_quantity, available_quantity, image_path, image_name, image_type, active, created_at, updated_at) "
        "VALUES (?, ?, ?, 0, 0, '', '', '', 1, ?, ?) RETURNING id",
        (new_name, new_category, new_description, now_text(), now_text()),
    )
    new_id = cursor.fetchone()["id"]
    insert_audit(db, "inventory_item_created_from_procurement", "inventory_item", new_id, {"name": new_name, "category": new_category, "opening_quantity": 0}, actor_id=g.user["id"], actor_role=g.user["role"])
    return int(new_id)


@app.post("/inventory/procurement/office-orders/new")
@inventory_manager_required
def inventory_office_order_create():
    subject = request.form.get("subject", "").strip()
    purpose = request.form.get("purpose", "").strip()
    issued_to = request.form.get("issued_to", "").strip()
    department = request.form.get("department", "").strip()
    signatory = request.form.get("authorised_signatory", "").strip()
    remarks = request.form.get("remarks", "").strip()
    try:
        order_date = procurement_valid_date(request.form.get("order_date", ""), "Office Order date")
        effective_date = procurement_valid_date(request.form.get("effective_date", ""), "effective date", allow_blank=True)
        request_id_raw = request.form.get("reference_request_id", "").strip()
        reference_request_id = int(request_id_raw) if request_id_raw else None
        if not subject or len(subject) > 220 or len(purpose) > 2000 or len(issued_to) > 180 or len(department) > 120 or len(signatory) > 160 or len(remarks) > 2000:
            raise ValueError("Complete the Office Order subject and keep all fields within the displayed limits.")
        if reference_request_id is not None:
            with db_session() as db:
                if not db.execute("SELECT id FROM inventory_requests WHERE id=?", (reference_request_id,)).fetchone():
                    raise ValueError("The selected inventory request no longer exists.")

        row_fields = ("oo_item_id", "oo_new_item_name", "oo_new_item_category", "oo_new_item_description", "oo_line_description", "oo_quantity", "oo_unit")
        row_values = {field: request.form.getlist(field) for field in row_fields}
        row_count = max((len(values) for values in row_values.values()), default=0)
        office_order_lines = []
        for idx in range(row_count):
            value = {field: (values[idx] if idx < len(values) else "").strip() for field, values in row_values.items()}
            if not value["oo_item_id"] and not value["oo_new_item_name"]:
                if value["oo_new_item_category"] or value["oo_new_item_description"] or value["oo_line_description"]:
                    raise ValueError("Select an existing item or enter a new item name for each Office Order line.")
                continue
            if value["oo_item_id"] and value["oo_new_item_name"]:
                raise ValueError("For each Office Order line, choose an existing item or enter a new item name, not both.")
            quantity = int(value["oo_quantity"] or "1")
            if quantity < 1 or quantity > 100000:
                raise ValueError("Office Order item quantities must be between 1 and 100000.")
            office_order_lines.append({
                "item_id": value["oo_item_id"], "new_name": value["oo_new_item_name"],
                "new_category": value["oo_new_item_category"], "new_description": value["oo_new_item_description"],
                "description": value["oo_line_description"][:240], "quantity": quantity,
                "unit": (value["oo_unit"] or "Nos")[:20],
            })
        if len(office_order_lines) > 40:
            raise ValueError("An Office Order can contain a maximum of 40 item lines.")

        document = request.files.get("signed_document")
        upload = store_procurement_upload(document, "office_orders") if document and document.filename else ("", "", "")
        with db_session() as db:
            cursor = db.execute(
                "INSERT INTO inventory_office_orders (order_number, subject, purpose, issued_to, department, reference_request_id, order_date, effective_date, authorised_signatory, remarks, status, created_by, signed_document_name, signed_document_path, signed_document_type, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Draft', ?, ?, ?, ?, ?, ?) RETURNING id",
                (f"TEMP-{uuid.uuid4().hex}", subject, purpose, issued_to, department, reference_request_id, order_date, effective_date, signatory, remarks, g.user["id"], upload[0], upload[1], upload[2], now_text(), now_text()),
            )
            office_order_id = cursor.fetchone()["id"]
            number = procurement_number("office_order", procurement_financial_year(order_date), office_order_id)
            db.execute("UPDATE inventory_office_orders SET order_number=? WHERE id=?", (number, office_order_id))
            for line in office_order_lines:
                item_id = procurement_resolve_catalogue_item(db, line["item_id"], line["new_name"], line["new_category"], line["new_description"])
                db.execute(
                    "INSERT INTO inventory_office_order_items (office_order_id, item_id, description, quantity, unit, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (office_order_id, item_id, line["description"], line["quantity"], line["unit"], now_text()),
                )
            insert_audit(db, "inventory_office_order_created", "inventory_office_order", office_order_id, {"order_number": number, "subject": subject, "item_count": len(office_order_lines)}, actor_id=g.user["id"], actor_role=g.user["role"])
        flash(f"Office Order {number} saved as Draft. {len(office_order_lines)} item(s) have been added to the inventory catalogue with zero stock. Submit it for approval when ready.", "success")
    except (ValueError, TypeError) as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Office Order creation failed")
        flash("The Office Order could not be saved. Check the item rows, attachment and try again.", "error")
    return redirect(url_for("inventory_procurement_page") + "#office-orders")

@app.post("/inventory/procurement/office-orders/<int:office_order_id>/action")
@inventory_manager_required
def inventory_office_order_action(office_order_id: int):
    action = request.form.get("action", "").strip().lower()
    transitions = {
        "submit": ("Draft", "Submitted"),
        "approve": ("Submitted", "Approved"),
        "reject": ("Submitted", "Rejected"),
        "close": ("Approved", "Closed"),
    }
    if action not in transitions:
        abort(400)
    with db_session() as db:
        office_order = db.execute("SELECT * FROM inventory_office_orders WHERE id=?", (office_order_id,)).fetchone()
        if not office_order:
            abort(404)
        old_status, new_status = transitions[action]
        if office_order["status"] != old_status:
            flash(f"This Office Order is {office_order['status']}; it cannot be {action}d from that status.", "error")
            return redirect(url_for("inventory_procurement_page") + "#office-orders")
        if action == "submit":
            db.execute("UPDATE inventory_office_orders SET status='Submitted', updated_at=? WHERE id=? AND status='Draft'", (now_text(), office_order_id))
        elif action == "approve":
            db.execute("UPDATE inventory_office_orders SET status='Approved', approved_by=?, approved_at=?, updated_at=? WHERE id=? AND status='Submitted'", (g.user["id"], now_text(), now_text(), office_order_id))
        elif action == "reject":
            db.execute("UPDATE inventory_office_orders SET status='Rejected', rejected_by=?, rejected_at=?, updated_at=? WHERE id=? AND status='Submitted'", (g.user["id"], now_text(), now_text(), office_order_id))
        else:
            db.execute("UPDATE inventory_office_orders SET status='Closed', closed_at=?, updated_at=? WHERE id=? AND status='Approved'", (now_text(), now_text(), office_order_id))
        audit_action = {"submit": "submitted", "approve": "approved", "reject": "rejected", "close": "closed"}[action]
        insert_audit(db, f"inventory_office_order_{audit_action}", "inventory_office_order", office_order_id, {"from": old_status, "to": new_status}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash(f"Office Order {office_order['order_number']} is now {new_status}.", "success")
    return redirect(url_for("inventory_procurement_page") + "#office-orders")


@app.post("/inventory/procurement/purchase-orders/new")
@inventory_manager_required
def inventory_purchase_order_create():
    try:
        supplier_id = int(request.form.get("supplier_id", ""))
        office_order_raw = request.form.get("office_order_id", "").strip()
        office_order_id = int(office_order_raw) if office_order_raw else None
        order_date = procurement_valid_date(request.form.get("order_date", ""), "Purchase Order date")
        delivery_date = procurement_valid_date(request.form.get("delivery_date", ""), "required delivery date", allow_blank=True)
        if delivery_date and delivery_date < order_date:
            raise ValueError("Required delivery date cannot be earlier than the Purchase Order date.")
        delivery_location = request.form.get("delivery_location", "").strip()
        payment_terms = request.form.get("payment_terms", "").strip()
        delivery_terms = request.form.get("delivery_terms", "").strip()
        notes = request.form.get("notes", "").strip()
        if len(delivery_location) > 500 or len(payment_terms) > 1000 or len(delivery_terms) > 1000 or len(notes) > 2000:
            raise ValueError("One of the Purchase Order terms fields is too long.")
        list_fields = ("item_id", "new_item_name", "new_item_category", "new_item_description", "description", "quantity", "unit", "unit_rate", "discount_percent", "tax_percent")
        values = {field: request.form.getlist(field) for field in list_fields}
        count = max((len(items) for items in values.values()), default=0)
        line_inputs = []
        subtotal_total = Decimal("0.00")
        tax_total = Decimal("0.00")
        for idx in range(count):
            value = {field: (items[idx] if idx < len(items) else "").strip() for field, items in values.items()}
            if not value["item_id"] and not value["new_item_name"]:
                if value["new_item_category"] or value["new_item_description"] or value["description"]:
                    raise ValueError("Choose an existing catalogue item or enter a new item name for each Purchase Order line.")
                continue
            if value["item_id"] and value["new_item_name"]:
                raise ValueError("For each Purchase Order line, choose an existing item or enter a new item name, not both.")
            quantity = int(value["quantity"] or "0")
            unit = (value["unit"] or "Nos")[:20]
            description = value["description"][:240]
            rate = procurement_money(value["unit_rate"] or "0")
            discount = procurement_money(value["discount_percent"] or "0")
            tax = procurement_money(value["tax_percent"] or "0")
            if quantity < 1 or quantity > 100000 or discount > 100 or tax > 100:
                raise ValueError("Each Purchase Order row needs a quantity from 1–100000, discount up to 100% and tax up to 100%.")
            taxable = (Decimal(quantity) * rate * (Decimal("1") - discount / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tax_amount = (taxable * tax / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            line_total = taxable + tax_amount
            subtotal_total += taxable
            tax_total += tax_amount
            line_inputs.append({
                "item_id": value["item_id"], "new_name": value["new_item_name"],
                "new_category": value["new_item_category"], "new_description": value["new_item_description"],
                "description": description, "quantity": quantity, "unit": unit,
                "unit_rate": rate, "discount_percent": discount, "tax_percent": tax,
                "taxable_amount": taxable, "tax_amount": tax_amount, "line_total": line_total,
            })
        if not line_inputs:
            raise ValueError("Add at least one item row to the Purchase Order.")
        if len(line_inputs) > 40:
            raise ValueError("A Purchase Order can contain a maximum of 40 item rows.")
        with db_session() as db:
            supplier = db.execute("SELECT * FROM inventory_suppliers WHERE id=? AND active=1", (supplier_id,)).fetchone()
            if not supplier:
                raise ValueError("Choose an active supplier.")
            if office_order_id is not None:
                office_order = db.execute("SELECT id, order_number, status FROM inventory_office_orders WHERE id=?", (office_order_id,)).fetchone()
                if not office_order or office_order["status"] != "Approved":
                    raise ValueError("A linked Office Order must exist and be approved before the Purchase Order is created.")
            for line in line_inputs:
                line["item_id"] = procurement_resolve_catalogue_item(db, line["item_id"], line["new_name"], line["new_category"], line["new_description"])
                item = db.execute("SELECT id, name, description FROM inventory_items WHERE id=? AND active=1", (line["item_id"],)).fetchone()
                if not item:
                    raise ValueError("Every Purchase Order row must use an active catalogue item.")
                if not line["description"]:
                    line["description"] = item["description"] or item["name"]
            quote_upload = request.files.get("supplier_quotation")
            quote_saved = store_procurement_upload(quote_upload, "quotations") if quote_upload and quote_upload.filename else ("", "", "")
            signed_upload = request.files.get("signed_po")
            signed_saved = store_procurement_upload(signed_upload, "purchase_orders") if signed_upload and signed_upload.filename else ("", "", "")
            cursor = db.execute(
                "INSERT INTO inventory_purchase_orders (po_number, supplier_id, supplier_name, supplier_gstin, supplier_address, supplier_contact, supplier_email, supplier_phone, office_order_id, order_date, delivery_date, delivery_location, payment_terms, delivery_terms, notes, status, subtotal, tax_total, grand_total, created_by, quotation_name, quotation_path, quotation_type, signed_po_name, signed_po_path, signed_po_type, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                (f"TEMP-{uuid.uuid4().hex}", supplier["id"], supplier["name"], supplier["gstin"], supplier["address"], supplier["contact_person"], supplier["email"], supplier["phone"], office_order_id, order_date, delivery_date, delivery_location, payment_terms, delivery_terms, notes, float(subtotal_total), float(tax_total), float(subtotal_total + tax_total), g.user["id"], quote_saved[0], quote_saved[1], quote_saved[2], signed_saved[0], signed_saved[1], signed_saved[2], now_text(), now_text()),
            )
            purchase_order_id = cursor.fetchone()["id"]
            number = procurement_number("purchase_order", procurement_financial_year(order_date), purchase_order_id)
            db.execute("UPDATE inventory_purchase_orders SET po_number=? WHERE id=?", (number, purchase_order_id))
            for line in line_inputs:
                db.execute(
                    "INSERT INTO inventory_purchase_order_items (purchase_order_id, item_id, description, quantity, received_quantity, unit, unit_rate, discount_percent, tax_percent, taxable_amount, tax_amount, line_total) "
                    "VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?)",
                    (purchase_order_id, line["item_id"], line["description"], line["quantity"], line["unit"], float(line["unit_rate"]), float(line["discount_percent"]), float(line["tax_percent"]), float(line["taxable_amount"]), float(line["tax_amount"]), float(line["line_total"])),
                )
            insert_audit(db, "inventory_purchase_order_created", "inventory_purchase_order", purchase_order_id, {"po_number": number, "supplier": supplier["name"], "grand_total": str(subtotal_total + tax_total), "item_count": len(line_inputs)}, actor_id=g.user["id"], actor_role=g.user["role"])
        flash(f"Purchase Order {number} created as Draft. New item(s), if any, have been added to the Inventory catalogue with zero stock. Approve and send the PO, then record accepted quantities on a GRN to add stock.", "success")
    except (ValueError, TypeError, InvalidOperation) as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Purchase Order creation failed")
        flash("The Purchase Order could not be saved. Check the item rows and attachments and try again.", "error")
    return redirect(url_for("inventory_procurement_page") + "#purchase-orders")

@app.get("/inventory/procurement/purchase-orders/<int:purchase_order_id>")
@inventory_manager_required
def inventory_purchase_order_detail(purchase_order_id: int):
    with db_session() as db:
        po = db.execute(
            "SELECT p.*, o.order_number AS office_order_number FROM inventory_purchase_orders p "
            "LEFT JOIN inventory_office_orders o ON o.id=p.office_order_id WHERE p.id=?",
            (purchase_order_id,),
        ).fetchone()
        if not po:
            abort(404)
        lines = db.execute(
            "SELECT l.*, i.name AS item_name, i.category AS item_category FROM inventory_purchase_order_items l "
            "JOIN inventory_items i ON i.id=l.item_id WHERE l.purchase_order_id=? ORDER BY l.id",
            (purchase_order_id,),
        ).fetchall()
        receipts = db.execute(
            "SELECT g.*, u.full_name AS created_by_name FROM inventory_goods_receipts g LEFT JOIN users u ON u.id=g.created_by "
            "WHERE g.purchase_order_id=? ORDER BY g.receipt_date DESC, g.id DESC", (purchase_order_id,)
        ).fetchall()
        receipt_lines = db.execute(
            "SELECT x.*, l.item_id, i.name AS item_name, g.grn_number FROM inventory_goods_receipt_items x "
            "JOIN inventory_purchase_order_items l ON l.id=x.purchase_order_item_id "
            "JOIN inventory_items i ON i.id=l.item_id JOIN inventory_goods_receipts g ON g.id=x.goods_receipt_id "
            "WHERE g.purchase_order_id=? ORDER BY g.receipt_date DESC, x.id DESC", (purchase_order_id,)
        ).fetchall()
    return render_template("inventory_purchase_order_detail.html", po=po, lines=lines, receipts=receipts, receipt_lines=receipt_lines, now_date=today_text())


@app.post("/inventory/procurement/purchase-orders/<int:purchase_order_id>/action")
@inventory_manager_required
def inventory_purchase_order_action(purchase_order_id: int):
    action = request.form.get("action", "").strip().lower()
    if action not in {"approve", "send", "cancel"}:
        abort(400)
    with db_session() as db:
        po = db.execute("SELECT * FROM inventory_purchase_orders WHERE id=?", (purchase_order_id,)).fetchone()
        if not po:
            abort(404)
        if action == "approve":
            if po["status"] != "Draft":
                flash("Only a Draft Purchase Order can be approved.", "error")
                return redirect(url_for("inventory_purchase_order_detail", purchase_order_id=purchase_order_id))
            db.execute("UPDATE inventory_purchase_orders SET status='Approved', approved_by=?, approved_at=?, updated_at=? WHERE id=? AND status='Draft'", (g.user["id"], now_text(), now_text(), purchase_order_id))
            new_status = "Approved"
        elif action == "send":
            if po["status"] != "Approved":
                flash("Approve the Purchase Order before marking it as sent to the supplier.", "error")
                return redirect(url_for("inventory_purchase_order_detail", purchase_order_id=purchase_order_id))
            db.execute("UPDATE inventory_purchase_orders SET status='Sent', sent_at=?, updated_at=? WHERE id=? AND status='Approved'", (now_text(), now_text(), purchase_order_id))
            new_status = "Sent"
        else:
            if po["status"] not in {"Draft", "Approved", "Sent"}:
                flash("A Purchase Order with recorded receipts cannot be cancelled.", "error")
                return redirect(url_for("inventory_purchase_order_detail", purchase_order_id=purchase_order_id))
            db.execute("UPDATE inventory_purchase_orders SET status='Cancelled', updated_at=? WHERE id=?", (now_text(), purchase_order_id))
            new_status = "Cancelled"
        audit_action = {"approve": "approved", "send": "sent", "cancel": "cancelled"}[action]
        insert_audit(db, f"inventory_purchase_order_{audit_action}", "inventory_purchase_order", purchase_order_id, {"status": new_status}, actor_id=g.user["id"], actor_role=g.user["role"])
    flash(f"Purchase Order {po['po_number']} is now {new_status}.", "success")
    return redirect(url_for("inventory_purchase_order_detail", purchase_order_id=purchase_order_id))


@app.post("/inventory/procurement/purchase-orders/<int:purchase_order_id>/receipts/new")
@inventory_manager_required
def inventory_goods_receipt_create(purchase_order_id: int):
    try:
        receipt_date = procurement_valid_date(request.form.get("receipt_date", ""), "Goods Received Note date")
        challan_number = request.form.get("supplier_challan_number", "").strip()[:100]
        received_by = request.form.get("received_by", "").strip()[:160]
        notes = request.form.get("notes", "").strip()[:1500]
        receipt_inputs = []
        with db_session() as db:
            po = db.execute("SELECT * FROM inventory_purchase_orders WHERE id=?", (purchase_order_id,)).fetchone()
            if not po:
                abort(404)
            if po["status"] not in {"Sent", "Partially Received"}:
                raise ValueError("Goods can be received only against a Purchase Order marked Sent or Partially Received.")
            lines = db.execute(
                "SELECT l.*, i.name AS item_name FROM inventory_purchase_order_items l JOIN inventory_items i ON i.id=l.item_id "
                "WHERE l.purchase_order_id=? ORDER BY l.id", (purchase_order_id,)
            ).fetchall()
            for line in lines:
                raw_received = request.form.get(f"received_{line['id']}", "0").strip() or "0"
                raw_accepted = request.form.get(f"accepted_{line['id']}", "0").strip() or "0"
                quantity_received = int(raw_received)
                quantity_accepted = int(raw_accepted)
                remaining = int(line["quantity"]) - int(line["received_quantity"])
                if quantity_received < 0 or quantity_accepted < 0 or quantity_accepted > quantity_received:
                    raise ValueError(f"Enter valid received and accepted quantities for {line['item_name']}.")
                if quantity_received > remaining:
                    raise ValueError(f"Only {remaining} additional unit(s) of {line['item_name']} remain on this Purchase Order.")
                if quantity_received == 0:
                    continue
                rejection_reason = request.form.get(f"rejection_{line['id']}", "").strip()[:500]
                if quantity_accepted < quantity_received and not rejection_reason:
                    raise ValueError(f"Add a rejection reason for the rejected {line['item_name']} quantity.")
                if not db.execute("SELECT id FROM inventory_items WHERE id=? AND active=1", (line["item_id"],)).fetchone():
                    raise ValueError(f"Inventory item {line['item_name']} is archived; activate it before receiving stock.")
                receipt_inputs.append({"line_id": line["id"], "item_id": line["item_id"], "item_name": line["item_name"], "old_received": int(line["received_quantity"]), "received": quantity_received, "accepted": quantity_accepted, "rejected": quantity_received - quantity_accepted, "reason": rejection_reason})
            if not receipt_inputs:
                raise ValueError("Enter at least one quantity received on this Goods Received Note.")
            challan_upload = request.files.get("supplier_challan")
            challan_saved = store_procurement_upload(challan_upload, "goods_receipts") if challan_upload and challan_upload.filename else ("", "", "")
            cursor = db.execute(
                "INSERT INTO inventory_goods_receipts (grn_number, purchase_order_id, receipt_date, supplier_challan_number, received_by, notes, challan_name, challan_path, challan_type, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                (f"TEMP-{uuid.uuid4().hex}", purchase_order_id, receipt_date, challan_number, received_by, notes, challan_saved[0], challan_saved[1], challan_saved[2], g.user["id"], now_text()),
            )
            grn_id = cursor.fetchone()["id"]
            grn_number = procurement_number("goods_receipt", procurement_financial_year(receipt_date), grn_id)
            db.execute("UPDATE inventory_goods_receipts SET grn_number=? WHERE id=?", (grn_number, grn_id))
            for received_line in receipt_inputs:
                changed = db.execute(
                    "UPDATE inventory_purchase_order_items SET received_quantity=received_quantity+? "
                    "WHERE id=? AND received_quantity=? AND received_quantity+?<=quantity",
                    (received_line["received"], received_line["line_id"], received_line["old_received"], received_line["received"]),
                )
                if changed.rowcount != 1:
                    raise ValueError("This Purchase Order line changed while the receipt was being saved. Refresh and try again.")
                db.execute(
                    "INSERT INTO inventory_goods_receipt_items (goods_receipt_id, purchase_order_item_id, quantity_received, quantity_accepted, quantity_rejected, rejection_reason) VALUES (?, ?, ?, ?, ?, ?)",
                    (grn_id, received_line["line_id"], received_line["received"], received_line["accepted"], received_line["rejected"], received_line["reason"]),
                )
                if received_line["accepted"]:
                    stock_update = db.execute(
                        "UPDATE inventory_items SET total_quantity=total_quantity+?, available_quantity=available_quantity+?, updated_at=? WHERE id=? AND active=1",
                        (received_line["accepted"], received_line["accepted"], now_text(), received_line["item_id"]),
                    )
                    if stock_update.rowcount != 1:
                        raise ValueError(f"Stock for {received_line['item_name']} could not be updated.")
            po_totals = db.execute(
                "SELECT SUM(quantity) AS ordered_total, SUM(received_quantity) AS received_total FROM inventory_purchase_order_items WHERE purchase_order_id=?",
                (purchase_order_id,),
            ).fetchone()
            if int(po_totals["received_total"] or 0) >= int(po_totals["ordered_total"] or 0):
                new_status = "Fully Received"
            else:
                new_status = "Partially Received"
            db.execute("UPDATE inventory_purchase_orders SET status=?, updated_at=? WHERE id=?", (new_status, now_text(), purchase_order_id))
            insert_audit(db, "inventory_goods_receipt_created", "inventory_goods_receipt", grn_id, {"grn_number": grn_number, "purchase_order_id": purchase_order_id, "accepted_quantity": sum(row["accepted"] for row in receipt_inputs), "rejected_quantity": sum(row["rejected"] for row in receipt_inputs)}, actor_id=g.user["id"], actor_role=g.user["role"])
        flash(f"Goods Received Note {grn_number} saved. Accepted quantities have been added to stock; rejected quantities have not.", "success")
    except (ValueError, TypeError) as exc:
        flash(str(exc), "error")
    except Exception:
        app.logger.exception("Goods Received Note creation failed")
        flash("The Goods Received Note could not be saved. Check the quantities and attachment and try again.", "error")
    return redirect(url_for("inventory_purchase_order_detail", purchase_order_id=purchase_order_id) + "#receipts")


@app.get("/inventory/procurement/files/<string:entity_type>/<int:entity_id>/<string:file_kind>")
@inventory_manager_required
def inventory_procurement_file(entity_type: str, entity_id: int, file_kind: str):
    file_map = {
        ("office_order", "signed"): ("inventory_office_orders", "signed_document_name", "signed_document_path", "signed_document_type"),
        ("purchase_order", "quotation"): ("inventory_purchase_orders", "quotation_name", "quotation_path", "quotation_type"),
        ("purchase_order", "signed"): ("inventory_purchase_orders", "signed_po_name", "signed_po_path", "signed_po_type"),
        ("goods_receipt", "challan"): ("inventory_goods_receipts", "challan_name", "challan_path", "challan_type"),
    }
    config = file_map.get((entity_type, file_kind))
    if not config:
        abort(404)
    table, name_col, path_col, type_col = config
    with db_session() as db:
        row = db.execute(f"SELECT {name_col}, {path_col}, {type_col} FROM {table} WHERE id=?", (entity_id,)).fetchone()
    if not row or not row[path_col]:
        abort(404)
    try:
        content = storage_download(row[path_col])
    except FileNotFoundError:
        abort(404)
    except Exception:
        app.logger.exception("Procurement attachment download failed for %s %s", entity_type, entity_id)
        abort(404)
    return send_file(BytesIO(content), as_attachment=True, download_name=row[name_col] or f"{entity_type}-{entity_id}-{file_kind}", mimetype=row[type_col] or "application/octet-stream")


@app.get("/inventory/procurement/office-orders/<int:office_order_id>/print")
@inventory_manager_required
def inventory_office_order_print(office_order_id: int):
    with db_session() as db:
        doc = db.execute(
            "SELECT o.*, r.reason AS request_reason, i.name AS request_item, u.full_name AS creator_name, a.full_name AS approver_name "
            "FROM inventory_office_orders o LEFT JOIN inventory_requests r ON r.id=o.reference_request_id "
            "LEFT JOIN inventory_items i ON i.id=r.item_id LEFT JOIN users u ON u.id=o.created_by "
            "LEFT JOIN users a ON a.id=o.approved_by WHERE o.id=?", (office_order_id,)
        ).fetchone()
        lines = db.execute(
            "SELECT l.*, i.name AS item_name, i.category AS item_category FROM inventory_office_order_items l "
            "JOIN inventory_items i ON i.id=l.item_id WHERE l.office_order_id=? ORDER BY l.id", (office_order_id,)
        ).fetchall()
    if not doc:
        abort(404)
    return render_template("procurement_print.html", document_type="office_order", doc=doc, lines=lines, grns=[])


@app.get("/inventory/procurement/purchase-orders/<int:purchase_order_id>/print")
@inventory_manager_required
def inventory_purchase_order_print(purchase_order_id: int):
    with db_session() as db:
        doc = db.execute(
            "SELECT p.*, o.order_number AS office_order_number FROM inventory_purchase_orders p "
            "LEFT JOIN inventory_office_orders o ON o.id=p.office_order_id WHERE p.id=?",
            (purchase_order_id,),
        ).fetchone()
        if not doc:
            abort(404)
        lines = db.execute("SELECT l.*, i.name AS item_name, i.category AS item_category FROM inventory_purchase_order_items l JOIN inventory_items i ON i.id=l.item_id WHERE l.purchase_order_id=? ORDER BY l.id", (purchase_order_id,)).fetchall()
        grns = db.execute("SELECT * FROM inventory_goods_receipts WHERE purchase_order_id=? ORDER BY receipt_date, id", (purchase_order_id,)).fetchall()
    return render_template("procurement_print.html", document_type="purchase_order", doc=doc, lines=lines, grns=grns)


@app.route("/admin/exports")
@admin_required
def exports_page():
    return render_template("exports.html")


def csv_response(filename: str, headers: list[str], rows: list[tuple]) -> Response:
    stream = StringIO()
    writer = csv.writer(stream)
    writer.writerow(headers)
    writer.writerows(rows)
    output = "\ufeff" + stream.getvalue()
    return Response(output, mimetype="text/csv; charset=utf-8", headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.get("/admin/exports/attendance.csv")
@admin_required
def export_attendance():
    with db_session() as db:
        rows = db.execute("SELECT u.full_name, u.username, u.role, a.work_date, a.check_in, a.check_out, a.location_verified, a.distance_m, a.accuracy_m, a.verification_method FROM attendance a JOIN users u ON u.id=a.user_id ORDER BY a.work_date DESC, u.full_name").fetchall()
    data = [(r["full_name"], r["role"].title(), r["username"], r["work_date"], r["check_in"], r["check_out"] or "", round(duration_hours(r["check_in"], r["check_out"]), 2), "Yes" if r["location_verified"] else "No / legacy", r["distance_m"] if r["distance_m"] is not None else "", r["accuracy_m"] if r["accuracy_m"] is not None else "", r["verification_method"] or "Legacy record") for r in rows]
    return csv_response("officeflow-attendance.csv", ["Staff member", "Role", "Username", "Date", "Check in", "Check out", "Hours", "Office location verified", "Distance from office (m)", "GPS accuracy (m)", "Verification method"], data)


@app.get("/admin/exports/individual-attendance.csv")
@admin_required
def export_person_attendance():
    """Download one person's attendance totals and daily records for a selected week or month."""
    try:
        user_id = int(request.args.get("user_id", ""))
    except (TypeError, ValueError):
        abort(400, description="Choose a staff member for the attendance report.")

    period_type = (request.args.get("period_type") or "").strip().lower()
    period_value = (request.args.get("period_value") or "").strip()
    try:
        first, following, period_label = attendance_period_bounds(period_type, period_value)
    except ValueError as exc:
        abort(400, description=str(exc))
    last = (date.fromisoformat(following) - timedelta(days=1)).isoformat()

    with db_session() as db:
        staff_member = db.execute(
            "SELECT id, full_name, username, role FROM users WHERE id=? AND role IN ('intern','executive')",
            (user_id,),
        ).fetchone()
        if not staff_member:
            abort(404)
        rows = db.execute(
            "SELECT work_date, check_in, check_out, location_verified, distance_m, accuracy_m, verification_method "
            "FROM attendance WHERE user_id=? AND work_date>=? AND work_date<? ORDER BY work_date, check_in",
            (user_id, first, following),
        ).fetchall()
        approved_leaves = db.execute(
            "SELECT leave_type, start_date, end_date, day_part, reason FROM leave_requests "
            "WHERE requester_id=? AND status='Approved' AND start_date<? AND end_date>=? "
            "ORDER BY start_date, id",
            (user_id, following, first),
        ).fetchall()

    total_hours = sum(duration_hours(row["check_in"], row["check_out"]) for row in rows)
    missing_checkouts = sum(1 for row in rows if not row["check_out"])
    approved_leave_days = sum(
        leave_duration_days(leave["start_date"], leave["end_date"], leave["day_part"], first, last)
        for leave in approved_leaves
    )

    stream = StringIO()
    writer = csv.writer(stream)

    def write_row(values):
        # Prevent spreadsheet applications from interpreting untrusted text as formulas.
        safe_values = []
        for value in values:
            if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
                value = "'" + value
            safe_values.append(value)
        writer.writerow(safe_values)

    write_row(["NFED — Individual Attendance Summary"])
    write_row(["Staff member", staff_member["full_name"]])
    write_row(["Role", staff_member["role"].title()])
    write_row(["Username", staff_member["username"]])
    write_row(["Period", period_label])
    write_row(["Date range", first, "to", last])
    write_row([])
    write_row(["Summary"])
    write_row(["Present days", len(rows)])
    write_row(["Total hours", f"{total_hours:.2f}"])
    write_row(["Missing check-outs", missing_checkouts])
    write_row(["Approved leave days", f"{approved_leave_days:.1f}"])
    write_row([])
    write_row(["Daily Attendance"])
    write_row([
        "Date", "Check in", "Check out", "Hours", "Office location verified",
        "Distance from office (m)", "GPS accuracy (m)", "Verification method",
    ])
    for row in rows:
        write_row([
            row["work_date"], row["check_in"], row["check_out"] or "",
            f"{duration_hours(row['check_in'], row['check_out']):.2f}",
            "Yes" if row["location_verified"] else "No / legacy",
            row["distance_m"] if row["distance_m"] is not None else "",
            row["accuracy_m"] if row["accuracy_m"] is not None else "",
            row["verification_method"] or "Legacy record",
        ])
    if not rows:
        write_row(["No attendance records for this period."])

    if approved_leaves:
        write_row([])
        write_row(["Approved Leave"])
        write_row(["Leave type", "Start date", "End date", "Day part", "Days in report period", "Reason"])
        for leave in approved_leaves:
            write_row([
                leave["leave_type"], leave["start_date"], leave["end_date"], leave["day_part"],
                f"{leave_duration_days(leave['start_date'], leave['end_date'], leave['day_part'], first, last):.1f}",
                leave["reason"],
            ])

    safe_username = secure_filename(staff_member["username"] or f"staff-{user_id}")
    filename = f"officeflow-attendance-{safe_username}-{period_type}-{period_value.lower()}.csv"
    return Response(
        "\ufeff" + stream.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Cache-Control": "private, no-store",
        },
    )


@app.get("/admin/exports/reports.csv")
@admin_required
def export_reports():
    with db_session() as db:
        rows = db.execute("SELECT r.work_date, u.full_name, u.role, r.work_done, r.blockers, r.next_plan, r.review_status, r.supervisor_comment, r.submitted_at FROM reports r JOIN users u ON u.id=r.user_id ORDER BY r.work_date DESC").fetchall()
    data = [(r["work_date"], r["full_name"], r["role"].title(), r["work_done"], r["blockers"], r["next_plan"], r["review_status"], r["supervisor_comment"], r["submitted_at"]) for r in rows]
    return csv_response("officeflow-work-reports.csv", ["Date", "Staff member", "Role", "Work completed", "Blockers", "Next plan", "Review status", "Supervisor comment", "Submitted at"], data)


@app.get("/admin/exports/tasks.csv")
@admin_required
def export_tasks():
    with db_session() as db:
        rows = db.execute("SELECT t.title, t.description, COALESCE(NULLIF(t.manual_assignee_name,''), u.full_name) AS full_name, t.manual_assignee_contact, t.manual_assignee_department, t.due_date, t.priority, t.status, t.created_at, t.updated_at, t.meeting_id, s.name AS startup_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee_id LEFT JOIN startups s ON s.id=t.startup_id ORDER BY t.created_at DESC").fetchall()
    data = [(r["title"], r["description"], r["full_name"], r["manual_assignee_contact"], r["manual_assignee_department"], r["due_date"], r["priority"], r["status"], r["meeting_id"] or "", r["startup_name"] or "", r["created_at"], r["updated_at"]) for r in rows]
    return csv_response("officeflow-tasks.csv", ["Task", "Description", "Assigned to", "Assignee contact", "Assignee department", "Due date", "Priority", "Status", "Meeting ID", "Startup", "Created", "Last updated"], data)


@app.get("/admin/exports/meetings.csv")
@admin_required
def export_meetings():
    meeting_type = request.args.get("type", "all").lower()
    if meeting_type not in {"all", "internal", "startup"}:
        meeting_type = "all"
    where = ""
    params = ()
    if meeting_type == "internal":
        where = " WHERE is_startup=FALSE"
    elif meeting_type == "startup":
        where = " WHERE is_startup=TRUE"
    with db_session() as db:
        rows = db.execute(
            "SELECT * FROM meetings" + where + " ORDER BY meeting_date DESC, start_time DESC", params,
        ).fetchall()
        attendee_labels = {}
        for row in rows:
            people = meeting_people(db, row["id"])
            labels = [person["full_name"] or person["email"] for person in people]
            legacy = row["attendees"] or ""
            if legacy:
                labels.append(f"Legacy: {legacy}")
            attendee_labels[row["id"]] = ", ".join(labels) if labels else legacy
    has_startup = meeting_type == "startup" or any(bool(row["is_startup"]) for row in rows)
    headers = ["Type", "Meeting", "Date", "Start", "End", "Duration", "Location", "Attendees", "Agenda", "Minutes", "Status"]
    data = []
    for row in rows:
        data_row = ["STARTUP" if row["is_startup"] else "INTERNAL", row["title"], row["meeting_date"], row["start_time"],
                    row["end_time"], meeting_duration_label(row), row["location"], attendee_labels[row["id"]], row["agenda"], row["notes"], row["status"]]
        if has_startup:
            data_row.extend([row["investor"] if row["is_startup"] else "", row["pitch_deck_link"] if row["is_startup"] else "",
                             "Yes" if row["is_startup"] and row["nda_required"] else "No" if row["is_startup"] else ""])
        data.append(tuple(data_row))
    if has_startup:
        headers.extend(["Investor", "Pitch deck link", "NDA required"])
    filename = f"officeflow-meetings-{meeting_type}.csv"
    return csv_response(filename, headers, data)


@app.get("/admin/exports/startups.csv")
@admin_required
def export_startups():
    with db_session() as db:
        rows = db.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM startup_milestones sm WHERE sm.startup_id=s.id) AS milestones, "
            "(SELECT COUNT(*) FROM startup_milestones sm WHERE sm.startup_id=s.id AND sm.status='Completed') AS completed, "
            "(SELECT COUNT(*) FROM meetings m WHERE m.startup_id=s.id) AS meetings, mentor.full_name AS mentor_name "
            "FROM startups s LEFT JOIN users mentor ON mentor.id=s.mentor_id ORDER BY s.name"
        ).fetchall()
    data = [(r["name"], r["sector"], r["stage"], r["founder_name"], r["founder_email"], r["mentor_name"] or "", r["status"], r["milestones"], r["completed"], r["meetings"], r["summary"], r["created_at"]) for r in rows]
    return csv_response("officeflow-startups.csv", ["Startup", "Sector", "Stage", "Founder", "Founder email", "Assigned mentor", "Status", "Milestones", "Completed milestones", "Meetings", "Summary", "Created"], data)


BACKUP_TABLES = ["users", "intern_profiles", "staff_identity_documents", "leave_requests", "inventory_items", "startups", "startup_founders", "startup_documents", "rent_invoices", "rent_payments", "rent_payment_allocations", "rent_credit_ledger", "rent_invoice_history", "rent_reminder_events", "meetings", "attendance", "office_settings", "reports", "tasks", "meeting_attendees", "meeting_attendance", "meeting_attachments", "startup_milestones", "startup_requirements", "startup_meeting_requests", "inventory_requests", "inventory_assignments", "inventory_suppliers", "inventory_office_orders", "inventory_office_order_items", "inventory_purchase_orders", "inventory_purchase_order_items", "inventory_goods_receipts", "inventory_goods_receipt_items", "audit_logs", "user_notifications", "support_tickets", "support_ticket_comments", "support_ticket_events", "knowledge_articles", "shared_documents"]


def row_dict(row) -> dict:
    return dict(row)


def backup_bytes() -> bytes:
    data = {"format": "officeflow-backup-v1", "created_at": now_text(), "tables": {}}
    with db_session() as db:
        for table in BACKUP_TABLES:
            data["tables"][table] = [row_dict(row) for row in db.execute(f"SELECT * FROM {table}").fetchall()]
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("backup.json", json.dumps(data, ensure_ascii=False, indent=2))
        for report in data["tables"]["reports"]:
            if not report.get("stored_name"):
                continue
            content = storage_download(report["stored_name"])
            ext = Path(report.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive.writestr(f"files/report-{report['id']}{ext}", content)
        for attachment in data["tables"]["meeting_attachments"]:
            if not attachment.get("stored_name"):
                continue
            content = storage_download(attachment["stored_name"])
            ext = Path(attachment.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive.writestr(f"files/meeting-{attachment['id']}{ext}", content)
        for user in data["tables"]["users"]:
            if not user.get("profile_photo"):
                continue
            content = storage_download(user["profile_photo"])
            ext = Path(user["profile_photo"]).suffix or ".img"
            archive.writestr(f"files/profile-{user['id']}{ext}", content)
        for document in data["tables"]["shared_documents"]:
            if not document.get("stored_name"):
                continue
            content = storage_download(document["stored_name"])
            ext = Path(document.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive.writestr(f"files/document-{document['id']}{ext}", content)
        for leave in data["tables"]["leave_requests"]:
            if not leave.get("attachment_path"):
                continue
            content = storage_download(leave["attachment_path"])
            ext = Path(leave.get("attachment_name") or "attachment.bin").suffix or ".bin"
            archive.writestr(f"files/leave-{leave['id']}{ext}", content)
        for document in data["tables"]["startup_documents"]:
            if not document.get("stored_name"):
                continue
            content = storage_download(document["stored_name"])
            ext = Path(document.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive.writestr(f"files/startup-document-{document['id']}{ext}", content)
        for payment in data["tables"].get("rent_payments", []):
            if not payment.get("receipt_path"):
                continue
            content = storage_download(payment["receipt_path"])
            ext = Path(payment.get("receipt_upload_name") or "receipt.bin").suffix or ".bin"
            archive.writestr(f"files/rent-payment-{payment['id']}{ext}", content)
        for document in data["tables"]["staff_identity_documents"]:
            if not document.get("stored_name"):
                continue
            content = storage_download(document["stored_name"])
            archive.writestr(f"files/staff-identity-{document['user_id']}.enc", content)
        for item in data["tables"]["inventory_items"]:
            if not item.get("image_path"):
                continue
            ext = Path(item.get("image_name") or item.get("image_path") or "item.jpg").suffix or ".jpg"
            content = storage_download(item["image_path"])
            archive.writestr(f"files/inventory-item-{item['id']}{ext}", content)
        for order in data["tables"]["inventory_office_orders"]:
            if not order.get("signed_document_path"):
                continue
            content = storage_download(order["signed_document_path"])
            ext = Path(order.get("signed_document_name") or "attachment.bin").suffix or ".bin"
            archive.writestr(f"files/office-order-{order['id']}{ext}", content)
        for po in data["tables"]["inventory_purchase_orders"]:
            for kind, name_field, path_field in (("quotation", "quotation_name", "quotation_path"), ("signed", "signed_po_name", "signed_po_path")):
                if not po.get(path_field):
                    continue
                content = storage_download(po[path_field])
                ext = Path(po.get(name_field) or "attachment.bin").suffix or ".bin"
                archive.writestr(f"files/purchase-order-{po['id']}-{kind}{ext}", content)
        for grn in data["tables"]["inventory_goods_receipts"]:
            if not grn.get("challan_path"):
                continue
            content = storage_download(grn["challan_path"])
            ext = Path(grn.get("challan_name") or "attachment.bin").suffix or ".bin"
            archive.writestr(f"files/goods-receipt-{grn['id']}{ext}", content)
    return buffer.getvalue()


@app.get("/admin/backup")
@admin_required
def backup_page():
    with db_session() as db:
        recent_backups = db.execute("SELECT * FROM backup_runs ORDER BY created_at DESC LIMIT 12").fetchall()
    return render_template("backup.html", recent_backups=recent_backups)


@app.get("/admin/backup/stored/<int:backup_id>")
@admin_required
def backup_stored_download(backup_id: int):
    """Download an automatic or pre-restore snapshot stored by NFED."""
    with db_session() as db:
        row = db.execute(
            "SELECT file_name, backup_type, status FROM backup_runs WHERE id=?", (backup_id,)
        ).fetchone()
    if not row or row["status"] != "Completed":
        abort(404)
    filename = Path(row["file_name"] or "").name
    if not filename.startswith(("officeflow-daily-", "officeflow-pre-restore-")) or not filename.endswith(".zip"):
        abort(404)
    try:
        if DATABASE_URL:
            content = storage_download(f"backups/{filename}")
        else:
            stored_path = INSTANCE_DIR / "backups" / filename
            if not stored_path.is_file():
                abort(404)
            content = stored_path.read_bytes()
    except FileNotFoundError:
        abort(404)
    except Exception:
        app.logger.exception("Stored backup download failed for %s", filename)
        abort(404)
    write_audit("stored_backup_downloaded", "backup", filename, {"backup_type": row["backup_type"]}, actor_id=g.user["id"], actor_role=g.user["role"])
    response = send_file(BytesIO(content), as_attachment=True, download_name=filename, mimetype="application/zip")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/admin/backup/download")
@admin_required
def backup_download():
    try:
        content = backup_bytes()
    except Exception as exc:
        flash(f"Backup could not be completed: {exc}", "error")
        return redirect(url_for("backup_page"))
    filename = f"officeflow-backup-{now_dt().strftime('%Y%m%d-%H%M%S')}.zip"
    with db_session() as db:
        db.execute("INSERT INTO backup_runs (backup_date, backup_type, status, file_name, size_bytes, message, created_at) VALUES (?, ?, 'Completed', ?, ?, 'Downloaded by Admin', ?)",
                   (today_text(), f"manual-{now_dt().strftime('%H%M%S')}", filename, len(content), now_text()))
    write_audit("manual_backup_downloaded", "backup", filename, {"size_bytes": len(content)}, actor_id=g.user["id"], actor_role=g.user["role"])
    return send_file(BytesIO(content), as_attachment=True, download_name=filename, mimetype="application/zip")


@app.post("/admin/backup/restore")
@admin_required
def backup_restore():
    if request.form.get("confirm_restore") != "yes":
        flash("Please confirm that you want to replace the current records.", "error")
        return redirect(url_for("backup_page"))
    uploaded = request.files.get("backup_file")
    if not uploaded or not uploaded.filename:
        flash("Choose an NFED backup ZIP first.", "error")
        return redirect(url_for("backup_page"))
    raw = uploaded.read()
    if len(raw) > MAX_BACKUP_BYTES:
        flash("Backup file is too large. Maximum size is 100 MB.", "error")
        return redirect(url_for("backup_page"))
    try:
        with zipfile.ZipFile(BytesIO(raw), "r") as archive:
            if sum(info.file_size for info in archive.infolist()) > MAX_BACKUP_BYTES:
                raise ValueError("The uncompressed backup exceeds the 100 MB limit.")
            names = set(archive.namelist())
            if "backup.json" not in names:
                raise ValueError("This ZIP does not contain an NFED backup.")
            backup = json.loads(archive.read("backup.json").decode("utf-8"))
            if backup.get("format") != "officeflow-backup-v1":
                raise ValueError("This backup format is not supported by this version.")
            tables = backup.get("tables", {})
            required_tables = ["users", "meetings", "attendance", "reports", "tasks"]
            if any(table not in tables or not isinstance(tables[table], list) for table in required_tables):
                raise ValueError("The backup is missing required data tables.")
            for table in BACKUP_TABLES:
                tables.setdefault(table, [])
            # Snapshot the current portal before replacing it with the uploaded backup.
            # If snapshot creation/storage fails, the restore is stopped before any records are deleted.
            pre_restore_content = backup_bytes()
            pre_restore_stamp = now_dt().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
            pre_restore_name = f"officeflow-pre-restore-{pre_restore_stamp}.zip"
            if DATABASE_URL:
                if not supabase_configured():
                    raise RuntimeError("Supabase Storage is not configured for the pre-restore safety snapshot.")
                storage_upload(f"backups/{pre_restore_name}", pre_restore_content, "application/zip")
            else:
                pre_restore_dir = INSTANCE_DIR / "backups"
                pre_restore_dir.mkdir(parents=True, exist_ok=True)
                (pre_restore_dir / pre_restore_name).write_bytes(pre_restore_content)
            with db_session() as safety_db:
                safety_db.execute(
                    "INSERT INTO backup_runs (backup_date, backup_type, status, file_name, size_bytes, message, created_at) "
                    "VALUES (?, ?, 'Completed', ?, ?, 'Automatic safety snapshot before restore', ?)",
                    (today_text(), f"pre-restore-{pre_restore_stamp[-6:]}", pre_restore_name, len(pre_restore_content), now_text()),
                )
                insert_audit(safety_db, "pre_restore_backup_created", "backup", pre_restore_name,
                             {"size_bytes": len(pre_restore_content)}, actor_id=g.user["id"], actor_role=g.user["role"])

            for row in tables["meetings"]:
                row.setdefault("is_startup", False)
                row["is_startup"] = bool(row["is_startup"])
                row.setdefault("investor", "")
                row.setdefault("pitch_deck_link", "")
                row.setdefault("nda_required", False)
                row["nda_required"] = bool(row["nda_required"])
            for row in tables["meetings"]:
                row.setdefault("startup_id", None)
            for row in tables["tasks"]:
                row.setdefault("meeting_id", None)
                row.setdefault("startup_id", None)
            for row in tables["users"]:
                row.setdefault("startup_id", None)
                row.setdefault("email", "")
                row.setdefault("phone", "")
                row.setdefault("address", "")
                row.setdefault("designation", "")
                row.setdefault("joining_date", (row.get("created_at") or "")[:10])
                row.setdefault("profile_photo", "")
                row.setdefault("totp_secret", "")
                row.setdefault("totp_enabled", 0)
                row.setdefault("session_version", 1)
            for row in tables["attendance"]:
                row.setdefault("location_verified", 0)
                row.setdefault("distance_m", None)
                row.setdefault("accuracy_m", None)
                row.setdefault("verification_method", "Legacy record")
            for row in tables.get("leave_requests", []):
                row.setdefault("attachment_name", "")
                row.setdefault("attachment_path", "")
                row.setdefault("attachment_type", "")
                row.setdefault("decision_comment", "")
                row.setdefault("reviewed_by", None)
                row.setdefault("reviewed_at", None)
                row.setdefault("day_part", "Full day")
            for row in tables.get("startups", []):
                for field in ("registered_name", "brand_name", "company_email", "company_mobile", "dpiit_recognition_number",
                              "business_concept", "innovation_type", "innovation_model", "funding_grants", "website_url",
                              "industry_group", "sub_sector", "udyog_aadhaar_number", "nature_of_entity", "ipr_applied",
                              "incorporation_number", "incorporation_date", "registered_address", "registered_state",
                              "registered_city", "registered_tehsil", "pincode", "entity_pan_encrypted",
                              "gst_number_encrypted", "tan_number_encrypted"):
                    row.setdefault(field, "")
                row.setdefault("single_founder", 0)
                row.setdefault("profile_completed_at", None)
            for row in tables.get("startup_founders", []):
                for field in ("gender", "mobile", "email", "pan_encrypted", "aadhaar_encrypted", "designation", "address"):
                    row.setdefault(field, "")
                row.setdefault("equity_percent", None)
            for row in tables.get("startup_documents", []):
                row.setdefault("content_type", "application/octet-stream")
                row.setdefault("uploaded_by", None)
            for row in tables.get("inventory_items", []):
                row.setdefault("description", "")
                row.setdefault("image_path", "")
                row.setdefault("image_name", "")
                row.setdefault("image_type", "")
            for row in tables.get("inventory_suppliers", []):
                for field in ("gstin", "address", "contact_person", "email", "phone"):
                    row.setdefault(field, "")
                row.setdefault("active", 1)
                row.setdefault("created_by", None)
            for row in tables.get("inventory_office_orders", []):
                for field in ("purpose", "issued_to", "department", "effective_date", "authorised_signatory", "remarks", "signed_document_name", "signed_document_path", "signed_document_type"):
                    row.setdefault(field, "")
                for field in ("reference_request_id", "approved_by", "approved_at", "rejected_by", "rejected_at", "closed_at"):
                    row.setdefault(field, None)
            for row in tables.get("inventory_purchase_orders", []):
                for field in ("supplier_gstin", "supplier_address", "supplier_contact", "supplier_email", "supplier_phone", "delivery_date", "delivery_location", "payment_terms", "delivery_terms", "notes", "quotation_name", "quotation_path", "quotation_type", "signed_po_name", "signed_po_path", "signed_po_type"):
                    row.setdefault(field, "")
                row.setdefault("supplier_id", None)
                row.setdefault("office_order_id", None)
                row.setdefault("subtotal", 0)
                row.setdefault("tax_total", 0)
                row.setdefault("grand_total", 0)
                row.setdefault("approved_by", None)
                row.setdefault("approved_at", None)
                row.setdefault("sent_at", None)
            for row in tables.get("inventory_purchase_order_items", []):
                row.setdefault("received_quantity", 0)
                row.setdefault("unit", "Nos")
                row.setdefault("description", "")
                for field in ("unit_rate", "discount_percent", "tax_percent", "taxable_amount", "tax_amount", "line_total"):
                    row.setdefault(field, 0)
            for row in tables.get("inventory_goods_receipts", []):
                for field in ("supplier_challan_number", "received_by", "notes", "challan_name", "challan_path", "challan_type"):
                    row.setdefault(field, "")
            for row in tables.get("inventory_goods_receipt_items", []):
                row.setdefault("quantity_rejected", 0)
                row.setdefault("rejection_reason", "")
            file_contents = {}
            for name in names:
                if name.startswith("files/") and not name.endswith("/"):
                    file_contents[name] = archive.read(name)
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError, ValueError, KeyError) as exc:
        flash(f"Could not read backup: {exc}", "error")
        return redirect(url_for("backup_page"))

    # Restore attachments first. A failed database restore may leave harmless orphaned files in storage.
    try:
        reports = tables["reports"]
        for report in reports:
            if not report.get("stored_name"):
                continue
            ext = Path(report.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive_path = f"files/report-{report['id']}{ext}"
            content = file_contents.get(archive_path)
            if content is None:
                report["stored_name"] = ""
                continue
            if DATABASE_URL:
                key = f"reports/restore-{uuid.uuid4().hex}{ext}"
                storage_upload(key, content, "application/octet-stream")
                report["stored_name"] = key
            else:
                local_name = f"restore-{uuid.uuid4().hex}{ext}"
                (UPLOAD_DIR / local_name).write_bytes(content)
                report["stored_name"] = local_name
        for attachment in tables["meeting_attachments"]:
            if not attachment.get("stored_name"):
                continue
            ext = Path(attachment.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive_path = f"files/meeting-{attachment['id']}{ext}"
            content = file_contents.get(archive_path)
            if content is None:
                attachment["stored_name"] = ""
                continue
            if DATABASE_URL:
                key = f"meetings/restore-{uuid.uuid4().hex}{ext}"
                storage_upload(key, content, "application/octet-stream")
                attachment["stored_name"] = key
            else:
                local_name = f"restore-meeting-{uuid.uuid4().hex}{ext}"
                (UPLOAD_DIR / local_name).write_bytes(content)
                attachment["stored_name"] = local_name

        for leave in tables.get("leave_requests", []):
            if not leave.get("attachment_path"):
                continue
            ext = Path(leave.get("attachment_name") or "attachment.bin").suffix or ".bin"
            archive_path = f"files/leave-{leave['id']}{ext}"
            content = file_contents.get(archive_path)
            if content is None:
                leave["attachment_path"] = ""
                leave["attachment_name"] = ""
                leave["attachment_type"] = ""
                continue
            local_name = f"leave-restore-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"leave_requests/restore/{local_name}"
                storage_upload(key, content, "application/octet-stream")
                leave["attachment_path"] = key
            else:
                (UPLOAD_DIR / local_name).write_bytes(content)
                leave["attachment_path"] = local_name

        for document in tables["shared_documents"]:
            if not document.get("stored_name"):
                continue
            ext = Path(document.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive_path = f"files/document-{document['id']}{ext}"
            content = file_contents.get(archive_path)
            if content is None:
                document["stored_name"] = ""
                continue
            filename = f"document-restore-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"documents/{filename}"
                storage_upload(key, content, "application/octet-stream")
                document["stored_name"] = key
            else:
                (UPLOAD_DIR / filename).write_bytes(content)
                document["stored_name"] = filename

        for document in tables.get("staff_identity_documents", []):
            if not document.get("stored_name"):
                continue
            archive_path = f"files/staff-identity-{document['user_id']}.enc"
            content = file_contents.get(archive_path)
            if content is None:
                document["stored_name"] = ""
                continue
            if DATABASE_URL:
                key = f"staff_identity/{document['user_id']}/restore-{uuid.uuid4().hex}.enc"
                storage_upload(key, content, "application/octet-stream")
                document["stored_name"] = key
            else:
                local_name = f"restore-staff-identity-{uuid.uuid4().hex}.enc"
                (UPLOAD_DIR / local_name).write_bytes(content)
                document["stored_name"] = local_name

        for document in tables.get("startup_documents", []):
            if not document.get("stored_name"):
                continue
            ext = Path(document.get("upload_name") or "attachment.bin").suffix or ".bin"
            archive_path = f"files/startup-document-{document['id']}{ext}"
            content = file_contents.get(archive_path)
            if content is None:
                document["stored_name"] = ""
                continue
            filename = f"startup-document-restore-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"startup_documents/{document.get('startup_id', 'unknown')}/{filename}"
                storage_upload(key, content, document.get("content_type") or "application/octet-stream")
                document["stored_name"] = key
            else:
                (UPLOAD_DIR / filename).write_bytes(content)
                document["stored_name"] = filename

        for payment in tables.get("rent_payments", []):
            if not payment.get("receipt_path"):
                continue
            ext = Path(payment.get("receipt_upload_name") or "receipt.bin").suffix or ".bin"
            archive_path = f"files/rent-payment-{payment['id']}{ext}"
            content = file_contents.get(archive_path)
            if content is None:
                payment["receipt_path"] = ""
                continue
            local_name = f"rent-restore-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"rent_receipts/restore/{local_name}"
                content_type = RENT_RECEIPT_SIGNATURES.get(ext.lower(), ("application/octet-stream", None))[0]
                storage_upload(key, content, content_type)
                payment["receipt_path"] = key
            else:
                (UPLOAD_DIR / local_name).write_bytes(content)
                payment["receipt_path"] = local_name

        for item in tables.get("inventory_items", []):
            if not item.get("image_path"):
                continue
            ext = Path(item.get("image_name") or item.get("image_path") or "item.jpg").suffix or ".jpg"
            content = file_contents.get(f"files/inventory-item-{item['id']}{ext}")
            if content is None:
                item["image_path"] = item["image_name"] = item["image_type"] = ""
                continue
            filename = f"inventory-item-restore-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"inventory_items/restore/{filename}"
                storage_upload(key, content, item.get("image_type") or mimetypes.guess_type(filename)[0] or "application/octet-stream")
                item["image_path"] = key
            else:
                (UPLOAD_DIR / filename).write_bytes(content)
                item["image_path"] = filename
        for order in tables.get("inventory_office_orders", []):
            if not order.get("signed_document_path"):
                continue
            ext = Path(order.get("signed_document_name") or "attachment.bin").suffix or ".bin"
            content = file_contents.get(f"files/office-order-{order['id']}{ext}")
            if content is None:
                order["signed_document_name"] = order["signed_document_path"] = order["signed_document_type"] = ""
                continue
            filename = f"office-order-restore-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"inventory_procurement/office_orders/{filename}"
                storage_upload(key, content, order.get("signed_document_type") or "application/octet-stream")
                order["signed_document_path"] = key
            else:
                (UPLOAD_DIR / filename).write_bytes(content)
                order["signed_document_path"] = filename
        for po in tables.get("inventory_purchase_orders", []):
            for kind, name_field, path_field, type_field in (("quotation", "quotation_name", "quotation_path", "quotation_type"), ("signed", "signed_po_name", "signed_po_path", "signed_po_type")):
                if not po.get(path_field):
                    continue
                ext = Path(po.get(name_field) or "attachment.bin").suffix or ".bin"
                content = file_contents.get(f"files/purchase-order-{po['id']}-{kind}{ext}")
                if content is None:
                    po[name_field] = po[path_field] = po[type_field] = ""
                    continue
                filename = f"purchase-order-{kind}-restore-{uuid.uuid4().hex}{ext}"
                if DATABASE_URL:
                    key = f"inventory_procurement/purchase_orders/{filename}"
                    storage_upload(key, content, po.get(type_field) or "application/octet-stream")
                    po[path_field] = key
                else:
                    (UPLOAD_DIR / filename).write_bytes(content)
                    po[path_field] = filename
        for grn in tables.get("inventory_goods_receipts", []):
            if not grn.get("challan_path"):
                continue
            ext = Path(grn.get("challan_name") or "attachment.bin").suffix or ".bin"
            content = file_contents.get(f"files/goods-receipt-{grn['id']}{ext}")
            if content is None:
                grn["challan_name"] = grn["challan_path"] = grn["challan_type"] = ""
                continue
            filename = f"goods-receipt-restore-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"inventory_procurement/goods_receipts/{filename}"
                storage_upload(key, content, grn.get("challan_type") or "application/octet-stream")
                grn["challan_path"] = key
            else:
                (UPLOAD_DIR / filename).write_bytes(content)
                grn["challan_path"] = filename

        for user in tables["users"]:
            if not user.get("profile_photo"):
                continue
            ext = Path(user["profile_photo"]).suffix or ".img"
            archive_path = f"files/profile-{user['id']}{ext}"
            content = file_contents.get(archive_path)
            if content is None:
                user["profile_photo"] = ""
                continue
            filename = f"profile-restore-{user['id']}-{uuid.uuid4().hex}{ext}"
            if DATABASE_URL:
                key = f"profiles/{filename}"
                content_type = PROFILE_PHOTO_TYPES.get(ext.lower(), ("application/octet-stream", None))[0]
                storage_upload(key, content, content_type)
                user["profile_photo"] = key
            else:
                (UPLOAD_DIR / filename).write_bytes(content)
                user["profile_photo"] = filename

        with db_session() as db:
            for table in ["support_ticket_events", "support_ticket_comments", "support_tickets", "rent_reminder_events", "rent_invoice_history", "rent_payment_allocations", "rent_credit_ledger", "rent_payments", "rent_invoices", "shared_documents", "user_notifications", "audit_logs", "knowledge_articles", "login_limits", "password_reset_tokens", "staff_identity_documents", "intern_profiles", "leave_requests", "inventory_goods_receipt_items", "inventory_goods_receipts", "inventory_purchase_order_items", "inventory_purchase_orders", "inventory_office_order_items", "inventory_office_orders", "inventory_suppliers", "startup_documents", "startup_founders", "inventory_assignments", "inventory_requests", "startup_meeting_requests", "startup_requirements", "startup_milestones", "meeting_attendance", "meeting_attendees", "meeting_attachments", "tasks", "reports", "attendance", "office_settings", "meetings", "startups", "inventory_items", "users"]:
                db.execute(f"DELETE FROM {table}")
            field_order = {
                "users": ["id", "username", "full_name", "password_hash", "role", "active", "created_at", "startup_id", "email", "phone", "address", "designation", "joining_date", "profile_photo", "totp_secret", "totp_enabled", "session_version"],
                "intern_profiles": ["user_id", "class_10_score_type", "class_10_score", "class_12_score_type", "class_12_score", "latest_semester", "latest_semester_score_type", "latest_semester_score", "bank_account_holder", "bank_name", "bank_account_number_encrypted", "bank_account_last4", "bank_ifsc", "bank_branch", "bank_account_type", "bank_details_updated_at", "identity_status", "identity_method", "identity_consent_at", "identity_requested_at", "identity_verified_by", "identity_verified_at", "identity_admin_note", "profile_completed_at", "created_at", "updated_at"],
                "staff_identity_documents": ["user_id", "document_type", "upload_name", "stored_name", "content_type", "consent_at", "uploaded_at", "updated_at"],
                "leave_requests": ["id", "requester_id", "leave_type", "start_date", "end_date", "day_part", "reason", "status", "decision_comment", "attachment_name", "attachment_path", "attachment_type", "created_at", "updated_at", "reviewed_by", "reviewed_at"],
                "inventory_items": ["id", "name", "category", "description", "total_quantity", "available_quantity", "image_path", "image_name", "image_type", "active", "created_at", "updated_at"],
                "inventory_requests": ["id", "item_id", "requester_id", "quantity", "reason", "status", "reviewed_by", "admin_note", "created_at", "updated_at"],
                "inventory_assignments": ["id", "item_id", "user_id", "request_id", "quantity", "returned_quantity", "assigned_by", "assigned_at", "returned_at", "notes", "manual_user_name", "manual_user_contact", "manual_user_department"],
                "inventory_suppliers": ["id", "name", "gstin", "address", "contact_person", "email", "phone", "active", "created_by", "created_at", "updated_at"],
                "inventory_office_orders": ["id", "order_number", "subject", "purpose", "issued_to", "department", "reference_request_id", "order_date", "effective_date", "authorised_signatory", "remarks", "status", "created_by", "approved_by", "approved_at", "rejected_by", "rejected_at", "closed_at", "signed_document_name", "signed_document_path", "signed_document_type", "created_at", "updated_at"],
                "inventory_office_order_items": ["id", "office_order_id", "item_id", "description", "quantity", "unit", "created_at"],
                "inventory_purchase_orders": ["id", "po_number", "supplier_id", "supplier_name", "supplier_gstin", "supplier_address", "supplier_contact", "supplier_email", "supplier_phone", "office_order_id", "order_date", "delivery_date", "delivery_location", "payment_terms", "delivery_terms", "notes", "status", "subtotal", "tax_total", "grand_total", "created_by", "approved_by", "approved_at", "sent_at", "quotation_name", "quotation_path", "quotation_type", "signed_po_name", "signed_po_path", "signed_po_type", "created_at", "updated_at"],
                "inventory_purchase_order_items": ["id", "purchase_order_id", "item_id", "description", "quantity", "received_quantity", "unit", "unit_rate", "discount_percent", "tax_percent", "taxable_amount", "tax_amount", "line_total"],
                "inventory_goods_receipts": ["id", "grn_number", "purchase_order_id", "receipt_date", "supplier_challan_number", "received_by", "notes", "challan_name", "challan_path", "challan_type", "created_by", "created_at"],
                "inventory_goods_receipt_items": ["id", "goods_receipt_id", "purchase_order_item_id", "quantity_received", "quantity_accepted", "quantity_rejected", "rejection_reason"],
                "startups": ["id", "name", "sector", "stage", "founder_name", "founder_email", "status", "summary", "created_by", "created_at", "mentor_id", "registered_name", "brand_name", "company_email", "company_mobile", "dpiit_recognition_number", "business_concept", "innovation_type", "innovation_model", "funding_grants", "website_url", "industry_group", "sub_sector", "udyog_aadhaar_number", "nature_of_entity", "ipr_applied", "incorporation_number", "incorporation_date", "registered_address", "registered_state", "registered_city", "registered_tehsil", "pincode", "entity_pan_encrypted", "gst_number_encrypted", "tan_number_encrypted", "single_founder", "profile_completed_at"],
                "startup_founders": ["id", "startup_id", "founder_order", "full_name", "gender", "mobile", "email", "pan_encrypted", "aadhaar_encrypted", "designation", "address", "equity_percent", "created_at", "updated_at"],
                "startup_documents": ["id", "startup_id", "document_type", "upload_name", "stored_name", "content_type", "uploaded_by", "created_at"],
                "rent_invoices": ["id", "startup_id", "startup_name_snapshot", "period_start", "period_end", "due_date", "amount_paise", "paid_amount_paise", "late_fee_paise", "late_fee_applied_paise", "status", "notes", "created_by", "created_at", "updated_at"],
                "rent_payments": ["id", "startup_id", "startup_name_snapshot", "amount_paise", "payment_date", "payment_method", "transaction_reference", "receipt_upload_name", "receipt_path", "note", "status", "submitted_by", "reviewed_by", "reviewed_at", "review_note", "created_at"],
                "rent_payment_allocations": ["id", "payment_id", "invoice_id", "amount_paise", "allocation_source", "created_at"],
                "rent_credit_ledger": ["id", "startup_id", "startup_name_snapshot", "payment_id", "invoice_id", "entry_type", "amount_paise", "note", "created_by", "created_at"],
                "rent_invoice_history": ["id", "invoice_id", "changed_by", "change_type", "previous_data", "new_data", "note", "created_at"],
                "rent_reminder_events": ["id", "invoice_id", "event_key", "due_date_snapshot", "sent_at"],
                "meetings": ["id", "title", "meeting_date", "start_time", "end_time", "location", "attendees", "agenda", "notes", "status", "created_by", "created_at", "is_startup", "investor", "pitch_deck_link", "nda_required", "startup_id"],
                "attendance": ["id", "user_id", "work_date", "check_in", "check_out", "location_verified", "distance_m", "accuracy_m", "verification_method"],
                "office_settings": ["id", "office_name", "latitude", "longitude", "radius_m", "max_accuracy_m", "updated_at"],
                "reports": ["id", "user_id", "work_date", "work_done", "blockers", "next_plan", "upload_name", "stored_name", "submitted_at", "review_status", "supervisor_comment"],
                "tasks": ["id", "title", "description", "assignee_id", "due_date", "priority", "status", "created_by", "created_at", "updated_at", "meeting_id", "startup_id", "manual_assignee_name", "manual_assignee_contact", "manual_assignee_department"],
                "meeting_attendees": ["id", "meeting_id", "user_id", "email", "role"],
                "meeting_attendance": ["id", "meeting_id", "user_id", "check_in", "check_out"],
                "meeting_attachments": ["id", "meeting_id", "upload_name", "stored_name", "created_at"],
                "startup_milestones": ["id", "startup_id", "title", "description", "due_date", "status", "evidence_url", "created_at", "updated_at"],
                "startup_requirements": ["id", "startup_id", "submitted_by", "category", "title", "description", "priority", "status", "admin_response", "created_at", "updated_at"],
                "startup_meeting_requests": ["id", "startup_id", "requested_by", "topic", "preferred_date", "preferred_time", "message", "status", "admin_response", "scheduled_meeting_id", "created_at", "updated_at"],
                "audit_logs": ["id", "actor_user_id", "actor_role", "action", "entity_type", "entity_id", "details", "ip_address", "created_at"],
                "user_notifications": ["id", "user_id", "title", "message", "link", "is_read", "created_at"],
                "support_tickets": ["id", "title", "description", "category", "priority", "status", "created_by", "assigned_to", "created_at", "updated_at"],
                "support_ticket_comments": ["id", "ticket_id", "user_id", "comment", "created_at"],
                "support_ticket_events": ["id", "ticket_id", "actor_user_id", "event_type", "old_status", "new_status", "old_assigned_to", "new_assigned_to", "note", "created_at"],
                "knowledge_articles": ["id", "title", "slug", "category", "body", "updated_at", "created_by"],
                "shared_documents": ["id", "title", "upload_name", "stored_name", "access_scope", "uploaded_by", "created_at"],
            }
            for table in BACKUP_TABLES:
                fields = field_order[table]
                placeholders = ",".join(["?"] * len(fields))
                sql = f"INSERT INTO {table} ({','.join(fields)}) VALUES ({placeholders})"
                for row in tables.get(table, []):
                    values = [row.get(field) for field in fields]
                    if table == "users" and row.get("startup_id"):
                        values[fields.index("startup_id")] = None
                    db.execute(sql, tuple(values))
            for founder in tables["users"]:
                if founder.get("startup_id"):
                    db.execute("UPDATE users SET startup_id=? WHERE id=?", (founder["startup_id"], founder["id"]))
            db.execute("""
                INSERT INTO support_ticket_events
                    (ticket_id, actor_user_id, event_type, old_status, new_status, old_assigned_to, new_assigned_to, note, created_at)
                SELECT t.id, t.created_by, 'created', '', t.status, NULL, t.assigned_to, 'Request submitted (restored backup)', t.created_at
                FROM support_tickets t
                WHERE NOT EXISTS (SELECT 1 FROM support_ticket_events e WHERE e.ticket_id=t.id)
            """)
            if not tables["office_settings"]:
                db.execute("INSERT INTO office_settings (id, office_name, updated_at) VALUES (1, 'Main Office', ?) ON CONFLICT (id) DO NOTHING", (now_text(),))
            # Revoke existing browser sessions after a full restore.
            db.execute("UPDATE users SET session_version=session_version+1")
            insert_audit(db, "backup_restored", "backup", "uploaded",
                         {"tables_restored": len(BACKUP_TABLES)}, actor_id=g.user["id"], actor_role=g.user["role"])
            if DATABASE_URL:
                for table in BACKUP_TABLES:
                    # office_settings uses a fixed id=1, not a serial/identity sequence.
                    if table in {"office_settings", "intern_profiles"}:
                        continue
                    db.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {table}")
        flash("Backup restored. Existing portal records have been replaced by the backup.", "success")
    except Exception as exc:
        flash(f"Restore failed: {exc}", "error")
    return redirect(url_for("backup_page"))


def prune_daily_backups(keep: int = 30) -> int:
    """Retain the newest completed daily backups in both the database and file storage.

    Manual downloads are not managed here. A failed storage deletion leaves its
    backup_runs row intact so an administrator can investigate and retry later.
    """
    keep = max(7, min(int(keep), 365))
    with db_session() as db:
        completed = db.execute(
            "SELECT id, file_name FROM backup_runs WHERE backup_type='daily' AND status='Completed' "
            "ORDER BY backup_date DESC, created_at DESC, id DESC"
        ).fetchall()
    removed = 0
    for backup in completed[keep:]:
        filename = Path(backup["file_name"] or "").name
        if not filename or not filename.startswith("officeflow-daily-") or not filename.endswith(".zip"):
            app.logger.warning("Skipped pruning backup row %s with an unexpected filename.", backup["id"])
            continue
        try:
            if DATABASE_URL:
                storage_delete(f"backups/{filename}")
            else:
                (INSTANCE_DIR / "backups" / filename).unlink(missing_ok=True)
            with db_session() as db:
                db.execute("DELETE FROM backup_runs WHERE id=? AND backup_type='daily' AND status='Completed'", (backup["id"],))
            removed += 1
        except Exception:
            app.logger.exception("Could not prune old daily backup %s", filename)
    return removed


def run_daily_backup_if_needed() -> None:
    """Create one automatic backup on the first authenticated Admin request each day.

    This is activity-triggered, not a guaranteed background scheduler; a sleeping
    Render Free instance cannot run jobs while asleep. For guaranteed daily runs,
    schedule run_scheduled_backup.py using an external scheduler or Render Cron.
    """
    if not getattr(g, "user", None) or g.user["role"] != "admin":
        return
    today = today_text()
    try:
        with db_session() as db:
            row = db.execute("SELECT status, created_at FROM backup_runs WHERE backup_date=? AND backup_type='daily'", (today,)).fetchone()
            if row and row["status"] == "Completed":
                return
            if row and row["status"] == "Started":
                try:
                    started_at = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S")
                    if (now_dt() - started_at).total_seconds() < 3600:
                        return
                except ValueError:
                    return
            db.execute("INSERT INTO backup_runs (backup_date, backup_type, status, file_name, size_bytes, message, created_at) VALUES (?, 'daily', 'Started', '', 0, '', ?) ON CONFLICT (backup_date, backup_type) DO UPDATE SET status='Started', message='', created_at=excluded.created_at",
                       (today, now_text()))
        content = backup_bytes()
        filename = f"officeflow-daily-{today}.zip"
        if DATABASE_URL:
            if not supabase_configured():
                raise RuntimeError("Supabase Storage is not configured for automatic backups.")
            storage_upload(f"backups/{filename}", content, "application/zip")
        else:
            backup_dir = INSTANCE_DIR / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            (backup_dir / filename).write_bytes(content)
        with db_session() as db:
            db.execute("UPDATE backup_runs SET status='Completed', file_name=?, size_bytes=?, message='Created automatically on first Admin activity today' WHERE backup_date=? AND backup_type='daily'",
                       (filename, len(content), today))
        prune_daily_backups(keep=30)
        write_audit("daily_backup_completed", "backup", filename, {"size_bytes": len(content)}, actor_id=g.user["id"], actor_role=g.user["role"])
    except Exception as exc:
        app.logger.exception("Automatic daily backup failed")
        with db_session() as db:
            db.execute("UPDATE backup_runs SET status='Failed', message=? WHERE backup_date=? AND backup_type='daily'",
                       (str(exc)[:500], today))


def cleanup_expired_operational_data() -> None:
    """Apply configurable retention to internal security records and temporary auth data."""
    audit_days = max(90, int(os.environ.get("AUDIT_RETENTION_DAYS", "365")))
    audit_cutoff = (now_dt() - timedelta(days=audit_days)).strftime("%Y-%m-%d %H:%M:%S")
    with db_session() as db:
        db.execute("DELETE FROM audit_logs WHERE created_at<?", (audit_cutoff,))
        db.execute("DELETE FROM login_limits WHERE window_started<?", (time.time() - 172800,))
        db.execute("DELETE FROM password_reset_tokens WHERE expires_at<? OR used_at IS NOT NULL", (time.time() - 2592000,))


_ADMIN_HOUSEKEEPING_DAY = None
_ADMIN_HOUSEKEEPING_LOCK = Lock()


@app.before_request
def daily_backup_and_retention():
    # On Vercel, use the secured daily function schedule below instead of placing
    # backups and retention cleanup on the first Admin page request of the day.
    if IS_VERCEL:
        return
    # Keep housekeeping out of static and anonymous traffic. Cache the once-daily
    # check in-process so normal Admin navigation does not query the DB repeatedly.
    global _ADMIN_HOUSEKEEPING_DAY
    if request.endpoint == "static" or not getattr(g, "user", None) or g.user["role"] != "admin":
        return
    current_day = today_text()
    if _ADMIN_HOUSEKEEPING_DAY == current_day:
        return
    with _ADMIN_HOUSEKEEPING_LOCK:
        if _ADMIN_HOUSEKEEPING_DAY == current_day:
            return
        run_daily_backup_if_needed()
        process_rent_reminders()
        cleanup_key = f"retention-cleanup:{current_day}"
        with db_session() as db:
            done = db.execute("SELECT bucket_key FROM login_limits WHERE bucket_key=?", (cleanup_key,)).fetchone()
        if not done:
            cleanup_expired_operational_data()
            with db_session() as db:
                db.execute("INSERT INTO login_limits (bucket_key, window_started, attempts, blocked_until) VALUES (?, ?, 1, 0) ON CONFLICT (bucket_key) DO NOTHING",
                           (cleanup_key, time.time()))
        _ADMIN_HOUSEKEEPING_DAY = current_day


@app.get("/api/cron/daily-operations")
def vercel_daily_operations():
    """Secured daily backup and retention task for Vercel Cron."""
    expected = os.environ.get("CRON_SECRET", "").strip()
    supplied = request.headers.get("Authorization", "")
    if not expected or not hmac.compare_digest(supplied, f"Bearer {expected}"):
        abort(401)

    # Reuse the existing tested maintenance routines without tying them to a user login.
    g.user = {"id": None, "role": "admin"}
    run_daily_backup_if_needed()
    today = today_text()
    with db_session() as db:
        backup_row = db.execute(
            "SELECT status, file_name, size_bytes, message FROM backup_runs WHERE backup_date=? AND backup_type='daily'",
            (today,),
        ).fetchone()
    if not backup_row or backup_row["status"] != "Completed":
        app.logger.error("Vercel daily maintenance backup failed: %s", backup_row["message"] if backup_row else "No backup row")
        return {"status": "error", "message": backup_row["message"] if backup_row else "Daily backup was not recorded."}, 500
    cleanup_expired_operational_data()
    rent_result = process_rent_reminders()
    return {
        "status": "ok",
        "backup": backup_row["file_name"],
        "rent": rent_result,
        "backup_bytes": backup_row["size_bytes"],
    }


@app.get("/api/cron/social-media-post-approvals")
def vercel_social_media_post_approvals():
    """Reconcile social-post reminders and 72-hour automatic approvals."""
    expected = os.environ.get("CRON_SECRET", "").strip()
    supplied = request.headers.get("Authorization", "")
    if not expected or not hmac.compare_digest(supplied, f"Bearer {expected}"):
        abort(401)
    g.user = {"id": None, "role": "admin"}
    result = process_social_media_post_requests()
    return {"status": "ok", **result}


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, message=getattr(error, "description", "The request could not be processed.")), 400


@app.errorhandler(403)
def forbidden(_error):
    return render_template("error.html", code=403, message="You do not have permission to view this page."), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, message="The page or record you requested could not be found."), 404


@app.errorhandler(413)
def file_too_large(_error):
    flash("The file is too large. Work attachments are limited to 10 MB; backup ZIP files are limited to 100 MB.", "error")
    return redirect(request.referrer or url_for("index"))


@app.get("/health")
def health():
    try:
        with db_session() as db:
            db.execute("SELECT 1").fetchone()
        return {"status": "ok", "database": "supabase-postgres" if DATABASE_URL else "local-sqlite", "storage": "supabase" if supabase_configured() else "local"}
    except Exception:
        return {"status": "error"}, 503


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port, debug=False)
