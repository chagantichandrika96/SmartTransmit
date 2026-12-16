# SmartTransit – Passenger Safety and Emergency Management System

A responsive college prototype web application built with **Python Flask**, **SQLite**, and **HTML/CSS/JavaScript** featuring a modern blue-and-white transport-management interface.

> **Demo & Privacy Disclaimer:** This is a simulated college prototype using fictional demo data only. It does **not** integrate with APSRTC or any real government service, does **not** collect Aadhaar numbers, and does **not** send real SMS messages or make phone calls.

## Key Modules

1. **Home Dashboard (`/`)**
   - Live SQLite metrics and three large navigation cards for Passenger Registration, Conductor Ticketing, and Emergency Management.
2. **Passenger Registration (`/registration`)**
   - Validated passenger form (full name, age, 10-digit mobile number, two distinct emergency contacts, and mandatory safety consent checkbox).
   - Generates a unique permanent **Reference ID** (e.g., `ST1001`, `ST1006`).
   - Reference ID search shows verification status with masked details for public users while restricting full passenger & emergency contact data to authorized Emergency Admins.
3. **Conductor Ticketing (`/conductor`)**
   - Electronic Ticket Machine (ETM) interface with Reference ID verification (emergency contacts remain hidden).
   - Bus, route, boarding point, destination, passenger count, and live fare calculation.
   - Editable demo fare table persisted to SQLite (`routes` table).
   - Unique journey-specific **Ticket ID** (`TKT-YYYYMMDD-XXXX`) distinct from permanent Reference ID (`STxxxx`).
   - Printable thermal-style ticket view with browser `window.print()` support.
   - Boarding confirmation and Onboard / Alighted status toggles persisted in SQLite.
4. **Emergency Admin Dashboard (`/admin` & `/admin/login`)**
   - Protected by Flask sessions and Werkzeug-hashed passwords (`admins` table).
   - Search journeys by **Bus Number**, **Trip ID**, or **Passenger Reference ID**.
   - Authorized view of linked passenger details and both emergency contacts.
   - Simulated family notification workflow with `Pending`, `Simulated Sent`, and `Failed` statuses stored in `notification_logs`.

## Database Schema (SQLite)

Automatically initialized and seeded with fictional demo records on first run (`smarttransit.db`):
- `admins`
- `passengers`
- `emergency_contacts`
- `buses`
- `routes`
- `journeys`
- `tickets`
- `journey_passengers`
- `notification_logs`

## Demo Credentials & Sample Data

- **Admin Login URL:** `http://127.0.0.1:5000/admin/login`
- **Demo Admin Username:** `admin`
- **Demo Admin Password:** `SmartTransit@2026`
- **Sample Passenger Reference IDs:** `ST1001`, `ST1002`, `ST1003`, `ST1004`, `ST1005`
- **Sample Demo Buses:** `ST-DEMO-1042`, `ST-DEMO-2088`, `ST-DEMO-3315`, `ST-DEMO-4109`
- **Sample Trip IDs:** `TRP-1042-001`, `TRP-2088-001`

## Setup & Running Locally

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Open in your browser:
`http://127.0.0.1:5000`

## Running Tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```
