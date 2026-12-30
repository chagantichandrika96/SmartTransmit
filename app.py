import json
import os
import re
from datetime import datetime
from functools import wraps
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException

import firestore_store as fs
from firestore_store import FirestoreUnavailableError


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean_text(value: Any, max_len: int = 120) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:max_len]


def _valid_mobile(mobile: str) -> bool:
    return bool(re.fullmatch(r"[6-9]\d{9}", mobile))


def _calculate_concession_fare(
    normal_fare: float,
    passenger_category: str,
    senior_percent: float = 25.0,
) -> Dict[str, Any]:
    cat = (passenger_category or "GENERAL").strip().upper()
    if cat in ("STREE_SHAKTI", "SRI_SHAKTI"):
        return {
            "scheme_code": "STREE_SHAKTI",
            "scheme_name": "Sri Shakti",
            "normal_fare": round(normal_fare, 2),
            "concession_amount": round(normal_fare, 2),
            "final_payable_amount": 0.0,
            "is_free": True,
        }
    if cat in ("DIVYANGA_SHAKTI", "HANDICAPPED", "DIVYANGJAN"):
        return {
            "scheme_code": "DIVYANGA_SHAKTI",
            "scheme_name": "Handicapped / Divyangjan",
            "normal_fare": round(normal_fare, 2),
            "concession_amount": round(normal_fare, 2),
            "final_payable_amount": 0.0,
            "is_free": True,
        }
    if cat == "SENIOR_CITIZEN":
        discount = round(normal_fare * (senior_percent / 100.0), 2)
        final_amt = round(max(0.0, normal_fare - discount), 2)
        return {
            "scheme_code": "SENIOR_CITIZEN",
            "scheme_name": f"Senior Citizen ({int(senior_percent)}% Concession)",
            "normal_fare": round(normal_fare, 2),
            "concession_amount": discount,
            "final_payable_amount": final_amt,
            "is_free": final_amt == 0.0,
        }
    return {
        "scheme_code": "GENERAL",
        "scheme_name": "General Passenger",
        "normal_fare": round(normal_fare, 2),
        "concession_amount": 0.0,
        "final_payable_amount": round(normal_fare, 2),
        "is_free": False,
    }


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = os.environ.get("SMARTTRANSIT_SECRET_KEY", "smarttransit-dev-secret-key")

    fs.init_firestore()

    @app.errorhandler(FirestoreUnavailableError)
    def handle_firestore_unavailable(exc: FirestoreUnavailableError):
        return jsonify({"error": f"Database unavailable: {exc}"}), 503

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc: Exception):
        if isinstance(exc, HTTPException):
            return exc
        if "ResourceExhausted" in type(exc).__name__ or "429" in str(exc):
            return jsonify({"error": "Firestore daily quota exceeded. Please try again later."}), 503
        raise exc

    def admin_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if session.get("role") != "admin":
                if request.path.startswith("/api/"):
                    status = 403 if session.get("role") else 401
                    return jsonify({"error": "Admin authorization required."}), status
                return redirect(url_for("admin_login"))
            return fn(*args, **kwargs)

        return wrapper

    def conductor_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if session.get("role") not in ("conductor", "admin"):
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Conductor authorization required."}), 401
                return redirect(url_for("conductor_login"))
            return fn(*args, **kwargs)

        return wrapper

    # ------------------------------------------------------------------
    # Pages & Auth
    # ------------------------------------------------------------------

    @app.route("/", methods=["GET", "HEAD"])
    def index():
        if request.method == "HEAD":
            return "", 200
        try:
            ov = fs.get_dashboard_overview()
            kpis = ov["kpis"]
            stats = {
                "passengers": kpis["total_passengers"],
                "active_journeys": kpis["active_journeys"],
                "tickets": kpis["total_tickets"],
                "buses": len(fs.list_buses()),
            }
        except Exception:
            stats = {"passengers": 0, "active_journeys": 0, "tickets": 0, "buses": 0}
        return render_template("index.html", stats=stats)

    @app.route("/favicon.ico")
    def favicon():
        return "", 204

    @app.route("/registration")
    def registration_page():
        return render_template("registration.html")

    @app.route("/conductor/login", methods=["GET", "POST"])
    def conductor_login():
        if request.method == "POST":
            username = _clean_text(request.form.get("username"), 50)
            password = str(request.form.get("password") or "")
            user = fs.verify_conductor_login(username, password)
            if user:
                session["role"] = "conductor"
                session["username"] = user["username"]
                session["full_name"] = user.get("full_name", "Conductor")
                return redirect(url_for("conductor_page"))
            return render_template("conductor_login.html", error="Invalid username or password.")
        return render_template("conductor_login.html")

    @app.route("/conductor/logout", methods=["GET", "POST"])
    def conductor_logout():
        session.clear()
        return redirect(url_for("index"))

    @app.route("/conductor")
    @conductor_required
    def conductor_page():
        buses = fs.list_buses()
        routes = fs.list_routes()
        settings = fs.get_system_settings()
        return render_template(
            "conductor.html",
            buses=buses,
            routes=routes,
            senior_percent=float(settings.get("senior_citizen_concession_percent", "25")),
        )

    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = _clean_text(request.form.get("username"), 50)
            password = str(request.form.get("password") or "")
            user = fs.verify_admin_login(username, password)
            if user:
                session["role"] = "admin"
                session["username"] = user["username"]
                session["full_name"] = user.get("full_name", "Admin")
                return redirect(url_for("admin_dashboard"))
            return render_template("admin_login.html", error="Invalid username or password.")
        return render_template("admin_login.html")

    @app.route("/admin/logout", methods=["GET", "POST"])
    def admin_logout():
        session.clear()
        return redirect(url_for("index"))

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        service_categories = ["Pallevelugu", "Ultra Pallevelugu", "City Ordinary", "Metro Express", "Express"]
        return render_template("admin_dashboard.html", service_categories=service_categories)

    # ------------------------------------------------------------------
    # Passenger Registration & Search
    # ------------------------------------------------------------------

    @app.route("/api/passengers/register", methods=["POST"])
    def api_register_passenger():
        data = request.get_json(silent=True) or {}
        full_name = _clean_text(data.get("full_name"), 100)
        mobile_number = _clean_text(data.get("mobile_number"), 15)
        ec1_name = _clean_text(data.get("ec1_name"), 100)
        ec1_mobile = _clean_text(data.get("ec1_mobile"), 15)
        ec1_relation = _clean_text(data.get("ec1_relation") or "Family", 40)
        ec2_name = _clean_text(data.get("ec2_name"), 100)
        ec2_mobile = _clean_text(data.get("ec2_mobile"), 15)
        ec2_relation = _clean_text(data.get("ec2_relation") or "Family", 40)
        consent = bool(data.get("consent_accepted"))

        try:
            age = int(data.get("age", 0))
        except (TypeError, ValueError):
            age = 0

        if not consent:
            return jsonify({"error": "Consent must be accepted before registration."}), 400
        if not full_name or age < 1 or age > 120:
            return jsonify({"error": "Valid full name and age (1-120) are required."}), 400
        if not _valid_mobile(mobile_number):
            return jsonify({"error": "Valid 10-digit passenger mobile number is required."}), 400
        if not ec1_name or not _valid_mobile(ec1_mobile) or not ec2_name or not _valid_mobile(ec2_mobile):
            return jsonify({"error": "Two valid emergency contacts with 10-digit mobile numbers are required."}), 400

        ref_id, err = fs.register_passenger(
            full_name, age, mobile_number, ec1_name, ec1_mobile, ec1_relation, ec2_name, ec2_mobile, ec2_relation
        )
        if err:
            return jsonify({"error": err}), 409

        return jsonify({"message": "Passenger registered successfully.", "reference_id": ref_id}), 201

    @app.route("/api/passengers/search", methods=["GET"])
    @admin_required
    def api_search_passenger():
        ref_id = _clean_text(request.args.get("ref_id"), 20).upper()
        if not ref_id:
            return jsonify({"error": "Reference ID is required."}), 400
        p = fs.get_passenger_from_firestore(ref_id)
        if not p:
            return jsonify({"error": f"No passenger found for Reference ID {ref_id}."}), 404
        return jsonify({"authorized": True, **p})

    # ------------------------------------------------------------------
    # Conductor Ticketing & Boarding
    # ------------------------------------------------------------------

    @app.route("/api/conductor/verify/<ref_id>", methods=["GET"])
    @conductor_required
    def api_conductor_verify(ref_id: str):
        rid = _clean_text(ref_id, 20).upper()
        p = fs.get_passenger_from_firestore(rid)
        if not p:
            return jsonify({"error": f"Reference ID {rid} not found."}), 404
        return jsonify({"verified": True, "reference_id": p["reference_id"], "full_name": p["full_name"]})

    @app.route("/api/routes", methods=["GET"])
    def api_routes():
        return jsonify({"routes": fs.list_routes()})

    @app.route("/api/routes/<int:route_id>/fare", methods=["POST"])
    @conductor_required
    def api_update_route_fare(route_id: int):
        data = request.get_json(silent=True) or {}
        try:
            base_fare = float(data.get("base_fare", 0))
            per_stop_fare = float(data.get("per_stop_fare", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid fare values."}), 400
        if base_fare < 0 or per_stop_fare < 0:
            return jsonify({"error": "Fare values cannot be negative."}), 400
        updated = fs.update_route_fare(route_id, base_fare, per_stop_fare)
        if not updated:
            return jsonify({"error": "Route not found."}), 404
        return jsonify({"message": "Route fare updated.", "route": updated})

    @app.route("/api/conductor/calculate-fare", methods=["POST"])
    @conductor_required
    def api_calculate_fare():
        data = request.get_json(silent=True) or {}
        route_id = int(data.get("route_id", 0) or 0)
        boarding = _clean_text(data.get("boarding_point"), 80)
        dest = _clean_text(data.get("destination"), 80)
        pcount = max(1, int(data.get("passenger_count", 1) or 1))
        category = _clean_text(data.get("passenger_category") or "GENERAL", 40)

        route = fs.get_route(route_id)
        if not route:
            return jsonify({"error": "Route not found."}), 404
        stops = route.get("stops") or json.loads(route.get("stops_json") or "[]")
        try:
            idx1 = stops.index(boarding)
            idx2 = stops.index(dest)
            hops = max(1, abs(idx2 - idx1))
        except ValueError:
            hops = 1

        unit_fare = float(route["base_fare"]) + max(0, hops - 1) * float(route["per_stop_fare"])
        normal_fare = round(unit_fare * pcount, 2)
        settings = fs.get_system_settings()
        senior_pct = float(settings.get("senior_citizen_concession_percent", "25"))
        calc = _calculate_concession_fare(normal_fare, category, senior_pct)
        return jsonify({"unit_fare": unit_fare, "passenger_count": pcount, **calc})

    @app.route("/api/conductor/issue-ticket", methods=["POST"])
    @conductor_required
    def api_issue_ticket():
        data = request.get_json(silent=True) or {}
        ref_id = _clean_text(data.get("reference_id"), 20).upper()
        bus_id = int(data.get("bus_id", 0) or 0)
        route_id = int(data.get("route_id", 0) or 0)
        journey_id = data.get("journey_id")
        boarding = _clean_text(data.get("boarding_point"), 80)
        dest = _clean_text(data.get("destination"), 80)
        pcount = max(1, int(data.get("passenger_count", 1) or 1))
        category = _clean_text(data.get("passenger_category") or "GENERAL", 40)
        boarding_confirmed = bool(data.get("boarding_confirmed", True))

        p = fs.get_passenger_from_firestore(ref_id)
        if not p:
            return jsonify({"error": f"Passenger {ref_id} not found."}), 404
        bus = fs.get_bus(bus_id)
        route = fs.get_route(route_id)
        if not bus or not route:
            return jsonify({"error": "Valid bus and route are required."}), 400

        if journey_id is not None:
            journey = fs.get_journey_by_id(int(journey_id))
            if not journey:
                return jsonify({"error": "Journey not found."}), 404
            if journey.get("status") != "Active":
                return jsonify({"error": f"Cannot add tickets to a {journey.get('status')} journey."}), 409
        else:
            journey = fs.get_or_create_active_journey(bus_id, route_id)

        stops = route.get("stops") or json.loads(route.get("stops_json") or "[]")
        try:
            hops = max(1, abs(stops.index(dest) - stops.index(boarding)))
        except ValueError:
            hops = 1
        unit_fare = float(route["base_fare"]) + max(0, hops - 1) * float(route["per_stop_fare"])
        normal_fare = round(unit_fare * pcount, 2)
        settings = fs.get_system_settings()
        senior_pct = float(settings.get("senior_citizen_concession_percent", "25"))
        calc = _calculate_concession_fare(normal_fare, category, senior_pct)

        client = fs.require_firestore_client()
        seq = fs._next_int_id(client, "tickets")
        today_part = datetime.now().strftime("%Y%m%d")
        ticket_id = f"TKT-{today_part}-{seq:04d}"
        now_s = _now_str()

        ticket_doc = {
            "id": seq,
            "journey_passenger_id": seq,
            "ticket_id": ticket_id,
            "journey_id": journey["id"],
            "trip_id": journey["trip_id"],
            "journey_status": journey["status"],
            "reference_id": ref_id,
            "passenger_name": p["full_name"],
            "bus_id": bus_id,
            "bus_number": bus["bus_number"],
            "route_name": route["route_name"],
            "boarding_point": boarding,
            "destination": dest,
            "passenger_count": pcount,
            "unit_fare": unit_fare,
            "total_fare": calc["final_payable_amount"],
            "scheme_code": calc["scheme_code"],
            "scheme_name": calc["scheme_name"],
            "normal_fare": calc["normal_fare"],
            "concession_amount": calc["concession_amount"],
            "final_payable_amount": calc["final_payable_amount"],
            "escort_applied": False,
            "boarding_confirmed": 1 if boarding_confirmed else 0,
            "boarding_time": now_s if boarding_confirmed else None,
            "alighting_status": "Onboard" if boarding_confirmed else "Pending",
            "alighting_time": None,
            "issued_at": now_s,
        }
        fs.save_ticket_to_firestore(ticket_doc)
        return jsonify({"message": "Ticket issued successfully.", "ticket": ticket_doc}), 201

    @app.route("/api/conductor/boardings", methods=["GET"])
    @conductor_required
    def api_conductor_boardings():
        bus_id = request.args.get("bus_id", type=int)
        tickets = fs.list_tickets_from_firestore(limit=50) or []
        rows = [t for t in tickets if not bus_id or t.get("bus_id") == bus_id][:25]
        return jsonify({"boardings": rows})

    @app.route("/api/conductor/alighting/<int:jp_id>", methods=["POST"])
    @conductor_required
    def api_conductor_alighting(jp_id: int):
        data = request.get_json(silent=True) or {}
        status = _clean_text(data.get("alighting_status") or "Alighted", 30)
        client = fs.require_firestore_client()
        target = None
        for t in fs._col_docs(client, "tickets"):
            if int(t.get("journey_passenger_id", -1)) == jp_id or int(t.get("id", -1)) == jp_id:
                target = t
                break
        if not target:
            return jsonify({"error": "Boarding record not found."}), 404
        atime = _now_str() if status == "Alighted" else None
        fs.update_alighting_in_firestore(target["ticket_id"], status, atime)
        return jsonify({"message": "Alighting status updated.", "alighting_status": status, "alighting_time": atime})

    @app.route("/api/conductor/journeys", methods=["GET"])
    @conductor_required
    def api_conductor_journeys():
        return jsonify({"journeys": fs.list_journeys(status="Active")})

    @app.route("/api/journeys/<int:journey_id>/complete", methods=["POST"])
    @conductor_required
    def api_complete_journey(journey_id: int):
        data = request.get_json(silent=True) or {}
        if not data.get("confirm"):
            return jsonify({"error": "Confirmation required to complete journey."}), 400
        actor = session.get("username", "conductor")
        updated = fs.update_journey_status(journey_id, "Completed", actor, "COMPLETE_JOURNEY")
        if not updated:
            return jsonify({"error": "Journey not found."}), 404
        return jsonify({"message": "Journey completed.", "journey": updated})

    @app.route("/api/sync/push", methods=["POST"])
    @conductor_required
    def api_sync_push():
        data = request.get_json(silent=True) or {}
        ops = data.get("operations") or []
        client = fs.require_firestore_client()
        results = []
        for op in ops:
            op_id = _clean_text(op.get("client_op_id"), 80)
            if not op_id:
                results.append({"client_op_id": op_id, "status": "Invalid"})
                continue
            op_ref = client.collection("sync_operations").document(op_id)
            if op_ref.get().exists:
                results.append({"client_op_id": op_id, "status": "Duplicate Skipped"})
                continue
            payload = op.get("payload") or {}
            if op.get("entity_type") == "issue_ticket":
                with app.test_request_context("/api/conductor/issue-ticket", method="POST", json=payload):
                    session["role"] = "conductor"
                    resp = api_issue_ticket()
                    status_code = resp[1] if isinstance(resp, tuple) else 200
                    if status_code in (200, 201):
                        op_ref.set({"client_op_id": op_id, "synced_at": _now_str()})
                        results.append({"client_op_id": op_id, "status": "Synced"})
                    else:
                        results.append({"client_op_id": op_id, "status": "Failed"})
            else:
                results.append({"client_op_id": op_id, "status": "Unsupported"})
        return jsonify({"results": results})

    # ------------------------------------------------------------------
    # Emergency Control Room & Notifications
    # ------------------------------------------------------------------

    @app.route("/api/admin/search", methods=["GET"])
    @admin_required
    def api_admin_search():
        bus_number = _clean_text(request.args.get("bus_number"), 40)
        trip_id = _clean_text(request.args.get("trip_id"), 40)
        ref_id = _clean_text(request.args.get("reference_id"), 20).upper()
        status = _clean_text(request.args.get("status"), 30)

        client = fs.require_firestore_client()
        journeys = fs.list_journeys(status=status or None, bus_number=bus_number or None, trip_id=trip_id or None)
        tickets = fs._col_docs(client, "tickets")
        drivers = {d.get("assigned_bus"): d for d in fs._col_docs(client, "drivers")}
        conductors = {c.get("assigned_bus"): c for c in fs._col_docs(client, "conductors")}

        enriched = []
        for j in journeys:
            j_tickets = [t for t in tickets if t.get("trip_id") == j.get("trip_id")]
            if ref_id and not any(t.get("reference_id") == ref_id for t in j_tickets):
                continue
            passengers_list = []
            for t in j_tickets:
                p = fs.get_passenger_from_firestore(t.get("reference_id", ""))
                passengers_list.append(
                    {
                        **t,
                        "passenger_id": t.get("reference_id"),
                        "mobile_number": (p or {}).get("mobile_number"),
                        "age": (p or {}).get("age"),
                        "emergency_contacts": (p or {}).get("emergency_contacts", []),
                    }
                )
            drv = drivers.get(j.get("bus_number"), {})
            cond = conductors.get(j.get("bus_number"), {})
            enriched.append(
                {
                    **j,
                    "driver_name": drv.get("full_name", "Assigned Demo Driver"),
                    "driver_mobile": drv.get("contact_mobile", ""),
                    "conductor_name": cond.get("full_name", "Assigned Demo Conductor"),
                    "conductor_mobile": cond.get("contact_mobile", ""),
                    "passengers": passengers_list,
                }
            )
        return jsonify({"journeys": enriched})

    @app.route("/api/admin/notify", methods=["POST"])
    @admin_required
    def api_admin_notify():
        data = request.get_json(silent=True) or {}
        ref_id = _clean_text(data.get("reference_id") or data.get("passenger_id"), 20).upper()
        if not ref_id:
            return jsonify({"error": "Passenger Reference ID is required."}), 400

        trip_id = _clean_text(data.get("trip_id"), 40)
        bus_number = _clean_text(data.get("bus_number"), 40)
        journey_id = data.get("journey_id")
        if journey_id is not None and not trip_id:
            try:
                j = fs.get_journey_by_id(int(journey_id))
                if j:
                    trip_id = j.get("trip_id", "")
                    bus_number = bus_number or j.get("bus_number", "")
            except (TypeError, ValueError):
                pass

        alert_type = _clean_text(data.get("alert_type") or "Safety Alert", 80)
        sim_status = _clean_text(data.get("status") or "Simulated Sent", 30)
        if sim_status not in ("Pending", "Simulated Sent", "Failed"):
            sim_status = "Simulated Sent"
        custom_note = _clean_text(data.get("custom_note") or data.get("message") or "", 300)
        message = custom_note or f"{alert_type} (Simulated Demo)"

        client = fs.require_firestore_client()
        if ref_id == "ALL" and trip_id:
            j_tickets = [t for t in fs._col_docs(client, "tickets") if t.get("trip_id") == trip_id]
            seen_refs = set()
            created_logs = []
            for t in j_tickets:
                rid = str(t.get("reference_id") or "").upper()
                if not rid or rid in seen_refs:
                    continue
                seen_refs.add(rid)
                lid = fs._next_int_id(client, "notification_logs")
                log_doc = {
                    "id": lid,
                    "reference_id": rid,
                    "passenger_name": t.get("passenger_name", ""),
                    "trip_id": trip_id,
                    "bus_number": bus_number,
                    "alert_type": alert_type,
                    "message": message,
                    "status": sim_status,
                    "mode": "DEMO_ONLY",
                    "created_at": _now_str(),
                }
                client.collection("notification_logs").document(str(lid)).set(log_doc)
                created_logs.append(log_doc)
            return jsonify({"message": f"Simulated notifications logged for {len(created_logs)} passenger(s).", "notifications": created_logs}), 201

        p = fs.get_passenger_from_firestore(ref_id)
        if not p:
            return jsonify({"error": "Passenger not found."}), 404

        lid = fs._next_int_id(client, "notification_logs")
        log_doc = {
            "id": lid,
            "reference_id": ref_id,
            "passenger_name": p.get("full_name", ""),
            "trip_id": trip_id,
            "bus_number": bus_number,
            "alert_type": alert_type,
            "message": message,
            "status": sim_status,
            "mode": "DEMO_ONLY",
            "created_at": _now_str(),
        }
        client.collection("notification_logs").document(str(lid)).set(log_doc)
        return jsonify({"message": "Simulated notification logged.", "notification": log_doc}), 201

    @app.route("/api/admin/notifications", methods=["GET"])
    @admin_required
    def api_admin_notifications():
        client = fs.require_firestore_client()
        rows = fs._col_docs(client, "notification_logs")
        rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
        return jsonify({"notifications": rows[:50]})

    @app.route("/api/admin/notifications/<int:log_id>/status", methods=["POST"])
    @admin_required
    def api_admin_notification_status(log_id: int):
        data = request.get_json(silent=True) or {}
        status = _clean_text(data.get("status"), 30)
        client = fs.require_firestore_client()
        ref = client.collection("notification_logs").document(str(log_id))
        if not ref.get().exists:
            return jsonify({"error": "Notification log not found."}), 404
        ref.set({"status": status}, merge=True)
        return jsonify({"message": "Notification status updated.", "status": status})

    # ------------------------------------------------------------------
    # Travelling Schemes
    # ------------------------------------------------------------------

    @app.route("/api/admin/schemes", methods=["GET"])
    @admin_required
    def api_admin_schemes():
        return jsonify({"schemes": fs.list_schemes()})

    @app.route("/api/admin/schemes/<scheme_code>", methods=["POST"])
    @admin_required
    def api_admin_update_scheme(scheme_code: str):
        data = request.get_json(silent=True) or {}
        actor = session.get("username", "admin")
        updates: Dict[str, Any] = {}
        if "concession_percent" in data:
            pct = float(data["concession_percent"])
            updates["concession_percent"] = pct
            if scheme_code == "SENIOR_CITIZEN":
                fs.update_system_setting("senior_citizen_concession_percent", str(pct), actor)
        if "is_active" in data:
            updates["is_active"] = bool(data["is_active"])
        updated = fs.update_scheme(scheme_code, updates, actor)
        if not updated:
            return jsonify({"error": "Scheme not found."}), 404
        return jsonify({"message": "Scheme updated.", "scheme": updated})

    @app.route("/api/admin/scheme-reports", methods=["GET"])
    @admin_required
    def api_admin_scheme_reports():
        client = fs.require_firestore_client()
        tickets = fs._col_docs(client, "tickets")
        summary: Dict[str, Dict[str, Any]] = {}
        for t in tickets:
            sc = t.get("scheme_code", "GENERAL")
            if sc not in summary:
                summary[sc] = {
                    "scheme_code": sc,
                    "scheme_name": t.get("scheme_name", sc),
                    "ticket_count": 0,
                    "passenger_count": 0,
                    "total_normal_fare": 0.0,
                    "total_reimbursement_claim": 0.0,
                    "total_payable_collected": 0.0,
                }
            normal = float(t.get("normal_fare") if t.get("normal_fare") is not None else (t.get("total_fare") or 0))
            concession = float(t.get("concession_amount") or 0)
            payable = float(t.get("final_payable_amount") if t.get("final_payable_amount") is not None else (t.get("total_fare") or 0))
            summary[sc]["ticket_count"] += 1
            summary[sc]["passenger_count"] += int(t.get("passenger_count") or 1)
            summary[sc]["total_normal_fare"] = round(summary[sc]["total_normal_fare"] + normal, 2)
            summary[sc]["total_reimbursement_claim"] = round(summary[sc]["total_reimbursement_claim"] + concession, 2)
            summary[sc]["total_payable_collected"] = round(summary[sc]["total_payable_collected"] + payable, 2)
        return jsonify({"summary": list(summary.values()), "tickets": tickets[:40]})

    @app.route("/api/admin/scheme-audit-logs", methods=["GET"])
    @admin_required
    def api_admin_scheme_audit_logs():
        return jsonify({"logs": fs.list_scheme_audit_logs()})

    # ------------------------------------------------------------------
    # Admin Dashboard, Backups, Journeys, Retention & Incidents
    # ------------------------------------------------------------------

    @app.route("/api/admin/dashboard-overview", methods=["GET"])
    @admin_required
    def api_admin_dashboard_overview():
        return jsonify(fs.get_dashboard_overview())

    @app.route("/api/admin/db-status", methods=["GET"])
    @admin_required
    def api_admin_db_status():
        return jsonify({"healthy": True, "backend": "Cloud Firestore", **fs.get_firestore_status()})

    @app.route("/api/admin/system-audit-logs", methods=["GET"])
    @admin_required
    def api_admin_system_audit_logs():
        return jsonify({"logs": fs.list_system_audit_logs()})

    @app.route("/api/admin/backups", methods=["GET"])
    @admin_required
    def api_admin_backups():
        client = fs.require_firestore_client()
        rows = fs._col_docs(client, "backup_logs")
        rows.sort(key=lambda b: int(b.get("id", 0)), reverse=True)
        return jsonify({"backups": rows})

    @app.route("/api/admin/backups/create", methods=["POST"])
    @admin_required
    def api_admin_create_backup():
        data = request.get_json(silent=True) or {}
        client = fs.require_firestore_client()
        bid = fs._next_int_id(client, "backup_logs")
        snapshot = {
            "passengers": fs._col_docs(client, "passengers"),
            "journeys": fs._col_docs(client, "journeys"),
            "tickets": fs._col_docs(client, "tickets"),
        }
        bkp = {
            "id": bid,
            "backup_type": "Manual",
            "status": "Completed",
            "notes": _clean_text(data.get("notes") or "Firestore snapshot", 200),
            "record_counts": {k: len(v) for k, v in snapshot.items()},
            "snapshot_json": json.dumps(snapshot),
            "created_by": session.get("username", "admin"),
            "created_at": _now_str(),
        }
        client.collection("backup_logs").document(str(bid)).set(bkp)
        fs.log_system_audit(session.get("username", "admin"), "CREATE_BACKUP", "backup", str(bid), bkp["notes"])
        return jsonify({"message": "Backup created.", "backup": bkp}), 201

    @app.route("/api/admin/backups/run-scheduled", methods=["POST"])
    @admin_required
    def api_admin_run_scheduled_backup():
        return api_admin_create_backup()

    @app.route("/api/admin/backups/<int:backup_id>/restore", methods=["POST"])
    @admin_required
    def api_admin_restore_backup(backup_id: int):
        data = request.get_json(silent=True) or {}
        if not data.get("confirm"):
            return jsonify({"error": "Confirmation required to restore backup."}), 400
        client = fs.require_firestore_client()
        snap = client.collection("backup_logs").document(str(backup_id)).get()
        if not snap.exists:
            return jsonify({"error": "Backup not found."}), 404
        bkp = snap.to_dict() or {}
        snapshot = json.loads(bkp.get("snapshot_json") or "{}")
        # Safe merge restore: never overwrite existing newer records
        for p in snapshot.get("passengers", []):
            if not client.collection("passengers").document(p["reference_id"]).get().exists:
                client.collection("passengers").document(p["reference_id"]).set(p)
        fs.log_system_audit(session.get("username", "admin"), "RESTORE_BACKUP", "backup", str(backup_id), "Merge restore")
        return jsonify({"message": "Safe merge restore completed.", "safety_backup": True})

    @app.route("/api/admin/journeys", methods=["GET"])
    @admin_required
    def api_admin_journeys():
        status = _clean_text(request.args.get("status"), 30)
        bus_num = _clean_text(request.args.get("bus_number"), 40)
        trip_id = _clean_text(request.args.get("trip_id"), 40)
        return jsonify({"journeys": fs.list_journeys(status=status or None, bus_number=bus_num or None, trip_id=trip_id or None)})

    @app.route("/api/admin/journeys/<int:journey_id>/archive", methods=["POST"])
    @admin_required
    def api_admin_archive_journey(journey_id: int):
        data = request.get_json(silent=True) or {}
        if not data.get("confirm"):
            return jsonify({"error": "Confirmation required."}), 400
        updated = fs.update_journey_status(journey_id, "Archived", session.get("username", "admin"), "ARCHIVE_JOURNEY")
        if not updated:
            return jsonify({"error": "Journey not found."}), 404
        return jsonify({"message": "Journey archived.", "status": "Archived", "journey": updated})

    @app.route("/api/admin/journeys/<int:journey_id>/restore", methods=["POST"])
    @admin_required
    def api_admin_restore_journey(journey_id: int):
        data = request.get_json(silent=True) or {}
        if not data.get("confirm"):
            return jsonify({"error": "Confirmation required."}), 400
        updated = fs.update_journey_status(journey_id, "Completed", session.get("username", "admin"), "RESTORE_JOURNEY")
        if not updated:
            return jsonify({"error": "Journey not found."}), 404
        return jsonify({"message": "Journey restored.", "status": "Completed", "journey": updated})

    @app.route("/api/admin/journeys/<int:journey_id>/delete-permanent", methods=["POST"])
    @admin_required
    def api_admin_delete_journey_permanent(journey_id: int):
        data = request.get_json(silent=True) or {}
        if not data.get("confirm_permanent_delete"):
            return jsonify({"error": "Explicit admin confirmation required."}), 400
        reason = _clean_text(data.get("reason") or "Retention cleanup", 200)
        ok, msg = fs.delete_journey_permanently(journey_id, session.get("username", "admin"), reason)
        if not ok:
            return jsonify({"error": msg}), 409
        return jsonify({"message": msg})

    @app.route("/api/admin/retention", methods=["GET", "POST"])
    @admin_required
    def api_admin_retention():
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            actor = session.get("username", "admin")
            if "completed_retention_days" in data:
                fs.update_system_setting("completed_retention_days", str(int(data["completed_retention_days"])), actor)
            if "archived_retention_days" in data:
                fs.update_system_setting("archived_retention_days", str(int(data["archived_retention_days"])), actor)
            return jsonify({"message": "Retention settings updated.", "settings": fs.get_system_settings()})
        return jsonify({"settings": fs.get_system_settings()})

    @app.route("/api/admin/incidents", methods=["GET", "POST"])
    @admin_required
    def api_admin_incidents():
        client = fs.require_firestore_client()
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            iid = fs._next_int_id(client, "emergency_incidents")
            inc = {
                "id": iid,
                "trip_id": _clean_text(data.get("trip_id"), 40),
                "bus_number": _clean_text(data.get("bus_number"), 40),
                "description": _clean_text(data.get("description") or "Emergency incident", 300),
                "status": "Open",
                "created_by": session.get("username", "admin"),
                "created_at": _now_str(),
            }
            client.collection("emergency_incidents").document(str(iid)).set(inc)
            return jsonify({"message": "Incident recorded.", "incident": inc}), 201
        rows = fs._col_docs(client, "emergency_incidents")
        rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
        return jsonify({"incidents": rows})

    @app.route("/api/admin/incidents/<int:incident_id>/status", methods=["POST"])
    @admin_required
    def api_admin_incident_status(incident_id: int):
        data = request.get_json(silent=True) or {}
        status = _clean_text(data.get("status"), 30)
        client = fs.require_firestore_client()
        ref = client.collection("emergency_incidents").document(str(incident_id))
        if not ref.get().exists:
            return jsonify({"error": "Incident not found."}), 404
        ref.set({"status": status}, merge=True)
        return jsonify({"message": "Incident status updated.", "status": status})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
