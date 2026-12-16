"""Automated integration and RBAC tests for SmartTransit across all three roles."""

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
        "conductors",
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


def test_role1_public_passenger_access_and_privacy(client_and_db):
    client, _ = client_and_db

    # Public pages accessible
    assert client.get("/").status_code == 200
    reg_page = client.get("/registration")
    assert reg_page.status_code == 200
    assert b"passengerSearchForm" not in reg_page.data
    assert client.get("/conductor/login").status_code == 200
    assert client.get("/admin/login").status_code == 200

    # Protected HTML pages redirect unauthenticated users to respective logins
    cond_redirect = client.get("/conductor", follow_redirects=False)
    assert cond_redirect.status_code == 302
    assert "/conductor/login" in cond_redirect.headers["Location"]

    admin_redirect = client.get("/admin", follow_redirects=False)
    assert admin_redirect.status_code == 302
    assert "/admin/login" in admin_redirect.headers["Location"]

    # Unauthenticated direct API probing is blocked (401)
    assert client.get("/api/passengers/search?ref_id=ST1001").status_code == 401
    assert client.get("/api/conductor/verify/ST1001").status_code == 401
    assert client.get("/api/conductor/boardings").status_code == 401
    assert client.get("/api/routes").status_code == 401
    assert client.post("/api/routes/1/fare", json={"base_fare": 10, "per_stop_fare": 5}).status_code == 401
    assert client.post("/api/conductor/issue-ticket", json={"reference_id": "ST1001"}).status_code == 401
    assert client.post("/api/conductor/alighting/1", json={"alighting_status": "Alighted"}).status_code == 401
    assert client.get("/api/admin/search").status_code == 401
    assert client.post("/api/admin/notify", json={"journey_id": 1}).status_code == 401
    assert client.get("/api/admin/notifications").status_code == 401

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

    # Valid registration returns ONLY message and reference_id (no PII echoed)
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
    assert set(data.keys()) == {"message", "reference_id"}
    assert data["reference_id"] == "ST1006"

    # Duplicate mobile error must NOT leak existing passenger Reference ID
    dup_resp = client.post(
        "/api/passengers/register",
        json={
            "full_name": "Meera Duplicate",
            "age": 24,
            "mobile_number": "9000005101",
            "ec1_name": "Ravi Krishnan",
            "ec1_mobile": "9000005201",
            "ec2_name": "Sunitha Krishnan",
            "ec2_mobile": "9000005301",
            "consent_accepted": True,
        },
    )
    assert dup_resp.status_code == 409
    assert "ST1006" not in dup_resp.get_json()["error"]


def test_role2_conductor_min_data_and_admin_isolation(client_and_db):
    client, _ = client_and_db

    # Invalid conductor login rejected
    bad_login = client.post(
        "/conductor/login",
        data={"username": "conductor", "password": "wrong-password"},
        follow_redirects=False,
    )
    assert bad_login.status_code == 200
    assert b"Invalid conductor username or password" in bad_login.data

    # Valid conductor login
    ok_login = client.post(
        "/conductor/login",
        data={"username": "conductor", "password": "Conductor@2026"},
        follow_redirects=False,
    )
    assert ok_login.status_code == 302
    assert client.get("/conductor").status_code == 200

    # Conductor verify returns minimum boarding data ONLY (no age, mobile, or emergency contacts)
    verify_resp = client.get("/api/conductor/verify/ST1001")
    assert verify_resp.status_code == 200
    verify_data = verify_resp.get_json()
    assert verify_data["verified"] is True
    assert verify_data["reference_id"] == "ST1001"
    assert verify_data["full_name"] == "Ananya Rao"
    assert "age" not in verify_data
    assert "mobile_number" not in verify_data
    assert "masked_mobile" not in verify_data
    assert "emergency_contacts" not in verify_data

    # Edit route 1 fare & issue ticket
    fare_resp = client.post(
        "/api/routes/1/fare",
        json={"base_fare": 30, "per_stop_fare": 15},
    )
    assert fare_resp.status_code == 200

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
    assert "mobile_number" not in ticket
    assert "age" not in ticket

    # Boardings list exposes minimum boarding columns only
    boardings_resp = client.get("/api/conductor/boardings")
    assert boardings_resp.status_code == 200
    first_boarding = boardings_resp.get_json()["boardings"][0]
    assert "emergency_contacts" not in first_boarding
    assert "mobile_number" not in first_boarding
    assert "age" not in first_boarding

    # Mark alighted
    jp_id = ticket["journey_passenger_id"]
    alight_resp = client.post(
        f"/api/conductor/alighting/{jp_id}",
        json={"alighting_status": "Alighted"},
    )
    assert alight_resp.status_code == 200
    assert alight_resp.get_json()["alighting_status"] == "Alighted"

    # Conductor MUST be blocked (403) from ALL Emergency Admin endpoints & full passenger search
    assert client.get("/admin").status_code == 403
    assert client.get("/api/admin/search").status_code == 403
    assert client.get("/api/passengers/search?ref_id=ST1001").status_code == 403
    assert client.post("/api/admin/notify", json={"journey_id": 1}).status_code == 403
    assert client.get("/api/admin/notifications").status_code == 403


def test_role3_emergency_admin_access_and_conductor_isolation(client_and_db):
    client, _ = client_and_db

    # Invalid admin login rejected
    bad_login = client.post(
        "/admin/login",
        data={"username": "admin", "password": "wrong-password"},
        follow_redirects=False,
    )
    assert bad_login.status_code == 200
    assert b"Invalid username or password" in bad_login.data

    # Valid admin login sets admin role
    ok_login = client.post(
        "/admin/login",
        data={"username": "admin", "password": "SmartTransit@2026"},
        follow_redirects=False,
    )
    assert ok_login.status_code == 302
    assert client.get("/admin").status_code == 200

    # Admin can access full passenger record + both emergency contacts
    full_lookup = client.get("/api/passengers/search?ref_id=ST1001")
    assert full_lookup.status_code == 200
    lookup_data = full_lookup.get_json()
    assert lookup_data["authorized"] is True
    assert lookup_data["mobile_number"] == "9000001001"
    assert len(lookup_data["emergency_contacts"]) == 2

    search_resp = client.get("/api/admin/search?reference_id=ST1001")
    assert search_resp.status_code == 200
    journeys = search_resp.get_json()["journeys"]
    assert len(journeys) >= 1
    p0 = journeys[0]["passengers"][0]
    assert p0["reference_id"] == "ST1001"
    assert len(p0["emergency_contacts"]) == 2

    # Simulate notification & update status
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

    # Emergency Admin MUST be blocked (403) from Conductor ETM endpoints
    assert client.get("/conductor").status_code == 403
    assert client.get("/api/conductor/verify/ST1001").status_code == 403
    assert client.post("/api/conductor/issue-ticket", json={"reference_id": "ST1001"}).status_code == 403
    assert client.post("/api/routes/1/fare", json={"base_fare": 99, "per_stop_fare": 10}).status_code == 403
