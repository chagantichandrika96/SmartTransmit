"""
SmartTransit - Passenger Safety and Emergency Management System
Flask backend application with SQLite persistence, session-based admin authentication,
conductor ETM ticketing, and simulated emergency notification workflows.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from functools import wraps
from typing import Any, Callable, Dict, List, Optional, Tuple

from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from database import (
    generate_next_reference_id,
    generate_ticket_id,
    generate_trip_id,
    get_connection,
    init_db,
)

NAME_REGEX = re.compile(r"^[A-Za-z][A-Za-z\s.\-']{1,78}$")
MOBILE_REGEX = re.compile(r"^[6-9]\d{9}$")
REF_ID_REGEX = re.compile(r"^ST\d{4,}$")
VALID_SCHEMES = {"STREE_SHAKTI", "DIVYANGA_SHAKTI", "SENIOR_CITIZEN"}
VALID_SERVICE_CATEGORIES = [
    "Pallevelugu",
    "Ultra Pallevelugu",
    "City Ordinary",
    "Metro Express",
    "Express",
    "Metro Deluxe",
    "Express AC",
    "Super Luxury",
]

PASSENGER_CATEGORIES = {
    "GENERAL": "General Passenger",
    "STREE_SHAKTI": "Sri Shakti",
    "DIVYANGA_SHAKTI": "Handicapped / Divyangjan",
    "SENIOR_CITIZEN": "Senior Citizen",
}

CATEGORY_ALIASES = {
    "GENERAL": "GENERAL",
    "GENERAL PASSENGER": "GENERAL",
    "NONE": "GENERAL",
    "STANDARD FARE": "GENERAL",
    "STREE_SHAKTI": "STREE_SHAKTI",
    "SRI SHAKTI": "STREE_SHAKTI",
    "STREE SHAKTI": "STREE_SHAKTI",
    "STREE SHAKTI SCHEME": "STREE_SHAKTI",
    "DIVYANGA_SHAKTI": "DIVYANGA_SHAKTI",
    "HANDICAPPED / DIVYANGJAN": "DIVYANGA_SHAKTI",
    "HANDICAPPED": "DIVYANGA_SHAKTI",
    "DIVYANGJAN": "DIVYANGA_SHAKTI",
    "DIVYANGA SHAKTI": "DIVYANGA_SHAKTI",
    "DIVYANGA SHAKTI SCHEME": "DIVYANGA_SHAKTI",
    "SENIOR_CITIZEN": "SENIOR_CITIZEN",
    "SENIOR CITIZEN": "SENIOR_CITIZEN",
    "SENIOR CITIZEN CONCESSION": "SENIOR_CITIZEN",
}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _log_scheme_audit(
    conn: Any,
    actor_username: str,
    actor_role: str,
    action_type: str,
    target_entity: str,
    old_value: Any,
    new_value: Any,
    reason: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO scheme_audit_logs (
            actor_username, actor_role, action_type, target_entity,
            old_value, new_value, reason, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            actor_username,
            actor_role,
            action_type,
            target_entity,
            json.dumps(old_value) if isinstance(old_value, (dict, list)) else (str(old_value) if old_value is not None else None),
            json.dumps(new_value) if isinstance(new_value, (dict, list)) else (str(new_value) if new_value is not None else None),
            (reason or "")[:250],
            _now_str(),
        ),
    )


def _normalize_passenger_category(raw_category: Optional[str]) -> Optional[str]:
    cleaned = (raw_category or "GENERAL").strip().upper()
    return CATEGORY_ALIASES.get(cleaned)


def _calculate_category_fare(
    conn: Any,
    category_code: str,
    unit_fare: float,
    passenger_count: int = 1,
) -> Dict[str, Any]:
    """
    Calculate ticket fare directly from the conductor-selected passenger category
    and existing route fare / Admin concession settings.
    """
    normal_fare = round(float(unit_fare) * passenger_count, 2)
    label = PASSENGER_CATEGORIES[category_code]

    if category_code == "GENERAL":
        return {
            "passenger_category": "GENERAL",
            "passenger_category_label": label,
            "normal_fare": normal_fare,
            "concession_pct": 0.0,
            "concession_amount": 0.0,
            "final_payable_amount": normal_fare,
            "is_free_travel": False,
        }

    if category_code in {"STREE_SHAKTI", "DIVYANGA_SHAKTI"}:
        return {
            "passenger_category": category_code,
            "passenger_category_label": label,
            "normal_fare": normal_fare,
            "concession_pct": 100.0,
            "concession_amount": normal_fare,
            "final_payable_amount": 0.0,
            "is_free_travel": True,
        }

    # SENIOR_CITIZEN: read configured rate from travel_schemes (never hardcode/invent a rate)
    row = conn.execute(
        "SELECT default_concession_pct, is_active FROM travel_schemes WHERE scheme_code = 'SENIOR_CITIZEN'"
    ).fetchone()
    pct = 0.0
    if row and row["is_active"]:
        pct = float(row["default_concession_pct"] or 0.0)
    concession_amt = round(normal_fare * (pct / 100.0), 2) if pct > 0 else 0.0
    final_payable = round(max(0.0, normal_fare - concession_amt), 2)
    return {
        "passenger_category": "SENIOR_CITIZEN",
        "passenger_category_label": label,
        "normal_fare": normal_fare,
        "concession_pct": pct,
        "concession_amount": concession_amt,
        "final_payable_amount": final_payable,
        "is_free_travel": final_payable == 0.0 and pct >= 100.0,
    }


def _mask_name(full_name: str) -> str:
    parts = full_name.strip().split()
    masked = []
    for part in parts:
        if len(part) <= 1:
            masked.append(part)
        elif len(part) == 2:
            masked.append(part[0] + "*")
        else:
            masked.append(part[0] + "*" * (len(part) - 2) + part[-1])
    return " ".join(masked)


def _mask_mobile(mobile: str) -> str:
    if len(mobile) < 4:
        return "****"
    return "*" * (len(mobile) - 4) + mobile[-4:]


def _normalize_mobile(raw: str) -> str:
    cleaned = re.sub(r"[\s\-()]+", "", (raw or "").strip())
    if cleaned.startswith("+91") and len(cleaned) == 13:
        cleaned = cleaned[3:]
    elif cleaned.startswith("91") and len(cleaned) == 12:
        cleaned = cleaned[2:]
    return cleaned


def _validate_registration_payload(data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    full_name = (data.get("full_name") or "").strip()
    age_raw = data.get("age")
    mobile = _normalize_mobile(str(data.get("mobile_number") or ""))

    ec1_name = (data.get("ec1_name") or "").strip()
    ec1_mobile = _normalize_mobile(str(data.get("ec1_mobile") or ""))
    ec1_rel = (data.get("ec1_relationship") or "Family / Guardian").strip() or "Family / Guardian"

    ec2_name = (data.get("ec2_name") or "").strip()
    ec2_mobile = _normalize_mobile(str(data.get("ec2_mobile") or ""))
    ec2_rel = (data.get("ec2_relationship") or "Family / Guardian").strip() or "Family / Guardian"

    consent = data.get("consent_accepted")
    if isinstance(consent, str):
        consent_accepted = consent.lower() in {"true", "1", "yes", "on"}
    else:
        consent_accepted = bool(consent)

    if not NAME_REGEX.match(full_name):
        return None, "Full name must be 2-80 characters and contain only letters, spaces, dots, or hyphens."

    try:
        age = int(age_raw)
    except (TypeError, ValueError):
        return None, "Age must be a valid whole number between 1 and 120."
    if age < 1 or age > 120:
        return None, "Age must be between 1 and 120."

    if not MOBILE_REGEX.match(mobile):
        return None, "Passenger mobile number must be a valid 10-digit number starting with 6-9."

    if not NAME_REGEX.match(ec1_name):
        return None, "Emergency Contact 1 name must be 2-80 valid characters."
    if not MOBILE_REGEX.match(ec1_mobile):
        return None, "Emergency Contact 1 mobile must be a valid 10-digit number starting with 6-9."

    if not NAME_REGEX.match(ec2_name):
        return None, "Emergency Contact 2 name must be 2-80 valid characters."
    if not MOBILE_REGEX.match(ec2_mobile):
        return None, "Emergency Contact 2 mobile must be a valid 10-digit number starting with 6-9."

    if ec1_mobile == ec2_mobile:
        return None, "Emergency Contact 1 and Emergency Contact 2 must have different mobile numbers."
    if ec1_mobile == mobile or ec2_mobile == mobile:
        return None, "Emergency contact mobile numbers must differ from the passenger's own mobile number."

    if not consent_accepted:
        return None, "Passenger consent is required before registration."

    return {
        "full_name": full_name,
        "age": age,
        "mobile_number": mobile,
        "ec1_name": ec1_name,
        "ec1_mobile": ec1_mobile,
        "ec1_relationship": ec1_rel[:40],
        "ec2_name": ec2_name,
        "ec2_mobile": ec2_mobile,
        "ec2_relationship": ec2_rel[:40],
    }, None


def _compute_fare(stops: List[str], base_fare: float, per_stop_fare: float, boarding: str, destination: str) -> Tuple[Optional[float], Optional[str]]:
    if boarding not in stops:
        return None, "Selected boarding point is not on this route."
    if destination not in stops:
        return None, "Selected destination is not on this route."
    if boarding == destination:
        return None, "Boarding point and destination cannot be the same."
    hops = abs(stops.index(destination) - stops.index(boarding))
    unit_fare = round(float(base_fare) + hops * float(per_stop_fare), 2)
    return unit_fare, None


def create_app(db_path: Optional[str] = None) -> Flask:
    """Create and configure the SmartTransit Flask application."""
    app = Flask(__name__)
    app.secret_key = os.environ.get("SMARTTRANSIT_SECRET_KEY", "smarttransit-prototype-session-key-2026")
    app.config["DATABASE_PATH"] = db_path
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    init_db(db_path)

    def db() -> Any:
        return get_connection(app.config["DATABASE_PATH"])

    def _forbidden_page(required_role: str):
        role_label = "Emergency Admin" if required_role == "admin" else "Conductor"
        return (
            render_template(
                "forbidden.html",
                required_role=role_label,
                current_role=session.get("user_role", "public"),
                active_page="",
            ),
            403,
        )

    def role_required(required_role: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Enforce backend role-based access control on both HTML pages and JSON APIs."""

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            @wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                current_role = session.get("user_role")
                is_api = request.path.startswith("/api/")

                if not current_role:
                    if is_api:
                        label = "Emergency Admin" if required_role == "admin" else "Conductor"
                        return jsonify({"error": f"Unauthorized. {label} login is required."}), 401
                    login_endpoint = "admin_login" if required_role == "admin" else "conductor_login"
                    return redirect(url_for(login_endpoint, next=request.path))

                if current_role != required_role:
                    if is_api:
                        label = "Emergency Admin" if required_role == "admin" else "Conductor"
                        return jsonify({"error": f"Forbidden. {label} role is required."}), 403
                    return _forbidden_page(required_role)

                return fn(*args, **kwargs)

            return wrapper

        return decorator

    admin_required = role_required("admin")
    conductor_required = role_required("conductor")

    # ------------------------------------------------------------------
    # Page Routes
    # ------------------------------------------------------------------

    @app.route("/")
    def index():
        conn = db()
        try:
            stats = {
                "passengers": conn.execute("SELECT COUNT(*) FROM passengers").fetchone()[0],
                "active_journeys": conn.execute(
                    "SELECT COUNT(*) FROM journeys WHERE status = 'Active'"
                ).fetchone()[0],
                "tickets": conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0],
                "buses": conn.execute("SELECT COUNT(*) FROM buses").fetchone()[0],
            }
        finally:
            conn.close()
        return render_template("index.html", stats=stats, active_page="home")

    @app.route("/registration")
    def registration_page():
        return render_template("registration.html", active_page="registration")

    @app.route("/conductor/login", methods=["GET", "POST"])
    def conductor_login():
        if session.get("user_role") == "conductor":
            return redirect(url_for("conductor_page"))

        error = None
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                error = "Please enter both conductor username and password."
            else:
                conn = db()
                try:
                    conductor = conn.execute(
                        "SELECT * FROM conductors WHERE username = ?", (username,)
                    ).fetchone()
                finally:
                    conn.close()

                if conductor and check_password_hash(conductor["password_hash"], password):
                    session.clear()
                    session["user_role"] = "conductor"
                    session["conductor_logged_in"] = True
                    session["conductor_id"] = conductor["id"]
                    session["conductor_username"] = conductor["username"]
                    session["conductor_full_name"] = conductor["full_name"]
                    session["conductor_assigned_bus"] = conductor["assigned_bus"]
                    next_url = request.args.get("next") or url_for("conductor_page")
                    if not next_url.startswith("/"):
                        next_url = url_for("conductor_page")
                    return redirect(next_url)
                error = "Invalid conductor username or password."

        return render_template("conductor_login.html", error=error, active_page="conductor")

    @app.route("/conductor/logout", methods=["GET", "POST"])
    def conductor_logout():
        session.clear()
        return redirect(url_for("conductor_login"))

    @app.route("/conductor")
    @conductor_required
    def conductor_page():
        conn = db()
        try:
            buses = [dict(r) for r in conn.execute("SELECT * FROM buses ORDER BY bus_number").fetchall()]
            route_rows = conn.execute("SELECT * FROM routes ORDER BY route_code").fetchall()
            routes = []
            for r in route_rows:
                item = dict(r)
                item["stops"] = json.loads(item["stops_json"])
                routes.append(item)
        finally:
            conn.close()
        return render_template(
            "conductor.html",
            buses=buses,
            routes=routes,
            active_page="conductor",
        )

    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login():
        if session.get("user_role") == "admin":
            return redirect(url_for("admin_dashboard"))

        error = None
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                error = "Please enter both username and password."
            else:
                conn = db()
                try:
                    admin = conn.execute(
                        "SELECT * FROM admins WHERE username = ?", (username,)
                    ).fetchone()
                finally:
                    conn.close()

                if admin and check_password_hash(admin["password_hash"], password):
                    session.clear()
                    session["user_role"] = "admin"
                    session["admin_logged_in"] = True
                    session["admin_id"] = admin["id"]
                    session["admin_username"] = admin["username"]
                    session["admin_full_name"] = admin["full_name"]
                    session["admin_role"] = admin["role"]
                    next_url = request.args.get("next") or url_for("admin_dashboard")
                    if not next_url.startswith("/"):
                        next_url = url_for("admin_dashboard")
                    return redirect(next_url)
                error = "Invalid username or password."

        return render_template("admin_login.html", error=error, active_page="admin")

    @app.route("/admin/logout", methods=["GET", "POST"])
    def admin_logout():
        session.clear()
        return redirect(url_for("admin_login"))

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        conn = db()
        try:
            buses = [dict(r) for r in conn.execute("SELECT bus_number, bus_type, service_category FROM buses ORDER BY bus_number").fetchall()]
            trips = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT j.trip_id, b.bus_number, r.route_name, j.status
                    FROM journeys j
                    JOIN buses b ON j.bus_id = b.id
                    JOIN routes r ON j.route_id = r.id
                    ORDER BY j.started_at DESC
                    """
                ).fetchall()
            ]
        finally:
            conn.close()
        return render_template(
            "admin_dashboard.html",
            buses=buses,
            trips=trips,
            service_categories=VALID_SERVICE_CATEGORIES,
            active_page="admin",
        )

    # ------------------------------------------------------------------
    # Section 1 API: Passenger Registration & Admin-Only Record Lookup
    # ------------------------------------------------------------------

    @app.route("/api/passengers/register", methods=["POST"])
    def api_register_passenger():
        payload = request.get_json(silent=True) or request.form.to_dict()
        cleaned, err = _validate_registration_payload(payload)
        if err:
            return jsonify({"error": err}), 400

        conn = db()
        try:
            existing = conn.execute(
                "SELECT id FROM passengers WHERE mobile_number = ?",
                (cleaned["mobile_number"],),
            ).fetchone()
            if existing:
                return (
                    jsonify(
                        {
                            "error": "A passenger with this mobile number is already registered."
                        }
                    ),
                    409,
                )

            ref_id = generate_next_reference_id(conn)
            ts = _now_str()
            cur = conn.execute(
                """
                INSERT INTO passengers (
                    reference_id, full_name, age, mobile_number,
                    consent_accepted, consent_timestamp, created_at
                )
                VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    ref_id,
                    cleaned["full_name"],
                    cleaned["age"],
                    cleaned["mobile_number"],
                    ts,
                    ts,
                ),
            )
            pid = cur.lastrowid

            conn.execute(
                """
                INSERT INTO emergency_contacts (
                    passenger_id, priority, contact_name, contact_mobile, relationship, created_at
                )
                VALUES (?, 1, ?, ?, ?, ?), (?, 2, ?, ?, ?, ?)
                """,
                (
                    pid,
                    cleaned["ec1_name"],
                    cleaned["ec1_mobile"],
                    cleaned["ec1_relationship"],
                    ts,
                    pid,
                    cleaned["ec2_name"],
                    cleaned["ec2_mobile"],
                    cleaned["ec2_relationship"],
                    ts,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        # Public registration returns ONLY the Reference ID and success message (no PII)
        return (
            jsonify(
                {
                    "message": "Passenger registered successfully.",
                    "reference_id": ref_id,
                }
            ),
            201,
        )

    @app.route("/api/passengers/search", methods=["GET"])
    @admin_required
    def api_search_passenger():
        """Restricted to authenticated Emergency Admin users only."""
        ref_id = (request.args.get("ref_id") or "").strip().upper()
        if not REF_ID_REGEX.match(ref_id):
            return jsonify({"error": "Enter a valid Reference ID format (e.g., ST1001)."}), 400

        conn = db()
        try:
            passenger = conn.execute(
                "SELECT id, reference_id, full_name, age, mobile_number, created_at FROM passengers WHERE reference_id = ?",
                (ref_id,),
            ).fetchone()
            if not passenger:
                return jsonify({"error": f"No passenger found with Reference ID {ref_id}."}), 404

            contacts = [
                dict(c)
                for c in conn.execute(
                    "SELECT priority, contact_name, contact_mobile, relationship FROM emergency_contacts WHERE passenger_id = ? ORDER BY priority",
                    (passenger["id"],),
                ).fetchall()
            ]
            return jsonify(
                {
                    "authorized": True,
                    "reference_id": passenger["reference_id"],
                    "status": "Verified & Active",
                    "full_name": passenger["full_name"],
                    "age": passenger["age"],
                    "mobile_number": passenger["mobile_number"],
                    "registered_at": passenger["created_at"],
                    "emergency_contacts": contacts,
                }
            )
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Section 2 API: Conductor Ticketing & ETM Operations (Role-Protected)
    # ------------------------------------------------------------------

    @app.route("/api/conductor/verify/<ref_id>", methods=["GET"])
    @conductor_required
    def api_conductor_verify(ref_id: str):
        normalized = ref_id.strip().upper()
        if not REF_ID_REGEX.match(normalized):
            return jsonify({"error": "Invalid Reference ID format (expected e.g. ST1001)."}), 400

        conn = db()
        try:
            passenger = conn.execute(
                "SELECT reference_id, full_name FROM passengers WHERE reference_id = ?",
                (normalized,),
            ).fetchone()
        finally:
            conn.close()

        if not passenger:
            return jsonify({"error": f"Reference ID {normalized} is not registered."}), 404

        # Return ONLY the minimum passenger info required for boarding verification
        return jsonify(
            {
                "verified": True,
                "reference_id": passenger["reference_id"],
                "full_name": passenger["full_name"],
                "registration_status": "Verified",
            }
        )

    @app.route("/api/routes", methods=["GET"])
    @conductor_required
    def api_get_routes():
        conn = db()
        try:
            rows = conn.execute("SELECT * FROM routes ORDER BY route_code").fetchall()
            routes = []
            for r in rows:
                item = dict(r)
                item["stops"] = json.loads(item["stops_json"])
                routes.append(item)
        finally:
            conn.close()
        return jsonify({"routes": routes})

    @app.route("/api/routes/<int:route_id>/fare", methods=["POST"])
    @conductor_required
    def api_update_route_fare(route_id: int):
        payload = request.get_json(silent=True) or {}
        try:
            base_fare = float(payload.get("base_fare"))
            per_stop_fare = float(payload.get("per_stop_fare"))
        except (TypeError, ValueError):
            return jsonify({"error": "Base fare and per-stop fare must be valid numbers."}), 400

        if base_fare < 0 or base_fare > 5000 or per_stop_fare < 0 or per_stop_fare > 1000:
            return jsonify({"error": "Fare values must be non-negative and within reasonable demo limits."}), 400

        conn = db()
        try:
            route = conn.execute(
                "SELECT id, route_code, route_name, base_fare, per_stop_fare FROM routes WHERE id = ?",
                (route_id,),
            ).fetchone()
            if not route:
                return jsonify({"error": "Route not found."}), 404
            ts = _now_str()
            new_base = round(base_fare, 2)
            new_stop = round(per_stop_fare, 2)
            conn.execute(
                "UPDATE routes SET base_fare = ?, per_stop_fare = ?, updated_at = ? WHERE id = ?",
                (new_base, new_stop, ts, route_id),
            )
            _log_scheme_audit(
                conn,
                actor_username=session.get("conductor_username", "conductor"),
                actor_role=session.get("user_role", "conductor"),
                action_type="ROUTE_FARE_UPDATE",
                target_entity=f"{route['route_code']} ({route['route_name']})",
                old_value={"base_fare": route["base_fare"], "per_stop_fare": route["per_stop_fare"]},
                new_value={"base_fare": new_base, "per_stop_fare": new_stop},
                reason="Updated demo route fare from ETM console",
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify(
            {
                "message": f"Updated demo fare for {route['route_name']}.",
                "route_id": route_id,
                "base_fare": round(base_fare, 2),
                "per_stop_fare": round(per_stop_fare, 2),
                "updated_at": ts,
            }
        )

    @app.route("/api/conductor/calculate-fare", methods=["POST"])
    @conductor_required
    def api_calculate_fare():
        payload = request.get_json(silent=True) or {}
        try:
            route_id = int(payload.get("route_id"))
            passenger_count = int(payload.get("passenger_count", 1))
        except (TypeError, ValueError):
            return jsonify({"error": "Valid route and passenger count are required."}), 400

        if passenger_count < 1 or passenger_count > 10:
            return jsonify({"error": "Passenger count must be between 1 and 10."}), 400

        boarding = (payload.get("boarding_point") or "").strip()
        destination = (payload.get("destination") or "").strip()
        category_code = _normalize_passenger_category(payload.get("passenger_category"))
        if not category_code:
            return jsonify({"error": "Invalid passenger category / concession type."}), 400

        conn = db()
        try:
            route = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
            if not route:
                return jsonify({"error": "Selected route was not found."}), 404

            stops = json.loads(route["stops_json"])
            unit_fare, err = _compute_fare(stops, route["base_fare"], route["per_stop_fare"], boarding, destination)
            if err:
                return jsonify({"error": err}), 400

            fare_info = _calculate_category_fare(conn, category_code, unit_fare, passenger_count)
        finally:
            conn.close()

        return jsonify(
            {
                "unit_fare": unit_fare,
                "passenger_count": passenger_count,
                "passenger_category": fare_info["passenger_category"],
                "passenger_category_label": fare_info["passenger_category_label"],
                "normal_fare": fare_info["normal_fare"],
                "concession_pct": fare_info["concession_pct"],
                "concession_amount": fare_info["concession_amount"],
                "final_payable_amount": fare_info["final_payable_amount"],
                "total_fare": fare_info["final_payable_amount"],
                "is_free_travel": fare_info["is_free_travel"],
                "hops": abs(stops.index(destination) - stops.index(boarding)),
            }
        )

    @app.route("/api/conductor/issue-ticket", methods=["POST"])
    @conductor_required
    def api_issue_ticket():
        payload = request.get_json(silent=True) or {}
        ref_id = (payload.get("reference_id") or "").strip().upper()
        if not REF_ID_REGEX.match(ref_id):
            return jsonify({"error": "Valid Passenger Reference ID (e.g., ST1001) is required."}), 400

        try:
            bus_id = int(payload.get("bus_id"))
            route_id = int(payload.get("route_id"))
            passenger_count = int(payload.get("passenger_count", 1))
        except (TypeError, ValueError):
            return jsonify({"error": "Valid bus, route, and passenger count are required."}), 400

        if passenger_count < 1 or passenger_count > 10:
            return jsonify({"error": "Passenger count must be between 1 and 10."}), 400

        boarding = (payload.get("boarding_point") or "").strip()
        destination = (payload.get("destination") or "").strip()
        boarding_confirmed = bool(payload.get("boarding_confirmed", True))
        category_code = _normalize_passenger_category(payload.get("passenger_category"))
        if not category_code:
            return jsonify({"error": "Invalid passenger category / concession type."}), 400
        if not boarding_confirmed:
            return jsonify({"error": "Boarding confirmation must be checked to issue a ticket."}), 400

        conn = db()
        try:
            passenger = conn.execute(
                "SELECT id, reference_id, full_name FROM passengers WHERE reference_id = ?",
                (ref_id,),
            ).fetchone()
            if not passenger:
                return jsonify({"error": f"Passenger Reference ID {ref_id} not found. Register passenger first."}), 404

            bus = conn.execute("SELECT * FROM buses WHERE id = ?", (bus_id,)).fetchone()
            if not bus:
                return jsonify({"error": "Selected bus not found."}), 404

            route = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
            if not route:
                return jsonify({"error": "Selected route not found."}), 404

            stops = json.loads(route["stops_json"])
            unit_fare, err = _compute_fare(stops, route["base_fare"], route["per_stop_fare"], boarding, destination)
            if err:
                return jsonify({"error": err}), 400

            fare_info = _calculate_category_fare(conn, category_code, unit_fare, passenger_count)
            scheme_code = fare_info["passenger_category"]
            scheme_name = fare_info["passenger_category_label"]
            normal_fare = fare_info["normal_fare"]
            concession_amount = fare_info["concession_amount"]
            final_payable = fare_info["final_payable_amount"]
            total_fare = final_payable
            ts = _now_str()

            # Find existing active journey for this bus and route, or start a new one
            active_journey = conn.execute(
                "SELECT id, trip_id FROM journeys WHERE bus_id = ? AND route_id = ? AND status = 'Active' ORDER BY id DESC LIMIT 1",
                (bus_id, route_id),
            ).fetchone()

            if active_journey:
                journey_id = active_journey["id"]
                trip_id = active_journey["trip_id"]
            else:
                # Close any older active journey on this bus before starting a new route trip
                conn.execute(
                    "UPDATE journeys SET status = 'Completed', completed_at = ? WHERE bus_id = ? AND status = 'Active'",
                    (ts, bus_id),
                )
                trip_id = generate_trip_id(conn, bus["bus_number"])
                jcur = conn.execute(
                    """
                    INSERT INTO journeys (trip_id, bus_id, route_id, status, started_at)
                    VALUES (?, ?, ?, 'Active', ?)
                    """,
                    (trip_id, bus_id, route_id, ts),
                )
                journey_id = jcur.lastrowid

            ticket_id = generate_ticket_id(conn)
            tcur = conn.execute(
                """
                INSERT INTO tickets (
                    ticket_id, journey_id, passenger_id, reference_id, bus_number,
                    route_name, boarding_point, destination, passenger_count, unit_fare, total_fare,
                    scheme_code, scheme_name, normal_fare, concession_amount, final_payable_amount, escort_applied,
                    issued_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    ticket_id,
                    journey_id,
                    passenger["id"],
                    passenger["reference_id"],
                    bus["bus_number"],
                    route["route_name"],
                    boarding,
                    destination,
                    passenger_count,
                    unit_fare,
                    total_fare,
                    scheme_code,
                    scheme_name,
                    normal_fare,
                    concession_amount,
                    final_payable,
                    ts,
                ),
            )
            ticket_row_id = tcur.lastrowid

            jp_cur = conn.execute(
                """
                INSERT INTO journey_passengers (
                    journey_id, ticket_id, passenger_id, boarding_point, destination,
                    passenger_count, boarding_confirmed, boarding_time, alighting_status,
                    scheme_code, scheme_name, normal_fare, concession_amount, final_payable_amount, escort_applied
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, 'Onboard', ?, ?, ?, ?, ?, 0)
                """,
                (
                    journey_id,
                    ticket_row_id,
                    passenger["id"],
                    boarding,
                    destination,
                    passenger_count,
                    ts,
                    scheme_code,
                    scheme_name,
                    normal_fare,
                    concession_amount,
                    final_payable,
                ),
            )
            jp_id = jp_cur.lastrowid
            conn.commit()
        finally:
            conn.close()

        return (
            jsonify(
                {
                    "message": "Ticket issued and boarding confirmed.",
                    "ticket": {
                        "journey_passenger_id": jp_id,
                        "ticket_id": ticket_id,
                        "trip_id": trip_id,
                        "reference_id": passenger["reference_id"],
                        "passenger_name": passenger["full_name"],
                        "bus_number": bus["bus_number"],
                        "route_name": route["route_name"],
                        "boarding_point": boarding,
                        "destination": destination,
                        "passenger_count": passenger_count,
                        "unit_fare": unit_fare,
                        "passenger_category": scheme_code,
                        "passenger_category_label": scheme_name,
                        "scheme_code": scheme_code,
                        "scheme_name": scheme_name,
                        "normal_fare": normal_fare,
                        "concession_pct": fare_info["concession_pct"],
                        "concession_amount": concession_amount,
                        "final_payable_amount": final_payable,
                        "total_fare": total_fare,
                        "is_free_travel": fare_info["is_free_travel"],
                        "issued_at": ts,
                        "boarding_status": "Boarded",
                        "alighting_status": "Onboard",
                    },
                }
            ),
            201,
        )

    @app.route("/api/conductor/boardings", methods=["GET"])
    @conductor_required
    def api_conductor_boardings():
        bus_id = request.args.get("bus_id", type=int)
        conn = db()
        try:
            query = """
                SELECT
                    jp.id AS journey_passenger_id,
                    t.ticket_id,
                    j.trip_id,
                    j.status AS journey_status,
                    p.reference_id,
                    p.full_name AS passenger_name,
                    b.id AS bus_id,
                    b.bus_number,
                    r.route_name,
                    jp.boarding_point,
                    jp.destination,
                    jp.passenger_count,
                    t.total_fare,
                    t.scheme_code,
                    t.scheme_name,
                    t.normal_fare,
                    t.concession_amount,
                    t.final_payable_amount,
                    t.escort_applied,
                    jp.boarding_confirmed,
                    jp.boarding_time,
                    jp.alighting_status,
                    jp.alighting_time
                FROM journey_passengers jp
                JOIN tickets t ON jp.ticket_id = t.id
                JOIN journeys j ON jp.journey_id = j.id
                JOIN passengers p ON jp.passenger_id = p.id
                JOIN buses b ON j.bus_id = b.id
                JOIN routes r ON j.route_id = r.id
            """
            params: List[Any] = []
            if bus_id:
                query += " WHERE b.id = ?"
                params.append(bus_id)
            query += " ORDER BY jp.id DESC LIMIT 25"
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        finally:
            conn.close()
        return jsonify({"boardings": rows})

    @app.route("/api/conductor/alighting/<int:jp_id>", methods=["POST"])
    @conductor_required
    def api_update_alighting(jp_id: int):
        payload = request.get_json(silent=True) or {}
        target_status = payload.get("alighting_status", "Alighted")
        if target_status not in {"Onboard", "Alighted"}:
            return jsonify({"error": "Invalid alighting status."}), 400

        conn = db()
        try:
            row = conn.execute(
                "SELECT id FROM journey_passengers WHERE id = ?", (jp_id,)
            ).fetchone()
            if not row:
                return jsonify({"error": "Boarding record not found."}), 404

            alighting_time = _now_str() if target_status == "Alighted" else None
            conn.execute(
                "UPDATE journey_passengers SET alighting_status = ?, alighting_time = ? WHERE id = ?",
                (target_status, alighting_time, jp_id),
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify(
            {
                "message": f"Passenger status updated to {target_status}.",
                "journey_passenger_id": jp_id,
                "alighting_status": target_status,
                "alighting_time": alighting_time,
            }
        )

    # ------------------------------------------------------------------
    # Section 3 API: Protected Emergency Admin Dashboard
    # ------------------------------------------------------------------

    @app.route("/api/admin/search", methods=["GET"])
    @admin_required
    def api_admin_search():
        bus_number = (request.args.get("bus_number") or "").strip().upper()
        trip_id = (request.args.get("trip_id") or "").strip().upper()
        reference_id = (request.args.get("reference_id") or "").strip().upper()

        conn = db()
        try:
            where_clauses = []
            params: List[Any] = []

            if bus_number:
                where_clauses.append("UPPER(b.bus_number) LIKE ?")
                params.append(f"%{bus_number}%")
            if trip_id:
                where_clauses.append("UPPER(j.trip_id) LIKE ?")
                params.append(f"%{trip_id}%")
            if reference_id:
                where_clauses.append(
                    """
                    EXISTS (
                        SELECT 1
                        FROM journey_passengers jp_sub
                        JOIN passengers p_sub ON jp_sub.passenger_id = p_sub.id
                        WHERE jp_sub.journey_id = j.id
                          AND UPPER(p_sub.reference_id) LIKE ?
                    )
                    """
                )
                params.append(f"%{reference_id}%")

            base_query = """
                SELECT
                    j.id AS journey_id,
                    j.trip_id,
                    j.status AS journey_status,
                    j.started_at,
                    j.completed_at,
                    b.bus_number,
                    b.bus_type,
                    r.route_code,
                    r.route_name,
                    r.origin,
                    r.destination AS route_destination
                FROM journeys j
                JOIN buses b ON j.bus_id = b.id
                JOIN routes r ON j.route_id = r.id
            """
            if where_clauses:
                base_query += " WHERE " + " AND ".join(where_clauses)
            base_query += " ORDER BY j.started_at DESC LIMIT 20"

            journey_rows = conn.execute(base_query, params).fetchall()
            journeys_result = []

            for j in journey_rows:
                j_dict = dict(j)
                p_query = """
                    SELECT
                        jp.id AS journey_passenger_id,
                        jp.boarding_point,
                        jp.destination,
                        jp.passenger_count,
                        jp.boarding_confirmed,
                        jp.boarding_time,
                        jp.alighting_status,
                        jp.alighting_time,
                        t.ticket_id,
                        t.total_fare,
                        t.scheme_code,
                        t.scheme_name,
                        t.normal_fare,
                        t.concession_amount,
                        t.final_payable_amount,
                        t.escort_applied,
                        p.id AS passenger_id,
                        p.reference_id,
                        p.full_name,
                        p.age,
                        p.mobile_number
                    FROM journey_passengers jp
                    JOIN tickets t ON jp.ticket_id = t.id
                    JOIN passengers p ON jp.passenger_id = p.id
                    WHERE jp.journey_id = ?
                """
                p_params: List[Any] = [j["journey_id"]]
                if reference_id:
                    p_query += " AND UPPER(p.reference_id) LIKE ?"
                    p_params.append(f"%{reference_id}%")
                p_query += " ORDER BY jp.id ASC"

                passengers_list = []
                for p_row in conn.execute(p_query, p_params).fetchall():
                    p_dict = dict(p_row)
                    contacts = [
                        dict(c)
                        for c in conn.execute(
                            """
                            SELECT priority, contact_name, contact_mobile, relationship
                            FROM emergency_contacts
                            WHERE passenger_id = ?
                            ORDER BY priority ASC
                            """,
                            (p_row["passenger_id"],),
                        ).fetchall()
                    ]
                    p_dict["emergency_contacts"] = contacts
                    passengers_list.append(p_dict)

                j_dict["passengers"] = passengers_list
                j_dict["onboard_count"] = sum(
                    p["passenger_count"] for p in passengers_list if p["alighting_status"] == "Onboard"
                )
                j_dict["total_ticketed_count"] = sum(p["passenger_count"] for p in passengers_list)
                journeys_result.append(j_dict)
        finally:
            conn.close()

        return jsonify({"journeys": journeys_result})

    @app.route("/api/admin/notify", methods=["POST"])
    @admin_required
    def api_admin_simulate_notify():
        payload = request.get_json(silent=True) or {}
        try:
            journey_id = int(payload.get("journey_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Valid journey_id is required."}), 400

        passenger_id_raw = payload.get("passenger_id")
        alert_type = (payload.get("alert_type") or "Safety Check Alert (Demo)").strip()[:80]
        custom_note = (payload.get("custom_note") or "").strip()[:200]
        sim_status = payload.get("status", "Simulated Sent")
        if sim_status not in {"Pending", "Simulated Sent", "Failed"}:
            return jsonify({"error": "Status must be Pending, Simulated Sent, or Failed."}), 400

        conn = db()
        try:
            journey = conn.execute(
                """
                SELECT j.id, j.trip_id, b.bus_number, r.route_name
                FROM journeys j
                JOIN buses b ON j.bus_id = b.id
                JOIN routes r ON j.route_id = r.id
                WHERE j.id = ?
                """,
                (journey_id,),
            ).fetchone()
            if not journey:
                return jsonify({"error": "Journey not found."}), 404

            target_query = """
                SELECT DISTINCT p.id AS passenger_id, p.reference_id, p.full_name
                FROM journey_passengers jp
                JOIN passengers p ON jp.passenger_id = p.id
                WHERE jp.journey_id = ?
            """
            target_params: List[Any] = [journey_id]
            if passenger_id_raw not in (None, "", "ALL"):
                try:
                    pid = int(passenger_id_raw)
                except (TypeError, ValueError):
                    return jsonify({"error": "Invalid passenger_id."}), 400
                target_query += " AND p.id = ?"
                target_params.append(pid)

            passengers = conn.execute(target_query, target_params).fetchall()
            if not passengers:
                return jsonify({"error": "No linked passengers found for this journey."}), 404

            ts = _now_str()
            created_logs = []
            for p in passengers:
                contacts = conn.execute(
                    """
                    SELECT contact_name, contact_mobile
                    FROM emergency_contacts
                    WHERE passenger_id = ?
                    ORDER BY priority ASC
                    """,
                    (p["passenger_id"],),
                ).fetchall()
                for c in contacts:
                    msg = (
                        f"[DEMO SIMULATION - NO REAL SMS SENT] {alert_type} for {p['full_name']} "
                        f"({p['reference_id']}) on Bus {journey['bus_number']} ({journey['trip_id']} - "
                        f"{journey['route_name']})."
                    )
                    if custom_note:
                        msg += f" Note: {custom_note}"

                    cur = conn.execute(
                        """
                        INSERT INTO notification_logs (
                            journey_id, passenger_id, reference_id, trip_id,
                            contact_name, contact_mobile, alert_type, message,
                            status, is_simulated, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                        """,
                        (
                            journey_id,
                            p["passenger_id"],
                            p["reference_id"],
                            journey["trip_id"],
                            c["contact_name"],
                            c["contact_mobile"],
                            alert_type,
                            msg,
                            sim_status,
                            ts,
                            ts,
                        ),
                    )
                    created_logs.append(
                        {
                            "id": cur.lastrowid,
                            "reference_id": p["reference_id"],
                            "contact_name": c["contact_name"],
                            "status": sim_status,
                        }
                    )
            conn.commit()
        finally:
            conn.close()

        return (
            jsonify(
                {
                    "message": (
                        f"Demo simulation recorded {len(created_logs)} notification log(s) "
                        f"with status '{sim_status}'. No real SMS or calls were made."
                    ),
                    "logs_created": created_logs,
                }
            ),
            201,
        )

    @app.route("/api/admin/notifications", methods=["GET"])
    @admin_required
    def api_admin_get_notifications():
        conn = db()
        try:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM notification_logs ORDER BY id DESC LIMIT 40"
                ).fetchall()
            ]
        finally:
            conn.close()
        return jsonify({"notifications": rows})

    @app.route("/api/admin/notifications/<int:log_id>/status", methods=["POST"])
    @admin_required
    def api_admin_update_notification_status(log_id: int):
        payload = request.get_json(silent=True) or {}
        new_status = payload.get("status")
        if new_status not in {"Pending", "Simulated Sent", "Failed"}:
            return jsonify({"error": "Status must be Pending, Simulated Sent, or Failed."}), 400

        conn = db()
        try:
            row = conn.execute("SELECT id FROM notification_logs WHERE id = ?", (log_id,)).fetchone()
            if not row:
                return jsonify({"error": "Notification log not found."}), 404
            ts = _now_str()
            conn.execute(
                "UPDATE notification_logs SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, ts, log_id),
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify(
            {
                "message": f"Simulated notification status updated to {new_status}.",
                "id": log_id,
                "status": new_status,
                "updated_at": ts,
            }
        )

    # ------------------------------------------------------------------
    # Admin Concession Configuration & Reporting APIs (@admin_required)
    # ------------------------------------------------------------------

    @app.route("/api/admin/schemes", methods=["GET"])
    @admin_required
    def api_admin_get_schemes():
        conn = db()
        try:
            rows = conn.execute("SELECT * FROM travel_schemes ORDER BY id ASC").fetchall()
            schemes = []
            for r in rows:
                item = dict(r)
                item["eligible_services"] = json.loads(item.pop("eligible_services_json"))
                item["rules"] = json.loads(item.pop("eligibility_rules_json"))
                schemes.append(item)
        finally:
            conn.close()
        return jsonify({"schemes": schemes, "service_categories": VALID_SERVICE_CATEGORIES})

    @app.route("/api/admin/schemes/<scheme_code>", methods=["POST"])
    @admin_required
    def api_admin_update_scheme(scheme_code: str):
        code = scheme_code.strip().upper()
        if code not in VALID_SCHEMES:
            return jsonify({"error": "Unknown travel scheme code."}), 400

        payload = request.get_json(silent=True) or {}
        try:
            default_pct = float(payload.get("default_concession_pct"))
            other_pct = float(payload.get("other_services_concession_pct", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "Concession percentages must be valid numbers."}), 400

        if not (0 <= default_pct <= 100 and 0 <= other_pct <= 100):
            return jsonify({"error": "Concession percentages must be between 0 and 100."}), 400

        eligible_services = payload.get("eligible_services")
        if eligible_services is not None:
            if not isinstance(eligible_services, list) or not all(s in VALID_SERVICE_CATEGORIES for s in eligible_services):
                return jsonify({"error": "Select valid APSRTC service categories."}), 400

        is_active = 1 if payload.get("is_active", True) else 0
        reason = (payload.get("reason") or "Admin concession rule update").strip()[:200]

        conn = db()
        try:
            existing = conn.execute(
                "SELECT * FROM travel_schemes WHERE scheme_code = ?", (code,)
            ).fetchone()
            if not existing:
                return jsonify({"error": "Scheme not found."}), 404

            final_services = eligible_services if eligible_services is not None else json.loads(existing["eligible_services_json"])
            rules = json.loads(existing["eligibility_rules_json"])

            old_snapshot = {
                "eligible_services": json.loads(existing["eligible_services_json"]),
                "default_concession_pct": existing["default_concession_pct"],
                "other_services_concession_pct": existing["other_services_concession_pct"],
                "is_active": existing["is_active"],
            }
            new_snapshot = {
                "eligible_services": final_services,
                "default_concession_pct": round(default_pct, 2),
                "other_services_concession_pct": round(other_pct, 2),
                "is_active": is_active,
            }

            ts = _now_str()
            conn.execute(
                """
                UPDATE travel_schemes
                SET eligible_services_json = ?, default_concession_pct = ?,
                    other_services_concession_pct = ?, eligibility_rules_json = ?,
                    is_active = ?, updated_at = ?
                WHERE scheme_code = ?
                """,
                (
                    json.dumps(final_services),
                    round(default_pct, 2),
                    round(other_pct, 2),
                    json.dumps(rules),
                    is_active,
                    ts,
                    code,
                ),
            )
            _log_scheme_audit(
                conn,
                actor_username=session.get("admin_username", "admin"),
                actor_role="admin",
                action_type="SCHEME_CONFIG_UPDATE",
                target_entity=f"{code} ({existing['scheme_name']})",
                old_value=old_snapshot,
                new_value=new_snapshot,
                reason=reason,
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify({"message": f"Updated {existing['scheme_name']} concession settings and logged audit entry."})

    @app.route("/api/admin/scheme-reports", methods=["GET"])
    @admin_required
    def api_admin_scheme_reports():
        scheme_filter = (request.args.get("scheme_code") or "").strip().upper()
        conn = db()
        try:
            summary_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT
                        t.scheme_code,
                        t.scheme_name,
                        COUNT(*) AS ticket_count,
                        COALESCE(SUM(t.passenger_count), 0) AS passenger_count,
                        ROUND(COALESCE(SUM(CASE WHEN t.normal_fare > 0 THEN t.normal_fare ELSE t.total_fare END), 0), 2) AS total_normal_fare,
                        ROUND(COALESCE(SUM(t.concession_amount), 0), 2) AS total_reimbursement_claim,
                        ROUND(COALESCE(SUM(t.total_fare), 0), 2) AS total_payable_collected
                    FROM tickets t
                    GROUP BY t.scheme_code, t.scheme_name
                    ORDER BY total_reimbursement_claim DESC, ticket_count DESC
                    """
                ).fetchall()
            ]

            t_query = """
                SELECT
                    t.ticket_id,
                    t.reference_id,
                    p.full_name,
                    t.bus_number,
                    b.service_category,
                    t.route_name,
                    t.boarding_point,
                    t.destination,
                    t.passenger_count,
                    t.scheme_code,
                    t.scheme_name,
                    CASE WHEN t.normal_fare > 0 THEN t.normal_fare ELSE t.total_fare END AS normal_fare,
                    t.concession_amount,
                    t.total_fare AS final_payable_amount,
                    t.escort_applied,
                    t.issued_at
                FROM tickets t
                JOIN passengers p ON t.passenger_id = p.id
                LEFT JOIN buses b ON t.bus_number = b.bus_number
                WHERE 1=1
            """
            params: List[Any] = []
            if scheme_filter and scheme_filter != "ALL":
                t_query += " AND t.scheme_code = ?"
                params.append(scheme_filter)
            t_query += " ORDER BY t.id DESC LIMIT 40"
            ticket_rows = [dict(r) for r in conn.execute(t_query, params).fetchall()]
        finally:
            conn.close()

        return jsonify({"summary": summary_rows, "tickets": ticket_rows})

    @app.route("/api/admin/scheme-audit-logs", methods=["GET"])
    @admin_required
    def api_admin_scheme_audit_logs():
        conn = db()
        try:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM scheme_audit_logs ORDER BY id DESC LIMIT 50"
                ).fetchall()
            ]
        finally:
            conn.close()
        return jsonify({"logs": rows})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
