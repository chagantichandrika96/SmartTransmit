# SmartTransit – Passenger Safety and Emergency Management System

A responsive college prototype web application built with **Python Flask**, **SQLite**, and **HTML/CSS/JavaScript** featuring a modern blue-and-white transport-management interface.

> **Demo & Privacy Disclaimer:** This is a simulated college prototype using fictional demo data only. It does **not** integrate with APSRTC or any real government service, does **not** collect Aadhaar numbers, and does **not** send real SMS messages or make phone calls.

## Key Modules

1. **Home Dashboard (`/`)**
   - Live SQLite metrics and three large navigation cards for Passenger Registration, Conductor Ticketing, and Emergency Management.
2. **Passenger Registration (`/registration`)**
   - Validated passenger form (full name, age, 10-digit mobile number, two distinct emergency contacts, and mandatory safety consent checkbox).
   - Displays **only** the generated permanent **Reference ID** (e.g., `ST1006`) and a success message. No personal details or registered passenger records are exposed on public pages.
3. **Conductor Ticketing (`/conductor` & `/conductor/login`)**
   - Protected by Flask sessions (`conductors` table).
   - Electronic Ticket Machine (ETM) interface displaying **only** minimum boarding verification details (`reference_id`, `full_name`, `registration_status`) — passenger age, mobile numbers, and emergency contacts remain hidden.
   - Bus, route, boarding point, destination, passenger count, and live fare calculation.
   - Editable demo fare table persisted to SQLite (`routes` table).
   - Unique journey-specific **Ticket ID** (`TKT-YYYYMMDD-XXXX`) distinct from permanent Reference ID (`STxxxx`).
   - Printable thermal-style ticket view with browser `window.print()` support.
   - Boarding confirmation and Onboard / Alighted status toggles persisted in SQLite.
4. **Emergency Admin Dashboard (`/admin` & `/admin/login`)**
   - Protected by Flask sessions and Werkzeug-hashed passwords (`admins` table).
   - Exclusive authorized access to complete passenger records, mobile numbers, and both emergency contacts.
   - Search journeys by **Bus Number**, **Trip ID**, or **Passenger Reference ID**.
   - Simulated family notification workflow with `Pending`, `Simulated Sent`, and `Failed` statuses stored in `notification_logs`.

## Database Schema (SQLite)

Automatically initialized and seeded with fictional demo records on first run (`smarttransit.db`):
- `admins`
- `conductors`
- `passengers`
- `emergency_contacts`
- `buses`
- `routes`
- `journeys`
- `tickets`
- `journey_passengers`
- `notification_logs`

## Demo Credentials & Sample Data

- **Conductor Login URL:** `http://127.0.0.1:5000/conductor/login`
  - **Username:** `conductor`
  - **Password:** `Conductor@2026`
- **Admin Login URL:** `http://127.0.0.1:5000/admin/login`
  - **Username:** `admin`
  - **Password:** `SmartTransit@2026`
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
