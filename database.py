"""
Database configuration, schema initialization, and fictional demo seed data
for SmartTransit - Passenger Safety and Emergency Management System.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from werkzeug.security import generate_password_hash

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smarttransit.db")


def get_db_path(db_path: Optional[str] = None) -> str:
    """Resolve the SQLite database path from argument, environment, or default."""
    return db_path or os.environ.get("SMARTTRANSIT_DB") or DEFAULT_DB_PATH


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a SQLite connection with row factory and foreign keys enabled."""
    conn = sqlite3.connect(get_db_path(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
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
            status TEXT NOT NULL DEFAULT 'Active' CHECK(status IN ('Active', 'Completed')),
            started_at TEXT NOT NULL,
            completed_at TEXT,
            FOREIGN KEY (bus_id) REFERENCES buses(id),
            FOREIGN KEY (route_id) REFERENCES routes(id)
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
            INSERT INTO conductors (username, password_hash, full_name, assigned_bus, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "conductor",
                generate_password_hash("Conductor@2026"),
                "Demo Bus Conductor",
                "ST-DEMO-1042",
                _now_str(-300),
            ),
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
        ("ST-DEMO-1042", "Express AC", 45, "Active"),
        ("ST-DEMO-2088", "Metro Deluxe", 50, "Active"),
        ("ST-DEMO-3315", "Intercity Express", 48, "Active"),
        ("ST-DEMO-4109", "Campus Shuttle", 36, "Active"),
    ]
    bus_ids = {}
    for bus_num, btype, cap, status in demo_buses:
        cur = conn.execute(
            "INSERT INTO buses (bus_number, bus_type, capacity, status) VALUES (?, ?, ?, ?)",
            (bus_num, btype, cap, status),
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
                route_name, boarding_point, destination, passenger_count, unit_fare, total_fare, issued_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (tkt_id, jid, pid, ref_id, bus_num, rname, bpoint, dest, pcount, ufare, tfare, issued_at),
        )
        t_row_id = tcur.lastrowid
        alighted_at = _now_str(alight_offset) if alight_offset is not None else None
        conn.execute(
            """
            INSERT INTO journey_passengers (
                journey_id, ticket_id, passenger_id, boarding_point, destination,
                passenger_count, boarding_confirmed, boarding_time, alighting_status, alighting_time
            )
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (jid, t_row_id, pid, bpoint, dest, pcount, issued_at, alight_status, alighted_at),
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


def init_db(db_path: Optional[str] = None) -> str:
    """Initialize SQLite schema and seed demo records if needed."""
    resolved = get_db_path(db_path)
    parent = os.path.dirname(os.path.abspath(resolved))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = get_connection(resolved)
    try:
        create_tables(conn)
        seed_demo_data(conn)
        conn.commit()
    finally:
        conn.close()
    return resolved
