"""
Database configuration, schema initialization, and fictional demo seed data
for SmartTransit - Passenger Safety and Emergency Management System.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from werkzeug.security import generate_password_hash

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smarttransit.db")


def get_db_path(db_path: Optional[str] = None) -> str:
    """Resolve the SQLite database path from argument, environment, or default."""
    return db_path or os.environ.get("SMARTTRANSIT_DB") or DEFAULT_DB_PATH


def get_backup_dir(db_path: Optional[str] = None) -> str:
    """Resolve durable backup storage directory from env or next to the active database."""
    env_dir = os.environ.get("SMARTTRANSIT_BACKUP_DIR")
    if env_dir:
        return os.path.abspath(env_dir)
    resolved_db = get_db_path(db_path)
    return os.path.join(os.path.dirname(os.path.abspath(resolved_db)), "backups")


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a SQLite connection with row factory, timeout, WAL mode, and foreign keys enabled."""
    conn = sqlite3.connect(get_db_path(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
    except sqlite3.DatabaseError:
        pass
    return conn


def _now_str(offset_minutes: int = 0) -> str:
    dt = datetime.now() + timedelta(minutes=offset_minutes)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def create_tables(conn: sqlite3.Connection) -> None:
    """Create all required SQLite tables if they do not already exist."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'Emergency Coordinator',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS conductors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            full_name TEXT NOT NULL,
            assigned_bus TEXT NOT NULL DEFAULT 'ST-DEMO-1042',
            contact_mobile TEXT NOT NULL DEFAULT '9000008001',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS drivers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            driver_code TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            license_ref TEXT NOT NULL,
            contact_mobile TEXT NOT NULL,
            assigned_bus TEXT NOT NULL DEFAULT 'ST-DEMO-1042',
            status TEXT NOT NULL DEFAULT 'Active',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS passengers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reference_id TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            age INTEGER NOT NULL CHECK(age >= 1 AND age <= 120),
            mobile_number TEXT NOT NULL,
            consent_accepted INTEGER NOT NULL DEFAULT 1 CHECK(consent_accepted = 1),
            consent_timestamp TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS emergency_contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            passenger_id INTEGER NOT NULL,
            priority INTEGER NOT NULL CHECK(priority IN (1, 2)),
            contact_name TEXT NOT NULL,
            contact_mobile TEXT NOT NULL,
            relationship TEXT NOT NULL DEFAULT 'Family / Guardian',
            created_at TEXT NOT NULL,
            FOREIGN KEY (passenger_id) REFERENCES passengers(id) ON DELETE CASCADE,
            UNIQUE (passenger_id, priority)
        );

        CREATE TABLE IF NOT EXISTS buses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bus_number TEXT NOT NULL UNIQUE,
            bus_type TEXT NOT NULL,
            service_category TEXT NOT NULL DEFAULT 'Express',
            capacity INTEGER NOT NULL DEFAULT 45,
            status TEXT NOT NULL DEFAULT 'Active'
        );

        CREATE TABLE IF NOT EXISTS routes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_code TEXT NOT NULL UNIQUE,
            route_name TEXT NOT NULL,
            origin TEXT NOT NULL,
            destination TEXT NOT NULL,
            stops_json TEXT NOT NULL,
            base_fare REAL NOT NULL CHECK(base_fare >= 0),
            per_stop_fare REAL NOT NULL CHECK(per_stop_fare >= 0),
            distance_km REAL NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS journeys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trip_id TEXT NOT NULL UNIQUE,
            bus_id INTEGER NOT NULL,
            route_id INTEGER NOT NULL,
            driver_id INTEGER,
            conductor_id INTEGER,
            status TEXT NOT NULL DEFAULT 'Active' CHECK(status IN ('Active', 'Completed', 'Archived')),
            started_at TEXT NOT NULL,
            completed_at TEXT,
            completed_by TEXT,
            archived_at TEXT,
            archived_by TEXT,
            restored_at TEXT,
            restored_by TEXT,
            legal_hold INTEGER NOT NULL DEFAULT 0 CHECK(legal_hold IN (0, 1)),
            FOREIGN KEY (bus_id) REFERENCES buses(id),
            FOREIGN KEY (route_id) REFERENCES routes(id),
            FOREIGN KEY (driver_id) REFERENCES drivers(id),
            FOREIGN KEY (conductor_id) REFERENCES conductors(id)
        );

        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT NOT NULL UNIQUE,
            journey_id INTEGER NOT NULL,
            passenger_id INTEGER NOT NULL,
            reference_id TEXT NOT NULL,
            bus_number TEXT NOT NULL,
            route_name TEXT NOT NULL,
            boarding_point TEXT NOT NULL,
            destination TEXT NOT NULL,
            passenger_count INTEGER NOT NULL CHECK(passenger_count >= 1),
            unit_fare REAL NOT NULL CHECK(unit_fare >= 0),
            total_fare REAL NOT NULL CHECK(total_fare >= 0),
            scheme_code TEXT NOT NULL DEFAULT 'NONE',
            scheme_name TEXT NOT NULL DEFAULT 'Standard Fare',
            normal_fare REAL NOT NULL DEFAULT 0,
            concession_amount REAL NOT NULL DEFAULT 0,
            final_payable_amount REAL NOT NULL DEFAULT 0,
            escort_applied INTEGER NOT NULL DEFAULT 0,
            issued_at TEXT NOT NULL,
            FOREIGN KEY (journey_id) REFERENCES journeys(id),
            FOREIGN KEY (passenger_id) REFERENCES passengers(id)
        );

        CREATE TABLE IF NOT EXISTS journey_passengers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            journey_id INTEGER NOT NULL,
            ticket_id INTEGER NOT NULL UNIQUE,
            passenger_id INTEGER NOT NULL,
            boarding_point TEXT NOT NULL,
            destination TEXT NOT NULL,
            passenger_count INTEGER NOT NULL DEFAULT 1,
            boarding_confirmed INTEGER NOT NULL DEFAULT 1 CHECK(boarding_confirmed IN (0, 1)),
            boarding_time TEXT NOT NULL,
            alighting_status TEXT NOT NULL DEFAULT 'Onboard' CHECK(alighting_status IN ('Onboard', 'Alighted')),
            alighting_time TEXT,
            scheme_code TEXT NOT NULL DEFAULT 'NONE',
            scheme_name TEXT NOT NULL DEFAULT 'Standard Fare',
            normal_fare REAL NOT NULL DEFAULT 0,
            concession_amount REAL NOT NULL DEFAULT 0,
            final_payable_amount REAL NOT NULL DEFAULT 0,
            escort_applied INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (journey_id) REFERENCES journeys(id),
            FOREIGN KEY (ticket_id) REFERENCES tickets(id),
            FOREIGN KEY (passenger_id) REFERENCES passengers(id)
        );

        CREATE TABLE IF NOT EXISTS notification_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            journey_id INTEGER NOT NULL,
            passenger_id INTEGER NOT NULL,
            reference_id TEXT NOT NULL,
            trip_id TEXT NOT NULL,
            contact_name TEXT NOT NULL,
            contact_mobile TEXT NOT NULL,
            alert_type TEXT NOT NULL,
            message TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('Pending', 'Simulated Sent', 'Failed')),
            is_simulated INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (journey_id) REFERENCES journeys(id),
            FOREIGN KEY (passenger_id) REFERENCES passengers(id)
        );

        CREATE TABLE IF NOT EXISTS travel_schemes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scheme_code TEXT NOT NULL UNIQUE,
            scheme_name TEXT NOT NULL,
            description TEXT NOT NULL,
            eligible_services_json TEXT NOT NULL,
            default_concession_pct REAL NOT NULL CHECK(default_concession_pct >= 0 AND default_concession_pct <= 100),
            other_services_concession_pct REAL NOT NULL DEFAULT 0 CHECK(other_services_concession_pct >= 0 AND other_services_concession_pct <= 100),
            eligibility_rules_json TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS passenger_scheme_benefits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            passenger_id INTEGER NOT NULL,
            reference_id TEXT NOT NULL,
            scheme_code TEXT NOT NULL,
            beneficiary_category TEXT NOT NULL,
            id_proof_type TEXT NOT NULL,
            pass_reference TEXT,
            sadarem_id TEXT,
            pass_valid_until TEXT,
            other_service_concession_pct REAL NOT NULL DEFAULT 0 CHECK(other_service_concession_pct >= 0 AND other_service_concession_pct <= 100),
            escort_eligible INTEGER NOT NULL DEFAULT 0 CHECK(escort_eligible IN (0, 1)),
            verification_status TEXT NOT NULL DEFAULT 'Pending Demo Verification' CHECK(verification_status IN ('Pending Demo Verification', 'Demo Verified', 'Rejected', 'Expired')),
            verified_by TEXT,
            verified_at TEXT,
            notes TEXT,
            is_demo_verification INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (passenger_id) REFERENCES passengers(id) ON DELETE CASCADE,
            FOREIGN KEY (scheme_code) REFERENCES travel_schemes(scheme_code),
            UNIQUE (passenger_id, scheme_code)
        );

        CREATE TABLE IF NOT EXISTS scheme_audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_username TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            action_type TEXT NOT NULL,
            target_entity TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT,
            reason TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS emergency_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_code TEXT NOT NULL UNIQUE,
            journey_id INTEGER,
            bus_id INTEGER,
            trip_id TEXT,
            bus_number TEXT,
            incident_type TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'High' CHECK(severity IN ('Low', 'Medium', 'High', 'Critical')),
            description TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Open' CHECK(status IN ('Open', 'Investigating', 'Resolved')),
            legal_hold INTEGER NOT NULL DEFAULT 1 CHECK(legal_hold IN (0, 1)),
            reported_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            resolved_at TEXT,
            FOREIGN KEY (journey_id) REFERENCES journeys(id),
            FOREIGN KEY (bus_id) REFERENCES buses(id)
        );

        CREATE TABLE IF NOT EXISTS backup_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            file_path TEXT NOT NULL,
            backup_type TEXT NOT NULL CHECK(backup_type IN ('Manual', 'Scheduled', 'Pre-Restore Safety')),
            status TEXT NOT NULL CHECK(status IN ('Completed', 'Failed')),
            size_bytes INTEGER NOT NULL DEFAULT 0,
            sha256_checksum TEXT,
            record_counts_json TEXT NOT NULL DEFAULT '{}',
            storage_location TEXT NOT NULL,
            created_by TEXT NOT NULL,
            notes TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS system_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_by TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS system_audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_username TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            category TEXT NOT NULL,
            action_type TEXT NOT NULL,
            target_entity TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sync_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_op_id TEXT NOT NULL UNIQUE,
            entity_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Synced' CHECK(status IN ('Pending', 'Synced', 'Duplicate Skipped', 'Failed')),
            result_ref TEXT,
            error_message TEXT,
            created_at TEXT NOT NULL,
            synced_at TEXT
        );
        """
    )
    _apply_additive_migrations(conn)


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> bool:
    """Add a column safely to an existing SQLite table if missing."""
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        return True
    return False


def _upgrade_journeys_table_if_needed(conn: sqlite3.Connection) -> None:
    """Safely upgrade journeys table to support 'Archived' status and staff links without losing records."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='journeys'"
    ).fetchone()
    if not row or not row["sql"]:
        return
    if "'Archived'" in row["sql"]:
        return

    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.executescript(
            """
            BEGIN IMMEDIATE;
            CREATE TABLE journeys_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id TEXT NOT NULL UNIQUE,
                bus_id INTEGER NOT NULL,
                route_id INTEGER NOT NULL,
                driver_id INTEGER,
                conductor_id INTEGER,
                status TEXT NOT NULL DEFAULT 'Active' CHECK(status IN ('Active', 'Completed', 'Archived')),
                started_at TEXT NOT NULL,
                completed_at TEXT,
                completed_by TEXT,
                archived_at TEXT,
                archived_by TEXT,
                restored_at TEXT,
                restored_by TEXT,
                legal_hold INTEGER NOT NULL DEFAULT 0 CHECK(legal_hold IN (0, 1)),
                FOREIGN KEY (bus_id) REFERENCES buses(id),
                FOREIGN KEY (route_id) REFERENCES routes(id),
                FOREIGN KEY (driver_id) REFERENCES drivers(id),
                FOREIGN KEY (conductor_id) REFERENCES conductors(id)
            );
            INSERT INTO journeys_new (id, trip_id, bus_id, route_id, status, started_at, completed_at)
            SELECT id, trip_id, bus_id, route_id, status, started_at, completed_at FROM journeys;
            DROP TABLE journeys;
            ALTER TABLE journeys_new RENAME TO journeys;
            COMMIT;
            """
        )
    except Exception:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def _apply_additive_migrations(conn: sqlite3.Connection) -> None:
    """Ensure existing databases receive new additive columns without altering existing records."""
    _ensure_column(conn, "conductors", "contact_mobile", "TEXT NOT NULL DEFAULT '9000008001'")
    _ensure_column(conn, "buses", "service_category", "TEXT NOT NULL DEFAULT 'Express'")
    _upgrade_journeys_table_if_needed(conn)
    _ensure_column(conn, "journeys", "driver_id", "INTEGER")
    _ensure_column(conn, "journeys", "conductor_id", "INTEGER")
    _ensure_column(conn, "journeys", "completed_by", "TEXT")
    _ensure_column(conn, "journeys", "archived_at", "TEXT")
    _ensure_column(conn, "journeys", "archived_by", "TEXT")
    _ensure_column(conn, "journeys", "restored_at", "TEXT")
    _ensure_column(conn, "journeys", "restored_by", "TEXT")
    _ensure_column(conn, "journeys", "legal_hold", "INTEGER NOT NULL DEFAULT 0")

    t_added = _ensure_column(conn, "tickets", "scheme_code", "TEXT NOT NULL DEFAULT 'NONE'")
    _ensure_column(conn, "tickets", "scheme_name", "TEXT NOT NULL DEFAULT 'Standard Fare'")
    _ensure_column(conn, "tickets", "normal_fare", "REAL NOT NULL DEFAULT 0")
    _ensure_column(conn, "tickets", "concession_amount", "REAL NOT NULL DEFAULT 0")
    _ensure_column(conn, "tickets", "final_payable_amount", "REAL NOT NULL DEFAULT 0")
    _ensure_column(conn, "tickets", "escort_applied", "INTEGER NOT NULL DEFAULT 0")
    if t_added:
        conn.execute(
            """
            UPDATE tickets
            SET normal_fare = total_fare,
                final_payable_amount = total_fare
            WHERE normal_fare = 0 AND total_fare > 0
            """
        )

    jp_added = _ensure_column(conn, "journey_passengers", "scheme_code", "TEXT NOT NULL DEFAULT 'NONE'")
    _ensure_column(conn, "journey_passengers", "scheme_name", "TEXT NOT NULL DEFAULT 'Standard Fare'")
    _ensure_column(conn, "journey_passengers", "normal_fare", "REAL NOT NULL DEFAULT 0")
    _ensure_column(conn, "journey_passengers", "concession_amount", "REAL NOT NULL DEFAULT 0")
    _ensure_column(conn, "journey_passengers", "final_payable_amount", "REAL NOT NULL DEFAULT 0")
    _ensure_column(conn, "journey_passengers", "escort_applied", "INTEGER NOT NULL DEFAULT 0")
    if jp_added:
        conn.execute(
            """
            UPDATE journey_passengers
            SET normal_fare = COALESCE((SELECT total_fare FROM tickets WHERE tickets.id = journey_passengers.ticket_id), 0),
                final_payable_amount = COALESCE((SELECT total_fare FROM tickets WHERE tickets.id = journey_passengers.ticket_id), 0)
            WHERE normal_fare = 0
            """
        )


def generate_next_reference_id(conn: sqlite3.Connection) -> str:
    """Generate the next sequential permanent passenger Reference ID like ST1001."""
    rows = conn.execute("SELECT reference_id FROM passengers").fetchall()
    max_num = 1000
    for row in rows:
        ref = row["reference_id"]
        if ref.startswith("ST") and ref[2:].isdigit():
            max_num = max(max_num, int(ref[2:]))
    return f"ST{max_num + 1}"


def generate_ticket_id(conn: sqlite3.Connection) -> str:
    """Generate a unique journey-specific Ticket ID distinct from passenger Reference IDs."""
    date_part = datetime.now().strftime("%Y%m%d")
    prefix = f"TKT-{date_part}-"
    rows = conn.execute(
        "SELECT ticket_id FROM tickets WHERE ticket_id LIKE ?", (f"{prefix}%",)
    ).fetchall()
    max_seq = 0
    for row in rows:
        parts = row["ticket_id"].split("-")
        if len(parts) == 3 and parts[2].isdigit():
            max_seq = max(max_seq, int(parts[2]))
    return f"{prefix}{max_seq + 1:04d}"


def generate_trip_id(conn: sqlite3.Connection, bus_number: str) -> str:
    """Generate a unique trip ID for a journey (e.g., TRP-1042-001)."""
    clean_suffix = "".join(ch for ch in bus_number.split("-")[-1] if ch.isalnum()) or "BUS"
    prefix = f"TRP-{clean_suffix}-"
    rows = conn.execute(
        "SELECT trip_id FROM journeys WHERE trip_id LIKE ?", (f"{prefix}%",)
    ).fetchall()
    max_seq = 0
    for row in rows:
        parts = row["trip_id"].split("-")
        if len(parts) == 3 and parts[2].isdigit():
            max_seq = max(max_seq, int(parts[2]))
    return f"{prefix}{max_seq + 1:03d}"


def seed_demo_data(conn: sqlite3.Connection) -> None:
    """Populate fictional demo records on first run for college prototype demonstration."""
    admin_count = conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
    if admin_count == 0:
        conn.execute(
            """
            INSERT INTO admins (username, password_hash, full_name, role, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "admin",
                generate_password_hash("SmartTransit@2026"),
                "Demo Safety Coordinator",
                "Emergency Control Officer (Demo)",
                _now_str(-300),
            ),
        )

    conductor_count = conn.execute("SELECT COUNT(*) FROM conductors").fetchone()[0]
    if conductor_count == 0:
        conn.execute(
            """
            INSERT INTO conductors (username, password_hash, full_name, assigned_bus, contact_mobile, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "conductor",
                generate_password_hash("Conductor@2026"),
                "Demo Bus Conductor",
                "ST-DEMO-1042",
                "9000008001",
                _now_str(-300),
            ),
        )

    driver_count = conn.execute("SELECT COUNT(*) FROM drivers").fetchone()[0]
    if driver_count == 0:
        demo_drivers = [
            ("DRV-101", "Mahesh Babu (Demo)", "AP-DL-DEMO-101", "9000007001", "ST-DEMO-1042"),
            ("DRV-102", "Suresh Reddy (Demo)", "AP-DL-DEMO-102", "9000007002", "ST-DEMO-2088"),
            ("DRV-103", "Venkat Rao (Demo)", "AP-DL-DEMO-103", "9000007003", "ST-DEMO-3315"),
        ]
        for dcode, dname, dlic, dmob, dbus in demo_drivers:
            conn.execute(
                """
                INSERT INTO drivers (driver_code, full_name, license_ref, contact_mobile, assigned_bus, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'Active', ?)
                """,
                (dcode, dname, dlic, dmob, dbus, _now_str(-300)),
            )

    passenger_count = conn.execute("SELECT COUNT(*) FROM passengers").fetchone()[0]
    if passenger_count > 0:
        return

    # Fictional demo passengers with purely synthetic 900000xxxx numbers
    demo_passengers = [
        (
            "ST1001",
            "Ananya Rao",
            22,
            "9000001001",
            "Srinivas Rao",
            "9000002001",
            "Father",
            "Lakshmi Rao",
            "9000003001",
            "Mother",
            -240,
        ),
        (
            "ST1002",
            "Karthik Varma",
            28,
            "9000001002",
            "Prakash Varma",
            "9000002002",
            "Brother",
            "Meena Varma",
            "9000003002",
            "Spouse",
            -210,
        ),
        (
            "ST1003",
            "Divya Nair",
            34,
            "9000001003",
            "Ramesh Nair",
            "9000002003",
            "Spouse",
            "Geetha Nair",
            "9000003003",
            "Mother",
            -180,
        ),
        (
            "ST1004",
            "Rohan Kulkarni",
            45,
            "9000001004",
            "Sneha Kulkarni",
            "9000002004",
            "Spouse",
            "Aditya Kulkarni",
            "9000003004",
            "Son",
            -150,
        ),
        (
            "ST1005",
            "Priya Menon",
            19,
            "9000001005",
            "Harish Menon",
            "9000002005",
            "Father",
            "Kavitha Menon",
            "9000003005",
            "Mother",
            -120,
        ),
    ]

    passenger_ids = {}
    for (
        ref_id,
        full_name,
        age,
        mobile,
        ec1_name,
        ec1_mobile,
        ec1_rel,
        ec2_name,
        ec2_mobile,
        ec2_rel,
        offset,
    ) in demo_passengers:
        ts = _now_str(offset)
        cur = conn.execute(
            """
            INSERT INTO passengers (reference_id, full_name, age, mobile_number, consent_accepted, consent_timestamp, created_at)
            VALUES (?, ?, ?, ?, 1, ?, ?)
            """,
            (ref_id, full_name, age, mobile, ts, ts),
        )
        pid = cur.lastrowid
        passenger_ids[ref_id] = pid
        conn.execute(
            """
            INSERT INTO emergency_contacts (passenger_id, priority, contact_name, contact_mobile, relationship, created_at)
            VALUES (?, 1, ?, ?, ?, ?), (?, 2, ?, ?, ?, ?)
            """,
            (pid, ec1_name, ec1_mobile, ec1_rel, ts, pid, ec2_name, ec2_mobile, ec2_rel, ts),
        )

    # Fictional demo buses
    demo_buses = [
        ("ST-DEMO-1042", "Express AC", "Express AC", 45, "Active"),
        ("ST-DEMO-2088", "Metro Deluxe", "Metro Deluxe", 50, "Active"),
        ("ST-DEMO-3315", "Intercity Express", "Express", 48, "Active"),
        ("ST-DEMO-4109", "Campus Shuttle", "City Ordinary", 36, "Active"),
    ]
    bus_ids = {}
    for bus_num, btype, scat, cap, status in demo_buses:
        cur = conn.execute(
            "INSERT INTO buses (bus_number, bus_type, service_category, capacity, status) VALUES (?, ?, ?, ?, ?)",
            (bus_num, btype, scat, cap, status),
        )
        bus_ids[bus_num] = cur.lastrowid

    # Fictional demo routes with stops and editable fare rules
    demo_routes = [
        (
            "R101",
            "Vijayawada - Guntur Express",
            "Vijayawada Central",
            "Guntur Terminal",
            ["Vijayawada Central", "Tadepalli", "Mangalagiri", "Namburu", "Guntur Terminal"],
            20.0,
            10.0,
            38.0,
        ),
        (
            "R102",
            "Visakhapatnam - Vizianagaram Link",
            "Vizag RTC Complex",
            "Vizianagaram Stand",
            ["Vizag RTC Complex", "Madhurawada", "Tagarapuvalasa", "Bhogapuram", "Vizianagaram Stand"],
            25.0,
            12.0,
            56.0,
        ),
        (
            "R103",
            "Tirupati - Chittoor Corridor",
            "Tirupati Bus Hub",
            "Chittoor Plaza",
            ["Tirupati Bus Hub", "Chandragiri", "Pakala", "Puthalapattu", "Chittoor Plaza"],
            20.0,
            15.0,
            68.0,
        ),
        (
            "R104",
            "Kurnool - Nandyal Express",
            "Kurnool City Terminal",
            "Nandyal Depot",
            ["Kurnool City Terminal", "Orvakal", "Panyam", "Nandyal Depot"],
            25.0,
            15.0,
            72.0,
        ),
    ]
    route_ids = {}
    for code, name, origin, dest, stops, base_fare, per_stop, dist in demo_routes:
        cur = conn.execute(
            """
            INSERT INTO routes (route_code, route_name, origin, destination, stops_json, base_fare, per_stop_fare, distance_km, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (code, name, origin, dest, json.dumps(stops), base_fare, per_stop, dist, _now_str(-200)),
        )
        route_ids[code] = cur.lastrowid

    # Seed two active demo journeys with linked tickets and passengers
    j1_cur = conn.execute(
        """
        INSERT INTO journeys (trip_id, bus_id, route_id, status, started_at)
        VALUES (?, ?, ?, 'Active', ?)
        """,
        ("TRP-1042-001", bus_ids["ST-DEMO-1042"], route_ids["R101"], _now_str(-90)),
    )
    j1_id = j1_cur.lastrowid

    j2_cur = conn.execute(
        """
        INSERT INTO journeys (trip_id, bus_id, route_id, status, started_at)
        VALUES (?, ?, ?, 'Active', ?)
        """,
        ("TRP-2088-001", bus_ids["ST-DEMO-2088"], route_ids["R102"], _now_str(-60)),
    )
    j2_id = j2_cur.lastrowid

    demo_tickets = []
    if os.environ.get("SMARTTRANSIT_SEED_DEMO") == "1":
        today_part = datetime.now().strftime("%Y%m%d")
        demo_tickets = [
        (
            f"TKT-{today_part}-0001",
            j1_id,
            passenger_ids["ST1001"],
            "ST1001",
            "ST-DEMO-1042",
            "Vijayawada - Guntur Express",
            "Vijayawada Central",
            "Guntur Terminal",
            1,
            60.0,
            60.0,
            -85,
            "Onboard",
            None,
        ),
        (
            f"TKT-{today_part}-0002",
            j1_id,
            passenger_ids["ST1002"],
            "ST1002",
            "ST-DEMO-1042",
            "Vijayawada - Guntur Express",
            "Tadepalli",
            "Guntur Terminal",
            2,
            50.0,
            100.0,
            -75,
            "Onboard",
            None,
        ),
        (
            f"TKT-{today_part}-0003",
            j1_id,
            passenger_ids["ST1003"],
            "ST1003",
            "ST-DEMO-1042",
            "Vijayawada - Guntur Express",
            "Vijayawada Central",
            "Mangalagiri",
            1,
            40.0,
            40.0,
            -70,
            "Alighted",
            -30,
        ),
        (
            f"TKT-{today_part}-0004",
            j2_id,
            passenger_ids["ST1004"],
            "ST1004",
            "ST-DEMO-2088",
            "Visakhapatnam - Vizianagaram Link",
            "Vizag RTC Complex",
            "Vizianagaram Stand",
            1,
            73.0,
            73.0,
            -50,
            "Onboard",
            None,
        ),
    ]

    for (
        tkt_id,
        jid,
        pid,
        ref_id,
        bus_num,
        rname,
        bpoint,
        dest,
        pcount,
        ufare,
        tfare,
        t_offset,
        alight_status,
        alight_offset,
    ) in demo_tickets:
        issued_at = _now_str(t_offset)
        tcur = conn.execute(
            """
            INSERT INTO tickets (
                ticket_id, journey_id, passenger_id, reference_id, bus_number,
                route_name, boarding_point, destination, passenger_count, unit_fare, total_fare,
                scheme_code, scheme_name, normal_fare, concession_amount, final_payable_amount, escort_applied,
                issued_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'NONE', 'Standard Fare', ?, 0, ?, 0, ?)
            """,
            (tkt_id, jid, pid, ref_id, bus_num, rname, bpoint, dest, pcount, ufare, tfare, tfare, tfare, issued_at),
        )
        t_row_id = tcur.lastrowid
        alighted_at = _now_str(alight_offset) if alight_offset is not None else None
        conn.execute(
            """
            INSERT INTO journey_passengers (
                journey_id, ticket_id, passenger_id, boarding_point, destination,
                passenger_count, boarding_confirmed, boarding_time, alighting_status, alighting_time,
                scheme_code, scheme_name, normal_fare, concession_amount, final_payable_amount, escort_applied
            )
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, 'NONE', 'Standard Fare', ?, 0, ?, 0)
            """,
            (jid, t_row_id, pid, bpoint, dest, pcount, issued_at, alight_status, alighted_at, tfare, tfare),
        )

    # Seed one simulated notification log entry for demo visibility
    conn.execute(
        """
        INSERT INTO notification_logs (
            journey_id, passenger_id, reference_id, trip_id, contact_name,
            contact_mobile, alert_type, message, status, is_simulated, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (
            j1_id,
            passenger_ids["ST1001"],
            "ST1001",
            "TRP-1042-001",
            "Srinivas Rao",
            "9000002001",
            "Route Delay Check (Demo)",
            "[DEMO SIMULATION] Advisory notice for passenger ST1001 on Bus ST-DEMO-1042 (Trip TRP-1042-001).",
            "Simulated Sent",
            _now_str(-20),
            _now_str(-20),
        ),
    )


def seed_schemes_data(conn: sqlite3.Connection) -> None:
    """Idempotently seed APSRTC-inspired demo travel schemes, service categories, and demo enrollments."""
    # Ensure existing seeded buses carry accurate service_category tags without modifying IDs
    category_map = {
        "ST-DEMO-1042": "Express AC",
        "ST-DEMO-2088": "Metro Deluxe",
        "ST-DEMO-3315": "Express",
        "ST-DEMO-4109": "City Ordinary",
    }
    for bus_num, scat in category_map.items():
        conn.execute(
            "UPDATE buses SET service_category = ? WHERE bus_number = ? AND (service_category IS NULL OR service_category = '' OR service_category = 'Express')",
            (scat, bus_num),
        )

    # Add optional demo buses for remaining APSRTC eligible services if not present
    extra_buses = [
        ("ST-DEMO-5101", "Pallevelugu", "Pallevelugu", 45, "Active"),
        ("ST-DEMO-5202", "Ultra Pallevelugu", "Ultra Pallevelugu", 45, "Active"),
        ("ST-DEMO-5303", "Metro Express", "Metro Express", 48, "Active"),
    ]
    for bus_num, btype, scat, cap, status in extra_buses:
        exists = conn.execute("SELECT id FROM buses WHERE bus_number = ?", (bus_num,)).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO buses (bus_number, bus_type, service_category, capacity, status) VALUES (?, ?, ?, ?, ?)",
                (bus_num, btype, scat, cap, status),
            )

    schemes_count = conn.execute("SELECT COUNT(*) FROM travel_schemes").fetchone()[0]
    if schemes_count == 0:
        ts = _now_str(-200)
        schemes_seed = [
            (
                "STREE_SHAKTI",
                "Stree Shakti Scheme",
                "Zero-fare travel for AP-domiciled girls, women, and transgender passengers on eligible non-AC APSRTC services after valid identity proof demo verification.",
                ["Pallevelugu", "Ultra Pallevelugu", "City Ordinary", "Metro Express", "Express"],
                100.0,
                0.0,
                {
                    "eligible_groups": ["AP-Domiciled Woman", "AP-Domiciled Girl", "AP-Domiciled Transgender"],
                    "requires_identity_verification": True,
                    "requires_ap_domicile": True,
                    "excluded_services": ["Express AC", "Metro Deluxe", "Super Luxury", "Indra AC", "Night Rider"],
                    "auto_approve_by_gender": False,
                    "verification_label": "Demo Verification Only (No Official APSRTC API)",
                },
            ),
            (
                "DIVYANGA_SHAKTI",
                "Divyanga Shakti Scheme",
                "Concession & zero-fare travel for eligible persons with disabilities holding a valid APSRTC Digital PwD Bus Pass or approved physical pass with SADAREM ID verification.",
                ["Pallevelugu", "Ultra Pallevelugu", "City Ordinary", "Metro Express", "Express"],
                100.0,
                50.0,
                {
                    "eligible_groups": [
                        "PwD - Visual (Category A)",
                        "PwD - Locomotor (Category B)",
                        "PwD - Hearing (Category C)",
                        "PwD - Intellectual / Multiple (Category D)",
                    ],
                    "requires_sadarem_id": True,
                    "requires_pass_validity": True,
                    "accepted_passes": ["APSRTC Digital PwD Bus Pass", "Approved Physical PwD Pass"],
                    "supports_escort": True,
                    "category_specific_rules": True,
                    "auto_approve_by_percentage": False,
                    "verification_label": "Demo Verification Only (No Official APSRTC / SADAREM API)",
                },
            ),
            (
                "SENIOR_CITIZEN",
                "Senior Citizen Concession",
                "25% fare concession for verified passengers aged 60 years and above across eligible APSRTC services (not a free travel scheme unless explicitly configured).",
                ["Pallevelugu", "Ultra Pallevelugu", "City Ordinary", "Metro Express", "Express", "Metro Deluxe", "Express AC"],
                25.0,
                25.0,
                {
                    "min_age": 60,
                    "requires_age_proof_verification": True,
                    "free_travel_allowed": False,
                    "auto_approve_by_age": False,
                    "verification_label": "Demo Verification Only (No Official APSRTC API)",
                },
            ),
        ]
        for code, name, desc, services, def_pct, other_pct, rules in schemes_seed:
            conn.execute(
                """
                INSERT INTO travel_schemes (
                    scheme_code, scheme_name, description, eligible_services_json,
                    default_concession_pct, other_services_concession_pct, eligibility_rules_json,
                    is_active, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (code, name, desc, json.dumps(services), def_pct, other_pct, json.dumps(rules), ts),
            )

    benefit_count = conn.execute("SELECT COUNT(*) FROM passenger_scheme_benefits").fetchone()[0]
    if benefit_count == 0:
        ts = _now_str(-150)
        demo_benefits = [
            (
                "ST1001",
                "STREE_SHAKTI",
                "AP-Domiciled Woman",
                "AP Domicile Residence Proof (Demo)",
                "DEMO-SS-1001",
                None,
                "2028-12-31",
                0.0,
                0,
                "Demo Verified",
                "admin",
                ts,
                "Demo verified Stree Shakti eligibility for ST1001.",
            ),
            (
                "ST1003",
                "DIVYANGA_SHAKTI",
                "PwD - Visual (Category A)",
                "APSRTC Digital PwD Bus Pass",
                "APSRTC-PWD-DEMO-3001",
                "SADAREM-DEMO-3001",
                "2027-12-31",
                50.0,
                1,
                "Demo Verified",
                "admin",
                ts,
                "Category A PwD pass: 100% on eligible services, 50% on other services, escort permitted.",
            ),
            (
                "ST1002",
                "DIVYANGA_SHAKTI",
                "PwD - Locomotor (Category B)",
                "Approved Physical PwD Pass",
                "APSRTC-PWD-DEMO-2002",
                "SADAREM-DEMO-2002",
                "2027-06-30",
                25.0,
                0,
                "Demo Verified",
                "admin",
                ts,
                "Category B PwD pass: 100% on eligible services, 25% on other services, no escort.",
            ),
        ]
        for (
            ref_id,
            scode,
            cat,
            proof_type,
            pass_ref,
            sadarem_id,
            valid_until,
            other_pct,
            escort,
            vstatus,
            vby,
            vat,
            notes,
        ) in demo_benefits:
            prow = conn.execute(
                "SELECT id FROM passengers WHERE reference_id = ?", (ref_id,)
            ).fetchone()
            if prow:
                conn.execute(
                    """
                    INSERT INTO passenger_scheme_benefits (
                        passenger_id, reference_id, scheme_code, beneficiary_category,
                        id_proof_type, pass_reference, sadarem_id, pass_valid_until,
                        other_service_concession_pct, escort_eligible, verification_status,
                        verified_by, verified_at, notes, is_demo_verification, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        prow["id"],
                        ref_id,
                        scode,
                        cat,
                        proof_type,
                        pass_ref,
                        sadarem_id,
                        valid_until,
                        other_pct,
                        escort,
                        vstatus,
                        vby,
                        vat,
                        notes,
                        ts,
                        ts,
                    ),
                )


def seed_centralized_defaults(conn: sqlite3.Connection) -> None:
    """Idempotently populate drivers, journey staff links, retention defaults, and sample incident."""
    ts = _now_str(-180)
    if conn.execute("SELECT COUNT(*) FROM drivers").fetchone()[0] == 0:
        demo_drivers = [
            ("DRV-101", "Mahesh Babu (Demo)", "AP-DL-DEMO-101", "9000007001", "ST-DEMO-1042"),
            ("DRV-102", "Suresh Reddy (Demo)", "AP-DL-DEMO-102", "9000007002", "ST-DEMO-2088"),
            ("DRV-103", "Venkat Rao (Demo)", "AP-DL-DEMO-103", "9000007003", "ST-DEMO-3315"),
        ]
        for dcode, dname, dlic, dmob, dbus in demo_drivers:
            conn.execute(
                """
                INSERT INTO drivers (driver_code, full_name, license_ref, contact_mobile, assigned_bus, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'Active', ?)
                """,
                (dcode, dname, dlic, dmob, dbus, ts),
            )

    # Link any unlinked journeys to matching driver & default conductor without overwriting existing assignments
    default_conductor = conn.execute("SELECT id FROM conductors ORDER BY id ASC LIMIT 1").fetchone()
    if default_conductor:
        conn.execute(
            "UPDATE journeys SET conductor_id = ? WHERE conductor_id IS NULL",
            (default_conductor["id"],),
        )
    drivers = conn.execute("SELECT id, assigned_bus FROM drivers ORDER BY id ASC").fetchall()
    if drivers:
        bus_to_driver = {d["assigned_bus"]: d["id"] for d in drivers}
        fallback_driver_id = drivers[0]["id"]
        unlinked = conn.execute(
            """
            SELECT j.id, b.bus_number
            FROM journeys j
            JOIN buses b ON j.bus_id = b.id
            WHERE j.driver_id IS NULL
            """
        ).fetchall()
        for j in unlinked:
            did = bus_to_driver.get(j["bus_number"], fallback_driver_id)
            conn.execute("UPDATE journeys SET driver_id = ? WHERE id = ?", (did, j["id"]))

    default_settings = {
        "completed_retention_days": "90",
        "archived_retention_days": "365",
        "auto_backup_enabled": "1",
        "auto_backup_interval_minutes": "60",
        "last_auto_backup_at": "",
    }
    for key, val in default_settings.items():
        conn.execute(
            """
            INSERT OR IGNORE INTO system_settings (setting_key, setting_value, updated_by, updated_at)
            VALUES (?, ?, 'system', ?)
            """,
            (key, val, ts),
        )

    if conn.execute("SELECT COUNT(*) FROM emergency_incidents").fetchone()[0] == 0:
        j1 = conn.execute(
            """
            SELECT j.id, j.trip_id, b.id AS bus_id, b.bus_number
            FROM journeys j
            JOIN buses b ON j.bus_id = b.id
            ORDER BY j.id ASC LIMIT 1
            """
        ).fetchone()
        if j1:
            conn.execute(
                """
                INSERT INTO emergency_incidents (
                    incident_code, journey_id, bus_id, trip_id, bus_number,
                    incident_type, severity, description, status, legal_hold,
                    reported_by, created_at, updated_at, resolved_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Resolved', 0, 'admin', ?, ?, ?)
                """,
                (
                    "INC-DEMO-001",
                    j1["id"],
                    j1["bus_id"],
                    j1["trip_id"],
                    j1["bus_number"],
                    "Minor Delay Advisory (Demo)",
                    "Low",
                    "Seeded demo incident for Emergency Control Room verification (resolved, no legal hold).",
                    _now_str(-45),
                    _now_str(-30),
                    _now_str(-30),
                ),
            )


def log_system_audit(
    conn: sqlite3.Connection,
    actor_username: str,
    actor_role: str,
    category: str,
    action_type: str,
    target_entity: str,
    details: Any = None,
) -> None:
    """Record an immutable audit entry for backup, recovery, journey lifecycle, retention, or incidents."""
    detail_str = (
        json.dumps(details)
        if isinstance(details, (dict, list))
        else (str(details) if details is not None else "")
    )
    conn.execute(
        """
        INSERT INTO system_audit_logs (
            actor_username, actor_role, category, action_type, target_entity, details, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (actor_username, actor_role, category, action_type, target_entity, detail_str[:500], _now_str()),
    )


def _collect_record_counts(conn: sqlite3.Connection) -> Dict[str, int]:
    tables = [
        "passengers",
        "emergency_contacts",
        "journeys",
        "tickets",
        "journey_passengers",
        "admins",
        "conductors",
        "drivers",
        "emergency_incidents",
        "notification_logs",
    ]
    counts: Dict[str, int] = {}
    for t in tables:
        try:
            counts[t] = int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
        except sqlite3.Error:
            counts[t] = 0
    return counts


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_database_backup(
    db_path: Optional[str] = None,
    backup_type: str = "Manual",
    created_by: str = "admin",
    notes: str = "",
) -> Dict[str, Any]:
    """
    Create a verified SQLite online backup, verify integrity_check, compute SHA-256,
    and log metadata only after the backup completes successfully.
    """
    resolved_db = get_db_path(db_path)
    backup_dir = get_backup_dir(db_path)
    os.makedirs(backup_dir, exist_ok=True)

    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
    safe_type = backup_type.lower().replace(" ", "_").replace("-", "_")
    filename = f"smarttransit_{safe_type}_{ts_tag}.db"
    backup_path = os.path.join(backup_dir, filename)
    ts_str = _now_str()

    src_conn: Optional[sqlite3.Connection] = None
    dst_conn: Optional[sqlite3.Connection] = None
    verify_conn: Optional[sqlite3.Connection] = None
    try:
        src_conn = get_connection(resolved_db)
        dst_conn = sqlite3.connect(backup_path, timeout=15.0)
        src_conn.backup(dst_conn)
        dst_conn.commit()
        dst_conn.close()
        dst_conn = None

        verify_conn = sqlite3.connect(backup_path, timeout=15.0)
        verify_conn.row_factory = sqlite3.Row
        integrity = verify_conn.execute("PRAGMA integrity_check;").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Backup integrity check failed: {integrity}")
        counts = _collect_record_counts(verify_conn)
        verify_conn.close()
        verify_conn = None

        size_bytes = os.path.getsize(backup_path)
        checksum = _file_sha256(backup_path)

        cur = src_conn.execute(
            """
            INSERT INTO backup_logs (
                filename, file_path, backup_type, status, size_bytes, sha256_checksum,
                record_counts_json, storage_location, created_by, notes, created_at
            )
            VALUES (?, ?, ?, 'Completed', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                filename,
                backup_path,
                backup_type,
                size_bytes,
                checksum,
                json.dumps(counts),
                backup_dir,
                created_by,
                notes or f"{backup_type} SQLite online backup verified (integrity_check=ok)",
                ts_str,
            ),
        )
        backup_id = cur.lastrowid
        if backup_type == "Scheduled":
            src_conn.execute(
                """
                INSERT OR REPLACE INTO system_settings (setting_key, setting_value, updated_by, updated_at)
                VALUES ('last_auto_backup_at', ?, ?, ?)
                """,
                (ts_str, created_by, ts_str),
            )
        log_system_audit(
            src_conn,
            actor_username=created_by,
            actor_role="admin" if created_by != "scheduler" else "system",
            category="BACKUP",
            action_type="BACKUP_CREATED",
            target_entity=filename,
            details={"backup_type": backup_type, "size_bytes": size_bytes, "counts": counts},
        )
        src_conn.commit()
        return {
            "id": backup_id,
            "filename": filename,
            "file_path": backup_path,
            "backup_type": backup_type,
            "status": "Completed",
            "size_bytes": size_bytes,
            "sha256_checksum": checksum,
            "record_counts": counts,
            "storage_location": backup_dir,
            "created_by": created_by,
            "created_at": ts_str,
        }
    except Exception as exc:
        if os.path.exists(backup_path):
            try:
                os.remove(backup_path)
            except OSError:
                pass
        try:
            err_conn = get_connection(resolved_db)
            err_conn.execute(
                """
                INSERT INTO backup_logs (
                    filename, file_path, backup_type, status, size_bytes,
                    record_counts_json, storage_location, created_by, notes, created_at
                )
                VALUES (?, ?, ?, 'Failed', 0, '{}', ?, ?, ?, ?)
                """,
                (filename, backup_path, backup_type, backup_dir, created_by, str(exc)[:300], ts_str),
            )
            log_system_audit(
                err_conn,
                actor_username=created_by,
                actor_role="admin",
                category="BACKUP",
                action_type="BACKUP_FAILED",
                target_entity=filename,
                details={"error": str(exc)[:300]},
            )
            err_conn.commit()
            err_conn.close()
        except sqlite3.Error:
            pass
        raise
    finally:
        for c in (verify_conn, dst_conn, src_conn):
            if c is not None:
                try:
                    c.close()
                except sqlite3.Error:
                    pass


def restore_database_backup(
    db_path: Optional[str],
    backup_id: int,
    actor_username: str,
    restore_mode: str = "merge",
    confirm_overwrite: bool = False,
) -> Dict[str, Any]:
    """
    Safely restore from a verified backup.
    1. Always creates a Pre-Restore Safety backup of the current DB first.
    2. Default 'merge' mode restores missing records without overwriting existing records.
    3. 'snapshot' mode requires explicit confirm_overwrite=True and preserves the safety backup.
    """
    if restore_mode not in {"merge", "snapshot"}:
        raise ValueError("Invalid restore_mode. Expected 'merge' or 'snapshot'.")
    if restore_mode == "snapshot" and not confirm_overwrite:
        raise ValueError("Snapshot restore requires explicit overwrite confirmation.")

    resolved_db = get_db_path(db_path)
    conn = get_connection(resolved_db)
    try:
        target = conn.execute(
            "SELECT * FROM backup_logs WHERE id = ? AND status = 'Completed'", (backup_id,)
        ).fetchone()
    finally:
        conn.close()

    if not target:
        raise FileNotFoundError("Backup record not found or not completed.")

    target_path = target["file_path"]
    if not os.path.exists(target_path):
        raise FileNotFoundError(f"Backup file is missing on disk: {target['filename']}")

    # Verify backup file integrity before creating safety backup or restoring
    check_conn = sqlite3.connect(target_path, timeout=15.0)
    try:
        integrity = check_conn.execute("PRAGMA integrity_check;").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Target backup failed integrity check: {integrity}")
    finally:
        check_conn.close()

    # Step 1: Protect current DB with a mandatory Pre-Restore Safety backup
    safety_backup = create_database_backup(
        db_path=db_path,
        backup_type="Pre-Restore Safety",
        created_by=actor_username,
        notes=f"Automatic safety backup before {restore_mode} restore from {target['filename']}",
    )

    if restore_mode == "snapshot":
        src_bkp = sqlite3.connect(target_path, timeout=15.0)
        dst_live = get_connection(resolved_db)
        try:
            src_bkp.backup(dst_live)
            dst_live.commit()
        finally:
            src_bkp.close()
            dst_live.close()

        # Re-apply migrations & preserve the safety backup metadata in the restored DB
        live_conn = get_connection(resolved_db)
        try:
            create_tables(live_conn)
            live_conn.execute(
                """
                INSERT INTO backup_logs (
                    filename, file_path, backup_type, status, size_bytes, sha256_checksum,
                    record_counts_json, storage_location, created_by, notes, created_at
                )
                VALUES (?, ?, ?, 'Completed', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    safety_backup["filename"],
                    safety_backup["file_path"],
                    safety_backup["backup_type"],
                    safety_backup["size_bytes"],
                    safety_backup["sha256_checksum"],
                    json.dumps(safety_backup["record_counts"]),
                    safety_backup["storage_location"],
                    actor_username,
                    f"Pre-Restore Safety backup preserved during snapshot restore from {target['filename']}",
                    safety_backup["created_at"],
                ),
            )
            log_system_audit(
                live_conn,
                actor_username=actor_username,
                actor_role="admin",
                category="RECOVERY",
                action_type="DATABASE_SNAPSHOT_RESTORE",
                target_entity=target["filename"],
                details={"safety_backup": safety_backup["filename"]},
            )
            live_conn.commit()
        finally:
            live_conn.close()

        return {
            "restore_mode": "snapshot",
            "restored_from": target["filename"],
            "safety_backup": safety_backup["filename"],
            "inserted_counts": safety_backup["record_counts"],
            "message": (
                f"Snapshot restored from {target['filename']}. "
                f"Previous database was protected in safety backup {safety_backup['filename']}."
            ),
        }

    # Safe Non-Overwriting Merge Restore: insert missing records without overwriting existing rows
    live_conn = get_connection(resolved_db)
    bkp_conn = sqlite3.connect(target_path, timeout=15.0)
    bkp_conn.row_factory = sqlite3.Row
    inserted_counts: Dict[str, int] = {}
    skipped_existing_counts: Dict[str, int] = {}

    merge_tables = [
        "admins",
        "conductors",
        "drivers",
        "passengers",
        "emergency_contacts",
        "buses",
        "routes",
        "travel_schemes",
        "journeys",
        "tickets",
        "journey_passengers",
        "notification_logs",
        "emergency_incidents",
        "system_settings",
    ]
    try:
        live_conn.execute("BEGIN IMMEDIATE;")
        for tbl in merge_tables:
            bkp_exists = bkp_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone()
            if not bkp_exists:
                continue
            live_cols = [r["name"] for r in live_conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            bkp_cols = [r["name"] for r in bkp_conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            common_cols = [c for c in live_cols if c in bkp_cols]
            if not common_cols:
                continue
            col_list = ", ".join(common_cols)
            placeholders = ", ".join(["?"] * len(common_cols))
            rows = bkp_conn.execute(f"SELECT {col_list} FROM {tbl}").fetchall()
            ins = 0
            skip = 0
            for r in rows:
                cur = live_conn.execute(
                    f"INSERT OR IGNORE INTO {tbl} ({col_list}) VALUES ({placeholders})",
                    tuple(r[c] for c in common_cols),
                )
                if cur.rowcount > 0:
                    ins += 1
                else:
                    skip += 1
            inserted_counts[tbl] = ins
            skipped_existing_counts[tbl] = skip

        log_system_audit(
            live_conn,
            actor_username=actor_username,
            actor_role="admin",
            category="RECOVERY",
            action_type="DATABASE_SAFE_MERGE_RESTORE",
            target_entity=target["filename"],
            details={
                "safety_backup": safety_backup["filename"],
                "inserted": inserted_counts,
                "preserved_existing": skipped_existing_counts,
            },
        )
        live_conn.commit()
    except Exception:
        live_conn.rollback()
        raise
    finally:
        bkp_conn.close()
        live_conn.close()

    total_inserted = sum(inserted_counts.values())
    return {
        "restore_mode": "merge",
        "restored_from": target["filename"],
        "safety_backup": safety_backup["filename"],
        "inserted_counts": inserted_counts,
        "preserved_existing_counts": skipped_existing_counts,
        "message": (
            f"Safe merge recovery completed from {target['filename']}: "
            f"{total_inserted} missing record(s) restored; all existing records preserved without overwrite. "
            f"Safety backup: {safety_backup['filename']}."
        ),
    }


def check_db_health(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Return authoritative database connection, integrity, and synchronization health."""
    resolved_db = get_db_path(db_path)
    started = datetime.now()
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = get_connection(resolved_db)
        conn.execute("SELECT 1").fetchone()
        fk_enabled = bool(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        pending_sync = conn.execute(
            "SELECT COUNT(*) FROM sync_queue WHERE status = 'Pending'"
        ).fetchone()[0]
        latency_ms = round((datetime.now() - started).total_seconds() * 1000, 2)
        return {
            "status": "Connected",
            "healthy": True,
            "engine": "SQLite (Centralized Local Authoritative DB)",
            "journal_mode": str(journal_mode).upper(),
            "foreign_keys": fk_enabled,
            "database_path": resolved_db,
            "backup_directory": get_backup_dir(db_path),
            "pending_sync_count": pending_sync,
            "latency_ms": latency_ms,
            "production_note": (
                "Single-file SQLite WAL active for prototype. For multi-user cloud hosting (e.g. Render), "
                "attach a Persistent Disk (SMARTTRANSIT_DB & SMARTTRANSIT_BACKUP_DIR) or migrate to PostgreSQL."
            ),
        }
    except (sqlite3.Error, OSError, ValueError) as exc:
        return {
            "status": "Connection Error",
            "healthy": False,
            "engine": "SQLite",
            "database_path": resolved_db,
            "error": str(exc),
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


def init_db(db_path: Optional[str] = None) -> str:
    """Initialize SQLite schema and seed demo records if needed."""
    resolved = get_db_path(db_path)
    parent = os.path.dirname(os.path.abspath(resolved))
    if parent:
        os.makedirs(parent, exist_ok=True)
    os.makedirs(get_backup_dir(resolved), exist_ok=True)
    conn = get_connection(resolved)
    try:
        create_tables(conn)
        seed_demo_data(conn)
        seed_schemes_data(conn)
        seed_centralized_defaults(conn)
        conn.commit()
    finally:
        conn.close()
    return resolved
