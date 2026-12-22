"""
Cloud Firestore persistence layer for SmartTransit using Firebase Admin SDK.

Authenticates via environment variables:
  - FIREBASE_SERVICE_ACCOUNT_JSON: Raw JSON string (or path to JSON file) of the service account key.
  - GOOGLE_APPLICATION_CREDENTIALS: Standard GCP path to service account JSON file.

Never commit service-account credentials to GitHub.
When credentials are not configured, Firestore is marked disabled and SmartTransit
continues operating against local SQLite without breaking local development or tests.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

_firestore_client: Optional[Any] = None
_firestore_init_error: Optional[str] = None
_firestore_initialized: bool = False


def init_firestore(force: bool = False) -> Optional[Any]:
    """Initialize Firebase Admin SDK and return a Firestore client if configured."""
    global _firestore_client, _firestore_init_error, _firestore_initialized

    if _firestore_initialized and not force:
        return _firestore_client

    _firestore_initialized = True
    _firestore_init_error = None
    _firestore_client = None

    raw_json = (os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON") or "").strip()
    cred_path = (os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()

    if not raw_json and not cred_path:
        _firestore_init_error = "FIREBASE_SERVICE_ACCOUNT_JSON / GOOGLE_APPLICATION_CREDENTIALS not set."
        return None

    try:
        import firebase_admin
        from firebase_admin import credentials, firestore

        if not firebase_admin._apps:
            if raw_json:
                if raw_json.startswith("{"):
                    cred_obj = credentials.Certificate(json.loads(raw_json))
                elif os.path.exists(raw_json):
                    cred_obj = credentials.Certificate(raw_json)
                else:
                    raise ValueError("FIREBASE_SERVICE_ACCOUNT_JSON is neither valid JSON nor an existing file path.")
            else:
                if not os.path.exists(cred_path):
                    raise FileNotFoundError(f"GOOGLE_APPLICATION_CREDENTIALS file not found: {cred_path}")
                cred_obj = credentials.Certificate(cred_path)

            firebase_admin.initialize_app(cred_obj)

        _firestore_client = firestore.client()
        return _firestore_client
    except Exception as exc:
        _firestore_init_error = str(exc)
        _firestore_client = None
        return None


def get_firestore_client() -> Optional[Any]:
    """Return the active Firestore client or None if unconfigured/unavailable."""
    if not _firestore_initialized:
        return init_firestore()
    return _firestore_client


def get_firestore_status() -> Dict[str, Any]:
    """Return Cloud Firestore connection status for Admin diagnostics."""
    client = get_firestore_client()
    if client is None:
        return {
            "enabled": False,
            "connected": False,
            "project_id": os.environ.get("FIREBASE_PROJECT_ID", "smarttransit-dc135"),
            "error": _firestore_init_error or "Not configured",
        }
    return {
        "enabled": True,
        "connected": True,
        "project_id": getattr(client, "project", os.environ.get("FIREBASE_PROJECT_ID", "smarttransit-dc135")),
        "error": None,
    }


def save_passenger_to_firestore(
    reference_id: str,
    full_name: str,
    age: int,
    mobile_number: str,
    emergency_contacts: List[Dict[str, Any]],
    created_at: str,
) -> bool:
    """Persist passenger profile, Reference ID, and emergency contacts to Cloud Firestore."""
    client = get_firestore_client()
    if client is None:
        return False

    doc_ref = client.collection("passengers").document(reference_id)
    doc_ref.set(
        {
            "reference_id": reference_id,
            "full_name": full_name,
            "age": age,
            "mobile_number": mobile_number,
            "consent_accepted": True,
            "emergency_contacts": emergency_contacts,
            "created_at": created_at,
        },
        merge=True,
    )
    return True


def get_passenger_from_firestore(reference_id: str) -> Optional[Dict[str, Any]]:
    """Fetch a passenger and their emergency contacts from Cloud Firestore by Reference ID."""
    client = get_firestore_client()
    if client is None:
        return None
    snap = client.collection("passengers").document(reference_id.strip().upper()).get()
    if not snap.exists:
        return None
    return snap.to_dict()


def save_journey_to_firestore(journey_data: Dict[str, Any]) -> bool:
    """Persist or update a journey record in Cloud Firestore keyed by trip_id."""
    client = get_firestore_client()
    if client is None:
        return False
    trip_id = journey_data["trip_id"]
    client.collection("journeys").document(trip_id).set(journey_data, merge=True)
    return True


def save_ticket_to_firestore(ticket_data: Dict[str, Any]) -> bool:
    """Persist a ticket record in Cloud Firestore keyed by ticket_id."""
    client = get_firestore_client()
    if client is None:
        return False
    ticket_id = ticket_data["ticket_id"]
    client.collection("tickets").document(ticket_id).set(ticket_data, merge=True)
    return True


def update_alighting_in_firestore(ticket_id: str, alighting_status: str, alighting_time: Optional[str]) -> bool:
    """Update alighting status on a ticket document in Cloud Firestore."""
    client = get_firestore_client()
    if client is None or not ticket_id:
        return False
    client.collection("tickets").document(ticket_id).set(
        {
            "alighting_status": alighting_status,
            "alighting_time": alighting_time,
        },
        merge=True,
    )
    return True


def count_passengers_in_firestore() -> Optional[int]:
    """Return total passenger document count from Cloud Firestore, or None if unavailable."""
    client = get_firestore_client()
    if client is None:
        return None
    return sum(1 for _ in client.collection("passengers").stream())


def list_tickets_from_firestore(limit: int = 25) -> Optional[List[Dict[str, Any]]]:
    """Return recent ticket documents from Cloud Firestore, or None if unavailable."""
    client = get_firestore_client()
    if client is None:
        return None
    docs = [doc.to_dict() or {} for doc in client.collection("tickets").stream()]
    docs.sort(key=lambda d: str(d.get("issued_at") or ""), reverse=True)
    return docs[:limit]
