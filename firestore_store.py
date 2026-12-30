"""
Centralized Firebase Cloud Firestore data-access layer for SmartTransit.
All application modules use this module as the single source of truth.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from werkzeug.security import check_password_hash, generate_password_hash

_fs_lock = threading.Lock()
_fs_app = None
_fs_client = None
_fs_init_error: Optional[str] = None
_fs_override_client = None
_reference_seeded = False


class FirestoreUnavailableError(RuntimeError):
    """Raised when Cloud Firestore is not connected or unavailable."""


def _now_str(offset_minutes: int = 0) -> str:
    return (datetime.now() + timedelta(minutes=offset_minutes)).strftime("%Y-%m-%d %H:%M:%S")


def set_firestore_client_for_testing(client: Any) -> None:
    """Inject an in-memory Firestore client for automated tests."""
    global _fs_override_client, _fs_init_error
    _fs_override_client = client
    _fs_init_error = None if client is not None else _fs_init_error


def _load_service_account_dict() -> Optional[Dict[str, Any]]:
    raw_json = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw_json:
        return json.loads(raw_json)
    cred_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if cred_path and os.path.exists(cred_path):
        with open(cred_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def init_firestore(force: bool = False) -> Optional[Any]:
    """Initialize Firebase Admin SDK & Cloud Firestore client."""
    global _fs_app, _fs_client, _fs_init_error
    if _fs_override_client is not None:
        return _fs_override_client
    with _fs_lock:
        if _fs_client is not None and not force:
            return _fs_client
        try:
            import firebase_admin
            from firebase_admin import credentials, firestore

            sa_dict = _load_service_account_dict()
            if sa_dict is None:
                _fs_init_error = "FIREBASE_SERVICE_ACCOUNT_JSON / GOOGLE_APPLICATION_CREDENTIALS not set."
                _fs_client = None
                return None

            if not firebase_admin._apps:
                cred = credentials.Certificate(sa_dict)
                _fs_app = firebase_admin.initialize_app(cred)
            else:
                _fs_app = firebase_admin.get_app()

            _fs_client = firestore.client(app=_fs_app)
            _fs_init_error = None
            return _fs_client
        except Exception as exc:
            _fs_init_error = f"{type(exc).__name__}: {exc}"
            _fs_client = None
            return None


def get_firestore_client() -> Optional[Any]:
    if _fs_override_client is not None:
        return _fs_override_client
    if _fs_client is not None:
        return _fs_client
    return init_firestore()


def require_firestore_client() -> Any:
    client = get_firestore_client()
    if client is None:
        raise FirestoreUnavailableError(
            _fs_init_error or "Cloud Firestore is not connected. Configure FIREBASE_SERVICE_ACCOUNT_JSON."
        )
    return client


def get_firestore_status() -> Dict[str, Any]:
    client = get_firestore_client()
    return {
        "enabled": client is not None,
        "connected": client is not None,
        "project_id": os.environ.get("FIREBASE_PROJECT_ID", "smarttransit-dc135"),
        "error": _fs_init_error,
    }


def _col_docs(client: Any, name: str) -> List[Dict[str, Any]]:
    return [doc.to_dict() or {} for doc in client.collection(name).stream()]


def _next_int_id(client: Any, counter_name: str) -> int:
    with _fs_lock:
        ref = client.collection("_counters").document(counter_name)
        snap = ref.get()
        current = int((snap.to_dict() or {}).get("value", 0)) if snap.exists else 0
        nxt = current + 1
        ref.set({"value": nxt}, merge=True)
        return nxt


# ---------------------------------------------------------------------------
# Reference / Auth / Config Seeding (never seeds demo tickets or overwrites)
# ---------------------------------------------------------------------------

def ensure_reference_data() -> None:
    """Seed minimal reference data (admins, conductors, buses, routes, schemes, settings) once per process."""
    global _reference_seeded
    if _reference_seeded and _fs_override_client is None:
        return
    client = get_firestore_client()
    if client is None:
        return
    _reference_seeded = True

    if not _col_docs(client, "admins"):
        client.collection("admins").document("admin").set(
            {
                "id": 1,
                "username": "admin",
                "password_hash": generate_password_hash("SmartTransit@2026"),
                "full_name": "Demo Safety Coordinator",
                "role": "Emergency Control Officer (Demo)",
                "created_at": _now_str(-300),
            }
        )

    if not _col_docs(client, "conductors"):
        client.collection("conductors").document("conductor").set(
            {
                "id": 1,
                "username": "conductor",
                "password_hash": generate_password_hash("Conductor@2026"),
                "full_name": "Demo Bus Conductor",
                "assigned_bus": "ST-DEMO-1042",
                "contact_mobile": "9000008001",
                "created_at": _now_str(-300),
            }
        )

    if not _col_docs(client, "drivers"):
        for idx, (dcode, dname, dlic, dmob, dbus) in enumerate(
            [
                ("DRV-101", "Mahesh Babu (Demo)", "AP-DL-DEMO-101", "9000007001", "ST-DEMO-1042"),
                ("DRV-102", "Suresh Reddy (Demo)", "AP-DL-DEMO-102", "9000007002", "ST-DEMO-2088"),
                ("DRV-103", "Venkat Rao (Demo)", "AP-DL-DEMO-103", "9000007003", "ST-DEMO-3315"),
            ],
            start=1,
        ):
            client.collection("drivers").document(dcode).set(
                {
                    "id": idx,
                    "driver_code": dcode,
                    "full_name": dname,
                    "license_ref": dlic,
                    "contact_mobile": dmob,
                    "assigned_bus": dbus,
                    "status": "Active",
                    "created_at": _now_str(-300),
                }
            )

    if not _col_docs(client, "buses"):
        for idx, (bnum, bname, scat, cap) in enumerate(
            [
                ("ST-DEMO-1042", "APSRTC Demo Express 1042", "Express", 48),
                ("ST-DEMO-2088", "APSRTC Demo Pallevelugu 2088", "Pallevelugu", 44),
                ("ST-DEMO-3315", "APSRTC Demo Metro Express 3315", "Metro Express", 52),
            ],
            start=1,
        ):
            client.collection("buses").document(str(idx)).set(
                {
                    "id": idx,
                    "bus_number": bnum,
                    "bus_name": bname,
                    "service_category": scat,
                    "capacity": cap,
                    "status": "Active",
                }
            )

    if not _col_docs(client, "routes"):
        for idx, (code, name, origin, dest, stops, base_fare, per_stop, dist) in enumerate(
            [
                ("R101", "Vijayawada - Guntur Express", "Vijayawada Central", "Guntur Terminal", ["Vijayawada Central", "Tadepalli", "Mangalagiri", "Guntur Terminal"], 30.0, 15.0, 38.5),
                ("R102", "Visakhapatnam - Vizianagaram Link", "Vizag RTC Complex", "Vizianagaram Stand", ["Vizag RTC Complex", "Madhurawada", "Tagarapuvalasa", "Vizianagaram Stand"], 35.0, 18.0, 56.0),
                ("R103", "Tirupati - Chittoor Shuttle", "Tirupati Bus Stand", "Chittoor Plaza", ["Tirupati Bus Stand", "Chandragiri", "Pakala", "Puthalapattu", "Chittoor Plaza"], 20.0, 15.0, 68.0),
                ("R104", "Kurnool - Nandyal Express", "Kurnool City Terminal", "Nandyal Depot", ["Kurnool City Terminal", "Orvakal", "Panyam", "Nandyal Depot"], 25.0, 15.0, 72.0),
            ],
            start=1,
        ):
            client.collection("routes").document(str(idx)).set(
                {
                    "id": idx,
                    "route_code": code,
                    "route_name": name,
                    "origin": origin,
                    "destination": dest,
                    "stops": stops,
                    "stops_json": json.dumps(stops),
                    "base_fare": base_fare,
                    "per_stop_fare": per_stop,
                    "distance_km": dist,
                    "updated_at": _now_str(-200),
                }
            )

    if not _col_docs(client, "schemes"):
        for idx, s in enumerate(
            [
                {
                    "id": 1,
                    "scheme_code": "STREE_SHAKTI",
                    "scheme_name": "Stree Shakti Scheme",
                    "description": "Free travel for AP-domiciled girls, women and transgender passengers on eligible services.",
                    "concession_percent": 100.0,
                    "eligible_services": ["Pallevelugu", "Ultra Pallevelugu", "City Ordinary", "Metro Express", "Express"],
                    "escort_allowed": False,
                    "is_active": True,
                    "updated_at": _now_str(-200),
                },
                {
                    "id": 2,
                    "scheme_code": "DIVYANGA_SHAKTI",
                    "scheme_name": "Divyanga Shakti Scheme",
                    "description": "Zero-fare / concession travel for eligible persons with disabilities.",
                    "concession_percent": 100.0,
                    "eligible_services": ["Pallevelugu", "Ultra Pallevelugu", "City Ordinary", "Metro Express", "Express"],
                    "escort_allowed": True,
                    "is_active": True,
                    "updated_at": _now_str(-200),
                },
                {
                    "id": 3,
                    "scheme_code": "SENIOR_CITIZEN",
                    "scheme_name": "Senior Citizen Concession",
                    "description": "25% fare concession for senior citizens aged 60 years and above.",
                    "concession_percent": 25.0,
                    "eligible_services": ["Pallevelugu", "Ultra Pallevelugu", "City Ordinary", "Metro Express", "Express"],
                    "escort_allowed": False,
                    "is_active": True,
                    "updated_at": _now_str(-200),
                },
            ],
            start=1,
        ):
            client.collection("schemes").document(s["scheme_code"]).set(s)

    if not _col_docs(client, "system_settings"):
        for k, v in {
            "completed_retention_days": "90",
            "archived_retention_days": "365",
            "auto_backup_interval_hours": "24",
            "senior_citizen_concession_percent": "25",
        }.items():
            client.collection("system_settings").document(k).set(
                {"setting_key": k, "setting_value": v, "updated_at": _now_str(-200)}
            )


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def verify_admin_login(username: str, password: str) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    snap = client.collection("admins").document(username).get()
    if not snap.exists:
        return None
    row = snap.to_dict() or {}
    if check_password_hash(row.get("password_hash", ""), password):
        return row
    return None


def verify_conductor_login(username: str, password: str) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    snap = client.collection("conductors").document(username).get()
    if not snap.exists:
        return None
    row = snap.to_dict() or {}
    if check_password_hash(row.get("password_hash", ""), password):
        return row
    return None


# ---------------------------------------------------------------------------
# Passengers
# ---------------------------------------------------------------------------

def save_passenger_to_firestore(
    reference_id: str,
    full_name: str,
    age: int,
    mobile_number: str,
    emergency_contacts: List[Dict[str, Any]],
    created_at: str,
) -> bool:
    client = require_firestore_client()
    client.collection("passengers").document(reference_id).set(
        {
            "reference_id": reference_id,
            "full_name": full_name,
            "age": age,
            "mobile_number": mobile_number,
            "emergency_contacts": emergency_contacts,
            "created_at": created_at,
        },
        merge=True,
    )
    return True


def register_passenger(
    full_name: str,
    age: int,
    mobile_number: str,
    ec1_name: str,
    ec1_mobile: str,
    ec1_relation: str,
    ec2_name: str,
    ec2_mobile: str,
    ec2_relation: str,
) -> Tuple[Optional[str], Optional[str]]:
    """Register a passenger in Firestore. Returns (reference_id, error_message)."""
    client = require_firestore_client()
    existing = _col_docs(client, "passengers")
    for p in existing:
        if p.get("mobile_number") == mobile_number:
            return None, "A passenger with this mobile number is already registered."

    max_num = 1000
    for p in existing:
        rid = str(p.get("reference_id") or "")
        if rid.startswith("ST") and rid[2:].isdigit():
            max_num = max(max_num, int(rid[2:]))
    ref_id = f"ST{max_num + 1}"
    created_at = _now_str()
    ecs = [
        {"contact_name": ec1_name, "contact_mobile": ec1_mobile, "relationship": ec1_relation, "priority_order": 1},
        {"contact_name": ec2_name, "contact_mobile": ec2_mobile, "relationship": ec2_relation, "priority_order": 2},
    ]
    save_passenger_to_firestore(ref_id, full_name, age, mobile_number, ecs, created_at)
    return ref_id, None


def get_passenger_from_firestore(reference_id: str) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    snap = client.collection("passengers").document(reference_id).get()
    if not snap.exists:
        return None
    return snap.to_dict()


def count_passengers_in_firestore() -> Optional[int]:
    client = get_firestore_client()
    if client is None:
        return None
    return sum(1 for _ in client.collection("passengers").stream())


# ---------------------------------------------------------------------------
# Routes, Buses, Schemes
# ---------------------------------------------------------------------------

def list_routes() -> List[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    rows = _col_docs(client, "routes")
    rows.sort(key=lambda r: int(r.get("id", 0)))
    return rows


def get_route(route_id: int) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    snap = client.collection("routes").document(str(route_id)).get()
    return snap.to_dict() if snap.exists else None


def update_route_fare(route_id: int, base_fare: float, per_stop_fare: float) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    ref = client.collection("routes").document(str(route_id))
    snap = ref.get()
    if not snap.exists:
        return None
    ref.set({"base_fare": base_fare, "per_stop_fare": per_stop_fare, "updated_at": _now_str()}, merge=True)
    return ref.get().to_dict()


def list_buses() -> List[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    rows = _col_docs(client, "buses")
    rows.sort(key=lambda b: int(b.get("id", 0)))
    return rows


def get_bus(bus_id: int) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    snap = client.collection("buses").document(str(bus_id)).get()
    return snap.to_dict() if snap.exists else None


def list_schemes() -> List[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    rows = _col_docs(client, "schemes")
    rows.sort(key=lambda s: int(s.get("id", 0)))
    return rows


def get_scheme(scheme_code: str) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    ensure_reference_data()
    snap = client.collection("schemes").document(scheme_code).get()
    return snap.to_dict() if snap.exists else None


def update_scheme(scheme_code: str, updates: Dict[str, Any], actor: str, actor_role: str = "admin", reason: str = "") -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    ref = client.collection("schemes").document(scheme_code)
    snap = ref.get()
    if not snap.exists:
        return None
    prev = snap.to_dict() or {}
    old_parts = {k: prev.get(k) for k in updates if k != "updated_at"}
    new_parts = {k: updates.get(k) for k in updates if k != "updated_at"}

    updates["updated_at"] = _now_str()
    ref.set(updates, merge=True)
    log_id = _next_int_id(client, "scheme_audit_logs")
    client.collection("scheme_audit_logs").document(str(log_id)).set(
        {
            "id": log_id,
            "scheme_code": scheme_code,
            "action": "UPDATE_SCHEME",
            "action_type": "UPDATE_SCHEME",
            "target_entity": scheme_code,
            "old_value": json.dumps(old_parts) if old_parts else "",
            "new_value": json.dumps(new_parts) if new_parts else "",
            "reason": reason,
            "details": json.dumps(updates),
            "actor": actor,
            "actor_username": actor,
            "actor_role": actor_role,
            "created_at": _now_str(),
        }
    )
    return ref.get().to_dict()


def list_scheme_audit_logs() -> List[Dict[str, Any]]:
    client = require_firestore_client()
    rows = _col_docs(client, "scheme_audit_logs")
    rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
    normalized = []
    for r in rows[:50]:
        normalized.append(
            {
                **r,
                "actor_username": r.get("actor_username") or r.get("actor") or "",
                "actor_role": r.get("actor_role") or "",
                "action_type": r.get("action_type") or r.get("action") or "",
                "target_entity": r.get("target_entity") or r.get("scheme_code") or "",
                "old_value": r.get("old_value") or "",
                "new_value": r.get("new_value") or r.get("details") or "",
                "reason": r.get("reason") or "",
            }
        )
    return normalized


# ---------------------------------------------------------------------------
# Journeys & Tickets
# ---------------------------------------------------------------------------

def save_journey_to_firestore(journey_data: Dict[str, Any]) -> bool:
    client = require_firestore_client()
    trip_id = journey_data["trip_id"]
    client.collection("journeys").document(trip_id).set(journey_data, merge=True)
    return True


def save_ticket_to_firestore(ticket_data: Dict[str, Any]) -> bool:
    client = require_firestore_client()
    ticket_id = ticket_data["ticket_id"]
    client.collection("tickets").document(ticket_id).set(ticket_data, merge=True)
    return True


def update_alighting_in_firestore(ticket_id: str, alighting_status: str, alighting_time: Optional[str]) -> bool:
    client = require_firestore_client()
    if not ticket_id:
        return False
    client.collection("tickets").document(ticket_id).set(
        {"alighting_status": alighting_status, "alighting_time": alighting_time},
        merge=True,
    )
    return True


def list_tickets_from_firestore(limit: int = 25) -> Optional[List[Dict[str, Any]]]:
    client = get_firestore_client()
    if client is None:
        return None
    docs = _col_docs(client, "tickets")
    docs.sort(key=lambda d: str(d.get("issued_at") or ""), reverse=True)
    return docs[:limit]


def get_or_create_active_journey(bus_id: int, route_id: int) -> Dict[str, Any]:
    client = require_firestore_client()
    journeys = _col_docs(client, "journeys")
    for j in journeys:
        if j.get("bus_id") == bus_id and j.get("route_id") == route_id and j.get("status") == "Active":
            return j
    bus = get_bus(bus_id)
    route = get_route(route_id)
    jid = _next_int_id(client, "journeys")
    bus_num = (bus or {}).get("bus_number", f"BUS-{bus_id}")
    suffix = bus_num.split("-")[-1]
    trip_id = f"TRP-{suffix}-{jid:03d}"
    journey_doc = {
        "id": jid,
        "trip_id": trip_id,
        "bus_id": bus_id,
        "bus_number": bus_num,
        "route_id": route_id,
        "route_name": (route or {}).get("route_name", ""),
        "status": "Active",
        "started_at": _now_str(),
        "completed_at": None,
        "archived_at": None,
    }
    save_journey_to_firestore(journey_doc)
    return journey_doc


def get_journey_by_id(journey_id: int) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    for j in _col_docs(client, "journeys"):
        if int(j.get("id", -1)) == journey_id:
            return j
    return None


def list_journeys(status: Optional[str] = None, bus_number: Optional[str] = None, trip_id: Optional[str] = None) -> List[Dict[str, Any]]:
    client = require_firestore_client()
    rows = _col_docs(client, "journeys")
    out = []
    for j in rows:
        if status and status != "ALL" and j.get("status") != status:
            continue
        if bus_number and bus_number.lower() not in str(j.get("bus_number", "")).lower():
            continue
        if trip_id and trip_id.lower() not in str(j.get("trip_id", "")).lower():
            continue
        out.append({**j, "journey_id": j.get("journey_id") or j.get("id")})
    out.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
    return out


def update_journey_status(journey_id: int, new_status: str, actor: str, action_name: str, extra: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    client = require_firestore_client()
    j = get_journey_by_id(journey_id)
    if not j:
        return None
    updates: Dict[str, Any] = {"status": new_status}
    if new_status == "Completed":
        updates["completed_at"] = _now_str()
    elif new_status == "Archived":
        updates["archived_at"] = _now_str()
    if extra:
        updates.update(extra)
    client.collection("journeys").document(j["trip_id"]).set(updates, merge=True)
    log_system_audit(actor, action_name, "journey", j["trip_id"], f"Status -> {new_status}")
    return {**j, **updates}


def delete_journey_permanently(journey_id: int, actor: str, reason: str) -> Tuple[bool, str]:
    client = require_firestore_client()
    j = get_journey_by_id(journey_id)
    if not j:
        return False, "Journey not found."
    # Check active emergency incident hold
    for inc in _col_docs(client, "emergency_incidents"):
        if inc.get("trip_id") == j.get("trip_id") and inc.get("status") in ("Open", "Investigating"):
            return False, "Cannot delete journey under an active emergency incident hold."
    client.collection("journeys").document(j["trip_id"]).delete()
    log_system_audit(actor, "DELETE_JOURNEY_PERMANENT", "journey", j["trip_id"], reason)
    return True, "Journey permanently deleted."


# ---------------------------------------------------------------------------
# Audit, Retention, Notifications, Incidents, Backups, Dashboard
# ---------------------------------------------------------------------------

def log_system_audit(actor: str, action: str, entity_type: str, entity_id: str, details: str) -> None:
    client = get_firestore_client()
    if client is None:
        return
    lid = _next_int_id(client, "system_audit_logs")
    client.collection("system_audit_logs").document(str(lid)).set(
        {
            "id": lid,
            "actor": actor,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "details": details,
            "created_at": _now_str(),
        }
    )


def list_system_audit_logs(limit: int = 50) -> List[Dict[str, Any]]:
    client = require_firestore_client()
    rows = _col_docs(client, "system_audit_logs")
    rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
    return rows[:limit]


def get_system_settings() -> Dict[str, str]:
    client = require_firestore_client()
    ensure_reference_data()
    return {r["setting_key"]: str(r["setting_value"]) for r in _col_docs(client, "system_settings") if "setting_key" in r}


def update_system_setting(key: str, value: str, actor: str) -> None:
    client = require_firestore_client()
    client.collection("system_settings").document(key).set(
        {"setting_key": key, "setting_value": str(value), "updated_at": _now_str()},
        merge=True,
    )
    log_system_audit(actor, "UPDATE_SETTING", "system_setting", key, f"Set to {value}")


def get_dashboard_overview() -> Dict[str, Any]:
    client = require_firestore_client()
    ensure_reference_data()
    passengers = _col_docs(client, "passengers")
    journeys = _col_docs(client, "journeys")
    tickets = _col_docs(client, "tickets")
    incidents = _col_docs(client, "emergency_incidents")
    backups = _col_docs(client, "backup_logs")
    backups.sort(key=lambda b: int(b.get("id", 0)), reverse=True)
    latest_backup = backups[0] if backups else None

    kpis = {
        "total_passengers": len(passengers),
        "active_journeys": sum(1 for j in journeys if j.get("status") == "Active"),
        "completed_journeys": sum(1 for j in journeys if j.get("status") == "Completed"),
        "archived_journeys": sum(1 for j in journeys if j.get("status") == "Archived"),
        "total_tickets": len(tickets),
        "open_incidents": sum(1 for i in incidents if i.get("status") in ("Open", "Investigating")),
    }
    return {
        "kpis": kpis,
        "latest_backup": latest_backup,
        "settings": get_system_settings(),
        "db_status": {"healthy": True, "backend": "Cloud Firestore", **get_firestore_status()},
        "firestore_status": get_firestore_status(),
    }
