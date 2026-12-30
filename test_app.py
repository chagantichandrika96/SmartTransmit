import pytest

import firestore_store as fs
from app import create_app


class _FakeSnap:
    def __init__(self, data):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class _FakeDocRef:
    def __init__(self, store, col, doc_id):
        self.store = store
        self.col = col
        self.doc_id = str(doc_id)

    def set(self, data, merge=False):
        bucket = self.store.setdefault(self.col, {})
        if merge and self.doc_id in bucket:
            bucket[self.doc_id].update(data)
        else:
            bucket[self.doc_id] = dict(data)

    def get(self):
        return _FakeSnap(self.store.get(self.col, {}).get(self.doc_id))

    def delete(self):
        self.store.get(self.col, {}).pop(self.doc_id, None)


class _FakeCol:
    def __init__(self, store, name):
        self.store = store
        self.name = name

    def document(self, doc_id):
        return _FakeDocRef(self.store, self.name, doc_id)

    def stream(self):
        return [_FakeSnap(v) for v in self.store.get(self.name, {}).values()]


class FakeFirestoreClient:
    def __init__(self):
        self.store = {}

    def collection(self, name):
        return _FakeCol(self.store, name)


@pytest.fixture()
def client():
    fake = FakeFirestoreClient()
    fs.set_firestore_client_for_testing(fake)
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c
    fs.set_firestore_client_for_testing(None)


def test_complete_firestore_workflows(client):
    # 1. Public pages, favicon, unknown route & registration
    assert client.get("/").status_code == 200
    assert client.get("/favicon.ico").status_code == 204
    assert client.get("/nonexistent-route").status_code == 404
    reg = client.post(
        "/api/passengers/register",
        json={
            "full_name": "Demo Passenger One",
            "age": 26,
            "mobile_number": "9000001111",
            "ec1_name": "Contact One",
            "ec1_mobile": "9000002222",
            "ec2_name": "Contact Two",
            "ec2_mobile": "9000003333",
            "consent_accepted": True,
        },
    )
    assert reg.status_code == 201
    ref_id = reg.get_json()["reference_id"]
    assert ref_id.startswith("ST")

    # 2. Unauthorized access to passenger search & admin APIs blocked
    assert client.get(f"/api/passengers/search?ref_id={ref_id}").status_code == 401
    assert client.get("/api/admin/dashboard-overview").status_code == 401

    # 3. Conductor login, verify passenger, calculate fare, issue ticket, boarding & alighting
    assert client.post("/conductor/login", data={"username": "conductor", "password": "Conductor@2026"}).status_code == 302
    ver = client.get(f"/api/conductor/verify/{ref_id}")
    assert ver.status_code == 200
    assert ver.get_json()["reference_id"] == ref_id

    for cat in ("GENERAL", "STREE_SHAKTI", "DIVYANGA_SHAKTI", "SENIOR_CITIZEN"):
        tkt = client.post(
            "/api/conductor/issue-ticket",
            json={
                "reference_id": ref_id,
                "bus_id": 1,
                "route_id": 1,
                "boarding_point": "Vijayawada Central",
                "destination": "Guntur Terminal",
                "passenger_count": 1,
                "passenger_category": cat,
                "boarding_confirmed": True,
            },
        )
        assert tkt.status_code == 201
        t_data = tkt.get_json()["ticket"]
        if cat in ("STREE_SHAKTI", "DIVYANGA_SHAKTI"):
            assert t_data["final_payable_amount"] == 0.0

    boardings = client.get("/api/conductor/boardings").get_json()["boardings"]
    assert len(boardings) == 4
    jp_id = boardings[0]["journey_passenger_id"]
    assert client.post(f"/api/conductor/alighting/{jp_id}", json={"alighting_status": "Alighted"}).status_code == 200

    # Complete journey and verify new tickets are blocked on completed journey
    jid = boardings[0]["journey_id"]
    assert client.post(f"/api/journeys/{jid}/complete", json={"confirm": True}).status_code == 200
    blocked = client.post(
        "/api/conductor/issue-ticket",
        json={
            "reference_id": ref_id,
            "bus_id": 1,
            "route_id": 1,
            "journey_id": jid,
            "boarding_point": "Vijayawada Central",
            "destination": "Guntur Terminal",
        },
    )
    assert blocked.status_code == 409

    # 4. Admin login, Control Room search, Emergency Contacts, Dashboard KPIs, Archive & Backup
    assert client.post("/admin/login", data={"username": "admin", "password": "SmartTransit@2026"}).status_code == 302
    assert client.get("/admin").status_code == 200
    p_full = client.get(f"/api/passengers/search?ref_id={ref_id}").get_json()
    assert len(p_full["emergency_contacts"]) == 2

    ecr = client.get(f"/api/admin/search?reference_id={ref_id}").get_json()["journeys"]
    assert len(ecr) == 1
    assert len(ecr[0]["passengers"][0]["emergency_contacts"]) == 2

    ov = client.get("/api/admin/dashboard-overview").get_json()
    assert ov["kpis"]["total_passengers"] == 1
    assert ov["kpis"]["total_tickets"] == 4
    assert ov["kpis"]["completed_journeys"] == 1

    bkp = client.post("/api/admin/backups/create", json={"notes": "Test"}).get_json()["backup"]
    assert client.post(f"/api/admin/backups/{bkp['id']}/restore", json={"confirm": True}).status_code == 200
    assert client.post(f"/api/admin/journeys/{jid}/archive", json={"confirm": True}).status_code == 200
    assert client.post(f"/api/admin/journeys/{jid}/restore", json={"confirm": True}).status_code == 200

    # 5. Simulated emergency notification (frontend payload format)
    notif = client.post(
        "/api/admin/notify",
        json={
            "journey_id": jid,
            "passenger_id": ref_id,
            "alert_type": "Breakdown / Delay",
            "status": "Simulated Sent",
            "custom_note": "Demo alert",
        },
    )
    assert notif.status_code == 201
    assert notif.get_json()["notification"]["reference_id"] == ref_id

    # 6. Scheme update & audit log columns
    upd = client.post("/api/admin/schemes/SENIOR_CITIZEN", json={"concession_percent": 30})
    assert upd.status_code == 200
    logs = client.get("/api/admin/scheme-audit-logs").get_json()["logs"]
    assert len(logs) >= 1
    latest = logs[0]
    assert latest["actor_username"] == "admin"
    assert latest["action_type"] == "UPDATE_SCHEME"
    assert latest["target_entity"] == "SENIOR_CITIZEN"
    assert "25" in latest["old_value"]
    assert "30" in latest["new_value"]
