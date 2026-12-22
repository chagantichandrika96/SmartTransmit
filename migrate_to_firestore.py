"""
Safe, idempotent SQLite-to-Cloud-Firestore migration utility for SmartTransit.

Reads existing passengers, emergency_contacts, journeys, and tickets from
smarttransit.db (read-only) and writes them to Cloud Firestore using their
exact existing Reference IDs, Trip IDs, and Ticket IDs.

Usage:
  $env:FIREBASE_SERVICE_ACCOUNT_JSON = Get-Content path\to\serviceAccount.json -Raw
  .\.venv\Scripts\python.exe migrate_to_firestore.py
"""

from __future__ import annotations

import os
import sys
from typing import Dict

from database import get_connection
from firestore_store import (
    get_firestore_status,
    init_firestore,
    save_journey_to_firestore,
    save_passenger_to_firestore,
    save_ticket_to_firestore,
)


def migrate_sqlite_to_firestore(db_path: str | None = None) -> Dict[str, int]:
    client = init_firestore(force=True)
    if client is None:
        status = get_firestore_status()
        raise RuntimeError(f"Cloud Firestore is not configured: {status.get('error')}")

    conn = get_connection(db_path)
    counts = {"passengers": 0, "journeys": 0, "tickets": 0}
    try:
        # 1. Migrate passengers + emergency contacts (preserving exact reference_id)
        passengers = conn.execute("SELECT * FROM passengers ORDER BY id ASC").fetchall()
        for p in passengers:
            contacts = [
                {
                    "priority": c["priority"],
                    "contact_name": c["contact_name"],
                    "contact_mobile": c["contact_mobile"],
                    "relationship": c["relationship"],
                }
                for c in conn.execute(
                    "SELECT priority, contact_name, contact_mobile, relationship FROM emergency_contacts WHERE passenger_id = ? ORDER BY priority ASC",
                    (p["id"],),
                ).fetchall()
            ]
            save_passenger_to_firestore(
                reference_id=p["reference_id"],
                full_name=p["full_name"],
                age=p["age"],
                mobile_number=p["mobile_number"],
                emergency_contacts=contacts,
                created_at=p["created_at"],
            )
            counts["passengers"] += 1

        # 2. Migrate journeys (preserving exact trip_id)
        journeys = conn.execute(
            """
            SELECT j.*, b.bus_number, r.route_code, r.route_name
            FROM journeys j
            JOIN buses b ON j.bus_id = b.id
            JOIN routes r ON j.route_id = r.id
            ORDER BY j.id ASC
            """
        ).fetchall()
        for j in journeys:
            save_journey_to_firestore(
                {
                    "trip_id": j["trip_id"],
                    "bus_number": j["bus_number"],
                    "route_code": j["route_code"],
                    "route_name": j["route_name"],
                    "status": j["status"],
                    "started_at": j["started_at"],
                    "completed_at": j["completed_at"],
                    "archived_at": j["archived_at"],
                }
            )
            counts["journeys"] += 1

        # 3. Migrate tickets (preserving exact ticket_id & reference_id)
        tickets = conn.execute(
            """
            SELECT
                t.*,
                j.trip_id,
                p.full_name AS passenger_name,
                jp.alighting_status,
                jp.alighting_time
            FROM tickets t
            JOIN journeys j ON t.journey_id = j.id
            JOIN passengers p ON t.passenger_id = p.id
            LEFT JOIN journey_passengers jp ON jp.ticket_id = t.id
            ORDER BY t.id ASC
            """
        ).fetchall()
        for t in tickets:
            save_ticket_to_firestore(
                {
                    "ticket_id": t["ticket_id"],
                    "trip_id": t["trip_id"],
                    "reference_id": t["reference_id"],
                    "passenger_name": t["passenger_name"],
                    "bus_number": t["bus_number"],
                    "route_name": t["route_name"],
                    "boarding_point": t["boarding_point"],
                    "destination": t["destination"],
                    "passenger_count": t["passenger_count"],
                    "unit_fare": t["unit_fare"],
                    "passenger_category": t["scheme_code"],
                    "passenger_category_label": t["scheme_name"],
                    "normal_fare": t["normal_fare"],
                    "concession_amount": t["concession_amount"],
                    "final_payable_amount": t["final_payable_amount"],
                    "total_fare": t["total_fare"],
                    "alighting_status": t["alighting_status"] or "Onboard",
                    "alighting_time": t["alighting_time"],
                    "issued_at": t["issued_at"],
                }
            )
            counts["tickets"] += 1
    finally:
        conn.close()

    return counts


if __name__ == "__main__":
    try:
        migrated = migrate_sqlite_to_firestore(os.environ.get("SMARTTRANSIT_DB"))
        print("Migration to Cloud Firestore completed:", migrated)
    except Exception as exc:
        print("Migration failed:", exc, file=sys.stderr)
        sys.exit(1)
