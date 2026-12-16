"""Automated integration tests for SmartTransit backend, database, and privacy boundaries."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app import create_app


@pytest.fixture()
def client_and_db(tmp_path: Path):
    db_file = str(tmp_path / "test_smarttransit.db")
    app = create_app(db_path=db_file)
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client, db_file


def test_database_tables_seeded(client_and_db):
    _, db_file = client_and_db
    conn = sqlite3.connect(db_file)
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    conn.close()

    expected = {
        "admins",
        "passengers",
        "emergency_contacts",
        "buses",
        "routes",
        "tickets",
        "journeys",
        "journey_passengers",
        "notification_logs",
    }
    assert expected.issubset(tables)


def test_pages_load(client_and_db):
    client, _ = client_and_db
    assert client.get("/").status_code == 200
    assert client.get("/registration").status_code == 200
    assert client.get("/conductor").status_code == 200
    assert client.get("/admin/login").status_code == 200
    # Unauthenticated /admin redirects to login
    admin_resp = client.get("/admin", follow_redirects=False)
    assert admin_resp.status_code == 302
    assert "/admin/login" in admin_resp.headers["Location"]


def test_registration_validation_and_privacy(client_and_db):
    client, _ = client_and_db

    # Missing consent fails
    bad_resp = client.post(
        "/api/passengers/register",
        json={
            "full_name": "Test Rider",
            "age": 25,
            "mobile_number": "9000005101",
            "ec1_name": "Contact One",
            "ec1_mobile": "9000005201",
            "ec2_name": "Contact Two",
            "ec2_mobile": "9000005301",
            "consent_accepted": False,
        },
    )
    assert bad_resp.status_code == 400

    # Valid registration generates ST1006
    ok_resp = client.post(
        "/api/passengers/register",
        json={
            "full_name": "Meera Krishnan",
            "age": 24,
            "mobile_number": "9000005101",
            "ec1_name": "Ravi Krishnan",
            "ec1_mobile": "9000005201",
            "ec1_relationship": "Father",
            "ec2_name": "Sunitha Krishnan",
            "ec2_mobile": "9000005301",
            "ec2_relationship": "Mother",
            "consent_accepted": True,
        },
    )
    assert ok_resp.status_code == 201
    data = ok_resp.get_json()
    assert data["reference_id"] == "ST1006"

    # Public search must NOT expose emergency contacts or full mobile
    pub_search = client.get("/api/passengers/search?ref_id=ST1006")
    assert pub_search.status_code == 200
    pub_data = pub_search.get_json()
    assert pub_data["authorized"] is False
    assert "emergency_contacts" not in pub_data
    assert "9000005101" not in str(pub_data)
    assert "9000005201" not in str(pub_data)


def test_conductor_ticketing_fare_edit_and_alighting(client_and_db):
    client, _ = client_and_db

    # Verify passenger without exposing emergency contacts
    verify_resp = client.get("/api/conductor/verify/ST1001")
    assert verify_resp.status_code == 200
    verify_data = verify_resp.get_json()
    assert verify_data["verified"] is True
    assert "emergency_contacts" not in verify_data

    # Edit route 1 fare
    fare_resp = client.post(
        "/api/routes/1/fare",
        json={"base_fare": 30, "per_stop_fare": 15},
    )
    assert fare_resp.status_code == 200

    # Issue ticket (2 passengers from Vijayawada Central -> Mangalagiri = 2 hops => unit 30 + 30 = 60, total = 120)
    tkt_resp = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": "ST1001",
            "bus_id": 1,
            "route_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Mangalagiri",
            "passenger_count": 2,
            "boarding_confirmed": True,
        },
    )
    assert tkt_resp.status_code == 201
    ticket = tkt_resp.get_json()["ticket"]
    assert ticket["ticket_id"].startswith("TKT-")
    assert ticket["reference_id"] == "ST1001"
    assert ticket["ticket_id"] != ticket["reference_id"]
    assert ticket["total_fare"] == 120.0
    assert "emergency_contacts" not in ticket

    # Mark alighted
    jp_id = ticket["journey_passenger_id"]
    alight_resp = client.post(
        f"/api/conductor/alighting/{jp_id}",
        json={"alighting_status": "Alighted"},
    )
    assert alight_resp.status_code == 200
    assert alight_resp.get_json()["alighting_status"] == "Alighted"


def test_admin_auth_search_and_simulated_notifications(client_and_db):
    client, _ = client_and_db

    # Unauthenticated API access blocked
    assert client.get("/api/admin/search").status_code == 401
    assert client.post("/api/admin/notify", json={"journey_id": 1}).status_code == 401

    # Invalid login rejected
    bad_login = client.post(
        "/admin/login",
        data={"username": "admin", "password": "wrong-password"},
        follow_redirects=False,
    )
    assert bad_login.status_code == 200
    assert b"Invalid username or password" in bad_login.data

    # Valid login sets session
    ok_login = client.post(
        "/admin/login",
        data={"username": "admin", "password": "SmartTransit@2026"},
        follow_redirects=False,
    )
    assert ok_login.status_code == 302

    # Authorized search returns full details + both emergency contacts
    search_resp = client.get("/api/admin/search?reference_id=ST1001")
    assert search_resp.status_code == 200
    journeys = search_resp.get_json()["journeys"]
    assert len(journeys) >= 1
    p0 = journeys[0]["passengers"][0]
    assert p0["reference_id"] == "ST1001"
    assert len(p0["emergency_contacts"]) == 2

    # Simulate notification with Pending status then transition to Failed
    notify_resp = client.post(
        "/api/admin/notify",
        json={
            "journey_id": journeys[0]["journey_id"],
            "passenger_id": p0["passenger_id"],
            "alert_type": "Bus Breakdown / Delay (Demo)",
            "status": "Pending",
            "custom_note": "Prototype test alert",
        },
    )
    assert notify_resp.status_code == 201
    created = notify_resp.get_json()["logs_created"]
    assert len(created) == 2

    log_id = created[0]["id"]
    upd_resp = client.post(
        f"/api/admin/notifications/{log_id}/status",
        json={"status": "Failed"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.get_json()["status"] == "Failed"
