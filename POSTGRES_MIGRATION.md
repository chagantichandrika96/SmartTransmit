# SmartTransit – Centralized Production Database & PostgreSQL Migration Plan

## Current Architecture (Local / Single-Node SQLite WAL)
- SmartTransit currently uses a single authoritative SQLite database (`smarttransit.db`, configurable via `SMARTTRANSIT_DB`) with `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL`.
- Verified online backups (`sqlite3.Connection.backup`) are stored in `SMARTTRANSIT_BACKUP_DIR` (defaults to `./backups` next to the database).

## Why Ephemeral Hosting Is Not Durable
- On cloud PaaS providers with ephemeral filesystems (such as Render free tier), local `smarttransit.db` and `./backups` files are wiped on every restart or redeploy.
- For single-instance SQLite deployment on Render, mount a **Persistent Disk** (e.g. `/var/data`) and set:
  - `SMARTTRANSIT_DB=/var/data/smarttransit.db`
  - `SMARTTRANSIT_BACKUP_DIR=/var/data/backups`
  - `SMARTTRANSIT_SECRET_KEY=<strong-random-secret>`

## Safe Non-Destructive Migration Plan to PostgreSQL (Multi-User Production)
1. **Provision Managed PostgreSQL** (e.g. Render PostgreSQL / RDS / Cloud SQL) with automated point-in-time recovery backups enabled.
2. **Pre-Migration Backup**: Trigger an Admin Manual Backup (`POST /api/admin/backups/create`) and verify `PRAGMA integrity_check = ok` and SHA-256 checksum.
3. **Create Target Schema**: Translate SQLite `CREATE TABLE` definitions (`admins`, `conductors`, `drivers`, `passengers`, `emergency_contacts`, `buses`, `routes`, `travel_schemes`, `journeys`, `tickets`, `journey_passengers`, `emergency_incidents`, `notification_logs`, `backup_logs`, `system_settings`, `system_audit_logs`, `scheme_audit_logs`, `sync_queue`) using `SERIAL` / `GENERATED ALWAYS AS IDENTITY` and `TIMESTAMPTZ`.
4. **Copy & Preserve Existing Records**: Export rows in foreign-key order (`admins`, `conductors`, `drivers`, `passengers` -> `emergency_contacts`, `buses`, `routes`, `travel_schemes` -> `journeys` -> `tickets` -> `journey_passengers`, `emergency_incidents`, `notification_logs`, `backup_logs`, `system_settings`, `audit logs`), preserving exact `id`, `reference_id`, `trip_id`, and `ticket_id` values and resetting PostgreSQL `SEQUENCE` counters to `MAX(id)`.
5. **Verify Parity Before Cutover**: Compare row counts, SHA-256/checksums of passenger Reference IDs (`ST1001+`), journey counts (`Active`, `Completed`, `Archived`), and ticket totals between SQLite and PostgreSQL before switching `DATABASE_URL`.
6. **Cutover & Rollback Readiness**: Switch application database adapter only after parity passes; keep the final pre-cutover SQLite backup in durable object storage (S3/GCS) for rollback safety.
