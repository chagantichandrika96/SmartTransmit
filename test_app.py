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
        "travel_schemes",
        "passenger_scheme_benefits",
        "scheme_audit_logs",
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


def test_conductor_four_passenger_categories_and_admin_concession(client_and_db):
    client, db_file = client_and_db

    # Separate scheme verification workflow is removed from active navigation & routes
    home_html = client.get("/").data.decode("utf-8")
    assert 'href="/schemes"' not in home_html
    assert client.get("/schemes").status_code == 404
    assert client.post("/api/schemes/enroll", json={"reference_id": "ST1001"}).status_code == 404

    # Conductor signs in and checks ETM HTML has all 4 categories + complete print ticket fields
    client.post("/conductor/login", data={"username": "conductor", "password": "Conductor@2026"})
    etm_html = client.get("/conductor").data.decode("utf-8")
    assert "etmPassengerCategory" in etm_html
    assert "General Passenger" in etm_html
    assert "Sri Shakti" in etm_html
    assert "Handicapped / Divyangjan" in etm_html
    assert "Senior Citizen" in etm_html
    assert "SMARTTRANSIT / APSRTC PROTOTYPE" in etm_html
    assert "FREE TRAVEL" in etm_html

    # 1. General Passenger -> normal route fare (Vijayawada Central -> Guntur Terminal = 60.0)
    gen_resp = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": "ST1001",
            "bus_id": 1,
            "route_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Guntur Terminal",
            "passenger_count": 1,
            "passenger_category": "GENERAL",
            "boarding_confirmed": True,
        },
    )
    assert gen_resp.status_code == 201
    t_gen = gen_resp.get_json()["ticket"]
    assert t_gen["passenger_category_label"] == "General Passenger"
    assert t_gen["normal_fare"] == 60.0
    assert t_gen["concession_amount"] == 0.0
    assert t_gen["final_payable_amount"] == 60.0
    assert t_gen["is_free_travel"] is False

    # 2. Sri Shakti -> ₹0 (Free)
    sri_resp = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": "ST1001",
            "bus_id": 3,
            "route_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Guntur Terminal",
            "passenger_count": 1,
            "passenger_category": "STREE_SHAKTI",
            "boarding_confirmed": True,
        },
    )
    assert sri_resp.status_code == 201
    t_sri = sri_resp.get_json()["ticket"]
    assert t_sri["passenger_category_label"] == "Sri Shakti"
    assert t_sri["normal_fare"] == 60.0
    assert t_sri["concession_amount"] == 60.0
    assert t_sri["final_payable_amount"] == 0.0
    assert t_sri["is_free_travel"] is True

    # 3. Handicapped / Divyangjan -> ₹0 (Free)
    div_resp = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": "ST1003",
            "bus_id": 1,
            "route_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Mangalagiri",
            "passenger_count": 2,
            "passenger_category": "DIVYANGA_SHAKTI",
            "boarding_confirmed": True,
        },
    )
    assert div_resp.status_code == 201
    t_div = div_resp.get_json()["ticket"]
    assert t_div["passenger_category_label"] == "Handicapped / Divyangjan"
    assert t_div["normal_fare"] == 80.0
    assert t_div["concession_amount"] == 80.0
    assert t_div["final_payable_amount"] == 0.0
    assert t_div["is_free_travel"] is True

    # 4. Senior Citizen -> uses configured Admin concession rate (default 25%, and updates when Admin edits it)
    sr_calc = client.post(
        "/api/conductor/calculate-fare",
        json={
            "route_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Guntur Terminal",
            "passenger_count": 1,
            "passenger_category": "SENIOR_CITIZEN",
        },
    ).get_json()
    assert sr_calc["normal_fare"] == 60.0
    assert sr_calc["concession_pct"] == 25.0
    assert sr_calc["concession_amount"] == 15.0
    assert sr_calc["final_payable_amount"] == 45.0

    # Admin updates Senior Citizen concession rate to 40%
    client.post("/admin/login", data={"username": "admin", "password": "SmartTransit@2026"})
    upd_cfg = client.post(
        "/api/admin/schemes/SENIOR_CITIZEN",
        json={"default_concession_pct": 40, "is_active": True, "reason": "Updated senior rate"},
    )
    assert upd_cfg.status_code == 200

    # Conductor issues Senior Citizen ticket -> reflects updated 40% rate (₹60 - ₹24 = ₹36)
    client.post("/conductor/login", data={"username": "conductor", "password": "Conductor@2026"})
    sr_resp = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": "ST1004",
            "bus_id": 3,
            "route_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Guntur Terminal",
            "passenger_count": 1,
            "passenger_category": "SENIOR_CITIZEN",
            "boarding_confirmed": True,
        },
    )
    assert sr_resp.status_code == 201
    t_sr = sr_resp.get_json()["ticket"]
    assert t_sr["passenger_category_label"] == "Senior Citizen"
    assert t_sr["normal_fare"] == 60.0
    assert t_sr["concession_amount"] == 24.0
    assert t_sr["final_payable_amount"] == 36.0
    assert t_sr["is_free_travel"] is False

    # Verify all 4 tickets saved cleanly in SQLite without altering permanent Reference IDs
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    passenger_count = conn.execute("SELECT COUNT(*) FROM passengers").fetchone()[0]
    assert passenger_count == 5  # No duplicate passenger records created
    saved_rows = {
        r["ticket_id"]: dict(r)
        for r in conn.execute(
            "SELECT ticket_id, reference_id, scheme_code, scheme_name, normal_fare, concession_amount, final_payable_amount, total_fare FROM tickets"
        ).fetchall()
    }
    conn.close()

    assert saved_rows[t_gen["ticket_id"]]["scheme_name"] == "General Passenger"
    assert saved_rows[t_gen["ticket_id"]]["final_payable_amount"] == 60.0

    assert saved_rows[t_sri["ticket_id"]]["scheme_name"] == "Sri Shakti"
    assert saved_rows[t_sri["ticket_id"]]["final_payable_amount"] == 0.0

    assert saved_rows[t_div["ticket_id"]]["scheme_name"] == "Handicapped / Divyangjan"
    assert saved_rows[t_div["ticket_id"]]["final_payable_amount"] == 0.0

    assert saved_rows[t_sr["ticket_id"]]["scheme_name"] == "Senior Citizen"
    assert saved_rows[t_sr["ticket_id"]]["concession_amount"] == 24.0
    assert saved_rows[t_sr["ticket_id"]]["final_payable_amount"] == 36.0


def test_backup_recovery_centralized_db_journey_lifecycle_and_retention(client_and_db, tmp_path: Path, monkeypatch):
    client, db_file = client_and_db
    monkeypatch.setenv("SMARTTRANSIT_BACKUP_DIR", str(tmp_path / "bkp"))

    # Unauthorized users cannot access backup, restore, retention, deletion, or incident APIs
    assert client.get("/api/admin/backups").status_code == 401
    assert client.post("/api/admin/backups/create", json={}).status_code == 401
    assert client.post("/api/admin/backups/1/restore", json={"confirm": True}).status_code == 401
    assert client.post("/api/admin/journeys/1/archive", json={"confirm": True}).status_code == 401
    assert client.post("/api/admin/journeys/1/restore", json={"confirm": True}).status_code == 401
    assert client.post("/api/admin/journeys/1/delete-permanent", json={"confirm_permanent_delete": True, "reason": "x"}).status_code == 401
    assert client.post("/api/admin/retention", json={"completed_retention_days": 30}).status_code == 401
    assert client.post("/api/journeys/1/complete", json={"confirm": True}).status_code == 401

    # Conductor cannot access Admin-only backup, archive, retention, or deletion APIs (403)
    client.post("/conductor/login", data={"username": "conductor", "password": "Conductor@2026"})
    assert client.get("/api/admin/backups").status_code == 403
    assert client.post("/api/admin/backups/create", json={}).status_code == 403
    assert client.post("/api/admin/journeys/1/archive", json={"confirm": True}).status_code == 403
    assert client.post("/api/admin/retention", json={"completed_retention_days": 30}).status_code == 403

    # 1. Existing passenger ST1001 creates a ticket on active journey 1, then completes journey 1
    comp_resp = client.post("/api/journeys/1/complete", json={"confirm": True})
    assert comp_resp.status_code == 200
    assert comp_resp.get_json()["status"] == "Completed"

    # 2. Completed journey cannot receive new tickets (409)
    blocked_tkt = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": "ST1001",
            "bus_id": 1,
            "route_id": 1,
            "journey_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Guntur Terminal",
            "passenger_count": 1,
            "boarding_confirmed": True,
        },
    )
    assert blocked_tkt.status_code == 409

    # 3. Same passenger ST1001 can start a new separate journey using their SAME permanent Reference ID
    new_trip_tkt = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": "ST1001",
            "bus_id": 1,
            "route_id": 1,
            "boarding_point": "Vijayawada Central",
            "destination": "Guntur Terminal",
            "passenger_count": 1,
            "passenger_category": "STREE_SHAKTI",
            "boarding_confirmed": True,
        },
    )
    assert new_trip_tkt.status_code == 201
    t_new = new_trip_tkt.get_json()["ticket"]
    assert t_new["reference_id"] == "ST1001"
    assert t_new["trip_id"] != "TRP-1042-001"

    # 4. Offline Sync deduplication: sending same client_op_id twice creates only ONE ticket
    op_payload = {
        "operations": [
            {
                "client_op_id": "OP-OFFLINE-TEST-001",
                "entity_type": "issue_ticket",
                "payload": {
                    "reference_id": "ST1005",
                    "bus_id": 1,
                    "route_id": 1,
                    "boarding_point": "Tadepalli",
                    "destination": "Guntur Terminal",
                    "passenger_count": 1,
                    "passenger_category": "GENERAL",
                },
            }
        ]
    }
    sync1 = client.post("/api/sync/push", json=op_payload)
    assert sync1.status_code == 200
    assert sync1.get_json()["results"][0]["status"] == "Synced"

    sync2 = client.post("/api/sync/push", json=op_payload)
    assert sync2.status_code == 200
    assert sync2.get_json()["results"][0]["status"] == "Duplicate Skipped"

    # 5. Admin logs in: test Backup creation, Safe Merge Recovery, Archiving, Restore, Retention & Incident Hold
    client.post("/admin/login", data={"username": "admin", "password": "SmartTransit@2026"})

    ov = client.get("/api/admin/dashboard-overview").get_json()
    assert ov["db_status"]["healthy"] is True
    assert ov["kpis"]["completed_journeys"] >= 1

    # Create Manual Backup & Scheduled Backup
    bkp1 = client.post("/api/admin/backups/create", json={"notes": "Test manual backup"})
    assert bkp1.status_code == 201
    bkp1_id = bkp1.get_json()["backup"]["id"]

    bkp_sched = client.post("/api/admin/backups/run-scheduled", json={"force": True})
    assert bkp_sched.status_code == 201

    # Register ST1006 AFTER backup1 so we verify Safe Merge Restore does NOT overwrite/delete ST1006
    client.post(
        "/api/passengers/register",
        json={
            "full_name": "After Backup Passenger",
            "age": 30,
            "mobile_number": "9000007777",
            "ec1_name": "EC One",
            "ec1_mobile": "9000007778",
            "ec2_name": "EC Two",
            "ec2_mobile": "9000007779",
            "consent_accepted": True,
        },
    )

    # Simulate data loss on journey 1's archive/deletion or verify merge restore preserves ST1006
    restore_res = client.post(
        f"/api/admin/backups/{bkp1_id}/restore",
        json={"confirm": True, "restore_mode": "merge"},
    )
    assert restore_res.status_code == 200
    assert restore_res.get_json()["safety_backup"]
    # ST1006 created after backup1 must STILL exist (never silently overwritten)
    st1006 = client.get("/api/passengers/search?ref_id=ST1006")
    assert st1006.status_code == 200

    # Archive completed journey 1 -> passenger ST1001 remains active & searchable
    arch_resp = client.post("/api/admin/journeys/1/archive", json={"confirm": True})
    assert arch_resp.status_code == 200
    assert arch_resp.get_json()["status"] == "Archived"
    assert client.get("/api/passengers/search?ref_id=ST1001").status_code == 200

    # Emergency Control Room retrieves archived journey with manifest, emergency contacts, driver & conductor
    ecr_archived = client.get("/api/admin/search?status=Archived&trip_id=TRP-1042-001").get_json()["journeys"]
    assert len(ecr_archived) == 1
    assert ecr_archived[0]["driver_name"]
    assert ecr_archived[0]["conductor_name"]
    assert len(ecr_archived[0]["passengers"]) >= 1
    assert len(ecr_archived[0]["passengers"][0]["emergency_contacts"]) == 2

    # Place active emergency incident with Legal Hold on archived journey TRP-1042-001 -> blocks permanent deletion
    inc_resp = client.post(
        "/api/admin/incidents",
        json={
            "trip_id": "TRP-1042-001",
            "incident_type": "Investigation Hold",
            "severity": "High",
            "description": "Hold for safety review",
            "legal_hold": True,
        },
    )
    assert inc_resp.status_code == 201
    inc_id = inc_resp.get_json()["incident"]["id"]

    blocked_del = client.post(
        "/api/admin/journeys/1/delete-permanent",
        json={"confirm_permanent_delete": True, "reason": "Cleanup test"},
    )
    assert blocked_del.status_code == 409

    # Restore archived journey back to Completed
    rest_j = client.post("/api/admin/journeys/1/restore", json={"confirm": True})
    assert rest_j.status_code == 200
    assert rest_j.get_json()["status"] == "Completed"

    # Resolve incident & release hold, re-archive, then permanent delete preserves passenger ST1001
    assert client.post(f"/api/admin/incidents/{inc_id}/status", json={"status": "Resolved", "legal_hold": False}).status_code == 200
    assert client.post("/api/admin/journeys/1/archive", json={"confirm": True}).status_code == 200
    del_ok = client.post(
        "/api/admin/journeys/1/delete-permanent",
        json={"confirm_permanent_delete": True, "reason": "Approved retention cleanup"},
    )
    assert del_ok.status_code == 200
    # Permanent passenger ST1001 and emergency contacts MUST still exist
    st1001_after = client.get("/api/passengers/search?ref_id=ST1001")
    assert st1001_after.status_code == 200
    assert len(st1001_after.get_json()["emergency_contacts"]) == 2

    # Retention settings update + audit log check
    ret_upd = client.post(
        "/api/admin/retention",
        json={
            "completed_retention_days": 120,
            "archived_retention_days": 730,
            "auto_backup_enabled": True,
            "auto_backup_interval_minutes": 30,
        },
    )
    assert ret_upd.status_code == 200
    audit_actions = {
        row["action_type"]
        for row in client.get("/api/admin/system-audit-logs").get_json()["logs"]
    }
    assert {
        "BACKUP_CREATED",
        "DATABASE_SAFE_MERGE_RESTORE",
        "JOURNEY_COMPLETED",
        "JOURNEY_ARCHIVED",
        "JOURNEY_RESTORED",
        "PERMANENT_DELETION_APPROVED",
        "RETENTION_SETTING_CHANGED",
    }.issubset(audit_actions)

    # DB connection failure handling returns clean status without crashing
    from database import check_db_health
    bad_health = check_db_health(str(tmp_path / "nonexistent_dir_xyz\x00" / "bad.db"))
    assert bad_health["healthy"] is False
