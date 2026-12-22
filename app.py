"""
SmartTransit - Passenger Safety and Emergency Management System
Flask backend application with SQLite persistence, session-based admin authentication,
conductor ETM ticketing, and simulated emergency notification workflows.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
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
    check_db_health,
    create_database_backup,
    generate_next_reference_id,
    generate_ticket_id,
    generate_trip_id,
    get_backup_dir,
    get_connection,
    init_db,
    log_system_audit,
    restore_database_backup,
)
from firestore_store import (
    count_passengers_in_firestore,
    get_firestore_status,
    init_firestore,
    list_tickets_from_firestore,
    save_journey_to_firestore,
    save_passenger_to_firestore,
    save_ticket_to_firestore,
    update_alighting_in_firestore,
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
    init_firestore()

    def db() -> Any:
        return get_connection(app.config["DATABASE_PATH"])

    @app.errorhandler(sqlite3.Error)
    def handle_sqlite_error(exc: sqlite3.Error):
        if request.path.startswith("/api/"):
            return jsonify({"error": f"Database error occurred: {exc}"}), 503
        return render_template("forbidden.html", required_role="System Recovery", current_role="error", active_page=""), 503

    def _run_scheduled_backup_if_due(force: bool = False) -> Optional[Dict[str, Any]]:
        conn = db()
        try:
            settings = {
                r["setting_key"]: r["setting_value"]
                for r in conn.execute("SELECT setting_key, setting_value FROM system_settings").fetchall()
            }
        finally:
            conn.close()

        enabled = settings.get("auto_backup_enabled", "1") == "1"
        if not enabled and not force:
            return None
        interval_min = max(5, int(settings.get("auto_backup_interval_minutes", "60") or "60"))
        last_at = (settings.get("last_auto_backup_at") or "").strip()
        due = force or not last_at
        if last_at and not force:
            try:
                last_dt = datetime.strptime(last_at, "%Y-%m-%d %H:%M:%S")
                due = datetime.now() >= last_dt + timedelta(minutes=interval_min)
            except ValueError:
                due = True
        if due:
            return create_database_backup(
                db_path=app.config["DATABASE_PATH"],
                backup_type="Scheduled",
                created_by="scheduler",
                notes="Automatic scheduled SQLite backup",
            )
        return None

    def _start_auto_backup_worker() -> None:
        if os.environ.get("SMARTTRANSIT_DISABLE_SCHEDULER") == "1":
            return

        def _worker() -> None:
            while True:
                time.sleep(300)
                if app.config.get("TESTING"):
                    continue
                try:
                    _run_scheduled_backup_if_due(force=False)
                except Exception:
                    pass

        t = threading.Thread(target=_worker, daemon=True, name="smarttransit-auto-backup")
        t.start()

    _start_auto_backup_worker()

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

    def role_required(*allowed_roles: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Enforce backend role-based access control on both HTML pages and JSON APIs."""
        primary_role = allowed_roles[0]

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            @wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                current_role = session.get("user_role")
                is_api = request.path.startswith("/api/")

                if not current_role:
                    if is_api:
                        label = "Emergency Admin" if primary_role == "admin" else "Conductor / Admin"
                        return jsonify({"error": f"Unauthorized. {label} login is required."}), 401
                    login_endpoint = "admin_login" if primary_role == "admin" else "conductor_login"
                    return redirect(url_for(login_endpoint, next=request.path))

                if current_role not in allowed_roles:
                    if is_api:
                        label = "Emergency Admin" if primary_role == "admin" else "Conductor"
                        return jsonify({"error": f"Forbidden. {label} role is required."}), 403
                    return _forbidden_page(primary_role)

                return fn(*args, **kwargs)

            return wrapper

        return decorator

    admin_required = role_required("admin")
    conductor_required = role_required("conductor")
    staff_required = role_required("admin", "conductor")

    # ------------------------------------------------------------------
    # Page Routes
    # ------------------------------------------------------------------

    @app.route("/")
    def index():
        conn = db()
        try:
            fs_passengers = count_passengers_in_firestore()
            stats = {
                "passengers": (
                    fs_passengers
                    if fs_passengers is not None
                    else conn.execute("SELECT COUNT(*) FROM passengers").fetchone()[0]
                ),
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
            try:
                save_passenger_to_firestore(
                    reference_id=ref_id,
                    full_name=cleaned["full_name"],
                    age=cleaned["age"],
                    mobile_number=cleaned["mobile_number"],
                    emergency_contacts=[
                        {
                            "priority": 1,
                            "contact_name": cleaned["ec1_name"],
                            "contact_mobile": cleaned["ec1_mobile"],
                            "relationship": cleaned["ec1_relationship"],
                        },
                        {
                            "priority": 2,
                            "contact_name": cleaned["ec2_name"],
                            "contact_mobile": cleaned["ec2_mobile"],
                            "relationship": cleaned["ec2_relationship"],
                        },
                    ],
                    created_at=ts,
                )
            except Exception as fs_exc:
                app.logger.warning("Firestore passenger sync failed for %s: %s", ref_id, fs_exc)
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
        target_journey_id = payload.get("journey_id")
        target_trip_id = (payload.get("trip_id") or "").strip().upper()
        client_op_id = (payload.get("client_op_id") or "").strip()[:80]
        category_code = _normalize_passenger_category(payload.get("passenger_category"))
        if not category_code:
            return jsonify({"error": "Invalid passenger category / concession type."}), 400
        if not boarding_confirmed:
            return jsonify({"error": "Boarding confirmation must be checked to issue a ticket."}), 400

        conn = db()
        try:
            # Deduplicate synced offline requests via client_op_id
            if client_op_id:
                existing_sync = conn.execute(
                    "SELECT result_ref FROM sync_queue WHERE client_op_id = ?", (client_op_id,)
                ).fetchone()
                if existing_sync and existing_sync["result_ref"]:
                    existing_tkt = conn.execute(
                        "SELECT ticket_id, reference_id, total_fare FROM tickets WHERE ticket_id = ?",
                        (existing_sync["result_ref"],),
                    ).fetchone()
                    if existing_tkt:
                        return jsonify(
                            {
                                "message": "Duplicate offline ticket skipped (already synchronized).",
                                "duplicate_skipped": True,
                                "ticket": dict(existing_tkt),
                            }
                        ), 200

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

            # Block adding new tickets if an explicit Completed or Archived journey is targeted
            explicit_journey = None
            if target_journey_id not in (None, ""):
                try:
                    explicit_journey = conn.execute(
                        "SELECT * FROM journeys WHERE id = ?", (int(target_journey_id),)
                    ).fetchone()
                except (TypeError, ValueError):
                    return jsonify({"error": "Invalid journey_id."}), 400
                if not explicit_journey:
                    return jsonify({"error": "Target journey not found."}), 404
            elif target_trip_id:
                explicit_journey = conn.execute(
                    "SELECT * FROM journeys WHERE UPPER(trip_id) = ?", (target_trip_id,)
                ).fetchone()
                if not explicit_journey:
                    return jsonify({"error": f"Trip ID {target_trip_id} not found."}), 404

            if explicit_journey and explicit_journey["status"] != "Active":
                return jsonify(
                    {
                        "error": (
                            f"Cannot add tickets to journey {explicit_journey['trip_id']} because its status is "
                            f"'{explicit_journey['status']}'. Start or select an Active journey."
                        )
                    }
                ), 409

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

            if explicit_journey:
                journey_id = explicit_journey["id"]
                trip_id = explicit_journey["trip_id"]
            else:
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
                        "UPDATE journeys SET status = 'Completed', completed_at = ?, completed_by = ? WHERE bus_id = ? AND status = 'Active'",
                        (ts, session.get("conductor_username", "conductor"), bus_id),
                    )
                    trip_id = generate_trip_id(conn, bus["bus_number"])
                    driver_row = conn.execute(
                        "SELECT id FROM drivers WHERE assigned_bus = ? ORDER BY id ASC LIMIT 1",
                        (bus["bus_number"],),
                    ).fetchone()
                    if not driver_row:
                        driver_row = conn.execute("SELECT id FROM drivers ORDER BY id ASC LIMIT 1").fetchone()
                    driver_id = driver_row["id"] if driver_row else None
                    conductor_id = session.get("conductor_id")
                    jcur = conn.execute(
                        """
                        INSERT INTO journeys (trip_id, bus_id, route_id, driver_id, conductor_id, status, started_at)
                        VALUES (?, ?, ?, ?, ?, 'Active', ?)
                        """,
                        (trip_id, bus_id, route_id, driver_id, conductor_id, ts),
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
            if client_op_id:
                conn.execute(
                    """
                    INSERT INTO sync_queue (client_op_id, entity_type, payload_json, status, result_ref, created_at, synced_at)
                    VALUES (?, 'issue_ticket', ?, 'Synced', ?, ?, ?)
                    """,
                    (client_op_id, json.dumps(payload), ticket_id, ts, ts),
                )
            conn.commit()
            try:
                save_journey_to_firestore(
                    {
                        "trip_id": trip_id,
                        "bus_number": bus["bus_number"],
                        "route_code": route["route_code"],
                        "route_name": route["route_name"],
                        "status": "Active",
                        "started_at": ts,
                    }
                )
                save_ticket_to_firestore(
                    {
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
                        "normal_fare": normal_fare,
                        "concession_amount": concession_amount,
                        "final_payable_amount": final_payable,
                        "total_fare": total_fare,
                        "alighting_status": "Onboard",
                        "issued_at": ts,
                    }
                )
            except Exception as fs_exc:
                app.logger.warning("Firestore ticket/journey sync failed for %s: %s", ticket_id, fs_exc)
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
        fs_tickets = list_tickets_from_firestore(limit=50)
        if fs_tickets is not None:
            rows = [
                t
                for t in fs_tickets
                if not bus_id or t.get("bus_id") == bus_id
            ][:25]
            return jsonify({"boardings": rows})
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
            try:
                t_row = conn.execute(
                    "SELECT t.ticket_id FROM journey_passengers jp JOIN tickets t ON jp.ticket_id = t.id WHERE jp.id = ?",
                    (jp_id,),
                ).fetchone()
                if t_row:
                    update_alighting_in_firestore(t_row["ticket_id"], target_status, alighting_time)
            except Exception as fs_exc:
                app.logger.warning("Firestore alighting sync failed for %s: %s", jp_id, fs_exc)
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

    @app.route("/api/conductor/journeys", methods=["GET"])
    @conductor_required
    def api_conductor_journeys():
        """List Active (and optionally recent Completed) journeys for Conductor journey completion."""
        status_filter = (request.args.get("status") or "Active").strip()
        conn = db()
        try:
            query = """
                SELECT
                    j.id AS journey_id,
                    j.trip_id,
                    j.status,
                    j.started_at,
                    j.completed_at,
                    b.id AS bus_id,
                    b.bus_number,
                    b.service_category,
                    r.id AS route_id,
                    r.route_code,
                    r.route_name,
                    d.full_name AS driver_name,
                    d.driver_code,
                    COALESCE((SELECT COUNT(*) FROM journey_passengers jp WHERE jp.journey_id = j.id), 0) AS ticket_count,
                    COALESCE((SELECT SUM(jp.passenger_count) FROM journey_passengers jp WHERE jp.journey_id = j.id AND jp.alighting_status = 'Onboard'), 0) AS onboard_count
                FROM journeys j
                JOIN buses b ON j.bus_id = b.id
                JOIN routes r ON j.route_id = r.id
                LEFT JOIN drivers d ON j.driver_id = d.id
            """
            params: List[Any] = []
            if status_filter in {"Active", "Completed"}:
                query += " WHERE j.status = ?"
                params.append(status_filter)
            else:
                query += " WHERE j.status IN ('Active', 'Completed')"
            query += " ORDER BY j.started_at DESC LIMIT 20"
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        finally:
            conn.close()
        return jsonify({"journeys": rows})

    @app.route("/api/journeys/<int:journey_id>/complete", methods=["POST"])
    @staff_required
    def api_complete_journey(journey_id: int):
        """Mark an Active journey as Completed while preserving manifest, tickets, and passenger profiles."""
        payload = request.get_json(silent=True) or {}
        if not payload.get("confirm", False):
            return jsonify({"error": "Confirmation is required to complete a journey."}), 400

        actor_role = session.get("user_role", "staff")
        actor_name = (
            session.get("admin_username")
            if actor_role == "admin"
            else session.get("conductor_username", "conductor")
        )

        conn = db()
        try:
            journey = conn.execute(
                "SELECT id, trip_id, status FROM journeys WHERE id = ?", (journey_id,)
            ).fetchone()
            if not journey:
                return jsonify({"error": "Journey not found."}), 404
            if journey["status"] == "Completed":
                return jsonify({"error": f"Journey {journey['trip_id']} is already Completed."}), 409
            if journey["status"] == "Archived":
                return jsonify({"error": f"Journey {journey['trip_id']} is Archived and cannot be completed."}), 409

            ts = _now_str()
            conn.execute(
                "UPDATE journeys SET status = 'Completed', completed_at = ?, completed_by = ? WHERE id = ?",
                (ts, actor_name, journey_id),
            )
            log_system_audit(
                conn,
                actor_username=actor_name,
                actor_role=actor_role,
                category="JOURNEY",
                action_type="JOURNEY_COMPLETED",
                target_entity=journey["trip_id"],
                details={"journey_id": journey_id, "completed_at": ts},
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify(
            {
                "message": f"Journey {journey['trip_id']} marked as Completed. Passenger manifest and tickets preserved.",
                "journey_id": journey_id,
                "trip_id": journey["trip_id"],
                "status": "Completed",
                "completed_at": ts,
            }
        )

    @app.route("/api/sync/push", methods=["POST"])
    @staff_required
    def api_sync_push():
        """
        Safely synchronize locally queued operations when connectivity returns,
        deduplicating by client_op_id so duplicate records are never created.
        """
        payload = request.get_json(silent=True) or {}
        items = payload.get("operations")
        if not isinstance(items, list):
            return jsonify({"error": "Expected 'operations' list."}), 400

        results: List[Dict[str, Any]] = []
        conn = db()
        try:
            for item in items:
                op_id = str(item.get("client_op_id") or "").strip()[:80]
                op_type = str(item.get("entity_type") or "").strip()
                op_data = item.get("payload") or {}
                if not op_id or not op_type:
                    results.append({"client_op_id": op_id, "status": "Failed", "error": "Missing client_op_id or entity_type"})
                    continue

                already = conn.execute(
                    "SELECT status, result_ref FROM sync_queue WHERE client_op_id = ?", (op_id,)
                ).fetchone()
                if already:
                    results.append(
                        {
                            "client_op_id": op_id,
                            "status": "Duplicate Skipped",
                            "result_ref": already["result_ref"],
                        }
                    )
                    continue

                ts = _now_str()
                try:
                    if op_type == "update_alighting":
                        jp_id = int(op_data.get("journey_passenger_id"))
                        target_status = op_data.get("alighting_status", "Alighted")
                        if target_status not in {"Onboard", "Alighted"}:
                            raise ValueError("Invalid alighting status")
                        alighting_time = ts if target_status == "Alighted" else None
                        cur = conn.execute(
                            "UPDATE journey_passengers SET alighting_status = ?, alighting_time = ? WHERE id = ?",
                            (target_status, alighting_time, jp_id),
                        )
                        if cur.rowcount == 0:
                            raise ValueError(f"Boarding record {jp_id} not found")
                        ref = f"JP-{jp_id}:{target_status}"
                    elif op_type == "issue_ticket":
                        ref_id = (op_data.get("reference_id") or "").strip().upper()
                        bus_id = int(op_data.get("bus_id"))
                        route_id = int(op_data.get("route_id"))
                        pax_count = int(op_data.get("passenger_count", 1))
                        boarding = (op_data.get("boarding_point") or "").strip()
                        destination = (op_data.get("destination") or "").strip()
                        cat_code = _normalize_passenger_category(op_data.get("passenger_category")) or "GENERAL"

                        passenger = conn.execute(
                            "SELECT id, reference_id FROM passengers WHERE reference_id = ?", (ref_id,)
                        ).fetchone()
                        bus = conn.execute("SELECT * FROM buses WHERE id = ?", (bus_id,)).fetchone()
                        route = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
                        if not passenger or not bus or not route:
                            raise ValueError("Passenger, bus, or route not found for offline ticket sync")

                        stops = json.loads(route["stops_json"])
                        unit_fare, err = _compute_fare(stops, route["base_fare"], route["per_stop_fare"], boarding, destination)
                        if err:
                            raise ValueError(err)

                        fare_info = _calculate_category_fare(conn, cat_code, unit_fare, pax_count)
                        active_journey = conn.execute(
                            "SELECT id FROM journeys WHERE bus_id = ? AND route_id = ? AND status = 'Active' ORDER BY id DESC LIMIT 1",
                            (bus_id, route_id),
                        ).fetchone()
                        if active_journey:
                            journey_id = active_journey["id"]
                        else:
                            trip_id = generate_trip_id(conn, bus["bus_number"])
                            jcur = conn.execute(
                                "INSERT INTO journeys (trip_id, bus_id, route_id, status, started_at) VALUES (?, ?, ?, 'Active', ?)",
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
                                pax_count,
                                unit_fare,
                                fare_info["final_payable_amount"],
                                fare_info["passenger_category"],
                                fare_info["passenger_category_label"],
                                fare_info["normal_fare"],
                                fare_info["concession_amount"],
                                fare_info["final_payable_amount"],
                                ts,
                            ),
                        )
                        conn.execute(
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
                                tcur.lastrowid,
                                passenger["id"],
                                boarding,
                                destination,
                                pax_count,
                                ts,
                                fare_info["passenger_category"],
                                fare_info["passenger_category_label"],
                                fare_info["normal_fare"],
                                fare_info["concession_amount"],
                                fare_info["final_payable_amount"],
                            ),
                        )
                        ref = ticket_id
                    else:
                        raise ValueError(f"Unsupported sync entity_type: {op_type}")

                    conn.execute(
                        """
                        INSERT INTO sync_queue (client_op_id, entity_type, payload_json, status, result_ref, created_at, synced_at)
                        VALUES (?, ?, ?, 'Synced', ?, ?, ?)
                        """,
                        (op_id, op_type, json.dumps(op_data), ref, ts, ts),
                    )
                    conn.commit()
                    results.append({"client_op_id": op_id, "status": "Synced", "result_ref": ref})
                except Exception as exc:
                    conn.rollback()
                    results.append({"client_op_id": op_id, "status": "Failed", "error": str(exc)})
        finally:
            conn.close()

        return jsonify({"results": results})

    # ------------------------------------------------------------------
    # Section 3 API: Protected Emergency Admin Dashboard
    # ------------------------------------------------------------------

    @app.route("/api/admin/search", methods=["GET"])
    @admin_required
    def api_admin_search():
        bus_number = (request.args.get("bus_number") or "").strip().upper()
        trip_id = (request.args.get("trip_id") or "").strip().upper()
        reference_id = (request.args.get("reference_id") or "").strip().upper()
        journey_date = (request.args.get("journey_date") or "").strip()
        status_filter = (request.args.get("status") or "ALL").strip()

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
            if journey_date:
                where_clauses.append("substr(j.started_at, 1, 10) = ?")
                params.append(journey_date)
            if status_filter and status_filter != "ALL":
                where_clauses.append("j.status = ?")
                params.append(status_filter)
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
                    j.completed_by,
                    j.archived_at,
                    j.archived_by,
                    j.legal_hold,
                    b.bus_number,
                    b.bus_type,
                    b.service_category,
                    r.route_code,
                    r.route_name,
                    r.origin,
                    r.destination AS route_destination,
                    d.driver_code,
                    d.full_name AS driver_name,
                    d.contact_mobile AS driver_mobile,
                    c.username AS conductor_username,
                    c.full_name AS conductor_name,
                    c.contact_mobile AS conductor_mobile
                FROM journeys j
                JOIN buses b ON j.bus_id = b.id
                JOIN routes r ON j.route_id = r.id
                LEFT JOIN drivers d ON j.driver_id = d.id
                LEFT JOIN conductors c ON j.conductor_id = c.id
            """
            if where_clauses:
                base_query += " WHERE " + " AND ".join(where_clauses)
            base_query += " ORDER BY j.started_at DESC LIMIT 30"

            journey_rows = conn.execute(base_query, params).fetchall()
            journeys_result = []

            for j in journey_rows:
                j_dict = dict(j)
                active_incidents = [
                    dict(inc)
                    for inc in conn.execute(
                        "SELECT id, incident_code, incident_type, severity, status, legal_hold FROM emergency_incidents WHERE journey_id = ? ORDER BY id DESC",
                        (j["journey_id"],),
                    ).fetchall()
                ]
                j_dict["incidents"] = active_incidents
                j_dict["has_active_hold"] = bool(j["legal_hold"]) or any(
                    inc["status"] in {"Open", "Investigating"} or inc["legal_hold"] for inc in active_incidents
                )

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

    # ------------------------------------------------------------------
    # Admin Dashboard Overview, Centralized DB Status & Audit Logs
    # ------------------------------------------------------------------

    @app.route("/api/admin/dashboard-overview", methods=["GET"])
    @admin_required
    def api_admin_dashboard_overview():
        conn = db()
        try:
            fs_passengers = count_passengers_in_firestore()
            kpis = {
                "total_passengers": (
                    fs_passengers
                    if fs_passengers is not None
                    else conn.execute("SELECT COUNT(*) FROM passengers").fetchone()[0]
                ),
                "active_journeys": conn.execute("SELECT COUNT(*) FROM journeys WHERE status = 'Active'").fetchone()[0],
                "completed_journeys": conn.execute("SELECT COUNT(*) FROM journeys WHERE status = 'Completed'").fetchone()[0],
                "archived_journeys": conn.execute("SELECT COUNT(*) FROM journeys WHERE status = 'Archived'").fetchone()[0],
                "total_tickets": conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0],
                "open_incidents": conn.execute("SELECT COUNT(*) FROM emergency_incidents WHERE status IN ('Open', 'Investigating')").fetchone()[0],
            }
            latest_backup_row = conn.execute(
                "SELECT * FROM backup_logs WHERE status = 'Completed' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            latest_backup = None
            if latest_backup_row:
                latest_backup = dict(latest_backup_row)
                latest_backup["file_available"] = os.path.exists(latest_backup["file_path"])
                latest_backup["record_counts"] = json.loads(latest_backup.get("record_counts_json") or "{}")

            settings = {
                r["setting_key"]: r["setting_value"]
                for r in conn.execute("SELECT setting_key, setting_value FROM system_settings").fetchall()
            }
            recent_incidents = [
                dict(r)
                for r in conn.execute("SELECT * FROM emergency_incidents ORDER BY id DESC LIMIT 10").fetchall()
            ]
            recent_activities = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM system_audit_logs WHERE category IN ('JOURNEY', 'RETENTION', 'BACKUP', 'RECOVERY', 'INCIDENT') ORDER BY id DESC LIMIT 20"
                ).fetchall()
            ]
        finally:
            conn.close()

        db_health = check_db_health(app.config["DATABASE_PATH"])
        return jsonify(
            {
                "kpis": kpis,
                "db_status": db_health,
                "firestore_status": get_firestore_status(),
                "latest_backup": latest_backup,
                "retention_settings": settings,
                "recent_incidents": recent_incidents,
                "recent_activities": recent_activities,
            }
        )

    @app.route("/api/admin/db-status", methods=["GET"])
    @admin_required
    def api_admin_db_status():
        health = check_db_health(app.config["DATABASE_PATH"])
        conn = db()
        try:
            sync_logs = [
                dict(r)
                for r in conn.execute("SELECT * FROM sync_queue ORDER BY id DESC LIMIT 20").fetchall()
            ]
        finally:
            conn.close()
        return jsonify({"db_status": health, "sync_logs": sync_logs})

    @app.route("/api/admin/system-audit-logs", methods=["GET"])
    @admin_required
    def api_admin_system_audit_logs():
        category = (request.args.get("category") or "ALL").strip().upper()
        conn = db()
        try:
            query = "SELECT * FROM system_audit_logs"
            params: List[Any] = []
            if category and category != "ALL":
                query += " WHERE category = ?"
                params.append(category)
            query += " ORDER BY id DESC LIMIT 60"
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        finally:
            conn.close()
        return jsonify({"logs": rows})

    # ------------------------------------------------------------------
    # Emergency Backup & Recovery APIs (@admin_required)
    # ------------------------------------------------------------------

    @app.route("/api/admin/backups", methods=["GET"])
    @admin_required
    def api_admin_get_backups():
        conn = db()
        try:
            rows = conn.execute("SELECT * FROM backup_logs ORDER BY id DESC LIMIT 30").fetchall()
            backups = []
            for r in rows:
                item = dict(r)
                item["file_available"] = item["status"] == "Completed" and os.path.exists(item["file_path"])
                item["record_counts"] = json.loads(item.get("record_counts_json") or "{}")
                backups.append(item)
            latest_ok = next((b for b in backups if b["status"] == "Completed" and b["file_available"]), None)
            settings = {
                r["setting_key"]: r["setting_value"]
                for r in conn.execute("SELECT setting_key, setting_value FROM system_settings").fetchall()
            }
        finally:
            conn.close()
        return jsonify(
            {
                "backups": backups,
                "latest_backup": latest_ok,
                "backup_available": latest_ok is not None,
                "storage_location": get_backup_dir(app.config["DATABASE_PATH"]),
                "auto_backup_enabled": settings.get("auto_backup_enabled", "1") == "1",
                "auto_backup_interval_minutes": int(settings.get("auto_backup_interval_minutes", "60") or "60"),
            }
        )

    @app.route("/api/admin/backups/create", methods=["POST"])
    @admin_required
    def api_admin_create_backup():
        payload = request.get_json(silent=True) or {}
        notes = (payload.get("notes") or "Manual Emergency Backup by Admin").strip()[:200]
        actor = session.get("admin_username", "admin")
        try:
            bkp = create_database_backup(
                db_path=app.config["DATABASE_PATH"],
                backup_type="Manual",
                created_by=actor,
                notes=notes,
            )
            return jsonify({"message": f"Manual backup created and verified: {bkp['filename']}", "backup": bkp}), 201
        except Exception as exc:
            return jsonify({"error": f"Backup failed: {exc}"}), 500

    @app.route("/api/admin/backups/run-scheduled", methods=["POST"])
    @admin_required
    def api_admin_run_scheduled_backup():
        payload = request.get_json(silent=True) or {}
        force = bool(payload.get("force", True))
        try:
            bkp = _run_scheduled_backup_if_due(force=force)
            if not bkp:
                return jsonify({"message": "Scheduled backup is not due yet based on configured interval."}), 200
            return jsonify({"message": f"Scheduled backup completed: {bkp['filename']}", "backup": bkp}), 201
        except Exception as exc:
            return jsonify({"error": f"Scheduled backup failed: {exc}"}), 500

    @app.route("/api/admin/backups/<int:backup_id>/restore", methods=["POST"])
    @admin_required
    def api_admin_restore_backup(backup_id: int):
        payload = request.get_json(silent=True) or {}
        if not payload.get("confirm", False):
            return jsonify({"error": "Explicit confirmation is required before restoring a backup."}), 400
        restore_mode = (payload.get("restore_mode") or "merge").strip().lower()
        confirm_overwrite = bool(payload.get("confirm_overwrite", False))
        actor = session.get("admin_username", "admin")
        try:
            result = restore_database_backup(
                db_path=app.config["DATABASE_PATH"],
                backup_id=backup_id,
                actor_username=actor,
                restore_mode=restore_mode,
                confirm_overwrite=confirm_overwrite,
            )
            return jsonify(result), 200
        except FileNotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"error": f"Restore failed: {exc}"}), 500

    # ------------------------------------------------------------------
    # Journey Lifecycle, Archiving & Data Retention APIs (@admin_required)
    # ------------------------------------------------------------------

    @app.route("/api/admin/journeys", methods=["GET"])
    @admin_required
    def api_admin_list_journeys():
        status_filter = (request.args.get("status") or "ALL").strip()
        bus_number = (request.args.get("bus_number") or "").strip().upper()
        trip_id = (request.args.get("trip_id") or "").strip().upper()
        journey_date = (request.args.get("journey_date") or "").strip()
        reference_id = (request.args.get("reference_id") or "").strip().upper()

        conn = db()
        try:
            where_clauses: List[str] = []
            params: List[Any] = []
            if status_filter and status_filter != "ALL":
                where_clauses.append("j.status = ?")
                params.append(status_filter)
            if bus_number:
                where_clauses.append("UPPER(b.bus_number) LIKE ?")
                params.append(f"%{bus_number}%")
            if trip_id:
                where_clauses.append("UPPER(j.trip_id) LIKE ?")
                params.append(f"%{trip_id}%")
            if journey_date:
                where_clauses.append("substr(j.started_at, 1, 10) = ?")
                params.append(journey_date)
            if reference_id:
                where_clauses.append(
                    """
                    EXISTS (
                        SELECT 1 FROM journey_passengers jp_s
                        JOIN passengers p_s ON jp_s.passenger_id = p_s.id
                        WHERE jp_s.journey_id = j.id AND UPPER(p_s.reference_id) LIKE ?
                    )
                    """
                )
                params.append(f"%{reference_id}%")

            query = """
                SELECT
                    j.id AS journey_id,
                    j.trip_id,
                    j.status,
                    j.started_at,
                    j.completed_at,
                    j.completed_by,
                    j.archived_at,
                    j.archived_by,
                    j.restored_at,
                    j.restored_by,
                    j.legal_hold,
                    b.bus_number,
                    b.service_category,
                    r.route_code,
                    r.route_name,
                    d.driver_code,
                    d.full_name AS driver_name,
                    c.username AS conductor_username,
                    c.full_name AS conductor_name,
                    COALESCE((SELECT COUNT(*) FROM journey_passengers jp WHERE jp.journey_id = j.id), 0) AS ticket_count,
                    COALESCE((SELECT SUM(jp.passenger_count) FROM journey_passengers jp WHERE jp.journey_id = j.id), 0) AS total_passengers,
                    COALESCE((SELECT COUNT(*) FROM emergency_incidents ei WHERE ei.journey_id = j.id AND (ei.status IN ('Open', 'Investigating') OR ei.legal_hold = 1)), 0) AS active_hold_count
                FROM journeys j
                JOIN buses b ON j.bus_id = b.id
                JOIN routes r ON j.route_id = r.id
                LEFT JOIN drivers d ON j.driver_id = d.id
                LEFT JOIN conductors c ON j.conductor_id = c.id
            """
            if where_clauses:
                query += " WHERE " + " AND ".join(where_clauses)
            query += " ORDER BY j.started_at DESC, j.id DESC LIMIT 60"

            rows = []
            for r in conn.execute(query, params).fetchall():
                item = dict(r)
                item["has_active_hold"] = bool(item["legal_hold"]) or item["active_hold_count"] > 0
                rows.append(item)
        finally:
            conn.close()

        return jsonify({"journeys": rows})

    @app.route("/api/admin/journeys/<int:journey_id>/archive", methods=["POST"])
    @admin_required
    def api_admin_archive_journey(journey_id: int):
        payload = request.get_json(silent=True) or {}
        if not payload.get("confirm", False):
            return jsonify({"error": "Confirmation is required before archiving a journey."}), 400

        actor = session.get("admin_username", "admin")
        conn = db()
        try:
            j = conn.execute("SELECT id, trip_id, status FROM journeys WHERE id = ?", (journey_id,)).fetchone()
            if not j:
                return jsonify({"error": "Journey not found."}), 404
            if j["status"] == "Active":
                return jsonify({"error": f"Active journey {j['trip_id']} must be Completed before archiving."}), 409
            if j["status"] == "Archived":
                return jsonify({"error": f"Journey {j['trip_id']} is already Archived."}), 409

            ts = _now_str()
            conn.execute(
                "UPDATE journeys SET status = 'Archived', archived_at = ?, archived_by = ? WHERE id = ?",
                (ts, actor, journey_id),
            )
            log_system_audit(
                conn,
                actor_username=actor,
                actor_role="admin",
                category="RETENTION",
                action_type="JOURNEY_ARCHIVED",
                target_entity=j["trip_id"],
                details={"journey_id": journey_id, "archived_at": ts},
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify(
            {
                "message": f"Journey {j['trip_id']} archived. All passenger Reference IDs and tickets remain intact.",
                "journey_id": journey_id,
                "status": "Archived",
                "archived_at": ts,
            }
        )

    @app.route("/api/admin/journeys/<int:journey_id>/restore", methods=["POST"])
    @admin_required
    def api_admin_restore_journey(journey_id: int):
        payload = request.get_json(silent=True) or {}
        if not payload.get("confirm", False):
            return jsonify({"error": "Confirmation is required to restore an archived journey."}), 400

        actor = session.get("admin_username", "admin")
        conn = db()
        try:
            j = conn.execute("SELECT id, trip_id, status FROM journeys WHERE id = ?", (journey_id,)).fetchone()
            if not j:
                return jsonify({"error": "Journey not found."}), 404
            if j["status"] != "Archived":
                return jsonify({"error": f"Only Archived journeys can be restored (current status: {j['status']})."}), 409

            ts = _now_str()
            conn.execute(
                "UPDATE journeys SET status = 'Completed', restored_at = ?, restored_by = ? WHERE id = ?",
                (ts, actor, journey_id),
            )
            log_system_audit(
                conn,
                actor_username=actor,
                actor_role="admin",
                category="RETENTION",
                action_type="JOURNEY_RESTORED",
                target_entity=j["trip_id"],
                details={"journey_id": journey_id, "restored_at": ts},
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify(
            {
                "message": f"Archived journey {j['trip_id']} restored to Completed Journeys.",
                "journey_id": journey_id,
                "status": "Completed",
                "restored_at": ts,
            }
        )

    @app.route("/api/admin/journeys/<int:journey_id>/delete-permanent", methods=["POST"])
    @admin_required
    def api_admin_permanent_delete_journey(journey_id: int):
        """
        Permanently delete an Archived journey ONLY after checking for active emergency incidents/legal holds,
        requiring explicit Admin approval, logging audit history, and NEVER deleting passenger profiles.
        """
        payload = request.get_json(silent=True) or {}
        if not payload.get("confirm_permanent_delete", False):
            return jsonify({"error": "Explicit Admin approval (confirm_permanent_delete) is required."}), 400
        reason = (payload.get("reason") or "").strip()[:200]
        if len(reason) < 5:
            return jsonify({"error": "Provide an audit reason (at least 5 characters) for permanent deletion."}), 400

        actor = session.get("admin_username", "admin")
        conn = db()
        try:
            j = conn.execute(
                "SELECT id, trip_id, status, legal_hold FROM journeys WHERE id = ?", (journey_id,)
            ).fetchone()
            if not j:
                return jsonify({"error": "Journey not found."}), 404
            if j["status"] != "Archived":
                return jsonify({"error": "Only Archived journeys can be considered for retention cleanup."}), 409

            hold_incidents = conn.execute(
                """
                SELECT incident_code, status, legal_hold
                FROM emergency_incidents
                WHERE journey_id = ? AND (status IN ('Open', 'Investigating') OR legal_hold = 1)
                """,
                (journey_id,),
            ).fetchall()
            if j["legal_hold"] or hold_incidents:
                codes = ", ".join(r["incident_code"] for r in hold_incidents) or "Journey Legal Hold"
                return jsonify(
                    {
                        "error": (
                            f"Deletion blocked: Journey {j['trip_id']} is protected under an active emergency "
                            f"incident / legal hold ({codes})."
                        )
                    }
                ), 409

            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("DELETE FROM notification_logs WHERE journey_id = ?", (journey_id,))
            conn.execute("DELETE FROM journey_passengers WHERE journey_id = ?", (journey_id,))
            conn.execute("DELETE FROM tickets WHERE journey_id = ?", (journey_id,))
            conn.execute("UPDATE emergency_incidents SET journey_id = NULL WHERE journey_id = ?", (journey_id,))
            conn.execute("DELETE FROM journeys WHERE id = ?", (journey_id,))
            log_system_audit(
                conn,
                actor_username=actor,
                actor_role="admin",
                category="RETENTION",
                action_type="PERMANENT_DELETION_APPROVED",
                target_entity=j["trip_id"],
                details={"journey_id": journey_id, "reason": reason, "passengers_preserved": True},
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return jsonify(
            {
                "message": (
                    f"Archived journey {j['trip_id']} permanently deleted under retention approval. "
                    "Permanent passenger profiles and Reference IDs remain preserved."
                ),
                "deleted_trip_id": j["trip_id"],
            }
        )

    @app.route("/api/admin/retention", methods=["GET", "POST"])
    @admin_required
    def api_admin_retention_settings():
        conn = db()
        try:
            if request.method == "GET":
                settings = {
                    r["setting_key"]: r["setting_value"]
                    for r in conn.execute("SELECT setting_key, setting_value FROM system_settings").fetchall()
                }
                return jsonify({"settings": settings})

            payload = request.get_json(silent=True) or {}
            try:
                comp_days = int(payload.get("completed_retention_days", 90))
                arch_days = int(payload.get("archived_retention_days", 365))
                auto_interval = int(payload.get("auto_backup_interval_minutes", 60))
            except (TypeError, ValueError):
                return jsonify({"error": "Retention days and backup interval must be whole numbers."}), 400

            if not (1 <= comp_days <= 3650 and 1 <= arch_days <= 3650):
                return jsonify({"error": "Retention periods must be between 1 and 3650 days."}), 400
            if not (5 <= auto_interval <= 1440):
                return jsonify({"error": "Auto-backup interval must be between 5 and 1440 minutes."}), 400

            auto_enabled = "1" if payload.get("auto_backup_enabled", True) else "0"
            actor = session.get("admin_username", "admin")
            ts = _now_str()
            updates = {
                "completed_retention_days": str(comp_days),
                "archived_retention_days": str(arch_days),
                "auto_backup_enabled": auto_enabled,
                "auto_backup_interval_minutes": str(auto_interval),
            }
            for k, v in updates.items():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO system_settings (setting_key, setting_value, updated_by, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (k, v, actor, ts),
                )
            log_system_audit(
                conn,
                actor_username=actor,
                actor_role="admin",
                category="RETENTION",
                action_type="RETENTION_SETTING_CHANGED",
                target_entity="system_settings",
                details=updates,
            )
            conn.commit()
            return jsonify({"message": "Retention and auto-backup settings saved.", "settings": updates})
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Emergency Incidents Management APIs (@admin_required)
    # ------------------------------------------------------------------

    @app.route("/api/admin/incidents", methods=["GET", "POST"])
    @admin_required
    def api_admin_incidents():
        conn = db()
        try:
            if request.method == "GET":
                rows = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM emergency_incidents ORDER BY id DESC LIMIT 40").fetchall()
                ]
                return jsonify({"incidents": rows})

            payload = request.get_json(silent=True) or {}
            trip_id = (payload.get("trip_id") or "").strip().upper()
            bus_number = (payload.get("bus_number") or "").strip().upper()
            incident_type = (payload.get("incident_type") or "").strip()[:80]
            severity = (payload.get("severity") or "High").strip()
            description = (payload.get("description") or "").strip()[:300]
            legal_hold = 1 if payload.get("legal_hold", True) else 0

            if not incident_type or not description:
                return jsonify({"error": "Incident type and description are required."}), 400
            if severity not in {"Low", "Medium", "High", "Critical"}:
                return jsonify({"error": "Invalid severity."}), 400

            journey_id = None
            bus_id = None
            if trip_id:
                jrow = conn.execute(
                    """
                    SELECT j.id, j.bus_id, b.bus_number
                    FROM journeys j
                    JOIN buses b ON j.bus_id = b.id
                    WHERE UPPER(j.trip_id) = ?
                    """,
                    (trip_id,),
                ).fetchone()
                if not jrow:
                    return jsonify({"error": f"Trip ID {trip_id} not found."}), 404
                journey_id = jrow["id"]
                bus_id = jrow["bus_id"]
                bus_number = jrow["bus_number"]
            elif bus_number:
                brow = conn.execute(
                    "SELECT id, bus_number FROM buses WHERE UPPER(bus_number) = ?", (bus_number,)
                ).fetchone()
                if brow:
                    bus_id = brow["id"]
                    bus_number = brow["bus_number"]

            inc_count = conn.execute("SELECT COUNT(*) FROM emergency_incidents").fetchone()[0]
            inc_code = f"INC-{datetime.now().strftime('%Y%m%d')}-{inc_count + 1:03d}"
            ts = _now_str()
            actor = session.get("admin_username", "admin")

            cur = conn.execute(
                """
                INSERT INTO emergency_incidents (
                    incident_code, journey_id, bus_id, trip_id, bus_number,
                    incident_type, severity, description, status, legal_hold,
                    reported_by, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Open', ?, ?, ?, ?)
                """,
                (
                    inc_code,
                    journey_id,
                    bus_id,
                    trip_id or None,
                    bus_number or None,
                    incident_type,
                    severity,
                    description,
                    legal_hold,
                    actor,
                    ts,
                    ts,
                ),
            )
            if journey_id and legal_hold:
                conn.execute("UPDATE journeys SET legal_hold = 1 WHERE id = ?", (journey_id,))
            log_system_audit(
                conn,
                actor_username=actor,
                actor_role="admin",
                category="INCIDENT",
                action_type="INCIDENT_REPORTED",
                target_entity=inc_code,
                details={"trip_id": trip_id, "severity": severity, "legal_hold": bool(legal_hold)},
            )
            conn.commit()
            return jsonify(
                {
                    "message": f"Emergency incident {inc_code} recorded.",
                    "incident": {"id": cur.lastrowid, "incident_code": inc_code, "status": "Open", "legal_hold": legal_hold},
                }
            ), 201
        finally:
            conn.close()

    @app.route("/api/admin/incidents/<int:incident_id>/status", methods=["POST"])
    @admin_required
    def api_admin_update_incident(incident_id: int):
        payload = request.get_json(silent=True) or {}
        new_status = payload.get("status")
        if new_status not in {"Open", "Investigating", "Resolved"}:
            return jsonify({"error": "Status must be Open, Investigating, or Resolved."}), 400
        legal_hold = 1 if payload.get("legal_hold", new_status != "Resolved") else 0

        conn = db()
        try:
            inc = conn.execute("SELECT * FROM emergency_incidents WHERE id = ?", (incident_id,)).fetchone()
            if not inc:
                return jsonify({"error": "Incident not found."}), 404
            ts = _now_str()
            resolved_at = ts if new_status == "Resolved" else None
            conn.execute(
                "UPDATE emergency_incidents SET status = ?, legal_hold = ?, updated_at = ?, resolved_at = ? WHERE id = ?",
                (new_status, legal_hold, ts, resolved_at, incident_id),
            )
            if inc["journey_id"]:
                remaining_holds = conn.execute(
                    "SELECT COUNT(*) FROM emergency_incidents WHERE journey_id = ? AND (status IN ('Open', 'Investigating') OR legal_hold = 1)",
                    (inc["journey_id"],),
                ).fetchone()[0]
                conn.execute(
                    "UPDATE journeys SET legal_hold = ? WHERE id = ?",
                    (1 if remaining_holds > 0 else 0, inc["journey_id"]),
                )
            actor = session.get("admin_username", "admin")
            log_system_audit(
                conn,
                actor_username=actor,
                actor_role="admin",
                category="INCIDENT",
                action_type="INCIDENT_STATUS_UPDATED",
                target_entity=inc["incident_code"],
                details={"status": new_status, "legal_hold": bool(legal_hold)},
            )
            conn.commit()
        finally:
            conn.close()

        return jsonify({"message": f"Incident {inc['incident_code']} updated to {new_status}."})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
