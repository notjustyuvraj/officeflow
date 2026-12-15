"""Small, dependency-free helpers for OfficeFlow founder/mentor accounts and office check-in."""
from __future__ import annotations

import base64
import hashlib
import hmac
import math
import re
import struct
import time
import sqlite3
from pathlib import Path


def haversine_distance_m(latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float) -> float:
    """Return great-circle distance in metres between two WGS84 coordinates."""
    values = (latitude_a, longitude_a, latitude_b, longitude_b)
    if not all(math.isfinite(float(value)) for value in values):
        raise ValueError("Coordinates must be finite numbers.")
    if not (-90 <= latitude_a <= 90 and -180 <= longitude_a <= 180
            and -90 <= latitude_b <= 90 and -180 <= longitude_b <= 180):
        raise ValueError("Coordinates are outside the valid latitude/longitude range.")
    radius = 6_371_000.0
    lat1, lat2 = math.radians(latitude_a), math.radians(latitude_b)
    delta_lat = math.radians(latitude_b - latitude_a)
    delta_lon = math.radians(longitude_b - longitude_a)
    a = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def daily_office_pin(secret_key: str, day_iso: str) -> str:
    """Create a deterministic six-digit office PIN that changes each local day."""
    digest = hmac.new(
        secret_key.encode("utf-8"),
        f"officeflow-office-checkin:{day_iso}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return f"{int.from_bytes(digest[:4], 'big') % 1_000_000:06d}"


def ensure_sqlite_founder_schema(database_path: str | Path) -> bool:
    """Safely rebuild the SQLite users table to permit all OfficeFlow roles.

    SQLite cannot alter a CHECK constraint in place. Foreign keys are disabled only
    on this migration connection while the parent table is rebuilt; all IDs and
    linked records are preserved. The legacy function name is retained for upgrade
    compatibility. Returns True when a rebuild was needed.
    """
    path = Path(database_path)
    if not path.exists():
        return False
    connection = sqlite3.connect(path, timeout=30)
    changed = False
    try:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("BEGIN IMMEDIATE")
        table = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        if not table:
            connection.commit()
            return False
        columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        sql_text = (table[0] or "").lower()
        needs_rebuild = any(role not in sql_text for role in ("founder", "mentor", "executive")) or "startup_id" not in columns
        if needs_rebuild:
            has_startup_id = "startup_id" in columns
            connection.execute("DROP TABLE IF EXISTS users_founder_migration")
            connection.execute("""
                CREATE TABLE users_founder_migration (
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
                    profile_photo TEXT NOT NULL DEFAULT ''
                )
            """)
            optional_columns = {
                "email": "''", "phone": "''", "address": "''", "designation": "''",
                "joining_date": "''", "profile_photo": "''",
            }
            existing_columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
            startup_expr = "startup_id" if has_startup_id else "NULL"
            selected = ["id", "username", "full_name", "password_hash", "role", "active", "created_at", startup_expr]
            selected.extend(name if name in existing_columns else default for name, default in optional_columns.items())
            connection.execute(f"""
                INSERT INTO users_founder_migration
                    (id, username, full_name, password_hash, role, active, created_at, startup_id, email, phone, address, designation, joining_date, profile_photo)
                SELECT {', '.join(selected)} FROM users
            """)
            connection.execute("DROP TABLE users")
            connection.execute("ALTER TABLE users_founder_migration RENAME TO users")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_users_startup_id ON users(startup_id)")
            changed = True
        else:
            connection.execute("CREATE INDEX IF NOT EXISTS idx_users_startup_id ON users(startup_id)")
        connection.commit()
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(f"Founder migration created foreign-key violations: {violations[:5]}")
        return changed
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.close()



def totp_code(secret: str, timestamp: float | None = None) -> str:
    """Generate an RFC 6238 six-digit TOTP value (SHA-1, 30-second step)."""
    cleaned = (secret or "").replace(" ", "").upper()
    padded = cleaned + ("=" * ((8 - len(cleaned) % 8) % 8))
    key = base64.b32decode(padded, casefold=True)
    counter = int((timestamp if timestamp is not None else time.time()) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{binary % 1_000_000:06d}"


def verify_totp(secret: str, code: str, timestamp: float | None = None) -> bool:
    """Verify a six-digit TOTP code with a one-step clock-skew allowance."""
    if not secret or not re.fullmatch(r"\d{6}", code or ""):
        return False
    now = timestamp if timestamp is not None else time.time()
    for drift in (-30, 0, 30):
        try:
            if hmac.compare_digest(totp_code(secret, now + drift), code):
                return True
        except Exception:
            return False
    return False
